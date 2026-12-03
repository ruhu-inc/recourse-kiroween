// Extended API helpers for private documents (delete, replace, readings,
// contract sets, guarded recipient shared-document reads), held requests,
// active mandates, and professional delegation policies.
import { ApiError, apiUrl, req, sessionToken, type Mandate, type MatterDocument } from "./api";

export { ApiError };

export interface ReadingViewCandidate {
  view: string;
  available: boolean;
  reason: string | null;
  requires_revision_selection: boolean;
  selectable_revision_ids: string[];
}

export interface DocumentRevisionItem {
  id: string;
  kind: string;
  label: string;
  in_selected_text_when_applied: boolean;
  block_ref: string | null;
  anchor_id: string | null;
  text: string | null;
  text_hash: string | null;
  unverified_author: string | null;
  unverified_date: string | null;
}

export interface DocumentReadingView {
  id: string;
  document_id: string;
  document_version_id: string;
  extraction_version_id: string;
  view: string;
  state: string;
  state_reason: string | null;
  revision: number;
  document_sha256: string;
  extraction_hash: string;
  revision_map_hash: string;
  reading_hash: string;
  selected_revision_ids: string[];
  detected_features: string[];
  omitted_features: string[];
  unsupported_features: string[];
  revision_metadata: Array<Record<string, unknown>>;
  alternative_anchor_ids: string[];
  confirmed: boolean;
  confirmed_by_user_id: string | null;
  confirmed_at: string | null;
  supersedes_id: string | null;
}

export interface DocumentReadingsCandidates {
  document_id: string;
  document_version_id: string | null;
  ready_for_selection: boolean;
  blocked_reason: string | null;
  views: ReadingViewCandidate[];
  revisions: DocumentRevisionItem[];
  extraction_version_id: string | null;
  document_sha256: string | null;
  extraction_hash: string | null;
  revision_map_hash: string | null;
  detected_features: string[];
  omitted_features: string[];
  unsupported_features: string[];
  warnings: string[];
  readings: DocumentReadingView[];
  default_view?: string | null;
}

export interface CreateReadingBody {
  client_request_id: string;
  view: string;
  expected_extraction_hash: string;
  expected_revision_map_hash: string;
  selected_revision_ids?: string[];
  alternative_anchor_ids?: string[];
}

export type ContractSetMemberRole = "main" | "schedule" | "amendment" | "side_letter";

export interface ContractSetMemberInput {
  reading_version_id: string;
  role: ContractSetMemberRole;
  label?: string | null;
}

export interface ContractSetMemberView {
  reading_version_id: string;
  role: ContractSetMemberRole | string;
  label: string | null;
  reading_hash: string;
}

export interface ContractSetGap {
  kind: string;
  label: string;
  source?: string;
}

export interface ContractSetConflict {
  kind: string;
  statement: string;
  member_reading_ids: string[];
  source?: string;
}

export interface ContractSetView {
  id: string;
  matter_id: string;
  state: string;
  state_reason: string | null;
  revision: number;
  set_hash: string;
  members: ContractSetMemberView[];
  assertions: Array<Record<string, unknown>>;
  gaps: ContractSetGap[];
  unresolved_conflicts: ContractSetConflict[];
  confirmed: boolean;
  confirmed_by_user_id: string | null;
  confirmed_at: string | null;
  supersedes_id: string | null;
  ready_for_advice: boolean;
  contract_set_ref?: { id: string; hash: string };
}

export interface CreateContractSetBody {
  client_request_id: string;
  members: ContractSetMemberInput[];
  assertions?: Array<{
    kind: string;
    statement: string;
    member_reading_ids: string[];
    anchor_ids: string[];
    date?: string | null;
    confirmed_by_user: boolean;
  }>;
  gaps?: Array<{ kind: string; label: string }>;
  unresolved_conflicts?: Array<{
    kind: string;
    statement: string;
    member_reading_ids?: string[];
  }>;
}

export interface RecipientSharedDocumentReadRequest {
  matter_id: string;
  purpose: string;
  package_hash: string;
  package_revision: number;
  version_id?: string | null;
  anchor_id?: string | null;
}

