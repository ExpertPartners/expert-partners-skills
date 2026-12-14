import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { URL } from "node:url";

test("Hub incident guidance follows the serving revision across the connector and operating skills", () => {
	for (const path of [
		"AGENTS.md",
		"connectors/factory-connection/src/index.ts",
		"plugins/operating-doctrine/skills/ai-capability-routing/SKILL.md",
		"plugins/operating-doctrine/skills/build-standard/SKILL.md",
		"plugins/operating-doctrine/skills/factory-operator/SKILL.md",
		"plugins/operating-doctrine/skills/factory-operator/reference/factory-connection.md",
		"plugins/operating-doctrine/skills/operating-doctrine/SKILL.md"
	]) {
		const source = readFileSync(new URL("../../../" + path, import.meta.url), "utf8");
		assert.match(source, /Expert Partners Hub runs on Google Cloud Run/, path);
		assert.match(source, /revision serving traffic.*time window/, path);
		assert.doesNotMatch(source, /Replit hosts the Hub|Hub (is hosted|runs) on Replit/i, path);
	}
});
