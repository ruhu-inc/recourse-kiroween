import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const profile = {id: "profile", display_name: "Practice", verified: true, publication_state: "draft", handle: "practice"};
function value(overrides={}) {
  return {id: "draft", profile_id: "profile", revision: 1, state: "draft", values: {},
    candidate: {}, conversation: [], values_hash: "a".repeat(64),
    missing: [], questions: {purpose: "What would you like?"}, can_edit: true, can_publish: true,
    verified: true, scope: {jurisdictions:["Lagos"], topics:["contracts"]}, config: null, coverage: [], limits: [], ...overrides};
}
const builderModule = (api) => loadSource("../src/components/ProfessionalBuilder.tsx", id =>
  id === "../lib/api" ? {api} : id === "./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null} : require(id));
async function mount(api, initialProfile=profile) {
  const {AgentConversation} = builderModule(api);
  let view;
  await TestRenderer.act(async () => { view = TestRenderer.create(React.createElement(AgentConversation,
    {profile: initialProfile, onChanged: async () => {}})); });
  return view;
}
const text = (view) => JSON.stringify(view.toJSON());
function button(view, name) {return view.root.findAllByType("button").find(n => n.children.join("") === name);}

test("typed fees are checked and become structured fees", () => {
  const {feesFromRows, formatFees, parseFees} = loadSource("../src/components/FirmFees.tsx");
  assert.deepEqual(feesFromRows([{amount:"25,000", currency:"ngn", label:" First consultation "},
    {amount:"", currency:"NGN", label:""}]), {fees:[{amount:"25000", currency:"NGN", label:"First consultation"}]});
  assert.deepEqual(feesFromRows([{amount:"50000.5", currency:"", label:""}]), {fees:[{amount:"50000.5", currency:"NGN"}]});
  assert.match(feesFromRows([{amount:"25k", currency:"NGN", label:""}]).problem, /number/);
  assert.match(feesFromRows([{amount:"100", currency:"naira", label:""}]).problem, /three-letter/);
  assert.match(feesFromRows(Array.from({length:6}, () => ({amount:"1", currency:"NGN", label:""}))).problem, /at most 5/);
  assert.equal(formatFees("[]"), null);
  assert.equal(formatFees("not json"), null);
  const shown = formatFees('[{"amount":"25000","currency":"NGN","label":"First consultation"}]');
  assert.match(shown, /^First consultation · /); assert.match(shown, /25,000/);
  assert.deepEqual(parseFees('[{"amount":"1","currency":"USD"},{"oops":1}]'), [{amount:"1", currency:"USD"}]);
});

test("fees are proposed from the live draft and confirmed like any other change", async () => {
  let draft = value(); const sent = [];
  const view = await mount({builder: async () => draft, builderAction: async (_id, body) => {
    sent.push(body);
    draft = value({revision: 2, candidate: {field: "fees", before: null,
      value: '[{"amount":"25000","currency":"NGN","label":"First consultation"}]'}});
    return draft;
  }});
  try {
    assert.match(text(view), /None set/);
    await TestRenderer.act(async () => button(view, "Add Fees").props.onClick());
    const form = view.root.findByProps({className: "fees-editor"});
    const inputs = form.findAllByType("input");
    await TestRenderer.act(async () => inputs[0].props.onChange({target: {value: "First consultation"}}));
    await TestRenderer.act(async () => inputs[1].props.onChange({target: {value: "25,000"}}));
    await TestRenderer.act(async () => form.props.onSubmit({preventDefault(){}}));
    assert.equal(sent.length, 1);
    assert.equal(sent[0].action, "say"); assert.equal(sent[0].field, "fees");
    assert.deepEqual(sent[0].fees, [{amount: "25000", currency: "NGN", label: "First consultation"}]);
    // The proposal reads in plain words, never as stored JSON.
    const shown = text(view);
    assert.match(shown, /Proposed change · /); assert.match(shown, /First consultation · /);
    assert.doesNotMatch(shown, /"amount"/);
    assert.ok(button(view, "Confirm change"));
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("verification says reviews take up to 2 working days and that a notice follows", async () => {
  const view = await mount({builder: async () => value({state: "ready_for_approval", verified: false}),
    submitVerificationEvidence: async () => ({id: "v", state: "pending"})}, {...profile, verified: false});
  try {
    assert.match(text(view), /Reviews take up to 2 working days/);
    const form = view.root.findByProps({className: "verify-inline"});
    await TestRenderer.act(async () => form.findByType("input").props.onChange({target: {value: "NBA/2020/123"}}));
    await TestRenderer.act(async () => form.props.onSubmit({preventDefault(){}}));
    assert.match(text(view), /within 2 working days/);
    assert.match(text(view), /get a notification when it/);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("a saved prepare_only choice reads as review, and no list offers it as its own choice", () => {
  const {routeTestMessage} = builderModule({});
  const route = routeTestMessage({service_mode: "prepare_only", review_mode: "human_required"}, "How much?");
  assert.equal(route.service, "a lawyer reviews the reply before it is sent");
  assert.equal(route.caseSpecific, "a lawyer reviews the reply before it is sent");
  const {describeCase} = loadSource("../src/lib/builderWords.ts");
  assert.equal(describeCase({name: "service_query:positive", expected: "prepare_only", observed: "automatic", ok: false}).detail,
    "Expected a lawyer reviews it first; got answered automatically.");
});

test("a verification decision notice is labelled and opens the practice's Agents page", () => {
  const {projectNotification, resolveNavigationTarget} = loadSource("../../packages/core/src/notifications.ts");
  const notice = projectNotification({id: "n1", type: "verification_decided", object_type: "verification", object_id: "v1",
    status_code: "verification_approved", created_at: "2026-12-03T10:00:00Z", read_at: null, deduplication_key: "k"});
  assert.equal(notice.typeLabel, "Practice verification");
  assert.equal(notice.statusText, "Your practice is verified");
  assert.deepEqual(resolveNavigationTarget(notice), {kind: "practice", tab: "agent"});
});
