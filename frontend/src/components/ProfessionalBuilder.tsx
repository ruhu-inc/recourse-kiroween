import { useEffect, useRef, useState } from "react";
import { FreeformBuilder, WorkflowSummary, type AdvancedWorkflow } from "./FreeformBuilder";
import { api, type BuilderAction, type BuilderView, type Firm, type Profile, type TeamMember } from "../lib/api";

const labels: Record<string, string> = {
  purpose: "Purpose", services: "Approved services", intake: "Intake questions",
  availability: "Availability", service_mode: "Service enquiries", review_mode: "Case-specific requests",
  escalation: "Review keywords",
};
const permissionLabels: Record<string, string> = {
  edit: "Configure drafts and simulate", publish: "Publish policy", review: "Review permitted responses",
  intake: "Operate intake (reserved)", connect: "Manage agent connections", manage_budget: "Manage budgets",
  manage_team: "Manage team permissions",
};

export function ProfessionalBuilder() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [firms, setFirms] = useState<Firm[]>([]);
  const [selected, setSelected] = useState("");
  const [owner, setOwner] = useState("individual");
  const [name, setName] = useState("");
  const [jurisdictions, setJurisdictions] = useState("");
  const [topics, setTopics] = useState("");
  const [userId, setUserId] = useState("");
  const [teamFirm, setTeamFirm] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const mounted = useRef(true);
  const creating = useRef(false);
  async function refresh() {
    const [ps, orgs] = await Promise.all([api.myProfiles(), api.firms()]);
    if (!mounted.current) return;
    setProfiles(ps); setFirms(orgs.firms); setUserId(orgs.user_id);
    setSelected(current => ps.some(p => p.id === current) ? current : ps[0]?.id ?? "");
    setLoaded(true);
  }
  useEffect(() => {
    mounted.current = true;
    refresh().catch(e => mounted.current && setError(String(e)));
    return () => { mounted.current = false; };
  }, []);
  async function create() {
    if (creating.current) return;
    creating.current = true;
    setBusy(true); setError("");
    try {
      let organisationId = owner === "individual" ? undefined : owner;
      if (owner === "new") {
        const firm = await api.createFirm(name.trim());
        organisationId = firm.id; setOwner(firm.id); await refresh();
      }
      const profile = await api.createProfile({ display_name: name.trim(), organisation_id: organisationId,
        jurisdictions: jurisdictions.split(",").map(x => x.trim()).filter(Boolean),
        practice_areas: topics.split(",").map(x => x.trim()).filter(Boolean), languages: ["en"] });
      await refresh(); setSelected(profile.id); setShowCreate(false);
    } catch (e) { setError(String(e)); } finally { creating.current = false; setBusy(false); }
  }
  const profile = profiles.find(p => p.id === selected);
  const firm = firms.find(f => f.id === (teamFirm || profile?.organisation_id)) ?? firms[0];
  return <section className="console-step professional-builder">
    <h2>Create your agent</h2>
    <p className="muted">Describe your practice, confirm the draft, try a simulation, then review and publish.</p>
    {error && <p className="error" role="alert">{error}</p>}
    {!loaded && !error && <p role="status">Loading your professional workspace…</p>}
    {profiles.length > 0 && <label className="field-label">Professional profile
      <select aria-label="Professional profile" value={selected} onChange={e => setSelected(e.target.value)}>
        {profiles.map(p => <option key={p.id} value={p.id}>{p.display_name} · {p.agent_type}</option>)}
      </select>
    </label>}
    <button className="secondary" disabled={!loaded || busy} onClick={() => setShowCreate(!showCreate)}>
      {showCreate ? "Close profile setup" : "New lawyer or firm agent"}
    </button>
    {(showCreate || (loaded && profiles.length === 0)) && <form onSubmit={e => { e.preventDefault(); if (!busy) create(); }}>
      <label className="field-label">Who will own this agent?
        <select value={owner} onChange={e => setOwner(e.target.value)}>
          <option value="individual">Individual lawyer</option><option value="new">New law firm</option>
          {firms.filter(f => f.permissions.includes("publish")).map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
      </label>
      <label className="field-label">Lawyer or firm display name
        <input value={name} maxLength={255} required onChange={e => setName(e.target.value)} />
      </label>
      <label className="field-label">Jurisdictions served (comma-separated)
        <input value={jurisdictions} required maxLength={500} onChange={e => setJurisdictions(e.target.value)} />
      </label>
      <label className="field-label">Practice areas (comma-separated)
        <input value={topics} required maxLength={500} onChange={e => setTopics(e.target.value)} />
      </label>
      <p className="muted small">These describe your practice. They do not activate platform legal coverage or verify credentials.</p>
      <button className="primary" disabled={busy || !name.trim() || !jurisdictions.trim() || !topics.trim()}>
        {busy ? "Saving…" : "Create draft profile"}
      </button>
    </form>}
    {profile && <AgentConversation key={profile.id} profile={profile} onChanged={refresh} />}
    {firms.length > 0 && <label className="field-label">Firm team
      <select value={firm?.id ?? ""} onChange={e => setTeamFirm(e.target.value)}>
        {firms.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
      </select>
    </label>}
    {firm && <FirmTeam key={firm.id} firm={firm} userId={userId} onChanged={refresh} />}
    {userId && <p className="muted small">Your Recourse member ID: <code>{userId}</code></p>}
  </section>;
}

export function AgentConversation({ profile, onChanged }: { profile: Profile; onChanged: () => Promise<void> }) {
  const [draft, setDraft] = useState<BuilderView | null>(null);
  const [field, setField] = useState("purpose");
  const [text, setText] = useState("");
  const [evidence, setEvidence] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState(false);
  const [guidedOpen, setGuidedOpen] = useState(false);
  const history = useRef<HTMLDivElement | null>(null);
  const pending = useRef<BuilderAction | null>(null);
  const live = useRef(true);
  useEffect(() => {
    live.current = true;
    api.builder(profile.id).then(value => { if (live.current) { setDraft(value); setField(value.missing[0] ?? "purpose"); } })
      .catch(e => live.current && setError(String(e)));
    return () => { live.current = false; };
  }, [profile.id]);
  useEffect(() => {
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  }, [draft?.revision]);
  // An action whose outcome is unknown (the request or its response was lost) is
  // kept in `pending` so it can be repeated under the same operation id. Only an
  // explicit retry may send it: any other button would otherwise resend that
  // stored action in place of the one the person just chose.
  async function command(action: BuilderAction["action"], requirementId?: string, retry = false) {
    if (!draft || busy) return;
    if (pending.current && !retry) {
      setError("Your last action may not have reached the server. Retry it or reload the saved draft before doing anything else.");
      return;
    }
    setBusy(true); setError("");
    const request = pending.current ?? { action, expected_revision: draft.revision,
      operation_id: crypto.randomUUID(), ...(action === "say" ? { field, text } : {}),
      ...(action === "publish" ? {expected_hash: draft.values_hash} : {}),
      ...(action === "withdraw_requirement" ? {requirement_id: requirementId} : {}) };
    pending.current = request;
    try {
      const updated = await api.builderAction(profile.id, request);
      if (!live.current) return;
      pending.current = null; setDraft(updated); setText(""); setReview(false);
      setField(updated.missing[0] ?? field);
    } catch (e) {
      if (!live.current) return;
      setError(String(e));
      // Retain the same operation identity after uncertain network outcomes.
      if (typeof e === "object" && e && "status" in e) pending.current = null;
    } finally { if (live.current) setBusy(false); }
  }
  async function reload() {
    setBusy(true);
    try { const current = await api.builder(profile.id); if (live.current) {
      pending.current = null; setDraft(current); setError(""); setReview(false);
    } } catch (e) { if (live.current) setError(String(e)); }
    finally { if (live.current) setBusy(false); }
  }
  async function submitEvidence() {
    setBusy(true); setError("");
    try { await api.submitVerificationEvidence(profile.id, evidence.trim());
      if (live.current) { setNotice("Evidence submitted for operator review. This does not verify your profile."); setEvidence(""); await onChanged(); }
    } catch (e) { if (live.current) setError(String(e)); }
    finally { if (live.current) setBusy(false); }
  }
  return <div className="agent-conversation">
    <p>{profile.display_name} · {profile.verified ? "Verified profile" : "Not yet verified"} · {profile.publication_state}</p>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!draft && !error && <p role="status">Opening saved draft…</p>}
    {draft && <>
      <p className="muted small">Revision {draft.revision} · {draft.state.replaceAll("_", " ")} · Saved in this workspace</p>
      <div className="builder-columns">
        <div>
          <div ref={history} className="builder-history" aria-label="Builder conversation" role="log">
            {draft.conversation.map((turn, i) => <div key={i} className={`builder-turn ${turn.role}`}>
              <strong>{turn.role === "owner" ? "Team member" : "Builder"}</strong><p>{turn.text}</p>
            </div>)}
          </div>
          {draft.interpretation === "budgeted_freeform_proposals" && <FreeformBuilder
            profileId={profile.id} draft={draft} parentBusy={busy} onDraft={setDraft} onError={setError} onBusy={setBusy} onGuidedChange={setGuidedOpen}
            confirm={()=>command("confirm")} discard={()=>command("discard")}
            withdraw={id=>command("withdraw_requirement",id)} />}
          {draft.can_edit && draft.state !== "published" &&
            (guidedOpen || draft.interpretation !== "budgeted_freeform_proposals") && <>
            <label className="field-label">Discuss or revise
              <select value={field} disabled={busy || !!(draft.candidate.field || draft.candidate.proposal)} onChange={e => setField(e.target.value)}>
                {Object.keys(draft.questions).map(key => <option key={key} value={key}>{labels[key]}</option>)}
              </select>
            </label>
            <p>{draft.questions[field]}</p>
            <form onSubmit={e => { e.preventDefault(); command("say"); }}>
              <textarea aria-label="Tell the builder" value={text} maxLength={4000} rows={3}
                disabled={busy || !!(draft.candidate.field || draft.candidate.proposal)} onChange={e => setText(e.target.value)} />
              <button className="primary" disabled={busy || !text.trim() || !!(draft.candidate.field || draft.candidate.proposal)}>Propose change</button>
              <button type="button" className="link-btn" onClick={() => setText(field.endsWith("mode") ? "human review" : field === "services" ? "We offer an initial consultation. Fees are discussed with the lawyer." : "Help prepare enquiries for our practice.")}>Show an example</button>
            </form>
          </>}
        </div>
        <aside className="builder-draft" aria-label="Live agent draft">
          <h3>Your agent draft</h3>
          <p className="small">Scope: {draft.scope.jurisdictions.join(", ")} · {draft.scope.topics.map(topic => topic.replaceAll("_", " ")).join(", ")}</p>
          {Object.keys(labels).map(key => <div key={key}><strong>{labels[key]}</strong><p>{draft.values[key]?.replaceAll("_", " ") ?? "Not confirmed"}</p></div>)}
          {draft.candidate.field && <div className="builder-proposal">
            <h3>Proposed change</h3><strong>{labels[draft.candidate.field]}</strong>
            <p>Before: {draft.candidate.before?.replaceAll("_", " ") ?? "Not set"}</p><p>After: {draft.candidate.value?.replaceAll("_", " ")}</p>
            {draft.can_edit && <div className="builder-actions">
              <button className="primary" disabled={busy} onClick={() => command("confirm")}>Confirm change</button>
              <button className="secondary" disabled={busy} onClick={() => command("discard")}>Discard change</button>
            </div>}
          </div>}
          {draft.missing.length > 0 && <p className="muted small">Still needed: {draft.missing.map(key => labels[key]).join(", ")}</p>}
        </aside>
      </div>
      <div className="builder-actions">
        <button className="secondary" disabled={busy} onClick={reload}>Reload saved draft</button>
        {draft.can_edit && draft.state !== "published" && <button className="secondary" disabled={busy || !!draft.generation || !!draft.blockers?.length || !!draft.missing.length || !!(draft.candidate.field || draft.candidate.proposal)}
          onClick={() => command("simulate")}>Run simulation</button>}
        {draft.can_edit && draft.state === "published" && <button className="secondary" disabled={busy} onClick={() => command("revise")}>Change my agent</button>}
        {draft.can_publish && !draft.generation && !draft.candidate.proposal && !draft.candidate.field && draft.state === "ready_for_approval" && <button className="primary" disabled={busy}
          onClick={() => setReview(true)}>Review and publish</button>}
      </div>
      {draft.coverage.length > 0 && <details><summary>Simulation results · version {draft.config?.version}</summary>
        <p className="muted small">Action-free release-gate fixtures. No model answer or client message was generated. Automatic scenarios test activation enabled; live release still follows platform settings.</p>
        <ul>{draft.coverage.map((s,i) => <li key={`${s.requirement_id??"platform"}:${s.name}:${i}`}>{s.ok ? "Pass" : "Fail"}: {s.name} · {s.observed}</li>)}</ul>
      </details>}
      {review && <div className="builder-proposal" role="region" aria-label="Publication review">
        <h3>Publish this tested version?</h3>
        {draft.advanced && <WorkflowSummary value={draft.advanced as AdvancedWorkflow} />}
        <p>Version {draft.config?.version} · configuration <code>{draft.config?.hash}</code></p>
        <p>Confirm the draft above. Responses needing review go to authorised reviewers with matter access. Publication does not grant client-data access.</p>
        {!draft.verified && <p className="muted">Operator verification is required before publication.</p>}
        <button className="primary" disabled={busy || !draft.verified} onClick={() => command("publish")}>Publish tested version</button>
        <button className="secondary" disabled={busy} onClick={() => setReview(false)}>Keep draft</button>
      </div>}
      <details><summary>Capabilities and limits</summary><ul>{draft.limits.map(item => <li key={item}>{item}</li>)}</ul></details>
      {draft.can_edit && !profile.verified && <form onSubmit={e => { e.preventDefault(); submitEvidence(); }}>
        <label className="field-label">Professional verification evidence reference
          <input value={evidence} maxLength={2000} required onChange={e => setEvidence(e.target.value)} />
        </label>
        <button className="secondary" disabled={busy || !evidence.trim()}>Submit evidence for review</button>
      </form>}
      {pending.current && !busy && <button className="primary" onClick={() => command(pending.current!.action, undefined, true)}>Retry pending operation</button>}
    </>}
  </div>;
}

