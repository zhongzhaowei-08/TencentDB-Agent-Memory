# 实验结果汇总（由 `summarize.py` 从 `results/*.json` 生成）

环境与运行方式见 [`../README.md`](../README.md)。所有数字均来自本目录的 JSON 原始结果；脚本只做读取与算术，不重新请求任何服务。

## 一、逐实验关键数字

| 实验 | 模式 | 关键数字 |
| --- | --- | --- |
| exp1 时效性（3 轮） | bm25 | L0 写入 11–23 ms（写入后立即可读 2 条）；L1 卡片首次可检索 2.57–3.10 s；网关侧 `l1_extraction_latency_ms` 2421–2635 ms；去重 2–3 ms；输入/输出 token 1380–1388/281–309 |
| exp1 时效性（3 轮） | hybrid | L0 写入 40–169 ms（写入后立即可读 2 条）；L1 卡片首次可检索 2.61–6.44 s；网关侧 `l1_extraction_latency_ms` 2513–5968 ms；去重 20–38 ms；输入/输出 token 1382–1386/327–402 |
| exp2 提炼质量 | bm25 | A 组 1 轮 + B 组 4 轮（3 条规则 + 1 轮中性填充） → 共 2 张卡片、2 个场景组；L2 场景文件 1 个（项目开发规范与约定.md） |
| exp3 检索命中（10 种说法） | bm25 | 命中 5/10：辣、不能吃辣、吃辣、辣味食物、你能吃吗；未命中 5：忌口、川菜、spicy food、火锅、跑步 |
| exp3 检索命中（10 种说法） | hybrid | 命中 10/10：辣、不能吃辣、吃辣、辣味食物、忌口、川菜、spicy food、你能吃吗、火锅、跑步；未命中 0： |
| exp4 更新演化（7 轮，3 次 L1） | bm25 | 最后一批仲裁：store=0、update=1、merge=0、skip=0；最终库中 1 张卡片，版本号 2；旧卡片已不在库中 |
| exp4 更新演化（7 轮，3 次 L1） | hybrid | 最后一批仲裁：store=0、update=1、merge=0、skip=0；最终库中 1 张卡片，版本号 2；旧卡片已不在库中 |
| exp5 触发阈值（18 轮） | bm25 | L1 触发点：第1轮(阈值1)、第3轮(阈值2)、第7轮(阈值4)、第12轮(阈值5)、第17轮(阈值5)；结束后 L1 共 0 张 |
| exp6 注入两区（3 张卡片） | bm25 | 「附近有什么川菜馆推荐？」L1=0；「帮我写一下这周的周报」L1=0；「今天中午吃什么好」L1=1；「项目里用什么包管理器」L1=1；prependContext 0–153 字符，appendSystemContext 479 字符 |
| exp6 注入两区（3 张卡片） | hybrid | 「附近有什么川菜馆推荐？」L1=3；「帮我写一下这周的周报」L1=3；「今天中午吃什么好」L1=3；「项目里用什么包管理器」L1=3；prependContext 228 字符，appendSystemContext 479 字符 |
| exp7 向量服务故障 | hybrid | 召回 ok：辣=1(15ms)、忌口=1(12ms)、spicy food=1(12ms)；error：辣=1(5ms)、忌口=0(3ms)、spicy food=0(2ms)；timeout：辣=1(10012ms)、忌口=0(10013ms)、spicy food=0(10012ms)；ok：辣=1(147ms)、忌口=1(16ms)、spicy food=1(12ms)。写入：故障期关键词命中 1、语义命中 0；恢复后故障卡语义「提神」返回 1 条（top score 0.106，为另一张卡），正常卡语义「户外运动」返回 1 条 |
| exp7b LLM 不可达 | nollm | L0 写入 HTTP 200（182 ms），L0 可读 2 条；观察 95 s 后 L1 仍为 0 张、L1 检索 HTTP 200 返回 0 条（3.6 ms）、L0 检索 1 条；`/health` ok；日志出现 `l1-empty reason=llm_error`=True、游标仍推进=True |
| exp8 空闲触发 / L2 / L3 | fast | 第 1 轮立即提炼（3.0 s）；第 2 轮未达阈值，空闲定时器 25.4 s 后触发；L2 场景 1 个，最终 heat=2；L3 persona 1393 字符；L1 1 张（版本 1） |
| exp9 recordIds 被忽略 | 临时库 | `queryL1Records({recordIds:['m_target']})` 返回 3 行（期望 1）；传入不存在的 id 也返回 3 行（期望 0）；派生 next_version=8（期望 1）；pass=False |
| exp10 任务地图 | bm25 | L2 生成 1 张图（001-fix-login-500.mmd）；全新会话那张 3 个节点，复跑会话那张 6 个节点；ratio=0.6 → level=mild，工具结果替换 4 条、注入 MMD 1 条，消息 14→15、字符 10270→5255；ratio=0.9 → level=aggressive，删除 0 条 |
| exp11 v1 capture（instance=exp） | bm25 | `/capture` HTTP 200，但后续所有 `/recall` memory_count 均为 0（L0 写进了流水线不读的库） |
| exp11 v1 recall | v1bm25-single（单卡库） | 「辣」=0(query_too_short)、「不能吃辣」=1(small_corpus_fallback)、「忌口」=0(no_match)、「川菜」=0(no_match)、「spicy food」=0(no_match)、「你能吃吗」=1(small_corpus_fallback)、「pnpm」=0(no_match)、「用户」=1(small_corpus_fallback)；context 495 字符（persona=False、场景导航=True、工具指南=True、`<relevant-memories>`=False） |
| exp11 v1 recall | v1bm25（多卡库） | 「辣」=0(query_too_short)、「不能吃辣」=1(above_threshold)、「忌口」=0(no_match)、「川菜」=0(no_match)、「spicy food」=0(no_match)、「你能吃吗」=1(above_threshold)、「pnpm」=2(above_threshold)、「用户」=0(filtered_by_threshold)；context 2572 字符（persona=True、场景导航=True、工具指南=True、`<relevant-memories>`=False） |
| exp11 v1 recall | v1hybrid（recallTimeoutMs=3000） | 「辣」=0(query_too_short)、「不能吃辣」=5(hybrid_rrf_no_threshold)、「忌口」=5(hybrid_rrf_no_threshold)、「川菜」=5(hybrid_rrf_no_threshold)、「spicy food」=5(hybrid_rrf_no_threshold)、「你能吃吗」=5(hybrid_rrf_no_threshold)、「pnpm」=5(hybrid_rrf_no_threshold)、「用户」=5(hybrid_rrf_no_threshold)；context 2779 字符（persona=True、场景导航=True、工具指南=True、`<relevant-memories>`=False）；向量挂起：「不能吃辣」3006ms count=1 code=0、「忌口」3007ms count=0 code=0；恢复后 19ms count=5 |
| exp11 v1 recall | v1hybrid10s（向量超时 10s） | 「辣」=0(query_too_short)、「不能吃辣」=5(hybrid_rrf_no_threshold)、「忌口」=5(hybrid_rrf_no_threshold)、「川菜」=5(hybrid_rrf_no_threshold)、「spicy food」=5(hybrid_rrf_no_threshold)、「你能吃吗」=5(hybrid_rrf_no_threshold)、「pnpm」=5(hybrid_rrf_no_threshold)、「用户」=5(hybrid_rrf_no_threshold)；context 495 字符（persona=False、场景导航=True、工具指南=True、`<relevant-memories>`=False）；向量挂起：「不能吃辣」5011ms count=0 code=20001、「忌口」5006ms count=0 code=20001；恢复后 169ms count=5 |
| exp12 12 卡规模精度（实际 11 张） | bm25 | 「项目里用什么包管理器？」返回1/相关1/无关0；「下午想提提神，喝点什么好？」返回1/相关1/无关0；「明早的锻炼安排在几点？」返回0/相关0/无关0；「帮我订一张去上海的机票」返回0/相关0/无关0；「解释一下 Raft 共识算法」返回0/相关0/无关0；「今天股市怎么样」返回0/相关0/无关0；相关查询平均 P@5=0.133、无关槽位 0；无关查询共返回 0 条（全部无关）、空槽 15 |
| exp12 12 卡规模精度（实际 12 张） | hybrid | 「项目里用什么包管理器？」返回5/相关1/无关4；「下午想提提神，喝点什么好？」返回5/相关1/无关4；「明早的锻炼安排在几点？」返回5/相关1/无关4；「帮我订一张去上海的机票」返回5/相关0/无关5；「解释一下 Raft 共识算法」返回5/相关0/无关5；「今天股市怎么样」返回5/相关0/无关5；相关查询平均 P@5=0.2、无关槽位 12；无关查询共返回 15 条（全部无关）、空槽 0 |
| exp13 `/session/end` 能否手动触发 | bm25（v3 写入）/ v1 | v3 会话：第 2 轮后 L1 2 张，`/session/end` HTTP 200 返回 `{"flushed": true}`，等 90.3 s 无新增 L1（仍 2 张）；v1 会话：`/session/end` HTTP 200，30.1 s 内新增 L1 0 次 |

