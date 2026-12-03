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
  // Characters that can't be used are named, even when it is also too short.
  assert.equal(handleFormatHint("A!"), "Use only letters a to z, numbers and hyphens. “!” can't be used.");
  assert.match(handleFormatHint("hale_okafor"), /“_” can't be used/);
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

test("a rename note names the day it can change again", () => {
  const { nextRenameDay, renameDay } = loadSource("../src/lib/handles.ts");
  const now = new Date(2026, 11, 1, 12);
  assert.equal(nextRenameDay(now), renameDay(new Date(2026, 11, 31, 12)));
  assert.match(nextRenameDay(now), /31/);
});

test("a failed handle save keeps the server's refusals and words faults plainly", () => {
  const { handleSaveError } = loadSource("../src/lib/handles.ts");
  const problem = (status, message, code) => Object.assign(new Error(message), { status, code });
  const now = new Date(2026, 11, 1, 12);

  // Refusals the server wrote for people are kept as they are.
  assert.equal(handleSaveError(problem(409, "@hale-okafor is taken.", "handle_taken")), "@hale-okafor is taken.");
  assert.equal(handleSaveError(problem(409, "Too similar to @hale-okafor.", "handle_taken")), "Too similar to @hale-okafor.");

  // The two 429 refusals are not "Recourse is busy".
  const held = "You can hold 3 handles for unpublished agents at a time.";
  assert.equal(handleSaveError(problem(429, held, "limit_reached")), held);
  const soon = problem(429, "A published agent's handle can change once every 30 days.", "rename_too_soon");
  assert.match(handleSaveError(soon, "2026-12-20T09:00:00Z", now), /^You can change it again after .*20/);
  assert.equal(handleSaveError(soon, null, now), soon.message);
  assert.equal(handleSaveError(soon, "2026-11-20T09:00:00Z", now), soon.message);

  // Sign-in, connection and server faults get plain wording, never raw text.
  assert.match(handleSaveError(new TypeError("Failed to fetch")), /^Can't reach Recourse/);
  assert.match(handleSaveError(problem(500, "request failed (500)", null)), /^Something went wrong on our side/);
  assert.match(handleSaveError(problem(401, "Not signed in", "sign_in_required")), /^Your sign-in has expired/);
  assert.match(handleSaveError(problem(429, "Too many requests", null)), /^Recourse is busy/);
});
