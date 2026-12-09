#!/usr/bin/env python3
"""Experiment 10 — the task map (context offload) end to end.

The offload server is mounted on the same gateway under /v2/offload/*:
    POST /v2/offload/ingest     tool_pairs -> pending.jsonl, enqueue L1 (summaries)
                                prompt     -> boundary, enqueue L1.5 (task judgment)
    POST /v2/offload/query-mmd  return the Mermaid task graph(s)
    POST /v2/offload/compact    replace tool results by summaries, inject the graph

This script plays the client: it ingests six tool call/result pairs of a
debugging session, sends the user prompt that starts the task, waits for the
graph, then asks for a compaction at a 60 % context ratio and prints what the
model would see afterwards.

Run:  TDAI_BASE=http://127.0.0.1:8420 python exp10_offload_taskmap.py --tag bm25
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import call, save  # noqa: E402

SESSION = "off-exp1"

LOGIN_TS = """import { Pool } from "../db/pool";
import { verifyPassword } from "./password";

export async function login(username: string, password: string) {
  const pool = Pool.getInstance();
  const rows = await pool.query("SELECT id, password_hash, status FROM users WHERE username = $1", [username]);
  if (rows.length === 0) throw new Error("user not found");
  const user = rows[0];
  if (user.status !== "active") throw new Error("user disabled");
  const ok = await verifyPassword(password, user.password_hash);
  if (!ok) throw new Error("bad password");
  return { id: user.id, username };
}
""" + ("// padding line to make the tool result long enough to be worth offloading\n" * 40)

POOL_TS = """import { Client } from "pg";

export class Pool {
  private static instance: Pool;
  private client: Client | null = null;
  static getInstance(): Pool {
    if (!Pool.instance) Pool.instance = new Pool();
    return Pool.instance;
  }
  async query(sql: string, params: unknown[]) {
    if (!this.client) this.client = new Client({ connectionString: process.env.DATABASE_URL });
    await this.client.connect();
    return this.client.query(sql, params);
  }
}
""" + ("// padding line to make the tool result long enough to be worth offloading\n" * 40)

TEST_FAIL = """FAIL  tests/login.test.ts (12.3 s)
  ● login › returns 200 for valid credentials

    TypeError: Cannot read properties of undefined (reading 'status')
      at login (src/auth/login.ts:9:38)
      at Object.<anonymous> (tests/login.test.ts:21:5)

Tests:  1 failed, 4 passed, 5 total
"""

TEST_PASS = """PASS  tests/login.test.ts (9.8 s)
  ✓ login › returns 200 for valid credentials (31 ms)
  ✓ login › returns 401 for bad password (12 ms)
  ✓ login › returns 403 for disabled user (14 ms)

