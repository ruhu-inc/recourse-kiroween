import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer, { act } from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
const resolve = (id) => {
  if (id === "../lib/api") return { api: {}, ApiError };
  if (id.endsWith(".css")) return {};
  return require(id);
};
const panelModule = loadSource("../src/components/ConsultationPanel.tsx", resolve);
const { ConsultationPanel, consultationErrorText } = panelModule;
const { ConsultationInbox } = loadSource("../src/components/ConsultationInbox.tsx",
  (id) => (id === "./ConsultationPanel" ? panelModule : resolve(id)));

function textOf(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (typeof node === "object" && node.children) return textOf(node.children);
  return "";
}
const button = (root, label) => root.findAllByType("button").find((b) => textOf(b).includes(label));
const HASH = "a".repeat(64);
const recipient = { agent_id: "ag_law", display_name: "Okafor Agent" };
const facts = [
  { id: "f1", key: "jurisdiction", value: "England & Wales", origin: "user", confirmation_state: "confirmed", version: 1 },
  { id: "f2", key: "deposit_amount", value: "£1,200", origin: "user", confirmation_state: "confirmed", version: 1 },
];

function panelClient({ gateAllowed = true } = {}) {
  const calls = { preview: [], create: [], approve: [], withdraw: [] };
  let consultations = [
    { id: "pkg_old", matter_id: "m1", recipient_agent_id: "ag_law", purpose: "consultation_request", fields: ["facts"],
      state: "delivered", is_terminal: false, revision: 2, package_hash: HASH, included_fact_keys: ["jurisdiction"],
      included_file_ids: [], included_excerpt_ids: [], is_booking: false, is_engagement: false },
    { id: "pkg_other", matter_id: "m1", recipient_agent_id: "ag_else", purpose: "consultation_request", fields: [],
      state: "draft", revision: 1, package_hash: HASH, included_fact_keys: [], included_file_ids: [],
      included_excerpt_ids: [], is_booking: false, is_engagement: false },
  ];
  const client = {
    async listMatterConsultations() { return { consultations }; },
    async previewConsultationPackage(matterId, body) {
      calls.preview.push({ matterId, body });
      return {
        matter_id: matterId, recipient_agent_id: body.recipient_agent_id, recipient_display_name: "Okafor Agent",
        purpose: body.purpose, fields: body.fields,
        payload: { facts: body.fact_keys.map((k) => ({ key: k, value: facts.find((f) => f.key === k).value })),
          fact_keys: body.fact_keys, open_questions: body.open_questions, summary: body.summary ?? "",
          file_ids: [], excerpt_ids: [] },
        included_fact_keys: body.fact_keys, included_file_ids: [], included_excerpt_ids: [],
        package_hash: "b".repeat(64), gate_allowed: gateAllowed,
        gate_reasons: gateAllowed ? [] : ["screening_missing"], is_booking: false, is_engagement: false,
      };
    },
    async createConsultationPackage(matterId, body) {
      calls.create.push({ matterId, body });
      const created = { id: "pkg_new", matter_id: matterId, recipient_agent_id: body.recipient_agent_id,
        purpose: body.purpose, fields: body.fields, state: "draft", revision: 1, package_hash: "c".repeat(64),
        included_fact_keys: body.fact_keys, included_file_ids: [], included_excerpt_ids: [],
        is_booking: false, is_engagement: false };
      consultations = [created, ...consultations];
      return created;
    },
    async approveConsultationPackage(id, body) {
      calls.approve.push({ id, body });
      consultations = consultations.map((c) => (c.id === id ? { ...c, state: "approved" } : c));
      return { id, state: "approved", revision: 2, package_hash: body.expected_package_hash, outbox_event_id: "ob", approved_at: null, is_booking: false, is_engagement: false };
    },
    async withdrawConsultationPackage(id, body) {
      calls.withdraw.push({ id, body });
      consultations = consultations.map((c) => (c.id === id ? { ...c, state: "withdrawn", is_terminal: true } : c));
      return { id, state: "withdrawn", revision: 3 };
    },
  };
  return { client, calls };
}

async function render(element) {
  let renderer;
  await act(async () => { renderer = TestRenderer.create(element); });
  return renderer;
}

