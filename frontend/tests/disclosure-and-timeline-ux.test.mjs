import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const { ContactStepper } = loadSource("../src/components/ContactStepper.tsx");

// The contact stepper with a built package, opened at a given step.
function DisclosurePreview(props) {
  return React.createElement(ContactStepper, {
    matches: [], selected: new Set(), onToggleRecipient() {}, onChooseRecipients() {}, onChangeRecipients() {},
    initialStep: 1, ...props,
  });
}
const { MatterTimeline } = loadSource("../src/components/MatterTimeline.tsx", (id) =>
  id === "./MessageContent" ? { MessageContent: ({ text }) => text } : require(id),
);
const { turnContent } = loadSource("../src/lib/turnContent.ts");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}

function makePreview() {
  return {
    recipients: [
      {
        agent_id: "ag_1",
        display_name: "Harbour Desk",
        owner_display_name: "Harbour Law LLP",
        verified: true,
        jurisdictions: ["England & Wales"],
        practice_areas: ["housing"],
      },
    ],
    jurisdiction: "England & Wales",
    message_types: ["consultation_request"],
    max_messages: 3,
    max_tokens: 4000,
    max_model_calls: 4,
    max_cost_usd_nanos: 100_000_000,
    preview_hash: "a".repeat(64),
    shared_facts: [
      { key: "deposit_amount", value: "1500 GBP" },
      { key: "tenancy_start", value: "2024-01-01" },
    ],
  };
}

test("Contact stepper: two-column diff keeps confirmed facts default-unchecked and isolates private/unconfirmed facts", () => {
  const toggled = [];
  const renderer = TestRenderer.create(
    React.createElement(DisclosurePreview, {
      preview: makePreview(),
      goal: "Initial advice",
      question: "Can I recover my deposit?",
      onGoalChange: () => {},
      onQuestionChange: () => {},
      sharedKeys: new Set(),
      onToggleFact: (k) => toggled.push(k),
      onConfirm: () => {},
      onCancel: () => {},
      busy: false,
      candidateFacts: [{ key: "bank_account", value: "GB00-XXXX" }],
    }),
  );

  const treeText = textOf(renderer.toJSON());
  assert.match(treeText, /Shared with firm/);
  assert.match(treeText, /0 selected/);
  assert.match(treeText, /Kept private/);
  assert.doesNotMatch(treeText, /Redacted/);
  assert.match(treeText, /Not shared/);
  assert.match(treeText, /Unconfirmed · private and unshareable/);
  assert.match(treeText, /server refuses to send them/i);
  // The package hash is kept to the last step's Technical details.
  assert.doesNotMatch(treeText, new RegExp("a".repeat(64)));

  // Only the 2 confirmed facts get checkboxes; candidate fact gets NONE; both default unchecked.
  const checkboxes = renderer.root
    .findAllByType("input")
    .filter((i) => i.props.type === "checkbox");
  assert.equal(checkboxes.length, 2);
  assert.equal(checkboxes[0].props.checked, false);
  assert.equal(checkboxes[1].props.checked, false);

  // Toggling one confirmed fact calls onToggleFact.
  act(() => {
    checkboxes[0].props.onChange();
  });
  assert.deepEqual(toggled, ["deposit_amount"]);

  // Re-render with 1 selected fact -> left shows "1 selected", right still shows the unselected confirmed + candidate fact.
  act(() => {
    renderer.update(
      React.createElement(DisclosurePreview, {
        preview: makePreview(),
        goal: "Initial advice",
        question: "Can I recover my deposit?",
        onGoalChange: () => {},
        onQuestionChange: () => {},
        sharedKeys: new Set(["deposit_amount"]),
        onToggleFact: () => {},
        onConfirm: () => {},
        onCancel: () => {},
        busy: false,
        candidateFacts: [{ key: "bank_account", value: "GB00-XXXX" }],
      }),
    );
  });
  const updatedText = textOf(renderer.toJSON());
  assert.match(updatedText, /1 selected/);
  assert.match(updatedText, /Tenancy Start/);
  assert.match(updatedText, /Unconfirmed/);
});