export interface RecipientSharedFileReadResult {
  kind: "file";
  version_id: string;
  document_id: string;
  sha256: string;
  detected_type: string | null;
  page_count: number | null;
  status: string;
  text_content: string;
  warnings: string[];
  screening_id: string | null;
  screening_revision: number | null;
  consent_id: string | null;
  consent_revision: number | null;
}

export interface RecipientSharedExcerptReadResult {
  kind: "excerpt";
  anchor_id: string;
  version_id: string;
  block_kind: string;
  block_ref: string;
  page: number | null;
  printed_page_label: string | null;
  quote: string;
  quote_hash: string;
  screening_id: string | null;
  screening_revision: number | null;
  consent_id: string | null;
  consent_revision: number | null;
}

export type RecipientSharedDocumentReadResponse =
  | RecipientSharedFileReadResult
  | RecipientSharedExcerptReadResult;

export interface HeldRequestItem {
  id: string;
  matter_id?: string;
  recipient_agent_id?: string;
  recipient_name?: string;
  purpose?: string | null;
  state: string;
  reason?: string | null;
  revision?: number;
  created_at?: string | null;
  expires_at?: string | null;
}

export interface MatterMandateItem extends Mandate {
  matter_id?: string | null;
  created_at?: string | null;
  expires_at?: string | null;
}

export interface DelegationPolicyView {
  policy_id: string;
  workflow_version_id: string;
  config_id: string;
  version: number;
  selected: boolean;
  configuration_matches: boolean;
  policy_hash: string;
  workflow_hash: string;
  created_by_user_id: string;
  owner_principal: string;
  agent_id: string;
  status: "draft" | "published" | "held" | string;
  runtime_enforced: boolean;
  runtime_hold_reason: string | null;
  policy: Record<string, unknown>;
  workflow: Record<string, unknown>;
  pending: string[];
  unverified_rule_ids: string[];
}

export interface SaveDelegationDraftBody {
  expected_revision: number;
  operation_id: string;
  workflow: Record<string, unknown>;
  policy: Record<string, unknown>;
}

// The caller's own token provider when given; otherwise the signed-in session
// the API client already uses. Fails closed when neither has a token.
async function resolveSessionToken(
  customProvider?: () => Promise<string | null>,
): Promise<string> {
  if (customProvider) {
    const token = await customProvider();
    if (!token) throw new Error("Not signed in: no session token available.");
    return token;
  }
  return sessionToken();
}

export function deleteDocument(matterId: string, documentId: string): Promise<void> {
  return req<void>(
    "DELETE",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}`,
  );
}

export async function replaceDocument(
  matterId: string,
  documentId: string,
  file: Blob,
  options?: { getToken?: () => Promise<string | null> },
): Promise<{ document: MatterDocument; deduplicated: boolean }> {
  const token = await resolveSessionToken(options?.getToken);
  const path = `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/replace`;
  const res = await fetch(apiUrl(path), {
    method: "POST",
    cache: "no-store",
    headers: {
      "Content-Type": file.type || "application/octet-stream",
      Authorization: `Bearer ${token}`,
    },
    body: file,
  });
  if (!res.ok) {
    const problem = await res.json().catch(() => ({ message: res.statusText }));
    throw new ApiError(res.status, problem.message ?? `upload failed (${res.status})`);
  }
  return res.json() as Promise<{ document: MatterDocument; deduplicated: boolean }>;
}

export function listReadings(
  matterId: string,
  documentId: string,
): Promise<DocumentReadingsCandidates> {
  return req<DocumentReadingsCandidates>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/readings`,
  );
}

