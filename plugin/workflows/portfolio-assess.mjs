// modernize-portfolio-assess: the judgment half of a portfolio assessment as a Copilot CLI dynamic workflow.
//
// The numbers (size, complexity, documentation coverage, the relative scale index) are measured by the runtime the
// same way for every system; one legacy-analyst per system adds only what needs reading: how stale the dependencies
// are, and a risk grade with its reason. Batches are ordered parallel() barriers, so a resumed run replays.

export const NAME = "modernize-portfolio-assess";
const RISKS = ["low", "medium", "high", "critical"];

export const NOTE_SCHEMA = {
  type: "object",
  required: ["system", "dependencyFreshness", "risk", "riskReason"],
  properties: {
    system: { type: "string" }, dependencyFreshness: { type: "string" },
    risk: { type: "string", enum: RISKS }, riskReason: { type: "string" },
  },
};

export const meta = {
  name: NAME,
  description:
    "Portfolio assessment for code-modernization: one legacy-analyst per system judging dependency freshness and " +
    "risk (the numbers come from the runtime). args: { parentDir, systems: [{system, language, ksloc, index}], " +
    "maxAgents, batchSize?, useCustomAgents?, language? }.",
  phases: [{ title: "Survey", detail: "one analyst per system" }],
  argsSchema: {
    type: "object",
    required: ["parentDir", "systems", "maxAgents"],
    properties: { parentDir: { type: "string" }, systems: { type: "array", items: { type: "object" } },
                  maxAgents: { type: "integer", minimum: 1 }, batchSize: { type: "integer", minimum: 1, maximum: 16 },
                  useCustomAgents: { type: "boolean" }, language: { type: "string" } },
  },
};

function normalizeArgs(raw) {
  const a = typeof raw === "string" ? JSON.parse(raw) : raw || {};
  if (typeof a.parentDir !== "string" || !a.parentDir) throw new Error("args.parentDir is required");
  if (!Array.isArray(a.systems) || !a.systems.length ||
      !a.systems.every((s) => s && typeof s.system === "string" && /^[A-Za-z0-9._-]+$/.test(s.system) && s.system !== "..")) {
    throw new Error("args.systems must be the measured rows of `portfolio scan` (plain folder names)");
  }
  const maxAgents = Number(a.maxAgents);
  if (!Number.isInteger(maxAgents) || maxAgents < 1) throw new Error("args.maxAgents (the approved number) is required");
  return { ...a, maxAgents, batchSize: Math.min(16, Math.max(1, Number(a.batchSize) || 8)),
           useCustomAgents: a.useCustomAgents !== false, language: a.language || "Japanese" };
}

export async function run(ctx) {
  const args = normalizeArgs(ctx.args);
  const runnable = args.systems.slice(0, args.maxAgents);
  const notSurveyed = args.systems.slice(args.maxAgents).map((s) => s.system);
  const notes = [];
  ctx.phase("Survey");
  for (let start = 0; start < runnable.length; start += args.batchSize) {
    const batch = runnable.slice(start, start + args.batchSize);
    const results = await ctx.parallel(batch.map((s) => () => ctx.agent([
      `Survey the legacy system "${s.system}" at ${args.parentDir}/${s.system} for a portfolio heat-map.`,
      `Measured already (do not re-measure): ${s.language || "-"}, ${s.ksloc ?? "-"} KSLOC, relative scale index ${s.index ?? "-"}.`,
      "Judge only: dependencyFreshness (how old the pinned framework and library versions are, e.g. 'Struts 1.3.10, EOL 2013'), " +
        "and risk (low, medium, high, critical) with a one-sentence riskReason citing what you saw. Never give a " +
        `duration or a cost. Write prose in ${args.language}. Return only the JSON.`,
    ].join("\n\n"), { label: `survey:${s.system}`, schema: NOTE_SCHEMA,
                      ...(args.useCustomAgents ? { agent: "legacy-analyst" } : {}) })));
    batch.forEach((s, i) => {
      const r = results[i];
      if (!r) notSurveyed.push(s.system);
      else notes.push({ ...r, system: s.system });
    });
    ctx.log(`batch: ${batch.length} systems, ${notes.length} surveyed`);
  }
  return { notes, notSurveyed, stats: { agents: runnable.length, maxAgents: args.maxAgents, workflow: NAME } };
}
