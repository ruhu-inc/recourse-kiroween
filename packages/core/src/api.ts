// Typed client for the Recourse backend. Every request carries a real Clerk
// session token (RS256), fetched via the registered token provider. There is no
// development or fake-token path: if no token is available the request is
// refused client-side rather than sent unauthenticated.
export interface MyAgent {
  agent_id: string;
  agent_type: string;
  display_name: string;
  status: string;
  // How the person chose their agent to look; null until they pick one.
  appearance?: { style: string; color: string; shape?: string } | null;
}
export interface Inquiry {
  id: string;
  jurisdiction: string | null;
  topic: string | null;
  conversation_language: string;
  desired_outcome: string | null;
  status: string;
  revision: number;
  // The owner's own name for the chat, when they gave one.
  title?: string | null;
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
export interface ConversationRequest {
  request_id: string;
  client_request_id: string;
  user_turn_id: string;
  task_id: string;
  job_id: string;
  state: string;
  task_state: string;
  dispatch_state: string;
  reason: string | null;
  reply: AgentReply | null;
}

export interface MatterItem {
  id: string;
  topic: string | null;
  jurisdiction: string | null;
  status: string;
  // The start of the first message; absent before one is sent or once forgotten.
  preview?: string | null;
  // The owner's own name for the chat, when they gave one.
  title?: string | null;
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
  // When it was said (ISO 8601). Older servers may omit it.
  created_at?: string | null;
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
  public_api_jurisdictions?: string[];
  grounded_jurisdictions?: string[];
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
  // Your own words, returned only to you.
  own_text?: string | null;
}
export interface ThreadView {
  thread_id: string;
  participants: string[];
  messages: PeerMessage[];
}
export interface Profile {
  organisation_id?: string | null;
  id: string;
  agent_id: string;
  agent_type: string;
  display_name: string;
  jurisdictions: string[];
  practice_areas: string[];
  languages: string[];
  publication_state: string;
  verified: boolean;
  // The latest verification check and when its evidence was sent (owner views).
  verification_status?: "none" | "pending" | "verified" | "rejected" | "revoked" | string;
  verification_submitted_at?: string | null;
  // docs/14: active once published, pending (held for a while) for a draft.
  handle?: string | null;
  handle_state?: "pending" | "active" | null;
  handle_expires_at?: string | null;
  handle_rename_after?: string | null;
  // Owner pause keeps the configuration and handle; operator suspension blocks resume.
  paused_at?: string | null;
  suspended_at?: string | null;
  suspension_reason?: string | null;
}
export interface HandleCheck {
  handle: string; available: boolean;
  reason: "invalid_format" | "reserved" | "taken" | "too_similar" | "limit_reached" | "firm_prefix" | null;
  message: string | null; similar_to: string | null; suggestions: string[];
}
export interface HandleResolution {
  handle: string; status: "active" | "moved" | "unavailable"; moved_to: string | null;
  agent_id: string | null; profile_id: string | null; display_name: string | null;
  agent_type: string | null; verified: boolean | null;
  // "firm" for a firm handle or a verified domain, with the firm's listed agents.
  kind?: "agent" | "firm";
  organisation_id?: string | null; firm_name?: string | null; firm_handle?: string | null;
  domains?: string[];
  agents?: { agent_id: string; profile_id: string; handle: string; display_name: string; agent_type: string; verified: boolean }[];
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
  requirement_id?: string;
  meaning?: string;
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
  // "lawyer" or "firm"; older servers leave it out.
  agent_type?: string;
  handle?: string | null;
  // The agent's firm handle and the domains the firm has shown it controls.
  firm_handle?: string | null;
  domains?: string[];
}

// How the person uses Recourse, recorded on their account. It shapes the app
// and grants nothing; `has_practice` is true once they own a professional profile.
export interface AccountView {
  account_role: "personal" | "professional" | null; has_practice: boolean; is_operator?: boolean;
  is_guest?: boolean;
  // The interface language the person chose (.kiro/drafts/multilingual).
  preferred_language?: string;
  // Languages the agent can chat and translate in (chat-ready).
  chat_languages?: string[];
  // The person's own handle, without the @ (D54). Only they ever see it.
  handle?: string | null;
  // When the handle may next be changed; null when it may be changed now.
  handle_rename_after?: string | null;
}

// A translation of text on the person's screen (.kiro/drafts/multilingual R11).
export interface TranslationView {
  id: string;
  state: "queued" | "running" | "done" | "failed";
  target_language: string;
  source_language: string | null;
  text: string | null;
  same_language: boolean;
  error_code: string | null;
}

export interface DeviceRegistration {
  id: string;
  platform: "ios" | "android";
  app_version: string;
  created_at?: string;
}

export interface AccountDeletionRetentionItem {
  record_class: string;
  action: "deleted" | "retained";
  reason: string;
}

export interface AccountDeletionResponse {
  id: string;
  state: "queued" | "pending" | "completed";
  requested_at: string;
  retention_summary?: AccountDeletionRetentionItem[];
}

// A suggested lawyer or firm agent, with the plain reasons it was suggested.
export interface LawyerMatch extends RegistryAgent { reasons: string[] }
export interface LawyerMatches {
  matches: LawyerMatch[];
  matter_id: string | null; matter_topic: string | null; matter_jurisdiction: string | null;
  query: string;
}

export interface DisclosureRecipient {
  agent_id: string;
  display_name: string;
  agent_type: string;
  owner_display_name: string;
  verified: boolean;
  jurisdictions: string[];
  practice_areas: string[];
  handle?: string | null;
  firm_handle?: string | null;
  domains?: string[];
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
  max_tokens: number;
  max_model_calls: number;
  max_cost_usd_nanos: number;
}
export interface SendAccepted {
  disclosure_id?: string | null;
  task_id?: string | null;
  message_id: string | null;
  job_id: string | null;
  state: string;
}
export interface JobStatus {
  job_id: string;
  state: string; // queued | running | done | failed
  outcome: string | null; // answered | review_opened | prepared_private | held_for_human | human_answered | declined | failed
  reply_message_id: string | null;
  review_opened: boolean;
  waiting_for_review: boolean;
  human_control?: boolean;
  reply_text: string | null;
  provenance: string | null; // automated_under_policy | human_reviewed | human_authored
  responding_agent_display_name: string | null;
  responding_agent_type: string | null;
  responding_owner_display_name: string | null;
  reviewer_display_name: string | null;
  reason: string | null;
}
export interface ReviewItem {
  approved_reply_scope?: string | null;
  review_id: string;
  reviewer_agent_id: string;
  recipient_agent_id: string;
  draft_content: string | null;
  content_hash: string | null;
  content_available: boolean;
  hold_reason: string | null;
  state: string;
  // What the enquirer asked, when still readable.
  subject?: string | null;
}

export interface PrivateDraftItem {
  review_id: string; reviewer_agent_id: string; draft_content: string; content_hash: string;
}
export interface NetworkingProfile { id: string; display_name: string; available: boolean }
export interface ProfessionalConnection {
  id: string; revision: number; state: "pending" | "accepted" | "declined" | "blocked";
  peer_profile_id: string; peer_display_name: string;
  direction: "incoming" | "outgoing" | "none"; blocked_by_you: boolean;
  can_request: boolean; can_respond: boolean;
}
export interface ConnectionDirectoryItem {
  id: string; display_name: string; connection: ProfessionalConnection | null; can_request: boolean;
}
export interface ConnectionAction {
  operation_id: string; actor_profile_id: string; peer_profile_id: string;
  action: "request" | "accept" | "decline" | "block"; expected_revision: number;
  connection_id?: string;
}

export interface HumanConversation {
  review_id: string | null;
  thread_id: string;
  // The firm's own receiving agent in this conversation.
  recipient_agent_id?: string;
  mode: "agent" | "human";
  revision: number;
  controller_display_name: string | null;
  controlled_by_you: boolean;
  exchange_hash: string;
  originating_message_id: string;
  can_reply: boolean;
  approved_reply_scope?: string | null;
  // What the conversation is about, in the enquirer's words (while readable).
  subject?: string | null;
  // The agent's prepared draft for the latest unanswered request: a starting
  // point for a firm member's own reply after taking over. Sending it is still
  // the member's own reply.
  prepared_draft?: string | null;
  // Files or excerpts the person currently shares with this firm agent.
  shared_documents?: Array<{
    matter_id: string; purpose: string; package_hash: string; package_revision: number;
    file_ids: string[]; excerpt_ids: string[];
  }>;
  messages: Array<{
    id: string; role: "client" | "professional"; text: string;
    provenance: string | null; author_display_name: string | null;
  }>;
  before_message_id: string | null;
}

// A conversation in the professional's lists: the receiving agent, the last
// activity and, while the request is still readable, what the enquirer asked.
export interface ConversationListItem {
  thread_id: string;
  subject?: string | null;
  agent_display_name?: string;
  agent_handle?: string | null;
  updated_at?: string;
}

export interface HumanControlRequest {
  operation_id: string;
  action: "takeover" | "human_reply" | "resume";
  expected_revision: number;
  exchange_hash: string;
  originating_message_id: string;
  text: string;
  reply_scope?: string;
}
// Non-substantive reply scopes. The server holds the real allowlist and gates
// substantive scopes behind a current cleared conflict screening and an active
// exact client disclosure consent (`screening_required`).
export const REPLY_SCOPES: Array<{ id: string; label: string }> = [
  { id: "service_information", label: "Service information" },
  { id: "scheduling", label: "Scheduling" },
  { id: "intake_question", label: "Intake question" },
];
export const SUBSTANTIVE_UNAVAILABLE =
  "You can approve information, scheduling and intake replies here. Legal advice needs a cleared conflict check and the client's exact consent first.";

// Token provider: a component inside ClerkProvider registers a function that
// returns the current Clerk session token (or null when signed out). The API
// client never mints or reads tokens itself — there is no dev/fake token path.
type TokenProvider = () => Promise<string | null>;
let tokenProvider: TokenProvider | null = null;

export function setTokenProvider(provider: TokenProvider | null): void {
  tokenProvider = provider;
}

// Where the API lives. The web app is served from the same origin as the API
// (Firebase Hosting rewrites /v1), so it leaves this empty and paths stay
// relative. The mobile apps set the full origin, e.g. https://getrecourse.tech.
let apiBaseUrl = "";

export function setApiBaseUrl(url: string): void {
  apiBaseUrl = url.replace(/\/+$/, "");
}

// The full URL for an API path ("/v1/..."), for callers that fetch directly.
export function apiUrl(path: string): string {
  return apiBaseUrl + path;
}

// The current session token, or an error when signed out. For callers that
// make their own requests (uploads, guest hand-over) instead of using req().
export async function sessionToken(): Promise<string> {
  return authToken();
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
  // The server's stable problem code ("sign_in_required", ...) and, for the
  // sign-in cases, why ("free_replies_used", "account_needed").
  code: string | null;
  reason: string | null;
  params: Record<string, string | number> | null;
  constructor(
    status: number,
    message: string,
    code: string | null = null,
    reason: string | null = null,
    params: Record<string, string | number> | null = null,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.reason = reason;
    this.params = params;
  }
}

// Builds the ApiError for a failed response from its problem body.
async function problemError(res: Response, fallback: string): Promise<ApiError> {
  const problem = await res.json().catch(() => ({ message: res.statusText }));
  const body = (problem && typeof problem === "object" && "detail" in problem && typeof problem.detail === "object")
    ? problem.detail : problem;
  const rawParams = body && typeof body === "object" && "params" in body && body.params && typeof body.params === "object"
    ? Object.fromEntries(
        Object.entries(body.params as Record<string, unknown>)
          .filter(([, v]) => typeof v === "string" || typeof v === "number") as [string, string | number][],
      )
    : null;
  return new ApiError(res.status, body?.message ?? fallback,
    typeof body?.code === "string" ? body.code : null,
    typeof body?.reason === "string" ? body.reason : null,
    rawParams && Object.keys(rawParams).length > 0 ? rawParams : null);
}

// True when the server answered that this needs an account (a guest hit a limit
// or an action that only accounts can take).
export function isSignInRequired(error: unknown): error is ApiError {
  // By shape, not class: guest-session errors come from a separate helper.
  return typeof error === "object" && error !== null
    && (error as { code?: unknown }).code === "sign_in_required";
}

export async function req<T>(
  method: string,
  path: string,
  body?: unknown,
  extraHeaders?: Record<string, string>,
  signal?: AbortSignal,
): Promise<T> {
  const token = await authToken();
  const res = await fetch(apiUrl(path), {
    method,
    signal,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      ...extraHeaders,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw await problemError(res, `request failed (${res.status})`);
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export async function reqRaw(
  method: string,
  path: string,
  extraHeaders?: Record<string, string>,
  signal?: AbortSignal,
): Promise<Response> {
  const token = await authToken();
  const res = await fetch(apiUrl(path), {
    method,
    signal,
    cache: "no-store",
    headers: {
      Authorization: `Bearer ${token}`,
      ...extraHeaders,
    },
  });
  if (!res.ok) throw await problemError(res, `request failed (${res.status})`);
  return res;
}
// Uploads a file as the raw request body; its type is declared in Content-Type
// and checked again by the server against the file's own bytes. When an
// idempotencyKey is supplied, retries after a dropped connection reuse it.
async function upload<T>(
  path: string,
  file: Blob,
  options?: { idempotencyKey?: string; contentType?: string },
): Promise<T> {
  const token = await authToken();
  const headers: Record<string, string> = {
    "Content-Type": options?.contentType || file.type || "application/octet-stream",
    Authorization: `Bearer ${token}`,
  };
  if (options?.idempotencyKey) {
    headers["Idempotency-Key"] = options.idempotencyKey;
  }
  const res = await fetch(apiUrl(path), {
    method: "POST",
    cache: "no-store",
    headers,
    body: file,
  });
  if (!res.ok) throw await problemError(res, `upload failed (${res.status})`);
  return res.json() as Promise<T>;
}

// Private documents on a matter (contracts, letters, photos of paperwork). The
// server never stores the file name, so the app keeps it on this device only.
export type DocumentState = "uploading" | "quarantined" | "scanning" | "extracting"
  | "needs_confirmation" | "ready" | "partial" | "rejected" | "failed";
export interface DocumentVersionView {
  id: string; state: DocumentState; state_reason: string | null; detected_type: string | null;
  size_bytes: number; page_count: number | null; uploaded_at: string | null; superseded: boolean;
  model_eligible: boolean;
  extraction: { status: string; whole_document_coverage: boolean; missing_pages: number[] | null } | null;
}
export interface MatterDocument {
  id: string; matter_id: string; state: string; revision: number;
  current_version_id: string | null; versions: DocumentVersionView[];
}
export interface DocumentTextAnchor {
  anchor_id: string; start: number; end: number;
  page: number | null; printed_page_label: string | null;
  // False when the point lies past the end of a cut-short text.
  in_text: boolean;
}
export interface DocumentText {
  document_id: string; version_id: string; page_count: number | null;
  text: string; truncated: boolean; anchors: DocumentTextAnchor[]; ocr_unverified: boolean;
}
export interface DocumentFact {
  id: string; anchor_id: string | null; assertion: string; assertion_kind: string;
  state: string; uncertainty: string | null; revision: number;
}
export const ACCEPTED_DOCUMENT_TYPES = ".pdf,.docx,.png,.jpg,.jpeg,application/pdf," +
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document,image/png,image/jpeg";
// Said on the attach button and when a dropped file is turned away. 20 MB is
// the backend's default document limit (DocumentSettings.max_file_bytes).
export const ACCEPTED_DOCUMENT_HINT = "PDF, Word (.docx), PNG or JPEG, up to 20 MB each";
export function isAcceptedDocument(file: Pick<File, "name" | "type">): boolean {
  const accepted = ACCEPTED_DOCUMENT_TYPES.split(",");
  const dot = file.name.lastIndexOf(".");
  const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
  return (ext !== "" && accepted.includes(ext)) || (file.type !== "" && accepted.includes(file.type));
}

export interface HeldDisclosure {
  sent: boolean;
  id: string; recipient_agent_id: string; recipient_name: string; package_hash: string;
  screening_id: string | null; screening_revision: number | null; status: string;
  package: {purpose: string; message_type: string; content: {question: string; facts: Record<string, string>}};
}
interface Party {name: string; role: string}
interface ScreeningPreview {package_hash: string; shared: {purpose: string; parties: Party[]}}
interface ScreeningEntry {id: string; state: string; revision: number}

export const api = {
  disclosures: (matter: string) => req<{disclosures: HeldDisclosure[]}>("GET", `/v1/inquiries/${matter}/disclosures`),
  approveDisclosure: (row: HeldDisclosure, scope: string) =>
    req<SendAccepted>("POST", `/v1/disclosures/${row.id}/approve`, {
      package_hash: row.package_hash, screening_id: row.screening_id,
      screening_revision: row.screening_revision, reply_scope: scope || null,
    }),
  revokeDisclosure: (id: string) => req("POST", `/v1/disclosures/${id}/revoke`),
  previewScreening: (matter: string, recipient: string, parties: Party[]) =>
    req<ScreeningPreview>("POST", `/v1/inquiries/${matter}/conflict-screenings/preview`, {recipient_agent_id: recipient, parties}),
  requestScreening: (matter: string, recipient: string, preview: ScreeningPreview) =>
    req("POST", `/v1/inquiries/${matter}/conflict-screenings`, {recipient_agent_id: recipient,
      parties: preview.shared.parties, package_hash: preview.package_hash, client_request_id: crypto.randomUUID()}),
  screeningInbox: () => req<{screenings: ScreeningEntry[]}>("GET", "/v1/conflict-screenings/inbox"),
  screeningDetail: (id: string) => req<ScreeningEntry & {package: {purpose: string; parties: [string, string][]}}>("GET", `/v1/conflict-screenings/${id}`),
  decideScreening: (row: ScreeningEntry, decision: string, reason_code?: string) =>
    req("POST", `/v1/conflict-screenings/${row.id}/decisions`, {decision, reason_code,
      expected_revision: row.revision, operation_id: crypto.randomUUID()}),
  firms: () => req<{user_id: string; permissions: string[]; firms: Firm[]}>("GET", "/v1/professional/firms"),
  createFirm: (name: string) => req<Firm>("POST", "/v1/professional/firms", {name}),
  claimFirmHandle: (id: string, handle: string, expectedRevision?: number) =>
    req<Firm>("PUT", `/v1/professional/firms/${id}/handle`, {handle, expected_revision: expectedRevision}),
  firmDomains: (id: string) => req<{domains: FirmDomain[]}>("GET", `/v1/professional/firms/${id}/domains`),
  addFirmDomain: (id: string, domain: string) =>
    req<FirmDomain>("POST", `/v1/professional/firms/${id}/domains`, {domain}),
  checkFirmDomain: (id: string, domainId: string) =>
    req<FirmDomain>("POST", `/v1/professional/firms/${id}/domains/${domainId}/check`),
  removeFirmDomain: (id: string, domainId: string) =>
    req<void>("DELETE", `/v1/professional/firms/${id}/domains/${domainId}`),
  team: (id: string) => req<{members: TeamMember[]}>("GET", `/v1/professional/firms/${id}/members`),
  // Inviting colleagues by email. Only the invited, verified email can accept.
  inviteColleague: (id: string, body: { email: string; permissions: string[] }) =>
    req<FirmInvitation>("POST", `/v1/professional/firms/${id}/invitations`, body),
  firmInvitations: (id: string) =>
    req<{ invitations: FirmInvitation[]; email_enabled: boolean }>("GET", `/v1/professional/firms/${id}/invitations`),
  resendInvitation: (id: string, invitationId: string) =>
    req<FirmInvitation>("POST", `/v1/professional/firms/${id}/invitations/${invitationId}/resend`),
  revokeInvitation: (id: string, invitationId: string) =>
    req<FirmInvitation>("POST", `/v1/professional/firms/${id}/invitations/${invitationId}/revoke`),
  myInvitations: () =>
    req<{ invitations: ReceivedInvitation[]; email_verified: boolean }>("GET", "/v1/professional/invitations/mine"),
  acceptInvitation: (invitationId: string) =>
    req<{ organisation_id: string; firm_name: string | null; already_member: boolean }>(
      "POST", `/v1/professional/invitations/${encodeURIComponent(invitationId)}/accept`),
  setTeamMember: (id: string, member: TeamMember) => req<{revision: number}>("PUT",
    `/v1/professional/firms/${id}/members/${encodeURIComponent(member.user_id)}`,
    {permissions: member.permissions, active: member.active, expected_revision: member.revision}),
  generateBuilder: (id: string, body: {expected_revision: number; operation_id: string; message: string; max_tokens: number; max_model_calls: number; max_cost_usd_nanos: number}) =>
    req<{generation_id:string;job_id:string;task_id:string;state:string}>("POST", `/v1/professional/profiles/${id}/builder/generations`, body),
  cancelBuilderGeneration: (id:string, generationId:string) => req<{state:string}>("POST",
    `/v1/professional/profiles/${id}/builder/generations/${generationId}/cancel`),
  builderGeneration: (id:string, generationId:string) => req<{state:string;reason:string|null;task_state:string}>("GET",
    `/v1/professional/profiles/${id}/builder/generations/${generationId}`),
  // A private test reply from the builder's Test tab: model-written under the
  // draft, budgeted like a builder message, never sent to anyone.
  startBuilderTest: (id: string, body: BuilderTestRequest) =>
    req<{generation_id:string;job_id:string;state:string}>("POST", `/v1/professional/profiles/${id}/builder/test-replies`, body),
  builderTest: (id: string, generationId: string) => req<BuilderTestStatus>("GET",
    `/v1/professional/profiles/${id}/builder/test-replies/${generationId}`),
  cancelBuilderTest: (id: string, generationId: string) => req<{state:string}>("POST",
    `/v1/professional/profiles/${id}/builder/test-replies/${generationId}/cancel`),
  pauseProfile: (id: string) =>
    req<Profile>("POST", `/v1/profiles/${encodeURIComponent(id)}/pause`),
  resumeProfile: (id: string) =>
    req<Profile>("POST", `/v1/profiles/${encodeURIComponent(id)}/resume`),
  builder: (id: string) => req<BuilderView>("GET", `/v1/professional/profiles/${id}/builder`),
  builderAction: (id: string, body: BuilderAction) => req<BuilderView>("POST",
    `/v1/professional/profiles/${id}/builder`, body),
  coverage: () => req<Coverage>("GET", "/v1/coverage"),
  myAgent: () => req<MyAgent>("GET", "/v1/my-agent"),
  setAgentAppearance: (appearance: { style: string; color: string; shape: string }) =>
    req<MyAgent>("PUT", "/v1/my-agent/appearance", appearance),
  // Only the owner sees the name; an empty one goes back to the default.
  setAgentName: (displayName: string) =>
    req<MyAgent>("PUT", "/v1/my-agent/name", { display_name: displayName }),
  // The owner's own name for a chat; empty clears it. Never sent to a lawyer.
  renameMatter: (id: string, title: string) =>
    req<Inquiry>("PUT", `/v1/inquiries/${encodeURIComponent(id)}/title`, { title }),
  createInquiry: (body: Partial<Inquiry>) => req<Inquiry>("POST", "/v1/inquiries", body),
  summary: (id: string) => req<InquirySummary>("GET", `/v1/inquiries/${id}/summary`),
  addFact: (id: string, key: string, value: string, origin = "user_assertion") =>
    req<FactView>("POST", `/v1/inquiries/${id}/facts`, { key, value, origin }),
  listMatters: () => req<{ matters: MatterItem[] }>("GET", "/v1/inquiries"),
  uploadDocument: (
    matterId: string,
    file: Blob,
    options?: { idempotencyKey?: string; contentType?: string },
  ) =>
    upload<{ document: MatterDocument; deduplicated: boolean }>(
      `/v1/matters/${matterId}/documents`,
      file,
      options,
    ),
  listDocuments: (matterId: string) =>
    req<{ documents: MatterDocument[] }>("GET", `/v1/matters/${matterId}/documents`),
  documentFacts: (matterId: string, documentId: string) =>
    req<{ facts: DocumentFact[] }>("GET", `/v1/matters/${matterId}/documents/${documentId}/facts`),
  // The owner's own document text, with where each found point sits.
  documentText: (matterId: string, documentId: string) =>
    req<DocumentText>("GET", `/v1/matters/${matterId}/documents/${documentId}/text`),
  decideDocumentFact: (matterId: string, factId: string, decision: "confirm" | "reject") =>
    req<DocumentFact>("POST", `/v1/matters/${matterId}/document-facts/${factId}/${decision}`),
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
  ask: (id: string, message: string, clientRequestId: string) =>
    req<ConversationRequest>("POST", `/v1/inquiries/${id}/messages`, {
      message, client_request_id: clientRequestId,
    }),
  conversationRequests: (id: string) =>
    req<ConversationRequest[]>("GET", `/v1/inquiries/${id}/requests`),
  conversationRequest: (id: string, requestId: string) =>
    req<ConversationRequest>("GET", `/v1/inquiries/${id}/requests/${requestId}`),
  // Run a failed reply again for the same message, without sending it again.
  // `expectedTaskId` is the failed attempt's task: a repeat is a no-op.
  rerunReply: (id: string, requestId: string, expectedTaskId: string) =>
    req<ConversationRequest>("POST", `/v1/inquiries/${id}/requests/${requestId}/rerun`, {
      expected_task_id: expectedTaskId,
    }),
  controlTask: (taskId: string, action: "pause" | "resume" | "cancel") =>
    req<unknown>("POST", `/v1/agent-tasks/${taskId}/${action}`),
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
  account: () => req<AccountView>("GET", "/v1/account"),
  setAccountRole: (role: "personal" | "professional") =>
    req<AccountView>("PUT", "/v1/account/role", { account_role: role }),
  setAccountHandle: (handle: string) =>
    req<AccountView>("PUT", "/v1/account/handle", { handle }),
  setAccountLanguage: (language: string) =>
    req<AccountView>("PUT", "/v1/account/language", { language }),
  registerDevice: (body: { platform: "ios" | "android"; token: string; app_version: string }) =>
    req<DeviceRegistration>("POST", "/v1/devices", body),
  unregisterDevice: (deviceId: string) =>
    req<void>("DELETE", `/v1/devices/${encodeURIComponent(deviceId)}`),
  requestAccountDeletion: (body: { client_request_id: string; confirmation: string }) =>
    req<AccountDeletionResponse>("POST", "/v1/account/deletion", body),
  translate: (body: { matter_id: string; text: string; target_language: string; client_request_id: string }) =>
    req<TranslationView>("POST", "/v1/translations", body),
  translation: (id: string) => req<TranslationView>("GET", `/v1/translations/${encodeURIComponent(id)}`),
  lawyerMatches: (matterId: string | null, q = "") => {
    const params = new URLSearchParams();
    if (matterId) params.set("matter_id", matterId);
    if (q.trim()) params.set("q", q.trim());
    return req<LawyerMatches>("GET", `/v1/lawyer-matches?${params}`);
  },
  agentRegistry: () =>
    req<{ agents: RegistryAgent[] }>("GET", "/v1/agent-registry"),
  thread: (threadId: string) =>
    req<ThreadView>("GET", `/v1/agent-network/threads/${threadId}`),
  createProfile: (body: {
    organisation_id?: string;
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
  // With `account`, checks a handle for the person themself: their current and
  // previous handles count as available (identity Requirement 22.9).
  checkHandle: (handle: string, profileId?: string | null, signal?: AbortSignal, organisationId?: string | null,
    account?: boolean) => {
    const params = new URLSearchParams({ handle });
    if (account) params.set("account", "true");
    else if (profileId) params.set("profile_id", profileId);
    else if (organisationId) params.set("organisation_id", organisationId);
    return req<HandleCheck>("GET", `/v1/handles/check?${params}`, undefined, undefined, signal);
  },
  claimHandle: (profileId: string, handle: string) =>
    req<Profile>("PUT", `/v1/profiles/${profileId}/handle`, { handle }),
  resolveHandle: (handle: string) =>
    req<HandleResolution>("GET", `/v1/handles/${encodeURIComponent(handle.replace(/^@/, ""))}`),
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
    req<{ reviews: ReviewItem[]; private_drafts?: PrivateDraftItem[] }>("GET", "/v1/reviews/inbox"),
  networkingProfiles: () => req<NetworkingProfile[]>("GET", "/v1/connections/profiles"),
  connections: (profileId: string, before?: string) => req<{
    connections: ProfessionalConnection[]; before: string | null;
  }>("GET", `/v1/connections?profile_id=${encodeURIComponent(profileId)}` +
    (before ? `&before=${encodeURIComponent(before)}` : "")),
  connectionDirectory: (profileId: string, query: string, after?: string) => req<{
    profiles: ConnectionDirectoryItem[]; after: string | null;
  }>("GET", `/v1/connections/discover?profile_id=${encodeURIComponent(profileId)}&q=${encodeURIComponent(query)}` +
    (after ? `&after=${encodeURIComponent(after)}` : "")),
  connectionAction: (command: ConnectionAction) => {
    const { connection_id, peer_profile_id, ...body } = command;
    return req<{ command_id: string; committed_revision: number; replayed: boolean;
      connection: ProfessionalConnection }>("POST", connection_id
      ? `/v1/connections/${connection_id}/respond` : "/v1/connections",
      connection_id ? body : { ...body, peer_profile_id });
  },
  approveReview: (reviewId: string, approvedContent: string, replyScope: string) =>
    req<{ review_id: string; state: string; sent_message_id: string | null }>(
      "POST",
      `/v1/reviews/${reviewId}/approve`,
      { approved_content: approvedContent, reply_scope: replyScope }
    ),
  rejectReview: (reviewId: string) =>
    req<{ review_id: string; state: string }>("POST", `/v1/reviews/${reviewId}/reject`),
  humanConversations: () => req<{ conversations: Array<ConversationListItem & { review_id: string | null }> }>(
    "GET", "/v1/human-conversations"),
  professionalConversations: () => req<{ conversations: ConversationListItem[] }>(
    "GET", "/v1/professional-conversations"),
  professionalConversation: (threadId: string, before?: string) => req<HumanConversation>(
    "GET", `/v1/professional-conversations/${threadId}` +
    (before ? `?before=${encodeURIComponent(before)}` : "")),
  controlProfessionalConversation: (threadId: string, body: HumanControlRequest) => req<{
    action: string; control_revision: number; sent_message_id: string | null;
  }>("POST", `/v1/professional-conversations/${threadId}`, body),
  humanConversation: (reviewId: string, before?: string) => req<HumanConversation>(
    "GET", `/v1/reviews/${reviewId}/conversation` +
    (before ? `?before=${encodeURIComponent(before)}` : "")),
  controlConversation: (reviewId: string, body: HumanControlRequest) => req<{
    action: string; control_revision: number; sent_message_id: string | null;
  }>("POST", `/v1/reviews/${reviewId}/conversation`, body),
  listNotifications: (afterId?: string, limit?: number) => {
    const params = new URLSearchParams();
    if (afterId) params.set("after_id", afterId);
    if (limit !== undefined) params.set("limit", String(limit));
    const q = params.toString();
    return req<NotificationListResponse>("GET", `/v1/notifications${q ? `?${q}` : ""}`);
  },
  markNotificationRead: (notificationId: string) =>
    req<NotificationReadResponse>("POST", `/v1/notifications/${encodeURIComponent(notificationId)}/read`),
  createReviewScope: (matterId: string, body: CreateReviewScopeRequest) =>
    req<{ review_scope: ReviewScope }>("POST", `/v1/matters/${matterId}/review-scopes`, body),
  listReviewScopes: (matterId: string) =>
    req<{ review_scopes: ReviewScope[] }>("GET", `/v1/matters/${matterId}/review-scopes`),
  inspectAnchor: (matterId: string, anchorId: string) =>
    req<{ anchor: AnchorInspection }>(
      "GET",
      `/v1/matters/${matterId}/anchors/${encodeURIComponent(anchorId)}`,
    ),
  startResearch: (matterId: string, body: StartResearchRequest) =>
    req<{ plan_id: string; job_id: string; state: string }>(
      "POST",
      `/v1/matters/${matterId}/research`,
      body,
    ),
  previewConflictScreening: (matterId: string, body: ScreeningPreviewRequest) =>
    req<ScreeningPreviewResponse>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/conflict-screenings/preview`,
      body,
    ),
  createConflictScreening: (matterId: string, body: ScreeningCreateRequest) =>
    req<ClientScreeningView>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/conflict-screenings`,
      body,
    ),
  listMatterScreenings: (matterId: string) =>
    req<{ screenings: ClientScreeningView[] }>(
      "GET",
      `/v1/inquiries/${encodeURIComponent(matterId)}/conflict-screenings`,
    ),
  withdrawScreening: (screeningId: string, operationId: string) =>
    req<ClientScreeningView>(
      "POST",
      `/v1/conflict-screenings/${encodeURIComponent(screeningId)}/withdraw`,
      { operation_id: operationId },
    ),
  listConflictScreeningInbox: (limit = 50) =>
    req<{ screenings: ScreenerInboxItem[] }>(
      "GET",
      `/v1/conflict-screenings/inbox?limit=${encodeURIComponent(String(limit))}`,
    ),
  getScreening: (screeningId: string) =>
    req<ScreenerScreeningDetail | ClientScreeningView>(
      "GET",
      `/v1/conflict-screenings/${encodeURIComponent(screeningId)}`,
    ),

  recordScreeningDecision: (screeningId: string, body: ScreeningDecisionRequest) =>
    req<ScreeningDecisionResponse>(
      "POST",
      `/v1/conflict-screenings/${encodeURIComponent(screeningId)}/decisions`,
      body,
    ),
  previewSubstantiveConsent: (matterId: string, body: SubstantiveConsentPreviewRequest) =>
    req<SubstantiveConsentPreviewResponse>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/substantive-consents/preview`,
      body,
    ),
  createSubstantiveConsent: (matterId: string, body: SubstantiveConsentCreateRequest) =>
    req<SubstantiveConsentRecord>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/substantive-consents`,
      body,
    ),
  revokeSubstantiveConsent: (consentId: string) =>
    req<{ id: string; revoked_at: string }>(
      "POST",
      `/v1/substantive-consents/${encodeURIComponent(consentId)}/revoke`,
    ),
  // Long-term memory: inspect, correct, dispute, keep, forget; cross-session toggle.
  memories: (opts: { matterId?: string; memoryClass?: MemoryClass; includeHistory?: boolean } = {}) => {
    const params = new URLSearchParams();
    if (opts.matterId) params.set("matter_id", opts.matterId);
    if (opts.memoryClass) params.set("memory_class", opts.memoryClass);
    if (opts.includeHistory === false) params.set("include_history", "false");
    const query = params.toString();
    return req<MemoryList>("GET", `/v1/my-agent/memories${query ? `?${query}` : ""}`);
  },
  rememberPreference: (key: string, value: string, sensitivity: MemoryItem["sensitivity"] = "ordinary") =>
    req<MemoryItem>("POST", "/v1/my-agent/memories", { key, value, sensitivity }),
  correctMemory: (item: Pick<MemoryItem, "id" | "revision">, newValue: string) =>
    req<MemoryItem>("POST", `/v1/my-agent/memories/${encodeURIComponent(item.id)}/corrections`,
      { new_value: newValue }, { "If-Match": String(item.revision) }),
  disputeMemory: (id: string) =>
    req<MemoryItem>("POST", `/v1/my-agent/memories/${encodeURIComponent(id)}/dispute`),
  keepMemory: (id: string) =>
    req<MemoryItem>("POST", `/v1/my-agent/memories/${encodeURIComponent(id)}/resolve`),
  forgetMemory: (id: string) =>
    req<MemoryTombstone>("DELETE", `/v1/my-agent/memories/${encodeURIComponent(id)}`),
  setCrossSessionMemory: (enabled: boolean) =>
    req<{ cross_session_preferences_enabled: boolean }>("PATCH", "/v1/my-agent/memory-preferences",
      { cross_session_preferences_enabled: enabled }),
  matterMemory: (matterId: string) =>
    req<MatterMemorySettings>("GET", `/v1/inquiries/${encodeURIComponent(matterId)}/memory-settings`),
  setMatterMemory: (matterId: string, exclude: boolean) =>
    req<MatterMemorySettings>("PATCH", `/v1/inquiries/${encodeURIComponent(matterId)}/memory-settings`,
      { exclude_from_long_term_memory: exclude }),
  // Matter export (the package is returned inline) and atomic deletion.
  exportMatter: (matterId: string) =>
    req<MatterExport>("POST", `/v1/inquiries/${encodeURIComponent(matterId)}/exports`),
  matterExports: (matterId: string) =>
    req<{ exports: MatterExport[] }>("GET", `/v1/inquiries/${encodeURIComponent(matterId)}/exports`),
  matterExport: (matterId: string, exportId: string) =>
    req<MatterExport>("GET", `/v1/inquiries/${encodeURIComponent(matterId)}/exports/${encodeURIComponent(exportId)}`),
  deleteMatter: (matterId: string) =>
    req<MatterDeletionStatus>("DELETE", `/v1/inquiries/${encodeURIComponent(matterId)}`),
  matterDeletion: (matterId: string) =>
    req<MatterDeletionStatus>("GET", `/v1/inquiries/${encodeURIComponent(matterId)}/deletion`),
  // Direct chat: preview the exact grant, confirm it, send within it, revoke.
  previewDirectChat: (body: DirectChatPreviewRequest) =>
    req<DirectChatPreview>("POST", "/v1/direct-chats/preview", body),
  openDirectChat: (previewId: string, expectedHash: string, maxMessages = 20) =>
    req<DirectChatGrant>("POST", "/v1/direct-chats",
      { preview_id: previewId, expected_hash: expectedHash, max_messages: maxMessages }),
  directChat: (grantId: string) =>
    req<DirectChatGrant>("GET", `/v1/direct-chats/${encodeURIComponent(grantId)}`),
  revokeDirectChat: (grantId: string) =>
    req<DirectChatGrant>("POST", `/v1/direct-chats/${encodeURIComponent(grantId)}/revoke`),
  sendDirectMessage: (grantId: string, body: DirectChatMessageRequest) =>
    req<DirectChatMessageResult>("POST", `/v1/direct-chats/${encodeURIComponent(grantId)}/messages`, body),
  // Files and excerpts shared with a recipient whose conflict check cleared.
  previewSharedPackage: (matterId: string, body: SharedPackageRequest) =>
    req<SharedPackagePreview>("POST", `/v1/inquiries/${encodeURIComponent(matterId)}/shared-packages/preview`, body),
  createSharedPackage: (matterId: string, body: SharedPackageRequest & {
    screening_id: string; screening_revision: number; package_hash: string;
  }) => req<SharedPackage>("POST", `/v1/inquiries/${encodeURIComponent(matterId)}/shared-packages`, body),
  sharedPackages: (matterId: string) =>
    req<{ shared_packages: SharedPackage[] }>("GET", `/v1/inquiries/${encodeURIComponent(matterId)}/shared-packages`),
  withdrawSharedPackage: (consentId: string) =>
    req<{ id: string; revision: number; revoked_at: string }>("POST",
      `/v1/shared-packages/${encodeURIComponent(consentId)}/withdraw`),
  previewConsultationPackage: (matterId: string, body: ConsultationPackagePreviewRequest) =>
    req<ConsultationPackagePreviewResponse>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/consultation-packages/preview`,
      body,
    ),
  createConsultationPackage: (matterId: string, body: ConsultationPackageCreateRequest) =>
    req<ConsultationPackageSummary>(
      "POST",
      `/v1/inquiries/${encodeURIComponent(matterId)}/consultation-packages`,
      body,
    ),
  approveConsultationPackage: (
    packageId: string,
    body: { expected_package_hash: string; operation_id: string },
  ) =>
    req<ConsultationApproveResponse>(
      "POST",
      `/v1/consultation-packages/${encodeURIComponent(packageId)}/approve`,
      body,
    ),
  withdrawConsultationPackage: (
    packageId: string,
    body: { operation_id: string; reason_code?: string },
  ) =>
    req<{ id: string; state: string; revision: number }>(
      "POST",
      `/v1/consultation-packages/${encodeURIComponent(packageId)}/withdraw`,
      body,
    ),
  listMatterConsultations: (matterId: string) =>
    req<{ consultations: ConsultationPackageSummary[] }>(
      "GET",
      `/v1/inquiries/${encodeURIComponent(matterId)}/consultations`,
    ),
  consultationInbox: (limit = 50) =>
    req<{ consultations: ConsultationInboxItemView[] }>(
      "GET",
      `/v1/consultation-requests/inbox?limit=${encodeURIComponent(String(limit))}`,
    ),
  decideConsultation: (inboxId: string, body: ConsultationDecisionRequest) =>
    req<ConsultationDecisionResponse>(
      "POST",
      `/v1/consultation-requests/${encodeURIComponent(inboxId)}/decisions`,
      body,
    ),
};
// --- Long-term memory (matters-and-memory) ----------------------------------
export type MemoryClass = "profile" | "matter" | "task" | "professional_knowledge" | "source";
export type MemoryState = "candidate" | "active" | "disputed" | "superseded" | "expired" | "deleted";
export interface MemoryItem {
  id: string; memory_class: MemoryClass; origin: string; confirmation_state: string; state: MemoryState;
  revision: number; inquiry_id: string | null; fact_id: string | null; key: string | null;
  value: string | null; source_turn_id: string | null; source_quote: string | null;
  source_pointer: string | null; provenance_event_id: string | null; attributed_to_agent_id: string | null;
  sensitivity: "ordinary" | "sensitive" | "restricted"; retention_state: string;
  applicable_date: string | null; supersedes_id: string | null; matters_using: string[];
}
export interface MemoryList { items: MemoryItem[]; cross_session_preferences_enabled: boolean }
export interface MemoryTombstone {
  id: string; item_id: string; memory_class: string; inquiry_id: string | null; deleted_at: string;
  status: "excluded" | "erased" | "backup_window" | "complete";
  retention_reason: string | null; backup_expiry_note: string | null;
}
export interface MatterMemorySettings {
  inquiry_id: string; exclude_from_long_term_memory: boolean; minimal_record_notice: string;
}

// --- Matter export and deletion ---------------------------------------------
export interface MatterExport {
  id: string; matter_id: string; matter_revision: number;
  state: "preparing" | "ready" | "stale" | "failed"; format_version: string;
  exported_at: string | null; package_hash: string | null; package_reference: string | null;
  stale_reason: string | null; package: Record<string, unknown> | null;
}
export interface MatterDeletionStatus {
  id: string; matter_id: string; deletion_generation: number; state: "pending" | "completed";
  committed_at: string; completed_at: string | null; outstanding_retention_classes: string[];
  retained_windows: Array<{ retention_class: string; window_kind: string; erased: boolean; expiry_state: string; disclosure: string }>;
  intents: Array<{ id: string; target: string; retention_class: string; status: "pending" | "acknowledged" | "failed";
    receipt_reference: string | null; acknowledged_at: string | null; attempts: number; last_error_code: string | null }>;
}

// --- Direct chat with a professional agent ----------------------------------
export type DirectChatField = "free_text" | "facts" | "files" | "excerpts";
export interface DirectChatPreviewRequest {
  matter_id: string; recipient_agent_id: string; purpose: string;
  permitted_fields?: DirectChatField[]; permitted_fact_keys?: string[];
  selected_file_ids?: string[]; selected_excerpt_ids?: string[]; expires_at?: string | null;
}
export interface DirectChatPreview {
  preview_id: string; matter_id: string; recipient_agent_id: string; purpose: string;
  permitted_fields: DirectChatField[]; permitted_fact_keys: string[]; selected_file_ids: string[];
  selected_excerpt_ids: string[]; workflow_version: string; expires_at: string; jurisdiction: string | null;
  package: Record<string, unknown>; preview_hash: string; state: "open" | "consumed" | "stale";
}
export interface DirectChatGrant {
  grant_id: string; matter_id: string; recipient_agent_id: string; thread_id: string; task_id: string | null;
  purpose: string; permitted_fields: DirectChatField[]; permitted_fact_keys: string[];
  selected_file_ids: string[]; selected_excerpt_ids: string[]; workflow_version: string;
  expires_at: string; grant_hash: string; revision: number; state: "active" | "revoked" | "expired";
  revoked_at: string | null; max_messages: number; messages_used: number;
  // Messages still held until the firm's clearance and your permission cover them.
  held_messages?: HeldDirectMessage[];
}
export interface HeldDirectMessage {
  held_message_id: string; client_message_id: string; message_type: string; text: string;
  fact_keys: string[]; created_at: string;
}
export interface DirectChatMessageRequest {
  client_message_id: string; message_type?: string; text: string;
  disclosed_fact_keys?: string[]; selected_file_ids?: string[]; selected_excerpt_ids?: string[];
}
export interface DirectChatMessageResult {
  state: "accepted" | "held"; grant_id: string; thread_id: string; client_message_id: string;
  message_id: string | null; job_id: string | null; held_message_id: string | null; duplicate: boolean;
  dispatch_state: "dispatched" | "pending_retry" | "not_configured" | "held";
}

// --- Sharing files and excerpts after a cleared conflict check --------------
export interface SharedPackageRequest {
  recipient_agent_id: string; purpose: string; version_ids: string[]; anchor_ids: string[];
  package_revision?: number; reply_scope?: "legal_advice" | "legal_opinion" | "document_review" | null;
  valid_days?: number;
}
export interface SharedPackagePreview {
  matter_id: string; recipient_agent_id: string; screening_id: string; screening_revision: number;
  purpose: string; permitted_fields: string[]; fact_keys: string[]; file_ids: string[]; excerpt_ids: string[];
  package_revision: number; package_hash: string; reply_scope: string | null; valid_days: number; reasons: string[];
}
export interface SharedPackage {
  id: string; matter_id: string; recipient_agent_id: string; purpose: string; file_ids: string[];
  excerpt_ids: string[]; package_hash: string; package_revision: number; reply_scope: string | null;
  status?: "active" | "expired" | "revoked"; expires_at: string | null; revoked_at?: string | null;
}

// Coverage before sign-in. `GET /v1/coverage` is the one route the signed-out
// page may call: it carries no token and reads no account data.
export async function publicCoverage(signal?: AbortSignal): Promise<Coverage> {
  const res = await fetch(apiUrl("/v1/coverage"), { method: "GET", cache: "no-store", signal });
  if (!res.ok) throw new ApiError(res.status, `coverage unavailable (${res.status})`);
  return res.json() as Promise<Coverage>;
}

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

export interface Firm {
  id: string; name: string; permissions: string[];
  // The firm's own handle (Requirement 34); older servers leave these out.
  handle?: string | null; handle_state?: "pending" | "active" | null;
  handle_expires_at?: string | null; handle_rename_after?: string | null; handle_revision?: number;
}
// A domain the firm has added, and whether DNS shows the firm controls it.
export interface FirmDomain {
  id: string; domain: string; state: "pending" | "verified" | "lapsed" | "removed";
  record_name: string; record_value: string;
  verified_at: string | null; checked_at: string | null;
  last_result: "matched" | "no_record" | "wrong_value" | "dns_unreachable" | "taken" | null;
  message: string | null;
}
export interface FirmInvitation {
  id: string; email: string; permissions: string[]; role: string; state: string;
  created_at: string | null; expires_at: string; expired: boolean;
  sent_at: string | null; send_count: number;
  // "sent", or why not: email_not_configured | email_refused | email_failed | not_sent
  email_status: string;
  // Safe to share: it works only for the invited email. Null when the server has no public URL.
  link: string | null;
  revision: number;
}
export interface ReceivedInvitation {
  id: string; firm_name: string; invited_by: string | null; permissions: string[]; role: string; expires_at: string;
}
export interface TeamMember { user_id: string; display_name?: string | null; permissions: string[]; active: boolean; revision: number }
export interface BuilderView {
  id: string; profile_id: string; revision: number; state: string;
  values: Record<string, string>; values_hash: string;
  candidate: { field?: string; value?: string; before?: string; proposal?: unknown };
  advanced?: {policy?: unknown; workflow?: unknown};
  blockers?: string[];
  // Each requirement that stops simulation, why, and whether "Keep" settles it.
  blocking?: Array<{id:string;meaning:string;reason:"described"|"not_set"|"unavailable"|"awaiting"|"changed";can_keep:boolean;text:string}>;
  requirements?: Array<{id:string;meaning:string;source_quote:string;disposition:string;confirmed_revision:number|null}>;
  generation?: {generation_id:string;job_id:string;state:string}|null;
  // A Test-tab reply still being written, so the tab can pick it up again.
  test_reply?: {generation_id:string;job_id:string;state:string}|null;
  interpretation?: string;
  conversation: Array<{ role: string; text: string; field?: string }>;
  missing: string[]; questions: Record<string, string>;
  can_edit: boolean; can_publish: boolean; verified: boolean;
  // False for a firm agent until someone on the team may review replies.
  reviewer_ready?: boolean;
  scope: { jurisdictions: string[]; topics: string[] };
  config: { id: string; version: number; hash: string; status: string } | null;
  coverage: SimulationScenario[]; limits: string[];
  // Every configuration version of this agent, newest first, for rollback.
  versions?: BuilderVersion[];
}
export interface BuilderTestRequest {
  expected_revision: number; operation_id: string; question: string;
  request_type: "service_query" | "review_request";
  max_tokens: number; max_model_calls: number; max_cost_usd_nanos: number;
}
export interface BuilderTestStatus {
  generation_id: string; job_id: string; state: string; task_state: string;
  question: string; request_type: "service_query" | "review_request";
  // Plain words when the test couldn't be written.
  reason: string | null;
  result: {
    reply: string;
    // What would happen to a real message: sent automatically, held for a lawyer, or declined.
    decision: "automatic" | "review" | "declined";
    checks: string[];
    autonomous_release_enabled: boolean;
  } | null;
}
export interface BuilderVersion {
  id: string; version: number; status: string; content_hash: string;
  has_policy: boolean; published_by_user_id: string | null;
}
// Narrowing-only changes to the live agent; the server refuses anything wider.
export interface BuilderRestrictions {
  action_modes?: Record<string, string>;
  remove_jurisdictions?: string[];
  remove_practice_areas?: string[];
  add_escalation_keywords?: string[];
  pause_all_automatic?: boolean;
  prohibit_all?: boolean;
}
export interface BuilderAction {
  action: "say" | "confirm" | "discard" | "simulate" | "publish" | "revise" | "withdraw_requirement"
    | "keep_requirement" | "restrict" | "pause" | "resume" | "rollback";
  operation_id: string; expected_revision: number; expected_hash?: string;
  field?: string; text?: string; requirement_id?: string;
  restrictions?: BuilderRestrictions; target_config_id?: string;
  /** With action "say" and field "fees": the whole list (at most five; empty clears it). */
  fees?: FirmFee[];
}
/** One of a firm's confirmed fees. `amount` is a plain decimal string ("25000"). */
export interface FirmFee { amount: string; currency: string; label?: string | null }
export interface InAppNotification {
  id: string;
  type: string;
  object_type: string;
  object_id: string;
  status_code: string;
  display_label?: string;
  created_at: string;
  read_at: string | null;
  deduplication_key: string;
  matter_id?: string | null;
  task_id?: string | null;
}
export interface NotificationListResponse {
  notifications: InAppNotification[];
  unread_count: number;
}
export interface NotificationReadResponse {
  notification: InAppNotification;
  unread_count: number;
}
export interface CreateReviewScopeRequest {
  client_request_id: string;
  document_version_ids: string[];
  objective?: string | null;
  reading_version_ids?: string[];
  contract_set_version_id?: string | null;
}
export interface ReviewScope {
  id: string;
  matter_id: string;
  state: string;
  revision: number;
  document_version_ids: string[];
  reading_version_ids: string[];
  contract_set_version_id: string | null;
  objective: string | null;
  missing_schedules: string[];
  created_at: string | null;
}
export interface AnchorLocator {
  block_kind: string;
  block_ref: string;
  page: number | null;
  printed_page_label: string | null;
  bbox: number[] | null;
  byte_start: number;
  byte_end: number;
}
export interface AnchorInspection {
  id: string;
  matter_id: string;
  document_id: string;
  document_version_id: string;
  extraction_version_id: string;
  reading_version_ids: string[];
  locator: AnchorLocator;
  quote: string;
  quote_hash: string;
  extraction_status: string;
  ocr_label: string | null;
  reading_label: "selected_text" | "proposed_insertion" | "proposed_deletion" | "commentary";
}
export interface StartResearchRequest {
  client_request_id: string;
  question: string;
  review_scope_id?: string | null;
  as_of_omitted?: boolean;
  current_law?: boolean;
}
export type ScreeningPartyRole = "client" | "counterparty" | "related_entity";
export interface ScreeningParty {
  name: string;
  role: ScreeningPartyRole;
}
export interface ScreeningPreviewRequest {
  recipient_agent_id: string;
  parties: ScreeningParty[];
}
// Matches screening.preview() in the API: what would be shared, under `shared`.
export interface ScreeningPreviewResponse {
  recipient: {
    agent_id: string;
    display_name: string;
    accountable_principal: string | null;
    agent_type: string;
  };
  shared: {
    purpose: string;
    consent_scope: string;
    parties: ScreeningParty[];
  };
  package_hash: string;
  excluded: string[];
  note: string;
}
export interface ScreeningCreateRequest extends ScreeningPreviewRequest {
  client_request_id: string;
  package_hash: string;
}
// The person's view (screening.client_view in the API). `status` hides a
// conflict as "unavailable"; only the firm's view carries `state`.
export interface ClientScreeningView {
  id: string;
  role?: "client";
  matter_id?: string;
  recipient_agent_id: string;
  status: string;
  revision: number;
  expires_at: string | null;
  needs?: string | null;
  package_hash: string;
  replayed?: boolean;
  // Set once cleared: the purpose the firm cleared and whether files may be shared.
  permitted_purpose?: string | null;
  files_allowed?: boolean | null;
}
export interface ScreenerInboxItem {
  id: string;
  recipient_agent_id: string;
  state: string;
  revision: number;
  party_count: number;
  requested_at: string;
  expires_at: string | null;
}
export interface ScreenerScreeningDetail {
  id: string;
  role?: "screener";
  recipient_agent_id: string;
  state: string;
  effective_state: string;
  revision: number;
  // As stored by the API: the matter's topic as purpose, parties as [role, name].
  package: {
    purpose: string;
    parties: [string, string][];
  };
  package_hash: string;
  expires_at: string | null;
  reason_code: string | null;
  permitted_purpose?: string | null;
  permitted_roles?: string[] | null;
  permitted_field_classes?: string[] | null;
  files_allowed?: boolean | null;
}
export interface ScreeningDecisionRequest {
  operation_id: string;
  expected_revision: number;
  decision: "start_review" | "clear" | "conflict" | "needs_information";
  reason_code?: string | null;
  valid_days?: number | null;
  permitted_purpose?: string | null;
  permitted_roles?: string[] | null;
  permitted_field_classes?: string[] | null;
  files_allowed?: boolean | null;
}
export interface ScreeningDecisionResponse {
  id: string;
  state: string;
  revision: number;
  expires_at: string | null;
}
export interface SubstantiveConsentPreviewRequest {
  recipient_agent_id: string;
  purpose: string;
  permitted_fields?: string[];
  fact_keys?: string[];
  file_ids?: string[];
  excerpt_ids?: string[];
  package_revision?: number;
  reply_scope?: string | null;
  valid_days?: number;
}
export interface SubstantiveConsentPreviewResponse {
  matter_id: string;
  recipient_agent_id: string;
  screening_id: string;
  screening_revision: number;
  purpose: string;
  permitted_fields: string[];
  fact_keys: string[];
  file_ids: string[];
  excerpt_ids: string[];
  package_revision: number;
  package_hash: string;
  reply_scope: string | null;
  valid_days: number;
  reasons: string[];
}
export interface SubstantiveConsentCreateRequest extends SubstantiveConsentPreviewRequest {
  screening_id: string;
  screening_revision: number;
  package_hash: string;
}
export interface SubstantiveConsentRecord {
  id: string;
  matter_id: string;
  recipient_agent_id: string;
  screening_id: string;
  screening_revision: number;
  purpose: string;
  permitted_fields: string[];
  fact_keys: string[];
  file_ids: string[];
  excerpt_ids: string[];
  package_revision: number;
  package_hash: string;
  reply_scope: string | null;
  expires_at: string;
  revoked_at: string | null;
}
export interface ConsultationPackagePreviewRequest {
  recipient_agent_id: string;
  purpose?: string;
  fields?: string[];
  fact_keys?: string[];
  file_ids?: string[];
  excerpt_ids?: string[];
  open_questions?: string[];
  summary?: string | null;
}
export interface ConsultationPackageCreateRequest extends ConsultationPackagePreviewRequest {
  client_request_id?: string | null;
}
export interface ConsultationPackagePreviewResponse {
  matter_id: string;
  recipient_agent_id: string;
  recipient_display_name: string;
  purpose: string;
  fields: string[];
  payload: {
    facts: Array<{ key: string; value: string }>;
    fact_keys: string[];
    open_questions: string[];
    summary: string | null;
    file_ids: string[];
    excerpt_ids: string[];
  };
  included_fact_keys: string[];
  included_file_ids: string[];
  included_excerpt_ids: string[];
  package_hash: string;
  gate_allowed: boolean;
  gate_reasons: string[];
  is_booking: boolean;
  is_engagement: boolean;
}
export interface ConsultationPackageSummary {
  id: string;
  matter_id: string;
  recipient_agent_id: string;
  recipient_display_name?: string;
  purpose: string;
  fields: string[];
  state: string;
  state_reason?: string | null;
  is_terminal?: boolean;
  revision: number;
  package_hash: string;
  included_fact_keys: string[];
  included_file_ids: string[];
  included_excerpt_ids: string[];
  approved_at?: string | null;
  delivered_at?: string | null;
  decided_at?: string | null;
  decision_reason_code?: string | null;
  is_booking: boolean;
  is_engagement: boolean;
}
export interface ConsultationApproveResponse {
  id: string;
  state: string;
  revision: number;
  package_hash: string;
  outbox_event_id: string;
  approved_at: string | null;
  is_booking: boolean;
  is_engagement: boolean;
}
export interface ConsultationInboxItemView {
  id: string;
  package_id: string;
  recipient_agent_id: string;
  recipient_display_name: string;
  client_display_label: string;
  state: string;
  is_terminal: boolean;
  package_hash: string;
  package_revision: number;
  approved_payload: Record<string, unknown>;
  delivered_at: string | null;
  decided_at: string | null;
  decision_reason_code: string | null;
  is_booking: boolean;
  is_engagement: boolean;
}
export interface ConsultationDecisionRequest {
  decision: "accept" | "decline" | "request_information";
  operation_id: string;
  expected_hash: string;
  expected_revision: number;
  reason_code?: string | null;
}
export interface ConsultationDecisionResponse {
  id: string;
  package_id: string;
  state: string;
  revision: number;
  decision_reason_code: string | null;
  decided_at: string | null;
  is_booking: boolean;
  is_engagement: boolean;
  replayed?: boolean;
}
