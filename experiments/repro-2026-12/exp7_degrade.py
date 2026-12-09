#!/usr/bin/env python3
"""Experiment 7 — degradation: what happens when the embedding service fails?

Runs against the gateway with semantic recall enabled and uses the fault
injection switch of embedding_server.py (`POST /admin/mode`):
    ok      normal
    error   HTTP 500 for every /v1/embeddings
    timeout sleeps past the gateway's embedding timeout

Part A (recall): keyword queries must keep working, vector-only queries must
return nothing, and nothing may hang past the configured timeout.
Part B (write): a new fact written while the embedding service is down must
still be extracted and searchable by keyword; once the service is back the
same card becomes reachable by semantic query too.

Run:  TDAI_BASE=http://127.0.0.1:8421 python exp7_degrade.py --tag hybrid
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import (Scope, add_turn, search_l1, query_l1, count_l1, save, brief_atoms,  # noqa: E402
                 line_count, wait_l1_runs)

EMBED_ADMIN = os.environ.get("EMBED_ADMIN", "http://127.0.0.1:18080/admin/mode")
EMBED_HEALTH = os.environ.get("EMBED_HEALTH", "http://127.0.0.1:18080/health")


def set_mode(mode):
    req = urllib.request.Request(EMBED_ADMIN, data=json.dumps({"mode": mode}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def embed_health():
    try:
        with urllib.request.urlopen(EMBED_HEALTH, timeout=5) as r:
            return json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def probe(sc, q):
    r = search_l1(sc, q, limit=5)
    items = ((r.get("data") or {}).get("items") or [])
    return {"query": q, "hits": len(items), "top_score": items[0].get("score") if items else None, "ms": r["ms"]}


def log_grep(log_path, start_line, patterns):
    out = []
    if not os.path.exists(log_path):
        return out
    with open(log_path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= start_line and any(p in line for p in patterns):
                out.append(line.strip())
    return out[-40:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="hybrid")
    args = ap.parse_args()
    log_path = os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")
    out = {"tag": args.tag, "embed_health_before": embed_health(), "recall": [], "write": []}

    # ── Part A: recall with a healthy / failing / hanging embedding service ──
    sc = Scope("e3", "a1", "u1", "e3-s1")  # holds the "不能吃辣" card from exp3
    for mode in ("ok", "error", "timeout", "ok"):
        set_mode(mode)
        time.sleep(0.3)
        start = line_count(log_path)
        rows = [probe(sc, q) for q in ("辣", "忌口", "spicy food")]
        logs = log_grep(log_path, start, ["Embedding search failed", "hybrid-vec", "hybrid-fts", "Embedding API error", "AbortError", "aborted"])
        out["recall"].append({"mode": mode, "probes": rows, "log": logs})
        print(f"[recall] mode={mode:8s} " + " | ".join(f"{r['query']}:{r['hits']} ({r['ms']}ms)" for r in rows))
        for l in logs[-4:]:
            print("      " + l[:220])
    set_mode("ok")

    # ── Part B: write while the embedding service is down ──
    # one session per fact, so that the warm-up threshold (1) fires immediately
    w = Scope("e7", "a1", "u1", "e7-s1")
    for n, (mode, (u, a), q, q_sem) in enumerate((
        ("error", ("我每天下午三点喝一杯美式咖啡。", "好的，每天下午三点一杯美式咖啡。"), "咖啡", "提神"),
        ("ok", ("我周末喜欢去爬山。", "好的，周末爬山。"), "爬山", "户外运动"),
    ), 1):
        w = Scope("e7", "a1", "u1", f"e7-s{n}")
        set_mode(mode)
        start = line_count(log_path)
        r = add_turn(w, u, a)
        waited, runs = wait_l1_runs(log_path, w.session, 1, timeout=120)
        time.sleep(1.0)
        logs = log_grep(log_path, start, ["l1-dedup", "l1-writer", "Embedding", "embedding", "vec-dual-write", "L1-upsert"])
        row = {
            "mode": mode,
            "session": w.session,
            "user": u,
            "add_http": r["http"],
            "waited_s": waited,
            "keyword_probe": probe(w, q),
            "semantic_probe": probe(w, q_sem),
            "atoms": brief_atoms(query_l1(w, limit=50), 20),
            "log": logs,
        }
        out["write"].append(row)
        print(f"\n[write] mode={mode:8s} add={r['http']} waited={waited}s keyword={row['keyword_probe']} semantic={row['semantic_probe']}")
        for l in logs[-10:]:
            print("      " + l[:240])

    set_mode("ok")
    time.sleep(0.5)

    # ── Part C: after recovery, is the card written during the outage back-filled? ──
    outage = Scope("e7", "a1", "u1", "e7-s1")
    healthy = Scope("e7", "a1", "u1", "e7-s2")
    out["after_recovery"] = {
        "outage_card_semantic_提神": probe(outage, "提神"),
        "outage_card_keyword_咖啡": probe(outage, "咖啡"),
        "healthy_card_semantic_户外运动": probe(healthy, "户外运动"),
        "healthy_card_keyword_爬山": probe(healthy, "爬山"),
    }
    print("\n[after recovery]", json.dumps(out["after_recovery"], ensure_ascii=False))
    out["embed_health_after"] = embed_health()
    path = save(f"exp7_degrade_{args.tag}.json", out)
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    main()
