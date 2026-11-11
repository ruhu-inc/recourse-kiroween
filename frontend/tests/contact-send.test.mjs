import assert from "node:assert/strict";
import test from "node:test";
import { loadSource } from "./load-source.mjs";

const { sendConfirmed, previewDiffers, keptSelection, sentCount, isPreviewChanged } =
  loadSource("../src/lib/contactSend.ts");

const recipient = (id, extra = {}) => ({ agent_id: id, display_name: `Firm ${id}`,
  agent_type: "firm", owner_display_name: `Owner ${id}`, verified: true,
  jurisdictions: ["Lagos"], practice_areas: ["contracts"], ...extra });
const fact = (key, value) => ({ key, value, confirmation_state: "confirmed" });
function preview(overrides = {}) {
  return { preview_hash: "h", grantee_agent_id: "me", matter_id: "m", goal: "Compare",
    question: "Do you handle this?", message_types: ["service_query"],
    recipients: [recipient("a"), recipient("b")], jurisdiction: "Lagos",
    shared_facts: [fact("employer", "Acme"), fact("role", "Engineer")],
    max_messages: 6, max_hop_depth: 2, max_tokens: 1000, max_model_calls: 5,
    max_cost_usd_nanos: 1000, ...overrides };
}
const intent = (shown, chosenKeys = ["employer"]) => ({ agentId: "me", matterId: "m", shown,
  chosenKeys, goal: shown.goal, question: shown.question });

// A server that builds the package from "live" facts, like the real one.
function server(live = {}) {
  const state = { facts: { employer: "Acme", role: "Engineer" }, recipients: [recipient("a"), recipient("b")],
    previews: 0, grants: [], threads: [], messages: [], failSend: null, ...live };
  const api = {
    async previewMandate(body) {
      state.previews += 1;
      return preview({ preview_hash: "hash" + state.previews, goal: body.goal, question: body.question,
        recipients: state.recipients.filter((r) => body.recipient_agent_ids.includes(r.agent_id)),
        shared_facts: body.requested_fact_keys.map((k) => fact(k, state.facts[k])) });
    },
    async grantMandate(hash) { state.grants.push(hash); return { id: "mandate" + state.grants.length }; },
    async openThread(_me, to) { state.threads.push(to); return { thread_id: `thread-${to}-${state.threads.length}` }; },
    async sendMessage(_me, body) {
      const error = state.failSend?.(body);
      if (error) throw error;
      // The server deduplicates on (thread, client_message_id).
      if (!state.messages.some((m) => m.thread_id === body.thread_id
        && m.client_message_id === body.client_message_id)) state.messages.push(body);
      return { message_id: "msg", job_id: `job-${body.recipient_agent_id}`, state: "queued" };
    },
  };
  return { api, state };
}

test("a fact changed elsewhere is shown again, not granted or sent", async () => {
  const shown = preview();
  const { api, state } = server({ facts: { employer: "Beta", role: "Engineer" } });
  const attempt = { current: null };
  await assert.rejects(sendConfirmed(api, attempt, intent(shown)), isPreviewChanged);
  assert.deepEqual([state.grants, state.threads, state.messages], [[], [], []]);
  assert.equal(attempt.current, null);
});

test("an unchanged preview is granted once and each recipient gets one request", async () => {
  const { api, state } = server();
  const jobs = await sendConfirmed(api, { current: null }, intent(preview()));
  assert.deepEqual(jobs, ["job-a", "job-b"]);
  assert.equal(state.grants.length, 1);
  assert.deepEqual(state.messages.map((m) => [m.recipient_agent_id, m.mandate_id, m.payload,
    m.disclosed_fact_keys]), [["a", "mandate1", "Do you handle this?", ["employer"]],
    ["b", "mandate1", "Do you handle this?", ["employer"]]]);
});

