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
  assert.match(item.text, /didn't go through: it needs renewed permission/);
  assert.match(item.text, /Hale Desk/);
});

test("a generic failure leaves out the meaningless reason", () => {
  const item = turnContent({ role: "event", kind: "failed", text: "", data: {
    recipient_agent_id: "a1", recipient_display_name: "Hale Desk", reason: "processing did not complete" } });
  assert.equal(item.text, "Your message to Hale Desk didn't go through. It's saved, so you can send it again.");
});

const { collapseRequestTurns } = loadSource("../src/lib/turnContent.ts");
let seq = 0;
const ev = (kind, data = {}, at) => ({ id: `t${++seq}`, role: "event", kind, text: "", seq,
  created_at: at ?? `2026-12-04T10:0${seq % 10}:00Z`,
  data: { recipient_agent_id: "firm-1", recipient_display_name: "Adeyemi assistant",
    responding_owner_display_name: "Adeyemi Tenancy Chambers", ...data } });
const said = (text) => ({ id: `u${++seq}`, role: "user", kind: null, text, data: {}, seq });

test("retries after failures and the review wait show as one line where the request was made", () => {
  const first = ev("request_sent");
  const turns = [said("hi"), first, ev("failed"), ev("request_sent"), ev("failed"),
    said("meanwhile"), ev("request_sent"), ev("waiting", { outcome: "review_opened" })];
  const out = collapseRequestTurns(turns);
  assert.deepEqual(out.map((t) => t.kind ?? t.text), ["hi", "waiting", "meanwhile"]);
  assert.equal(out[1].created_at, first.created_at);
  const line = turnContent(out[1]);
  assert.equal(line.text, "Adeyemi Tenancy Chambers' AI drafted a reply. A lawyer is reviewing it before you see it.");
  assert.equal(line.actor, undefined);
});

test("once the firm's reply arrives its request line goes; only the reply is shown", () => {
  const out = collapseRequestTurns([ev("request_sent"), ev("waiting", { outcome: "review_opened" }),
    ev("reply", { provenance: "human_reviewed", reply_text: "Yes, we can help." })]);
  assert.deepEqual(out.map((t) => t.kind), ["reply"]);
  const direct = collapseRequestTurns([ev("request_sent"), ev("reply", { provenance: "automated_under_policy" })]);
  assert.deepEqual(direct.map((t) => t.kind), ["reply"]);
});

test("a new question while one is under review gets its own line", () => {
  const out = collapseRequestTurns([ev("request_sent"), ev("waiting", { outcome: "review_opened" }),
    ev("request_sent")]);
  assert.deepEqual(out.map((t) => t.kind), ["waiting", "request_sent"]);
  assert.equal(turnContent(out[1]).text, "Sent to Adeyemi assistant. Waiting for a reply.");
});

test("requests to different firms and other events are kept apart", () => {
  const other = { ...ev("request_sent"), data: { recipient_agent_id: "firm-2", recipient_display_name: "Hale Desk" } };
  const consent = { id: "c", role: "event", kind: "mandate_granted", text: "", data: { question: "q" }, seq: 99 };
  const out = collapseRequestTurns([ev("request_sent"), other, consent, ev("failed")]);
  assert.deepEqual(out.map((t) => [t.kind, t.data.recipient_agent_id]),
    [["failed", "firm-1"], ["request_sent", "firm-2"], ["mandate_granted", undefined]]);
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
