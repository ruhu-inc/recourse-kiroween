import { useState } from "react";
import { Pause, Play, RotateCcw, ShieldMinus } from "lucide-react";
import type { BuilderAction, BuilderRestrictions, BuilderView, Profile } from "../lib/api";

export interface LiveAgentControlsProps {
  profile: Profile;
  draft: BuilderView;
  busy: boolean;
  // Sends a builder action under the draft's revision (restrict, rollback, resume).
  onCommand: (action: BuilderAction["action"], extra?: Partial<BuilderAction>) => Promise<void>;
  // Owner pause of the whole agent; keeps its configuration and handle.
  onPause: () => Promise<void>;
  onResume: () => Promise<void>;
}

const splitList = (value: string) => value.split(",").map((x) => x.trim()).filter(Boolean);

// What the owner can do to an agent that is already live, without opening a
// new revision: pause it, narrow what it may do, or go back to an earlier
// published version (which opens a draft to re-test, never republishes).
export function LiveAgentControls({ profile, draft, busy, onCommand, onPause, onResume }: LiveAgentControlsProps) {
  const [restricting, setRestricting] = useState(false);
  const [removeJurisdictions, setRemoveJurisdictions] = useState<string[]>([]);
  const [removeTopics, setRemoveTopics] = useState<string[]>([]);
  const [keywords, setKeywords] = useState("");
  const [pauseAutomatic, setPauseAutomatic] = useState(false);
  const [prohibitAll, setProhibitAll] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState("");

  const suspended = Boolean(profile.suspended_at);
  const paused = profile.publication_state === "paused" || Boolean(profile.paused_at);
  const profileLive = profile.publication_state === "published";
  const live = draft.state === "published";
  const configPaused = draft.state === "paused";
  const previous = (draft.versions ?? []).filter((v) =>
    v.id !== draft.config?.id && v.status !== "suspended" && v.status !== "published"
    && (v.status === "revoked" || v.published_by_user_id));

  if (!draft.can_publish || (!live && !configPaused && !paused && !suspended && previous.length === 0)) return null;

  const restrictions: BuilderRestrictions = {
    remove_jurisdictions: removeJurisdictions,
    remove_practice_areas: removeTopics,
    add_escalation_keywords: splitList(keywords),
    pause_all_automatic: pauseAutomatic,
    prohibit_all: prohibitAll,
  };
  const narrows = removeJurisdictions.length > 0 || removeTopics.length > 0 || splitList(keywords).length > 0
    || pauseAutomatic || prohibitAll;
  const toggle = (list: string[], value: string, set: (v: string[]) => void) =>
    set(list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

  async function applyRestrictions() {
    await onCommand("restrict", { restrictions });
    setRestricting(false);
    setRemoveJurisdictions([]); setRemoveTopics([]); setKeywords(""); setPauseAutomatic(false); setProhibitAll(false);
  }

  return (
    <section className="live-controls" aria-label="Live agent controls">
      <h3>Live agent</h3>
      {suspended && <p className="error" role="alert">
        Suspended by Recourse{profile.suspension_reason ? `: ${profile.suspension_reason}` : "."} It answers no one
        and cannot be resumed from here.
      </p>}
      {!suspended && paused && <p className="muted small" role="status">
        Paused. People who open its page see it is unavailable; nothing it was configured to do runs.
      </p>}
      {configPaused && <p className="muted small" role="status">
        The live version is paused. Resuming re-checks every gate before it answers anyone.
      </p>}

      <div className="builder-actions">
        {!suspended && !paused && profileLive && <button type="button" className="secondary" disabled={busy} onClick={() => void onPause()}>
          <Pause size={14} aria-hidden="true" /> Pause agent</button>}
        {!suspended && paused && <button type="button" className="secondary" disabled={busy} onClick={() => void onResume()}>
          <Play size={14} aria-hidden="true" /> Resume agent</button>}
        {!suspended && configPaused && <button type="button" className="secondary" disabled={busy}
          onClick={() => void onCommand("resume")}><Play size={14} aria-hidden="true" /> Resume live version</button>}
        {!suspended && live && !restricting && <button type="button" className="secondary" disabled={busy}
          onClick={() => setRestricting(true)}><ShieldMinus size={14} aria-hidden="true" /> Narrow what it does</button>}
      </div>

      {restricting && <form className="builder-proposal" aria-label="Narrow the live agent"
        onSubmit={(e) => { e.preventDefault(); if (narrows && !busy) void applyRestrictions(); }}>
        <p className="muted small">These only narrow the live version, take effect at once and need no new simulation.
          To widen anything, use “Change my agent” and publish a tested revision.</p>
        {draft.scope.jurisdictions.length > 1 && <fieldset><legend>Stop acting in</legend>
          {draft.scope.jurisdictions.map((j) => <label key={j} className="team-permission">
            <input type="checkbox" checked={removeJurisdictions.includes(j)}
              onChange={() => toggle(removeJurisdictions, j, setRemoveJurisdictions)} />{j}</label>)}
        </fieldset>}
        {draft.scope.topics.length > 1 && <fieldset><legend>Stop handling</legend>
          {draft.scope.topics.map((t) => <label key={t} className="team-permission">
            <input type="checkbox" checked={removeTopics.includes(t)}
              onChange={() => toggle(removeTopics, t, setRemoveTopics)} />{t.replaceAll("_", " ")}</label>)}
        </fieldset>}
        <label className="field-label">Also send to review when a request mentions
          <input value={keywords} maxLength={500} placeholder="e.g. court, deadline"
            onChange={(e) => setKeywords(e.target.value)} />
        </label>
        <label className="team-permission"><input type="checkbox" checked={pauseAutomatic}
          onChange={(e) => setPauseAutomatic(e.target.checked)} />Hold every automatic answer for review</label>
        <label className="team-permission"><input type="checkbox" checked={prohibitAll}
          onChange={(e) => setProhibitAll(e.target.checked)} />Decline every request until I change it</label>
        <div className="builder-actions">
          <button className="primary" disabled={busy || !narrows}>Apply to live agent</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => setRestricting(false)}>Cancel</button>
        </div>
      </form>}

      {!suspended && previous.length > 0 && <form className="live-rollback"
        onSubmit={(e) => { e.preventDefault(); if (rollbackTarget && !busy) void onCommand("rollback", { target_config_id: rollbackTarget }); }}>
        <label className="field-label">Go back to an earlier version
          <select value={rollbackTarget} onChange={(e) => setRollbackTarget(e.target.value)}>
            <option value="">Choose a version</option>
            {previous.map((v) => <option key={v.id} value={v.id}>
              Version {v.version} · {v.status.replaceAll("_", " ")}{v.has_policy ? " · with workflow" : ""}</option>)}
          </select>
        </label>
        <p className="muted small">This opens a draft from that version. You simulate and publish it again;
          the current version keeps running until you do.</p>
        <button className="secondary" disabled={busy || !rollbackTarget}>
          <RotateCcw size={14} aria-hidden="true" /> Open as draft</button>
      </form>}
    </section>
  );
}