test("confirming again after a partial failure sends only what is missing", async () => {
  const { api, state } = server();
  let failures = 1;
  state.failSend = (body) => body.recipient_agent_id === "b" && failures-- > 0
    ? Object.assign(new Error("message budget"), { status: 429 }) : null;
  const attempt = { current: null };
  const shown = preview();
  await assert.rejects(sendConfirmed(api, attempt, intent(shown)), /message budget/);
  assert.equal(sentCount(attempt.current), 1);
  const jobs = await sendConfirmed(api, attempt, intent(shown));
  assert.deepEqual(jobs, ["job-a", "job-b"]);
  assert.deepEqual(state.messages.map((m) => m.recipient_agent_id), ["a", "b"]);
  assert.deepEqual([state.grants.length, state.threads, state.previews], [1, ["a", "b"], 1]);
  assert.equal(attempt.current, null);
});

test("a send whose response was lost is retried as the same message", async () => {
  const { api, state } = server();
  const real = api.sendMessage;
  let lose = true;
  api.sendMessage = async (me, body) => {
    const accepted = await real(me, body);
    if (lose && body.recipient_agent_id === "a") { lose = false; throw new TypeError("network"); }
    return accepted;
  };
  const attempt = { current: null };
  const shown = preview();
  await assert.rejects(sendConfirmed(api, attempt, intent(shown)), TypeError);
  await sendConfirmed(api, attempt, intent(shown));
  assert.deepEqual(state.messages.map((m) => m.recipient_agent_id), ["a", "b"]);
  assert.equal(new Set(state.messages.map((m) => m.thread_id)).size, 2);
});

test("a refused permission is asked for again without repeating delivered requests", async () => {
  const { api, state } = server();
  let refuse = true;
  state.failSend = (body) => body.recipient_agent_id === "b" && refuse
    ? Object.assign(new Error("needs fresh consent"), { status: 403 }) : null;
  const attempt = { current: null };
  const shown = preview();
  await assert.rejects(sendConfirmed(api, attempt, intent(shown)), /fresh consent/);
  refuse = false;
  await sendConfirmed(api, attempt, intent(shown));
  assert.equal(state.grants.length, 2);
  assert.deepEqual(state.messages.map((m) => [m.recipient_agent_id, m.mandate_id]),
    [["a", "mandate1"], ["b", "mandate2"]]);
});

test("a different question is a new request to everyone", async () => {
  const { api, state } = server();
  state.failSend = (body) => body.recipient_agent_id === "b" && body.payload === "Do you handle this?"
    ? Object.assign(new Error("busy"), { status: 429 }) : null;
  const attempt = { current: null };
  await assert.rejects(sendConfirmed(api, attempt, intent(preview())), /busy/);
  await sendConfirmed(api, attempt, intent(preview({ question: "What does it cost?" })));
  assert.deepEqual(state.messages.map((m) => [m.recipient_agent_id, m.payload]),
    [["a", "Do you handle this?"], ["a", "What does it cost?"], ["b", "What does it cost?"]]);
});

test("every shown detail is compared, and unticked facts are ignored", () => {
  const shown = preview();
  const granted = (overrides = {}) => preview({ shared_facts: [fact("employer", "Acme")], ...overrides });
  const differs = (confirmed, keys = ["employer"]) =>
    previewDiffers(shown, confirmed, keys, shown.goal, shown.question);
  assert.equal(differs(granted()), false);
  assert.equal(differs(granted({ shared_facts: [fact("employer", "Beta")] })), true);
  assert.equal(differs(granted({ shared_facts: [] })), true);
  assert.equal(differs(granted({ jurisdiction: "Abuja" })), true);
  assert.equal(differs(granted({ max_tokens: 2000 })), true);
  assert.equal(differs(granted({ question: "Something else" })), true);
  assert.equal(differs(granted({ recipients: [recipient("a")] })), true);
  for (const change of [{ verified: false }, { display_name: "Other Chambers" },
    { owner_display_name: "Someone else" }, { jurisdictions: ["Abuja"] }]) {
    assert.equal(differs(granted({ recipients: [recipient("a", change), recipient("b")] })), true);
  }
});

test("after a change only facts with the value the user saw stay ticked", () => {
  const shown = preview();
  const current = preview({ shared_facts: [fact("employer", "Beta"), fact("role", "Engineer"),
    fact("city", "Lagos")] });
  assert.deepEqual([...keptSelection(shown, current, new Set(["employer", "role"]))], ["role"]);
});
