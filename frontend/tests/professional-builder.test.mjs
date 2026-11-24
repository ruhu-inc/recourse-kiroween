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

test("an unverified profile can build but cannot publish", async () => {
  const view=await mount({builder:async()=>value({state:"ready_for_approval",verified:false,missing:[]})}, {...profile,verified:false});
  try {
    // Publish waits beside its reason; building still works.
    assert.equal(button(view,"Publish").props.disabled,true);
    assert.match(JSON.stringify(view.toJSON()),/Waiting for account verification/);
    assert.ok(view.root.findAllByType("textarea").length > 0);
  } finally {await TestRenderer.act(async () => view.unmount());}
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
    assert.deepEqual(sent, []);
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
