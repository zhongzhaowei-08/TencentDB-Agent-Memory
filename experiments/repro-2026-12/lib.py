#!/usr/bin/env python3
"""Shared helpers for the TencentDB Agent Memory reproduction experiments.

Everything talks to the standalone MemoryCore Gateway over its public v3 data
plane (the same thing an adapter/SDK does), so the experiments observe the real
write → extract → index → recall chain instead of internal functions.

Env:
    TDAI_BASE            gateway base URL (default http://127.0.0.1:8420)
    TDAI_SERVICE_ID      value of the mandatory x-tdai-service-id header
    TDAI_GATEWAY_API_KEY Bearer token (the v2/v3 router rejects an empty token
                         even when the gateway itself has no apiKey configured)
"""
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

BASE = os.environ.get("TDAI_BASE", "http://127.0.0.1:8420")
SERVICE_ID = os.environ.get("TDAI_SERVICE_ID", "exp")
API_KEY = os.environ.get("TDAI_GATEWAY_API_KEY", "exp-local")
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")


@dataclass
class Scope:
    """team / agent / user / session isolation keys (v3 requires the first three)."""

    team: str
    agent: str
    user: str
    session: str

    def iso(self):
        return {"team_id": self.team, "agent_id": self.agent, "user_id": self.user}


def call(path, body=None, base=None, timeout=120, method="POST"):
    url = (base or BASE) + path
    req = urllib.request.Request(
        url,
        data=json.dumps(body or {}).encode("utf-8"),
        method=method,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
            "x-tdai-service-id": SERVICE_ID,
        },
    )
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw, code = r.read().decode("utf-8"), r.status
    except urllib.error.HTTPError as e:
        raw, code = e.read().decode("utf-8"), e.code
    except Exception as e:  # noqa: BLE001 - network errors are part of the experiments
        return {"http": 0, "ms": round((time.time() - t) * 1000, 1), "body": {"error": str(e)}, "data": None}
    dt = (time.time() - t) * 1000
    try:
        obj = json.loads(raw)
    except Exception:  # noqa: BLE001
        obj = {"_raw": raw[:500]}
    data = obj.get("data") if isinstance(obj, dict) else None
    return {"http": code, "ms": round(dt, 1), "body": obj, "data": data}


# ── L0 ──────────────────────────────────────────────────────────────────────
def add_turn(scope: Scope, user_text: str, assistant_text: str):
    return call("/v3/conversation/add", {
        **scope.iso(),
        "session_id": scope.session,
        "messages": [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        ],
    })


def query_l0(scope: Scope, limit=100):
    return call("/v3/conversation/query", {**scope.iso(), "session_id": scope.session, "limit": limit})


def count_l0(scope: Scope):
    return call("/v3/conversation/count", {**scope.iso(), "session_id": scope.session})


def search_l0(scope: Scope, query, limit=5):
    return call("/v3/conversation/search", {**scope.iso(), "query": query, "limit": limit})


# ── L1 ──────────────────────────────────────────────────────────────────────
def search_l1(scope: Scope, query, limit=5):
    return call("/v3/atomic/search", {**scope.iso(), "query": query, "limit": limit})


def query_l1(scope: Scope, limit=100, type_=None):
    body = {**scope.iso(), "limit": limit}
    if type_:
        body["type"] = type_
    return call("/v3/atomic/query", body)


def count_l1(scope: Scope):
    return call("/v3/atomic/count", {**scope.iso()})


# ── L2 / L3 ─────────────────────────────────────────────────────────────────
def scenario_ls(scope: Scope):
    return call("/v3/scenario/ls", {**scope.iso()})


def scenario_read(scope: Scope, path):
    return call("/v3/scenario/read", {**scope.iso(), "path": path})


def core_read(scope: Scope):
    return call("/v3/core/read", {**scope.iso()})


def generation_logs(scope: Scope, layer="l1", limit=50):
    return call("/v3/memory-generation-log/list", {**scope.iso(), "layer": layer, "limit": limit})


# ── polling ─────────────────────────────────────────────────────────────────
def wait_for_l1(scope: Scope, query=None, timeout=180, interval=0.5, min_count=1, quiet=True):
    """Poll L1 until at least `min_count` atoms match `query` (or exist at all).

    Returns (timeline, last_response). `timeline` is a list of
    (seconds_since_start, hit_count, total_count) samples taken on every poll.
    """
    t0 = time.time()
    timeline = []
    last = None
    while time.time() - t0 < timeout:
        el = round(time.time() - t0, 2)
        if query is not None:
            last = search_l1(scope, query)
            hits = len((last.get("data") or {}).get("items") or [])
        else:
            last = query_l1(scope)
            hits = len((last.get("data") or {}).get("items") or [])
        total = (count_l1(scope).get("data") or {}).get("total")
        timeline.append((el, hits, total))
        if hits >= min_count:
            break
        if not quiet:
            print(f"  t={el:6.2f}s hits={hits} total={total}")
        time.sleep(interval)
    return timeline, last


def wait_until(pred, timeout=180, interval=0.5):
    t0 = time.time()
    info = None
    while time.time() - t0 < timeout:
        ok, info = pred()
        if ok:
            return round(time.time() - t0, 2), info
        time.sleep(interval)
    return None, info


# ── gateway log helpers ─────────────────────────────────────────────────────
def line_count(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8", errors="replace") as f:
        return sum(1 for _ in f)


def l1_runs_in_log(path, session, start_line=0):
    """Return the 'extract complete' / 'l1-empty' lines for one session (one per L1 run)."""
    out = []
    if not os.path.exists(path):
        return out
    needle = f"sessionKey={session}"
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i < start_line:
                continue
            if needle in line and ("extract complete" in line or "l1-empty" in line):
                out.append(line.strip())
    return out


def wait_l1_runs(path, session, n, start_line=0, timeout=180, interval=0.5):
    """Wait until the gateway log shows n finished L1 runs for the session."""
    t0 = time.time()
    runs = l1_runs_in_log(path, session, start_line)
    while len(runs) < n and time.time() - t0 < timeout:
        time.sleep(interval)
        runs = l1_runs_in_log(path, session, start_line)
    return (round(time.time() - t0, 1) if len(runs) >= n else None), runs


def save(name, obj):
    os.makedirs(RESULTS, exist_ok=True)
    path = os.path.join(RESULTS, name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    return path


def brief_atoms(resp, n=10):
    items = ((resp or {}).get("data") or {}).get("items") or []
    return [
        {"id": i.get("id"), "type": i.get("type"), "score": i.get("score"), "content": i.get("content"),
         "background": i.get("background"), "version": i.get("version"),
         "created_at": i.get("created_at"), "updated_at": i.get("updated_at")}
        for i in items[:n]
    ]
