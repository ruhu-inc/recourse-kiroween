import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";
import { MessageContent } from "./load-message-content.mjs";

const require = createRequire(import.meta.url);
const SCOPES = { REPLY_SCOPES: [{ id: "service_information", label: "Service information" }],
  SUBSTANTIVE_UNAVAILABLE: "Advice is unavailable until screening (task 8.10)." };
const chooseScope = (view) => TestRenderer.act(async () => view.root.findByProps({ id: "reply-scope" })
  .props.onChange({ target: { value: "service_information" } }));
class ApiError extends Error { constructor(status) { super("Request conflict"); this.status = status; } }
const context = (extra = {}) => ({ review_id: "review", thread_id: "thread", mode: "human",
  revision: 1, controlled_by_you: true, controller_display_name: "Reviewer", can_reply: true,
  exchange_hash: "a".repeat(64), originating_message_id: "request", before_message_id: null,
  messages: [{ id: "message", role: "professional", provenance: "human_authored",
    author_display_name: "Reviewer", text: "A human-authored response" }], ...extra });

async function mount(api, target = { reviewId: "review" }) {
  const { HumanConversation } = loadSource("../src/components/HumanConversation.tsx", (id) =>
    id === "../lib/api" ? { api, ApiError, ...SCOPES }
      : id === "./MessageContent" ? { MessageContent } : require(id));
  let view;
  await TestRenderer.act(async () => {
    view = TestRenderer.create(React.createElement(HumanConversation,
      { ...target, onChanged: async () => {} }));
  });
  return view;
}
const button = (view, text) => view.root.findAllByType("button")
  .find((node) => node.children.join("") === text);

