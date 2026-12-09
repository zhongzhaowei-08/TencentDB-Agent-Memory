/**
 * Experiment 9 — minimal reproduction of a bug found by experiment 4.
 *
 * On an `update` / `merge` decision the L1 writer calls
 *     vectorStore.queryL1Records({ recordIds: decision.target_ids })
 * to read the version and the timestamp trail of the cards being replaced
 * (MemoryCore/src/core/record/l1-writer.ts:262-275).
 * `L1QueryFilter.recordIds` is declared in src/core/store/types.ts:100-103,
 * but the SQLite implementation destructures only
 * { sessionKey, sessionId, taskId, updatedAfter } (memory-store.ts:1649-1671)
 * and falls through to "SELECT ... FROM l1_records" when none of them is set.
 * Result: every update/merge reads the WHOLE instance instead of the targets,
 * so the new card gets version = max(all versions)+1 and a timestamp trail
 * that contains unrelated cards' timestamps (including other teams/users).
 *
 * This script proves it on a throw-away database, no gateway needed.
 *
 * Run from MemoryCore/:
 *   node --import tsx ../experiments/repro-2026-12/exp9_query_recordids.ts
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { VectorStore } from "../../MemoryCore/src/core/store/sqlite/memory-store.ts";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "tdb-exp9-"));
const dbPath = path.join(dir, "vectors.db");
const store = new VectorStore(dbPath, 0);
store.init();

const now = new Date().toISOString();
const mk = (id: string, teamId: string, userId: string, content: string, version: number, ts: string) => ({
  id,
  content,
  type: "instruction",
  priority: 50,
  scene_name: "exp9",
  source_message_ids: [],
  metadata: {},
  timestamps: [ts],
  createdAt: now,
  updatedAt: now,
  version,
  sessionKey: "s",
  sessionId: "s",
  taskId: "",
  teamId,
  userId,
  agentId: "a1",
});

const rows = [
  mk("m_target", "teamA", "u1", "target card", 0, "2026-01-01T00:00:00.000Z"),
  mk("m_other_user", "teamA", "u2", "another user's card", 7, "2026-02-02T00:00:00.000Z"),
  mk("m_other_team", "teamB", "u9", "another team's card", 3, "2026-03-03T00:00:00.000Z"),
];
for (const r of rows) store.upsertL1(r as any, undefined);

const out: any = { db: dbPath, inserted: rows.map((r) => ({ id: r.id, team: r.teamId, user: r.userId, version: r.version })) };

const byIds = store.queryL1Records({ recordIds: ["m_target"] });
out.query_recordIds_target = byIds.map((r) => r.record_id);
out.expected = ["m_target"];

const byMissing = store.queryL1Records({ recordIds: ["m_does_not_exist"] });
out.query_recordIds_missing = byMissing.map((r) => r.record_id);
out.expected_missing = [];

const withIsolation = store.queryL1Records({ recordIds: ["m_target"], teamId: "teamA", userId: "u1" } as any);
out.query_recordIds_target_with_isolation = withIsolation.map((r) => r.record_id);

// what l1-writer.ts derives from the (unfiltered) result
const maxVersion = byIds.reduce((m, r) => Math.max(m, r.version ?? 0), 0);
const trail = [...new Set([now, ...byIds.flatMap((r) => [r.timestamp_str, r.timestamp_start, r.timestamp_end]).filter(Boolean)])].sort();
out.derived = { next_version: maxVersion + 1, expected_next_version: 1, timestamp_trail: trail, expected_trail_contains_only_target: true };

out.pass = JSON.stringify(byIds.map((r) => r.record_id)) === JSON.stringify(["m_target"]);
fs.mkdirSync(path.join(import.meta.dirname, "results"), { recursive: true });
fs.writeFileSync(path.join(import.meta.dirname, "results", "exp9_query_recordids.json"), JSON.stringify(out, null, 2));
console.log(JSON.stringify(out, null, 2));
console.log(out.pass ? "\nno bug: recordIds is honoured" : "\nBUG REPRODUCED: recordIds is ignored, the whole instance is returned");
process.exit(out.pass ? 0 : 3);