export function FirmTeam({firm, userId, onChanged}: {firm: Firm; userId: string; onChanged: () => Promise<void>}) {
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [target, setTarget] = useState("");
  const [permissions, setPermissions] = useState<string[]>([]);
  const [active, setActive] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const live = useRef(true);
  const manager = firm.permissions.includes("manage_team");
  useEffect(() => {
    live.current = true;
    api.team(firm.id).then(result => live.current && setMembers(result.members)).catch(e => live.current && setError(String(e)));
    return () => {live.current = false;};
  }, [firm.id]);
  async function save() {
    setBusy(true); setError("");
    try {
      await api.setTeamMember(firm.id, {user_id: target.trim(), permissions, active,
        revision: members.find(m => m.user_id === target.trim())?.revision ?? 0});
      const updated = await api.team(firm.id);
      if (live.current) {setMembers(updated.members); setTarget(""); setPermissions([]); setActive(true); await onChanged();}
    } catch(e) {if (live.current) setError(String(e));} finally {if (live.current) setBusy(false);}
  }
  return <details className="firm-team"><summary>{firm.name} · Team permissions</summary>
    <p className="muted small">Colleagues sign in first and share their Recourse member ID. Grants take effect when saved. Membership grants no automatic access to client matters.</p>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="link-btn" disabled={busy} onClick={async () => {
      setBusy(true); setError("");
      try { const current = await api.team(firm.id); if (live.current) setMembers(current.members); }
      catch(e) { if (live.current) setError(String(e)); }
      finally { if (live.current) setBusy(false); }
    }}>Reload team</button>
    <ul>{members.map(m => <li key={m.user_id}><code>{m.user_id}</code> {m.user_id === userId ? "(you)" : ""} · {m.active ? "Active" : "Inactive"} · {m.permissions.map(p => permissionLabels[p]).join(", ")}
      {manager && <button className="link-btn" disabled={busy} onClick={() => {setTarget(m.user_id); setPermissions(m.permissions); setActive(m.active);}}>Edit permissions</button>}</li>)}</ul>
    {manager && <form onSubmit={e => {e.preventDefault(); save();}}>
      <label className="field-label">Colleague's Recourse member ID
        <input value={target} required maxLength={32} onChange={e => {setTarget(e.target.value); setPermissions([]);}} />
      </label>
      <fieldset disabled={busy}><legend>Grant permissions explicitly</legend>
        {Object.entries(permissionLabels).map(([key,label]) => <label className="team-permission" key={key}>
          <input type="checkbox" checked={permissions.includes(key)} onChange={e => setPermissions(current => e.target.checked ? [...current,key] : current.filter(p => p !== key))} />{label}
        </label>)}
        <label className="team-permission"><input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)} />Active member</label>
      </fieldset>
      <button className="primary" disabled={busy || !target.trim()}>Save team permissions</button>
    </form>}
  </details>;
}
