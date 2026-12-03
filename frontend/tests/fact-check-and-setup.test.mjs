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

function renderCard(facts, calls, extra = {}) {
  let view;
  const props = (list) => ({
    facts: list, agentName: "Ada", startOpen: true,
    onConfirm: async (f) => { calls.push(["confirm", f.id]); },
    onReject: async (f) => { calls.push(["reject", f.id]); },
    onReview: () => { calls.push(["review"]); },
    ...extra,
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
  const section = view.root.findAllByType("section")[0];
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

// Answer the current question with option n (1 Yes, 2 No, 3 Not sure).
async function answer(view, n) {
  TestRenderer.act(() => radios(view)[n - 1].props.onClick());
  await TestRenderer.act(async () => continueBtn(view).props.onClick());
}
const buttonNamed = (view, name) => view.root.findAll((n) => n.type === "button" && (n.props["aria-label"] === name || textOf(n) === name))[0];

test("a run of two or more ends on a grouped summary with Edit per group and one Looks Right", async () => {
  const calls = [];
  const facts = [
    fact("f1", "jurisdiction", "England & Wales"),
    fact("f2", "landlord_name", "Mr Patel"),
    fact("f3", "deposit_amount", "£1,450"),
    fact("f4", "tenancy_end_date", "31 August 2026"),
  ];
  const { view, update } = renderCard(facts, calls);
  await answer(view, 1);
  update(facts.slice(1));
  await answer(view, 1);
  update(facts.slice(2));
  await answer(view, 2);
  update(facts.slice(3));
  await answer(view, 3);
  // Confirmed and rejected details have left the matter's open questions;
  // the skipped one stays there.
  update([facts[3]]);
  assert.deepEqual(calls, [["confirm", "f1"], ["confirm", "f2"], ["reject", "f3"]]);
  const text = textOf(view.toJSON());
  assert.match(text, /Does everything look right\?/);
  assert.match(text, /2 of 4 confirmed/);
  const groups = view.root.findAll((n) => n.type === "h3").map(textOf);
  assert.deepEqual(groups, ["People", "Dates", "Place", "Money"]);
  assert.match(text, /Mr Patel.*Confirmed/);
  assert.match(text, /£1,450.*Marked wrong, not used/);
  assert.match(text, /31 August 2026.*Left for later/);
  TestRenderer.act(() => buttonNamed(view, "Edit Money in Facts").props.onClick());
  assert.deepEqual(calls.at(-1), ["review"]);
  TestRenderer.act(() => buttonNamed(view, "Looks Right").props.onClick());
  assert.equal(view.toJSON(), null, "the summary confirms nothing and closes");
  assert.equal(calls.filter(([c]) => c === "confirm").length, 2);
  view.unmount();
});

test("a single answer needs no summary, and new details after a summary start a fresh run", async () => {
  const calls = [];
  const { view, update } = renderCard([fact("f1", "landlord_name", "Mr Patel")], calls);
  await answer(view, 1);
  update([]);
  assert.equal(view.toJSON(), null);
  update([fact("f2", "deposit_amount", "£1,450"), fact("f3", "move_out_date", "1 September")]);
  assert.match(textOf(view.toJSON()), /1\/2/, "the new run counts only its own details");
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


test("the card waits as one line under the reply until opened", () => {
  const calls = [];
  const { view } = renderCard([fact("f1", "counterparty", "landlord"), fact("f2", "contract_type", "flat rental")],
    calls, { startOpen: false });
  let text = textOf(view.toJSON());
  assert.match(text, /Ada noted 2 details from what you wrote/);
  assert.equal(radios(view).length, 0, "no questions cover the reply until opened");
  TestRenderer.act(() => buttonNamed(view, "Check Them").props.onClick());
  text = textOf(view.toJSON());
  assert.match(text, /The Other Side/, "plain label, in Title Case");
  assert.match(text, /Landlord/, "the value in sentence case");
  TestRenderer.act(() => buttonNamed(view, "Check these later").props.onClick());
  assert.match(textOf(view.toJSON()), /Ada noted 2 details/, "closing folds it back to one line");
  view.unmount();
});

test("'No, that's wrong' takes the right detail in the card", async () => {
  const calls = [];
  const onCorrect = async (f, value) => { calls.push(["correct", f.id, value]); };
  const { view } = renderCard([fact("f1", "amount", "50,000")], calls, { onCorrect });
  TestRenderer.act(() => radios(view)[1].props.onClick());
  assert.match(textOf(view.toJSON()), /Type the right detail below/);
  const input = view.root.findByType("input");
  TestRenderer.act(() => input.props.onChange({ target: { value: "500,000" } }));
  const save = view.root.findAll((n) => n.type === "button" && /^Save/.test(textOf(n)))[0];
  await TestRenderer.act(async () => save.props.onClick());
  assert.deepEqual(calls, [["correct", "f1", "500,000"]]);
  view.unmount();
});

test("a Nigerian state named in the message is offered as the place", async () => {
  const calls = [];
  const onCorrect = async (f, value) => { calls.push(["correct", f.id, value]); };
  const { view } = renderCard([fact("j1", "jurisdiction", "Nigeria", "I rent a flat in Lagos")], calls, { onCorrect });
  const labels = radios(view).map((r) => textOf(r).replace(/^\d/, ""));
  assert.equal(labels[1], "Yes, Lagos State, Nigeria");
  TestRenderer.act(() => radios(view)[1].props.onClick());
  await TestRenderer.act(async () => continueBtn(view).props.onClick());
  assert.deepEqual(calls, [["correct", "j1", "Lagos State, Nigeria"]]);
  view.unmount();
});

test("a detail set aside as 'Not sure yet' isn't asked again after a reload", async () => {
  const store = new Map();
  globalThis.localStorage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  try {
    const calls = [];
    const facts = [fact("f1", "contract_type", "flat rental")];
    const first = renderCard(facts, calls, { matterId: "m1" });
    await answer(first.view, 3);
    assert.equal(first.view.toJSON(), null);
    first.view.unmount();
    const again = renderCard(facts, calls, { matterId: "m1" });
    assert.equal(again.view.toJSON(), null, "still set aside; it stays under Facts");
    again.view.unmount();
    assert.deepEqual(calls, []);
  } finally {
    delete globalThis.localStorage;
  }
});

test("the same detail noted twice is asked once and the answer covers both", async () => {
  const calls = [];
  const { view } = renderCard([
    fact("f1", "contract_type", "tenancy agreement"), fact("f2", "contract_type", "Tenancy Agreement."),
  ], calls);
  assert.match(textOf(view.toJSON()), /1\/1/);
  await answer(view, 1);
  assert.deepEqual(calls, [["confirm", "f1"], ["confirm", "f2"]]);
  view.unmount();
});
