import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { MatterTimeline, SCOPE_LABELS, replyScopeLabel } = loadSource(
  "../src/components/MatterTimeline.tsx",
  (id) => (id === "./MessageContent" ? { MessageContent: ({ text }) => text } : require(id)),
);
const { turnContent } = loadSource("../src/lib/turnContent.ts");

const ALL_SIX_SCOPES = [
  ["service_information", "Service information"],
  ["scheduling", "Scheduling"],
  ["intake_question", "Intake question"],
  ["legal_advice", "Legal advice"],
  ["legal_opinion", "Legal opinion"],
  ["document_review", "Document review"],
];

test("all six server-supplied reply scopes render their exact client labels", () => {
  assert.equal(Object.keys(SCOPE_LABELS).length, 6);
  for (const [scope, expectedLabel] of ALL_SIX_SCOPES) {
    assert.equal(replyScopeLabel(scope), expectedLabel);
    const item = turnContent({
      role: "event",
      kind: "reply",
      text: "",
      data: {
        recipient_agent_id: "a1",
        recipient_display_name: "Oak Desk",
        responding_owner_display_name: "Oak LLP",
        reply_scope: scope,
        reply_text: "Here is our response.",
        provenance: "human_reviewed",
      },
    });
    assert.equal(item.kind, "peer");
    assert.equal(item.replyScope, scope);
    const html = renderToStaticMarkup(React.createElement(MatterTimeline, { items: [item] }));
    assert.ok(html.includes(expectedLabel), `expected label ${expectedLabel} in rendered HTML`);
  }
});

test("unknown reply_scope stays a neutral update and never infers scope from reply text", () => {
  assert.equal(replyScopeLabel("invented_scope"), null);
  assert.equal(replyScopeLabel(null), null);

  const unknownScopeTurn = turnContent({
    role: "event",
    kind: "reply",
    text: "",
    data: {
      recipient_agent_id: "a1",
      recipient_display_name: "Oak Desk",
      responding_owner_display_name: "Oak LLP",
      reply_scope: "invented_scope",
      reply_text: "This is formal legal advice and document review.",
    },
  });
  assert.equal(unknownScopeTurn.kind, "system");
  assert.match(unknownScopeTurn.text, /update this version of the app cannot show/i);
  assert.doesNotMatch(unknownScopeTurn.text, /legal advice|document review|invented_scope/i);

  // When reply_scope is absent, the browser never infers a scope badge from reply text.
  const noScopeItem = turnContent({
    role: "event",
    kind: "reply",
    text: "",
    data: {
      recipient_agent_id: "a1",
      recipient_display_name: "Oak Desk",
      responding_owner_display_name: "Oak LLP",
      reply_text: "This mentions legal advice, legal opinion, and document review.",
    },
  });
  assert.equal(noScopeItem.kind, "peer");
  assert.equal(noScopeItem.replyScope, null);
  const html = renderToStaticMarkup(React.createElement(MatterTimeline, { items: [noScopeItem] }));
  assert.doesNotMatch(html, /provenance-tag">Legal advice/);
  assert.doesNotMatch(html, /provenance-tag">Document review/);
});

test("held_for_screening renders distinct waiting-for-screening-and-consent guidance", () => {
  const item = turnContent({
    role: "event",
    kind: "held_for_screening",
    text: "",
    data: {
      recipient_agent_id: "a1",
      recipient_display_name: "Oak Desk",
      responding_owner_display_name: "Oak LLP",
      outcome: "held_for_screening",
    },
  });
  assert.equal(item.kind, "system");
  assert.match(item.text, /conflict screening/i);
  assert.match(item.text, /substantive consent/i);
  assert.match(item.text, /withdraw/i);
  assert.doesNotMatch(item.text, /declined/i);
});
