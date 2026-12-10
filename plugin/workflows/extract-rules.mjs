// modernize-extract-rules: business-rule mining as a Copilot CLI dynamic workflow.
//
// One extractor per shard, in batches; after each batch, one referee per shard re-reads every fresh rule's citation;
// at the end, two independent judges must both confirm every P0 rule before it can anchor the behaviour contract.
// The workflow returns the result shape `rules save` takes; it never touches the filesystem itself (the calling
// skill saves, checks citations and renders).
//
// Resume safety: batches are ordered `parallel()` barriers, never a `pipeline()`. A resumed run replays agent calls
// in spawn order, and `parallel()` spawns in array order, so the order depends only on the args and on earlier
// (journaled) results. The agent budget only ever decides WHETHER to spawn, never the order.
//
// This module only exports `meta` and `run`; extension.mjs registers it with the SDK. That keeps it testable in plain
// Node with a fake ctx.

export const NAME = "modernize-extract-rules";
const CATEGORIES = ["Calculation", "Validation", "Lifecycle", "Policy"];
const PRIORITIES = ["P0", "P1", "P2"];
const CONFIDENCES = ["High", "Medium", "Low"];

const RULE = {
  type: "object",
  required: ["name", "category", "priority", "source", "given", "when", "then", "confidence"],
  properties: {
    name: { type: "string" }, category: { type: "string", enum: CATEGORIES },
    priority: { type: "string", enum: PRIORITIES }, source: { type: "string" },
    plainLanguage: { type: "string" }, given: { type: "string" }, when: { type: "string" }, then: { type: "string" },
    parameters: { type: "string" }, edgeCases: { type: "array", items: { type: "string" } },
    suspectedDefect: { type: "string" }, confidence: { type: "string", enum: CONFIDENCES },
    smeQuestion: { type: "string" },
  },
};
export const EXTRACTION_SCHEMA = {
  type: "object",
  required: ["rules"],
  properties: {
    rules: { type: "array", items: RULE },
    dataObjects: { type: "array", items: { type: "object" } },
    injectionFlags: { type: "array", items: { type: "string" } },
  },
};
export const VERDICT_SCHEMA = {
  type: "object",
  required: ["verdicts"],
  properties: {
    verdicts: {
      type: "array",
      items: {
        type: "object",
        required: ["name", "verdict"],
        properties: {
          name: { type: "string" }, verdict: { type: "string", enum: ["confirmed", "refuted", "corrected"] },
          reason: { type: "string" }, source: { type: "string" },
        },
      },
    },
  },
};
export const JUDGE_SCHEMA = {
  type: "object",
  required: ["verdict"],
  properties: { verdict: { type: "string", enum: ["confirmed", "refuted"] }, reason: { type: "string" } },
};

export const meta = {
  name: NAME,
  description:
    "Business-rule mining for code-modernization: one extractor per shard in batches, a referee per shard for every " +
    "citation, and a two-judge panel per P0 rule. args: { system, legacyRoot, modules: [{name, domain?, files, loc?, " +
    "lines?}], depth?: 'standard'|'thorough', maxAgents, batchSize?, useCustomAgents?, language? }. Returns the " +
    "result `rules save` takes.",
  phases: [
    { title: "Extract", detail: "one extractor per shard, in batches" },
    { title: "Verify", detail: "one referee per shard re-reads every fresh rule's citation" },
    { title: "P0 panel", detail: "two independent judges per surviving P0 rule" },
  ],
  argsSchema: {
    type: "object",
    required: ["system", "legacyRoot", "modules", "maxAgents"],
    properties: {
      system: { type: "string" }, legacyRoot: { type: "string" },
      modules: { type: "array", items: { type: "object" } },
      depth: { type: "string", enum: ["standard", "thorough"] },
      maxAgents: { type: "integer", minimum: 3 }, batchSize: { type: "integer", minimum: 1, maximum: 16 },
      useCustomAgents: { type: "boolean" }, language: { type: "string" },
    },
  },
};

const GRANULARITY = {
  standard:
    "Write the rules a domain expert would put on a one-page specification: usually one rule per 40 to 80 lines of " +
    "real logic, with the cases of one decision grouped in one rule.",
  thorough:
    "One rule per business decision or calculation, with no target number: decisions with their own condition and " +
    "outcome are separate rules, and every threshold, rate and outcome must appear in one. Plumbing gets no rule.",
};

