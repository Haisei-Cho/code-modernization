// modernize-uplift-migrate: the fan-out of a same-stack uplift as a Copilot CLI dynamic workflow.
//
// After the pilot proved the playbook, the remaining units are migrated in dependency-ordered batches (one
// uplift-migrator per unit), each batch an ordered parallel() barrier; playbook and catalog gaps the migrators report
// are collected so the calling skill folds them into PLAYBOOK.md before the next run. A unit that fails, or that the
// approved number does not cover, comes back in rerunUnits. The migrators write only in the working copy.

export const NAME = "modernize-uplift-migrate";

export const RESULT_SCHEMA = {
  type: "object",
  required: ["unit", "status"],
  properties: {
    unit: { type: "string" },
    status: { type: "string", enum: ["migrated", "blocked"] },
    changedFiles: { type: "array", items: { type: "string" } },
    tests: { type: "object", properties: { total: { type: "integer" }, failed: { type: "integer" } } },
    differences: { type: "array", items: { type: "string" } },
    playbookGaps: { type: "array", items: { type: "string" } },
    catalogGaps: { type: "array", items: { type: "string" } },
    blockedBy: { type: "string" },
  },
};

export const meta = {
  name: NAME,
  description:
    "Fan-out of a code-modernization uplift: one uplift-migrator per unit in dependency-ordered batches, following " +
    "the approved playbook. args: { system, workcopy, units: [{name, dependsOn?}], maxAgents, batchSize?, " +
    "useCustomAgents?, language? }.",
  phases: [{ title: "Migrate", detail: "one migrator per unit, in dependency-ordered batches" }],
  argsSchema: {
    type: "object",
    required: ["system", "workcopy", "units", "maxAgents"],
    properties: { system: { type: "string" }, workcopy: { type: "string" },
                  units: { type: "array", items: { type: "object" } }, maxAgents: { type: "integer", minimum: 1 },
                  batchSize: { type: "integer", minimum: 1, maximum: 16 }, useCustomAgents: { type: "boolean" },
                  language: { type: "string" } },
  },
};

function normalizeArgs(raw) {
  const a = typeof raw === "string" ? JSON.parse(raw) : raw || {};
  if (typeof a.system !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(a.system)) throw new Error("args.system must be a plain system name");
  if (typeof a.workcopy !== "string" || !a.workcopy) throw new Error("args.workcopy is required");
  if (!Array.isArray(a.units) || !a.units.length || !a.units.every((u) => u && typeof u.name === "string")) {
    throw new Error("args.units must be a non-empty list of {name, dependsOn?}");
  }
  const maxAgents = Number(a.maxAgents);
  if (!Number.isInteger(maxAgents) || maxAgents < 1) throw new Error("args.maxAgents (the approved number) is required");
  return { ...a, maxAgents, batchSize: Math.min(16, Math.max(1, Number(a.batchSize) || 4)),
           useCustomAgents: a.useCustomAgents !== false, language: a.language || "Japanese" };
}

/** Dependency layers: a unit runs after every unit it depends on (dependencies outside the list are ignored). */
export function layers(units) {
  const names = new Set(units.map((u) => u.name));
  const done = new Set();
  const out = [];
  let left = units.slice();
  while (left.length) {
    const ready = left.filter((u) => (u.dependsOn || []).every((d) => !names.has(d) || done.has(d)));
    if (!ready.length) throw new Error("args.units has a dependency cycle: " + left.map((u) => u.name).join(", "));
    out.push(ready);
    ready.forEach((u) => done.add(u.name));
    left = left.filter((u) => !ready.includes(u));
  }
  return out;
}

export async function run(ctx) {
  const args = normalizeArgs(ctx.args);
  const order = layers(args.units);
  let agents = 0;
  const migrated = [];
  const blocked = [];
  const rerunUnits = [];
  const playbookGaps = [];
  const catalogGaps = [];
  const failedNames = new Set();
  ctx.phase("Migrate");
  for (const layer of order) {
    for (let start = 0; start < layer.length; start += args.batchSize) {
      const batch = layer.slice(start, start + args.batchSize);
      const runnable = [];
      for (const unit of batch) {
        if ((unit.dependsOn || []).some((d) => failedNames.has(d))) { rerunUnits.push(unit); failedNames.add(unit.name); continue; }
        if (agents + runnable.length + 1 <= args.maxAgents) runnable.push(unit);
        else { rerunUnits.push(unit); failedNames.add(unit.name); }
      }
      if (!runnable.length) continue;
      agents += runnable.length;
      const results = await ctx.parallel(runnable.map((unit) => () => ctx.agent([
        `Migrate unit "${unit.name}" of the uplift of "${args.system}" in the working copy ${args.workcopy}.`,
        `Follow analysis/${args.system}/PLAYBOOK.md and the deltas of analysis/${args.system}/DELTA_CATALOG.md for this ` +
          `unit's sites; the oracle is analysis/${args.system}/BASELINE.md. Minimal diff; never touch the legacy tree; ` +
          "never delete or weaken a test. Report playbook and catalog gaps instead of improvising. " +
          `Write prose in ${args.language}. Return only the JSON.`,
      ].join("\n\n"), { label: `migrate:${unit.name}`, schema: RESULT_SCHEMA,
                        ...(args.useCustomAgents ? { agent: "uplift-migrator" } : {}) })));
      runnable.forEach((unit, i) => {
        const r = results[i];
        if (!r || r.status !== "migrated") {
          failedNames.add(unit.name);
          if (r) blocked.push({ unit: unit.name, blockedBy: r.blockedBy || "" });
          rerunUnits.push(unit);
        } else {
          migrated.push({ ...r, unit: unit.name });
        }
        for (const gap of (r && r.playbookGaps) || []) playbookGaps.push({ unit: unit.name, gap });
        for (const gap of (r && r.catalogGaps) || []) catalogGaps.push({ unit: unit.name, gap });
      });
      ctx.log(`batch: ${runnable.length} units, ${migrated.length} migrated so far, ${agents} of ${args.maxAgents} agents`);
    }
  }
  return { migrated, blocked, rerunUnits, playbookGaps, catalogGaps,
           stats: { agents, maxAgents: args.maxAgents, layers: order.length, workflow: NAME } };
}