export function createReading(
  matterId: string,
  documentId: string,
  body: CreateReadingBody,
): Promise<DocumentReadingView> {
  return req<DocumentReadingView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/readings`,
    {
      client_request_id: body.client_request_id,
      view: body.view,
      expected_extraction_hash: body.expected_extraction_hash,
      expected_revision_map_hash: body.expected_revision_map_hash,
      selected_revision_ids: body.selected_revision_ids ?? [],
      alternative_anchor_ids: body.alternative_anchor_ids ?? [],
    },
  );
}

export function confirmReading(
  matterId: string,
  documentId: string,
  readingId: string,
  expectedRevision: number,
): Promise<DocumentReadingView> {
  return req<DocumentReadingView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/readings/${encodeURIComponent(readingId)}/confirm`,
    { expected_revision: expectedRevision },
  );
}

export function listContractSets(
  matterId: string,
): Promise<{ contract_sets: ContractSetView[] }> {
  return req<{ contract_sets: ContractSetView[] }>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/contract-sets`,
  );
}

export function createContractSet(
  matterId: string,
  body: CreateContractSetBody,
): Promise<ContractSetView> {
  return req<ContractSetView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/contract-sets`,
    {
      client_request_id: body.client_request_id,
      members: body.members,
      assertions: body.assertions ?? [],
      gaps: body.gaps ?? [],
      unresolved_conflicts: body.unresolved_conflicts ?? [],
    },
  );
}

export function confirmContractSet(
  matterId: string,
  setId: string,
  expectedRevision: number,
): Promise<ContractSetView> {
  return req<ContractSetView>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/contract-sets/${encodeURIComponent(setId)}/confirm`,
    { expected_revision: expectedRevision },
  );
}

export function readRecipientSharedDocument(
  recipientAgentId: string,
  body: RecipientSharedDocumentReadRequest,
): Promise<RecipientSharedDocumentReadResponse> {
  const payload: RecipientSharedDocumentReadRequest = {
    matter_id: body.matter_id,
    purpose: body.purpose,
    package_hash: body.package_hash,
    package_revision: body.package_revision,
    version_id: body.version_id ?? null,
    anchor_id: body.anchor_id ?? null,
  };
  return req<RecipientSharedDocumentReadResponse>(
    "POST",
    `/v1/recipients/${encodeURIComponent(recipientAgentId)}/shared-documents/read`,
    payload,
  );
}

export function listHeldRequests(
  matterId: string,
): Promise<{ held_requests: HeldRequestItem[] }> {
  return req<{ held_requests: HeldRequestItem[] }>(
    "GET",
    `/v1/inquiries/${encodeURIComponent(matterId)}/held-requests`,
  );
}

export function withdrawHeldRequest(
  heldRequestId: string,
): Promise<{ id: string; state: string; revision: number }> {
  return req<{ id: string; state: string; revision: number }>(
    "POST",
    `/v1/held-requests/${encodeURIComponent(heldRequestId)}/withdraw`,
  );
}

export function listMandates(
  matterId: string,
): Promise<{ mandates: MatterMandateItem[] }> {
  return req<{ mandates: MatterMandateItem[] }>(
    "GET",
    `/v1/inquiries/${encodeURIComponent(matterId)}/mandates`,
  );
}

export function revokeMandate(mandateId: string): Promise<MatterMandateItem> {
  return req<MatterMandateItem>(
    "POST",
    `/v1/mandates/${encodeURIComponent(mandateId)}/revoke`,
  );
}

export function getDelegationPolicy(
  configId: string,
  version?: number,
): Promise<DelegationPolicyView> {
  const qs = version !== undefined ? `?version=${encodeURIComponent(String(version))}` : "";
  return req<DelegationPolicyView>(
    "GET",
    `/v1/agents/configs/${encodeURIComponent(configId)}/delegation${qs}`,
  );
}

export function saveDelegationPolicy(
  configId: string,
  body: SaveDelegationDraftBody,
): Promise<DelegationPolicyView> {
  return req<DelegationPolicyView>(
    "POST",
    `/v1/agents/configs/${encodeURIComponent(configId)}/delegation`,
    body,
  );
}

// --- Reading the person's own documents (never the law corpus) -------------
// A question answered from the chosen documents, or a run that read one
// document's key facts. A failed run keeps its row and a stable reason code.
export type DocumentWorkState = "queued" | "running" | "done" | "failed";

export interface DocumentQuote {
  document_id: string;
  version_id: string;
  quote: string;
  start: number;
  end: number;
}

export interface DocumentAnswerResult {
  answer: string;
  found_in_documents: boolean;
  quotes: DocumentQuote[];
  // "cut_short": a long document was read from the start only;
  // "quotes_not_found": a passage the model gave was not in the document.
  limits: string[];
  cut_short_document_ids: string[];
}

export interface DocumentWorkView {
  id: string;
  matter_id: string;
  purpose: "key_facts" | "question";
  state: DocumentWorkState;
  error_code: string | null;
  question: string | null;
  document_version_ids: string[];
  result: (DocumentAnswerResult & Record<string, unknown>) | Record<string, unknown> | null;
  created_at: string | null;
  updated_at: string | null;
}

export function askDocuments(
  matterId: string,
  body: { client_request_id: string; question: string; document_version_ids: string[] },
): Promise<{ question: DocumentWorkView }> {
  return req<{ question: DocumentWorkView }>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/document-questions`,
    body,
  );
}