test("ConsultationPanel: lists only this recipient, previews ticked facts, saves, approves with the package hash", async () => {
  const { client, calls } = panelClient();
  const r = await render(React.createElement(ConsultationPanel, { matterId: "m1", recipient, confirmedFacts: facts, client }));
  let text = textOf(r.toJSON());
  assert.ok(text.includes("Delivered"));
  assert.ok(!text.includes("Ready for your approval"), "another recipient's draft is not listed");
  assert.ok(text.includes("not a booking"));

  await act(async () => { button(r.root, "New request").props.onClick(); });
  const previewButton = () => button(r.root, "Preview what will be sent");
  assert.equal(previewButton().props.disabled, true, "nothing ticked: no preview");
  const boxes = r.root.findAll((n) => n.type === "input" && n.props.type === "checkbox");
  await act(async () => { boxes[1].props.onChange(); });
  const [questions] = r.root.findAllByType("textarea");
  await act(async () => { questions.props.onChange({ target: { value: "Do you handle deposits?\n\nWhat does it cost?" } }); });
  await act(async () => { r.root.findByProps({ className: "cx-form" }).props.onSubmit({ preventDefault() {} }); });
  assert.equal(calls.preview.length, 1);
  assert.deepEqual(calls.preview[0].body.fact_keys, ["deposit_amount"]);
  assert.deepEqual(calls.preview[0].body.open_questions, ["Do you handle deposits?", "What does it cost?"]);
  text = textOf(r.toJSON());
  assert.ok(text.includes("£1,200"));
  assert.ok(!text.includes("England & Wales: "), "unticked fact is not in the package");

  await act(async () => { button(r.root, "Save request").props.onClick(); });
  assert.equal(calls.create.length, 1);
  assert.match(calls.create[0].body.client_request_id, /.+/);
  assert.deepEqual(calls.create[0].body.fact_keys, ["deposit_amount"]);
  assert.ok(textOf(r.toJSON()).includes("Ready for your approval"));

  await act(async () => { button(r.root, "Approve and send").props.onClick(); });
  assert.deepEqual(calls.approve.map((c) => [c.id, c.body.expected_package_hash]), [["pkg_new", "c".repeat(64)]]);
  assert.match(calls.approve[0].body.operation_id, /.+/);
});

test("ConsultationPanel: a closed gate explains why and disables saving; withdraw sends an operation id", async () => {
  const { client, calls } = panelClient({ gateAllowed: false });
  const r = await render(React.createElement(ConsultationPanel, { matterId: "m1", recipient, confirmedFacts: facts, client }));
  await act(async () => { button(r.root, "New request").props.onClick(); });
  const boxes = r.root.findAll((n) => n.type === "input" && n.props.type === "checkbox");
  await act(async () => { boxes[0].props.onChange(); });
  await act(async () => { r.root.findByProps({ className: "cx-form" }).props.onSubmit({ preventDefault() {} }); });
  const text = textOf(r.toJSON());
  assert.ok(text.includes("No conflict check has been done"));
  assert.equal(button(r.root, "Save request").props.disabled, true);
  await act(async () => { button(r.root, "Save request").props.onClick(); });
  assert.equal(calls.create.length, 0);

  await act(async () => { button(r.root, "Withdraw").props.onClick(); });
  assert.equal(calls.withdraw.length, 1);
  assert.equal(calls.withdraw[0].id, "pkg_old");
  assert.match(calls.withdraw[0].body.operation_id, /.+/);
  assert.ok(textOf(r.toJSON()).includes("Withdrawn"));
});

test("consultationErrorText: 409s become plain 'Nothing was sent' sentences", () => {
  assert.match(consultationErrorText(new ApiError(409, "Confirmed facts changed or the package expired; preview a fresh package.")), /facts changed/);
  assert.match(consultationErrorText(new ApiError(409, "Access needs fresh screening or consent.")), /conflict check/);
  assert.match(consultationErrorText(new ApiError(409, "The consultation changed or the operation id differs.")), /^Nothing was sent\. The request changed/);
});