function normalizeArgs(raw) {
  const a = typeof raw === "string" ? JSON.parse(raw) : raw || {};
  if (typeof a.system !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(a.system)) {
    throw new Error("args.system must be a plain system name (letters, digits, '-', '_')");
  }
  if (typeof a.legacyRoot !== "string" || !a.legacyRoot) throw new Error("args.legacyRoot is required");
  if (!Array.isArray(a.modules) || a.modules.length === 0) throw new Error("args.modules must be a non-empty shard list");
  const modules = a.modules.filter((m) => m && typeof m.name === "string" && Array.isArray(m.files) && m.files.length);
  if (modules.length !== a.modules.length) throw new Error("every shard needs a name and a non-empty files list");
  const maxAgents = Number(a.maxAgents);
  if (!Number.isInteger(maxAgents) || maxAgents < 3) throw new Error("args.maxAgents (the approved number) is required");
  return {
    system: a.system,
    legacyRoot: a.legacyRoot,
    modules,
    depth: a.depth === "thorough" ? "thorough" : "standard",
    maxAgents,
    batchSize: Math.min(16, Math.max(1, Number(a.batchSize) || 8)),
    useCustomAgents: a.useCustomAgents !== false,
    language: typeof a.language === "string" ? a.language : "Japanese",
  };
}

function scope(shard) {
  const range = Array.isArray(shard.lines) ? ` (only lines ${shard.lines[0]}-${shard.lines[1]})` : "";
  return shard.files.map((f) => `- ${f}${range}`).join("\n");
}

function extractPrompt(args, shard) {
  return [
    `Extract the business rules of shard "${shard.name}" of the legacy system "${args.system}".`,
    `Legacy root (cite paths relative to it): ${args.legacyRoot}`,
    `Read these files whole, and nothing else unless a rule needs a definition from elsewhere:\n${scope(shard)}`,
    GRANULARITY[args.depth],
    `Write the prose fields in ${args.language}. Return only the JSON your instructions describe (rules, dataObjects, injectionFlags).`,
  ].join("\n\n");
}

function refereePrompt(args, shard, rules) {
  return [
    `Act as REFEREE for shard "${shard.name}" of the legacy system "${args.system}".`,
    `Legacy root: ${args.legacyRoot}`,
    "For each rule card below, open its cited lines (and a few around them) and decide whether the executable code " +
      "there implements the rule as stated, with these values. Return only the verdicts JSON.",
    JSON.stringify(rules.map(({ shard: _s, ...card }) => card), null, 2),
  ].join("\n\n");
}

function judgePrompt(args, rule, which) {
  return [
    `You are judge ${which} of two, working independently, for one P0 business rule of the legacy system "${args.system}".`,
    `Legacy root: ${args.legacyRoot}`,
    "P0 rules anchor the behaviour contract of the new system, so a wrong one is costly. Open the cited code and decide " +
      "whether it implements exactly this rule. Answer only {\"verdict\": \"confirmed\" | \"refuted\", \"reason\": \"...\"}.",
    JSON.stringify(rule, null, 2),
  ].join("\n\n");
}

