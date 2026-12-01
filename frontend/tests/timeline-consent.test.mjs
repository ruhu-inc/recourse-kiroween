import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { factLabel } = loadSource("../src/lib/factLabels.ts");
const { MatterTimeline } = loadSource("../src/components/MatterTimeline.tsx", (id) =>
  id === "./MessageContent" ? { MessageContent: ({ text }) => text } : require(id));

test("fact keys read as words", () => {
  assert.equal(factLabel("tenancy_end_date"), "Tenancy end date");
  assert.equal(factLabel("jurisdiction"), "Jurisdiction");
  assert.equal(factLabel("dob"), "Date of birth");
});

test("a sharing approval is shown as the person's consent, not a lawyer review", () => {
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, { items: [
    { kind: "consent", text: "You approved asking “Do you handle this?” and sharing jurisdiction." },
  ] }));
  assert.match(html, /event-consent/);
  assert.match(html, /You approved asking/);
  assert.doesNotMatch(html, /Lawyer review/);
});

const { turnContent } = loadSource("../src/lib/turnContent.ts");
const { summaryLine, hadSomethingToMatch } = loadSource("../src/components/LawyerDirectory.tsx", (id) => {
  if (id.startsWith("lucide-react") || id === "react") return require(id);
  if (id === "../i18n/i18n") return loadSource("../src/i18n/i18n.ts");
  return new Proxy({}, { get: () => () => null });
});

test("a failed request is shown in plain words and never as the agent's own voice", () => {
  const item = turnContent({ role: "event", kind: "failed", text: "", data: {
    recipient_agent_id: "a1", recipient_display_name: "Hale Desk",
    reason_code: "no_deadline", reason: "it needs renewed permission" } });
  assert.equal(item.kind, "system");
  assert.match(item.text, /could not be processed: it needs renewed permission/);
  assert.match(item.text, /Hale Desk/);
});

test("an unknown event kind is a neutral update", () => {
  const item = turnContent({ role: "event", kind: "brand_new_kind", text: "", data: { recipient_display_name: "Hale Desk" } });
  assert.equal(item.kind, "system");
  assert.doesNotMatch(item.text, /Hale Desk|brand_new_kind/);
});

test("an empty lawyer list says nothing matched only when there was something to match", () => {
  const base = { matches: [], matter_id: null, matter_topic: null, matter_jurisdiction: null, query: "" };
  assert.equal(hadSomethingToMatch(base), false);
  assert.equal(hadSomethingToMatch({ ...base, query: "tenancy" }), true);
  assert.equal(hadSomethingToMatch({ ...base, matter_jurisdiction: "Scotland" }), true);
  assert.doesNotMatch(summaryLine({ ...base, query: "x", matches: [{}] }, null), /everyone/i);
});
