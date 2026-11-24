import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);

async function mount(review, privateDrafts = []) {
  const sent = [];
  let reviews = [review];
  const api = {
    myProfiles: async () => [],
    reviewInbox: async () => ({ reviews, private_drafts: privateDrafts }),
    humanConversations: async () => ({ conversations: [] }),
    professionalConversations: async () => ({ conversations: [] }),
    approveReview: async (...args) => { sent.push(["approve", ...args]); reviews = []; },
    rejectReview: async (...args) => { sent.push(["reject", ...args]); reviews = []; },
  };
  const { ProfessionalConsole } = loadSource("../src/components/ProfessionalConsole.tsx", (id) =>
    id === "../lib/api" ? { api, REPLY_SCOPES: [{ id: "scheduling", label: "Scheduling" }],
      SUBSTANTIVE_UNAVAILABLE: "Advice is unavailable until screening (task 8.10)." } : id === "./Disclosures" ? { ScreeningInbox: () => null } : id === "./ProfessionalBuilder"
      ? { ProfessionalBuilder: () => null } : id === "./HumanConversation"
      ? { HumanConversation: () => null } : id === "./ConnectionsPanel"
        ? { ConnectionsPanel: () => null } : require(id));
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(ProfessionalConsole));
  });
  return { view, sent };
}
const button = (view, text) => view.root.findAllByType("button")
  .find((node) => node.children.join("") === text);

test("a held review hides cached text and cannot be approved, while rejection stays separate", async () => {
  const { view, sent } = await mount({ review_id: "review", content_available: false,
    draft_content: "Confidential stale text must not appear.", content_hash: null,
    hold_reason: "Client access needs renewed permission." });
  try {
    assert.doesNotMatch(JSON.stringify(view.toJSON()), /Confidential stale text/);
    assert.match(JSON.stringify(view.toJSON()), /needs renewed permission/);
    const approve = button(view, "Approve & send");
    assert.equal(approve.props.disabled, true);
    // A stale callback must enforce the same rule even if invoked directly.
    await TestRenderer.act(async () => approve.props.onClick());
    assert.deepEqual(sent, []);
    await TestRenderer.act(async () => button(view, "Reject").props.onClick());
    assert.deepEqual(sent, [["reject", "review"]]);
    assert.equal(button(view, "Approve & send"), undefined);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("approval sends the exact visible draft and never substitutes a held response", async () => {
  const { view, sent } = await mount({ review_id: "current", content_available: true,
    draft_content: "The exact current response.", content_hash: "a".repeat(64), hold_reason: null });
  try {
    assert.equal(button(view, "Approve & send").props.disabled, true); // no scope chosen
    await TestRenderer.act(async () => view.root.findByProps({ id: "scope-current" })
      .props.onChange({ target: { value: "scheduling" } }));
    const approve = button(view, "Approve & send");
    assert.equal(approve.props.disabled, false);
    await TestRenderer.act(async () => approve.props.onClick());
    assert.deepEqual(sent, [["approve", "current", "The exact current response.", "scheduling"]]);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});
test("a private prepare-only draft is shown to the professional with no send or decide action", async () => {
  const { view, sent } = await mount({ review_id: "pending", content_available: false,
    draft_content: null, content_hash: null, hold_reason: "held" },
  [{ review_id: "private", reviewer_agent_id: "a", draft_content: "Private prepared text.",
    content_hash: "b".repeat(64) }]);
  try {
    const approveButtons = () => view.root.findAllByType("button").filter((b) =>
      b.children.join("") === "Approve & send").length;
    // The inbox opens on the pending review; private drafts are their own view.
    assert.equal(approveButtons(), 1);
    const privateView = view.root.findAllByProps({ className: "ux-inbox-view" })
      .find((b) => b.findAllByType("span").some((n) => n.children.join("") === "Private Drafts"));
    await TestRenderer.act(async () => privateView.props.onClick());
    const json = JSON.stringify(view.toJSON());
    assert.match(json, /Private prepared text\./);
    assert.match(json, /never sent to the person who asked/);
    // The private draft adds no send or decide action.
    assert.equal(approveButtons(), 0);
    assert.deepEqual(sent, []);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});
