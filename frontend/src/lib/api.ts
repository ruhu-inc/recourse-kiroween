// Typed client for the Recourse backend. In dev, a local token stands in for a
// Clerk session so the UI is usable without a live Clerk tenant (mirrors the
// backend's dev-auth path). Production swaps this for a real Clerk JWT.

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
}

export interface AgentReply {
  text: string;
  model: string;
  is_legal_authority: boolean;
  confirmed_facts: FactView[];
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
}

export interface RegistryAgent {
  agent_id: string;
  display_name: string;
  profile_id: string;
  jurisdictions: string[];
  practice_areas: string[];
  verified: boolean;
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
}

export interface ReviewItem {
  review_id: string;
  reviewer_agent_id: string;
  recipient_agent_id: string;
  draft_content: string;
  content_hash: string;
  state: string;
}

// Dev token: an unsigned-ish HS256 JWT the backend accepts in development.
// NOTE: for the demo only. Replace with Clerk session token in production.
function devToken(sub: string): string {
  const header = btoa(JSON.stringify({ alg: "HS256", typ: "JWT" }));
  const payload = btoa(JSON.stringify({ sub }));
  // Signature is not verified in the backend dev path.
  return `${header}.${payload}.dev`;
}

const SUBJECT_KEY = "recourse.dev.subject";

export function currentSubject(): string {
  let sub = localStorage.getItem(SUBJECT_KEY);
  if (!sub) {
    sub = "user_" + Math.random().toString(36).slice(2, 12);
    localStorage.setItem(SUBJECT_KEY, sub);
  }
  return sub;
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${devToken(currentSubject())}`,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const problem = await res.json().catch(() => ({ message: res.statusText }));
    throw new Error(problem.message ?? `request failed (${res.status})`);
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
  correctFact: (factId: string, newValue: string) =>
    req<FactView>("PATCH", `/v1/facts/${factId}`, { new_value: newValue }),
  ask: (id: string, message: string, rememberAs?: string) =>
    req<AgentReply>("POST", `/v1/inquiries/${id}/messages`, {
      message,
      remember_as: rememberAs ?? null,
    }),
  grantMandate: (body: {
    grantee_agent_id: string;
    goal: string;
    allowed_recipient_agent_ids: string[];
    allowed_message_types: string[];
    shareable_fact_keys: string[];
  }) => req<Mandate>("POST", "/v1/mandates", body),
  openThread: (initiatorAgentId: string, recipientAgentId: string) =>
    req<Thread>("POST", "/v1/agent-network/threads", {
      initiator_agent_id: initiatorAgentId,
      recipient_agent_id: recipientAgentId,
    }),
  sendMessage: (
    actingAgentId: string,
    body: {
      thread_id: string;
      client_message_id: string;
      recipient_agent_id: string;
      message_type: string;
      purpose: string;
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
