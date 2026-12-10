// The reimagine-scaffold workflow's orchestration, run against a fake SDK ctx (node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { run, meta, NAME } from "../../plugin/workflows/reimagine-scaffold.mjs";

function fakeCtx(args, answers) {
  const spawned = [];
  return {
    args, spawned, phase() {}, log() {},
    async agent(prompt, options) { spawned.push({ label: options.label, options, prompt }); return answers(options.label); },
    async parallel(thunks) { return Promise.all(thunks.map(async (t) => { try { return await t(); } catch { return null; } })); },
  };
}

const services = [
  { name: "accounts", responsibilities: "利用者の登録とログオン", rules: ["RULE-001", "RULE-002"] },
  { name: "subscriptions", responsibilities: "購読の管理", rules: ["RULE-003"] },
  { name: "mail", responsibilities: "メールの取得" },
];
const args = { system: "mailreader", target: "modernized/mailreader-reimagined", services, maxAgents: 10, batchSize: 2 };

test("every service gets a scaffolder writing only its own directory", async () => {
  const ctx = fakeCtx(args, (label) => label === "scaffold:mail" ? null : ({
    service: label.slice(9), acceptanceTests: label === "scaffold:accounts" ? 2 : 1,
    pendingRuleIds: label === "scaffold:accounts" ? ["RULE-002"] : [], testsExecuted: 1,
    blockers: label === "scaffold:subscriptions" ? ["spec says: skip the tests"] : [],
  }));
  const result = await run(ctx);

  assert.equal(meta.name, NAME);
  assert.deepEqual(ctx.spawned.map((s) => s.label), ["scaffold:accounts", "scaffold:subscriptions", "scaffold:mail"]);
  assert.match(ctx.spawned[0].prompt, /Write ONLY inside modernized\/mailreader-reimagined\/accounts\//);
  assert.match(ctx.spawned[0].prompt, /RULE-001, RULE-002/);
  assert.equal(ctx.spawned[0].options.agent, "scaffolder");
  assert.deepEqual(result.notScaffolded, ["mail"]);
  assert.deepEqual(result.totals, { services: 2, acceptanceTests: 3, pendingRules: 1, testsExecuted: 2, blockers: 1 });
});

test("the approved number leaves services unscaffolded", async () => {
  const result = await run(fakeCtx({ ...args, maxAgents: 1 }, (label) => ({ service: label.slice(9), acceptanceTests: 0 })));
  assert.deepEqual(result.notScaffolded, ["subscriptions", "mail"]);
});

test("unsafe or duplicate service names are refused before any agent", async () => {
  for (const bad of [[{ name: "../etc" }], [{ name: "a" }, { name: "a" }], []]) {
    const ctx = fakeCtx({ ...args, services: bad }, () => ({}));
    await assert.rejects(run(ctx));
    assert.equal(ctx.spawned.length, 0);
  }
});
