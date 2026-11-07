import { useEffect, useRef, useState } from "react";
import { api, type BuilderView } from "../lib/api";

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

const modeLabels: Record<string,string> = {automatic:"Automatic within policy", prepare_only:"Private preparation only",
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
      <p className="small">{rule.client_authority_required ? "Current client authority required." : "Public information only; client permissions still govern the conversation."}</p>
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
    <p className="muted small">Unlisted actions are denied. Signing, filing, payments, representation and new tools cannot be enabled here. Platform coverage and client permissions remain authoritative.</p>
  </div>;
}

export function FreeformBuilder({profileId,draft,parentBusy=false,onDraft,onError,onBusy,onGuidedChange,confirm,discard,withdraw}: {
  profileId:string; draft:BuilderView; parentBusy?:boolean; onDraft:(value:BuilderView)=>void; onError:(message:string)=>void;
  onBusy:(busy:boolean)=>void; onGuidedChange:(value:boolean)=>void; confirm:()=>void; discard:()=>void; withdraw:(id:string)=>void;
}) {
  const [text,setText] = useState("");
  const [approved,setApproved] = useState(false);
  const [cost,setCost] = useState("0.05");
  const [tokens,setTokens] = useState("30000");
  const [calls,setCalls] = useState("3");
  const [busy,setBusy] = useState(false);
  const [pending,setPending] = useState(false);
  const [guided,setGuided] = useState(false);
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
          } catch(e) {if(!stopped && live.current) callbacks.current.onError(String(e));}
        } else timer=setTimeout(poll,1200);
      } catch(e) {if(!stopped && live.current) {
        callbacks.current.onError(String(e));
        const status=typeof e==="object" && e && "status" in e ? Number(e.status) : 0;
        if(![401,403,404].includes(status)) timer=setTimeout(poll,3000);
      }}
    }
    void poll();
    return()=>{stopped=true;if(timer)clearTimeout(timer);};
  },[generationId,profileId]);
  async function generate() {
    if(busy || parentBusy || generationId) return;
    if(!request.current && (!approved || !text.trim())) return;
    const command=request.current ?? {expected_revision:draft.revision,operation_id:crypto.randomUUID(),
      message:text,max_tokens:Number(tokens),max_model_calls:Number(calls),
      max_cost_usd_nanos:Math.round(Number(cost)*1e9)};
    request.current=command;setPending(true);setBusy(true);onBusy(true);onError("");
    try {
      const queued=await api.generateBuilder(profileId,command);
      if(!live.current) return;
      setApproved(false);setText("");
      callbacks.current.onDraft({...draft,generation:{generation_id:queued.generation_id,job_id:queued.job_id,state:queued.state}});
    } catch(e) {
      if(!live.current) return;
      onError(String(e));
      if(typeof e==="object" && e && "status" in e) {request.current=null;setPending(false);}
    } finally {if(live.current){setBusy(false);onBusy(false);}}
  }
  const locked=busy || parentBusy || !!generationId || hasCandidate || draft.state==="published" || !draft.can_edit;
  return <div className="freeform-builder">
    {draft.can_edit && draft.state!=="published" && <>
      <p>Describe the work you want handled, what needs your approval, and what must never happen. The builder will propose supported steps and ask about missing choices.</p>
      <form onSubmit={e=>{e.preventDefault();void generate();}}>
        <label className="field-label">Describe or revise your workflow
          <textarea aria-label="Describe or revise your workflow" rows={4} maxLength={8000} value={text}
            disabled={locked || pending} onChange={e=>setText(e.target.value)} />
        </label>
        <fieldset disabled={locked || pending}><legend>Approve this private model request</legend>
          <div className="builder-budget-inputs">
            <label>Maximum cost (USD)<input type="number" min="0.001" max="1" step="0.001" value={cost} onChange={e=>{setCost(e.target.value);setApproved(false);}} /></label>
            <label>Token allowance<input type="number" min="1000" max="100000" step="1000" value={tokens} onChange={e=>{setTokens(e.target.value);setApproved(false);}} /></label>
            <label>Model calls, including retries<input type="number" min="1" max="3" value={calls} onChange={e=>{setCalls(e.target.value);setApproved(false);}} /></label>
          </div>
          <label className="team-permission"><input type="checkbox" checked={approved} onChange={e=>setApproved(e.target.checked)} />
            I approve these limits for this proposal. It cannot contact clients or publish an agent.</label>
        </fieldset>
        <button className="primary" disabled={locked || pending || !approved || !text.trim() || !Number.isFinite(Number(cost)) || Number(cost)<=0}>Generate workflow proposal</button>
      </form>
      {pending && !generationId && busy && <p role="status">Submitting your private proposal request…</p>}
      {pending && !generationId && !busy && <button className="secondary" onClick={()=>void generate()}>Retry the same generation request</button>}
      {generationId && <><p role="status">Preparing your private proposal… You can leave and return to this draft.</p>
        <button className="secondary" disabled={busy || parentBusy} onClick={async()=>{
          setBusy(true);onBusy(true);
          try {await api.cancelBuilderGeneration(profileId,generationId);
            const latest=await api.builder(profileId); if(live.current){request.current=null;setPending(false);onDraft(latest);}}
          catch(e){if(live.current)onError(String(e));}
          finally{if(live.current){setBusy(false);onBusy(false);}}
        }}>Cancel proposal generation</button></>}
    </>}
    {proposal && <div className="builder-proposal" aria-label="AI workflow proposal">
      <h3>Proposed changes · not applied</h3><p>{proposal.message}</p>
      {Object.entries(proposal.config).filter(([,value])=>value!==null).map(([key,value])=><div key={key}>
        <strong>{fieldLabels[key]??key}</strong><p>Before: {draft.values[key]??"Not set"}</p><p>After: {modeLabels[value!]??value}</p>
      </div>)}
      <WorkflowSummary value={{policy:proposal.policy,workflow:proposal.workflow}} />
      <h4>Interpretation to confirm</h4>
      <ul>{proposal.requirements.map((item,i)=><li key={i}>{item.meaning}<blockquote>{item.source_quote}</blockquote>
        {item.target==="unsupported" && <p className="error">Unavailable: {item.unsupported_reason??"This behaviour has no supported component."}</p>}</li>)}</ul>
      {proposal.clarification && <p><strong>Still to clarify:</strong> {proposal.clarification}</p>}
      {draft.can_edit && <div className="builder-actions"><button className="primary" disabled={busy || parentBusy} onClick={confirm}>Confirm proposed workflow</button>
        <button className="secondary" disabled={busy || parentBusy} onClick={discard}>Discard proposed workflow</button></div>}
    </div>}
    {draft.advanced && Boolean(draft.advanced.policy || draft.advanced.workflow) && <details><summary>Confirmed workflow and delegation</summary>
      <WorkflowSummary value={draft.advanced as AdvancedWorkflow} /></details>}
    {!!draft.requirements?.length && <section aria-label="Owner requirements and coverage"><h3>Requirements and coverage</h3>
      {draft.requirements.map(row=><div className="workflow-requirement" key={row.id}>
        <strong>{row.meaning}</strong><p className="small">{row.disposition.replaceAll("_"," ")}</p><blockquote>{row.source_quote}</blockquote>
        {draft.coverage.filter(test=>test.requirement_id===row.id).map((test,i)=><p className="small" key={i}>{test.ok?"Pass":"Fail"}: {test.name} · expected {test.expected}, observed {test.observed}</p>)}
        {draft.can_edit && row.confirmed_revision && !["withdrawn","discarded"].includes(row.disposition) && !hasCandidate &&
          <button className="link-btn" disabled={busy || parentBusy || !!generationId || draft.state==="published"} onClick={()=>withdraw(row.id)}>Withdraw this requirement</button>}
      </div>)}
    </section>}
    {!!draft.blockers?.length && <div className="error" role="status">Resolve these requirements before simulation or publication:
      <ul>{draft.blockers.map(item=><li key={item}>{item}</li>)}</ul></div>}
    <button className="link-btn" onClick={()=>{setGuided(!guided);onGuidedChange(!guided);}}>{guided?"Hide guided fields":"Show guided field controls"}</button>
    {guided && <p className="muted small">Use the field controls below for a precise edit. Changing confirmed requirements makes their simulation stale.</p>}
    {/* The containing conversation retains its guided controls as a separate fallback. */}
  </div>;
}
