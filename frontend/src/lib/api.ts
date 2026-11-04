// Typed client for the Recourse backend. Every request carries a real Clerk
// session token (RS256), fetched via the registered token provider. There is no
// development or fake-token path: if no token is available the request is
// refused client-side rather than sent unauthenticated.
export interface MyAgent {
  agent_id: string;
  agent_type: string;
  display_name: string;
  status: string;
}
export interface Inquiry {
  id: string;
  jurisdiction: string | null;
  topic: string | null;
  conversation_language: string;
  desired_outcome: string | null;
  status: string;
  revision: number;
}
export interface FactView {
  id: string;
  key: string;
  value: string;
  origin: string;
  confirmation_state: string;
  version: number;
  // Provenance of an extracted candidate: the turn and exact quote it came from.
  source_turn_id: string | null;
  source_quote: string | null;
  controlled_key: boolean;
}
export interface AgentReply {
  text: string;
  model: string;
  is_legal_authority: boolean;
  confirmed_facts: FactView[];
  candidate_facts: FactView[];
}

export interface MatterItem {
  id: string;
  topic: string | null;
  jurisdiction: string | null;
  status: string;
  created_at: string;
}

// One persisted timeline entry. Network events carry server-resolved detail in
// `data` (names, owner, real reply text, provenance).
export interface TimelineTurn {
  id: string;
  role: "user" | "agent" | "system" | "event";
  text: string;
  kind: string | null;
  data: Record<string, unknown>;
  seq: number;
}
export interface InquirySummary {
  inquiry: Inquiry;
  confirmed_facts: FactView[];
  open_questions: FactView[];
}
export interface Coverage {
  jurisdictions: string[];
  topics: string[];
  languages: string[];
  note: string;
}
export interface Mandate {
  id: string;
  goal: string;
  state: string;
  allowed_recipient_agent_ids: string[];
  allowed_message_types: string[];
  shareable_fact_keys: string[];
  max_messages: number;
}
export interface Thread {
  thread_id: string;
  initiator_agent_id: string;
  recipient_agent_id: string;
}
export interface PeerMessage {
  id: string;
  client_message_id: string;
  sender_agent_id: string;
  recipient_agent_id: string;
  message_type: string;
  purpose: string | null;
  provenance: string | null;
}
export interface ThreadView {
  thread_id: string;
  participants: string[];
  messages: PeerMessage[];
}
export interface Profile {
  id: string;
  agent_id: string;
  agent_type: string;
  display_name: string;
  jurisdictions: string[];
  practice_areas: string[];
  languages: string[];
  publication_state: string;
  verified: boolean;
}
export interface AgentConfig {
  id: string;
  profile_id: string;
  agent_id: string;
  version: number;
  status: string;
  display_name: string;
  approved_services: string;
  action_modes: string;
  content_hash?: string;
}

export interface SimulationScenario {
  name: string;
  expected: string;
  observed: string;
  ok: boolean;
  failed_checks: string[];
}

export interface CoverageRecord {
  id: string;
  config_id: string;
  config_hash: string;
  result: string; // passed | failed
  scenarios_total: number;
  scenarios_passed: number;
  scenarios: SimulationScenario[];
}
export interface RegistryAgent {
  agent_id: string;
  display_name: string;
  profile_id: string;
  owner_display_name: string;
  jurisdictions: string[];
  practice_areas: string[];
  verified: boolean;
}

export interface DisclosureRecipient {
  agent_id: string;
  display_name: string;
  agent_type: string;
  owner_display_name: string;
  verified: boolean;
  jurisdictions: string[];
  practice_areas: string[];
}

export interface DisclosureFact {
  key: string;
  value: string;
  confirmation_state: string;
}

export interface MandatePreview {
  preview_hash: string;
  grantee_agent_id: string;
  matter_id: string;
  goal: string;
  question: string;
  message_types: string[];
  recipients: DisclosureRecipient[];
  jurisdiction: string;
  shared_facts: DisclosureFact[];
  max_messages: number;
  max_hop_depth: number;
}
export interface SendAccepted {
  message_id: string;
  job_id: string | null;
  state: string;
}
export interface JobStatus {
  job_id: string;
  state: string; // queued | running | done | failed
  outcome: string | null; // answered | review_opened | declined | failed
  reply_message_id: string | null;
  review_opened: boolean;
  waiting_for_review: boolean;
  reply_text: string | null;
  provenance: string | null; // automated_under_policy | human_reviewed | human_authored
  responding_agent_display_name: string | null;
  responding_agent_type: string | null;
  responding_owner_display_name: string | null;
  reviewer_display_name: string | null;
  reason: string | null;
}
export interface ReviewItem {
  review_id: string;
  reviewer_agent_id: string;
  recipient_agent_id: string;
  draft_content: string;
  content_hash: string;
  state: string;
}

// Token provider: a component inside ClerkProvider registers a function that
// returns the current Clerk session token (or null when signed out). The API
// client never mints or reads tokens itself — there is no dev/fake token path.
type TokenProvider = () => Promise<string | null>;
let tokenProvider: TokenProvider | null = null;

export function setTokenProvider(provider: TokenProvider | null): void {
  tokenProvider = provider;
}

async function authToken(): Promise<string> {
  if (!tokenProvider) {
    throw new Error(
      "Authentication is not configured: no token provider registered."
    );
  }
  const token = await tokenProvider();
  if (!token) {
    throw new Error("Not signed in: no session token available.");
  }
  return token;
}

