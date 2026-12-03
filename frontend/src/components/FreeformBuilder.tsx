import { titleCase } from "../lib/titleCase";
import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { api, type BuilderView } from "../lib/api";
import { Composer, ComposerChip } from "./Composer";
import { DISPOSITION_WORDS, describeCase } from "../lib/builderWords";

interface Rule {
  id: string; action: string; mode: string; request_types: string[]; allowed_tools: string[];
  recipient_scope: string; recipient_agent_ids: string[]; permitted_fact_keys: string[];
  excluded_fact_keys: string[]; required_fact_keys: string[]; client_authority_required: boolean;
}
interface Resources {messages: number; model_calls: number; tokens: number; tool_calls: number; cost_usd_nanos: number}
interface Policy {
  rules?: Rule[]; effective_at?: string; expires_at?: string; review_at?: string;
  review?: {primary_user_id: string | null; backup_user_id: string | null; deadline_seconds: number};
  limits?: {max_active_tasks: number; per_task: Resources; aggregate: Resources; lifetime_seconds: number;
    max_hop_depth: number; max_retries: number; followup_delays_seconds: number[];
    quiet_hours: {timezone: string; start: string; end: string} | null};
  followup_template?: string; retention_policy_reference?: string;
}
interface Workflow {name: string; accepted_goals: string[]; completion_criteria: string[];
  entry_step: string; steps: Array<{id: string; rule_id: string; next_steps: string[]; completion: boolean}>}
export interface AdvancedWorkflow {policy?: Policy; workflow?: Workflow}
interface Proposal {message: string; clarification?: string; config: Record<string, string | null>;
  policy: Policy; workflow?: Workflow; requirements: Array<{meaning: string; source_quote: string; target: string;
    unsupported_reason?: string}>}

// "prepare_only" is only ever a saved value now: it reads as review.
const modeLabels: Record<string,string> = {automatic:"Automatic within policy", prepare_only:"Exact human review required",
  human_required:"Exact human review required", prohibited:"Prohibited"};
const actionLabels: Record<string,string> = {send_service_information:"Answer approved service enquiries",
  ask_intake:"Prepare intake questions", prepare_consultation:"Prepare consultation information",
  send_individual_strategy:"Prepare a case-specific response", accept_consultation_request:"Decide a consultation request",
  accept_representation:"Accept representation", sign_document:"Sign documents", file_document:"File documents",
  pay:"Make payments", settle:"Settle", clear_conflict:"Clear conflicts"};
const requestLabels: Record<string,string> = {service_query:"Service enquiries",capability_query:"Capability questions",
  research_request:"Research requests",review_request:"Case-specific review",clarification_request:"Clarifications",
  proposal:"Consultation proposals"};
const fieldLabels: Record<string,string> = {purpose:"Purpose",services:"Approved services",intake:"Intake questions",
  availability:"Availability",service_mode:"Service enquiries",review_mode:"Case-specific requests",escalation:"Review keywords"};
const dollars = (n:number) => new Intl.NumberFormat("en", {style:"currency",currency:"USD",maximumFractionDigits:6}).format(n / 1e9);

