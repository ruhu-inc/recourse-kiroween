import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const resolve = (id) => {
  if (id === "../lib/api") return { api: {} };
  if (id.endsWith(".css")) return {};
  return require(id);
};
const { DirectChatPanel } = loadSource("../src/components/DirectChatPanel.tsx", resolve);
const { SharedFilesPanel } = loadSource("../src/components/SharedFilesPanel.tsx", resolve);

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const button = (root, label) => root.findAllByType("button").find((b) => textOf(b).includes(label));
const settle = () => new Promise((r) => setTimeout(r, 0));

class HttpError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const recipient = { agent_id: "ag_lawyer", display_name: "Okafor & Partners" };
const facts = [{ id: "f1", key: "landlord_name", value: "Acme Lettings", origin: "user", confirmation_state: "confirmed",
  version: 1, source_turn_id: null, source_quote: null, controlled_key: false }];
const documents = [{
  id: "doc_1", matter_id: "m1", state: "ready", revision: 1, current_version_id: "ver_1",
  versions: [{ id: "ver_1", state: "ready", superseded: false }],
}, {
  id: "doc_2", matter_id: "m1", state: "scanning", revision: 1, current_version_id: "ver_2",
  versions: [{ id: "ver_2", state: "scanning", superseded: false }],
}];

function grantFor(overrides = {}) {
  return {
    grant_id: "g1", matter_id: "m1", recipient_agent_id: recipient.agent_id, thread_id: "t1", task_id: null,
    purpose: "Ask about deposit", permitted_fields: ["free_text", "facts"], permitted_fact_keys: ["landlord_name"],
    selected_file_ids: [], selected_excerpt_ids: [], workflow_version: "direct-chat-v1",
    expires_at: "2026-12-01T00:00:00Z", grant_hash: "h".repeat(64), revision: 1, state: "active",
    revoked_at: null, max_messages: 20, messages_used: 0, ...overrides,
  };
}

function chatClient(calls, { turns = [], grants = {}, sendResult } = {}) {
  return {
    async timeline(id) { calls.push(["timeline", id]); return { turns }; },
    async directChat(id) { calls.push(["directChat", id]); return grants[id]; },
    async previewDirectChat(body) {
      calls.push(["preview", body]);
      return { preview_id: "pv1", matter_id: body.matter_id, recipient_agent_id: body.recipient_agent_id,
        purpose: body.purpose, permitted_fields: body.permitted_fields, permitted_fact_keys: body.permitted_fact_keys,
        selected_file_ids: body.selected_file_ids, selected_excerpt_ids: [], workflow_version: "direct-chat-v1",
        expires_at: "2026-12-01T00:00:00Z", jurisdiction: "England & Wales", package: {},
        preview_hash: "a".repeat(64), state: "open" };
    },
    async openDirectChat(previewId, hash, max) { calls.push(["open", previewId, hash, max]); return grantFor(); },
    async revokeDirectChat(id) { calls.push(["revoke", id]); return grantFor({ state: "revoked", revoked_at: "2026-11-20T00:00:00Z" }); },
    async sendDirectMessage(id, body) {
      calls.push(["send", id, body]);
      if (sendResult instanceof Error) throw sendResult;
      return sendResult ?? { state: "accepted", grant_id: id, thread_id: "t1", client_message_id: body.client_message_id,
        message_id: "msg1", job_id: "j1", held_message_id: null, duplicate: false, dispatch_state: "dispatched" };
    },
    async previewSubstantiveConsent(matterId, body) {
      calls.push(["consentPreview", matterId, body]);
      return { matter_id: matterId, recipient_agent_id: body.recipient_agent_id, screening_id: "scr_1",
        screening_revision: 2, purpose: body.purpose, permitted_fields: body.permitted_fields,
        fact_keys: body.fact_keys, file_ids: body.file_ids, excerpt_ids: [], package_revision: 1,
        package_hash: "c".repeat(64), reply_scope: null, valid_days: body.valid_days, reasons: [] };
    },
    async createSubstantiveConsent(matterId, body) {
      calls.push(["consentCreate", matterId, body]);
      return { id: "cons1", ...body, expires_at: "2026-12-01T00:00:00Z", revoked_at: null };
    },
    async thread(id) {
      calls.push(["thread", id]);
      return { thread_id: id, participants: ["ag_me", recipient.agent_id], messages: [
        { id: "x1", client_message_id: "c1", sender_agent_id: "ag_me", recipient_agent_id: recipient.agent_id,
          message_type: "service_query", purpose: null, provenance: null },
        { id: "x2", client_message_id: "c2", sender_agent_id: recipient.agent_id, recipient_agent_id: "ag_me",
          message_type: "service_query", purpose: null, provenance: "professional_agent" },
      ] };
    },
  };
}

