import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
class ApiError extends Error { constructor(status) { super("Connection changed"); this.status = status; } }
const profile = (id) => ({ id, display_name: `Profile ${id}`, available: true });
const relation = (extra = {}) => ({ id: "relationship", revision: 1, state: "pending",
  peer_profile_id: "peer", peer_display_name: "Other firm", direction: "incoming",
  blocked_by_you: false, can_request: false, can_respond: true, ...extra });
const button = (view, text) => view.root.findAllByType("button")
  .find((node) => node.children.join("") === text);

async function mount(overrides = {}) {
  const api = { networkingProfiles: async () => [profile("a")],
    connections: async () => ({ connections: [relation()], before: null }),
    connectionDirectory: async () => ({ profiles: [], after: null }), ...overrides };
  const { ConnectionsPanel } = loadSource("../src/components/ConnectionsPanel.tsx", (id) =>
    id === "../lib/api" ? { api, ApiError } : require(id));
  let view;
  await TestRenderer.act(async () => { view = TestRenderer.create(React.createElement(ConnectionsPanel)); });
  return view;
}

test("an ambiguous response reuses the original action and disables profile switching", async () => {
  const sent = [];
  const view = await mount({ connectionAction: async (body) => {
    sent.push(body);
    if (sent.length === 1) throw new Error("Lost acknowledgement");
  } });
  try {
    await TestRenderer.act(async () => {
      const accept = button(view, "Accept").props.onClick;
      await Promise.all([accept(), accept()]);
    });
    assert.equal(sent.length, 1);
    assert.equal(view.root.findByProps({ id: "network-profile" }).props.disabled, true);
    await TestRenderer.act(async () => button(view, "Retry pending action").props.onClick());
    assert.deepEqual(sent[0], sent[1]);
    assert.equal(sent[0].actor_profile_id, "a");
    assert.equal(sent[0].connection_id, "relationship");
    assert.equal(sent[0].expected_revision, 1);
    assert.equal(view.root.findByProps({ id: "network-profile" }).props.disabled, false);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("a stale command refreshes current revision before a new explicit decision", async () => {
  let revision = 1;
  const sent = [];
  const view = await mount({
    connections: async () => ({ connections: [relation({ revision })], before: null }),
    connectionAction: async (body) => {
      sent.push(body);
      if (sent.length === 1) { revision = 2; throw new ApiError(409); }
    },
  });
  try {
    await TestRenderer.act(async () => button(view, "Accept").props.onClick());
    assert.equal(button(view, "Retry pending action"), undefined);
    await TestRenderer.act(async () => button(view, "Accept").props.onClick());
    assert.equal(sent[1].expected_revision, 2);
    assert.notEqual(sent[0].operation_id, sent[1].operation_id);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("late data from another professional profile cannot enter the selected view", async () => {
  let finish;
  const view = await mount({
    networkingProfiles: async () => [profile("a"), profile("b")],
    connections: (id) => id === "a" ? new Promise((resolve) => { finish = resolve; })
      : Promise.resolve({ connections: [relation({ peer_display_name: "B's connection" })], before: null }),
  });
  try {
    await TestRenderer.act(async () => view.root.findByProps({ id: "network-profile" })
      .props.onChange({ target: { value: "b" } }));
    await TestRenderer.act(async () => finish({ connections: [relation({ peer_display_name: "Old A view" })], before: null }));
    assert.match(JSON.stringify(view.toJSON()), /B's connection/);
    assert.doesNotMatch(JSON.stringify(view.toJSON()), /Old A view/);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("recipient response buttons remain separate from outgoing invitations and blocks", async () => {
  const view = await mount({ connections: async () => ({ before: null,
    connections: [relation({ direction: "outgoing", can_respond: false })] }) });
  try {
    assert.equal(button(view, "Accept"), undefined);
    assert.equal(button(view, "Decline"), undefined);
    assert.ok(button(view, "Block"));
    assert.match(JSON.stringify(view.toJSON()), /separate permissions/);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("refreshing professional profiles discovers a newly available networking identity", async () => {
  let profiles = [];
  const view = await mount({ networkingProfiles: async () => profiles });
  try {
    assert.equal(view.root.findAllByType("select").length, 0);
    profiles = [profile("new")];
    await TestRenderer.act(async () => button(view, "Refresh professional profiles").props.onClick());
    assert.equal(view.root.findByProps({ id: "network-profile" }).props.value, "new");
    assert.ok(button(view, "Accept"));
  } finally { await TestRenderer.act(async () => view.unmount()); }
});
