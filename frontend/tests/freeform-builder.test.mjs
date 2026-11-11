import assert from "node:assert/strict";
import { createRequire } from "node:module";
import test from "node:test";
import React from "react";
import TestRenderer from "react-test-renderer";
import { loadSource } from "./load-source.mjs";
const require=createRequire(import.meta.url);
const draft={revision:1,state:"draft",can_edit:true,values:{},candidate:{},coverage:[],requirements:[]};
const button=(v,name)=>v.root.findAllByType("button").find(n=>n.children.join("")===name);
// The message box's send button is an icon with an accessible name.
const send=v=>v.root.findAllByType("button").find(n=>n.props["aria-label"]==="Send");
async function mount(api, extra={}) {
 const {FreeformBuilder}=loadSource("../src/components/FreeformBuilder.tsx",id=>id==="../lib/api"?{api}:require(id));
 const events={drafts:[],errors:[],confirmed:0,withdrawn:[]};let view;
 await TestRenderer.act(async()=>{view=TestRenderer.create(React.createElement(FreeformBuilder,{
  profileId:"p",draft,onDraft:v=>events.drafts.push(v),onError:e=>events.errors.push(e),onBusy:()=>{},onGuidedChange:()=>{},
  confirm:()=>events.confirmed++,discard:()=>{},withdraw:id=>events.withdrawn.push(id),...extra}));});
 return {view,events};
}
async function describe(view){
 await TestRenderer.act(async()=>view.root.findByType("textarea").props.onChange({target:{value:"Prepare intake"}}));
 assert.equal(send(view).props.disabled,true);
 await TestRenderer.act(async()=>view.root.findByProps({type:"checkbox"}).props.onChange({target:{checked:true}}));
}
test("generation needs explicit budget consent and never confirms itself",async()=>{
 const calls=[];const {view,events}=await mount({generateBuilder:async(...args)=>{calls.push(args);return {generation_id:"g",job_id:"j",state:"queued"};}});
 try{await describe(view);await TestRenderer.act(async()=>view.root.findByType("form").props.onSubmit({preventDefault(){}}));
 assert.equal(calls.length,1);assert.equal(calls[0][1].max_cost_usd_nanos,50000000);assert.equal(calls[0][1].max_tokens,30000);
 assert.equal(events.confirmed,0);assert.equal(events.drafts[0].generation.generation_id,"g");}
 finally{await TestRenderer.act(async()=>view.unmount());}
});
test("uncertain generation retries the identical operation and allowance",async()=>{
 const calls=[];const {view}=await mount({generateBuilder:async(_id,body)=>{calls.push(body);if(calls.length===1)throw new Error("lost response");return {generation_id:"g",job_id:"j",state:"queued"};}});
 try{await describe(view);await TestRenderer.act(async()=>view.root.findByType("form").props.onSubmit({preventDefault(){}}));
 await TestRenderer.act(async()=>button(view,"Retry the same generation request").props.onClick());assert.equal(calls.length,2);assert.deepEqual(calls[0],calls[1]);}
 finally{await TestRenderer.act(async()=>view.unmount());}
});
test("unsupported AI interpretation remains visible and unapplied until confirmation",async()=>{
 const proposal={message:"Review this change",config:{purpose:"Intake help"},policy:{},requirements:[{meaning:"Book appointments",source_quote:"book appointments",target:"unsupported",unsupported_reason:"Calendar unavailable"}]};
 const {view,events}=await mount({}, {draft:{...draft,candidate:{proposal}}});
 try{assert.match(JSON.stringify(view.toJSON()),/not applied/);assert.match(JSON.stringify(view.toJSON()),/Calendar unavailable/);assert.equal(events.confirmed,0);
 await TestRenderer.act(async()=>button(view,"Confirm proposed workflow").props.onClick());assert.equal(events.confirmed,1);}
 finally{await TestRenderer.act(async()=>view.unmount());}
});
test("read-only members cannot generate or withdraw requirements",async()=>{
 const {view}=await mount({}, {draft:{...draft,can_edit:false,requirements:[{id:"r",meaning:"Keep private",source_quote:"private",disposition:"mapped",confirmed_revision:2}]}});
 try{assert.equal(view.root.findAllByType("textarea").length,0);assert.equal(button(view,"Withdraw this requirement"),undefined);}
 finally{await TestRenderer.act(async()=>view.unmount());}
});
test("terminal generation reloads once without auto-confirming",async()=>{
 let reads=0;const {view,events}=await mount({builderGeneration:async()=>({state:"done"}),builder:async()=>{reads++;return draft;}},{draft:{...draft,generation:{generation_id:"g"}}});
 try{assert.equal(reads,1);assert.equal(events.drafts.length,1);assert.equal(events.confirmed,0);}
 finally{await TestRenderer.act(async()=>view.unmount());}
});