## 二、与 Datawhale 文章说法不一致的实测结论

1. **语义召回没有相关性下限。** v3 检索路径（`l1-candidate-recall.ts` → `searchL1Vector`）对向量结果不做阈值过滤，永远返回 top-K 近邻；`recall.scoreThreshold`（0.3）只在已无 HTTP 入口的 `auto-recall.ts` 里生效。exp3 混合模式下与事实无关的「跑步」也命中（余弦 0.042）；exp12 混合模式下无关查询每次都被塞满 5 条无关卡片。
2. **混合检索的 0.3 阈值与「小语料兜底」在 v3 路径上都不存在。** 文章描述的兜底（命中数 ≤ maxResults 且全部低于阈值时直接返回）只在 `auto-recall.ts:563-581` 的关键词分支里。exp11 在 v1 路径上复现了它：单卡库时 BM25 分数退化到约 1e-6，「不能吃辣」「你能吃吗」「用户」全部靠兜底返回（v1bm25-single）；多卡库时同样的查询变成高于阈值命中，而命中 8 张卡片的「用户」被阈值全部过滤（v1bm25）。v3 的 `/v3/atomic/search` 不走这段代码。
3. **「旧卡片原封不动保留」不成立。** 冲突仲裁判为 update/merge 时，旧卡片会从库里删除并被合并后的新卡片取代（`l1-writer.ts:353-373`）。exp4 两种模式下最终都只剩 1 张卡片；且新卡片的 `version` 与时间线被 `queryL1Records({recordIds})` 忽略过滤条件的问题污染（exp9）。
4. **5 秒召回超时只在 v1 路径上存在。** v3 插件侧 `performRecall` 没有超时；混合模式下向量服务挂起会让 `/v3/atomic/search` 阻塞到 embedding 自身超时（exp7 实测约 10 s）。v1 `/recall` 的 5 秒保护在向量超时为 10 s 时生效（exp11 v1hybrid10s：约 5 s 返回 `code=20001`、空 context），向量超时被调到 3 s 时则先被 embedding 中止（exp11 v1hybrid：约 3 s 返回 `code=0`）。
5. **v1 `/recall` 的响应体里没有 L1 卡片。** `context` 只有 `appendSystemContext`（persona + 场景导航 + 工具指南），`memory_count` 只告诉你召回了几条；exp11 三次运行 `has_relevant_memories_block` 均为 false。
6. **提炼触发是「距上次提炼的轮数」而非累计轮数**，预热阈值 1→2→4→5（exp5：第 1、3、7、12、17 轮触发）。「也可以手动立即触发」没有可用的端点：`POST /session/end` 返回 `{"flushed":true}`，但 flush 任务只是再次调用 `flushSession`（`server.ts:3250-3252` → `stateful-pipeline-manager.ts:272-285`），实测 v3 写入的会话（state 按 team/agent 分键，查不到）与 v1 写入的会话都没有触发 L1（exp13）。
7. **L1 抽取失败会静默丢数据。** LLM 不可达时 L0 正常落盘，但 L1 报 `l1-empty reason=llm_error` 后游标照常推进（exp7b），该批对话不会被重试。
8. **向量写入失败没有回填。** 写入时向量服务故障，卡片以 metadata+FTS 落库（exp7），服务恢复后仍只能被关键词命中。
9. **v1 端点与流水线使用不同的库**，只有 `instanceId=default` 时才重合；且 v1 `/capture` 首轮存在同毫秒竞态，会整轮丢弃（README「踩过的坑」4、5）。
10. **L2 的热度不是检索命中次数。** `heat` 由 L2 的 LLM 按「新建=1 / 更新=+1 / 合并=求和+1」写入（`scene-extraction.ts:212-215`），工程侧没有任何检索命中写 heat 的代码；exp8 中同一场景被更新一次后 heat=2。

