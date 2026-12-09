# TencentDB Agent Memory 复现实验（2026-12）

本目录是 fork 仓库 `zhongzhaowei-08/TencentDB-Agent-Memory` 的 `exp/repro-2026-12` 分支上新增的实验脚手架，基线 commit `ab3f56d`（上游 `TencentCloud/TencentDB-Agent-Memory`，默认分支 `feat/server_team`）。实验绕开上层的 Agent 工具，直接调用 MemoryCore Standalone Gateway 的公开 HTTP 接口，观察「写入 → 提炼 → 索引 → 召回 → 注入」的真实输入输出。

所有脚本只读网关状态，不改仓库源码。结果在 `results/`，汇总见 [`results/SUMMARY.md`](./results/SUMMARY.md)。

## 1. 环境

| 项 | 本次实际使用 |
| --- | --- |
| OS | macOS（darwin arm64） |
| Node | v22.23.2（内置 `node:sqlite`，SQLite 3.51.3，**FTS5 可用**） |
| npm | 10.9.8 |
| Python | 3.13.7（脚本只用标准库；向量服务另用 venv） |
| LLM | 任意 OpenAI-compatible 接口。本次用内部 OneAPI 网关 + `DeepSeek-V4.1-Flash`（已验证支持 tool calling） |
| Embedding | 本地 `fastembed 0.9.1` + `onnxruntime 1.32.0`，模型 `jinaai/jina-embeddings-v2-base-zh`（768 维） |

安装与自检：

```bash
cd MemoryCore
npm install --legacy-peer-deps        # 直接 npm install 会失败，见「踩过的坑」
node -e "const {DatabaseSync}=require('node:sqlite');const d=new DatabaseSync(':memory:');d.exec('create virtual table t using fts5(a)');console.log('fts5 ok')"

python3 -m venv ../venv && ../venv/bin/pip install fastembed
```

网关不需要构建，直接 `node --import tsx src/gateway/server.ts` 运行。数据目录用 `TDAI_DATA_DIR` 指到仓库外（本次为 `../data/<模式>`）。

## 2. 网关配置与启动

配置都从上游 `MemoryCore/tdai-gateway.standalone.yaml` 派生，`memory.pipeline / recall / extraction / persona` 全部保持上游默认值；只有需要对比的项不同。

| 配置 | 与上游的差异 | 用途 | 本次端口 |
| --- | --- | --- | --- |
| `tdai-gateway.bm25.yaml` | `memory.embedding.provider: none`（即零配置默认） | 关键词召回基线 | 8420 |
| `tdai-gateway.hybrid.yaml` | 打开语义召回，指向本地向量服务；`recallTimeoutMs: 3000` | 语义 / 混合召回 | 8421 |
| `tdai-gateway.fast.yaml` | L1 空闲 600s→20s，L2 延迟 90s→5s，间隔 900/3600s→20/60s | 观察空闲触发与 L2/L3 | 8422 |
| `tdai-gateway.hybrid-10s-embed.yaml` | 同 hybrid，但不改 `recallTimeoutMs`（保持 10s） | 验证 v1 `/recall` 的 5 秒保护 | 8426 |
| `tdai-gateway.bm25.yaml` + 不可达 LLM 地址 | `TDAI_LLM_BASE_URL=http://127.0.0.1:9/v1` | LLM 故障降级 | 8423 |

启动（LLM 凭证只走环境变量，不落盘）：

```bash
cd experiments/repro-2026-12
MODE=bm25 TDAI_GATEWAY_PORT=8420 TDAI_INSTANCE_ID=exp \
  TDAI_DATA_DIR=/path/to/data/bm25 \
  TDAI_LLM_API_KEY=... TDAI_LLM_BASE_URL=https://.../v1 TDAI_LLM_MODEL=... \
  GATEWAY_LOG=/tmp/tdb_gateway_bm25.log bash start_gateway.sh
```

`MODE` 取 `bm25 | hybrid | fast`。**v1 兼容端点（`/capture`、`/recall`）必须用 `TDAI_INSTANCE_ID=default` 启动**（本次 8424/8425/8426），原因见「踩过的坑」第 4 条。`hybrid-10s-embed.yaml` 没有对应的 `MODE`，用 `TDAI_GATEWAY_CONFIG=<该文件>` 直接起 `node --import tsx src/gateway/server.ts`（在 `MemoryCore/` 目录下执行）。