Tests:  5 passed, 5 total
"""

DIFF = """--- a/src/auth/login.ts
+++ b/src/auth/login.ts
@@ -7,9 +7,10 @@ export async function login(username: string, password: string) {
   const pool = Pool.getInstance();
-  const rows = await pool.query("SELECT id, password_hash, status FROM users WHERE username = $1", [username]);
+  const rows = await pool.query(
+    "SELECT id, password_hash, status FROM users WHERE username = $1", [username]);
   if (rows.length === 0) throw new Error("user not found");
-  const user = rows[0];
+  const user = rows.rows[0];
   if (user.status !== "active") throw new Error("user disabled");
"""

GREP = """src/auth/login.ts:9:  if (user.status !== "active") throw new Error("user disabled");
src/auth/login.ts:10:  const ok = await verifyPassword(password, user.password_hash);
tests/login.test.ts:21:    const res = await login("alice", "secret");
"""

PAIRS = [
    ("grep", "tc_1", {"pattern": "login", "path": "src"}, GREP, "2026-12-09T15:30:01Z", 120),
    ("read", "tc_2", {"path": "src/auth/login.ts"}, LOGIN_TS, "2026-12-09T15:30:05Z", 35),
    ("bash", "tc_3", {"cmd": "npx jest tests/login.test.ts"}, TEST_FAIL, "2026-12-09T15:30:20Z", 12300),
    ("read", "tc_4", {"path": "src/db/pool.ts"}, POOL_TS, "2026-12-09T15:30:40Z", 28),
    ("edit", "tc_5", {"path": "src/auth/login.ts", "oldText": "const user = rows[0];", "newText": "const user = rows.rows[0];"}, DIFF, "2026-12-09T15:31:02Z", 15),
    ("bash", "tc_6", {"cmd": "npx jest tests/login.test.ts"}, TEST_PASS, "2026-12-09T15:31:30Z", 9800),
]

PROMPT = "登录接口 /login 返回 500，帮我定位并修复。"


def wait_until(pred, timeout, interval=1.0):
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
    ap.add_argument("--tag", default="bm25")
    ap.add_argument("--session", default=SESSION)
    ap.add_argument("--resume", action="store_true", help="skip ingest, only query the graph and compact")
    ap.add_argument("--ratios", default="0.6,0.9", help="context ratios for successive compaction calls")
    ap.add_argument("--context-window", type=int, default=10000)
    args = ap.parse_args()
    session = args.session
    out = {"tag": args.tag, "session": session}

    if not args.resume:
        # ── 1. ingest tool pairs (6 >= forceTriggerThreshold 4 -> L1) ──
        r = call("/v2/offload/ingest", {
            "session_id": session,
            "tool_pairs": [
                {"tool_name": n, "tool_call_id": cid, "params": p, "result": res, "timestamp": ts, "duration_ms": d}
                for n, cid, p, res, ts, d in PAIRS
            ],
        })
        out["ingest_pairs"] = {"http": r["http"], "ms": r["ms"], "body": r["body"]}
        print(f"ingest tool_pairs: http={r['http']} ({r['ms']}ms)")

        # ── 2. ingest the prompt that starts the task (L1.5) ──
        r = call("/v2/offload/ingest", {
            "session_id": session,
            "prompt": PROMPT,
            "recent_messages": [{"role": "user", "content": "早上好，帮我看个问题。"}, {"role": "assistant", "content": "好的，请说。"}],
        })
        out["ingest_prompt"] = {"http": r["http"], "ms": r["ms"], "body": r["body"]}
        print(f"ingest prompt: http={r['http']} ({r['ms']}ms)")

    # ── 3. wait for the task graph (L1.5 creates an empty placeholder, L2 fills it) ──
    def graph_ready():
        data = call("/v2/offload/query-mmd", {"session_id": session}).get("data") or {}
        mmds = data.get("mmds") or []
        return mmds if any(m.get("content") for m in mmds) else None

    waited, mmd = wait_until(graph_ready, 240)
    out["query_mmd"] = {"waited_s": waited, "data": mmd}
    print(f"\nquery-mmd after {waited}s: {len(mmd or [])} graph(s)")
    for m in mmd or []:
        print(f"--- {m['filename']} (version {m['version']}) ---")
        print(m["content"])

    # ── 4. compaction: first at a mild ratio, then at an aggressive one ──
    messages = [{"role": "user", "content": PROMPT}]
    for n, cid, p, res, ts, d in PAIRS:
        messages.append({
            "role": "assistant",
            "content": f"调用 {n}",
            "tool_calls": [{"id": cid, "type": "function", "function": {"name": n, "arguments": json.dumps(p, ensure_ascii=False)}}],
        })
        messages.append({"role": "tool", "tool_call_id": cid, "name": n, "content": res})
    messages.append({"role": "assistant", "content": "已修复：pool.query 返回的是 Result 对象，需要取 rows[0]。"})
    out["compaction_calls"] = []
    for ratio in [float(x) for x in args.ratios.split(",") if x.strip()]:
        before_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
        before_count = len(messages)
        total_tokens = int(args.context_window * ratio)
        r = call("/v2/offload/compact", {
            "session_id": session,
            "messages": messages,
            "ratio": ratio,
            "context_window": args.context_window,
            "total_tokens": total_tokens,
        }, timeout=300)
        data = r.get("data") or {}
        after = data.get("messages") or messages
        after_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in after)
        out["compaction_calls"].append({
            "ratio": ratio, "context_window": args.context_window, "client_total_tokens": total_tokens,
            "http": r["http"], "ms": r["ms"], "report": data.get("report"),
            "messages_before": before_count, "messages_after": len(after),
            "chars_before": before_chars, "chars_after": after_chars,
            "messages": after,
        })
        print(f"\ncompact @ ratio={ratio}: http={r['http']} ({r['ms']}ms)")
        print("report:", json.dumps(data.get("report"), ensure_ascii=False))
        print(f"messages: {before_count} -> {len(after)}; chars: {before_chars} -> {after_chars}")
        for m in after:
            role = m.get("role")
            if role == "tool":
                print(f"  [tool {m.get('tool_call_id')}] {str(m.get('content'))[:400]!r}")
            elif m.get("_mmdContextMessage") or m.get("_mmdInjection"):
                print(f"  [mmd:{m.get('_mmdContextMessage') or 'history'}] {str(m.get('content'))[:900]!r}")
            else:
                print(f"  [{role}] {str(m.get('content'))[:160]!r}")
        messages = after  # the client keeps the compacted history for the next turn

    path = save(f"exp10_offload_taskmap_{args.tag}{'_resume' if args.resume else ''}.json", out)
    print(f"\nsaved -> {path}")


if __name__ == "__main__":
    main()
