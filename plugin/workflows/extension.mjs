// code-modernization: registers the plugin's dynamic workflows with Copilot CLI.
// Installed into a project's .github/extensions/code-modernization/ by `modernize workflows install`; the CLI provides
// @microsoft/copilot-sdk to extensions, so nothing needs to be installed with npm.
import { defineWorkflow, joinSession } from "@microsoft/copilot-sdk/extension";
import * as extractRules from "./extract-rules.mjs";
import * as hardenScan from "./harden-scan.mjs";
import * as upliftDeltas from "./uplift-deltas.mjs";
import * as upliftMigrate from "./uplift-migrate.mjs";
import * as reimagineScaffold from "./reimagine-scaffold.mjs";
import * as portfolioAssess from "./portfolio-assess.mjs";

const workflows = [extractRules, hardenScan, upliftDeltas, upliftMigrate, reimagineScaffold, portfolioAssess].map((module) => defineWorkflow({ meta: module.meta, run: module.run }));

await joinSession({ workflows });
