#!/usr/bin/env python3
"""Experiment 11 — the legacy v1 `/capture` + `/recall` path.

The article's claims about recall (5 s timeout, 0.3 score threshold, the
"small corpus" fallback that bypasses the threshold, RRF) all live in
`src/core/hooks/auto-recall.ts`, which is only reachable through the v1
compatibility endpoints `POST /capture` and `POST /recall` (the v3 data plane
uses a different, threshold-free implementation — see exp3/exp6).

IMPORTANT (store split): the v1 endpoints use the core's singleton store
(<dataDir>/vectors.db, tdai-core.ts:388-401 / 425-443) while the pipeline runner
uses the pooled per-instance store (<dataDir>/instances/<instanceId>/vectors.db,
store-pool.ts:488-495, server.ts:~3040-3060). The two only coincide when the
gateway runs with instance id "default" (TDAI_INSTANCE_ID=default), otherwise
/capture writes L0 into a file the L1 runner never reads. `session_id` is NOT
the reason: the runner queries by session_key (memory-store.ts:722-735).

The script seeds a few unrelated cards first (with a single card in the store
BM25 degenerates and every score is ~1e-6, so the 0.3 threshold would never be
reached), then captures the "不能吃辣" fact and probes /recall. For every probe
it records which branch of auto-recall.ts served the hit, read from the
gateway log:
    above_threshold        "FTS5 found N results (from M raw, threshold=0.3)"
    small_corpus_fallback  "All N results below threshold=0.3 but document set is small"
    filtered_by_threshold  "FTS5 returned 0 results above threshold (from M raw)"
    no_match               "FTS5 unavailable or no results"
    query_too_short        "Query too short for memory search"
    vector_rrf_no_threshold  hybrid path (RRF, the threshold argument is unused)

Run (gateway started with TDAI_INSTANCE_ID=default):
  TDAI_BASE=http://127.0.0.1:8424 python exp11_legacy_recall.py --tag v1bm25 --seed
  TDAI_BASE=http://127.0.0.1:8425 python exp11_legacy_recall.py --tag v1hybrid --seed --embed-timeout
"""
import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import BASE, call, save, line_count  # noqa: E402

SESSION = "v1-main"
EMBED_ADMIN = os.environ.get("EMBED_ADMIN", "http://127.0.0.1:18080/admin/mode")

MAIN = ("我完全不能吃辣，对辣味食物有严格禁忌。", "好的，我记住了：您完全不能吃辣。")
SEEDS = [
    ("我们项目的包管理器统一用 pnpm，不要用 npm。", "好的，包管理器用 pnpm。"),
    ("我每天下午三点喝一杯美式咖啡。", "明白，每天下午三点一杯美式咖啡。"),
    ("我习惯早上 6 点起床跑步，晚上 11 点前睡觉。", "好的，我记住了您的作息。"),
    ("代码注释一律写中文。", "明白，注释写中文。"),
    ("提交记录必须以中文动词开头。", "好的，提交记录以中文动词开头。"),
    ("文档统一用 Markdown 格式，不要用 Word。", "明白，文档用 Markdown。"),
    ("测试环境用的是 staging 分支。", "好的，测试环境用 staging 分支。"),
]
PROBES = ["辣", "不能吃辣", "忌口", "川菜", "spicy food", "你能吃吗", "pnpm", "用户"]


