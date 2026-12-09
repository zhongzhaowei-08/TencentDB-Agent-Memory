#!/usr/bin/env python3
"""Experiment 1 — timeliness: how long until a just-said fact is searchable?

Reproduces the article's "第一层：实测时效性": write one turn, then poll L1 search
every 0.5 s until the extracted card appears. L0 is queried immediately after the
write to show the two-layer write (L0 synchronous, L1 asynchronous).

Run:  python exp1_timeliness.py [--runs 3]
Env:  TDAI_BASE, GATEWAY_LOG (gateway stdout log, for the per-stage timings)
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import Scope, add_turn, query_l0, search_l1, query_l1, count_l1, wait_for_l1, save, brief_atoms  # noqa: E402

USER = "我习惯早上 6 点起床跑步，晚上 11 点前睡觉。"
ASSISTANT = "好的，我记住了：早上 6 点起床跑步，晚上 11 点前睡觉。"
QUERY = "跑步"

LOG_PATTERNS = {
    "l0_upsert": re.compile(r"\[L0-upsert\] OK id=.*"),
    "threshold": re.compile(r"\[pipeline-v2\] \[(?P<session>\S+)\] Threshold reached \((?P<n>\d+)\)"),
    "warmup": re.compile(r"\[pipeline-v2\] \[(?P<session>\S+)\] Warmup advanced → (?P<n>\d+)"),
    "extract_start": re.compile(r"\[l1-extractor\] extract start: sessionKey=(?P<session>\S+) (?P<rest>.*)"),
    "llm_done": re.compile(r"\[l1-extractor\] Total extracted memories: (?P<n>\d+) across (?P<s>\d+) scene"),
    "dedup": re.compile(r"\[l1-dedup\] (?P<rest>.*)"),
    "extract_complete": re.compile(r"\[l1-extractor\] extract complete: sessionKey=(?P<session>\S+) (?P<rest>.*)"),
    "l1_latency": re.compile(r"metric=l1_extraction_latency_ms .* value=(?P<v>[\d.]+)"),
    "dedup_latency": re.compile(r"metric=l1_dedup_latency_ms .* value=(?P<v>[\d.]+)"),
    "in_tokens": re.compile(r"metric=l1_extraction_input_tokens .* value=(?P<v>[\d.]+)"),
    "out_tokens": re.compile(r"metric=l1_extraction_output_tokens .* value=(?P<v>[\d.]+)"),
}


def parse_log(path, session, from_line=0):
    """Collect the log lines that belong to one session's L1 run."""
    out = {k: [] for k in LOG_PATTERNS}
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i < from_line:
                continue
            for key, pat in LOG_PATTERNS.items():
                m = pat.search(line)
                if not m:
                    continue
                if "session" in m.groupdict() and m.group("session") != session:
                    continue
                out[key].append(line.strip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--tag", default="bm25")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")
    results = []

    for run in range(1, args.runs + 1):
        sc = Scope(team="e1", agent="a1", user=f"u{run}", session=f"e1-s{run}")
        print(f"\n=== run {run}: session={sc.session} ===")
        t0 = time.time()
        add = add_turn(sc, USER, ASSISTANT)
        t_write = time.time() - t0
        l0 = query_l0(sc)
        l0_items = (l0.get("data") or {}).get("messages") or []
        print(f"  L0 write: http={add['http']} {add['ms']}ms accepted={(add.get('data') or {}).get('total_count')}; "
              f"L0 readable immediately: {len(l0_items)} msg(s)")

        timeline, last = wait_for_l1(sc, QUERY, timeout=180, interval=0.5, min_count=1)
        t_first = next((t for t, hits, _ in timeline if hits > 0), None)
        card = brief_atoms(last, 3)
        print(f"  L1 first searchable at t={t_first}s (polls={len(timeline)}); card={card[0]['content'] if card else None!r}")

        logs = parse_log(log_path, sc.session) if os.path.exists(log_path) else {}
        metrics = {}
        for key in ("l1_latency", "dedup_latency", "in_tokens", "out_tokens"):
            vals = [float(re.search(r"value=([\d.]+)", l).group(1)) for l in logs.get(key, [])]
            metrics[key] = vals[-1] if vals else None
        print(f"  gateway metrics: {metrics}")

        results.append({
            "run": run,
            "scope": sc.__dict__,
            "l0_write_ms": add["ms"],
            "l0_write_total_s": round(t_write, 3),
            "l0_readable_immediately": len(l0_items),
            "l1_first_searchable_s": t_first,
            "poll_interval_s": 0.5,
            "polls": len(timeline),
            "timeline_first_10": timeline[:10],
            "card": card,
            "gateway_metrics": metrics,
            "log_excerpt": {k: v[:6] for k, v in logs.items()},
        })

    path = save(f"exp1_timeliness_{args.tag}.json", results)
    print(f"\nsaved -> {path}")
    for r in results:
        print(f"run {r['run']}: L0 {r['l0_write_ms']}ms, L1 searchable {r['l1_first_searchable_s']}s, "
              f"extract {r['gateway_metrics']['l1_latency']}ms")


if __name__ == "__main__":
    main()