async function render(element) {
  let renderer;
  await act(async () => { renderer = TestRenderer.create(element); });
  for (let i = 0; i < 5; i++) await act(async () => { await settle(); });
  return renderer;
}

test("direct chat: opens only after the conflict check clears", async () => {
  const calls = [];
  const r = await render(React.createElement(DirectChatPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, documents, cleared: false, client: chatClient(calls),
  }));
  assert.ok(textOf(r.toJSON()).includes("once Okafor & Partners has cleared your conflict check"));
  assert.equal(r.root.findAllByType("form").length, 0);
});

test("direct chat: uses the cleared purpose, reviews the exact grant, and opening records permission for exactly it", async () => {
  const calls = [];
  const r = await render(React.createElement(DirectChatPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, documents, purpose: "consultation_request",
    client: chatClient(calls),
  }));
  assert.ok(textOf(r.toJSON()).includes("No open chat with Okafor & Partners"));
  assert.ok(textOf(r.toJSON()).includes("Asking about a consultation"));
  // Share one confirmed fact; the scanning document is not offered.
  const factsBox = r.root.findAllByType("input").find((i) => i.props.type === "checkbox");
  await act(async () => { factsBox.props.onChange({ target: { checked: true } }); });
  const keyBox = r.root.findAllByType("input").filter((i) => i.props.type === "checkbox")[1];
  await act(async () => { keyBox.props.onChange(); });
  assert.ok(!textOf(r.toJSON()).includes("Document 2"));
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  const preview = calls.find((c) => c[0] === "preview")[1];
  assert.equal(preview.purpose, "consultation_request");
  assert.deepEqual(preview.permitted_fields, ["free_text", "facts"]);
  assert.deepEqual(preview.permitted_fact_keys, ["landlord_name"]);
  const shown = textOf(r.toJSON());
  assert.ok(shown.includes("Acme Lettings") && shown.includes("England & Wales"));
  await act(async () => { button(r.root, "Allow and open chat").props.onClick(); });
  await act(async () => { await settle(); });
  assert.deepEqual(calls.find((c) => c[0] === "open"), ["open", "pv1", "a".repeat(64), 20]);
  // The permission matches the grant exactly, bound to the preview's hash.
  const consent = calls.find((c) => c[0] === "consentCreate")[2];
  assert.equal(consent.purpose, "Ask about deposit");
  assert.deepEqual(consent.fact_keys, ["landlord_name"]);
  assert.equal(consent.package_hash, "c".repeat(64));
  assert.equal(consent.screening_id, "scr_1");
  assert.ok(textOf(r.toJSON()).includes("Direct chat with Okafor & Partners"));
});

