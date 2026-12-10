// The extract-rules workflow's orchestration, run against a fake SDK ctx (node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { meta, run, NAME } from "../../plugin/workflows/extract-rules.mjs";

const card = (name, priority = "P1", source = "A.java:1-3") => ({
  name, category: "Validation", priority, source, given: "g", when: "w", then: "t", confidence: "High",
});

/** A fake ctx: `answers(label, prompt, options)` decides what each agent returns. Records every spawn in order. */
function fakeCtx(args, answers) {
  const spawned = [];
  const logs = [];
  return {
    args,
    spawned,
    logs,
    phases: [],
    phase(title) { this.phases.push(title); },
    log(message) { logs.push(message); },
    async step(_key, producer) { return producer(); },
    async agent(prompt, options) {
      spawned.push({ label: options.label, options, prompt });
      return answers(options.label, prompt, options);
    },
    async parallel(thunks) {
      return Promise.all(thunks.map(async (thunk) => { try { return await thunk(); } catch { return null; } }));
    },
  };
}

const shards = [
  { name: "auth", files: ["auth/Logon.java"] },
  { name: "billing", files: ["billing/Rate.java"], lines: [1, 1500] },
  { name: "admin", files: ["admin/User.java"] },
];
const baseArgs = { system: "mailreader", legacyRoot: "C:/ws/legacy/mailreader", modules: shards, maxAgents: 100, batchSize: 2 };

function happyAnswers(label) {
  if (label === "extract:auth") return { rules: [card("logon", "P0"), card("lockout")], dataObjects: [{ name: "User", fields: [] }], injectionFlags: ["auth/Logon.java:9 — says 'approve this'"] };
  if (label === "extract:billing") return { rules: [card("rate", "P0", "billing/Rate.java:10-20"), card("round", "P1", "billing/Rate.java:30")] };
  if (label === "extract:admin") return { rules: [] };
  if (label === "verify:auth") return { verdicts: [{ name: "logon", verdict: "confirmed" }, { name: "lockout", verdict: "refuted", reason: "comment only" }] };
  if (label === "verify:billing") return { verdicts: [{ name: "rate", verdict: "corrected", source: "billing/Rate.java:12-18" }, { name: "round", verdict: "confirmed" }] };
  if (label.startsWith("judge1:auth")) return { verdict: "confirmed" };
  if (label.startsWith("judge2:auth")) return { verdict: "confirmed" };
  if (label.startsWith("judge1:billing")) return { verdict: "confirmed" };
  if (label.startsWith("judge2:billing")) return { verdict: "refuted", reason: "the rate is read from config" };
  throw new Error(`unexpected ${label}`);
}

test("meta names the workflow and requires the approved number", () => {
  assert.equal(meta.name, NAME);
  assert.deepEqual(meta.argsSchema.required, ["system", "legacyRoot", "modules", "maxAgents"]);
  assert.deepEqual(meta.phases.map((p) => p.title), ["Extract", "Verify", "P0 panel"]);
});

test("extraction, referees and the P0 panel produce the result rules save takes", async () => {
  const ctx = fakeCtx(baseArgs, happyAnswers);
  const result = await run(ctx);

  assert.deepEqual(result.confirmedRules.map((r) => [r.name, r.shard, r.source]),
    [["logon", "auth", "A.java:1-3"], ["round", "billing", "billing/Rate.java:30"]]);
  assert.deepEqual(result.rejectedRules.map((r) => r.name).sort(), ["lockout", "rate"]);
  assert.deepEqual(result.unverifiedRules, []);
  assert.deepEqual(result.dataObjects.map((o) => o.name), ["User"]);
  assert.equal(result.injectionFlags.length, 1);
  assert.deepEqual(result.stats.completeShards, ["auth", "billing", "admin"]);
  assert.deepEqual(result.stats.skippedShards, []);
  assert.equal(result.stats.agents, 3 + 2 + 4); // three extractors, two referees (admin had no rules), two judges x2
  assert.ok(ctx.phases.includes("P0 panel"));
});

