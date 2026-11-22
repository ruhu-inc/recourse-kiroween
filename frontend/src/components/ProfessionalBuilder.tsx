import { titleCase } from "../lib/titleCase";
import { friendlyError } from "../lib/errors";
import { useEffect, useRef, useState } from "react";
import { Copy, Plus } from "lucide-react";
import { FreeformBuilder, WorkflowSummary, type AdvancedWorkflow } from "./FreeformBuilder";
import { Skeleton } from "./Skeleton";
import { Avatar } from "./Avatar";
import { Composer } from "./Composer";
import { AgentHandle, HandleField, type HandleStatus } from "./HandleField";
import { FirmPresence } from "./FirmPresence";
import { LiveAgentControls } from "./LiveAgentControls";
import { useToast } from "./Toast";
import { handleFromName, normalizeHandle, profileLink } from "../lib/handles";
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
const STATE_LABELS: Record<string, string> = {
  draft: "Draft", ready_for_approval: "Tested, ready to publish", published: "Published",
  paused: "Paused", simulation_failed: "Simulation failed",
};
const stateLabel = (state: string) => STATE_LABELS[state] ?? state.replaceAll("_", " ");

// `show` splits the workspace for the practice tabs: "agent" is creating and
// shaping agents, "team" is firm membership. "all" renders both.
export function ProfessionalBuilder({ show = "all" }: { show?: "all" | "agent" | "team" } = {}) {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [firms, setFirms] = useState<Firm[]>([]);
  const [selected, setSelected] = useState("");
  const [owner, setOwner] = useState("individual");
  const [name, setName] = useState("");
  const [jurisdictions, setJurisdictions] = useState("");
  const [topics, setTopics] = useState("");
  // The handle follows the name until the person edits it themselves.
  const [handle, setHandle] = useState("");
  const [handleEdited, setHandleEdited] = useState(false);
  const [handleStatus, setHandleStatus] = useState<HandleStatus>("idle");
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
    refresh().catch(e => mounted.current && setError(friendlyError(e)));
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
      // The server holds a suggested handle; claim the one chosen here if different.
      const wanted = normalizeHandle(handle);
      if (wanted && wanted !== profile.handle) {
        try { await api.claimHandle(profile.id, wanted); }
        catch (e) { setError(`Your agent was created, but @${wanted} could not be held: ${String(e).replace(/^Error: /, "")} Choose another from the agent's page.`); }
      }
      await refresh(); setSelected(profile.id); setShowCreate(false);
      setName(""); setJurisdictions(""); setTopics(""); setHandle(""); setHandleEdited(false);
    } catch (e) { setError(friendlyError(e)); } finally { creating.current = false; setBusy(false); }
  }
  const profile = profiles.find(p => p.id === selected);
  const firm = firms.find(f => f.id === (teamFirm || profile?.organisation_id)) ?? firms[0];
  const agentPart = show !== "team";
  const teamPart = show !== "agent";
  const creatingFirst = loaded && profiles.length === 0;
  return <section className="console-step professional-builder">
    {agentPart ? <>
      <h2>{creatingFirst ? "Create your agent" : "Your agents"}</h2>
      <p className="muted">
        Your agent answers people who contact you through Recourse, for you or your firm, within rules you set by
        talking it through. You test it and publish it; until then nothing is sent to anyone.
      </p>
    </> : <>
      <h2>Team</h2>
      <p className="muted">Grant colleagues explicit permissions to configure, publish or review for your firm.</p>
    </>}
    {error && <p className="error" role="alert">{error}</p>}
    {!loaded && !error && <Skeleton label="Loading your practice" variant="lines" />}
    {agentPart && <>
    {profiles.length > 0 && <div className="agent-picker" role="group" aria-label="Your agents">
      {profiles.map(p => (
        <button key={p.id} className="agent-chip" aria-pressed={p.id === selected && !showCreate}
          onClick={() => { setSelected(p.id); setShowCreate(false); }}>
          <Avatar kind="agent" name={p.display_name} seed={p.agent_id} size="sm" />
          <span className="agent-chip-text">
            <span className="agent-chip-name">{p.display_name}</span>
            <span className="agent-chip-meta">{p.handle ? `@${p.handle} · ` : ""}{stateLabel(p.publication_state)}</span>
          </span>
        </button>
      ))}
      <button className="agent-chip agent-chip-new" aria-pressed={showCreate} disabled={!loaded || busy}
        onClick={() => setShowCreate(!showCreate)}>
        <span className="agent-chip-plus" aria-hidden="true"><Plus size={16} /></span>
        <span className="agent-chip-text"><span className="agent-chip-name">New agent</span></span>
      </button>
    </div>}
    {(showCreate || creatingFirst) && <form className="agent-setup" onSubmit={e => { e.preventDefault(); if (!busy) create(); }}>
      <ol className="setup-steps" aria-label="How it works">
        <li className="setup-step current"><b>1</b> Who it acts for</li>
        <li className="setup-step"><b>2</b> Describe your work</li>
        <li className="setup-step"><b>3</b> Test and publish</li>
      </ol>
      <label className="field-label">Who will this agent act for?
        <select value={owner} onChange={e => setOwner(e.target.value)}>
          <option value="individual">Me, as an individual lawyer</option><option value="new">A new law firm</option>
          {firms.filter(f => f.permissions.includes("publish")).map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
      </label>
      <label className="field-label">{owner === "individual" ? "Your name as people will see it" : "Firm name as people will see it"}
        <input value={name} maxLength={255} required placeholder={owner === "individual" ? "e.g. Amara Okafor" : "e.g. Okafor & Partners"}
          onChange={e => { setName(e.target.value); if (!handleEdited) setHandle(handleFromName(e.target.value)); }} />
      </label>
      <HandleField value={handle} onStatus={setHandleStatus}
        onChange={v => { setHandle(v); setHandleEdited(true); }} />
      <div className="field-row">
        <label className="field-label">Where you practise
          <input value={jurisdictions} required maxLength={500} placeholder="e.g. Lagos, England & Wales"
            onChange={e => setJurisdictions(e.target.value)} />
        </label>
        <label className="field-label">Areas of law
          <input value={topics} required maxLength={500} placeholder="e.g. contracts, employment"
            onChange={e => setTopics(e.target.value)} />
        </label>
      </div>
      <p className="muted small">Separate several with commas. These describe your practice; they do not verify credentials
        or switch on platform legal coverage.</p>
      <button className="primary" disabled={busy || !name.trim() || !jurisdictions.trim() || !topics.trim()
        || handleStatus === "unavailable" || handleStatus === "checking"}>
        {busy ? "Saving…" : "Continue to describe your work"}
      </button>
    </form>}
    {profile && !showCreate && <AgentConversation key={profile.id} profile={profile} onChanged={refresh} />}
    </>}
    {teamPart && <>
    {firms.length > 0 && <label className="field-label">Firm team
      <select value={firm?.id ?? ""} onChange={e => setTeamFirm(e.target.value)}>
        {firms.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
      </select>
    </label>}
    {firm && <FirmPresence key={`presence-${firm.id}`} firm={firm} onChanged={refresh} />}
    {firm && <FirmTeam key={firm.id} firm={firm} userId={userId} onChanged={refresh} open={show === "team"} />}
    {show === "team" && loaded && firms.length === 0 && <p className="muted">
      You're not part of a firm yet. Create a firm agent from the Agents tab to manage a team.
    </p>}
    {userId && <p className="muted small">Your Recourse member ID: <code>{userId}</code></p>}
    </>}
  </section>;
}

// The agent's handle, and changing it (docs/14 section 6). A draft can change
// freely; a published agent once every 30 days, and its old handle keeps
// leading to it.
function HandleSummary({ profile, onChanged }: { profile: Profile; onChanged: () => Promise<void> }) {
  const notify = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(profile.handle ?? "");
  const [status, setStatus] = useState<HandleStatus>("idle");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const published = profile.handle_state === "active";
  const until = (iso?: string | null) => iso
    ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long" }) : null;
  const locked = published && profile.handle_rename_after && new Date(profile.handle_rename_after) > new Date();
  async function save() {
    setBusy(true); setError("");
    try { await api.claimHandle(profile.id, normalizeHandle(value)); await onChanged(); setEditing(false); }
    catch (e) { setError(String(e).replace(/^Error: /, "")); }
    finally { setBusy(false); }
  }
  if (!editing) {
    return <p className="agent-builder-handle">
      {profile.handle ? <AgentHandle handle={profile.handle} /> : <span className="muted">No handle yet</span>}
      {profile.handle_state === "pending" && profile.handle_expires_at &&
        <span className="muted small"> · held until {until(profile.handle_expires_at)}, then public when you publish</span>}
      {published && profile.handle && <button type="button" className="link-btn" onClick={async () => {
        // The public page's link (Requirement 36.10).
        try {
          await navigator.clipboard.writeText(profileLink(profile.handle!));
          notify({ tone: "success", message: "Copied the link to your agent's public page." });
        } catch {
          notify({ tone: "error", message: "Couldn't copy the link. Select it and copy it yourself." });
        }
      }}><Copy size={14} aria-hidden="true" /> Copy link</button>}
      {locked
        ? <span className="muted small"> · can change after {until(profile.handle_rename_after)}</span>
        : <button className="link-btn" onClick={() => { setValue(profile.handle ?? ""); setEditing(true); }}>
            {profile.handle ? "Change" : "Choose a handle"}</button>}
    </p>;
  }
  return <form className="handle-edit" onSubmit={e => { e.preventDefault(); if (status !== "unavailable") save(); }}>
    <HandleField value={value} onChange={setValue} profileId={profile.id} current={profile.handle}
      label={profile.handle ? "New handle" : "Handle"} onStatus={setStatus} />
    {published && <p className="muted small">Links to @{profile.handle} will lead here. You can change it again in 30 days.</p>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="builder-actions">
      <button className="primary" disabled={busy || status === "unavailable" || status === "checking"
        || normalizeHandle(value) === profile.handle}>{busy ? "Saving…" : "Save handle"}</button>
      <button type="button" className="secondary" onClick={() => setEditing(false)}>Cancel</button>
    </div>
  </form>;
}

// Shaping an agent is a conversation with the builder: the owner says what
// they want in their own words, the builder proposes a change, and only an
// explicit confirmation changes the draft. The live draft sits beside it.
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
      .catch(e => live.current && setError(friendlyError(e)));
    return () => { live.current = false; };
  }, [profile.id]);
  useEffect(() => {
    if (history.current) history.current.scrollTop = history.current.scrollHeight;
  }, [draft?.revision, draft?.generation?.generation_id, busy]);
  // An action whose outcome is unknown (the request or its response was lost) is
  // kept in `pending` so it can be repeated under the same operation id. Only an
  // explicit retry may send it: any other button would otherwise resend that
  // stored action in place of the one the person just chose.
  async function command(action: BuilderAction["action"], requirementId?: string, retry = false,
    extra: Partial<BuilderAction> = {}) {
    if (!draft || busy) return;
    if (pending.current && !retry) {
      setError("Your last action may not have reached the server. Retry it or reload the saved draft before doing anything else.");
      return;
    }
    setBusy(true); setError("");
    const request = pending.current ?? { action, expected_revision: draft.revision,
      operation_id: crypto.randomUUID(), ...(action === "say" ? { field, text } : {}),
      ...(action === "publish" ? {expected_hash: draft.values_hash} : {}),
      ...(action === "withdraw_requirement" ? {requirement_id: requirementId} : {}), ...extra };
    pending.current = request;
    try {
      const updated = await api.builderAction(profile.id, request);
      if (!live.current) return;
      pending.current = null; setDraft(updated); setText(""); setReview(false);
      setField(updated.missing[0] ?? field);
    } catch (e) {
      if (!live.current) return;
      setError(friendlyError(e));
      // Retain the same operation identity after uncertain network outcomes.
      if (typeof e === "object" && e && "status" in e) pending.current = null;
    } finally { if (live.current) setBusy(false); }
  }
  async function reload() {
    setBusy(true);
    try { const current = await api.builder(profile.id); if (live.current) {
      pending.current = null; setDraft(current); setError(""); setReview(false);
    } } catch (e) { if (live.current) setError(friendlyError(e)); }
    finally { if (live.current) setBusy(false); }
  }
  // Owner pause of the whole agent (not a builder revision): the profile changes.
  async function setPaused(pause: boolean) {
    setBusy(true); setError("");
    try {
      await (pause ? api.pauseProfile(profile.id) : api.resumeProfile(profile.id));
      if (live.current) setNotice(pause ? "Agent paused. Nothing it was configured to do will run until you resume it."
        : "Agent resumed.");
      await onChanged();
    } catch (e) { if (live.current) setError(friendlyError(e)); }
    finally { if (live.current) setBusy(false); }
  }
  async function submitEvidence() {
    setBusy(true); setError("");
    try { await api.submitVerificationEvidence(profile.id, evidence.trim());
      if (live.current) { setNotice("Evidence submitted for operator review. This does not verify your profile."); setEvidence(""); await onChanged(); }
    } catch (e) { if (live.current) setError(friendlyError(e)); }
    finally { if (live.current) setBusy(false); }
  }
  const freeform = draft?.interpretation === "budgeted_freeform_proposals";
  const proposing = !!(draft?.candidate.field || draft?.candidate.proposal);
  const guided = !!draft && draft.can_edit && draft.state !== "published" && (guidedOpen || !freeform);
  return <div className="agent-conversation">
    <header className="agent-builder-head">
      <Avatar kind="agent" name={profile.display_name} seed={profile.agent_id} size="lg" />
      <div>
        <p className="agent-builder-name">{profile.display_name}</p>
        <HandleSummary profile={profile} onChanged={onChanged} />
        <p className="agent-builder-meta">
          <span className={profile.verified ? "badge verified" : "badge"}>{profile.verified ? "Verified" : "Not yet verified"}</span>
          <span className={(draft?.state ?? profile.publication_state) === "published" ? "badge verified" : "badge neutral"}>
            {stateLabel(draft?.state ?? profile.publication_state)}</span>
          {draft && <span className="muted small">Revision {draft.revision} · saved</span>}
        </p>
      </div>
    </header>
    {error && <p className="error" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!draft && !error && <Skeleton label="Opening saved draft" variant="messages" count={4} />}
    {draft && <>
      <div className="builder-columns">
        <section className="builder-chat" aria-label="Talk to the builder">
          <div ref={history} className="builder-history" aria-label="Builder conversation" role="log" tabIndex={0}>
            {draft.conversation.length === 0 && <p className="builder-empty muted">
              Describe the work you want this agent to handle, what it should always pass to you, and what it must never do.
              The builder turns what you say into proposed changes for you to confirm.
            </p>}
            {draft.conversation.map((turn, i) => turn.role === "owner"
              ? <div key={i} className="msg-row msg-row-end"><div className="msg-stack msg-stack-end">
                  <div className="msg msg-user">{turn.text}</div>
                  <span className="msg-meta"><span className="msg-meta-name">{turn.field ? `You · ${labels[turn.field] ?? turn.field}` : "You"}</span></span>
                </div></div>
              : <div key={i} className="msg-row msg-row-start">
                  <Avatar kind="own-agent" name="Builder" size="md" />
                  <div className="msg-stack"><div className="msg msg-agent">{turn.text}</div>
                    <span className="msg-meta"><span className="msg-meta-name">Builder</span></span></div>
                </div>)}
            {draft.candidate.field && <div className="builder-proposal" aria-label="Proposed change">
              <h3>Proposed change · {labels[draft.candidate.field] ?? draft.candidate.field}</h3>
              <dl className="before-after">
                <div><dt>Now</dt><dd>{draft.candidate.before?.replaceAll("_", " ") ?? "Not set"}</dd></div>
                <div><dt>Proposed</dt><dd>{draft.candidate.value?.replaceAll("_", " ")}</dd></div>
              </dl>
              {draft.can_edit && <div className="builder-actions">
                <button className="primary" disabled={busy} onClick={() => command("confirm")}>Confirm change</button>
                <button className="secondary" disabled={busy} onClick={() => command("discard")}>Discard change</button>
              </div>}
            </div>}
            {busy && <div className="msg-row msg-row-start msg-working">
              <Avatar kind="own-agent" name="Builder" size="md" presence="working" />
              <div className="msg msg-agent typing" role="status"><span className="typing-dots" aria-hidden="true"><i /><i /><i /></span>
                <span className="sr-only">The builder is working</span></div>
            </div>}
          </div>
          {freeform && <FreeformBuilder
            profileId={profile.id} draft={draft} parentBusy={busy} onDraft={setDraft} onError={setError} onBusy={setBusy} onGuidedChange={setGuidedOpen}
            confirm={()=>command("confirm")} discard={()=>command("discard")}
            withdraw={id=>command("withdraw_requirement",id)} />}
          {guided && <form className="builder-composer" onSubmit={e => { e.preventDefault(); command("say"); }}>
            <Composer
              value={text}
              onChange={setText}
              onSend={() => command("say")}
              disabled={busy || proposing}
              maxLength={4000}
              label="Tell the builder"
              placeholder={draft.questions[field] ?? "Tell the builder what you want"}
              hint={proposing ? "Confirm or discard the proposed change first." : "Each answer becomes a proposed change you confirm."}
              footer={<label className="composer-topic">About
                <select value={field} disabled={busy || proposing} onChange={e => setField(e.target.value)}>
                  {Object.keys(draft.questions).map(key => <option key={key} value={key}>{labels[key] ?? key}</option>)}
                </select>
              </label>}
            />
            {!text && !proposing && <button type="button" className="link-btn builder-example" onClick={() => setText(field.endsWith("mode") ? "human review" : field === "services" ? "We offer an initial consultation. Fees are discussed with the lawyer." : "Help prepare enquiries for our practice.")}>Show an example answer</button>}
          </form>}
          {draft.state === "published" && <p className="muted small">This agent is live. Choose “Change my agent” to start a new revision; the published version keeps working until you publish again.</p>}
        </section>
        <aside className="builder-draft" aria-label="Live agent draft">
          <h3>Live draft</h3>
          <p className="small muted">Acts in {draft.scope.jurisdictions.join(", ")} · {draft.scope.topics.map(topic => topic.replaceAll("_", " ")).join(", ")}</p>
          <dl className="draft-values">
            {Object.keys(labels).map(key => <div key={key} className={draft.values[key] ? "draft-value" : "draft-value missing"}>
              <dt>{titleCase(labels[key])}</dt><dd>{draft.values[key]?.replaceAll("_", " ") ?? "Not confirmed"}</dd>
            </div>)}
          </dl>
          {draft.missing.length > 0 && <p className="muted small">Still needed: {draft.missing.map(key => labels[key]).join(", ")}</p>}
          <div className="builder-actions">
            {draft.can_edit && draft.state !== "published" && <button className="secondary" disabled={busy || !!draft.generation || !!draft.blockers?.length || !!draft.missing.length || proposing}
              onClick={() => command("simulate")}>Run simulation</button>}
            {draft.can_edit && draft.state === "published" && <button className="secondary" disabled={busy} onClick={() => command("revise")}>Change my agent</button>}
            {draft.can_publish && !draft.generation && !proposing && draft.state === "ready_for_approval" && <button className="primary"
              disabled={busy || profile.handle === null}
              title={profile.handle === null ? "Choose a handle for this agent first" : undefined}
              onClick={() => setReview(true)}>Review and publish</button>}
            <button className="link-btn" disabled={busy} onClick={reload}>Reload saved draft</button>
          </div>
          {review && <div className="builder-proposal" role="region" aria-label="Publication review">
            <h3>Publish this tested version?</h3>
            {draft.advanced && <WorkflowSummary value={draft.advanced as AdvancedWorkflow} />}
            <p>Version {draft.config?.version} · configuration <code>{draft.config?.hash}</code></p>
            {profile.handle && <p>People will find and recognise it as <strong>@{profile.handle}</strong>.</p>}
            <p>Responses needing review go to authorised reviewers with matter access. Publication does not give access to anyone's matters.</p>
            {!draft.verified && <p className="muted">Operator verification is required before publication.</p>}
            <div className="builder-actions">
              <button className="primary" disabled={busy || !draft.verified} onClick={() => command("publish")}>Publish tested version</button>
              <button className="secondary" disabled={busy} onClick={() => setReview(false)}>Keep draft</button>
            </div>
          </div>}
          <LiveAgentControls profile={profile} draft={draft} busy={busy}
            onCommand={(action, extra) => command(action, undefined, false, extra)}
            onPause={() => setPaused(true)} onResume={() => setPaused(false)} />
          {draft.coverage.length > 0 && <details><summary>Simulation results · version {draft.config?.version}</summary>
            <p className="muted small">Action-free release-gate fixtures. No model answer or message to anyone was generated. Automatic scenarios test activation enabled; live release still follows platform settings.</p>
            <ul className="sim-results">{draft.coverage.map((s,i) => <li key={`${s.requirement_id??"platform"}:${s.name}:${i}`} className={s.ok ? "sim-pass" : "sim-fail"}>
              <span className={s.ok ? "badge verified" : "badge badge-danger"}>{s.ok ? "Pass" : "Fail"}</span> {s.name} · {s.observed}</li>)}</ul>
          </details>}
          <details><summary>Capabilities and limits</summary><ul>{draft.limits.map(item => <li key={item}>{item}</li>)}</ul></details>
          {draft.can_edit && !profile.verified && <form className="verify-form" onSubmit={e => { e.preventDefault(); submitEvidence(); }}>
            <label className="field-label">Verify your practice
              <input value={evidence} maxLength={2000} required placeholder="Bar or regulator number, or a link to your listing"
                onChange={e => setEvidence(e.target.value)} />
            </label>
            <button className="secondary" disabled={busy || !evidence.trim()}>Submit evidence for review</button>
          </form>}
          {pending.current && !busy && <button className="primary" onClick={() => command(pending.current!.action, undefined, true)}>Retry pending operation</button>}
        </aside>
      </div>
    </>}
  </div>;
}