test("professional chat formats AI replies while keeping client and human text literal", async () => {
  const view = await mount({ humanConversation: async () => context({ messages: [
    { id: "client", role: "client", text: "**Client's wording**" },
    { id: "human", role: "professional", provenance: "human_authored",
      author_display_name: "Reviewer", text: "**Human's wording**" },
    { id: "agent", role: "professional", provenance: "automated_under_policy",
      text: "### Preparation\n\n**Gather records.**" },
  ] }) });
  try {
    assert.equal(view.root.findAllByType("h3").length, 1);
    assert.equal(view.root.findByType("h3").children.join(""), "Preparation");
    assert.match(JSON.stringify(view.toJSON()), /\*\*Client's wording\*\*/);
    assert.match(JSON.stringify(view.toJSON()), /\*\*Human's wording\*\*/);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("a human return needs an approved summary and a lost response keeps the same operation", async () => {
  const sent = [];
  const view = await mount({ humanConversation: async () => context(),
    controlConversation: async (_id, body) => {
      sent.push(body);
      if (sent.length === 1) throw new Error("Lost response");
    } });
  try {
    const resume = () => button(view, "Return to assistant");
    assert.equal(resume().props.disabled, true);
    await TestRenderer.act(async () => view.root.findByProps({ id: "handoff-summary" })
      .props.onChange({ target: { value: "An approved account of the exchange." } }));
    assert.equal(resume().props.disabled, true);
    await TestRenderer.act(async () => view.root.findByType("input")
      .props.onChange({ target: { checked: true } }));
    assert.equal(resume().props.disabled, false);
    await TestRenderer.act(async () => {
      const action = resume().props.onClick;
      await Promise.all([action(), action()]);
    });
    assert.equal(sent.length, 1);
    assert.equal(view.root.findByProps({ id: "handoff-summary" }).props.disabled, true);
    await TestRenderer.act(async () => button(view, "Retry pending action").props.onClick());
    assert.equal(sent.length, 2);
    assert.deepEqual(sent[1], sent[0]);
    assert.equal(sent[0].expected_revision, 1);
    assert.equal(sent[0].text, "An approved account of the exchange.");
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("a definitive stale-command conflict refreshes before a new reply", async () => {
  let revision = 1;
  const sent = [];
  const view = await mount({ humanConversation: async () => context({ revision }),
    controlConversation: async (_id, body) => {
      sent.push(body);
      if (sent.length === 1) { revision = 2; throw new ApiError(409); }
    } });
  try {
    await TestRenderer.act(async () => view.root.findByProps({ id: "human-response" })
      .props.onChange({ target: { value: "A professional reply." } }));
    await chooseScope(view);
    await TestRenderer.act(async () => button(view, "Send human reply").props.onClick());
    assert.equal(button(view, "Retry pending action"), undefined);
    await chooseScope(view);
    await TestRenderer.act(async () => button(view, "Send human reply").props.onClick());
    assert.equal(sent[1].expected_revision, 2);
    assert.notEqual(sent[0].operation_id, sent[1].operation_id);
    assert.equal(sent[1].text, "A professional reply.");
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("revoked source access hides replies and another controller cannot send", async () => {
  for (const extra of [{ can_reply: false, messages: [] }, { controlled_by_you: false }]) {
    const view = await mount({ humanConversation: async () => context(extra) });
    try {
      const send = button(view, "Send human reply");
      assert.ok(send === undefined || send.props.disabled);
      assert.equal(button(view, "Return to assistant")?.props.disabled ?? true, true);
    } finally { await TestRenderer.act(async () => view.unmount()); }
  }
});

test("loading older messages cannot replace command bindings with a stale page", async () => {
  let latest = 1;
  const sent = [];
  const view = await mount({
    humanConversation: async (_id, before) => before
      ? context({ revision: 2, messages: [], before_message_id: null })
      : context({ revision: latest++, before_message_id: "older" }),
    controlConversation: async (_id, body) => sent.push(body),
  });
  try {
    await TestRenderer.act(async () => button(view, "Earlier messages").props.onClick());
    assert.match(view.root.findByProps({ role: "alert" }).children.join(""), /conversation changed/);
    await TestRenderer.act(async () => view.root.findByProps({ id: "human-response" })
      .props.onChange({ target: { value: "A reply after reviewing the latest messages." } }));
    await chooseScope(view);
    await TestRenderer.act(async () => button(view, "Send human reply").props.onClick());
    assert.equal(sent[0].expected_revision, 2);
    assert.match(JSON.stringify(view.toJSON()), /Reviewer/);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});

test("a conversation without a review uses the thread endpoint for explicit takeover", async () => {
  const sent = [];
  const view = await mount({
    professionalConversation: async (thread) => {
      assert.equal(thread, "unreviewed");
      return context({ review_id: null, mode: "agent", revision: 0 });
    },
    controlProfessionalConversation: async (thread, body) => sent.push([thread, body]),
  }, { threadId: "unreviewed" });
  try {
    await TestRenderer.act(async () => button(view, "Take over conversation").props.onClick());
    assert.equal(sent.length, 1);
    assert.equal(sent[0][0], "unreviewed");
    assert.equal(sent[0][1].action, "takeover");
    assert.equal(sent[0][1].expected_revision, 0);
  } finally { await TestRenderer.act(async () => view.unmount()); }
});
test("a reply cannot be sent without a non-substantive scope, and carries the chosen one", async () => {
  const sent = [];
  const view = await mount({ humanConversation: async () => context(),
    controlConversation: async (_id, body) => sent.push(body) });
  try {
    await TestRenderer.act(async () => view.root.findByProps({ id: "human-response" })
      .props.onChange({ target: { value: "We handle contract reviews." } }));
    assert.equal(button(view, "Send human reply").props.disabled, true);
    assert.match(JSON.stringify(view.toJSON()), /task 8\.10/);
    await chooseScope(view);
    assert.equal(button(view, "Send human reply").props.disabled, false);
    await TestRenderer.act(async () => button(view, "Send human reply").props.onClick());
    assert.equal(sent[0].reply_scope, "service_information");
  } finally { await TestRenderer.act(async () => view.unmount()); }
});
