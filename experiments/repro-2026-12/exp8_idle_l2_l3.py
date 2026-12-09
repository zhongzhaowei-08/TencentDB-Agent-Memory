#!/usr/bin/env python3
"""Experiment 8 — idle trigger, then L2 scene and L3 persona (short-timer config).

Runs against a gateway started with tdai-gateway.fast.yaml, which only shortens
timers (L1 idle 600s → 20s, L2 delay 90s → 5s, L2 min/max interval 900/3600s →
20/60s) so the three things can be observed in about a minute:

  1. turn 1 fires L1 immediately (warm-up threshold 1);
  2. turn 2 is below the threshold (1/2), so nothing happens until the idle
     timer fires ~20 s later — this is the "停止输入 N 分钟" trigger;
  3. after L1, the L2 timer builds a scene file (header + body), and L2 then
     enqueues L3, which writes persona.md.

Run:  TDAI_BASE=http://127.0.0.1:8422 python exp8_idle_l2_l3.py --tag fast
"""
import argparse
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (Scope, add_turn, query_l0, query_l1, count_l1, scenario_ls, scenario_read,  # noqa: E402
                 core_read, save, brief_atoms, line_count, wait_l1_runs)

T1 = ("我习惯早上 6 点起床跑步，晚上 11 点前睡觉。", "好的，我记住了您的作息。")
T2 = ("另外，我每天下午三点会喝一杯美式咖啡。", "明白，每天下午三点一杯美式咖啡。")


def log_since(log_path, start_line, patterns):
    out = []
    if not os.path.exists(log_path):
        return out
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= start_line and any(p in line for p in patterns):
                out.append(line.strip())
    return out


def wait_for(pred, timeout, interval=1.0):
    t0 = time.time()
    info = None
    while time.time() - t0 < timeout:
        info = pred()
        if info:
            return round(time.time() - t0, 1), info
        time.sleep(interval)
    return None, info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="fast")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")
    sc = Scope("e8", "a1", "u1", "e8-s1")
    out = {"tag": args.tag, "scope": sc.__dict__}

    # ── 1. turn 1 → immediate L1 (threshold 1) ──
    start = line_count(log_path)
    r1 = add_turn(sc, *T1)
    w1, runs1 = wait_l1_runs(log_path, sc.session, 1, timeout=120)
    out["turn1"] = {"add_http": r1["http"], "l1_run_waited_s": w1,
                    "log": log_since(log_path, start, ["Threshold reached", "Warmup", "Timer fired", "extract complete", "l1-empty"])}
    print(f"turn 1: add={r1['http']} L1 run after {w1}s")
    for l in out["turn1"]["log"]:
        print("   ", l[:200])

    # ── 2. turn 2 → below threshold, wait for the idle timer ──
    start = line_count(log_path)
    t_add = time.time()
    r2 = add_turn(sc, *T2)
    out["turn2"] = {"add_http": r2["http"], "atoms_right_after_add": (count_l1(sc).get("data") or {}).get("total")}
    print(f"turn 2: add={r2['http']} atoms now={out['turn2']['atoms_right_after_add']} (threshold not reached, waiting for idle timer)")
    w2, runs2 = wait_l1_runs(log_path, sc.session, 2, timeout=120)
    out["turn2"].update({
        "idle_l1_run_waited_s": w2,
        "wall_clock_since_add_s": round(time.time() - t_add, 1),
        "log": log_since(log_path, start, ["count=", "Timer fired", "L1_idle", "extract complete", "l1-empty", "idle"]),
    })
    print(f"turn 2: idle-triggered L1 run after {w2}s")
    for l in out["turn2"]["log"]:
        print("   ", l[:220])
    out["atoms_after_idle_run"] = brief_atoms(query_l1(sc, limit=50), 20)
    for a in out["atoms_after_idle_run"]:
        print(f"   [{a['type']}] {a['content']}")

    # ── 3. L2 scene, then L3 persona ──
    start = line_count(log_path)
    t_l2 = time.time()
    w3, entries = wait_for(lambda: (scenario_ls(sc).get("data") or {}).get("entries") or None, timeout=180)
    out["l2"] = {"waited_s": w3, "entries": entries, "files": {}}
    print(f"\nL2: {len(entries or [])} entr(y/ies) after {w3}s")
    for e in entries or []:
        if e.get("path", "").endswith("/"):
            continue
        rd = scenario_read(sc, e["path"])
        out["l2"]["files"][e["path"]] = (rd.get("data") or {}).get("content")
        print(f"  {e['path']}\n    {str(out['l2']['files'][e['path']])[:600]!r}")
    w4, persona = wait_for(lambda: (core_read(sc).get("data") or {}).get("content") or None, timeout=240)
    out["l3"] = {"waited_s": w4, "persona": persona}
    print(f"\nL3 persona after {w4}s:\n{persona}")
    out["l2_l3_log"] = log_since(log_path, start, ["Timer fired", "L2", "L3", "extractor]", "persona", "scene_blocks", "extract() completed"])
    path = save(f"exp8_idle_l2_l3_{args.tag}.json", out)
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    main()
