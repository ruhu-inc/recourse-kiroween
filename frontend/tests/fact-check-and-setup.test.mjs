import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { FactCheckCard } = loadSource("../src/components/FactCheckCard.tsx");
const { SetupChecklist } = loadSource("../src/components/SetupChecklist.tsx");
const textOf = (node) => Array.isArray(node) ? node.map(textOf).join("")
  : typeof node === "string" ? node : (node?.children ?? []).map(textOf).join("");

const fact = (id, key, value, quote = null) => ({
  id, key, value, origin: "extracted", confirmation_state: "candidate", version: 1,
  source_turn_id: null, source_quote: quote, controlled_key: true,
});

function renderCard(facts, calls) {
  let view;
  const props = (list) => ({
    facts: list, agentName: "Ada",
    onConfirm: async (f) => { calls.push(["confirm", f.id]); },
    onReject: async (f) => { calls.push(["reject", f.id]); },
  });
  TestRenderer.act(() => { view = TestRenderer.create(React.createElement(FactCheckCard, props(facts))); });
  return { view, update: (list) => TestRenderer.act(() => view.update(React.createElement(FactCheckCard, props(list)))) };
}
const radios = (view) => view.root.findAllByProps({ role: "radio" }).filter((n) => n.type === "button");
const continueBtn = (view) => view.root.findAll((n) => n.type === "button" && /Continue/.test(textOf(n)))[0];

test("asks where it's happening first, one detail at a time, with numbered choices", () => {
  const calls = [];
  const { view } = renderCard([
    fact("f1", "landlord_type", "Letting agency"),
    fact("f2", "jurisdiction", "Scotland", "I bought it from a shop in Glasgow"),
  ], calls);
  const text = textOf(view.toJSON());
  assert.match(text, /Is this where it's happening\?/);
  assert.match(text, /Scotland/);
  assert.match(text, /You wrote: “I bought it from a shop in Glasgow”/);
  assert.match(text, /1\/2/);
  assert.deepEqual(radios(view).map((r) => textOf(r).replace(/^\d/, "")),
    ["Yes, that's right", "No, that's not where this is happening", "Not sure yet"]);
  assert.equal(continueBtn(view).props.disabled, true, "nothing chosen yet");
  view.unmount();
});

test("number keys choose, Ctrl/⌘+Enter saves through the matter's own actions, and the next detail follows", async () => {
  const calls = [];
  const facts = [fact("f1", "landlord_type", "Letting agency"), fact("f2", "deposit_amount", "£1,450")];
  const { view, update } = renderCard(facts, calls);
  const section = view.root.findByType("section");
  TestRenderer.act(() => section.props.onKeyDown({ key: "2", preventDefault() {}, target: {} }));
  assert.equal(radios(view)[1].props["aria-checked"], true);
  assert.match(textOf(view.toJSON()), /It won't be used or shared/);
  await TestRenderer.act(async () => section.props.onKeyDown({ key: "Enter", metaKey: true, preventDefault() {}, target: {} }));
  assert.deepEqual(calls, [["reject", "f1"]]);
  // The matter refreshes without the rejected detail; progress keeps counting it.
  update([facts[1]]);
  assert.match(textOf(view.toJSON()), /£1,450/);
  assert.match(textOf(view.toJSON()), /2\/2/);
  assert.equal(radios(view).some((r) => r.props["aria-checked"]), false, "a fresh question starts unanswered");
  view.unmount();
});

test("'Not sure yet' leaves the detail pending without saving anything", async () => {
  const calls = [];
  const { view } = renderCard([fact("f1", "landlord_type", "Letting agency")], calls);
  TestRenderer.act(() => radios(view)[2].props.onClick());
  await TestRenderer.act(async () => continueBtn(view).props.onClick());
  assert.deepEqual(calls, []);
  assert.equal(view.toJSON(), null, "nothing left to ask in this chat");
  view.unmount();
});

test("the setup checklist ticks steps from real progress and hides once all are done", () => {
  let started = 0;
  const steps = (lookDone) => [
    { id: "describe", label: "Tell Ada what happened", done: true, onStart: () => {} },
    { id: "jurisdiction", label: "Confirm where it's happening", done: false, waiting: "After your first message" },
    { id: "look", label: "Choose how Ada looks", done: lookDone, onStart: () => { started += 1; } },
  ];
  let view;
  TestRenderer.act(() => { view = TestRenderer.create(React.createElement(SetupChecklist, { title: "Get started", steps: steps(false) })); });
  const text = textOf(view.toJSON());
  assert.match(text, /1 of 3 done/);
  assert.match(text, /Tell Ada what happened \(done\)/);
  assert.match(text, /After your first message/, "a step that can't start yet says when it can");
  const buttons = view.root.findAll((n) => n.type === "button" && n.props.className === "setup-item-btn");
  assert.equal(buttons.length, 1, "only steps that can be started are buttons");
  TestRenderer.act(() => buttons[0].props.onClick());
  assert.equal(started, 1);
  const allDone = steps(true).map((s) => ({ ...s, done: true }));
  TestRenderer.act(() => view.update(React.createElement(SetupChecklist, { title: "Get started", steps: allDone })));
  assert.equal(view.toJSON(), null);
  view.unmount();
});
