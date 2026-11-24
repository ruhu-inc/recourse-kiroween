import assert from "node:assert/strict";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { recentMatters, matterState, startedOn } = loadSource("../src/components/RecentMatters.tsx");
const { isAcceptedDocument, ACCEPTED_DOCUMENT_HINT } = loadSource("../src/lib/api.ts");
const { factGroup, groupFacts } = loadSource("../src/lib/factGroups.ts");

const matter = (id, created_at, jurisdiction = "England & Wales") =>
  ({ id, topic: `Matter ${id}`, jurisdiction, status: "open", created_at });

test("home lists the three newest matters, newest first", () => {
  const list = [
    matter("a", "2026-11-01T10:00:00Z"), matter("b", "2026-11-09T10:00:00Z"),
    matter("c", "2026-11-05T10:00:00Z"), matter("d", "2026-11-07T10:00:00Z"),
  ];
  assert.deepEqual(recentMatters(list).map((m) => m.id), ["b", "d", "c"]);
});

test("each recent matter shows the one thing waiting on the person", () => {
  assert.deepEqual(matterState(matter("a", ""), 2), { text: "2 details to confirm", needsYou: true });
  assert.deepEqual(matterState(matter("a", ""), 1), { text: "1 detail to confirm", needsYou: true });
  assert.deepEqual(matterState(matter("a", "", null), 0), { text: "Confirm where it's happening", needsYou: true });
  assert.deepEqual(matterState(matter("a", ""), null), { text: "England & Wales", needsYou: false });
});

test("the start date reads as today, yesterday or a short date", () => {
  const now = new Date(2026, 10, 24, 15, 0);
  assert.equal(startedOn(new Date(2026, 10, 24, 9, 0).toISOString(), now), "Started today");
  assert.equal(startedOn(new Date(2026, 10, 23, 23, 0).toISOString(), now), "Started yesterday");
  assert.match(startedOn(new Date(2026, 10, 3).toISOString(), now), /^Started .*3/);
  assert.doesNotMatch(startedOn(new Date(2026, 10, 3).toISOString(), now), /2026/);
  assert.match(startedOn(new Date(2025, 0, 3).toISOString(), now), /2025/);
  assert.equal(startedOn("not a date", now), "");
});

test("dropped files are accepted by extension or type, the same list as the paperclip", () => {
  assert.equal(isAcceptedDocument({ name: "Lease.PDF", type: "" }), true);
  assert.equal(isAcceptedDocument({ name: "letter.docx", type: "" }), true);
  assert.equal(isAcceptedDocument({ name: "photo", type: "image/jpeg" }), true);
  assert.equal(isAcceptedDocument({ name: "notes.txt", type: "text/plain" }), false);
  assert.equal(isAcceptedDocument({ name: "old.doc", type: "application/msword" }), false);
  assert.match(ACCEPTED_DOCUMENT_HINT, /PDF.*Word.*PNG.*JPEG.*20 MB/);
});

test("answered details are grouped as People, Dates, Place, Money, then the rest", () => {
  assert.equal(factGroup("jurisdiction"), "place");
  assert.equal(factGroup("landlord_address"), "place");
  assert.equal(factGroup("landlord_name"), "people");
  assert.equal(factGroup("deposit_amount"), "money");
  assert.equal(factGroup("deposit_paid_date"), "dates");
  assert.equal(factGroup("dob"), "dates");
  assert.equal(factGroup("landlord_type"), "people");
  assert.equal(factGroup("repair_issue"), "other");
  const grouped = groupFacts(["repair_issue", "deposit_amount", "landlord_name", "jurisdiction"], (k) => k);
  assert.deepEqual(grouped.map((g) => g.group), ["people", "place", "money", "other"]);
});
