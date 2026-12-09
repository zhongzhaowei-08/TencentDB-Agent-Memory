#!/usr/bin/env python3
"""Experiment 5 — extraction triggers: the warm-up sequence and the idle timer.

The article says extraction fires "every 5 turns, or after 10 minutes of silence,
with a warm-up of 1, 2, 4 for a new session". This script drives one session
turn by turn and reads the gateway log to record, for each turn, whether the
threshold was reached (and which one) or whether only the idle timer was armed.

Run:  python exp5_triggers.py [--turns 18]
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import Scope, add_turn, count_l1, save  # noqa: E402

PAT = re.compile(
    r"\[pipeline-v2\] \[(?P<session>[^\]]+)\] (?P<msg>Threshold reached \((?P<n>\d+)\), L1 task enqueued|"
    r"Warmup advanced → (?P<w>\d+)|count=(?P<c>\d+)/(?P<th>\d+), L1 idle timer set)"
)


def read_triggers(log_path, session, start_line):
    out = []
    if not os.path.exists(log_path):
        return out
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i < start_line:
                continue
            m = PAT.search(line)
            if m and m.group("session") == session:
                out.append({"msg": m.group("msg"), "t": line[:23]})
    return out


def line_count(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8", errors="replace") as f:
        return sum(1 for _ in f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--turns", type=int, default=18)
    ap.add_argument("--tag", default="bm25")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")

    sc = Scope("e5", "a1", "u1", "e5-s1")
    rows = []
    for i in range(1, args.turns + 1):
        start = line_count(log_path)
        r = add_turn(sc, f"第 {i} 轮连通性测试，请只回复“收到”。", "收到。")
        time.sleep(0.4)
        trig = read_triggers(log_path, sc.session, start)
        rows.append({"turn": i, "http": r["http"], "log": trig})
        summary = "; ".join(t["msg"] for t in trig) or "(no log line)"
        print(f"turn {i:2d}: {summary}")
        if any("Threshold reached" in t["msg"] for t in trig):
            # let the L1 run finish before the next turn so batches stay readable
            time.sleep(4)

    seq = []
    for row in rows:
        for t in row["log"]:
            m = re.search(r"Threshold reached \((\d+)\)", t["msg"])
            if m:
                seq.append({"turn": row["turn"], "threshold": int(m.group(1))})
    out = {"tag": args.tag, "turns": rows, "threshold_sequence": seq, "atoms_total": (count_l1(sc).get("data") or {}).get("total")}
    path = save(f"exp5_triggers_{args.tag}.json", out)
    print(f"\nthreshold sequence: {[(s['turn'], s['threshold']) for s in seq]}")
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()