/** Runs the workflow. `ctx` is the SDK's workflow context (agent, parallel, phase, log, step). */
export async function run(ctx) {
  const args = normalizeArgs(ctx.args);
  let agents = 0;
  const agentOptions = (label, schema) => ({
    label,
    schema,
    ...(args.useCustomAgents ? { agent: "business-rules-extractor" } : {}),
  });
  const call = (prompt, label, schema) => {
    agents += 1;
    return () => ctx.agent(prompt, agentOptions(label, schema));
  };

  const confirmed = [];
  const rejected = [];
  const unverified = [];
  const dataObjects = new Map();
  const injectionFlags = [];
  const completeShards = [];
  const skippedShards = [];
  const failedShards = [];

  for (let start = 0; start < args.modules.length; start += args.batchSize) {
    const batch = args.modules.slice(start, start + args.batchSize);
    // Each shard needs an extractor and a referee; spawn only what the approved number still covers.
    const runnable = [];
    for (const shard of batch) {
      if (agents + 2 * (runnable.length + 1) <= args.maxAgents) runnable.push(shard);
      else skippedShards.push(shard.name);
    }
    if (!runnable.length) continue;

    ctx.phase("Extract");
    const extracted = await ctx.parallel(
      runnable.map((shard) => call(extractPrompt(args, shard), `extract:${shard.name}`, EXTRACTION_SCHEMA)),
    );
    ctx.phase("Verify");
    const refereed = await ctx.parallel(
      runnable.map((shard, i) => {
        const result = extracted[i];
        const rules = result && Array.isArray(result.rules) ? result.rules : [];
        if (!rules.length) return async () => ({ verdicts: [] });
        return call(refereePrompt(args, shard, rules), `verify:${shard.name}`, VERDICT_SCHEMA);
      }),
    );

    runnable.forEach((shard, i) => {
      const result = extracted[i];
      if (!result) {
        failedShards.push(shard.name);
        return;
      }
      for (const obj of result.dataObjects || []) if (obj && obj.name) dataObjects.set(obj.name, obj);
      for (const flag of result.injectionFlags || []) if (flag) injectionFlags.push(flag);
      const rules = (result.rules || []).map((r) => ({ ...r, shard: shard.name }));
      const verdicts = refereed[i];
      if (!verdicts && rules.length) {
        rules.forEach((r) => unverified.push({ name: r.name, source: r.source, shard: shard.name }));
        failedShards.push(shard.name);
        return;
      }
      const byName = new Map((verdicts ? verdicts.verdicts : []).map((v) => [v.name, v]));
      for (const rule of rules) {
        const v = byName.get(rule.name);
        if (!v) unverified.push({ name: rule.name, source: rule.source, shard: shard.name });
        else if (v.verdict === "refuted") rejected.push({ name: rule.name, source: rule.source, reason: v.reason || "" });
        else confirmed.push(v.verdict === "corrected" && v.source ? { ...rule, source: v.source } : rule);
      }
      completeShards.push(shard.name);
    });
    ctx.log(`batch ${start / args.batchSize + 1}: ${runnable.length} shards, ${confirmed.length} rules so far, ` +
            `${agents} of ${args.maxAgents} agents`);
  }

  // Two independent judges per P0 rule; a rule stays only when both confirm it.
  const p0 = confirmed.filter((r) => r.priority === "P0");
  const judged = [];
  for (const rule of p0) if (agents + 2 * (judged.length + 1) <= args.maxAgents) judged.push(rule);
  if (judged.length) {
    ctx.phase("P0 panel");
    const verdicts = await ctx.parallel(
      judged.flatMap((rule) => [1, 2].map((which) =>
        call(judgePrompt(args, rule, which), `judge${which}:${rule.shard}:${rule.name}`, JUDGE_SCHEMA))),
    );
    judged.forEach((rule, i) => {
      const [a, b] = [verdicts[2 * i], verdicts[2 * i + 1]];
      const index = confirmed.indexOf(rule);
      if (a && b && a.verdict === "confirmed" && b.verdict === "confirmed") return;
      confirmed.splice(index, 1);
      if ((a && a.verdict === "refuted") || (b && b.verdict === "refuted")) {
        rejected.push({ name: rule.name, source: rule.source, reason: (a && a.reason) || (b && b.reason) || "P0 panel" });
      } else {
        unverified.push({ name: rule.name, source: rule.source, shard: rule.shard });
      }
    });
  }
  for (const rule of p0.filter((r) => !judged.includes(r))) {
    confirmed.splice(confirmed.indexOf(rule), 1);
    unverified.push({ name: rule.name, source: rule.source, shard: rule.shard });
  }

  return {
    confirmedRules: confirmed,
    rejectedRules: rejected,
    unverifiedRules: unverified,
    dataObjects: [...dataObjects.values()],
    injectionFlags,
    stats: {
      depth: args.depth,
      agents,
      maxAgents: args.maxAgents,
      completeShards,
      skippedShards: [...skippedShards, ...failedShards],
      rerunModules: args.modules.filter((m) => skippedShards.includes(m.name) || failedShards.includes(m.name)),
      workflow: NAME,
    },
  };
}
