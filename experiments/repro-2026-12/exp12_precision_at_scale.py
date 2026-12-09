#!/usr/bin/env python3
"""Experiment 12 — precision at scale: with 12 cards in one scope, what does a
recall of 5 actually inject?

exp3/exp6 showed that the v3 retrieval path has no relevance floor: the vector
side always returns its top-K nearest neighbours. With only 1-3 cards that just
means "everything is injected". This experiment asks the question at a realistic
size: seed 12 unrelated facts (one per session, so the warm-up threshold 1 fires
for each), then recall 5 cards for three queries that are relevant to exactly one
fact and three that are relevant to none.

Labelling rule (deterministic, stated in the JSON): every fact owns a keyword
set; a returned card is `relevant` to a query iff its content contains any
keyword of that query's target fact. Queries with no target fact have an empty
keyword set, so every returned card counts as `irrelevant`.

Run:  TDAI_BASE=http://127.0.0.1:8420 python exp12_precision_at_scale.py --tag bm25
      TDAI_BASE=http://127.0.0.1:8421 python exp12_precision_at_scale.py --tag hybrid
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib import Scope, add_turn, count_l1, query_l1, search_l1, save, brief_atoms  # noqa: E402

FACTS = [
    ("pnpm", ["pnpm", "npm", "包管理器"], "我们项目的包管理器统一用 pnpm，不要用 npm。", "好的，包管理器用 pnpm。"),
    ("coffee", ["美式", "咖啡"], "我每天下午三点喝一杯美式咖啡。", "明白，每天下午三点一杯美式咖啡。"),
    ("running", ["跑步", "起床", "睡觉", "作息"], "我习惯早上 6 点起床跑步，晚上 11 点前睡觉。", "好的，我记住了您的作息。"),
    ("comments", ["注释"], "代码注释一律写中文。", "明白，注释写中文。"),
    ("commits", ["提交"], "提交记录必须以中文动词开头。", "好的，提交记录以中文动词开头。"),
    ("docs", ["Markdown", "Word"], "文档统一用 Markdown 格式，不要用 Word。", "明白，文档用 Markdown。"),
    ("staging", ["staging"], "测试环境用的是 staging 分支。", "好的，测试环境用 staging 分支。"),
    ("spicy", ["辣"], "我完全不能吃辣，对辣味食物有严格禁忌。", "好的，我记住了：您不能吃辣。"),
    ("python", ["Python", "3.11"], "我主力开发语言是 Python，版本固定在 3.11。", "明白，Python 3.11。"),
    ("editor", ["VS Code", "JetBrains"], "我习惯用 VS Code，字体是 JetBrains Mono。", "好的，VS Code + JetBrains Mono。"),
    ("standup", ["站会"], "每天上午 10 点有 15 分钟的站会。", "明白，每天上午 10 点站会。"),
    ("database", ["PostgreSQL"], "线上数据库用的是 PostgreSQL 15。", "好的，线上数据库用 PostgreSQL 15。"),
]

QUERIES = [
    ("项目里用什么包管理器？", "pnpm"),
    ("下午想提提神，喝点什么好？", "coffee"),
    ("明早的锻炼安排在几点？", "running"),
    ("帮我订一张去上海的机票", None),
    ("解释一下 Raft 共识算法", None),
    ("今天股市怎么样", None),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="bm25")
    ap.add_argument("--user", default="u1")
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args()

    sc = Scope("e12", "a1", args.user, "e12-s1")
    out = {"tag": args.tag, "scope": sc.__dict__, "facts": [{"id": f[0], "keywords": f[1], "text": f[2]} for f in FACTS],
           "label_rule": "a returned card is relevant to a query iff its content contains any keyword of the query's target fact; "
                         "queries without a target fact have no keywords, so every returned card is irrelevant",
           "seeds": []}

    # ── seed: one fact per session (warm-up threshold 1 fires immediately) ──
    for i, (fid, _kw, u, a) in enumerate(FACTS, 1):
        s = Scope("e12", "a1", args.user, f"e12-s{i:02d}")
        r = add_turn(s, u, a)
        out["seeds"].append({"fact": fid, "session": s.session, "http": r["http"], "ms": r["ms"]})
    print(f"seeded {len(FACTS)} turns; waiting for 12 cards ...")

    t0 = time.time()
    total = 0
    while time.time() - t0 < args.timeout:
        total = (count_l1(sc).get("data") or {}).get("total") or 0
        if total >= len(FACTS):
            break
        time.sleep(2)
    out["waited_s"] = round(time.time() - t0, 1)
    cards = brief_atoms(query_l1(sc, limit=100), 100)
    out["cards_total"] = total
    out["cards"] = cards
    print(f"cards in scope: {total} (waited {out['waited_s']}s)")
    for c in cards:
        print(f"  [{c['type']}] {c['content']}")

    # ── recall 5 for each query ──
    out["queries"] = []
    for q, target in QUERIES:
        r = search_l1(sc, q, limit=5)
        items = ((r.get("data") or {}).get("items") or [])
        kws = next((f[1] for f in FACTS if f[0] == target), [])
        rows = []
        for it in items:
            content = it.get("content") or ""
            hit_kw = [k for k in kws if k.lower() in content.lower()]
            rows.append({"id": it.get("id"), "score": it.get("score"), "content": content,
                         "label": "relevant" if hit_kw else "irrelevant", "matched_keywords": hit_kw})
        rel = sum(1 for x in rows if x["label"] == "relevant")
        irr = len(rows) - rel
        row = {
            "query": q, "target_fact": target, "keywords": kws, "ms": r["ms"],
            "returned": len(rows), "relevant": rel, "irrelevant": irr,
            "empty_slots": 5 - len(rows), "precision_at_5": round(rel / 5, 3),
            "items": rows,
        }
        out["queries"].append(row)
        print(f"\nQ: {q}  (target={target}) -> returned={len(rows)} relevant={rel} irrelevant={irr} "
              f"empty={5 - len(rows)} P@5={row['precision_at_5']}")
        for x in rows:
            print(f"   {x['label']:<10} score={x['score']!s:<22} {x['content'][:60]}")

    rel_q = [q for q in out["queries"] if q["target_fact"]]
    irr_q = [q for q in out["queries"] if not q["target_fact"]]
    out["summary"] = {
        "relevant_queries_mean_precision_at_5": round(sum(q["precision_at_5"] for q in rel_q) / len(rel_q), 3),
        "relevant_queries_total_irrelevant_slots": sum(q["irrelevant"] for q in rel_q),
        "irrelevant_queries_total_returned": sum(q["returned"] for q in irr_q),
        "irrelevant_queries_total_irrelevant_slots": sum(q["irrelevant"] for q in irr_q),
        "irrelevant_queries_total_empty_slots": sum(q["empty_slots"] for q in irr_q),
    }
    print("\nsummary:", out["summary"])
    path = save(f"exp12_precision_{args.tag}.json", out)
    print(f"saved -> {path}")


if __name__ == "__main__":
    main()
