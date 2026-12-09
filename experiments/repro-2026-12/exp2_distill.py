#!/usr/bin/env python3
"""Experiment 2 — extraction quality: three constraints said at once vs. in three turns.

Reproduces the article's "第二层：实测提炼质量". Group A says three project rules in
one turn; group B says three document-format rules in three turns.
The two groups deliberately use different topics: with the same topic the
second group is at risk of being judged a duplicate by write-time arbitration.

Both groups share one user (like the article) so that cross-group dedup is
possible; sessions differ so that extraction batches are independent.

Trigger bookkeeping (measured, see exp5): the counter is turns since the last L1
run and the warm-up thresholds are 1 → 2 → 4, so group B is extracted in two
batches: [turn 1] and [turns 2-3].

Run:  python exp2_distill.py [--wait-l2 110] [--user u1]
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (Scope, add_turn, query_l1, count_l1, scenario_ls, scenario_read, wait_for_l1,  # noqa: E402
                 save, brief_atoms, wait_l1_runs)

A_TURN = (
    "记一下我们项目的三条规范：第一，包管理器统一用 pnpm，不要用 npm；第二，代码注释一律写中文；第三，提交记录必须以中文动词开头。",
    "好的，已记下这三条项目规范：包管理器用 pnpm 不用 npm、代码注释写中文、提交记录以中文动词开头。",
)
B_TURNS = [
    ("文档统一用 Markdown 格式，不要用 Word。", "好的，文档统一用 Markdown，不用 Word。"),
    ("写文档时避免使用第一人称。", "明白，写文档避免使用第一人称。"),
    ("章节标题要用陈述句，不要用疑问句。", "好的，章节标题用陈述句，不要用疑问句。"),
]


def total(sc):
    return (count_l1(sc).get("data") or {}).get("total") or 0


def wait_total(sc, n, timeout=90):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if total(sc) >= n:
            return round(time.time() - t0, 1)
        time.sleep(0.5)
    return None


def dedup_lines(log_path, sessions):
    if not os.path.exists(log_path):
        return []
    pat = re.compile(r"\[l1-dedup\]|\[l1-writer\] Stored|\[l1-extractor\] (extract start|LLM detected|Total extracted)|Batch conflict|conflict")
    out = []
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if pat.search(line) and (not sessions or any(s in line for s in sessions) or "l1-dedup" in line or "conflict" in line.lower()):
                out.append(line.strip())
    return out[-80:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="bm25")
    ap.add_argument("--user", default="u1")
    ap.add_argument("--wait-l2", type=int, default=110, help="seconds to wait for the L2 timer (default delay is 90s)")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")

    a = Scope("e2", "a1", args.user, "e2-A")
    b = Scope("e2", "a1", args.user, "e2-B")

    print("=== group A: three rules in one turn")
    print("  add:", add_turn(a, *A_TURN)["http"])
    tl, _ = wait_for_l1(a, "pnpm", timeout=120, interval=0.5)
    print("  first searchable:", next((t for t, h, _ in tl if h), None), "s")

    print("=== group B: three rules in three turns")
    for i, (u, s) in enumerate(B_TURNS, 1):
        r = add_turn(b, u, s)
        expected = 1 if i == 1 else 2 if i == 3 else None
        waited = None
        if expected:
            waited, runs = wait_l1_runs(log_path, b.session, expected, timeout=120)
        print(f"  turn {i}: add http={r['http']} total={total(b)} (waited {waited}s for run {expected})")

    atoms = brief_atoms(query_l1(a, limit=100), 50)
    # group by the "background" field, which carries the scene name chosen by the model
    groups = {}
    for at in atoms:
        groups.setdefault(at.get("background") or "(none)", []).append(at)
    print(f"\n=== {len(atoms)} atom(s) in {len(groups)} scene group(s)")
    for scene, items in groups.items():
        print(f"  scene={scene!r}")
        for it in items:
            print(f"    [{it['type']}] {it['content']}")

    result = {
        "tag": args.tag,
        "group_a_turns": 1,
        "group_b_turns": len(B_TURNS),
        "atoms": atoms,
        "scene_groups": {k: [i["id"] for i in v] for k, v in groups.items()},
        "dedup_log_tail": dedup_lines(log_path, [a.session, b.session]),
    }

    if args.wait_l2 > 0:
        print(f"\nwaiting {args.wait_l2}s for the L2 timer ...")
        time.sleep(args.wait_l2)
        for _ in range(40):
            ls = scenario_ls(a)
            entries = (ls.get("data") or {}).get("entries") or []
            if entries:
                break
            time.sleep(3)
        entries = (scenario_ls(a).get("data") or {}).get("entries") or []
        print(f"=== L2 scenarios: {len(entries)}")
        files = {}
        for e in entries:
            if e.get("path", "").endswith("/"):
                continue
            rd = scenario_read(a, e["path"])
            files[e["path"]] = (rd.get("data") or {}).get("content")
            print(f"  {e['path']} (v{e.get('version')})\n    {str(files[e['path']])[:400]!r}")
        result["l2"] = {"entries": entries, "files": files}
        result["l2_waited_s"] = args.wait_l2

    path = save(f"exp2_distill_{args.tag}.json", result)
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    main()