export function listDocumentQuestions(matterId: string): Promise<{ questions: DocumentWorkView[] }> {
  return req<{ questions: DocumentWorkView[] }>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/document-questions`,
  );
}

export function keyFactsStatus(
  matterId: string,
  documentId: string,
): Promise<{ key_facts: DocumentWorkView | null }> {
  return req<{ key_facts: DocumentWorkView | null }>(
    "GET",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/key-facts`,
  );
}

export function readKeyFacts(
  matterId: string,
  documentId: string,
): Promise<{ key_facts: DocumentWorkView }> {
  return req<{ key_facts: DocumentWorkView }>(
    "POST",
    `/v1/matters/${encodeURIComponent(matterId)}/documents/${encodeURIComponent(documentId)}/key-facts`,
  );
}

// Why a run didn't finish, in plain words.
export function documentWorkFailure(code: string | null | undefined): string {
  switch (code) {
    case "usage_limit_reached":
      return "Your agent reached its usage limit for now. Try again later.";
    case "saved_allowance":
      return "It wasn't read automatically, to save your allowance for today.";
    case "model_unavailable":
      return "Your agent couldn't finish reading just now. Try again.";
    case "document_changed":
      return "A document changed or was replaced while it was being read. Ask again.";
    case "document_deleted":
      return "A document it needed was deleted.";
    case "stopped":
      return "This stopped before it finished. Try again.";
    default:
      return "This couldn't be finished. Try again.";
  }
}

export interface DocumentsExtendedClient {
  deleteDocument: typeof deleteDocument;
  replaceDocument: typeof replaceDocument;
  listReadings: typeof listReadings;
  createReading: typeof createReading;
  confirmReading: typeof confirmReading;
  listContractSets: typeof listContractSets;
  createContractSet: typeof createContractSet;
  confirmContractSet: typeof confirmContractSet;
  readRecipientSharedDocument: typeof readRecipientSharedDocument;
  listHeldRequests: typeof listHeldRequests;
  withdrawHeldRequest: typeof withdrawHeldRequest;
  listMandates: typeof listMandates;
  revokeMandate: typeof revokeMandate;
  getDelegationPolicy: typeof getDelegationPolicy;
  saveDelegationPolicy: typeof saveDelegationPolicy;
  askDocuments: typeof askDocuments;
  listDocumentQuestions: typeof listDocumentQuestions;
  keyFactsStatus: typeof keyFactsStatus;
  readKeyFacts: typeof readKeyFacts;
}

export const documentsExtendedApi: DocumentsExtendedClient = {
  deleteDocument,
  replaceDocument,
  listReadings,
  createReading,
  confirmReading,
  listContractSets,
  createContractSet,
  confirmContractSet,
  readRecipientSharedDocument,
  listHeldRequests,
  withdrawHeldRequest,
  listMandates,
  revokeMandate,
  getDelegationPolicy,
  saveDelegationPolicy,
  askDocuments,
  listDocumentQuestions,
  keyFactsStatus,
  readKeyFacts,
};