export function WorkflowSummary({value}: {value: AdvancedWorkflow}) {
  const policy = value.policy ?? {};
  return <div className="workflow-summary">
    {value.workflow && <section><h4>{value.workflow.name}</h4>
      <p>{value.workflow.accepted_goals.join("; ")}</p>
      <ol>{value.workflow.steps.map(step => <li key={step.id}>
        {actionLabels[policy.rules?.find(rule => rule.id === step.rule_id)?.action ?? ""] ?? step.id.replaceAll("_"," ")}
        {step.completion ? " → Finish" : ` → ${step.next_steps.map(id=>id.replaceAll("_"," ")).join(" / ")}`}
      </li>)}</ol><p className="small">Completion: {value.workflow.completion_criteria.join("; ")}</p>
    </section>}
    {policy.rules?.map(rule => <section className="workflow-rule" key={rule.id}>
      <strong>{actionLabels[rule.action] ?? rule.action.replaceAll("_"," ")}</strong>
      <p>Applies to: {rule.request_types.map(kind=>requestLabels[kind]??kind.replaceAll("_"," ")).join(", ")}</p>
      <p>{modeLabels[rule.mode] ?? rule.mode}</p>
      <p className="small">Recipients: {rule.recipient_scope === "named_agents" ? rule.recipient_agent_ids.join(", ") : "Current authorised participant"}.
        Permitted fact fields: {rule.permitted_fact_keys.join(", ") || "None"}.
        Excluded fields: {rule.excluded_fact_keys.join(", ") || "None"}.
        Required facts: {rule.required_fact_keys.join(", ") || "None"}.</p>
      <p className="small">{rule.client_authority_required ? "The person's current permission is required." : "Public information only; the person's permissions still govern the conversation."}</p>
    </section>)}
    {policy.review && <section><strong>Assigned review</strong>
      <p>Primary: {policy.review.primary_user_id ?? "Not selected"}<br />Backup: {policy.review.backup_user_id ?? "None"}<br />
        Deadline: {policy.review.deadline_seconds} seconds. A timeout never approves a response.</p>
    </section>}
    {policy.limits && <section><strong>Operational limits</strong>
      <p>{policy.limits.max_active_tasks} active tasks · Lifetime {policy.limits.lifetime_seconds} seconds · {policy.limits.max_retries} retries · Delegation depth {policy.limits.max_hop_depth}</p>
      <dl>{[["Per task", policy.limits.per_task], ["Per UTC day", policy.limits.aggregate]].map(([label, raw]) => {
        const resource = raw as Resources;
        return <div key={String(label)}><dt>{String(label)}</dt><dd>{resource.messages} messages · {resource.model_calls} model calls · {resource.tokens.toLocaleString()} tokens · {resource.tool_calls} tool operations · {dollars(resource.cost_usd_nanos)}</dd></div>;
      })}</dl>
      <p>Follow-ups after {policy.limits.followup_delays_seconds.length ? policy.limits.followup_delays_seconds.join(", ") + " seconds, using the fixed enquiry template" : "none"}.</p>
      {policy.limits.quiet_hours && <p>Quiet hours: {policy.limits.quiet_hours.start}–{policy.limits.quiet_hours.end} ({policy.limits.quiet_hours.timezone})</p>}
    </section>}
    {(policy.effective_at || policy.expires_at || policy.review_at) && <section><strong>Policy dates</strong>
      <p>Effective: {policy.effective_at ?? "Not set"}<br />Review due: {policy.review_at ?? "Not set"}<br />Expires: {policy.expires_at ?? "Not set"}</p>
    </section>}
    <p className="muted small">Unlisted actions are denied. Signing, filing, payments, representation and new tools cannot be enabled here. Platform coverage and the permissions people give remain authoritative.</p>
  </div>;
}