export function FirmTeam({firm, userId, onChanged, open = false}: {firm: Firm; userId: string; onChanged: () => Promise<void>; open?: boolean}) {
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
    api.team(firm.id).then(result => live.current && setMembers(result.members)).catch(e => live.current && setError(friendlyError(e)));
    return () => {live.current = false;};
  }, [firm.id]);
  async function save() {
    setBusy(true); setError("");
    try {
      await api.setTeamMember(firm.id, {user_id: target.trim(), permissions, active,
        revision: members.find(m => m.user_id === target.trim())?.revision ?? 0});
      const updated = await api.team(firm.id);
      if (live.current) {setMembers(updated.members); setTarget(""); setPermissions([]); setActive(true); await onChanged();}
    } catch(e) {if (live.current) setError(friendlyError(e));} finally {if (live.current) setBusy(false);}
  }
  return <details className="firm-team" open={open}><summary>{firm.name} · Team permissions</summary>
    <p className="muted small">Colleagues sign in first and share their Recourse member ID. Grants take effect when saved. Membership gives no automatic access to anyone's matters.</p>
    {error && <p className="error" role="alert">{error}</p>}
    <button className="link-btn" disabled={busy} onClick={async () => {
      setBusy(true); setError("");
      try { const current = await api.team(firm.id); if (live.current) setMembers(current.members); }
      catch(e) { if (live.current) setError(friendlyError(e)); }
      finally { if (live.current) setBusy(false); }
    }}>Reload team</button>
    <ul className="team-members">{members.map(m => <li key={m.user_id} className="team-member">
      <Avatar kind="person" name={m.user_id === userId ? "You" : "Member"} seed={m.user_id} size="md" />
      <span className="team-member-text">
        <span className="team-member-name">
          {m.user_id === userId ? "You" : "Team member"}
          <span className={m.active ? "badge verified" : "badge"}>{m.active ? "Active" : "Inactive"}</span>
        </span>
        <code className="team-member-id">{m.user_id}</code>
        <span className="muted small">{m.permissions.map(p => permissionLabels[p]).join(", ") || "No permissions"}</span>
      </span>
      {manager && <button className="link-btn" disabled={busy} onClick={() => {setTarget(m.user_id); setPermissions(m.permissions); setActive(m.active);}}>Edit permissions</button>}
    </li>)}</ul>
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
