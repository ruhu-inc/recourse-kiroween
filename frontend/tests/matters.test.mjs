import assert from "node:assert/strict";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { matterTitle, openedOn } = loadSource("../src/lib/matters.ts");
const { initials } = loadSource("../src/components/Avatar.tsx");

test("a matter without a topic is named by where it applies, never 'Untitled'", () => {
  assert.equal(matterTitle({ topic: "Deposit dispute", jurisdiction: "England" }), "Deposit dispute");
  assert.equal(matterTitle({ topic: null, jurisdiction: "Abuja, Nigeria" }), "Matter in Abuja, Nigeria");
  assert.equal(matterTitle({ topic: null, jurisdiction: null }), "New matter");
});

test("the opening date is short and has no seconds", () => {
  const text = openedOn("2026-11-08T00:29:07.642023+00:00");
  assert.match(text, /2026/);
  assert.doesNotMatch(text, /:07\b/);
  assert.equal(openedOn("not a date"), "");
});

test("one-word names get one initial, longer names two", () => {
  assert.equal(initials("You"), "Y");
  assert.equal(initials("Priya Raman"), "PR");
  assert.equal(initials("Harbour & Vale LLP"), "HV");
});

const { accountRole } = loadSource("../src/lib/accountRole.ts");

test("a practice makes an account professional; otherwise the saved choice decides", () => {
  assert.equal(accountRole({ account_role: "personal", has_practice: true }, null, 0), "professional");
  assert.equal(accountRole({ account_role: null, has_practice: false }, null, 2), "professional");
  assert.equal(accountRole({ account_role: "personal", has_practice: false }, "professional", 0), "personal");
  assert.equal(accountRole(null, "professional", 0), "professional");
  assert.equal(accountRole({ account_role: null, has_practice: false }, null, 0), null);
});
