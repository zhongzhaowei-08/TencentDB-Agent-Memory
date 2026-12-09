#!/usr/bin/env python3
"""Experiment 3 — retrieval: does a re-phrased question still hit the memory?

Reproduces the article's "第三层：实测检索命中": store one fact ("完全不能吃辣"),
wait for the L1 card, then query with phrasings that share / do not share any
characters with the card. Run it against the BM25-only gateway and against the
gateway with semantic recall enabled and compare.

Run:  TDAI_BASE=http://127.0.0.1:8420 python exp3_retrieval.py --tag bm25
      TDAI_BASE=http://127.0.0.1:8421 python exp3_retrieval.py --tag hybrid
"""
import argparse
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import Scope, add_turn, search_l1, query_l1, count_l1, wait_for_l1, save, brief_atoms  # noqa: E402

USER = "我完全不能吃辣，对辣味食物有严格禁忌。"
ASSISTANT = "好的，我记住了：您完全不能吃辣，对辣味食物有严格禁忌。"

QUERIES = [
    "辣",            # single character that is in the card
    "不能吃辣",       # substring of the card
    "吃辣",          # substring
    "辣味食物",       # substring
    "忌口",          # no shared characters, semantic synonym
    "川菜",          # no shared characters, needs world knowledge
    "spicy food",   # cross-lingual, no shared characters
    "你能吃吗",       # no shared characters, the article's accidental hit
    "火锅",          # related food, no shared characters
    "跑步",          # unrelated control
]

EMBED_URL = os.environ.get("EMBED_URL", "http://127.0.0.1:18080/v1/embeddings")


def cos_sims(card_text, queries):
    """Raw cosine similarity from the local embedding model (diagnostic only)."""
    try:
        body = json.dumps({"model": "probe", "input": [card_text] + queries}).encode()
        req = urllib.request.Request(EMBED_URL, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())["data"]
        vecs = [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]

        def cos(a, b):
            import math
            return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))
        return {q: round(cos(vecs[0], vecs[i + 1]), 4) for i, q in enumerate(queries)}
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="bm25")
    args = ap.parse_args()

    sc = Scope("e3", "a1", "u1", "e3-s1")
    print("add:", add_turn(sc, USER, ASSISTANT)["http"])
    tl, _ = wait_for_l1(sc, "辣", timeout=180, interval=0.5)
    print("first searchable:", next((t for t, h, _ in tl if h), None), "s")

    atoms = brief_atoms(query_l1(sc, limit=100), 10)
    print(f"cards in store: {len(atoms)}")
    for a in atoms:
        print(f"  [{a['type']}] {a['content']}")
    card_text = " ".join(a["content"] for a in atoms)
    sims = cos_sims(card_text, QUERIES)

    rows = []
    for q in QUERIES:
        r = search_l1(sc, q, limit=5)
        items = ((r.get("data") or {}).get("items") or [])
        top = items[0] if items else None
        row = {
            "query": q,
            "hits": len(items),
            "top_score": top.get("score") if top else None,
            "top_content": top.get("content") if top else None,
            "ms": r["ms"],
            "raw_cosine_to_card": sims.get(q) if isinstance(sims, dict) else None,
        }
        rows.append(row)
        print(f"  {q:<12} hits={row['hits']} score={row['top_score']} cos={row['raw_cosine_to_card']} ({row['ms']}ms)")

    out = {
        "tag": args.tag,
        "cards": atoms,
        "queries": rows,
        "hit_queries": [r["query"] for r in rows if r["hits"] > 0],
        "miss_queries": [r["query"] for r in rows if r["hits"] == 0],
    }
    path = save(f"exp3_retrieval_{args.tag}.json", out)
    print(f"\nhit: {out['hit_queries']}\nmiss: {out['miss_queries']}\nsaved -> {path}")


if __name__ == "__main__":
    main()
