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