## 3. 本地向量服务

```bash
HF_ENDPOINT=https://hf-mirror.com ../venv/bin/python embedding_server.py   # 127.0.0.1:18080
```

- `POST /v1/embeddings`：OpenAI 兼容，忽略 `dimensions` 字段；首次启动经 `huggingface_hub` 下载模型（`HF_ENDPOINT` 指向镜像）。
- `POST /admin/mode {"mode":"ok|error|timeout"}`：故障注入（`error` 回 500，`timeout` 睡 30 秒），供 exp7 / exp11 使用。
- `GET /health`：模型、维度、调用计数。

`memory.embedding.provider: local` 在当前配置解析里已被禁用（`src/config.ts:553-560`），所以离线向量只能走这个 OpenAI 兼容服务。

## 4. 实验脚本

公共约定：脚本默认连 `http://127.0.0.1:8420`，用 `TDAI_BASE` 切换实例；`TDAI_SERVICE_ID` 对应 `x-tdai-service-id`；结果写到 `results/`。

| 脚本 | 测量什么 | 运行示例 | 结果文件 |
| --- | --- | --- | --- |
| `exp1_timeliness.py` | L0 写入耗时、L1 卡片可检索耗时、网关侧 `l1_extraction_latency_ms` | `TDAI_BASE=… GATEWAY_LOG=… python3 exp1_timeliness.py --runs 3 --tag bm25` | `exp1_timeliness_<tag>.json` |
| `exp2_distill.py` | 提炼质量：一轮说三条 vs 分三轮说三条；等待 L2 场景文件 | `python3 exp2_distill.py --tag bm25 --wait-l2 110` | `exp2_distill_<tag>.json` |
| `exp3_retrieval.py` | 检索命中：同一事实的 10 种说法 | `python3 exp3_retrieval.py --tag hybrid` | `exp3_retrieval_<tag>.json` |
| `exp4_update.py` | 更新演化：7 轮对话（阈值 1/2/4 → 三批提炼），观察冲突仲裁 | `python3 exp4_update.py --tag hybrid --user u3` | `exp4_update_<tag>.json` |
| `exp5_triggers.py` | 提炼触发阈值序列（新会话预热） | `python3 exp5_triggers.py --turns 18 --tag bm25` | `exp5_triggers_<tag>.json` |
| `exp6_injection.ts` | 注入内容：复用真实插件格式化器，输出两个注入区 | `cd MemoryCore && TDAI_BASE=… node --import tsx ../experiments/repro-2026-12/exp6_injection.ts bm25 [--recall-only]` | `exp6_injection_<tag>.json` |
| `exp7_degrade.py` | 向量服务故障（500 / 挂起）时的召回与写入降级、恢复后是否回填 | `python3 exp7_degrade.py --tag hybrid` | `exp7_degrade_<tag>.json` |
| `exp7b_llm_down.py` | LLM 不可达时 L0 / L1 / 检索各自的表现 | `TDAI_BASE=http://127.0.0.1:8423 python3 exp7b_llm_down.py --tag nollm` | `exp7b_llm_down_<tag>.json` |
| `exp8_idle_l2_l3.py` | 空闲定时器触发、L2 场景文件、L3 画像（短定时器配置） | `TDAI_BASE=http://127.0.0.1:8422 python3 exp8_idle_l2_l3.py --tag fast` | `exp8_idle_l2_l3_<tag>.json`、`exp8_final_state_fast.json` |
| `exp9_query_recordids.ts` | `queryL1Records({recordIds})` 忽略过滤条件的最小复现（临时库，不依赖网关） | `cd MemoryCore && node --import tsx ../experiments/repro-2026-12/exp9_query_recordids.ts` | `exp9_query_recordids.json` |
| `exp10_offload_taskmap.py` | 任务地图：ingest → L1 摘要 → L1.5 → L2 Mermaid → query-mmd → compact | `python3 exp10_offload_taskmap.py --tag bm25 [--resume --session …]` | `exp10_offload_taskmap_<tag>.json` |
| `exp11_legacy_recall.py` | v1 `/capture` + `/recall`：0.3 阈值、小语料兜底、5 秒保护 | `TDAI_BASE=http://127.0.0.1:8424 TDAI_SERVICE_ID=default python3 exp11_legacy_recall.py --tag v1bm25 --seed --session <新会话> --log /tmp/tdb_gateway_v1default.log` | `exp11_legacy_recall_<tag>.json` |
| `exp12_precision_at_scale.py` | 12 张卡片规模下召回 5 条的精度（相关 / 无关查询各 3 个） | `python3 exp12_precision_at_scale.py --tag hybrid` | `exp12_precision_<tag>.json` |
| `summarize.py` | 从 `results/*.json` 生成 `results/SUMMARY.md`（`--check` 校验磁盘文件与 JSON 一致） | `python3 summarize.py [--check]` | `SUMMARY.md` |