// Carries the HTTP status so callers can react to 412 (stale If-Match) etc.
export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(
  method: string,
  path: string,
  body?: unknown,
  extraHeaders?: Record<string, string>
): Promise<T> {
  const token = await authToken();
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...extraHeaders,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const problem = await res.json().catch(() => ({ message: res.statusText }));
    throw new ApiError(
      res.status,
      problem.message ?? `request failed (${res.status})`
    );
  }
  return res.json() as Promise<T>;
}
export const api = {
  coverage: () => req<Coverage>("GET", "/v1/coverage"),
  myAgent: () => req<MyAgent>("GET", "/v1/my-agent"),
  createInquiry: (body: Partial<Inquiry>) => req<Inquiry>("POST", "/v1/inquiries", body),
  summary: (id: string) => req<InquirySummary>("GET", `/v1/inquiries/${id}/summary`),
  addFact: (id: string, key: string, value: string, origin = "user_assertion") =>
    req<FactView>("POST", `/v1/inquiries/${id}/facts`, { key, value, origin }),
  listMatters: () => req<{ matters: MatterItem[] }>("GET", "/v1/inquiries"),
  timeline: (id: string) =>
    req<{ turns: TimelineTurn[] }>("GET", `/v1/inquiries/${id}/timeline`),
  confirmFact: (factId: string) =>
    req<FactView>("POST", `/v1/facts/${factId}/confirm`),
  rejectFact: (factId: string) =>
    req<FactView>("POST", `/v1/facts/${factId}/reject`),
  // A correction must carry the fact version it was based on (If-Match); the
  // server answers 412 when the fact changed since, 428 when it is missing.
  correctFact: (factId: string, newValue: string, version: number) =>
    req<FactView>(
      "PATCH",
      `/v1/facts/${factId}`,
      { new_value: newValue },
      { "If-Match": String(version) }
    ),
  setInquiryJurisdiction: (id: string, jurisdiction: string) =>
    req<Inquiry>("PATCH", `/v1/inquiries/${id}`, { jurisdiction }),
  ask: (id: string, message: string) =>
    req<AgentReply>("POST", `/v1/inquiries/${id}/messages`, { message }),
  previewMandate: (body: {
    grantee_agent_id: string;
    matter_id: string;
    goal: string;
    // The exact question the user wants asked, bound into the previewed/hashed
    // package. The send must carry exactly this question.
    question: string;
    recipient_agent_ids: string[];
    message_types: string[];
    requested_fact_keys: string[];
  }) => req<MandatePreview>("POST", "/v1/mandates/preview", body),
  grantMandate: (previewHash: string) =>
    req<Mandate>("POST", "/v1/mandates", { preview_hash: previewHash }),
  // The thread carries the matter so the server derives jurisdiction/category
  // from it and records network events on that matter timeline.
  openThread: (
    initiatorAgentId: string,
    recipientAgentId: string,
    matterId: string
  ) =>
    req<Thread>("POST", "/v1/agent-network/threads", {
      initiator_agent_id: initiatorAgentId,
      recipient_agent_id: recipientAgentId,
      matter_id: matterId,
    }),
  sendMessage: (
    actingAgentId: string,
    body: {
      thread_id: string;
      client_message_id: string;
      recipient_agent_id: string;
      message_type: string;
      purpose: string;
      // The plain question text the user confirmed in the preview. The server
      // refuses a question that differs from the mandate-bound one.
      payload: string;
      mandate_id: string;
      disclosed_fact_keys: string[];
    }
  ) =>
    req<SendAccepted>(
      "POST",
      `/v1/agent-network/messages?acting_agent_id=${actingAgentId}`,
      body
    ),
  jobStatus: (jobId: string) =>
    req<JobStatus>("GET", `/v1/agent-network/jobs/${jobId}`),
  agentRegistry: () =>
    req<{ agents: RegistryAgent[] }>("GET", "/v1/agent-registry"),
  thread: (threadId: string) =>
    req<ThreadView>("GET", `/v1/agent-network/threads/${threadId}`),
  createProfile: (body: {
    display_name: string;
    jurisdictions: string[];
    practice_areas: string[];
    languages: string[];
  }) => req<Profile>("POST", "/v1/profiles", body),
  submitVerificationEvidence: (profileId: string, evidenceReference: string) =>
    req<{ id: string; state: string }>(
      "POST",
      `/v1/profiles/${profileId}/verification`,
      { check_type: "bar_membership", evidence_reference: evidenceReference }
    ),
  myProfiles: () => req<Profile[]>("GET", "/v1/profiles/mine"),
  draftConfig: (
    profileId: string,
    body: {
      display_name: string;
      allowed_jurisdictions: string[];
      practice_areas: string[];
      approved_services: string;
      action_modes: string;
    }
  ) => req<AgentConfig>("POST", `/v1/agents/${profileId}/versions`, body),
  simulateConfig: (configId: string) =>
    req<CoverageRecord>("POST", `/v1/agents/configs/${configId}/simulate`),
  publishConfig: (configId: string) =>
    req<AgentConfig>("POST", `/v1/agents/configs/${configId}/publish`),
  reviewInbox: () =>
    req<{ reviews: ReviewItem[] }>("GET", "/v1/reviews/inbox"),
  approveReview: (reviewId: string, approvedContent: string) =>
    req<{ review_id: string; state: string; sent_message_id: string | null }>(
      "POST",
      `/v1/reviews/${reviewId}/approve`,
      { approved_content: approvedContent }
    ),
  rejectReview: (reviewId: string) =>
    req<{ review_id: string; state: string }>("POST", `/v1/reviews/${reviewId}/reject`),
};
// Poll a durable job until it settles. Processing happens in the worker, not
// in the HTTP request, so the UI waits on job state.
export async function waitForJob(
  jobId: string,
  { timeoutMs = 30000, intervalMs = 750 } = {}
): Promise<JobStatus> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const s = await api.jobStatus(jobId);
    if (s.state === "done" || s.state === "failed") return s;
    if (Date.now() > deadline) return s;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
}