test("MatterTimeline: renders expandable causal lineage card on fact_updated / invalidated turns", () => {
  const item = turnContent({
    role: "event",
    kind: "fact_updated",
    text: "",
    data: {
      fact_key: "deposit_amount",
      affected_items: ["consultation draft #2", "mandate preview"],
      reason: "Confirmed fact value corrected",
    },
  });
  assert.equal(item.kind, "system");
  assert.equal(item.trustCard.variant, "lineage");

  const renderer = TestRenderer.create(
    React.createElement(MatterTimeline, { items: [item] }),
  );
  const beforeText = textOf(renderer.toJSON());
  assert.match(beforeText, /Fact updated → Dependent previews\/mandates\/drafts paused or invalidated/);
  assert.match(beforeText, /Lineage invalidated/);
  assert.doesNotMatch(beforeText, /consultation draft #2/);

  const toggle = renderer.root.findByType("button");
  assert.equal(toggle.props["aria-expanded"], false);
  act(() => {
    toggle.props.onClick();
  });
  const afterText = textOf(renderer.toJSON());
  assert.match(afterText, /consultation draft #2/);
  assert.match(afterText, /Confirmed fact value corrected/);
});

test("MatterTimeline: renders distinct auditable firewall cards for held_for_screening and disclosure_blocked", () => {
  const held = turnContent({
    role: "event",
    kind: "held_for_screening",
    text: "",
    data: { recipient_display_name: "Oak Desk", recipient_agent_id: "ag_2" },
  });
  const blocked = turnContent({
    role: "event",
    kind: "disclosure_blocked",
    text: "",
    data: {
      recipient_display_name: "Oak Desk",
      recipient_agent_id: "ag_2",
      reason: "clearance_files_disallowed",
    },
  });
  assert.equal(held.trustCard.variant, "firewall");
  assert.equal(blocked.trustCard.variant, "firewall");

  const renderer = TestRenderer.create(
    React.createElement(MatterTimeline, { items: [held, blocked] }),
  );
  const txt = textOf(renderer.toJSON());
  assert.match(txt, /Firewall · Held/);
  assert.match(txt, /Firewall · Blocked/);
  assert.match(txt, /clearance_files_disallowed/);
});

test("MatterTimeline: provenance and exact reply-scope badges carry semantic classes", () => {
  const items = [
    turnContent({
      role: "event",
      kind: "reply",
      text: "",
      data: {
        recipient_agent_id: "ag_1",
        recipient_display_name: "Oak Desk",
        responding_owner_display_name: "Oak LLP",
        provenance: "automated_under_policy",
        reply_scope: "service_information",
        reply_text: "Automated reply",
      },
    }),
    turnContent({
      role: "event",
      kind: "reply",
      text: "",
      data: {
        recipient_agent_id: "ag_1",
        recipient_display_name: "Oak Desk",
        responding_owner_display_name: "Oak LLP",
        provenance: "human_authored",
        human_author_display_name: "A. Counsel",
        reply_scope: "legal_advice",
        reply_text: "Lawyer reply",
      },
    }),
  ];
  const renderer = TestRenderer.create(
    React.createElement(MatterTimeline, { items }),
  );
  const spans = renderer.root.findAllByType("span");
  const classes = spans.map((s) => s.props.className || "");
  assert.ok(classes.some((c) => c.includes("provenance-automated")));
  // A firm member's reply carries one plain label naming the firm (manual test K7),
  // not a separate provenance tag; a substantive reply type is still shown.
  assert.ok(!classes.some((c) => c.includes("provenance-human-authored")));
  assert.ok(spans.some((s) => s.props.className === "msg-peer-name"
    && s.children.join("") === "Reply from Oak LLP (a person)"));
  assert.ok(classes.some((c) => c.includes("provenance-scope-substantive")));
});