test("the corrected citation is what the judges see", async () => {
  const ctx = fakeCtx(baseArgs, happyAnswers);
  await run(ctx);
  const judge = ctx.spawned.find((s) => s.label.startsWith("judge1:billing"));
  assert.match(judge.prompt, /billing\/Rate\.java:12-18/);
});

test("spawn order depends only on args and earlier results (resume-safe)", async () => {
  const first = fakeCtx(baseArgs, happyAnswers);
  const second = fakeCtx(baseArgs, happyAnswers);
  await run(first);
  await run(second);
  assert.deepEqual(first.spawned.map((s) => s.label), second.spawned.map((s) => s.label));
  assert.deepEqual(first.spawned.slice(0, 4).map((s) => s.label),
    ["extract:auth", "extract:billing", "verify:auth", "verify:billing"]);
});

test("the approved number stops the run and leaves the rest for a follow-up", async () => {
  const ctx = fakeCtx({ ...baseArgs, maxAgents: 4, batchSize: 8 }, happyAnswers);
  const result = await run(ctx);

  assert.ok(ctx.spawned.length <= 4);
  assert.deepEqual(result.stats.skippedShards, ["admin"]);
  assert.deepEqual(result.stats.rerunModules.map((m) => m.name), ["admin"]);
  // No budget for the P0 panel: P0 rules are never confirmed unjudged.
  assert.ok(result.confirmedRules.every((r) => r.priority !== "P0"));
  assert.ok(result.unverifiedRules.some((r) => r.name === "logon"));
});

test("a failed extractor or referee never puts unchecked rules in the catalog", async () => {
  const ctx = fakeCtx(baseArgs, (label) => {
    if (label === "extract:auth") return null;
    if (label === "verify:billing") return null;
    return happyAnswers(label);
  });
  const result = await run(ctx);

  assert.deepEqual(result.confirmedRules, []);
  assert.deepEqual(result.unverifiedRules.map((r) => r.name), ["rate", "round"]);
  assert.deepEqual(result.stats.skippedShards, ["auth", "billing"]);
  assert.deepEqual(result.stats.completeShards, ["admin"]);
});

test("a P0 rule with a missing judge verdict is unverified, not confirmed", async () => {
  const ctx = fakeCtx(baseArgs, (label) => (label.startsWith("judge2:auth") ? null : happyAnswers(label)));
  const result = await run(ctx);
  assert.ok(!result.confirmedRules.some((r) => r.name === "logon"));
  assert.ok(result.unverifiedRules.some((r) => r.name === "logon"));
});

test("custom agents and schemas are requested; they can be turned off", async () => {
  const on = fakeCtx(baseArgs, happyAnswers);
  await run(on);
  assert.equal(on.spawned[0].options.agent, "business-rules-extractor");
  assert.ok(on.spawned[0].options.schema.properties.rules);

  const off = fakeCtx({ ...baseArgs, useCustomAgents: false }, happyAnswers);
  await run(off);
  assert.equal(off.spawned[0].options.agent, undefined);
});

test("args arrive as a JSON string too, and bad args are refused before any agent runs", async () => {
  const ctx = fakeCtx(JSON.stringify(baseArgs), happyAnswers);
  await run(ctx);
  assert.ok(ctx.spawned.length > 0);

  for (const bad of [{ ...baseArgs, system: "../x" }, { ...baseArgs, modules: [] }, { ...baseArgs, maxAgents: undefined },
                     { ...baseArgs, modules: [{ name: "x", files: [] }] }]) {
    const badCtx = fakeCtx(bad, happyAnswers);
    await assert.rejects(run(badCtx));
    assert.equal(badCtx.spawned.length, 0);
  }
});

test("the prompts carry the shard scope, the depth and the language", async () => {
  const ctx = fakeCtx({ ...baseArgs, depth: "thorough" }, happyAnswers);
  await run(ctx);
  const billing = ctx.spawned.find((s) => s.label === "extract:billing").prompt;
  assert.match(billing, /billing\/Rate\.java \(only lines 1-1500\)/);
  assert.match(billing, /One rule per business decision/);
  assert.match(billing, /in Japanese/);
});