def set_mode(mode):
    req = urllib.request.Request(EMBED_ADMIN, data=json.dumps({"mode": mode}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def log_since(path, start, patterns=("recall]", "Recall ", "keyword-fts", "embedding-search", "hybrid")):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i >= start and any(p in line for p in patterns):
                out.append(line.strip())
    return out


def classify(lines):
    blob = "\n".join(lines)
    if "Query too short" in blob:
        return "query_too_short"
    if "document set is small" in blob:
        return "small_corpus_fallback"
    if "FTS5 found" in blob and "raw, threshold" in blob:
        return "above_threshold"
    if "0 results above threshold" in blob:
        return "filtered_by_threshold"
    if "Hybrid search found" in blob:
        return "hybrid_rrf_no_threshold"
    if "Hybrid: embedding part failed" in blob:
        return "hybrid_embedding_failed_keyword_empty" if "both strategies returned 0" in blob else "hybrid_keyword_only"
    if "[hybrid]" in blob or "RRF" in blob or "embedding-search" in blob:
        return "vector_rrf_no_threshold"
    if "FTS5 unavailable or no results" in blob:
        return "no_match"
    return "unknown"


def raw_scores(lines):
    out = []
    for l in lines:
        if "FTS5 raw results" in l:
            out.append(l.split("FTS5 raw results", 1)[1].strip())
    return out


def wait_l1_run(path, session, timeout=120):
    t0 = time.time()
    # the trailing space keeps "v1-x" from matching "v1-x-seed-1"
    needle = f"sessionKey={session} "
    while time.time() - t0 < timeout:
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if needle in line and ("extract complete" in line or "l1-empty" in line):
                        return round(time.time() - t0, 1), line.strip()
        time.sleep(0.5)
    return None, None


def recall(query, session):
    r = call("/recall", {"query": query, "session_key": session}, timeout=60)
    b = r.get("body") or {}
    return {"query": query, "http": r["http"], "ms": r["ms"], "strategy": b.get("strategy"),
            "memory_count": b.get("memory_count"), "code": b.get("code"), "message": b.get("message"),
            "context_chars": len(b.get("context") or ""), "context": b.get("context") or ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="v1bm25")
    ap.add_argument("--session", default=SESSION)
    ap.add_argument("--session-id", default=None, help="optional session_id for /capture (not required)")
    ap.add_argument("--seed", action="store_true", help="capture the unrelated seed facts first")
    ap.add_argument("--ts-offset-ms", type=int, default=2000,
                    help="message timestamps are sent this far ahead of now so the first-capture cursor floor is passed")
    ap.add_argument("--skip-capture", action="store_true")
    ap.add_argument("--embed-timeout", action="store_true")
    ap.add_argument("--log", default=None)
    args = ap.parse_args()
    session = args.session
    log_path = args.log or os.environ.get("GATEWAY_LOG", f"/tmp/tdb_gateway_{args.tag}.log")
    out = {"tag": args.tag, "base": BASE, "session": session, "session_id": args.session_id,
           "seeds": [], "probes": [], "note": "v1 endpoints need TDAI_INSTANCE_ID=default to share the store with the pipeline"}

    def capture(sess, turn):
        # Explicit message timestamps: for a session's FIRST capture the cursor floor is
        # pluginStartTimestamp (= Date.now() when the handler runs) and the filter is a
        # strict `timestamp > cursor` (l0-recorder.ts:167-172). Messages without a
        # timestamp get Date.now() at extraction time, so a request that finishes inside
        # the same millisecond loses the whole turn (observed: "Incremental filter: 2 total
        # → 0 new", l0=0, yet the pipeline is still notified). Sending a timestamp a little
        # ahead of the floor makes the capture deterministic.
        ts = int(time.time() * 1000) + args.ts_offset_ms
        body = {
            "user_content": turn[0],
            "assistant_content": turn[1],
            "session_key": sess,
            "messages": [
                {"role": "user", "content": turn[0], "timestamp": ts},
                {"role": "assistant", "content": turn[1], "timestamp": ts},
            ],
        }
        if args.session_id:
            body["session_id"] = args.session_id
        r = call("/capture", body)
        w, line = wait_l1_run(log_path, sess)
        return {"session": sess, "http": r["http"], "body": r["body"], "l1_run_waited_s": w, "l1_log": line}

    if args.seed and not args.skip_capture:
        for i, turn in enumerate(SEEDS, 1):
            row = capture(f"{session}-seed-{i}", turn)
            out["seeds"].append(row)
            print(f"seed {i}: capture={row['http']} l0={row['body'].get('l0_recorded')} L1 run after {row['l1_run_waited_s']}s :: {str(row['l1_log'])[-90:]}")

    if not args.skip_capture:
        row = capture(session, MAIN)
        out["capture"] = row
        print(f"main: capture={row['http']} L1 run after {row['l1_run_waited_s']}s :: {str(row['l1_log'])[-110:]}")

    for q in PROBES:
        start = line_count(log_path)
        row = recall(q, session)
        lines = log_since(log_path, start)
        row["path"] = classify(lines)
        row["fts_raw"] = raw_scores(lines)
        row["log"] = lines[-14:]
        out["probes"].append(row)
        print(f"  /recall {q:<10} -> memory_count={row['memory_count']} strategy={row['strategy']} "
              f"context={row['context_chars']} chars ({row['ms']}ms) path={row['path']}")

    # what is inside `context`? (the v1 response only carries appendSystemContext)
    sample = next((p for p in out["probes"] if p["query"] == "不能吃辣"), out["probes"][0])
    c = sample["context"]
    out["context_composition"] = {
        "chars": len(c),
        "has_user_persona": "<user-persona>" in c,
        "has_scene_navigation": "Scene Navigation" in c,
        "has_memory_tools_guide": "memory-tools-guide" in c,
        "has_relevant_memories_block": "<relevant-memories>" in c,
    }
    print("context composition:", out["context_composition"])

    if args.embed_timeout:
        print("\n-- embedding service hangs (sleeps 30s); recall.timeoutMs is 5000 --")
        set_mode("timeout")
        try:
            for q in ("不能吃辣", "忌口"):
                start = line_count(log_path)
                row = recall(q, session)
                row["embed_mode"] = "timeout"
                row["log"] = log_since(log_path, start)[-14:]
                out["probes"].append(row)
                print(f"  /recall {q:<10} -> {row['ms']}ms memory_count={row['memory_count']} "
                      f"code={row['code']} message={row['message']!r}")
        finally:
            set_mode("ok")
        start = line_count(log_path)
        row = recall("不能吃辣", session)
        row["embed_mode"] = "ok"
        row["path"] = classify(log_since(log_path, start))
        out["probes"].append(row)
        print(f"  /recall 不能吃辣 (recovered) -> {row['ms']}ms memory_count={row['memory_count']} "
              f"strategy={row['strategy']} path={row['path']}")

    path = save(f"exp11_legacy_recall_{args.tag}.json", out)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()
