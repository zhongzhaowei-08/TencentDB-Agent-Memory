#!/usr/bin/env python3
"""Experiment 7b — the LLM is unreachable: what still works?

Gateway started with TDAI_LLM_BASE_URL pointing at a closed port. The memory
write path must degrade to "L0 only": the conversation is persisted, L1
extraction fails and is retried / dead-lettered by the worker, search returns
nothing, and no request is blocked by the failure.

Run:  TDAI_BASE=http://127.0.0.1:8423 python exp7b_llm_down.py --tag nollm
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (Scope, add_turn, query_l0, search_l1, query_l1, count_l1, search_l0,  # noqa: E402
                 save, brief_atoms, line_count, call)

TURN = ("我习惯早上 6 点起床跑步，晚上 11 点前睡觉。", "好的，我记住了您的作息。")


def log_since(log_path, start_line, patterns):
    out = []
    if not os.path.exists(log_path):
        return out
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= start_line and any(p in line for p in patterns):
                out.append(line.strip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="nollm")
    ap.add_argument("--watch", type=int, default=100, help="seconds to watch the worker retries")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")
    sc = Scope("e7b", "a1", "u1", "e7b-s1")
    start = line_count(log_path)

    r = add_turn(sc, *TURN)
    l0 = query_l0(sc)
    l0_items = (l0.get("data") or {}).get("messages") or []
    print(f"L0 add: http={r['http']} ({r['ms']}ms); L0 query: {len(l0_items)} message(s)")

    samples = []
    t0 = time.time()
    while time.time() - t0 < args.watch:
        c = (count_l1(sc).get("data") or {}).get("total")
        s = search_l1(sc, "跑步")
        s0 = search_l0(sc, "跑步")
        samples.append({
            "t": round(time.time() - t0, 1),
            "l1_total": c,
            "l1_search_hits": len((s.get("data") or {}).get("items") or []),
            "l1_search_http": s["http"],
            "l1_search_ms": s["ms"],
            "l0_search_hits": len((s0.get("data") or {}).get("messages") or []),
        })
        time.sleep(5)
    print("samples:", samples[-3:])
    health = call("/health", {}, method="GET")
    print("health:", health["http"], (health.get("body") or {}).get("status"))

    logs = log_since(log_path, start, ["L1", "l1", "pipeline-worker", "extract", "retry", "Retry", "dead", "Dead", "ECONNREFUSED", "fetch failed", "error", "ERROR", "WARN"])
    out = {
        "tag": args.tag,
        "l0_add": {"http": r["http"], "ms": r["ms"]},
        "l0_messages": len(l0_items),
        "samples": samples,
        "health": {"http": health["http"], "status": (health.get("body") or {}).get("status")},
        "log": logs[-120:],
    }
    path = save(f"exp7b_llm_down_{args.tag}.json", out)
    print(f"\nlog tail ({len(logs)} lines):")
    for l in logs[-25:]:
        print("  ", l[:260])
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()
