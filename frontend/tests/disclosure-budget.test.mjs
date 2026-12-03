import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { ContactStepper } = loadSource("../src/components/ContactStepper.tsx");

// The stepper's last step, where the request is confirmed.
function DisclosurePreview(props) {
  return React.createElement(ContactStepper, {
    matches: [], selected: new Set(), onToggleRecipient() {}, onChooseRecipients() {}, onChangeRecipients() {},
    initialStep: 3, ...props,
  });
}

function props(limits) {
  return {
    preview: { recipients: [], message_types: ["service_query"], shared_facts: [],
      max_messages: 6, jurisdiction: "Sample", ...limits },
    question: "Do you offer this service?", goal: "Collect options", sharedKeys: new Set(),
    busy: false, onGoalChange() {}, onQuestionChange() {}, onToggleFact() {},
    onConfirm() {}, onCancel() {},
  };
}

test("the confirmation includes model limits and keeps zero distinct from missing", () => {
  const renderer = TestRenderer.create(React.createElement(DisclosurePreview,
    props({ max_tokens: 0, max_cost_usd_nanos: 0, max_model_calls: 0 })));
  try {
    const content = JSON.stringify(renderer.toJSON());
    assert.match(content, /Model budget:/);
    // The AI usage cap is a limit for us, not something the person needs to weigh (K10).
    assert.doesNotMatch(content, /capped at/);
    assert.equal(renderer.root.findByProps({ className: "primary" }).props.disabled, false);
    assert.equal(renderer.root.findAllByProps({ role: "alert" }).length, 0);
  } finally {
    renderer.unmount();
  }
});

test("missing model limits block consent instead of silently using defaults", () => {
  const renderer = TestRenderer.create(React.createElement(DisclosurePreview, props({})));
  try {
    assert.equal(renderer.root.findByProps({ className: "primary" }).props.disabled, true);
    assert.match(renderer.root.findByProps({ role: "alert" }).children.join(""), /couldn’t be loaded/);
  } finally {
    renderer.unmount();
  }
});

test("missing call limit blocks consent even when token and cost limits loaded", () => {
  const renderer = TestRenderer.create(React.createElement(DisclosurePreview,
    props({ max_tokens: 1000, max_cost_usd_nanos: 1000 })));
  try {
    assert.equal(renderer.root.findByProps({ className: "primary" }).props.disabled, true);
    assert.equal(renderer.root.findAllByProps({ role: "alert" }).length, 1);
  } finally {
    renderer.unmount();
  }
});
