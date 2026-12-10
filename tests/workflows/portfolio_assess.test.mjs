// The portfolio-assess workflow's orchestration, run against a fake SDK ctx (node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { run } from "../../plugin/workflows/portfolio-assess.mjs";

function fakeCtx(args, answers) {
  const spawned = [];
  return {
    args, spawned, phase() {}, log() {},
    async agent(prompt, options) { spawned.push({ label: options.label, options, prompt }); return answers(options.label); },
    async parallel(thunks) { return Promise.all(thunks.map(async (t) => { try { return await t(); } catch { return null; } })); },
  };
}

const rows = [{ system: "billing", language: "Java", ksloc: 7.7, index: 27.7 }, { system: "payroll", language: "COBOL", ksloc: 30, index: 124 },
              { system: "hr", language: "VB.NET", ksloc: 3, index: 9 }];
const args = { parentDir: "C:/estate", systems: rows, maxAgents: 10, batchSize: 2 };

test("one analyst per system adds only judgment; the measured numbers are passed in", async () => {
  const ctx = fakeCtx(args, (label) => label === "survey:hr" ? null
    : { system: "x", dependencyFreshness: "old", risk: "high", riskReason: "r" });
  const result = await run(ctx);

  assert.deepEqual(ctx.spawned.map((s) => s.label), ["survey:billing", "survey:payroll", "survey:hr"]);
  assert.match(ctx.spawned[1].prompt, /30 KSLOC, relative scale index 124/);
  assert.match(ctx.spawned[0].prompt, /Never give a duration or a cost/);
  assert.equal(ctx.spawned[0].options.agent, "legacy-analyst");
  assert.deepEqual(result.notes.map((n) => n.system), ["billing", "payroll"]);
  assert.deepEqual(result.notSurveyed, ["hr"]);
});

test("the approved number and unsafe names", async () => {
  const limited = await run(fakeCtx({ ...args, maxAgents: 1 }, () => ({ system: "x", dependencyFreshness: "", risk: "low", riskReason: "" })));
  assert.deepEqual(limited.notSurveyed, ["payroll", "hr"]);
  const ctx = fakeCtx({ ...args, systems: [{ system: ".." }] }, () => ({}));
  await assert.rejects(run(ctx));
  assert.equal(ctx.spawned.length, 0);
});
