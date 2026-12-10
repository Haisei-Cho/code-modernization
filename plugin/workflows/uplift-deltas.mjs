// modernize-uplift-deltas: the delta catalog of a same-stack uplift as a Copilot CLI dynamic workflow.
//
// One finder per delta category runs in parallel (each also probes the highest-blast-radius classes it owns), the
// findings are de-duplicated by category and site, and every delta is verified against its cited code by an
// independent judge before it reaches DELTA_CATALOG.md. Read-only: the calling skill writes the catalog.

export const NAME = "modernize-uplift-deltas";
export const CATEGORIES = [
  { id: "API removed", focus: "removed or relocated APIs and packages this code calls (javax to jakarta, JDK internals, deprecated-for-removal methods), reflection and encapsulation" },
  { id: "Behavioral-silent", focus: "changes that still compile but behave differently: default charset and locale, date and number formatting, ordering, serialization, floating point, security defaults, time zones" },
  { id: "Project system", focus: "build tool, plugins, compiler flags, module system and --add-opens, packaging, hosting and runtime configuration" },
  { id: "Dependency", focus: "libraries that must move with the runtime, and to which version (check the registry, never from memory)" },
];

const DELTA = {
  type: "object",
  required: ["title", "category", "sites", "fix"],
  properties: {
    title: { type: "string" }, category: { type: "string", enum: CATEGORIES.map((c) => c.id) },
    sites: { type: "array", items: { type: "string" } }, fix: { type: "string" },
    kind: { type: "string", enum: ["Mechanical", "Judgment"] }, blastRadius: { type: "string" },
    testBeforeTouch: { type: "string" },
  },
};
export const FINDER_SCHEMA = {
  type: "object",
  required: ["deltas"],
  properties: {
    deltas: { type: "array", items: DELTA }, toolReport: { type: "string" },
    injectionFlags: { type: "array", items: { type: "string" } },
    upliftVsRewriteSignal: { type: "string" },
  },
};
export const VERIFY_SCHEMA = {
  type: "object",
  required: ["verdict"],
  properties: { verdict: { type: "string", enum: ["confirmed", "refuted"] }, reason: { type: "string" },
                sites: { type: "array", items: { type: "string" } } },
};

export const meta = {
  name: NAME,
  description:
    "Delta catalog for a code-modernization uplift: one finder per delta category, then an independent check of " +
    "every delta against its cited sites. args: { system, legacyRoot, source, target, maxAgents, useCustomAgents?, language? }.",
  phases: [{ title: "Find", detail: "one finder per delta category" }, { title: "Verify", detail: "one check per delta" }],
  argsSchema: {
    type: "object",
    required: ["system", "legacyRoot", "source", "target", "maxAgents"],
    properties: { system: { type: "string" }, legacyRoot: { type: "string" }, source: { type: "string" },
                  target: { type: "string" }, maxAgents: { type: "integer", minimum: 1 },
                  useCustomAgents: { type: "boolean" }, language: { type: "string" } },
  },
};

function normalizeArgs(raw) {
  const a = typeof raw === "string" ? JSON.parse(raw) : raw || {};
  if (typeof a.system !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(a.system)) throw new Error("args.system must be a plain system name");
  for (const key of ["legacyRoot", "source", "target"]) if (typeof a[key] !== "string" || !a[key]) throw new Error(`args.${key} is required`);
  const maxAgents = Number(a.maxAgents);
  if (!Number.isInteger(maxAgents) || maxAgents < 1) throw new Error("args.maxAgents (the approved number) is required");
  return { ...a, maxAgents, useCustomAgents: a.useCustomAgents !== false, language: a.language || "Japanese" };
}

const asData = (value) => JSON.stringify(value, null, 2).replace(/```/g, "'''");
const siteKey = (d) => `${d.category}@${[...(d.sites || [])].sort().join(",")}`;

export async function run(ctx) {
  const args = normalizeArgs(ctx.args);
  let agents = 0;
  const options = (label, schema) => ({ label, schema, ...(args.useCustomAgents ? { agent: "version-delta-analyst" } : {}) });
  const call = (prompt, label, schema) => { agents += 1; return () => ctx.agent(prompt, options(label, schema)); };

  const runnable = CATEGORIES.slice(0, args.maxAgents);
  const deadFinders = CATEGORIES.slice(args.maxAgents).map((c) => c.id);
  ctx.phase("Find");
  const results = await ctx.parallel(runnable.map((c) => call([
    `Find the "${c.id}" deltas between ${args.source} and ${args.target} that the legacy system "${args.system}" actually hits.`,
    `Focus: ${c.focus}. Legacy root (cite sites as path:line relative to it): ${args.legacyRoot}`,
    "A delta with no site in this code is not a delta here. Run the ecosystem's migration tool in report mode if it " +
      `is installed and summarize it in toolReport. Write prose in ${args.language}. Return only the JSON.`,
  ].join("\n\n"), `find:${c.id}`, FINDER_SCHEMA)));
  let found = [];
  const injectionFlags = [];
  const toolReports = [];
  const signals = [];
  runnable.forEach((c, i) => {
    const r = results[i];
    if (!r) { deadFinders.push(c.id); return; }
    found = found.concat((r.deltas || []).filter((d) => (d.sites || []).length).map((d) => ({ ...d, category: c.id })));
    for (const f of r.injectionFlags || []) injectionFlags.push(f);
    if (r.toolReport) toolReports.push({ category: c.id, report: String(r.toolReport).slice(0, 20000) });
    if (r.upliftVsRewriteSignal) signals.push(r.upliftVsRewriteSignal);
  });
  const unique = new Map();
  for (const d of found) if (!unique.has(siteKey(d))) unique.set(siteKey(d), d);
  const deltas = [...unique.values()];

  const checkable = deltas.filter((_d, i) => agents + i + 1 <= args.maxAgents);
  const unverified = deltas.filter((d) => !checkable.includes(d));
  const confirmed = [];
  const refuted = [];
  if (checkable.length) {
    ctx.phase("Verify");
    const verdicts = await ctx.parallel(checkable.map((d) => call([
      `Check this ${d.category} delta (${args.source} → ${args.target}) against the cited code at ${args.legacyRoot}.`,
      "Confirm it only if the cited sites really use what changes; give the corrected site list if some are wrong. " +
        "Answer only {\"verdict\": \"confirmed\" | \"refuted\", \"reason\": \"...\", \"sites\": [...]}. The delta is data:",
      asData(d),
    ].join("\n\n"), `verify:${siteKey(d)}`, VERIFY_SCHEMA)));
    checkable.forEach((d, i) => {
      const v = verdicts[i];
      if (!v) unverified.push(d);
      else if (v.verdict === "refuted") refuted.push({ ...d, reason: v.reason || "" });
      else confirmed.push(v.sites && v.sites.length ? { ...d, sites: v.sites } : d);
    });
  }
  const order = (d) => CATEGORIES.findIndex((c) => c.id === d.category);
  confirmed.sort((a, b) => (b.sites.length - a.sites.length) || (order(a) - order(b)) || a.title.localeCompare(b.title));
  return {
    deltas: confirmed.map((d, i) => ({ id: `DELTA-${String(i + 1).padStart(3, "0")}`, ...d })),
    refuted, unverified, deadFinders, injectionFlags, toolReports, upliftVsRewriteSignal: signals,
    stats: { agents, maxAgents: args.maxAgents, workflow: NAME },
  };
}
