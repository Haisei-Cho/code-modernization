// The uplift workflows' orchestration, run against a fake SDK ctx (node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import * as deltas from "../../plugin/workflows/uplift-deltas.mjs";
import * as migrate from "../../plugin/workflows/uplift-migrate.mjs";

function fakeCtx(args, answers) {
  const spawned = [];
  return {
    args, spawned, phase() {}, log() {},
    async agent(prompt, options) { spawned.push({ label: options.label, options, prompt }); return answers(options.label, prompt); },
    async parallel(thunks) { return Promise.all(thunks.map(async (t) => { try { return await t(); } catch { return null; } })); },
  };
}

const deltaArgs = { system: "mailreader", legacyRoot: "C:/ws/legacy/mailreader", source: "Java 8", target: "Java 21", maxAgents: 50 };
const delta = (title, sites, extra = {}) => ({ title, sites, fix: "f", kind: "Mechanical", ...extra });

function deltaAnswers(label) {
  if (label === "find:API removed") return { deltas: [delta("javax.xml.bind", ["A.java:3", "B.java:9"]), delta("no site", [])], upliftVsRewriteSignal: "uplift" };
  if (label === "find:Behavioral-silent") return { deltas: [delta("default charset", ["Dao.java:20"]), delta("default charset again", ["Dao.java:20"])] };
  if (label === "find:Project system") return { deltas: [delta("compiler release", ["pom.xml:30"])], toolReport: "jdeps ok" };
  if (label === "find:Dependency") return null;
  if (label.startsWith("verify:Project system")) return { verdict: "refuted", reason: "already set" };
  if (label.startsWith("verify:Behavioral-silent")) return { verdict: "confirmed", sites: ["Dao.java:20-22"] };
  if (label.startsWith("verify:")) return { verdict: "confirmed" };
  throw new Error(label);
}

test("delta finders, de-duplication and verification produce numbered cards", async () => {
  const ctx = fakeCtx(deltaArgs, deltaAnswers);
  const result = await deltas.run(ctx);

  assert.deepEqual(result.deltas.map((d) => [d.id, d.category, d.sites.join(",")]),
    [["DELTA-001", "API removed", "A.java:3,B.java:9"], ["DELTA-002", "Behavioral-silent", "Dao.java:20-22"]]);
  assert.deepEqual(result.refuted.map((d) => d.title), ["compiler release"]);
  assert.deepEqual(result.deadFinders, ["Dependency"]);
  assert.deepEqual(result.upliftVsRewriteSignal, ["uplift"]);
  assert.equal(result.stats.agents, 4 + 3);
  assert.equal(ctx.spawned[0].options.agent, "version-delta-analyst");
});

test("the delta budget leaves deltas unverified, never confirmed", async () => {
  const result = await deltas.run(fakeCtx({ ...deltaArgs, maxAgents: 5 }, deltaAnswers));
  assert.equal(result.deltas.length, 1);
  assert.equal(result.unverified.length, 2);
});

test("delta args are validated before any agent", async () => {
  const ctx = fakeCtx({ ...deltaArgs, target: "" }, deltaAnswers);
  await assert.rejects(deltas.run(ctx));
  assert.equal(ctx.spawned.length, 0);
});

const units = [{ name: "app", dependsOn: ["core", "web"] }, { name: "core" }, { name: "web", dependsOn: ["core"] }, { name: "batch", dependsOn: ["external-lib"] }];

test("units are layered by their dependencies", () => {
  assert.deepEqual(migrate.layers(units).map((l) => l.map((u) => u.name)), [["core", "batch"], ["web"], ["app"]]);
  assert.throws(() => migrate.layers([{ name: "a", dependsOn: ["b"] }, { name: "b", dependsOn: ["a"] }]), /cycle/);
});

const migrateArgs = { system: "mailreader", workcopy: "C:/ws/modernized/mailreader-uplifted", units, maxAgents: 10 };

test("migrators run layer by layer, and a blocked unit holds back what depends on it", async () => {
  const ctx = fakeCtx(migrateArgs, (label) => (label === "migrate:web"
    ? { unit: "web", status: "blocked", blockedBy: "javax.servlet", playbookGaps: ["step 3 does not apply to wars"] }
    : { unit: label.slice(8), status: "migrated", catalogGaps: label === "migrate:core" ? ["Unsafe usage"] : [] }));
  const result = await migrate.run(ctx);

  assert.deepEqual(ctx.spawned.map((s) => s.label), ["migrate:core", "migrate:batch", "migrate:web"]);
  assert.deepEqual(result.migrated.map((m) => m.unit), ["core", "batch"]);
  assert.deepEqual(result.blocked, [{ unit: "web", blockedBy: "javax.servlet" }]);
  assert.deepEqual(result.rerunUnits.map((u) => u.name), ["web", "app"]);
  assert.deepEqual(result.playbookGaps, [{ unit: "web", gap: "step 3 does not apply to wars" }]);
  assert.deepEqual(result.catalogGaps, [{ unit: "core", gap: "Unsafe usage" }]);
  assert.equal(ctx.spawned[0].options.agent, "uplift-migrator");
});

test("the approved number leaves units for a follow-up run", async () => {
  const ctx = fakeCtx({ ...migrateArgs, maxAgents: 1 }, (label) => ({ unit: label.slice(8), status: "migrated" }));
  const result = await migrate.run(ctx);
  assert.equal(ctx.spawned.length, 1);
  assert.deepEqual(result.rerunUnits.map((u) => u.name).sort(), ["app", "batch", "web"]);
});
