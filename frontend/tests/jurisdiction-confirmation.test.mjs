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

test("rejecting a jurisdiction never confirms it and no candidate means no prompt", async () => {
  const rejected = [];
  const props = { candidates: [fact], onConfirm: async () => assert.fail("must not confirm"),
    onReject: async (f) => rejected.push(f.id) };
  const view = TestRenderer.create(React.createElement(JurisdictionConfirmation, props));
  await TestRenderer.act(async () => view.root.findAllByType("button")[1].props.onClick());
  assert.deepEqual(rejected, [fact.id]);
  await TestRenderer.act(async () => view.update(React.createElement(
    JurisdictionConfirmation, { ...props, candidates: [] },
  )));
  assert.equal(view.toJSON(), null);
  view.unmount();
});
