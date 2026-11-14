import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { HANDLE_PATTERN, handleFormatHint, handleFromName, normalizeHandle } = loadSource("../src/lib/handles.ts");

test("the app's handle pattern is exactly the server's", () => {
  const backend = readFileSync(new URL("../../backend/app/services/handles.py", import.meta.url), "utf8");
  const match = backend.match(/^PATTERN = r"(.+)"$/m);
  assert.ok(match, "PATTERN not found in backend/app/services/handles.py");
  assert.equal(HANDLE_PATTERN, match[1]);
});

test("typing hints agree with the rules", () => {
  assert.equal(normalizeHandle("  @Hale-Okafor "), "hale-okafor");
  assert.equal(handleFormatHint("hale-okafor"), null);
  assert.match(handleFormatHint("ab"), /at least 3/);
  assert.match(handleFormatHint("1hale"), /Start with a letter/);
  assert.match(handleFormatHint("hale--okafor"), /single hyphens/);
  assert.match(handleFormatHint("a".repeat(31)), /at most 30/);
});

test("a first suggestion uses whole words from the name", () => {
  assert.equal(handleFromName("Hale & Okafor LLP"), "hale-okafor");
  assert.equal(handleFromName("Ọlá Àdébáyọ̀ Chambers"), "ola-adebayo-chambers");
  assert.equal(handleFromName("Local Builder Test — not a legal practice"), "local-builder-test-not-a");
  assert.equal(handleFromName("2020 Legal Partners"), "legal-partners");
});

test("a public page's link opens the app on that agent, and nothing else gets through", () => {
  const { agentFromLink, profileLink } = loadSource("../src/lib/handles.ts");
  assert.equal(agentFromLink("?agent=%40hale-okafor"), "@hale-okafor");
  assert.equal(agentFromLink("?agent=Hale-Okafor"), "@hale-okafor");
  assert.equal(agentFromLink("?agent=%40okafor.law"), "@okafor.law");
  assert.equal(agentFromLink("?agent=%40%3Cscript%3E"), null);
  assert.equal(agentFromLink("?agent=a"), null);
  assert.equal(agentFromLink("?other=1"), null);
  assert.equal(profileLink("@Hale-Okafor", "https://recourse.example"), "https://recourse.example/@hale-okafor");
});
