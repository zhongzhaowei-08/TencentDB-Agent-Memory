#!/usr/bin/env python3
"""Experiment 4 — update/evolution: what happens to an old preference when it changes?

Reproduces the article's "第四层：实测更新演化": turn 1 sets "数据库必须使用
PostgreSQL", unrelated turns let the old card settle, the last turn switches to
MySQL.

Trigger bookkeeping (measured, see exp5): the conversation counter is the
number of turns *since the last L1 run*, and the warm-up thresholds are
1 → 2 → 4 → 5. So with 7 turns the extraction batches are
[turn 1], [turns 2-3], [turns 4-7]; the MySQL switch lands in the third batch.

The interesting part is write-time conflict arbitration: which old cards get
recalled as candidates (keyword-only in BM25 mode, keyword + vector in hybrid
mode) and what the judge model decides (store / update / merge / skip).

Run:  TDAI_BASE=http://127.0.0.1:8420 python exp4_update.py --tag bm25
      TDAI_BASE=http://127.0.0.1:8421 python exp4_update.py --tag hybrid
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (Scope, add_turn, query_l1, count_l1, search_l1, save, brief_atoms,  # noqa: E402
                 line_count, wait_l1_runs)

TURNS = [
    ("我们项目的数据库必须使用 PostgreSQL。", "好的，数据库统一使用 PostgreSQL。"),
    ("帮我看下这个接口为什么报错。", "请把报错信息贴出来，我看一下。"),
    ("CI 流水线最近跑得太慢了。", "可以先看看构建缓存有没有生效。"),
    ("前端构建产物放在哪个目录？", "一般在 dist 目录下。"),
    ("日志里这个 timeout 是什么意思？", "表示请求在规定时间内没有返回。"),
    ("测试环境用的是哪个分支？", "测试环境用的是 staging 分支。"),
    ("数据库改用 MySQL，PostgreSQL 不再用了。", "明白，数据库切换到 MySQL。"),
]

KEEP = re.compile(
    r"l1-dedup|l1-writer\] Stored|l1-extractor\] (extract start|LLM detected|Total extracted|extract complete|l1-empty)|"
    r"pipeline-v2\] \[|metric=l1_dedup|l1_extraction_latency|L1-search\] (HIT|DONE)|hybrid-(fts|vec)\]"
)


def log_slice(log_path, session, start_line):
    if not os.path.exists(log_path):
        return []
    out = []
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i < start_line or not KEEP.search(line):
                continue
            if session in line or "l1-dedup" in line or "metric=l1_dedup" in line or "[L1-search]" in line:
                out.append(line.strip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="bm25")
    ap.add_argument("--user", default="u1")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")

    sc = Scope("e4", "a1", args.user, f"e4-{args.user}")
    steps = []
    runs_done = 0
    for i, (u, s) in enumerate(TURNS, 1):
        start = line_count(log_path)
        r = add_turn(sc, u, s)
        # a run is expected after turns 1, 3 and 7
        expected = 1 if i == 1 else 2 if i == 3 else 3 if i == 7 else runs_done
        waited, runs = wait_l1_runs(log_path, sc.session, expected, start_line=0, timeout=120)
        if len(runs) > runs_done:
            runs_done = len(runs)
            time.sleep(0.8)  # let the trailing log lines flush
        atoms = brief_atoms(query_l1(sc, limit=100), 50)
        print(f"\n--- after turn {i}: add http={r['http']} l1_runs={runs_done} total_atoms={(count_l1(sc).get('data') or {}).get('total')} (waited {waited}s)")
        for a in atoms:
            print(f"    [{a['type']}] {a['content']}  (scene={a['background']!r})")
        steps.append({
            "turn": i,
            "user": u,
            "assistant": s,
            "l1_runs_so_far": runs_done,
            "waited_s": waited,
            "atoms": atoms,
            "log": log_slice(log_path, sc.session, start),
        })

    db = search_l1(sc, "数据库", limit=10)
    out = {
        "tag": args.tag,
        "user": args.user,
        "steps": steps,
        "search_数据库": brief_atoms(db, 10),
        "final_atoms": brief_atoms(query_l1(sc, limit=100), 50),
    }
    path = save(f"exp4_update_{args.tag}.json", out)
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    main()