test("direct chat: an existing grant is found from the timeline, sends within it, held is said plainly, ending needs confirmation", async () => {
  const calls = [];
  const client = chatClient(calls, {
    turns: [{ id: "tt", role: "event", kind: "direct_chat_granted", text: "", seq: 1,
      data: { grant_id: "g1", recipient_agent_id: recipient.agent_id } },
    { id: "other", role: "event", kind: "direct_chat_granted", text: "", seq: 2,
      data: { grant_id: "g9", recipient_agent_id: "someone_else" } }],
    grants: { g1: grantFor() },
    sendResult: { state: "held", grant_id: "g1", thread_id: "t1", client_message_id: "x", message_id: null,
      job_id: null, held_message_id: "h1", duplicate: false, dispatch_state: "held" },
  });
  const r = await render(React.createElement(DirectChatPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, documents, client,
  }));
  assert.ok(!calls.some((c) => c[0] === "directChat" && c[1] === "g9"), "other recipients' grants are ignored");
  const text = textOf(r.toJSON());
  assert.ok(text.includes("0 of 20 messages used"));
  assert.ok(text.includes("You") && text.includes("Replied"));

  const box = r.root.findByType("textarea");
  await act(async () => { box.props.onChange({ target: { value: "Can you help?" } }); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  await act(async () => { await settle(); });
  const send = calls.find((c) => c[0] === "send");
  assert.equal(send[1], "g1");
  assert.match(send[2].client_message_id, /^[0-9a-f-]{36}$/);
  assert.equal(send[2].text, "Can you help?");
  assert.ok(textOf(r.toJSON()).includes("Held, not sent."));

  await act(async () => { button(r.root, "End this chat").props.onClick(); });
  assert.ok(!calls.some((c) => c[0] === "revoke"), "first click only asks");
  await act(async () => { button(r.root, "Yes, end chat").props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "revoke"), ["revoke", "g1"]);
  assert.ok(textOf(r.toJSON()).includes("Earlier chats"));
});

test("direct chat: a lost send keeps its client_message_id for the retry", async () => {
  const calls = [];
  const client = chatClient(calls, {
    turns: [{ id: "tt", role: "event", kind: "direct_chat_granted", text: "", seq: 1,
      data: { grant_id: "g1", recipient_agent_id: recipient.agent_id } }],
    grants: { g1: grantFor() },
    sendResult: new TypeError("Failed to fetch"),
  });
  const r = await render(React.createElement(DirectChatPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, documents, client,
  }));
  const box = r.root.findByType("textarea");
  await act(async () => { box.props.onChange({ target: { value: "Hello" } }); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  const sends = calls.filter((c) => c[0] === "send");
  assert.equal(sends.length, 2);
  assert.equal(sends[0][2].client_message_id, sends[1][2].client_message_id);
  assert.ok(textOf(r.toJSON()).includes("will not be sent twice"));
});

function shareClient(calls, { createError } = {}) {
  return {
    async sharedPackages(id) {
      calls.push(["list", id]);
      return { shared_packages: [
        { id: "c1", matter_id: id, recipient_agent_id: recipient.agent_id, purpose: "consultation_request",
          file_ids: ["ver_1"], excerpt_ids: [], package_hash: "p".repeat(64), package_revision: 1,
          reply_scope: "document_review", status: "active", expires_at: "2026-12-20T00:00:00Z", revoked_at: null },
        { id: "c2", matter_id: id, recipient_agent_id: "someone_else", purpose: "x", file_ids: ["ver_1"],
          excerpt_ids: [], package_hash: "q".repeat(64), package_revision: 1, reply_scope: null, status: "active",
          expires_at: null, revoked_at: null },
      ] };
    },
    async previewSharedPackage(id, body) {
      calls.push(["preview", id, body]);
      return { matter_id: id, recipient_agent_id: body.recipient_agent_id, screening_id: "scr_1",
        screening_revision: 3, purpose: body.purpose, permitted_fields: ["files"], fact_keys: [],
        file_ids: body.version_ids, excerpt_ids: [], package_revision: 1, package_hash: "b".repeat(64),
        reply_scope: body.reply_scope, valid_days: body.valid_days, reasons: ["Cleared conflict check"] };
    },
    async createSharedPackage(id, body) {
      calls.push(["create", id, body]);
      if (createError) throw createError;
      return { id: "c3", ...body };
    },
    async withdrawSharedPackage(id) { calls.push(["withdraw", id]); return { id, revision: 2, revoked_at: "now" }; },
  };
}

test("shared files: nothing but the explanation until the conflict check clears", async () => {
  const calls = [];
  const r = await render(React.createElement(SharedFilesPanel, {
    matterId: "m1", recipient, cleared: false, documents, client: shareClient(calls),
  }));
  assert.ok(textOf(r.toJSON()).includes("only after their conflict check clears"));
  assert.equal(r.root.findAllByType("button").length, 0);
  assert.deepEqual(calls, []);
});

test("shared files: preview then share with the screening and hash it bound; withdraw", async () => {
  const calls = [];
  const r = await render(React.createElement(SharedFilesPanel, {
    matterId: "m1", recipient, cleared: true, documents, documentName: (id) => id === "doc_1" ? "lease.pdf" : "",
    client: shareClient(calls),
  }));
  let text = textOf(r.toJSON());
  assert.ok(text.includes("1 file") && !text.includes("someone_else"));
  assert.equal(r.root.findAllByType("li").length, 1, "only this recipient's packages");
  assert.ok(text.includes("lease.pdf") && !text.includes("Document 2"));

  const box = r.root.findAllByType("input").find((i) => i.props.type === "checkbox");
  await act(async () => { box.props.onChange(); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  const [, , previewBody] = calls.find((c) => c[0] === "preview");
  assert.deepEqual(previewBody.version_ids, ["ver_1"]);
  assert.equal(previewBody.reply_scope, "document_review");
  assert.ok(textOf(r.toJSON()).includes("Cleared conflict check"));

  await act(async () => { button(r.root, "Share these files").props.onClick(); });
  const [, , created] = calls.find((c) => c[0] === "create");
  assert.equal(created.screening_id, "scr_1");
  assert.equal(created.screening_revision, 3);
  assert.equal(created.package_hash, "b".repeat(64));

  await act(async () => { button(r.root, "Withdraw").props.onClick(); });
  assert.deepEqual(calls.find((c) => c[0] === "withdraw"), ["withdraw", "c1"]);
});

test("shared files: a changed conflict check shares nothing and asks to review again", async () => {
  const calls = [];
  const r = await render(React.createElement(SharedFilesPanel, {
    matterId: "m1", recipient, cleared: true, documents,
    client: shareClient(calls, { createError: new HttpError(409, "screening changed") }),
  }));
  const box = r.root.findAllByType("input").find((i) => i.props.type === "checkbox");
  await act(async () => { box.props.onChange(); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  await act(async () => { button(r.root, "Share these files").props.onClick(); });
  const text = textOf(r.toJSON());
  assert.ok(text.includes("The conflict check changed; nothing was shared. Review again."));
  assert.ok(!text.includes("Share these files"));
});

test("direct chat: a held message is listed and Send Now resends it with its own id", async () => {
  const calls = [];
  const held = { held_message_id: "h1", client_message_id: "cm-held", message_type: "capability_query",
    text: "Can you help with my deposit?", fact_keys: ["landlord_name"], created_at: "2026-11-20T00:00:00Z" };
  const client = chatClient(calls, {
    turns: [{ id: "tt", role: "event", kind: "direct_chat_granted", text: "", seq: 1,
      data: { grant_id: "g1", recipient_agent_id: recipient.agent_id } }],
    grants: { g1: grantFor({ held_messages: [held] }) },
  });
  const r = await render(React.createElement(DirectChatPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, documents, client,
  }));
  const text = textOf(r.toJSON());
  assert.ok(text.includes("Not sent yet") && text.includes("Can you help with my deposit?"));
  await act(async () => { button(r.root, "Send Now").props.onClick(); });
  const send = calls.find((c) => c[0] === "send");
  assert.equal(send[2].client_message_id, "cm-held");
  assert.equal(send[2].message_type, "capability_query");
  assert.deepEqual(send[2].disclosed_fact_keys, ["landlord_name"]);
});