test("ConsultationInbox: decides with the inbox item's package hash and package revision and a valid reason", async () => {
  const decisions = [];
  let items = [{
    id: "inb_1", package_id: "pkg_1", recipient_agent_id: "ag_law", recipient_display_name: "Okafor Agent",
    client_display_label: "Prospective client", state: "delivered", is_terminal: false,
    package_hash: HASH, package_revision: 4,
    approved_payload: { facts: [{ key: "deposit_amount", value: "£1,200" }], open_questions: ["Can you help?"], summary: "Deposit kept.", file_ids: ["v1"], excerpt_ids: [] },
    delivered_at: "2026-11-19T10:00:00Z", decided_at: null, decision_reason_code: null, is_booking: false, is_engagement: false,
  }];
  const client = {
    async consultationInbox() { return { consultations: items }; },
    async decideConsultation(inboxId, body) {
      decisions.push({ inboxId, body });
      items = items.map((i) => ({ ...i, state: "declined_request", is_terminal: true, decision_reason_code: body.reason_code }));
      return { id: inboxId, package_id: "pkg_1", state: "declined_request", revision: 5, decision_reason_code: body.reason_code, decided_at: null, is_booking: false, is_engagement: false };
    },
  };
  const decided = [];
  const r = await render(React.createElement(ConsultationInbox, { client, onDecided: (x) => decided.push(x) }));
  assert.ok(textOf(r.toJSON()).includes("not a booking or engagement"));
  await act(async () => { button(r.root, "Review").props.onClick(); });
  const text = textOf(r.toJSON());
  assert.ok(text.includes("£1,200") && text.includes("Can you help?") && text.includes("1 files"));

  const decline = r.root.findAll((n) => n.type === "input" && n.props.type === "radio")[1];
  await act(async () => { decline.props.onChange(); });
  const options = r.root.findByType("select").findAllByType("option").map((o) => o.props.value);
  assert.deepEqual(options, ["outside_practice_area", "capacity_unavailable", "cannot_assist"]);
  await act(async () => { r.root.findByProps({ className: "cx-decide" }).props.onSubmit({ preventDefault() {} }); });
  assert.equal(decisions.length, 1);
  assert.equal(decisions[0].inboxId, "inb_1");
  assert.equal(decisions[0].body.decision, "decline");
  assert.equal(decisions[0].body.expected_hash, HASH);
  assert.equal(decisions[0].body.expected_revision, 4);
  assert.equal(decisions[0].body.reason_code, "outside_practice_area");
  assert.equal(decided.length, 1);
  assert.ok(textOf(r.toJSON()).includes("They declined"));
});

test("ConsultationInbox: a 409 reloads and says it changed", async () => {
  let loads = 0;
  const client = {
    async consultationInbox() {
      loads += 1;
      return { consultations: [{ id: "inb_2", package_id: "p", recipient_agent_id: "a", recipient_display_name: "A",
        client_display_label: "Prospective client", state: "delivered", is_terminal: false, package_hash: HASH,
        package_revision: 1, approved_payload: {}, delivered_at: null, decided_at: null, decision_reason_code: null,
        is_booking: false, is_engagement: false }] };
    },
    async decideConsultation() { throw new ApiError(409, "The consultation changed or the operation id differs."); },
  };
  const r = await render(React.createElement(ConsultationInbox, { client }));
  await act(async () => { button(r.root, "Review").props.onClick(); });
  await act(async () => { r.root.findByProps({ className: "cx-decide" }).props.onSubmit({ preventDefault() {} }); });
  assert.equal(loads, 2);
  assert.ok(textOf(r.toJSON()).includes("changed or was withdrawn"));
});

test("consultation: when only your permission is missing, Allow These Facts records it for exactly those facts", async () => {
  const { client, calls } = panelClient();
  let consentGiven = false;
  const consentCalls = [];
  const basePreview = client.previewConsultationPackage;
  client.previewConsultationPackage = async (matterId, body) => {
    const pv = await basePreview(matterId, body);
    return consentGiven ? pv
      : { ...pv, gate_allowed: false, gate_reasons: ["substantive_consent_missing_or_narrower"] };
  };
  client.previewSubstantiveConsent = async (matterId, body) => {
    consentCalls.push(["preview", body]);
    return { matter_id: matterId, recipient_agent_id: body.recipient_agent_id, screening_id: "scr_9",
      screening_revision: 4, purpose: body.purpose, permitted_fields: body.permitted_fields,
      fact_keys: body.fact_keys, file_ids: [], excerpt_ids: [], package_revision: 1,
      package_hash: "d".repeat(64), reply_scope: null, valid_days: 30, reasons: [] };
  };
  client.createSubstantiveConsent = async (matterId, body) => {
    consentCalls.push(["create", body]); consentGiven = true;
    return { id: "cons", ...body, expires_at: "2027-01-01T00:00:00Z", revoked_at: null };
  };
  const r = await render(React.createElement(ConsultationPanel, {
    matterId: "m1", recipient, confirmedFacts: facts, purpose: "consultation_request", client,
  }));
  await act(async () => { button(r.root, "New request").props.onClick(); });
  const box = r.root.findAllByType("input").find((i) => i.props.type === "checkbox");
  await act(async () => { box.props.onChange(); });
  await act(async () => { r.root.findByType("form").props.onSubmit({ preventDefault() {} }); });
  assert.ok(textOf(r.toJSON()).includes("Allow them to receive the facts above"));
  assert.equal(button(r.root, "Save request").props.disabled, true);
  await act(async () => { await button(r.root, "Allow These Facts").props.onClick(); });
  const created = consentCalls.find((c) => c[0] === "create")[1];
  assert.deepEqual(created.fact_keys, ["jurisdiction"]);
  assert.equal(created.purpose, "consultation_request");
  assert.equal(created.package_hash, "d".repeat(64));
  assert.equal(created.screening_id, "scr_9");
  assert.equal(button(r.root, "Save request").props.disabled, false);
  assert.equal(calls.preview.length, 2, "previewed again after allowing");
});
