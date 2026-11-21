import { useState, type FormEvent } from "react";
import { Pause, Play, RotateCcw, ShieldCheck, ShieldMinus } from "lucide-react";
import { ApiError, type BuilderAction, type BuilderRestrictions, type BuilderView, type Profile } from "../lib/api";
import {
  documentsExtendedApi,
  type DelegationPolicyView,
  type DocumentsExtendedClient,
  type SaveDelegationDraftBody,
} from "../lib/documentsExtendedApi";

export type DelegationPolicyClient = Pick<
  DocumentsExtendedClient,
  "getDelegationPolicy" | "saveDelegationPolicy"
>;

export interface LiveAgentControlsProps {
  profile: Profile;
  draft: BuilderView;
  busy: boolean;
  // Sends a builder action under the draft's revision (restrict, rollback, resume).
  onCommand: (action: BuilderAction["action"], extra?: Partial<BuilderAction>) => Promise<void>;
  // Owner pause of the whole agent; keeps its configuration and handle.
  onPause: () => Promise<void>;
  onResume: () => Promise<void>;
  delegationClient?: DelegationPolicyClient;
}

const splitList = (value: string) => value.split(",").map((x) => x.trim()).filter(Boolean);

function makeOperationId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `del_${crypto.randomUUID()}`;
  }
  return `del_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

function buildStarterDelegationDraft(
  profile: Profile,
  draft: BuilderView,
  expectedRevision: number,
): SaveDelegationDraftBody {
  const now = new Date();
  const reviewAt = new Date(now.getTime() + 30 * 24 * 60 * 60 * 1000);
  const expiresAt = new Date(now.getTime() + 90 * 24 * 60 * 60 * 1000);
  const jurisdictions =
    draft.scope.jurisdictions.length > 0
      ? draft.scope.jurisdictions
      : profile.jurisdictions?.length
        ? profile.jurisdictions
        : ["uk"];
  const topics =
    draft.scope.topics.length > 0
      ? draft.scope.topics
      : profile.practice_areas?.length
        ? profile.practice_areas
        : ["general"];
  const languages = profile.languages?.length ? profile.languages : ["en"];

  return {
    expected_revision: expectedRevision,
    operation_id: makeOperationId(),
    workflow: {
      name: "Default intake workflow",
      accepted_goals: ["Provide approved service information"],
      completion_criteria: ["Approved response recorded or escalated for human review"],
      entry_step: "step_service",
      steps: [
        {
          id: "step_service",
          rule_id: "rule_service_query",
          next_steps: [],
          completion: true,
        },
      ],
    },
    policy: {
      default_mode: "prohibited",
      effective_at: now.toISOString(),
      review_at: reviewAt.toISOString(),
      expires_at: expiresAt.toISOString(),
      jurisdictions,
      topics,
      languages,
      response_categories: [],
      playbooks: [],
      source_collections: [],
      rules: [
        {
          id: "rule_service_query",
          action: "answer_service_query",
          request_types: ["service_query"],
          mode: "human_required",
          allowed_tools: [],
          recipient_scope: "current_authorised_participant",
          recipient_agent_ids: [],
          channels: ["agent_thread"],
          required_fact_keys: [],
          required_checks: ["jurisdiction_match", "no_review_trigger"],
          data_classes: ["public_profile"],
          client_authority_required: false,
          permitted_fact_keys: [],
          excluded_fact_keys: [],
        },
      ],
      reuse_scope: "current_matter_only",
      followup_template: null,
      retention_policy_reference: null,
      review: {
        primary_user_id: null,
        backup_user_id: null,
        permission: "review",
        deadline_seconds: 86400,
        timeout_action: "stop_and_report_unresolved",
      },
      limits: {
        max_active_tasks: 5,
        per_task: {
          messages: 4,
          model_calls: 4,
          tokens: 16000,
          tool_calls: 4,
          cost_usd_nanos: 100000000,
        },
        aggregate: {
          messages: 40,
          model_calls: 40,
          tokens: 160000,
          tool_calls: 40,
          cost_usd_nanos: 1000000000,
        },
        aggregate_window: "utc_day",
        lifetime_seconds: 86400,
        max_hop_depth: 1,
        max_retries: 1,
        followup_delays_seconds: [],
        quiet_hours: null,
        stop_conditions: [
          "owner_cancelled",
          "mandate_revoked",
          "permission_expired",
          "budget_exhausted",
        ],
      },
      source_conversation_references: [],
      confirmed_requirement_references: [],
    },
  };
}

function isNotFoundError(err: unknown): boolean {
  if (err instanceof ApiError) return err.status === 404;
  if (err && typeof err === "object" && "status" in err) {
    return (err as { status?: unknown }).status === 404;
  }
  return false;
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

// What the owner can do to an agent that is already live, without opening a
// new revision: pause it, narrow what it may do, or go back to an earlier
// published version (which opens a draft to re-test, never republishes).
export function LiveAgentControls({
  profile,
  draft,
  busy,
  onCommand,
  onPause,
  onResume,
  delegationClient = documentsExtendedApi,
}: LiveAgentControlsProps) {
  const [restricting, setRestricting] = useState(false);
  const [removeJurisdictions, setRemoveJurisdictions] = useState<string[]>([]);
  const [removeTopics, setRemoveTopics] = useState<string[]>([]);
  const [keywords, setKeywords] = useState("");
  const [pauseAutomatic, setPauseAutomatic] = useState(false);
  const [prohibitAll, setProhibitAll] = useState(false);
  const [rollbackTarget, setRollbackTarget] = useState("");

  // Delegation policy panel state
  const [delegationOpen, setDelegationOpen] = useState(false);
  const [delegationLoading, setDelegationLoading] = useState(false);
  const [delegationSaving, setDelegationSaving] = useState(false);
  const [delegationPolicy, setDelegationPolicy] = useState<DelegationPolicyView | null>(null);
  const [delegationJson, setDelegationJson] = useState("");
  const [delegationError, setDelegationError] = useState<string | null>(null);
  const [delegationNotice, setDelegationNotice] = useState<string | null>(null);

  const suspended = Boolean(profile.suspended_at);
  const paused = profile.publication_state === "paused" || Boolean(profile.paused_at);
  const profileLive = profile.publication_state === "published";
  const live = draft.state === "published";
  const configPaused = draft.state === "paused";
  const previous = (draft.versions ?? []).filter((v) =>
    v.id !== draft.config?.id && v.status !== "suspended" && v.status !== "published"
    && (v.status === "revoked" || v.published_by_user_id));

  const publishedConfigId =
    (draft.config?.status === "published" ? draft.config.id : null) ??
    (draft.versions ?? []).find((v) => v.status === "published")?.id ??
    draft.config?.id ??
    null;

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

  async function loadDelegation(configId: string) {
    setDelegationLoading(true);
    setDelegationError(null);
    setDelegationNotice(null);
    try {
      const view = await delegationClient.getDelegationPolicy(configId);
      setDelegationPolicy(view);
      setDelegationJson(
        JSON.stringify(
          {
            expected_revision: view.version,
            operation_id: makeOperationId(),
            workflow: view.workflow,
            policy: view.policy,
          },
          null,
          2,
        ),
      );
    } catch (err) {
      if (isNotFoundError(err)) {
        setDelegationPolicy(null);
        setDelegationJson(JSON.stringify(buildStarterDelegationDraft(profile, draft, 0), null, 2));
        setDelegationNotice("No delegation policy saved for this configuration version yet.");
      } else {
        setDelegationError(errorMessage(err, "Could not load delegation policy."));
      }
    } finally {
      setDelegationLoading(false);
    }
  }

  function handleToggleDelegation() {
    if (!publishedConfigId) return;
    const next = !delegationOpen;
    setDelegationOpen(next);
    if (next) {
      void loadDelegation(publishedConfigId);
    }
  }

  async function handleSaveDelegation(event: FormEvent) {
    event.preventDefault();
    if (!publishedConfigId) return;
    let parsed: SaveDelegationDraftBody;
    try {
      const raw = JSON.parse(delegationJson) as Partial<SaveDelegationDraftBody>;
      if (!raw || typeof raw !== "object" || !raw.workflow || !raw.policy) {
        setDelegationError("Delegation draft JSON must include workflow and policy objects.");
        return;
      }
      parsed = {
        expected_revision:
          typeof raw.expected_revision === "number"
            ? raw.expected_revision
            : delegationPolicy?.version ?? 0,
        operation_id:
          typeof raw.operation_id === "string" && raw.operation_id.trim()
            ? raw.operation_id.trim()
            : makeOperationId(),
        workflow: raw.workflow,
        policy: raw.policy,
      };
    } catch {
      setDelegationError("Delegation policy draft must be valid JSON.");
      return;
    }

    setDelegationSaving(true);
    setDelegationError(null);
    setDelegationNotice(null);
    try {
      const saved = await delegationClient.saveDelegationPolicy(publishedConfigId, parsed);
      setDelegationPolicy(saved);
      setDelegationJson(
        JSON.stringify(
          {
            expected_revision: saved.version,
            operation_id: makeOperationId(),
            workflow: saved.workflow,
            policy: saved.policy,
          },
          null,
          2,
        ),
      );
      setDelegationNotice(
        `Delegation policy version ${saved.version} saved (${saved.status}). Publication and runtime admission remain separate gated steps.`,
      );
    } catch (err) {
      setDelegationError(errorMessage(err, "Could not save delegation policy."));
    } finally {
      setDelegationSaving(false);
    }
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
        {!suspended && publishedConfigId && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            aria-expanded={delegationOpen}
            onClick={handleToggleDelegation}
          >
            <ShieldCheck size={14} aria-hidden="true" />{" "}
            {delegationOpen ? "Hide delegation policy" : "Delegation policy"}
          </button>
        )}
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

      {!suspended && delegationOpen && publishedConfigId && (
        <section
          className="builder-proposal"
          aria-label="Delegation policy"
          data-testid="delegation-policy-panel"
        >
          <div className="builder-actions">
            <strong>Delegation policy ({publishedConfigId})</strong>
            <button
              type="button"
              className="secondary"
              disabled={delegationLoading || delegationSaving}
              onClick={() => void loadDelegation(publishedConfigId)}
            >
              {delegationLoading ? "Loading…" : "Reload policy"}
            </button>
          </div>
          <p className="muted small">
            Structured delegation and workflow proposals are immutable versioned records. Saving a
            proposal never bypasses simulation or explicit publication.
          </p>

          {delegationError && (
            <p className="error" role="alert">
              {delegationError}
            </p>
          )}
          {delegationNotice && (
            <p className="muted small" role="status">
              {delegationNotice}
            </p>
          )}

          {delegationPolicy && (
            <div className="small" data-testid="delegation-policy-summary">
              <p>
                Version {delegationPolicy.version} · Status: {delegationPolicy.status} · Runtime
                enforced: {delegationPolicy.runtime_enforced ? "yes" : "no"}
              </p>
              {delegationPolicy.runtime_hold_reason && (
                <p className="error">Hold reason: {delegationPolicy.runtime_hold_reason}</p>
              )}
              <p className="muted small">
                Policy hash: {delegationPolicy.policy_hash.slice(0, 16)}… · Workflow hash:{" "}
                {delegationPolicy.workflow_hash.slice(0, 16)}…
              </p>
              {delegationPolicy.pending.length > 0 && (
                <p className="muted small">
                  Pending gates: {delegationPolicy.pending.join(", ")}
                </p>
              )}
            </div>
          )}

          <form onSubmit={(e) => void handleSaveDelegation(e)}>
            <label className="field-label">
              Delegation &amp; workflow draft (JSON)
              <textarea
                aria-label="Delegation policy JSON"
                rows={8}
                value={delegationJson}
                onChange={(e) => setDelegationJson(e.target.value)}
              />
            </label>
            <div className="builder-actions">
              <button
                type="submit"
                className="primary"
                disabled={delegationLoading || delegationSaving || !delegationJson.trim()}
              >
                {delegationSaving ? "Saving…" : "Save delegation policy"}
              </button>
            </div>
          </form>
        </section>
      )}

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
