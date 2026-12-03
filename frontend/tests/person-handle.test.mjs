// The person's own private handle (D54, identity Requirement 22, task 7.5).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { renameDate } = loadSource("../src/lib/handles.ts");
const { friendlyError } = loadSource("../src/lib/errors.ts");
const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("the next allowed change is a date in words, or nothing once it has passed", () => {
  const now = new Date("2026-11-30T12:00:00Z");
  assert.equal(renameDate("2026-12-29T09:00:00Z", now), "29 December 2026");
  assert.equal(renameDate("2026-11-29T09:00:00Z", now), null);
  assert.equal(renameDate(null, now), null);
  assert.equal(renameDate("not a date", now), null);
});

test("changing too soon keeps the server's sentence; other 429s say Recourse is busy", () => {
  const tooSoon = Object.assign(new Error("You can change your handle once every 30 days."),
    { status: 429, code: "rename_too_soon" });
  assert.equal(friendlyError(tooSoon), "You can change your handle once every 30 days.");
  const busy = Object.assign(new Error("Too many requests"), { status: 429, code: null });
  assert.match(friendlyError(busy), /busy/);
});

test("the client checks and changes the person's own handle on its own routes", () => {
  const api = read("../../packages/core/src/api.ts");
  assert.match(api, /if \(account\) params\.set\("account", "true"\)/);
  assert.match(api, /"PUT", "\/v1\/account\/handle", \{ handle \}/);
});

test("the page says the handle is private and states the 30-day rule", () => {
  const page = read("../src/components/HandlePage.tsx");
  assert.match(page, /Only you can see it/);
  assert.match(page, /30 days/);
  assert.match(page, /<HandleField[^>]*\baccount\b/);
  // It lives in Settings rather than taking a sidebar spot (manual test A1).
  const settings = read("../src/components/SettingsDialog.tsx");
  assert.match(settings, /settings\.handleNote/);
  assert.match(settings, /onOpenHandle/);
  const app = read("../src/App.tsx");
  assert.doesNotMatch(app, /onOpenHandle=\{!account/);
});
