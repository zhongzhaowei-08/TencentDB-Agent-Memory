/**
 * Experiment 6 — what actually gets injected into the prompt.
 *
 * The v3 adapter (MemoryCore/openclaw-plugin) recalls in parallel:
 *   L1 search  → prependContext      (per-turn, before the user message)
 *   L3 persona → appendSystemContext (stable, end of the system prompt)
 *   L2 index   → appendSystemContext (scene navigation + tools guide)
 * and formats them with src/format.ts. This script seeds a handful of facts,
 * then reproduces that exact composition by importing the real formatter.
 *
 * Run from MemoryCore/ (tsx is a dependency there):
 *   cd MemoryCore && TDAI_BASE=http://127.0.0.1:8420 node --import tsx \
 *     ../experiments/repro-2026-12/exp6_injection.ts bm25
 */
import fs from "node:fs";
import path from "node:path";
import { formatRecallResult } from "../../MemoryCore/openclaw-plugin/src/format.ts";

const TAG = process.argv[2] ?? "bm25";
const RECALL_ONLY = process.argv.includes("--recall-only");
const OUT = path.join(import.meta.dirname, "results", `exp6_injection_${TAG}${RECALL_ONLY ? "_recall_only" : ""}.json`);
const BASE = process.env.TDAI_BASE ?? "http://127.0.0.1:8420";
const KEY = process.env.TDAI_GATEWAY_API_KEY ?? "exp-local";
const SERVICE = process.env.TDAI_SERVICE_ID ?? "exp";
const LOG = process.env.GATEWAY_LOG ?? `/tmp/tdb_gateway_${TAG}.log`;

const ISO = { team_id: "e6", agent_id: "a1", user_id: "u1" };
const SESSION = `e6-${TAG}`;

const TURNS: Array<[string, string]> = [
  ["我习惯早上 6 点起床跑步，晚上 11 点前睡觉。", "好的，我记住了您的作息。"],
  ["我完全不能吃辣，对辣味食物有严格禁忌。", "明白，您不能吃辣。"],
  ["我们项目的包管理器统一用 pnpm，不要用 npm。", "好的，包管理器用 pnpm。"],
  ["代码注释一律写中文。", "明白，注释写中文。"],
  ["提交记录必须以中文动词开头。", "好的，提交记录以中文动词开头。"],
  ["文档统一用 Markdown 格式，不要用 Word。", "明白，文档用 Markdown。"],
  ["顺便确认一下，这些都记下了吗？", "都记下了。"], // 7th turn fires the 4-threshold
];

const QUERIES = [
  "附近有什么川菜馆推荐？",
  "帮我写一下这周的周报",
  "今天中午吃什么好",
  "项目里用什么包管理器",
];

async function call(p: string, body: unknown): Promise<any> {
  const t = Date.now();
  const r = await fetch(BASE + p, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${KEY}`,
      "x-tdai-service-id": SERVICE,
    },
    body: JSON.stringify(body ?? {}),
  });
  const j: any = await r.json().catch(() => ({}));
  return { http: r.status, ms: Date.now() - t, data: j?.data };
}

function l1Runs(): number {
  if (!fs.existsSync(LOG)) return 0;
  const text = fs.readFileSync(LOG, "utf8");
  return text
    .split("\n")
    .filter((l) => l.includes(`sessionKey=${SESSION}`) && (l.includes("extract complete") || l.includes("l1-empty")))
    .length;
}

async function waitRuns(n: number, timeoutMs = 180_000): Promise<number | null> {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    if (l1Runs() >= n) return Date.now() - t0;
    await new Promise((r) => setTimeout(r, 500));
  }
  return null;
}

async function main() {
  // ── seed: 7 turns → L1 runs after turns 1, 3 and 7 (skip with --recall-only) ──
  let runs = 0;
  for (let i = 0; i < TURNS.length && !RECALL_ONLY; i++) {
    const [u, a] = TURNS[i];
    const r = await call("/v3/conversation/add", {
      ...ISO,
      session_id: SESSION,
      messages: [
        { role: "user", content: u },
        { role: "assistant", content: a },
      ],
    });
    const expected = i === 0 ? 1 : i === 2 ? 2 : i === 6 ? 3 : runs;
    if (expected > runs) {
      const w = await waitRuns(expected);
      runs = l1Runs();
      console.log(`turn ${i + 1}: add http=${r.http}; L1 run ${expected} done (waited ${w}ms)`);
    } else {
      console.log(`turn ${i + 1}: add http=${r.http}`);
    }
  }
  const all = await call("/v3/atomic/query", { ...ISO, limit: 100 });
  const cards = (all.data?.items ?? []).map((x: any) => ({ id: x.id, type: x.type, content: x.content, scene: x.background }));
  console.log(`\n${cards.length} card(s) in store:`);
  for (const c of cards) console.log(`  [${c.type}] ${c.content}`);

  const persona = await call("/v3/core/read", { ...ISO });
  const scenarios = await call("/v3/scenario/ls", { ...ISO });
  console.log(`persona: ${persona.data?.content ? "present" : "absent"}; scenarios: ${(scenarios.data?.entries ?? []).length}`);

  // ── recall + format, exactly like openclaw-plugin/src/hooks/recall.ts ──
  const out: any[] = [];
  for (const q of QUERIES) {
    const t0 = Date.now();
    const [search, core, scenes] = await Promise.allSettled([
      call("/v3/atomic/search", { ...ISO, query: q, limit: 5 }),
      call("/v3/core/read", { ...ISO }),
      call("/v3/scenario/ls", { ...ISO }),
    ]);
    const l1Items = search.status === "fulfilled" ? (search.value.data?.items ?? []) : [];
    const personaContent = core.status === "fulfilled" ? (core.value.data?.content ?? null) : null;
    const sceneEntries = scenes.status === "fulfilled" ? (scenes.value.data?.entries ?? []) : [];
    const formatted = formatRecallResult(l1Items, personaContent, sceneEntries);
    const elapsed = Date.now() - t0;
    console.log(`\n=== query: ${q}  (${elapsed}ms, L1=${l1Items.length})`);
    console.log("--- prependContext (before the user message) ---");
    console.log(formatted.prependContext ?? "(none)");
    console.log("--- appendSystemContext (end of the system prompt) ---");
    console.log((formatted.appendSystemContext ?? "(none)").slice(0, 1200));
    out.push({
      query: q,
      elapsed_ms: elapsed,
      l1: l1Items.map((x: any) => ({ id: x.id, type: x.type, score: x.score, content: x.content })),
      prependContext: formatted.prependContext ?? null,
      appendSystemContext: formatted.appendSystemContext ?? null,
      prepend_chars: formatted.prependContext?.length ?? 0,
      append_chars: formatted.appendSystemContext?.length ?? 0,
    });
  }

  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.writeFileSync(OUT, JSON.stringify({ tag: TAG, cards, persona: persona.data?.content ?? null, scenarios: scenarios.data?.entries ?? [], recalls: out }, null, 2));
  console.log(`\nsaved -> ${OUT}`);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
