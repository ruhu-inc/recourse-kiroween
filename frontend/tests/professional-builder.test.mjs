import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";

const require = createRequire(import.meta.url);
const profile = {id: "profile", display_name: "Practice", verified: true, publication_state: "draft"};
function value(overrides={}) {
  return {id: "draft", profile_id: "profile", revision: 1, state: "draft", values: {},
    candidate: {}, conversation: [{role: "builder", text: "What would you like?"}], values_hash: "a".repeat(64),
    missing: ["purpose"], questions: {purpose: "What would you like?"}, can_edit: true, can_publish: true,
    verified: true, scope: {jurisdictions:["Lagos"], topics:["contracts"]}, config: null, coverage: [], limits: [], ...overrides};
}
async function mount(api, initialProfile=profile) {
  const {AgentConversation} = loadSource("../src/components/ProfessionalBuilder.tsx", id =>
    id === "../lib/api" ? {api} : id === "./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null} : require(id));
  let view;
  await TestRenderer.act(async () => { view = TestRenderer.create(React.createElement(AgentConversation,
    {profile: initialProfile, onChanged: async () => {}})); });
  return view;
}
function button(view, name) {return view.root.findAllByType("button").find(n => n.children.join("") === name);}

test("an answer is a proposal; only explicit confirmation changes the draft", async () => {
  let draft = value(); const sent = [];
  const view = await mount({builder: async () => draft, builderAction: async (_id, body) => {
    sent.push(body);
    draft = body.action === "say" ? value({revision: 2, candidate: {field: "purpose", value: body.text}})
      : value({revision: 3, values: {purpose: "Intake help"}, missing: []});
    return draft;
  }});
  try {
    await TestRenderer.act(async () => view.root.findByType("textarea").props.onChange({target:{value:"Intake help"}}));
    await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
    assert.equal(sent[0].action, "say");
    assert.match(JSON.stringify(view.toJSON()), /Not confirmed/);
    assert.equal(button(view, "Run simulation").props.disabled, true);
    await TestRenderer.act(async () => button(view, "Confirm change").props.onClick());
    assert.equal(sent[1].action, "confirm");
    assert.notEqual(sent[0].operation_id, sent[1].operation_id);
    assert.equal(button(view, "Run simulation").props.disabled, false);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("simulation and publication remain separate and publication binds the tested hash", async () => {
  const sent=[]; const current=value({missing:[], state:"ready_for_approval", config:{id:"c",version:2,hash:"b".repeat(64)}});
  const view=await mount({builder:async()=>current, builderAction:async (_id, body)=>{sent.push(body);return {...current,state:"published"};}});
  try {
    await TestRenderer.act(async () => button(view,"Publish").props.onClick());
    assert.deepEqual(sent,[]);
    await TestRenderer.act(async () => button(view,"Publish tested version").props.onClick());
    assert.equal(sent[0].action,"publish"); assert.equal(sent[0].expected_hash,current.values_hash);
    // Once published there is nothing to publish.
    assert.equal(button(view,"Publish"),undefined);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("configure-only members cannot publish, and uncertain commands reuse their identity", async () => {
  const sent=[]; let fail=true;
  const view=await mount({builder:async()=>value({can_publish:false}),builderAction:async (_id, body)=>{
    sent.push(body);if(fail){fail=false;throw new Error("lost response");} return value({revision:2});
  }});
  try {
    assert.equal(button(view,"Publish"),undefined);
    await TestRenderer.act(async () => view.root.findByType("textarea").props.onChange({target:{value:"Help"}}));
    await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
    await TestRenderer.act(async () => button(view,"Retry pending operation").props.onClick());
    assert.equal(sent.length,2);assert.deepEqual(sent[0],sent[1]);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("an unverified profile can build but cannot publish, and verifies beside Publish", async () => {
  const evidence=[];
  const view=await mount({builder:async()=>value({state:"ready_for_approval",verified:false,missing:[]}),
    submitVerificationEvidence:async(...args)=>{evidence.push(args);return {id:"v",state:"pending"};}},
    {...profile,verified:false,handle:"practice"});
  try {
    // Publish waits beside the steps left; building still works.
    assert.equal(button(view,"Publish").props.disabled,true);
    let text=JSON.stringify(view.toJSON());
    assert.match(text,/Steps to Publish · 1 left/);
    assert.match(text,/Verify your practice/);
    assert.ok(view.root.findAllByType("textarea").length > 0);
    // Verification is a step right here, confirmed in place (manual test B2).
    const form=view.root.findByProps({className:"verify-inline"});
    await TestRenderer.act(async()=>form.findByType("input").props.onChange({target:{value:"NBA/2020/123"}}));
    await TestRenderer.act(async()=>form.props.onSubmit({preventDefault(){}}));
    assert.deepEqual(evidence,[["profile","NBA/2020/123"]]);
    text=JSON.stringify(view.toJSON());
    assert.match(text,/Evidence sent/);
    assert.match(text,/Publish unlocks here as soon as it/);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("a refused publish shows its reason beside Publish, and the steps name the missing reviewer", async () => {
  const current=value({missing:[], state:"ready_for_approval", reviewer_ready:false, config:{id:"c",version:2,hash:"b".repeat(64)}});
  const refused=Object.assign(new Error("assign an active response reviewer in the firm team first"),{status:409,code:"publication_blocked"});
  const view=await mount({builder:async()=>current, builderAction:async()=>{throw refused;}},
    {...profile,handle:"practice",organisation_id:"firm"});
  try {
    let text=JSON.stringify(view.toJSON());
    assert.match(text,/Assign a reviewer/);
    assert.equal(button(view,"Publish").props.disabled,true);
  } finally {await TestRenderer.act(async () => view.unmount());}
  const ready=value({missing:[], state:"ready_for_approval", config:{id:"c",version:2,hash:"b".repeat(64)}});
  const second=await mount({builder:async()=>ready, builderAction:async()=>{throw refused;}},{...profile,handle:"practice"});
  try {
    await TestRenderer.act(async () => button(second,"Publish").props.onClick());
    second.root.findByProps({className:"publish-confirm"});
    // No configuration hash on the confirmation (manual test P2).
    assert.doesNotMatch(JSON.stringify(second.toJSON()), /b{64}/);
    await TestRenderer.act(async () => button(second,"Publish tested version").props.onClick());
    const steps=second.root.findByProps({className:"publish-steps"});
    assert.match(steps.findByProps({role:"alert"}).children.join(""), /reviewer/);
  } finally {await TestRenderer.act(async () => second.unmount());}
});

test("team membership alone does not expose grant controls", async () => {
  const {FirmTeam}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{team:async()=>({members:[]})}}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  let view;
  await TestRenderer.act(async()=>{view=TestRenderer.create(React.createElement(FirmTeam,
    {firm:{id:"org",name:"Firm",permissions:["edit"]},userId:"me",onChanged:async()=>{}}));});
  try {assert.equal(button(view,"Save team permissions"),undefined);}
  finally {await TestRenderer.act(async()=>view.unmount());}
});

test("team manager saves only the explicitly checked permissions and member revision", async () => {
  const saved=[];
  const {FirmTeam}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{
    team:async()=>({members:[{user_id:"colleague",permissions:["edit"],revision:4,active:true}]}),
    setTeamMember:async(...args)=>saved.push(args),
  }}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  let view;
  await TestRenderer.act(async()=>{view=TestRenderer.create(React.createElement(FirmTeam,
    {firm:{id:"org",name:"Firm",permissions:["manage_team"]},userId:"me",onChanged:async()=>{}}));});
  try {
    await TestRenderer.act(async()=>button(view,"Edit permissions").props.onClick());
    const labels=view.root.findAllByType("label");
    const publisher=labels.find(n=>n.children.includes("Publish policy")).findByType("input");
    await TestRenderer.act(async()=>publisher.props.onChange({target:{checked:true}}));
    await TestRenderer.act(async()=>view.root.findByType("form").props.onSubmit({preventDefault(){}}));
    assert.deepEqual(saved,[["org",{user_id:"colleague",permissions:["edit","publish"],active:true,revision:4}]]);
  } finally {await TestRenderer.act(async()=>view.unmount());}
});

test("a manager without configuration permissions can still open their firm team", async () => {
  const {ProfessionalBuilder}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{
    myProfiles:async()=>[], firms:async()=>({user_id:"me",firms:[{id:"firm",name:"Example Firm",permissions:["manage_team"]}]}),
    team:async()=>({members:[]}),
  }}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  let view;
  await TestRenderer.act(async()=>{view=TestRenderer.create(React.createElement(ProfessionalBuilder));});
  try {assert.ok(button(view,"Send Invite")); assert.match(JSON.stringify(view.toJSON()),/Example Firm/);}
  finally {await TestRenderer.act(async()=>view.unmount());}
});

test("after an uncertain outcome no other button can resend the stored action", async () => {
  const sent=[]; let lose=true;
  const current=value({missing:[], state:"ready_for_approval", config:{id:"c",version:2,hash:"b".repeat(64)}});
  const view=await mount({builder:async()=>current, builderAction:async (_id, body)=>{
    sent.push(body); if(lose){lose=false;throw new TypeError("network");} return {...current,revision:2};
  }});
  try {
    await TestRenderer.act(async () => button(view,"Publish").props.onClick());
    await TestRenderer.act(async () => button(view,"Publish tested version").props.onClick());
    assert.deepEqual(sent.map(body => body.action), ["publish"]);
    // A different action must not go out as the stored publish, or at all.
    await TestRenderer.act(async () => button(view,"Run simulation").props.onClick());
    assert.deepEqual(sent.map(body => body.action), ["publish"]);
    assert.match(view.root.findByProps({role:"alert"}).children.join(""), /Retry it or reload/);
    // Reloading drops the stored action; the next click is the action chosen.
    await TestRenderer.act(async () => button(view,"Reload saved draft").props.onClick());
    await TestRenderer.act(async () => button(view,"Run simulation").props.onClick());
    assert.deepEqual(sent.map(body => body.action), ["publish","simulate"]);
    assert.notEqual(sent[0].operation_id, sent[1].operation_id);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("Build and Test switch views; the test check says where a message would go and sends nothing", async () => {
  const sent=[];
  const current=value({missing:[], state:"ready_for_approval", config:{id:"c",version:3,hash:"b".repeat(64)},
    values:{service_mode:"automatic", review_mode:"human_review", escalation:"eviction, court date"},
    coverage:[{name:"Eviction keyword escalates", expected:"human_review", observed:"human_review", ok:true, failed_checks:[]}]});
  const view=await mount({builder:async()=>current, builderAction:async (_id, body)=>{sent.push(body);return current;}});
  try {
    assert.equal(button(view,"Build").props["aria-pressed"],true);
    await TestRenderer.act(async () => button(view,"Test").props.onClick());
    assert.match(JSON.stringify(view.toJSON()), /Test mode · nothing is sent to clients/);
    assert.match(JSON.stringify(view.toJSON()), /Eviction keyword escalates/);
    const box=view.root.findByType("textarea");
    await TestRenderer.act(async () => box.props.onChange({target:{value:"They gave me a Court   Date for next week"}}));
    await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
    let text=JSON.stringify(view.toJSON());
    assert.match(text, /Held for a lawyer/);
    assert.match(text, /court date/);
    await TestRenderer.act(async () => box.props.onChange({target:{value:"Do you offer a free first call?"}}));
    await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
    text=JSON.stringify(view.toJSON());
    assert.match(text, /No review words/);
    assert.match(text, /answers it automatically/);
    // Without the confirmed services to answer from, the outline stands in for the reply (B3).
    assert.match(text, /would draw on/i);
    assert.match(text, /Answer the remaining questions in Build/);
    assert.deepEqual(sent, []);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

const readyValues={services:"First consultation: 25,000 naira", intake:"What happened?", availability:"Weekdays",
  service_mode:"automatic", review_mode:"human_review", escalation:"court"};
async function tryInTest(view, message="How much is a first consultation?") {
  await TestRenderer.act(async () => button(view,"Test").props.onClick());
  await TestRenderer.act(async () => view.root.findByType("textarea").props.onChange({target:{value:message}}));
  await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
}

test("Test writes a real test reply under the approved limit and shows where it would go (B3)", async () => {
  const started=[];
  const current=value({missing:[], values:readyValues});
  const view=await mount({builder:async()=>current, builderAction:async()=>current,
    startBuilderTest:async (_id, body)=>{started.push(body);return {generation_id:"g1",job_id:"j1",state:"queued"};},
    builderTest:async()=>({generation_id:"g1",job_id:"j1",state:"done",task_state:"succeeded",question:"How much is a first consultation?",
      request_type:"service_query",reason:null,result:{reply:"A first consultation costs 30,000 naira.",decision:"review",
        checks:["The reply states a fee that isn't one of the fees you confirmed."],autonomous_release_enabled:false}})});
  try {
    await tryInTest(view);
    assert.equal(started.length, 1);
    assert.equal(started[0].question, "How much is a first consultation?");
    assert.equal(started[0].request_type, "service_query");
    assert.equal(started[0].max_cost_usd_nanos, 50000000);
    assert.equal(started[0].expected_revision, 1);
    const text=JSON.stringify(view.toJSON());
    assert.match(text, /A first consultation costs 30,000 naira/);
    assert.match(text, /Would go to a lawyer's review before anything is sent/);
    assert.match(text, /isn't one of the fees you confirmed/);
    assert.match(text, /nothing was sent/);
    assert.doesNotMatch(text, /would draw on/i);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("a test reply being written can be cancelled; a failed one falls back to the outline", async () => {
  let state="running"; const cancelled=[];
  const status=()=>({generation_id:"g1",job_id:"j1",state,task_state:state,question:"Hello",request_type:"service_query",
    reason:state==="failed" ? "The test reply couldn't be written. Try again in a moment." : null,result:null});
  const current=value({missing:[], values:readyValues});
  const view=await mount({builder:async()=>current, builderAction:async()=>current,
    startBuilderTest:async()=>({generation_id:"g1",job_id:"j1",state:"queued"}),
    builderTest:async()=>status(), cancelBuilderTest:async(_id,id)=>{cancelled.push(id);state="cancelled";return {state};}});
  try {
    await tryInTest(view, "Hello");
    assert.match(JSON.stringify(view.toJSON()), /Writing a test reply…/);
    await TestRenderer.act(async () => button(view,"Cancel").props.onClick());
    assert.deepEqual(cancelled, ["g1"]);
    let text=JSON.stringify(view.toJSON());
    assert.match(text, /Test cancelled/);
    assert.doesNotMatch(text, /Writing a test reply/);
    state="failed";
    await TestRenderer.act(async () => view.root.findAllByType("form")[0].props.onSubmit({preventDefault(){}}));
    text=JSON.stringify(view.toJSON());
    assert.match(text, /couldn't be written/);
    assert.match(text, /would draw on/i);
  } finally {await TestRenderer.act(async () => view.unmount());}
});

test("Publish says why it is waiting", async () => {
  const {publishBlocker}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{}}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  const ready=value({missing:[], state:"ready_for_approval"});
  assert.equal(publishBlocker(ready,{handle:"h"},false), null);
  assert.equal(publishBlocker({...ready,verified:false},{handle:"h"},false), "Waiting for account verification");
  assert.equal(publishBlocker({...ready,state:"draft"},{handle:"h"},false), "Run a simulation first");
  assert.equal(publishBlocker(ready,{handle:null},false), "Choose a handle first");
  assert.equal(publishBlocker({...ready,missing:["purpose"]},{handle:"h"},false), "Still needed: Purpose");
  assert.equal(publishBlocker({...ready,reviewer_ready:false},{handle:"h"},false), "Give someone the Reviewer or Admin role in Team");
});

test("simulation results read in plain words", () => {
  const {describeCase}=loadSource("../src/lib/builderWords.ts");
  const line=describeCase({name:"service mode: action mode", expected:"human_required", observed:"automatic", ok:false});
  assert.equal(line.title, "Service enquiries: follows the setting you chose");
  assert.equal(line.detail, "Expected a lawyer reviews it first; got answered automatically.");
  assert.doesNotMatch(JSON.stringify(describeCase({name:"review_request:held_for_review", expected:"route_to_review",
    observed:"route_to_review", ok:true})), /_/);
});

test("the draft reply outline uses only confirmed services, intake and availability", () => {
  const {draftReplyOutline, routeTestMessage}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{}}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  const values={services:"First consultation: 25,000 naira", intake:'["Your name","What happened?"]', availability:"Weekdays 9 to 5", escalation:"court"};
  const outline=draftReplyOutline(values, routeTestMessage(values, "How much is a consultation?"));
  assert.deepEqual(outline, {held:false, services:["First consultation: 25,000 naira"], intake:["Your name","What happened?"], availability:"Weekdays 9 to 5"});
  assert.equal(draftReplyOutline(values, routeTestMessage(values, "I have a court date")).held, true);
});

test("a colleague is invited by email with a role; anything else reads as Custom", async () => {
  const invited=[];
  const {FirmTeam, roleOf}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{
    team:async()=>({members:[{user_id:"u2",display_name:"Daniel Hale",permissions:["review"],revision:1,active:true}]}),
    firmInvitations:async()=>({email_enabled:false, invitations:invited.length ? [{id:"i1",email:"kim@example.law",
      permissions:["edit"],role:"Builder",state:"pending",created_at:null,expires_at:"2026-12-08T00:00:00Z",expired:false,
      sent_at:null,send_count:0,email_status:"email_not_configured",link:"https://app.example/?invite=i1",revision:1}] : []}),
    inviteColleague:async(...args)=>{invited.push(args); return {id:"i1",email:"kim@example.law",email_status:"email_not_configured"};},
  }}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  assert.equal(roleOf(["review"]), "reviewer");
  assert.equal(roleOf(["publish","edit","review","connect","manage_budget","manage_team"]), "admin");
  // Admin clears conflict checks; Reviewer only reviews. Members saved while
  // Reviewer briefly included it still read as Reviewer.
  assert.equal(roleOf(["publish","edit","review","conflict_screen","connect","manage_budget","manage_team"]), "admin");
  assert.equal(roleOf(["review","conflict_screen"]), "reviewer");
  const {TEAM_ROLES}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{}}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  assert.deepEqual([...TEAM_ROLES.find(r=>r.id==="reviewer").permissions],["review"]);
  assert.ok(TEAM_ROLES.find(r=>r.id==="admin").permissions.includes("conflict_screen"));
  assert.equal(roleOf(["edit","publish"]), "custom");
  assert.equal(roleOf([]), "none");
  let view;
  await TestRenderer.act(async()=>{view=TestRenderer.create(React.createElement(FirmTeam,
    {firm:{id:"org",name:"Firm",permissions:["manage_team"]},userId:"me",onChanged:async()=>{}}));});
  try {
    let text=JSON.stringify(view.toJSON());
    assert.match(text,/Daniel Hale/); assert.match(text,/Reviewer/); assert.doesNotMatch(text,/u2/);
    assert.equal(button(view,"Send Invite").props.disabled,true);
    await TestRenderer.act(async()=>view.root.findByProps({type:"email"}).props.onChange({target:{value:" kim@example.law "}}));
    const builderRole=view.root.findAll(n=>n.type==="input"&&n.props.type==="radio")[1];
    await TestRenderer.act(async()=>builderRole.props.onChange());
    await TestRenderer.act(async()=>view.root.findByType("form").props.onSubmit({preventDefault(){}}));
    assert.deepEqual(invited,[["org",{email:"kim@example.law",permissions:["edit"]}]]);
    text=JSON.stringify(view.toJSON());
    // Without email set up, the manager is told to copy the link, and the pending list shows it.
    assert.match(text,/kim@example.law is invited/);
    assert.match(text,/Copy link/); assert.match(text,/Revoke/); assert.match(text,/Pending/);
  } finally {await TestRenderer.act(async()=>view.unmount());}
});

test("invitations say when they went out", async () => {
  const {sentAgo}=loadSource("../src/components/ProfessionalBuilder.tsx",id=>id==="../lib/api" ? {api:{}}:id==="./FreeformBuilder" ? {FreeformBuilder:()=>null,WorkflowSummary:()=>null}:require(id));
  const now=new Date(2026,10,24,12);
  assert.equal(sentAgo(new Date(2026,10,24,9).toISOString(),now),"sent today");
  assert.equal(sentAgo(new Date(2026,10,23,9).toISOString(),now),"sent yesterday");
  assert.equal(sentAgo(new Date(2026,10,21,9).toISOString(),now),"sent 3 days ago");
  assert.equal(sentAgo(null,now),null);
});
