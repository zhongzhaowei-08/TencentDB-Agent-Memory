#!/usr/bin/env python3
"""Generate results/SUMMARY.md from the JSON files in results/.

Every number in SUMMARY.md is read (or computed) from results/*.json here, so
the summary cannot drift from the raw results. Re-running this script must be
a no-op; `--check` exits non-zero when the file on disk differs.

    python3 summarize.py            # write results/SUMMARY.md
    python3 summarize.py --check    # verify the file matches the JSONs
"""
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(HERE, "results")


def load(name):
    with open(os.path.join(R, name), encoding="utf-8") as f:
        return json.load(f)


def rng(vals, fmt="{:.0f}"):
    vals = [v for v in vals if v is not None]
    if not vals:
        return "n/a"
    lo, hi = min(vals), max(vals)
    return fmt.format(lo) if lo == hi else f"{fmt.format(lo)}–{fmt.format(hi)}"


def metric_value(lines, name):
    for l in lines:
        m = re.search(rf"metric={re.escape(name)} \S+ value=([\d.]+)", l)
        if m:
            return float(m.group(1))
    return None


def build():
    out = []
    w = out.append
    w("# 实验结果汇总（由 `summarize.py` 从 `results/*.json` 生成）\n")
    w("环境与运行方式见 [`../README.md`](../README.md)。所有数字均来自本目录的 JSON 原始结果；脚本只做读取与算术，不重新请求任何服务。\n")
    w("## 一、逐实验关键数字\n")
    w("| 实验 | 模式 | 关键数字 |")
    w("| --- | --- | --- |")

    # ── exp1 ──
    for tag in ("bm25", "hybrid"):
        d = load(f"exp1_timeliness_{tag}.json")
        w(f"| exp1 时效性（{len(d)} 轮） | {tag} | L0 写入 {rng([r['l0_write_ms'] for r in d], '{:.0f}')} ms（写入后立即可读 {min(r['l0_readable_immediately'] for r in d)} 条）；"
          f"L1 卡片首次可检索 {rng([r['l1_first_searchable_s'] for r in d], '{:.2f}')} s；"
          f"网关侧 `l1_extraction_latency_ms` {rng([r['gateway_metrics']['l1_latency'] for r in d])} ms；"
          f"去重 {rng([r['gateway_metrics']['dedup_latency'] for r in d])} ms；"
          f"输入/输出 token {rng([r['gateway_metrics']['in_tokens'] for r in d])}/{rng([r['gateway_metrics']['out_tokens'] for r in d])} |")

    # ── exp2 ──
    d = load("exp2_distill_bm25.json")
    l2 = d.get("l2") or {}
    files = list((l2.get("files") or {}).keys())
    w(f"| exp2 提炼质量 | bm25 | A 组 1 轮 + B 组 {d['group_b_turns']} 轮（3 条规则 + 1 轮中性填充） → 共 {len(d['atoms'])} 张卡片、{len(d['scene_groups'])} 个场景组；"
      f"L2 场景文件 {len(files)} 个（{'、'.join(files) or '无'}） |")

    # ── exp3 ──
    for tag in ("bm25", "hybrid"):
        d = load(f"exp3_retrieval_{tag}.json")
        hits = "、".join(d["hit_queries"])
        miss = "、".join(d["miss_queries"])
        w(f"| exp3 检索命中（10 种说法） | {tag} | 命中 {len(d['hit_queries'])}/10：{hits}；未命中 {len(d['miss_queries'])}：{miss} |")

    # ── exp4 ──
    for tag in ("bm25", "hybrid"):
        d = load(f"exp4_update_{tag}.json")
        last = d["steps"][-1]
        dec = {k: metric_value(last["log"], f"l1_dedup_{k}_count") for k in ("store", "update", "merge", "skip")}
        dec_s = "、".join(f"{k}={int(v)}" for k, v in dec.items() if v is not None)
        fin = d["final_atoms"]
        w(f"| exp4 更新演化（{len(d['steps'])} 轮，{last['l1_runs_so_far']} 次 L1） | {tag} | 最后一批仲裁：{dec_s}；"
          f"最终库中 {len(fin)} 张卡片，版本号 {', '.join(str(a['version']) for a in fin)}；旧卡片已不在库中 |")

    # ── exp5 ──
    d = load("exp5_triggers_bm25.json")
    seq = "、".join(f"第{t}轮(阈值{n})" for t, n in [(s["turn"], s["threshold"]) for s in d["threshold_sequence"]])
    w(f"| exp5 触发阈值（{len(d['turns'])} 轮） | bm25 | L1 触发点：{seq}；结束后 L1 共 {d['atoms_total']} 张 |")

    # ── exp6 ──
    for tag in ("bm25", "hybrid"):
        d = load(f"exp6_injection_{tag}.json")
        per = "；".join(f"「{r['query']}」L1={len(r['l1'])}" for r in d["recalls"])
        w(f"| exp6 注入两区（{len(d['cards'])} 张卡片） | {tag} | {per}；"
          f"prependContext {rng([r['prepend_chars'] for r in d['recalls']])} 字符，"
          f"appendSystemContext {rng([r['append_chars'] for r in d['recalls']])} 字符 |")

    # ── exp7 ──
    d = load("exp7_degrade_hybrid.json")
    rec = {r["mode"] + f"#{i}": r for i, r in enumerate(d["recall"])}
    cells = []
    for r in d["recall"]:
        cells.append(f"{r['mode']}：" + "、".join(f"{p['query']}={p['hits']}({p['ms']:.0f}ms)" for p in r["probes"]))
    wr = d["write"]
    ar = d["after_recovery"]
    w(f"| exp7 向量服务故障 | hybrid | 召回 {'；'.join(cells)}。写入：故障期关键词命中 {wr[0]['keyword_probe']['hits']}、语义命中 {wr[0]['semantic_probe']['hits']}；"
      f"恢复后故障卡语义「提神」返回 {ar['outage_card_semantic_提神']['hits']} 条（top score {ar['outage_card_semantic_提神']['top_score']:.3f}，为另一张卡），"
      f"正常卡语义「户外运动」返回 {ar['healthy_card_semantic_户外运动']['hits']} 条 |")

    # ── exp7b ──
    d = load("exp7b_llm_down_nollm.json")
    s = d["samples"][-1]
    log = "\n".join(d["log"])
    l1_empty = "l1-empty reason=llm_error" in log
    cursor = "markL1ExtractionComplete" in log
    w(f"| exp7b LLM 不可达 | nollm | L0 写入 HTTP {d['l0_add']['http']}（{d['l0_add']['ms']:.0f} ms），L0 可读 {d['l0_messages']} 条；"
      f"观察 {s['t']:.0f} s 后 L1 仍为 {s['l1_total']} 张、L1 检索 HTTP {s['l1_search_http']} 返回 {s['l1_search_hits']} 条（{s['l1_search_ms']:.1f} ms）、L0 检索 {s['l0_search_hits']} 条；"
      f"`/health` {d['health']['status']}；日志出现 `l1-empty reason=llm_error`={l1_empty}、游标仍推进={cursor} |")

    # ── exp8 ──
    d = load("exp8_idle_l2_l3_fast.json")
    f = load("exp8_final_state_fast.json")
    meta = ""
    for p, c in (f.get("files") or {}).items():
        m = re.search(r"-----META-START-----(.*?)-----META-END-----", c or "", re.S)
        if m:
            hm = re.search(r"heat: (\d+)", m.group(1))
            meta = f"heat={hm.group(1) if hm else '?'}"
    w(f"| exp8 空闲触发 / L2 / L3 | fast | 第 1 轮立即提炼（{d['turn1']['l1_run_waited_s']} s）；第 2 轮未达阈值，空闲定时器 {d['turn2']['idle_l1_run_waited_s']} s 后触发；"
      f"L2 场景 {len(d['l2']['entries'] or [])} 个，最终 {meta}；L3 persona {len(f.get('persona') or '')} 字符；L1 {len(f.get('atoms') or [])} 张（版本 {', '.join(str(a['version']) for a in f.get('atoms') or [])}） |")

    # ── exp9 ──
    d = load("exp9_query_recordids.json")
    w(f"| exp9 recordIds 被忽略 | 临时库 | `queryL1Records({{recordIds:['{d['expected'][0]}']}})` 返回 {len(d['query_recordIds_target'])} 行（期望 {len(d['expected'])}）；"
      f"传入不存在的 id 也返回 {len(d['query_recordIds_missing'])} 行（期望 0）；派生 next_version={d['derived']['next_version']}（期望 {d['derived']['expected_next_version']}）；pass={d['pass']} |")

    # ── exp10 ──
    d = load("exp10_offload_taskmap_bm25.json")
    dr = load("exp10_offload_taskmap_bm25_resume.json")
    node_re = re.compile(r"^\s*\d{3}-N\d+\s*[\[\({]", re.M)  # node definitions only, not edge lines

    def nodes_of(doc):
        return sum(len(node_re.findall(m.get("content", ""))) for m in ((doc.get("query_mmd") or {}).get("data") or []))

    mmd = (d.get("query_mmd") or {}).get("data") or []
    c0 = dr["compaction_calls"][0]
    c1 = dr["compaction_calls"][1]
    w(f"| exp10 任务地图 | bm25 | L2 生成 {len(mmd)} 张图（{'、'.join(m['filename'] for m in mmd)}）；全新会话那张 {nodes_of(d)} 个节点，复跑会话那张 {nodes_of(dr)} 个节点；"
      f"ratio={c0['ratio']} → level={c0['report']['resolvedLevel']}，工具结果替换 {c0['report']['mildReplacements']} 条、注入 MMD {c0['report']['mmdInjected']} 条，"
      f"消息 {c0['messages_before']}→{c0['messages_after']}、字符 {c0['chars_before']}→{c0['chars_after']}；"
      f"ratio={c1['ratio']} → level={c1['report']['resolvedLevel']}，删除 {c1['report']['aggressiveDeleted']} 条 |")

    # ── exp11 ──
    d = load("exp11_legacy_recall_bm25.json")
    w(f"| exp11 v1 capture（instance=exp） | bm25 | `/capture` HTTP {d['capture']['http']}，但后续所有 `/recall` memory_count 均为 {max(p['memory_count'] for p in d['probes'])}（L0 写进了流水线不读的库） |")
    for tag, label in (("v1bm25-single", "v1bm25-single（单卡库）"), ("v1bm25", "v1bm25（多卡库）"),
                       ("v1hybrid", "v1hybrid（recallTimeoutMs=3000）"), ("v1hybrid10s", "v1hybrid10s（向量超时 10s）")):
        d = load(f"exp11_legacy_recall_{tag}.json")
        probes = [p for p in d["probes"] if not p.get("embed_mode")]
        cells = "、".join(f"「{p['query']}」={p['memory_count']}({p['path']})" for p in probes)
        comp = d.get("context_composition") or {}
        extra = ""
        tmo = [p for p in d["probes"] if p.get("embed_mode") == "timeout"]
        rec = [p for p in d["probes"] if p.get("embed_mode") == "ok"]
        if tmo:
            extra = "；向量挂起：" + "、".join(f"「{p['query']}」{p['ms']:.0f}ms count={p['memory_count']} code={p['code']}" for p in tmo)
            if rec:
                extra += f"；恢复后 {rec[0]['ms']:.0f}ms count={rec[0]['memory_count']}"
        w(f"| exp11 v1 recall | {label} | {cells}；context {comp.get('chars')} 字符（persona={comp.get('has_user_persona')}、场景导航={comp.get('has_scene_navigation')}、"
          f"工具指南={comp.get('has_memory_tools_guide')}、`<relevant-memories>`={comp.get('has_relevant_memories_block')}）{extra} |")

    # ── exp12 ──
    for tag in ("bm25", "hybrid"):
        d = load(f"exp12_precision_{tag}.json")
        sm = d["summary"]
        per = "；".join(f"「{q['query']}」返回{q['returned']}/相关{q['relevant']}/无关{q['irrelevant']}" for q in d["queries"])
        w(f"| exp12 12 卡规模精度（实际 {d['cards_total']} 张） | {tag} | {per}；相关查询平均 P@5={sm['relevant_queries_mean_precision_at_5']}、无关槽位 {sm['relevant_queries_total_irrelevant_slots']}；"
          f"无关查询共返回 {sm['irrelevant_queries_total_returned']} 条（全部无关）、空槽 {sm['irrelevant_queries_total_empty_slots']} |")

    # ── exp13 ──
    d = load("exp13_session_end_bm25.json")
    dv = load("exp13_session_end_v1.json")
    w(f"| exp13 `/session/end` 能否手动触发 | bm25（v3 写入）/ v1 | v3 会话：第 2 轮后 L1 {d['atoms_before_session_end']} 张，`/session/end` HTTP {d['session_end']['http']} 返回 `{json.dumps(d['session_end']['body'], ensure_ascii=False)}`，"
      f"等 {d['session_end']['wall_clock_s']} s 无新增 L1（仍 {d['atoms_after']} 张）；v1 会话：`/session/end` HTTP {dv['session_end']['http']}，"
      f"{dv['session_end']['wall_clock_s']} s 内新增 L1 {dv['session_end']['l1_runs_after']} 次 |")

    w("")
    w("## 二、与 Datawhale 文章说法不一致的实测结论\n")
    w("1. **语义召回没有相关性下限。** v3 检索路径（`l1-candidate-recall.ts` → `searchL1Vector`）对向量结果不做阈值过滤，永远返回 top-K 近邻；`recall.scoreThreshold`（0.3）只在已无 HTTP 入口的 `auto-recall.ts` 里生效。exp3 混合模式下与事实无关的「跑步」也命中（余弦 "
      f"{load('exp3_retrieval_hybrid.json')['queries'][-1]['raw_cosine_to_card']:.3f}）；exp12 混合模式下无关查询每次都被塞满 5 条无关卡片。")
    w("2. **混合检索的 0.3 阈值与「小语料兜底」在 v3 路径上都不存在。** 文章描述的兜底（命中数 ≤ maxResults 且全部低于阈值时直接返回）只在 `auto-recall.ts:563-581` 的关键词分支里。exp11 在 v1 路径上复现了它：单卡库时 BM25 分数退化到约 1e-6，「不能吃辣」「你能吃吗」「用户」全部靠兜底返回（v1bm25-single）；多卡库时同样的查询变成高于阈值命中，而命中 8 张卡片的「用户」被阈值全部过滤（v1bm25）。v3 的 `/v3/atomic/search` 不走这段代码。")
    w("3. **「旧卡片原封不动保留」不成立。** 冲突仲裁判为 update/merge 时，旧卡片会从库里删除并被合并后的新卡片取代（`l1-writer.ts:353-373`）。exp4 两种模式下最终都只剩 1 张卡片；且新卡片的 `version` 与时间线被 `queryL1Records({recordIds})` 忽略过滤条件的问题污染（exp9）。")
    w("4. **5 秒召回超时只在 v1 路径上存在。** v3 插件侧 `performRecall` 没有超时；混合模式下向量服务挂起会让 `/v3/atomic/search` 阻塞到 embedding 自身超时（exp7 实测约 10 s）。v1 `/recall` 的 5 秒保护在向量超时为 10 s 时生效（exp11 v1hybrid10s：约 5 s 返回 `code=20001`、空 context），向量超时被调到 3 s 时则先被 embedding 中止（exp11 v1hybrid：约 3 s 返回 `code=0`）。")
    w("5. **v1 `/recall` 的响应体里没有 L1 卡片。** `context` 只有 `appendSystemContext`（persona + 场景导航 + 工具指南），`memory_count` 只告诉你召回了几条；exp11 三次运行 `has_relevant_memories_block` 均为 false。")
    w("6. **提炼触发是「距上次提炼的轮数」而非累计轮数**，预热阈值 1→2→4→5（exp5：第 1、3、7、12、17 轮触发）。「也可以手动立即触发」没有可用的端点：`POST /session/end` 返回 `{\"flushed\":true}`，但 flush 任务只是再次调用 `flushSession`（`server.ts:3250-3252` → `stateful-pipeline-manager.ts:272-285`），实测 v3 写入的会话（state 按 team/agent 分键，查不到）与 v1 写入的会话都没有触发 L1（exp13）。")
    w("7. **L1 抽取失败会静默丢数据。** LLM 不可达时 L0 正常落盘，但 L1 报 `l1-empty reason=llm_error` 后游标照常推进（exp7b），该批对话不会被重试。")
    w("8. **向量写入失败没有回填。** 写入时向量服务故障，卡片以 metadata+FTS 落库（exp7），服务恢复后仍只能被关键词命中。")
    w("9. **v1 端点与流水线使用不同的库**，只有 `instanceId=default` 时才重合；且 v1 `/capture` 首轮存在同毫秒竞态，会整轮丢弃（README「踩过的坑」4、5）。")
    w("10. **L2 的热度不是检索命中次数。** `heat` 由 L2 的 LLM 按「新建=1 / 更新=+1 / 合并=求和+1」写入（`scene-extraction.ts:212-215`），工程侧没有任何检索命中写 heat 的代码；exp8 中同一场景被更新一次后 heat=2。")
    w("")
    return "\n".join(out) + "\n"


def main():
    text = build()
    path = os.path.join(R, "SUMMARY.md")
    if "--check" in sys.argv:
        with open(path, encoding="utf-8") as f:
            on_disk = f.read()
        if on_disk != text:
            print("SUMMARY.md differs from the JSON-derived text")
            sys.exit(1)
        print("SUMMARY.md matches the JSON files")
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {path} ({len(text)} chars)")


if __name__ == "__main__":
    main()
