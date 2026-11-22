import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
// One shared copy of the store, so the avatar and the test see the same look.
const look = loadSource("../src/lib/agentAppearance.ts");
const withLook = (id) => (id === "../lib/agentAppearance" ? look : require(id));
const { Avatar } = loadSource("../src/components/Avatar.tsx", withLook);
const { AgentLookDialog } = loadSource("../src/components/AgentLookDialog.tsx", (id) =>
  id === "../lib/agentAppearance" ? look : id === "./Avatar" ? { Avatar } : require(id));
const textOf = (node) => Array.isArray(node) ? node.map(textOf).join("")
  : typeof node === "string" ? node : (node?.children ?? []).map(textOf).join("");

test("the look catalogue: eight faces, nine colours, and anything unknown falls back to the default", () => {
  assert.equal(look.AVATAR_STYLES.length, 8);
  assert.equal(look.AVATAR_COLORS.length, 9);
  assert.deepEqual(look.normaliseAppearance({ style: "owl", color: "violet" }), { style: "owl", color: "violet" });
  for (const bad of [null, undefined, {}, { style: "robot", color: "violet" }, { style: "owl", color: "#f00" }]) {
    assert.deepEqual(look.normaliseAppearance(bad), look.DEFAULT_APPEARANCE);
  }
  assert.equal(look.colorHue("blue"), null, "Recourse blue keeps the brand style");
  assert.equal(look.colorHue("cyan"), 7);
});

test("your agent's avatar draws the chosen face and colour; other avatars are unaffected", () => {
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement("div", null,
      React.createElement(Avatar, { kind: "own-agent", name: "Ada" }),
      React.createElement(Avatar, { kind: "agent", name: "Hale & Okafor", seed: "r1" })));
  });
  const [own, peer] = view.root.findAll((n) => n.type === "span" && String(n.props.className).startsWith("avatar "));
  assert.equal(own.props["data-hue"], undefined, "default look: brand blue");
  assert.ok(own.findByProps({ className: "avatar-face" }));

  TestRenderer.act(() => look.setAgentAppearance({ style: "owl", color: "violet" }));
  assert.equal(own.props["data-hue"], 1);
  assert.equal(own.props.style.background, "var(--avatar-1-bg)");
  // The owl has ear tufts and a beak: more drawn parts than the classic face.
  assert.ok(own.findByProps({ className: "avatar-face" }).findAllByType("path").length >= 2);
  // A professional's agent keeps its own identity colour and initials.
  assert.equal(textOf(peer), "HO");
  TestRenderer.act(() => look.setAgentAppearance(look.DEFAULT_APPEARANCE));
  view.unmount();
});

test("choosing a look: radio groups with arrow keys, save only when changed, cancel keeps the old look", async () => {
  const saved = [];
  let closed = 0;
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(AgentLookDialog, {
      name: "Ada", current: { style: "classic", color: "blue" },
      onSave: async (next) => { saved.push(next); }, onClose: () => { closed += 1; },
    }));
  });
  const groups = view.root.findAllByProps({ role: "radiogroup" });
  assert.equal(groups.length, 2);
  const radios = (g) => g.findAllByProps({ role: "radio" }).filter((n) => n.type === "button");
  assert.equal(radios(groups[0]).length, 8);
  assert.equal(radios(groups[1]).length, 9);
  assert.match(textOf(view.toJSON()), /Only you see this/);
  const saveBtn = () => view.root.findAll((n) => n.type === "button" && textOf(n) === "Save look")[0];
  assert.equal(saveBtn().props.disabled, true, "nothing changed yet");

  // Only the selected option is in the Tab order; arrow keys move the choice.
  assert.deepEqual(radios(groups[0]).map((r) => r.props.tabIndex), [0, -1, -1, -1, -1, -1, -1, -1]);
  TestRenderer.act(() => radios(groups[0])[0].props.onKeyDown({ key: "ArrowLeft", preventDefault() {} }));
  assert.equal(radios(groups[0])[7].props["aria-checked"], true, "wraps to Sprout");
  TestRenderer.act(() => radios(groups[1]).find((r) => r.props["aria-label"] === "Rose").props.onClick());
  assert.equal(saveBtn().props.disabled, false);

  await TestRenderer.act(async () => saveBtn().props.onClick());
  assert.deepEqual(saved, [{ style: "sprout", color: "rose" }]);
  assert.equal(closed, 1);
  view.unmount();
});

test("a failed save keeps the dialog open with the reason", async () => {
  let view;
  TestRenderer.act(() => {
    view = TestRenderer.create(React.createElement(AgentLookDialog, {
      name: "Ada", current: { style: "classic", color: "blue" },
      onSave: async () => { throw new Error("Can't reach Recourse right now."); }, onClose: () => assert.fail("must stay open"),
    }));
  });
  const face = view.root.findAllByProps({ role: "radio" }).find((n) => n.type === "button" && n.props["aria-label"] === "Owl");
  TestRenderer.act(() => face.props.onClick());
  const saveBtn = view.root.findAll((n) => n.type === "button" && textOf(n) === "Save look")[0];
  await TestRenderer.act(async () => saveBtn.props.onClick());
  assert.match(textOf(view.root.findByProps({ role: "alert" })), /Can't reach Recourse/);
  view.unmount();
});