exp13（`POST /session/end` 能否手动触发）是一次性内联脚本，结果在 `exp13_session_end_bm25.json` 与 `exp13_session_end_v1.json`：在 8420 上用 v3 写两轮会话后调用 `/session/end`，以及在 8424 上用 v1 `/capture` 写两轮后调用。

`lib.py` 是公共封装（v3 数据面调用、按网关日志等待 L1 run 完成、结果落盘）。

## 5. 踩过的坑

1. **v2/v3 路由即使没配 `apiKey` 也要求非空 Bearer**（`src/gateway/v2-router.ts:353-356`），与 README「回环监听可省略 Authorization」不符。所有脚本固定发 `Authorization: Bearer exp-local`。
2. **「轮」的计数是距上次 L1 提炼以来的轮数**，不是累计轮数（`stateful-pipeline-manager.ts:215-246`）。预热阈值 1→2→4→5，所以 L1 实际发生在第 1、3、7、12、17… 轮；exp4 因此用 7 轮而不是 4 轮。
3. **L1 游标按 session 生效，不同用户复用同一个 `session_id` 会串数据**。每次重跑换新的 `session_id`（脚本里把 user 拼进 session），否则日志等待和计数都会被上一轮污染。
4. **v1 端点与流水线用的是两个库**：`/capture`、`/recall` 走 core 单例库 `<dataDir>/vectors.db`（`tdai-core.ts:388-401, 425-443`），流水线与 v2/v3 走实例池库 `<dataDir>/instances/<instanceId>/vectors.db`（`store-pool.ts:488-495`）。只有 `instanceId=default` 时两者才是同一个文件；否则 `/capture` 写进去的 L0 永远不会被提炼（实测 `[L0-query] … returned 0 row(s)`）。`session_id` 不是原因，runner 是按 `session_key` 查的（`memory-store.ts:722-735`）。
5. **v1 `/capture` 首轮有同毫秒竞态**：新会话没有游标时以 `pluginStartTimestamp` 为下限，消息没带 `timestamp` 时取提取时刻的 `Date.now()`，过滤条件是严格大于（`l0-recorder.ts:173-176`）。请求在 1ms 内完成就整轮被丢弃（`Incremental filter: 2 total → 0 new`，`l0=0`），但流水线仍被通知。exp11 因此显式传 `timestamp`（默认 +2000ms，`--ts-offset-ms`）。
6. **真正的库文件是 `instances/<id>/vectors.db`**，`node:sqlite` 以只读方式打开看不到 WAL 里的数据；用读写模式打开即可。`<dataDir>/vectors.db` 只有 v1 端点在用。
7. **脚本默认连 8420**：跑其他实例必须设 `TDAI_BASE`；exp11 还要用 `--log` 指到对应网关日志（默认按 tag 拼 `/tmp/tdb_gateway_<tag>.log`）。
8. **L2 在 L1 之后 90 秒才触发**，L3 在第一次 L2 之后入队。想在 1 分钟内看到 L2/L3 用 `tdai-gateway.fast.yaml`。
9. `hf-mirror.com` 对大文件限速（实测约 2MB/s，且会 429 重试）；模型下载约 4 分钟。
10. 仓库的 `postinstall` 引用的 `scripts/openclaw-after-tool-call-messages.patch.sh` 在本 checkout 不存在，`npm install` 会打印一条被 `|| true` 吞掉的错误，不影响运行。

## 6. 结果

见 [`results/SUMMARY.md`](./results/SUMMARY.md)：每个实验一行关键数字，全部取自 `results/*.json`；其后列出与 Datawhale 文章说法不一致的实测结论。
