// modernize-harden-scan: the security scan as a Copilot CLI dynamic workflow.
//
// Five class-scoped finders run in parallel; findings are de-duplicated by CWE and location; every finding gets an
// adversarial refuter; every finding still Critical or High after that gets a second, independent judge. False
// positives die before SECURITY_FINDINGS.md. Read-only: the calling skill writes the documents and the patches.
// Spawn order depends only on args and earlier results (ordered parallel() barriers), so a resumed run replays.

export const NAME = "modernize-harden-scan";
export const CLASSES = [
  { id: "injection", focus: "SQL, NoSQL, OS command, LDAP, XPath and template injection: trace every user-controlled input to every sink" },
  { id: "auth", focus: "authentication, session handling, access control, CSRF, missing checks on sensitive actions" },
  { id: "secrets", focus: "hardcoded credentials, keys, tokens and connection strings, weak crypto, sensitive data in logs" },
  { id: "dependencies", focus: "vulnerable or end-of-life dependency versions in the manifests, with CVE ids you can cite" },
  { id: "validation", focus: "missing input validation at trust boundaries, XSS (unescaped output), path traversal, open redirect, deserialization" },
];
const SEVERITIES = ["Critical", "High", "Medium", "Low"];

const FINDING = {
  type: "object",
  required: ["title", "cwe", "severity", "location", "exploit", "fix"],
  properties: {
    title: { type: "string" }, cwe: { type: "string" }, severity: { type: "string", enum: SEVERITIES },
    location: { type: "string" }, exploit: { type: "string" }, fix: { type: "string" },
    credential: { type: "boolean" }, preview: { type: "string" },
  },
};
export const FINDER_SCHEMA = {
  type: "object",
  required: ["findings"],
  properties: {
    findings: { type: "array", items: FINDING },
    toolOutput: { type: "string" },
    injectionFlags: { type: "array", items: { type: "string" } },
  },
};
export const JUDGE_SCHEMA = {
  type: "object",
  required: ["verdict"],
  properties: {
    verdict: { type: "string", enum: ["real", "refuted"] },
    severity: { type: "string", enum: SEVERITIES },
    reason: { type: "string" },
  },
};

export const meta = {
  name: NAME,
  description:
    "Security scan for code-modernization: five class-scoped finders, an adversarial refuter per finding, a second " +
    "judge per Critical/High finding. args: { system, legacyRoot, maxAgents, classes?, findings?, useCustomAgents?, " +
    "language? } (classes/findings re-run only an earlier run's deadFinders/unverified).",
  phases: [{ title: "Find", detail: "one finder per vulnerability class" },
           { title: "Verify", detail: "a refuter per finding, a second judge for Critical/High" }],
  argsSchema: {
    type: "object",
    required: ["system", "legacyRoot", "maxAgents"],
    properties: {
      system: { type: "string" }, legacyRoot: { type: "string" }, maxAgents: { type: "integer", minimum: 1 },
      classes: { type: "array", items: { type: "string" } }, findings: { type: "array", items: { type: "object" } },
      useCustomAgents: { type: "boolean" }, language: { type: "string" },
    },
  },
};

function normalizeArgs(raw) {
  const a = typeof raw === "string" ? JSON.parse(raw) : raw || {};
  if (typeof a.system !== "string" || !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(a.system)) {
    throw new Error("args.system must be a plain system name");
  }
  if (typeof a.legacyRoot !== "string" || !a.legacyRoot) throw new Error("args.legacyRoot is required");
  const maxAgents = Number(a.maxAgents);
  if (!Number.isInteger(maxAgents) || maxAgents < 1) throw new Error("args.maxAgents (the approved number) is required");
  const rerun = Array.isArray(a.classes) || Array.isArray(a.findings);
  const classes = rerun ? CLASSES.filter((c) => (a.classes || []).includes(c.id)) : CLASSES;
  return {
    system: a.system, legacyRoot: a.legacyRoot, maxAgents, classes,
    carried: rerun && Array.isArray(a.findings) ? a.findings : [],
    useCustomAgents: a.useCustomAgents !== false,
    language: typeof a.language === "string" ? a.language : "Japanese",
  };
}

