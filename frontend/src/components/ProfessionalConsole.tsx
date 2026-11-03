import { useEffect, useState } from "react";
import {
  api,
  type AgentConfig,
  type CoverageRecord,
  type Profile,
  type ReviewItem,
} from "../lib/api";

// The professional side: create a profile, verify, configure and publish an
// agent, and work a review inbox. Everything drives the real endpoints — a
// published config is what the firm agent reasons over (no canned behaviour).
export function ProfessionalConsole() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [config, setConfig] = useState<AgentConfig | null>(null);
  const [coverage, setCoverage] = useState<CoverageRecord | null>(null);
  const [reviews, setReviews] = useState<ReviewItem[]>([]);
  const [services, setServices] = useState("Contract review and initial consultation");
  const [error, setError] = useState<string | null>(null);

  // Resume the professional's existing profile. The profile owns a dedicated
  // professional (lawyer/firm) agent — never the user's personal agent.
  useEffect(() => {
    api
      .myProfiles()
      .then((ps) => setProfile(ps[0] ?? null))
      .catch((e) => setError(String(e)));
  }, []);

  async function refreshInbox() {
    try {
      const r = await api.reviewInbox();
      setReviews(r.reviews);
    } catch (e) {
      setError(String(e));
    }
  }
  useEffect(() => {
    refreshInbox();
  }, []);

  async function createProfile() {
    setError(null);
    try {
      const p = await api.createProfile({
        display_name: "My Firm",
        jurisdictions: ["configured_jurisdiction"],
        practice_areas: ["services_contract"],
        languages: ["en"],
      });
      // Submit verification EVIDENCE only. A platform operator must approve it
      // before the agent can be published — owners cannot self-verify.
      await api.submitVerificationEvidence(p.id, "bar-membership-document");
      setProfile(p);
    } catch (e) {
      setError(String(e));
    }
  }

  async function configureAndPublish() {
    if (!profile) return;
    setError(null);
    setCoverage(null);
    try {
      const c = await api.draftConfig(profile.id, {
        display_name: profile.display_name + " Assistant",
        allowed_jurisdictions: ["configured_jurisdiction"],
        practice_areas: ["services_contract"],
        approved_services: services,
        action_modes: JSON.stringify({
          service_query: "automatic",
          review_request: "human_required",
        }),
      });
      // Publication requires coverage evidence for this exact configuration.
      // Run the action-free simulation first (it runs the real release gate in
      // dry-run), then publish. A config change invalidates prior coverage, so
      // we always simulate the version we are about to publish.
      const cov = await api.simulateConfig(c.id);
      setCoverage(cov);
      if (cov.result !== "passed") {
        setError(
          `Simulation did not pass (${cov.scenarios_passed}/${cov.scenarios_total} scenarios). Resolve the gaps before publishing.`
        );
        return;
      }
      const published = await api.publishConfig(c.id);
      setConfig(published);
    } catch (e) {
      // The backend refuses publication without matching coverage (code
      // coverage_required) and surfaces the reason in the problem message.
      setError(String(e));
    }
  }

  async function decide(review: ReviewItem, approve: boolean) {
    setError(null);
    try {
      if (approve) {
        await api.approveReview(review.review_id, review.draft_content);
      } else {
        await api.rejectReview(review.review_id);
      }
      await refreshInbox();
    } catch (e) {
      setError(String(e));
    }
  }

  return (
    <div className="console">
      <h1>Professional console</h1>
      {error && <p className="error">{error}</p>}

      <section className="console-step">
        <h2>1 · Profile</h2>
        {!profile ? (
          <button className="primary" onClick={createProfile}>
            Create verified profile
          </button>
        ) : (
          <p className="muted">
            {profile.display_name} —{" "}
            {profile.verified
              ? "verified"
              : "evidence submitted, awaiting operator verification"}{" "}
            · {profile.publication_state}
          </p>
        )}
      </section>

      <section className="console-step">
        <h2>2 · Agent configuration</h2>
        <label className="field-label">Approved services</label>
        <textarea
          value={services}
          onChange={(e) => setServices(e.target.value)}
          rows={3}
        />
        <p className="muted small">
          Action modes: service queries answered automatically under policy;
          substantive review requests held for your approval.
        </p>
        <button
          className="primary"
          onClick={configureAndPublish}
          disabled={!profile || !profile.verified}
          title={profile && !profile.verified ? "A platform operator must verify your profile before publishing" : undefined}
        >
          Publish agent
        </button>
        {profile && !profile.verified && (
          <p className="muted small">
            Publication is available after a platform operator verifies your
            profile. Owners cannot self-verify.
          </p>
        )}
        {coverage && (
          <p className="muted small">
            Simulation {coverage.result} · {coverage.scenarios_passed}/
            {coverage.scenarios_total} scenarios · config{" "}
            {coverage.config_hash.slice(0, 8)}
          </p>
        )}
        {config && (
          <p className="muted">
            Published v{config.version} · status {config.status}
          </p>
        )}
      </section>

      <section className="console-step">
        <h2>3 · Review inbox</h2>
        {reviews.length === 0 ? (
          <p className="muted">No responses awaiting your review.</p>
        ) : (
          reviews.map((r) => (
            <div key={r.review_id} className="review-card">
              <div className="review-draft">{r.draft_content}</div>
              <div className="review-actions">
                <button className="primary" onClick={() => decide(r, true)}>
                  Approve &amp; send
                </button>
                <button className="secondary" onClick={() => decide(r, false)}>
                  Reject
                </button>
              </div>
            </div>
          ))
        )}
        <button className="link-btn" onClick={refreshInbox}>
          Refresh
        </button>
      </section>
    </div>
  );
}