export function FreeformBuilder({profileId,draft,parentBusy=false,onDraft,onError,onBusy,onGuidedChange,confirm,discard,withdraw,keep}: {
  profileId:string; draft:BuilderView; parentBusy?:boolean; onDraft:(value:BuilderView)=>void; onError:(message:string)=>void;
  onBusy:(busy:boolean)=>void; onGuidedChange:(value:boolean)=>void; confirm:()=>void; discard:()=>void; withdraw:(id:string)=>void;
  keep?:(id:string)=>void;
}) {
  const [text,setText] = useState("");
  // The default limit is small and within the platform's caps, so it starts
  // approved and Enter sends as in the main chat (manual test B5). Changing a
  // limit asks again.
  const [approved,setApproved] = useState(true);
  const [cost,setCost] = useState("0.05");
  const [tokens,setTokens] = useState("30000");
  const [calls,setCalls] = useState("3");
  const [busy,setBusy] = useState(false);
  const [pending,setPending] = useState(false);
  // What the person just sent, shown at once until the builder's reply arrives (C1).
  const [sent,setSent] = useState("");
  const [guided,setGuided] = useState(false);
  const [limitsOpen,setLimitsOpen] = useState(false);
  const request = useRef<Parameters<typeof api.generateBuilder>[1] | null>(null);
  const live = useRef(true);
  const callbacks = useRef({onDraft,onError,onBusy});
  callbacks.current = {onDraft,onError,onBusy};
  const generationId = draft.generation?.generation_id;
  const proposal = draft.candidate.proposal as Proposal | undefined;
  const hasCandidate = Boolean(draft.candidate.field || proposal);
  useEffect(()=>{live.current=true;return()=>{live.current=false;callbacks.current.onBusy(false);};},[]);
  useEffect(()=>{
    if (!generationId) return;
    let stopped=false; let timer:ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const status=await api.builderGeneration(profileId,generationId!);
        if(stopped || !live.current) return;
        if(["done","failed","cancelled"].includes(status.state)) {
          request.current=null; setPending(false);
          try {
            const updated=await api.builder(profileId);
            if(stopped || !live.current) return;
            callbacks.current.onDraft(updated);
            if(status.reason) callbacks.current.onError(status.reason);
          } catch(e) {if(!stopped && live.current) callbacks.current.onError(friendlyError(e));}
        } else timer=setTimeout(poll,1200);
      } catch(e) {if(!stopped && live.current) {
        callbacks.current.onError(friendlyError(e));
        const status=typeof e==="object" && e && "status" in e ? Number(e.status) : 0;
        if(![401,403,404].includes(status)) timer=setTimeout(poll,3000);
      }}
    }
    void poll();
    return()=>{stopped=true;if(timer)clearTimeout(timer);};
  },[generationId,profileId]);
  // Consent to the spending limit is given once and holds for the messages that
  // follow in this session; changing any limit withdraws it.
  async function generate() {
    if(busy || parentBusy || generationId) return;
    if(!request.current && (!approved || !text.trim())) return;
    const command=request.current ?? {expected_revision:draft.revision,operation_id:crypto.randomUUID(),
      message:text,max_tokens:Number(tokens),max_model_calls:Number(calls),
      max_cost_usd_nanos:Math.round(Number(cost)*1e9)};
    request.current=command;setPending(true);setBusy(true);onBusy(true);onError("");setSent(command.message);
    try {
      const queued=await api.generateBuilder(profileId,command);
      if(!live.current) return;
      setText("");
      callbacks.current.onDraft({...draft,generation:{generation_id:queued.generation_id,job_id:queued.job_id,state:queued.state}});
    } catch(e) {
      if(!live.current) return;
      onError(friendlyError(e));
      if(typeof e==="object" && e && "status" in e) {request.current=null;setPending(false);setSent("");}
    } finally {if(live.current){setBusy(false);onBusy(false);}}
  }
  const locked=busy || parentBusy || !!generationId || hasCandidate || draft.state==="published" || !draft.can_edit;
  const validBudget=Number.isFinite(Number(cost)) && Number(cost)>0;
  return <div className="freeform-builder">
    {proposal && <div className="builder-proposal" aria-label="AI workflow proposal">
      {/* The builder's message is already in the conversation above; it isn't repeated here. */}
      <h3>{titleCase("Proposed changes")} · not applied yet</h3>
      {Object.entries(proposal.config).filter(([,value])=>value!==null).length > 0 && <dl className="before-after">
        {Object.entries(proposal.config).filter(([,value])=>value!==null).map(([key,value])=><div key={key}>
          <dt>{titleCase(fieldLabels[key]??key)}</dt><dd><span className="muted">Now: {draft.values[key]??"Not set"}</span><br />Proposed: {modeLabels[value!]??value}</dd>
        </div>)}
      </dl>}
      <WorkflowSummary value={{policy:proposal.policy,workflow:proposal.workflow}} />
      <h4>What I understood</h4>
      <ul>{proposal.requirements.map((item,i)=><li key={i}>{item.meaning}<blockquote>{item.source_quote}</blockquote>
        {item.target==="unsupported" && <p className="error">Unavailable: {item.unsupported_reason??"This behaviour has no supported component."}</p>}</li>)}</ul>
      {proposal.clarification && <p><strong>Still to clarify:</strong> {proposal.clarification}</p>}
      {draft.can_edit && <div className="builder-actions"><button className="primary" disabled={busy || parentBusy} onClick={confirm}>Confirm proposed workflow</button>
        <button className="secondary" disabled={busy || parentBusy} onClick={discard}>Discard proposed workflow</button></div>}
    </div>}
    {sent && (busy || generationId) && <div className="msg-row msg-row-end builder-sent">
      <div className="msg msg-user">{sent}</div>
      <span className="muted small">Sent · waiting for the builder</span>
    </div>}
    {generationId && <div className="builder-generating" role="status">
      <span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>
      <span>Preparing your proposal… You can leave and come back.</span>
      <button className="link-btn" disabled={busy || parentBusy} onClick={async()=>{
        setBusy(true);onBusy(true);
        try {await api.cancelBuilderGeneration(profileId,generationId);
          const latest=await api.builder(profileId); if(live.current){request.current=null;setPending(false);onDraft(latest);}}
        catch(e){if(live.current)onError(friendlyError(e));}
        finally{if(live.current){setBusy(false);onBusy(false);}}
      }}>Cancel proposal generation</button>
    </div>}
    {pending && !generationId && busy && <p role="status" className="muted small">Sending…</p>}
    {pending && !generationId && !busy && <button className="secondary" onClick={()=>void generate()}>Retry the same generation request</button>}
    {draft.can_edit && draft.state!=="published" && <form className="builder-composer" onSubmit={e=>{e.preventDefault();void generate();}}>
      <Composer
        value={text}
        onChange={setText}
        onSend={()=>void generate()}
        disabled={locked || pending}
        sendDisabled={!approved || !validBudget}
        maxLength={8000}
        label="Describe or revise your workflow"
        placeholder={hasCandidate ? "Confirm or discard the proposal above first" : "e.g. Answer questions about our fees and services. Anything about a specific case comes to me first. Never book appointments."}
        hint={approved ? "Each message becomes a proposal you confirm. It cannot contact anyone or publish your agent." : "Approve the new limit to send."}
        tools={<ComposerChip tone={approved ? undefined : "warning"}
          title={approved ? "The most one message to the builder can cost. Change it in Limits." : "Approve the new limit to send"}
          onClick={()=>setLimitsOpen(!limitsOpen)}>
          {approved ? `Up to ${dollars(Math.round(Number(cost)*1e9) || 0)} a message` : "Approve the limit"}
        </ComposerChip>}
      />
      {limitsOpen && <fieldset className="budget-limits" disabled={locked || pending}><legend>Limits for each message</legend>
        <label className="budget-check"><input type="checkbox" checked={approved}
          onChange={e=>setApproved(e.target.checked)} />
          Allow up to {dollars(Math.round(Number(cost)*1e9) || 0)} per message</label>
        <div className="builder-budget-inputs">
          <label>Maximum cost (USD)<input type="number" min="0.001" max="1" step="0.001" value={cost} onChange={e=>{setCost(e.target.value);setApproved(false);}} /></label>
          <label>Token allowance<input type="number" min="1000" max="100000" step="1000" value={tokens} onChange={e=>{setTokens(e.target.value);setApproved(false);}} /></label>
          <label>Model calls, including retries<input type="number" min="1" max="3" value={calls} onChange={e=>{setCalls(e.target.value);setApproved(false);}} /></label>
        </div>
        <p className="muted small">Changing a limit asks for your approval again.</p>
      </fieldset>}
    </form>}
    {draft.advanced && Boolean(draft.advanced.policy || draft.advanced.workflow) && <details><summary>Confirmed workflow and delegation</summary>
      <WorkflowSummary value={draft.advanced as AdvancedWorkflow} /></details>}
    {!!draft.requirements?.length && <details className="builder-requirements" aria-label="Owner requirements and coverage">
      <summary>What you asked for, and test coverage ({draft.requirements.length})</summary>
      {draft.requirements.map(row=><div className="workflow-requirement" key={row.id}>
        <strong>{row.meaning}</strong><p className="small">{DISPOSITION_WORDS[row.disposition] ?? row.disposition.replaceAll("_"," ")}</p><blockquote>{row.source_quote}</blockquote>
        {draft.coverage.filter(test=>test.requirement_id===row.id).map((test,i)=>{
          const line=describeCase(test);
          return <p className="small" key={i}>{test.ok?"Pass":"Fail"}: {line.title}{line.detail ? ` ${line.detail}` : ""}</p>;
        })}
        {draft.can_edit && row.confirmed_revision && !["withdrawn","discarded"].includes(row.disposition) && !hasCandidate &&
          <button className="link-btn" disabled={busy || parentBusy || !!generationId || draft.state==="published"} onClick={()=>withdraw(row.id)}>Withdraw this requirement</button>}
      </div>)}
    </details>}
    {!!(draft.blocking?.length || draft.blockers?.length) && <section className="builder-blocking" role="status" aria-label="Before you can simulate">
      <h4>{titleCase("Before you can simulate")}</h4>
      {draft.blocking?.length ? <ul>{draft.blocking.map(item=><li key={item.id}>
        <p>{item.text}</p>
        {draft.can_edit && item.reason !== "awaiting" && draft.state!=="published" && <div className="builder-blocking-actions">
          {item.can_keep && keep && <button type="button" className="secondary" disabled={busy || parentBusy || !!generationId || hasCandidate}
            onClick={()=>keep(item.id)}>{titleCase(item.reason==="changed" ? "Keep the new wording" : "Keep as a description")}</button>}
          {item.reason !== "unavailable" && <button type="button" className="secondary" disabled={busy || parentBusy || !!generationId || hasCandidate}
            title="Set this aside and say what you want instead"
            onClick={()=>{withdraw(item.id); setText(`Instead of “${item.meaning}”: `);}}>{titleCase("Revise")}</button>}
          <button type="button" className="link-btn" disabled={busy || parentBusy || !!generationId || hasCandidate}
            onClick={()=>withdraw(item.id)}>{titleCase("Withdraw")}</button>
        </div>}
      </li>)}</ul>
      : <ul>{draft.blockers!.map(item=><li key={item}>{item}</li>)}</ul>}
    </section>}
    {draft.can_edit && draft.state!=="published" && <button className="link-btn" onClick={()=>{setGuided(!guided);onGuidedChange(!guided);}}>
      {guided?"Hide field-by-field editing":"Edit one field at a time instead"}</button>}
  </div>;
}
