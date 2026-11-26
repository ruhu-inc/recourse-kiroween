import assert from "node:assert/strict";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const { JurisdictionConfirmation } = loadSource("../src/components/JurisdictionConfirmation.tsx");
const fact = { id: "candidate-one", key: "jurisdiction", value: "Accra, Ghana",
  source_quote: "The contract concerns work in Accra, Ghana." };

test("jurisdiction is proposed with its quote and saved only by explicit confirmation", async () => {
  const confirmed = [];
  let finish;
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(JurisdictionConfirmation, {
      candidates: [fact], onConfirm: async (f) => {
        confirmed.push(f.id);
        await new Promise((resolve) => { finish = resolve; });
      }, onReject: async () => assert.fail("confirmation must not reject"),
    }));
  });
  assert.deepEqual(confirmed, []);
  assert.match(JSON.stringify(view.toJSON()), /Accra, Ghana/);
  assert.match(JSON.stringify(view.toJSON()), /The contract concerns work/);
  await TestRenderer.act(async () => view.root.findAllByType("button")[0].props.onClick());
  assert.deepEqual(confirmed, [fact.id]);
  assert.ok(view.root.findAllByType("button").every((b) => b.props.disabled));
  await TestRenderer.act(async () => finish());
  assert.ok(view.root.findAllByType("button").every((b) => !b.props.disabled));
  view.unmount();
});

test("rejecting a jurisdiction never confirms it; with no candidate the person is asked where, not stuck", async () => {
  const rejected = [];
  const suggested = [];
  const props = { candidates: [fact], onConfirm: async () => assert.fail("must not confirm"),
    onReject: async (f) => rejected.push(f.id), agentName: "Ada",
    covered: ["England & Wales"], onSuggest: (text) => suggested.push(text) };
  const view = TestRenderer.create(React.createElement(JurisdictionConfirmation, props));
  await TestRenderer.act(async () => view.root.findAllByType("button")[1].props.onClick());
  assert.deepEqual(rejected, [fact.id]);
  await TestRenderer.act(async () => view.update(React.createElement(
    JurisdictionConfirmation, { ...props, candidates: [] },
  )));
  const text = JSON.stringify(view.toJSON());
  assert.match(text, /Where is this happening/);
  assert.match(text, /Tell ","Ada"," in your message/);
  // Nothing can be confirmed until a jurisdiction is proposed; a covered place
  // only fills the message box.
  const buttons = view.root.findAllByType("button");
  assert.equal(buttons.some((b) => JSON.stringify(b.props.children).includes("Confirm")), false);
  await TestRenderer.act(async () => buttons[0].props.onClick());
  assert.deepEqual(suggested, ["This is happening in England & Wales."]);
  view.unmount();
});

test("the jurisdiction chip in the message box is a button only when it leads somewhere", () => {
  // On 2026-11-26 "Jurisdiction not confirmed" looked clickable in production and did nothing.
  const { ComposerChip } = loadSource("../src/components/Composer.tsx");
  let clicked = 0;
  const action = TestRenderer.create(React.createElement(ComposerChip,
    { tone: "warning", onClick: () => { clicked += 1; } }, "Jurisdiction not confirmed"));
  const button = action.root.findByType("button");
  assert.equal(button.props.type, "button");
  button.props.onClick();
  assert.equal(clicked, 1);
  const label = TestRenderer.create(React.createElement(ComposerChip, null, "Private"));
  assert.equal(label.root.findAllByType("button").length, 0);
});
