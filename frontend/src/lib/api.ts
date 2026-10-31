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

export interface DemoFirm {
  agent_id: string;
  display_name: string;
  verification_state: string;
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
    req<PeerMessage>(
      "POST",
      `/v1/agent-network/messages?acting_agent_id=${actingAgentId}`,
      body
    ),
  thread: (threadId: string) =>
    req<ThreadView>("GET", `/v1/agent-network/threads/${threadId}`),
  seedDemoFirms: () =>
    req<{ firms: DemoFirm[]; note: string }>("POST", "/v1/demo/firms"),
  firmReply: (body: {
    thread_id: string;
    firm_agent_id: string;
    client_message_id: string;
    kind: "service_information" | "review_request";
    purpose: string;
    substantive_content?: string;
  }) =>
    req<{
      message: PeerMessage | null;
      review_gate: { review_id: string; state: string; content_hash: string } | null;
    }>("POST", "/v1/demo/firm-reply", body),
};
