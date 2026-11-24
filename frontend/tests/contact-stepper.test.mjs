import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { ContactStepper, requestLine, CONTACT_STEPS } = loadSource("../src/components/ContactStepper.tsx");

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  return node.children ? textOf(node.children) : "";
}

const match = {
  agent_id: "ag_1", display_name: "Harbour Desk", owner_display_name: "Harbour Law LLP", verified: true,
  jurisdictions: ["England & Wales"], practice_areas: ["housing"], reasons: ["Acts in England & Wales"],
};
const preview = {
  recipients: [match], jurisdiction: "England & Wales", message_types: ["service_query"], max_messages: 3,
  max_tokens: 4000, max_model_calls: 4, max_cost_usd_nanos: 100_000_000, preview_hash: "b".repeat(64),
  shared_facts: [{ key: "deposit_amount", value: "1500 GBP" }, { key: "tenancy_start", value: "2024-01-01" }],
};

function props(over = {}) {
  return {
    matches: [match], selected: new Set(), onToggleRecipient() {}, onChooseRecipients() {}, onChangeRecipients() {},
    preview: null, sharedKeys: new Set(), onToggleFact() {}, goal: "Initial advice", question: "",
    onGoalChange() {}, onQuestionChange() {}, onConfirm() {}, onCancel() {}, busy: false, ...over,
  };
}
const button = (r, name) => r.root.findAll((n) => n.type === "button" && textOf(n.children).startsWith(name))[0];

test("the four steps are named in plain words and the first is current", () => {
  assert.deepEqual([...CONTACT_STEPS], ["Choose Who", "Choose What to Share", "Your Question", "Review and Send"]);
  const r = TestRenderer.create(React.createElement(ContactStepper, props()));
  const current = r.root.findAll((n) => n.type === "li" && n.props["aria-current"] === "step");
  assert.equal(current.length, 1);
  assert.match(textOf(current[0].children), /Choose Who/);
  // Nobody chosen: the summary says so and Next waits.
  const text = textOf(r.toJSON());
  assert.match(text, /Your Request/);
  assert.match(text, /No one chosen yet/);
  assert.equal(button(r, "Next: What to Share").props.disabled, true);
  r.unmount();
});

test("choosing who builds the package, then the steps go share → question → review", () => {
  let chose = 0;
  const p = props({ selected: new Set(["ag_1"]), onChooseRecipients: () => { chose += 1; } });
  const r = TestRenderer.create(React.createElement(ContactStepper, p));
  act(() => button(r, "Next: What to Share").props.onClick());
  assert.equal(chose, 1);
  // The package arrives: the stepper moves on to sharing.
  act(() => r.update(React.createElement(ContactStepper, { ...p, preview, question: "Can I get my deposit back?" })));
  assert.match(textOf(r.toJSON()), /Shared with firm/);
  assert.match(textOf(r.toJSON()), /2 facts stay in your vault/);
  act(() => button(r, "Next: Your Question").props.onClick());
  assert.ok(r.root.findByProps({ id: "contact-question" }));
  act(() => button(r, "Next: Review").props.onClick());
  const review = textOf(r.toJSON());
  assert.match(review, /What Happens When You Confirm/);
  assert.match(review, /Can I get my deposit back\?/);
  assert.equal(button(r, "Confirm and send").props.disabled, false);
  r.unmount();
});

test("an empty question holds the stepper at the question step", () => {
  const r = TestRenderer.create(React.createElement(ContactStepper, props({ preview, initialStep: 2, question: "  " })));
  assert.equal(button(r, "Next: Review").props.disabled, true);
  assert.match(textOf(r.toJSON()), /A question is required/);
  r.unmount();
});

test("going back to who drops the package; the summary lists ticked facts by name", () => {
  let changed = 0;
  const r = TestRenderer.create(React.createElement(ContactStepper, props({
    preview, initialStep: 1, sharedKeys: new Set(["deposit_amount"]), onChangeRecipients: () => { changed += 1; },
  })));
  const summary = textOf(r.root.findByProps({ className: "contact-summary" }).children);
  assert.match(summary, /Harbour Desk/);
  assert.match(summary, /Deposit Amount/);
  assert.match(summary, /1 fact stays in your vault/);
  act(() => button(r, "Back").props.onClick());
  assert.equal(changed, 1);
  r.unmount();
});

test("the line beside the send button says who gets what", () => {
  assert.equal(requestLine(preview, new Set()), "To Harbour Desk: your question and the jurisdiction only.");
  assert.equal(requestLine({ ...preview, recipients: [match, { ...match, agent_id: "ag_2" }] }, new Set(["deposit_amount"])),
    "To 2 professionals: your question, the jurisdiction and 1 fact.");
});