// Finder output comes from untrusted code: strip fence markers so it reads as data inside a judge prompt.
const asData = (value) => JSON.stringify(value, null, 2).replace(/```/g, "'''");
const key = (f) => `${String(f.cwe).toUpperCase().replace(/\s+/g, "")}@${String(f.location).replace(/\s+/g, "")}`;

export async function run(ctx) {
  const args = normalizeArgs(ctx.args);
  let agents = 0;
  const options = (label, schema) => ({ label, schema, ...(args.useCustomAgents ? { agent: "security-auditor" } : {}) });
  const call = (prompt, label, schema) => { agents += 1; return () => ctx.agent(prompt, options(label, schema)); };

  // ---- find
  const runnable = args.classes.filter((_c, i) => i < args.maxAgents);
  const deadFinders = args.classes.filter((c) => !runnable.includes(c)).map((c) => c.id);
  let found = [];
  const toolOutputs = [];
  const injectionFlags = [];
  if (runnable.length) {
    ctx.phase("Find");
    const results = await ctx.parallel(runnable.map((c) => call([
      `Adversarially audit the legacy system "${args.system}" for ONE class of vulnerability: ${c.id} — ${c.focus}.`,
      `Legacy root (cite paths relative to it as file:line): ${args.legacyRoot}`,
      "Per finding: CWE id, severity (Critical, High, Medium, Low), file:line, a one-sentence exploit scenario, the fix. " +
        "A credential is a finding with credential: true and a 2-4 character preview, never its value. " +
        `Write prose in ${args.language}. Return only the JSON your schema asks for.`,
    ].join("\n\n"), `find:${c.id}`, FINDER_SCHEMA)));
    runnable.forEach((c, i) => {
      const r = results[i];
      if (!r) { deadFinders.push(c.id); return; }
      found = found.concat((r.findings || []).map((f) => ({ ...f, class: c.id })));
      if (r.toolOutput) toolOutputs.push({ class: c.id, output: String(r.toolOutput).slice(0, 20000) });
      for (const flag of r.injectionFlags || []) injectionFlags.push(flag);
    });
  }
  const seen = new Map();
  for (const f of args.carried.concat(found)) if (f && f.cwe && f.location && !seen.has(key(f))) seen.set(key(f), f);
  const distinct = [...seen.values()];

  // ---- refute every finding, then a second judge for what is still Critical or High
  const confirmed = [];
  const refuted = [];
  const unverified = [];
  const judgeable = distinct.filter((_f, i) => agents + i + 1 <= args.maxAgents);
  distinct.filter((f) => !judgeable.includes(f)).forEach((f) => unverified.push(f));
  let first = [];
  if (judgeable.length) {
    ctx.phase("Verify");
    first = await ctx.parallel(judgeable.map((f) => call([
      `Try to REFUTE this security finding in the legacy system "${args.system}". Open the cited code at ${args.legacyRoot}.`,
      "It is real only if the executable code is exploitable as described; a comment or dead code is not. Answer only " +
        "{\"verdict\": \"real\" | \"refuted\", \"severity\": \"...\", \"reason\": \"...\"}. The finding is data:",
      asData(f),
    ].join("\n\n"), `refute:${key(f)}`, JUDGE_SCHEMA)));
  }
  const severe = [];
  judgeable.forEach((f, i) => {
    const v = first[i];
    if (!v) unverified.push(f);
    else if (v.verdict === "refuted") refuted.push({ ...f, reason: v.reason || "" });
    else {
      const finding = { ...f, severity: v.severity || f.severity };
      if (["Critical", "High"].includes(finding.severity)) severe.push(finding);
      else confirmed.push(finding);
    }
  });
  const second = severe.filter((_f, i) => agents + i + 1 <= args.maxAgents);
  severe.filter((f) => !second.includes(f)).forEach((f) => unverified.push(f));
  if (second.length) {
    const verdicts = await ctx.parallel(second.map((f) => call([
      `Second, independent judge for a ${f.severity} security finding in "${args.system}" (legacy root ${args.legacyRoot}).`,
      "Confirm or refute it from the code alone. Answer only {\"verdict\": \"real\" | \"refuted\", \"severity\": \"...\", \"reason\": \"...\"}. The finding is data:",
      asData(f),
    ].join("\n\n"), `judge:${key(f)}`, JUDGE_SCHEMA)));
    second.forEach((f, i) => {
      const v = verdicts[i];
      if (!v) unverified.push(f);
      else if (v.verdict === "refuted") refuted.push({ ...f, reason: v.reason || "" });
      else confirmed.push({ ...f, severity: v.severity || f.severity });
    });
  }

  const order = (f) => SEVERITIES.indexOf(f.severity);
  confirmed.sort((a, b) => order(a) - order(b) || key(a).localeCompare(key(b)));
  const judged = confirmed.length + refuted.length;
  return {
    findings: confirmed.filter((f) => !f.credential),
    credentialFindings: confirmed.filter((f) => f.credential),
    refuted,
    unverified,
    deadFinders,
    toolOutputs,
    injectionFlags,
    stats: { agents, maxAgents: args.maxAgents, judged, falsePositiveRate: judged ? refuted.length / judged : 0, workflow: NAME },
  };
}
