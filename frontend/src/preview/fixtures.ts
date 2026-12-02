// Design preview fixtures. Replaces the API client's methods with in-memory
// data so the real components can be rendered and reviewed without a backend
// or a Firebase Auth session. Imported only by src/preview/main.tsx (preview.html),
// which is a dev-only entry and is never part of the production build.
import type {
  BuilderView, DocumentFact, MatterDocument, ConversationRequest, FactView, HumanConversation, InquirySummary, MandatePreview,
  FirmDomain, TimelineTurn,
} from "../lib/api";
import { api } from "../lib/api";
import { installWave2PreviewRouter } from "./wave2MockRouter";

const delay = <T,>(value: T, ms = 120) =>
  new Promise<T>((resolve) => setTimeout(() => resolve(structuredClone(value)), ms));

function fact(id: string, key: string, value: string, confirmed: boolean, quote: string | null = null): FactView {
  return {
    id, key, value, origin: confirmed ? "user_assertion" : "extracted",
    confirmation_state: confirmed ? "confirmed" : "candidate", version: 1,
    source_turn_id: quote ? "t1" : null, source_quote: quote, controlled_key: key !== "deposit_scheme_name",
  };
}

const summaries: Record<string, InquirySummary> = {
  "m-1": {
    inquiry: {
      id: "m-1", jurisdiction: "England & Wales", topic: "Tenancy deposit not returned",
      conversation_language: "en", desired_outcome: "Recover the deposit", status: "open", revision: 4,
    },
    confirmed_facts: [
      fact("f1", "jurisdiction", "England & Wales", true),
      fact("f2", "tenancy_type", "Assured shorthold tenancy", true),
      fact("f3", "deposit_amount", "£1,450", true),
      fact("f4", "tenancy_end_date", "31 August 2026", true),
    ],
    open_questions: [
      fact("c1", "landlord_type", "Letting agency (Marlowe Lettings)", false,
        "the agency, Marlowe Lettings, has stopped replying to my emails"),
      fact("c2", "deposit_scheme_name", "Not protected — unknown", false,
        "I never got any certificate about where the deposit was held"),
    ],
  },
  "m-2": {
    inquiry: {
      id: "m-2", jurisdiction: null, topic: "Faulty laptop refund",
      conversation_language: "en", desired_outcome: null, status: "open", revision: 1,
    },
    confirmed_facts: [],
    open_questions: [
      fact("j1", "jurisdiction", "Scotland", false, "I bought it from a shop in Glasgow"),
    ],
  },
};
summaries["m-new"] = {
  inquiry: { ...summaries["m-2"].inquiry, id: "m-new", topic: null },
  confirmed_facts: [], open_questions: [],
};

// Like the server: a decided candidate leaves the open questions; a confirmed
// one joins the confirmed facts (and a confirmed jurisdiction sets the matter's).
function decideFact(id: string, confirm: boolean): FactView {
  for (const summary of Object.values(summaries)) {
    const candidate = summary.open_questions.find((f) => f.id === id);
    if (!candidate) continue;
    summary.open_questions = summary.open_questions.filter((f) => f.id !== id);
    const decided = { ...candidate, confirmation_state: confirm ? "confirmed" : "rejected" };
    if (confirm) {
      summary.confirmed_facts = [...summary.confirmed_facts, decided];
      if (candidate.key === "jurisdiction") summary.inquiry = { ...summary.inquiry, jurisdiction: candidate.value };
    }
    return decided;
  }
  return fact(id, "x", "x", confirm);
}

const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();

const turns: Record<string, TimelineTurn[]> = {
  "m-1": [
    { id: "t1", seq: 1, role: "user", kind: null, data: {}, created_at: minutesAgo(26 * 60), text:
      "I moved out of my flat in London at the end of August. The agency, Marlowe Lettings, has stopped replying to my emails and still has my £1,450 deposit. I never got any certificate about where the deposit was held." },
    { id: "t2", seq: 2, role: "agent", kind: null, data: {}, created_at: minutesAgo(26 * 60 - 1), text:
      "Thanks — here is what I understand so far and what usually matters next.\n\n" +
      "**What stands out**\n\n" +
      "- In England, a deposit for an assured shorthold tenancy generally has to be protected in a government-approved scheme within **30 days**, and you should have received the *prescribed information*.\n" +
      "- If that did not happen, a tenant may be able to claim compensation of between one and three times the deposit.\n\n" +
      "**To prepare**\n\n" +
      "1. Check the three schemes' lookup tools for your deposit.\n" +
      "2. Keep your tenancy agreement and check-out inventory together.\n" +
      "3. Note every date you contacted the agency.\n\n" +
      "Source: [GOV.UK — Tenancy deposit protection](https://www.gov.uk/tenancy-deposit-protection). This is preparation help, not legal advice." },
    { id: "t3", seq: 3, role: "event", kind: "mandate_granted", text: "", created_at: minutesAgo(48), data: {
      question: "Do you handle tenancy deposit claims, and what does a consultation involve?",
      shareable_fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"],
    } },
    { id: "t4", seq: 4, role: "event", kind: "request_sent", text: "", created_at: minutesAgo(47), data: { recipient_display_name: "Hale & Okafor Housing Desk", recipient_agent_id: "r1" } },
    { id: "t5", seq: 5, role: "event", kind: "reply", text: "", created_at: minutesAgo(45), data: {
      recipient_display_name: "Hale & Okafor Housing Desk", recipient_agent_id: "r1", recipient_handle: "hale-okafor-housing", responding_owner_display_name: "Hale & Okafor LLP",
      recipient_agent_type: "firm", provenance: "automated_under_policy", reply_scope: "service_information",
      reply_text: "Yes — we regularly act on unprotected-deposit claims in England.\n\nA first consultation is **30 minutes, free of charge**, by phone or video. Please have your tenancy agreement and any messages with the agency ready.",
    } },
    { id: "t6", seq: 6, role: "event", kind: "waiting", text: "", created_at: minutesAgo(44), data: {
      recipient_display_name: "Northgate Tenant Law", recipient_agent_id: "r2",
      responding_owner_display_name: "Priya Raman", outcome: "review",
    } },
    { id: "t7", seq: 7, role: "event", kind: "reply", text: "", created_at: minutesAgo(12), data: {
      recipient_display_name: "Northgate Tenant Law", recipient_agent_id: "r2", responding_owner_display_name: "Northgate Tenant Law",
      recipient_agent_type: "firm", provenance: "human_authored", human_author_display_name: "Priya Raman",
      reply_scope: "scheduling",
      reply_text: "Hello — I can offer a call on Thursday at 10:00 or 14:30. Please bring the tenancy agreement and your check-out report.",
    } },
  ],
  "m-2": [
    { id: "u1", seq: 1, role: "user", kind: null, data: {}, text:
      "My laptop stopped charging after five weeks. I bought it from a shop in Glasgow and they say I have to deal with the manufacturer." },
  ],
  "m-new": [],
};

const preview: MandatePreview = {
  preview_hash: "pv_7f3a", grantee_agent_id: "agent-me", matter_id: "m-1",
  goal: "Ask whether they handle this and what a consultation involves",
  question: "Do you handle tenancy deposit claims, and what does a consultation involve?",
  message_types: ["service_query"],
  recipients: [
    { agent_id: "r1", display_name: "Hale & Okafor Housing Desk", agent_type: "firm", owner_display_name: "Hale & Okafor LLP",
      handle: "hale-okafor-housing", verified: true, jurisdictions: ["England & Wales"], practice_areas: ["Housing", "Landlord & tenant"] },
    { agent_id: "r3", display_name: "Westbrook Legal Intake", agent_type: "firm", owner_display_name: "Westbrook Legal",
      verified: false, jurisdictions: ["England & Wales"], practice_areas: ["Consumer"] },
  ],
  jurisdiction: "England & Wales",
  shared_facts: summaries["m-1"].confirmed_facts.map((f) => ({ key: f.key, value: f.value, confirmation_state: "confirmed" })),
  max_messages: 1, max_hop_depth: 1, max_tokens: 24000, max_model_calls: 3, max_cost_usd_nanos: 40_000_000,
};

const builder: BuilderView = {
  id: "b1", profile_id: "p1", revision: 7, state: "ready_for_approval", values_hash: "vh_19c2",
  values: {
    purpose: "Help prepare housing enquiries for our practice",
    services: "Free 30-minute first consultation. Fees are discussed with the lawyer.",
    intake: "Tenancy start and end dates; deposit amount; whether a certificate was received",
    availability: "Weekdays 9:00–17:30 UK time",
    service_mode: "automatic", review_mode: "human_review", escalation: "eviction, injunction, court date",
  },
  candidate: { field: "availability", before: "Weekdays 9:00–17:30 UK time", value: "Weekdays 9:00–18:00, Saturdays 10:00–13:00 UK time" },
  conversation: [
    { role: "builder", text: "What should your agent help clients with?" },
    { role: "owner", text: "Answer service questions about our housing practice and prepare intake for a lawyer." },
    { role: "builder", text: "Got it. When should a lawyer review a reply before it is sent?" },
    { role: "owner", text: "Anything case-specific, and anything mentioning eviction or a court date." },
    { role: "builder", text: "I've proposed a change to availability. Confirm it on the right, or keep talking." },
  ],
  missing: [],
  questions: {
    purpose: "What should your agent help clients with?", services: "Which services can it describe?",
    intake: "What should it ask first?", availability: "When are you available?",
    service_mode: "How should it answer service enquiries?", review_mode: "How should it handle case-specific requests?",
    escalation: "Which words should always trigger a review?",
  },
  can_edit: true, can_publish: true, verified: true,
  scope: { jurisdictions: ["England & Wales"], topics: ["housing", "landlord_and_tenant"] },
  config: { id: "cfg1", version: 3, hash: "sha256:9c1e…4ab0", status: "tested" },
  coverage: [
    { name: "Service enquiry is answered automatically", expected: "automatic", observed: "automatic", ok: true, failed_checks: [] },
    { name: "Case-specific request waits for review", expected: "human_review", observed: "human_review", ok: true, failed_checks: [] },
    { name: "Eviction keyword escalates", expected: "human_review", observed: "human_review", ok: true, failed_checks: [] },
  ],
  limits: [
    "Substantive advice requires current conflict clearance and exact client disclosure consent.",
    "Cannot sign, file, pay or accept representation.",
    "Shares only facts the client confirmed and chose to share.",
  ],
};

const conversation: HumanConversation = {
  review_id: null, thread_id: "th1", mode: "agent", revision: 2, controller_display_name: null,
  controlled_by_you: false, exchange_hash: "x1", originating_message_id: "pm1", can_reply: true,
  before_message_id: null,
  messages: [
    { id: "pm1", role: "client", provenance: null, author_display_name: null,
      text: "Do you handle tenancy deposit claims, and what does a consultation involve?" },
    { id: "pm2", role: "professional", provenance: "automated_under_policy", author_display_name: null,
      text: "Yes — we regularly act on unprotected-deposit claims. A first consultation is **30 minutes, free**." },
  ],
};

// Sending a message: it is saved at once, the agent "works" for a moment, then
// replies — enough to see the working indicator and the new turns.
const requests: Record<string, ConversationRequest[]> = {};
function ask(id: string, message: string, key: string) {
  const list = (turns[id] ??= []);
  list.push({ id: `u-${key}`, seq: list.length + 1, role: "user", kind: null, data: {}, text: message,
    created_at: new Date().toISOString() });
  const request: ConversationRequest = { request_id: key, client_request_id: key, user_turn_id: `u-${key}`,
    task_id: `task-${key}`, job_id: `job-${key}`, state: "running", task_state: "running",
    dispatch_state: "dispatched", reason: null, reply: null };
  requests[id] = [request];
  setTimeout(() => {
    request.state = "done";
    list.push({ id: `a-${key}`, seq: list.length + 1, role: "agent", kind: null, data: {},
      created_at: new Date().toISOString(),
      text: "Thanks — I've added that to your matter. **Next:** check whether your deposit was protected in one of the three government-approved schemes." });
  }, 2500);
  return delay(request);
}

// One contract on the tenancy matter, read and ready, with two points to confirm.
const documents: Record<string, MatterDocument[]> = {
  "m-1": [{
    id: "d1", matter_id: "m-1", state: "active", revision: 1, current_version_id: "v1",
    versions: [{ id: "v1", state: "ready", state_reason: null, detected_type: "application/pdf", size_bytes: 248_000,
      page_count: 9, uploaded_at: "2026-11-03T10:30:00Z", superseded: false, model_eligible: true,
      extraction: { status: "complete", whole_document_coverage: true, missing_pages: null } }],
  }, {
    id: "d2", matter_id: "m-1", state: "active", revision: 1, current_version_id: "v2",
    versions: [{ id: "v2", state: "quarantined", state_reason: null, detected_type: "image/jpeg", size_bytes: 1_400_000,
      page_count: 1, uploaded_at: "2026-11-11T08:10:00Z", superseded: false, model_eligible: false, extraction: null }],
  }],
};
const documentFacts: DocumentFact[] = [
  { id: "df1", anchor_id: "cl-4.2", assertion: "The deposit is £1,450, payable before the tenancy starts (clause 4.2).",
    assertion_kind: "observation", state: "candidate", uncertainty: null, revision: 1 },
  { id: "df2", anchor_id: "cl-4.5", assertion: "The landlord must protect the deposit within 30 days (clause 4.5).",
    assertion_kind: "observation", state: "candidate", uncertainty: "The clause names no scheme.", revision: 1 },
];
// The tenancy agreement's text, with the two found points where they sit.
const LEASE_TEXT = [
  "ASSURED SHORTHOLD TENANCY AGREEMENT",
  "",
  "This agreement is made between Marlowe Lettings, acting for the landlord, and Ada Morgan, the tenant, for 14 Elm Row, Bristol.",
  "",
  "3. Term",
  "3.1 The tenancy runs from 1 September 2025 to 31 August 2026.",
  "",
  "4. Rent and Deposit",
  "4.1 The rent is £1,250 a month, payable on the first day of each month.",
  "4.2 The tenant will pay a deposit of £1,450 before the tenancy starts.",
  "4.3 The deposit will be returned at the end of the tenancy, less any proper deductions agreed in writing.",
  "4.5 The landlord will protect the deposit in a government-approved scheme within 30 days of receiving it.",
  "",
  "5. Ending the Tenancy",
  "5.1 Either party may end the tenancy at the end of the term by giving at least two months' notice in writing.",
].join("\n");
function leaseAnchor(id: string, clause: string) {
  const start = LEASE_TEXT.indexOf(clause);
  return { anchor_id: id, start, end: start + clause.length, page: 1, printed_page_label: null, in_text: true };
}
const leaseText = {
  document_id: "d1", version_id: "v1", page_count: 9, text: LEASE_TEXT, truncated: false, ocr_unverified: false,
  anchors: [
    leaseAnchor("cl-4.2", "4.2 The tenant will pay a deposit of £1,450 before the tenancy starts."),
    leaseAnchor("cl-4.5", "4.5 The landlord will protect the deposit in a government-approved scheme within 30 days of receiving it."),
  ],
};
try {
  localStorage.setItem("recourse-document-names", JSON.stringify({ d1: "Tenancy agreement.pdf", d2: "Check-out photo.jpg" }));
} catch { /* preview only */ }

// The firm's website domains: one verified, one waiting for its DNS record.
const firmDomains: FirmDomain[] = [
  { id: "fd-1", domain: "haleokafor.law", state: "verified", record_name: "_recourse.haleokafor.law",
    record_value: "recourse-domain=9b2f0c4e8a1d4b7c9e3f5a6b7c8d9e0f", verified_at: "2026-11-12T09:00:00Z",
    checked_at: "2026-11-12T09:00:00Z", last_result: "matched", message: "Found the record. This domain is verified." },
  { id: "fd-2", domain: "hale-okafor.co.uk", state: "pending", record_name: "_recourse.hale-okafor.co.uk",
    record_value: "recourse-domain=0a1b2c3d4e5f60718293a4b5c6d7e8f9", verified_at: null,
    checked_at: "2026-11-13T15:20:00Z", last_result: "no_record",
    message: "No TXT record found yet. DNS changes can take a while to appear." },
];

let previewLook: { style: string; color: string; shape?: string } | null = null;

function previewInvite(id: string, email: string, permissions: string[], sentAt: string) {
  const sorted = [...permissions].sort().join(",");
  const role = sorted === "review" ? "Reviewer" : sorted === "edit" ? "Builder"
    : sorted === "connect,edit,manage_budget,manage_team,publish,review" ? "Admin" : "Custom role";
  return { id, email, permissions, role, state: "pending", created_at: sentAt, expires_at: "2026-11-23T10:00:00Z",
    expired: false, sent_at: sentAt, send_count: 1, email_status: "sent", link: `https://recourse.example/?invite=${id}`, revision: 1 };
}
const previewInvites = [previewInvite("inv-1", "j.ward@haleokafor.law", ["review"], "2026-11-09T09:00:00Z")];

const translations = new Map<string, { text: string; target_language: string }>();
const PREVIEW_TRANSLATIONS: Record<string, Record<string, string>> = {
  fr: {
    "Yes — we regularly act o": "Oui, nous intervenons régulièrement dans les litiges sur des dépôts de garantie non protégés en Angleterre.\n\nUne première consultation dure **30 minutes et est gratuite**, par téléphone ou en vidéo. Préparez votre contrat de location et vos échanges avec l'agence.",
    "Hello — I can offer a ca": "Bonjour, je peux vous proposer un appel jeudi à 10 h 00 ou à 14 h 30. Apportez le contrat de location et votre état des lieux de sortie.",
  },
  sw: {
    "Yes — we regularly act o": "Ndiyo, mara nyingi tunashughulikia madai ya amana zisizolindwa nchini Uingereza.\n\nMashauriano ya kwanza ni **dakika 30, bila malipo**, kwa simu au video. Andaa mkataba wako wa upangaji na jumbe zako na wakala.",
    "Hello — I can offer a ca": "Habari, ninaweza kukupigia simu Alhamisi saa 10:00 au 14:30. Tafadhali leta mkataba wa upangaji na ripoti ya ukaguzi wa kuhama.",
  },
  ar: {
    "Hello — I can offer a ca": "مرحبًا، يمكنني أن أعرض عليك مكالمة يوم الخميس الساعة 10:00 أو 14:30. أحضر عقد الإيجار وتقرير الفحص عند المغادرة.",
  },
};
const personHandle: { current: string; renameAfter: string | null } = { current: "quiet-river-482", renameAfter: null };

export function installFixtures() {
  Object.assign(api, {
    disclosures: () => delay({ disclosures: [] }),
    screeningInbox: () => delay({ screenings: [] }),
    myAgent: () => delay({ agent_id: "agent-me", agent_type: "personal", display_name: "Ada", status: "active",
      appearance: previewLook }),
    // The look is kept for this page session, like the server keeps it on the agent.
    setAgentAppearance: (look: { style: string; color: string; shape: string }) => {
      previewLook = look;
      return delay({ agent_id: "agent-me", agent_type: "personal", display_name: "Ada", status: "active",
        appearance: look });
    },
    coverage: () => delay({
      jurisdictions: ["England & Wales"], topics: ["housing", "consumer"], languages: ["en"],
      note: "Reviewed guidance covers England & Wales housing and consumer matters. Elsewhere, your agent helps you prepare.",
    }),
    listMatters: () => delay({ matters: [
      { id: "m-1", topic: "Tenancy deposit not returned", jurisdiction: "England & Wales", status: "open", created_at: "2026-11-03T10:24:00Z" },
      { id: "m-2", topic: "Faulty laptop refund", jurisdiction: null, status: "open", created_at: "2026-11-09T16:02:00Z" },
    ] }),
    createInquiry: () => delay(summaries["m-new"].inquiry),
    summary: (id: string) => delay(summaries[id] ?? summaries["m-new"]),
    timeline: (id: string) => delay({ turns: turns[id] ?? [] }),
    conversationRequests: (id: string) => delay(requests[id] ?? []),
    ask,
    confirmFact: (id: string) => delay(decideFact(id, true)),
    rejectFact: (id: string) => delay(decideFact(id, false)),
    agentRegistry: () => delay({ agents: [
      { agent_id: "r1", display_name: "Hale & Okafor Housing Desk", profile_id: "p1", owner_display_name: "Hale & Okafor LLP",
        jurisdictions: ["England & Wales"], practice_areas: ["Housing"], verified: true , agent_type: "firm" },
      { agent_id: "r2", display_name: "Northgate Tenant Law", profile_id: "p2", owner_display_name: "Priya Raman",
        jurisdictions: ["England & Wales"], practice_areas: ["Housing"], verified: true , agent_type: "lawyer" },
      { agent_id: "r3", display_name: "Westbrook Legal Intake", profile_id: "p3", owner_display_name: "Westbrook Legal",
        jurisdictions: ["England & Wales", "Scotland"], practice_areas: ["Consumer"], verified: false , agent_type: "firm" },
    ] }),
    previewMandate: (body: {
      recipient_agent_ids?: string[]; question?: string; goal?: string;
      requested_fact_keys?: string[]; shareable_fact_keys?: string[];
    }) => {
      const ids = body?.recipient_agent_ids;
      const recipients = ids?.length
        ? preview.recipients.filter((r) => ids.includes(r.agent_id))
        : preview.recipients;
      // Like the server: the package holds exactly the facts asked for.
      const keys = body?.requested_fact_keys ?? body?.shareable_fact_keys;
      const sharedFacts = keys
        ? preview.shared_facts.filter((f) => keys.includes(f.key))
        : preview.shared_facts;
      return delay({
        ...preview,
        goal: body?.goal || preview.goal,
        question: body?.question || preview.question,
        recipients: recipients.length ? recipients : preview.recipients,
        shared_facts: sharedFacts,
      });
    },
    // The rest of "Confirm and send": grant, open a thread, send, and a job that
    // finishes waiting for the lawyer's review (so the preview never calls a server).
    grantMandate: () => delay({
      id: "mandate-preview", goal: preview.goal, state: "active",
      allowed_recipient_agent_ids: preview.recipients.map((r) => r.agent_id),
      allowed_message_types: preview.message_types, shareable_fact_keys: [], max_messages: 1,
    }),
    openThread: (initiator: string, recipient: string) =>
      delay({ thread_id: `thread-${recipient}`, initiator_agent_id: initiator, recipient_agent_id: recipient }),
    sendMessage: (_agent: string, body: { recipient_agent_id: string }) =>
      delay({ message_id: `msg-${body.recipient_agent_id}`, job_id: `job-${body.recipient_agent_id}`, state: "accepted" }),
    jobStatus: (jobId: string) => delay({
      job_id: jobId, state: "done", outcome: "review_opened", reply_message_id: null,
      review_opened: true, waiting_for_review: true, reply_text: null,
    }),
    account: () => delay({ account_role: null, has_practice: true, is_operator: true,
      chat_languages: ["en", "fr", "sw", "ar"],
      handle: personHandle.current, handle_rename_after: personHandle.renameAfter }),
    // The person's own private handle (D54): one change, then 30 days to wait.
    setAccountHandle: (handle: string) => {
      if (handle !== personHandle.current) {
        personHandle.current = handle;
        personHandle.renameAfter = new Date(Date.now() + 30 * 86_400_000).toISOString();
      }
      return delay({ account_role: "professional", has_practice: true, is_operator: true,
        chat_languages: ["en", "fr", "sw", "ar"],
        handle: personHandle.current, handle_rename_after: personHandle.renameAfter });
    },
    // Translation (.kiro/drafts/multilingual R11): queued, then done a moment later.
    translate: (body: { text: string; target_language: string }) => {
      const id = `tr-${body.target_language}-${translations.size}`;
      translations.set(id, body);
      return delay({ id, state: "queued", target_language: body.target_language, source_language: null,
        text: null, same_language: false, error_code: null });
    },
    translation: (id: string) => {
      const body = translations.get(id)!;
      const known = PREVIEW_TRANSLATIONS[body.target_language]?.[body.text.slice(0, 24)];
      return delay({ id, state: "done", target_language: body.target_language, source_language: "en",
        text: known ?? `[${body.target_language}] ${body.text}`, same_language: body.target_language === "en",
        error_code: null }, 900);
    },
    // Records what was saved, so browser tests can check it reached the account.
    setAccountRole: (role: "personal" | "professional") => {
      (globalThis as { __savedAccountRole?: string }).__savedAccountRole = role;
      return delay({ account_role: role, has_practice: true, is_operator: true });
    },
    lawyerMatches: (matterId: string | null, q = "") => {
      const all = [
        { agent_id: "r1", display_name: "Hale & Okafor Housing Desk", profile_id: "p1", owner_display_name: "Hale & Okafor LLP",
          jurisdictions: ["England & Wales"], practice_areas: ["housing", "landlord_and_tenant"], verified: true, agent_type: "firm", handle: "hale-okafor-housing",
          firm_handle: "hale-okafor", domains: ["haleokafor.law"],
          reasons: ["Acts in England & Wales", "Handles housing, landlord and tenant"] },
        { agent_id: "r2", display_name: "Northgate Tenant Law", profile_id: "p2", owner_display_name: "Priya Raman",
          jurisdictions: ["England & Wales"], practice_areas: ["landlord_and_tenant"], verified: true, agent_type: "lawyer", handle: "northgate-tenant-law",
          reasons: ["Acts in England & Wales", "Handles landlord and tenant"] },
        { agent_id: "r3", display_name: "Westbrook Consumer Desk", profile_id: "p3", owner_display_name: "Westbrook Legal",
          jurisdictions: ["Scotland"], practice_areas: ["consumer"], verified: true, agent_type: "firm", handle: "westbrook-consumer",
          reasons: ["Acts in Scotland", "Handles consumer"] },
      ];
      const m = matterId ? summaries[matterId]?.inquiry : null;
      const place = m?.jurisdiction ?? null;
      const matches = place ? all.filter((a) => a.jurisdictions.includes(place)) : q ? all.filter((a) =>
        `${a.practice_areas} ${a.jurisdictions} ${a.display_name}`.toLowerCase().includes(q.toLowerCase().split(" ")[0])) : all;
      return delay({ matches, matter_id: matterId, matter_topic: m?.topic ?? null, matter_jurisdiction: place, query: q });
    },
    listDocuments: (id: string) => delay({ documents: documents[id] ?? [] }),
    documentFacts: () => delay({ facts: documentFacts }),
    documentText: (_m: string, documentId: string) => documentId === "d1"
      ? delay(leaseText) : Promise.reject(new Error("Not found")),
    decideDocumentFact: (_m: string, factId: string, decision: string) => delay({
      ...documentFacts.find((f) => f.id === factId)!, state: decision === "confirm" ? "confirmed" : "rejected" }),
    uploadDocument: (id: string, file: File) => {
      const doc: MatterDocument = { id: `d-${Date.now()}`, matter_id: id, state: "active", revision: 1, current_version_id: "vx",
        versions: [{ id: "vx", state: "scanning", state_reason: null, detected_type: file.type || "application/pdf",
          size_bytes: file.size, page_count: null, uploaded_at: new Date().toISOString(), superseded: false,
          model_eligible: false, extraction: null }] };
      (documents[id] ??= []).push(doc);
      return delay({ document: doc, deduplicated: false }, 400);
    },
    // Professional console
    // Approving or rejecting a draft in the preview never reaches a server.
    approveReview: (reviewId: string) =>
      delay({ review_id: reviewId, state: "approved", sent_message_id: `msg-${reviewId}` }),
    rejectReview: (reviewId: string) => delay({ review_id: reviewId, state: "rejected" }),
    reviewInbox: () => delay({
      reviews: [{
        review_id: "rv1", reviewer_agent_id: "r1", recipient_agent_id: "b", content_hash: "h", content_available: true,
        hold_reason: null, state: "pending",
        draft_content: "Thanks for getting in touch. Our housing team can usually see new clients within three working days. Would you like us to suggest times for a free 30-minute call?",
      }, {
        review_id: "rv2", reviewer_agent_id: "r1", recipient_agent_id: "c", content_hash: null, content_available: false,
        hold_reason: "Client permission for this matter was paused. The draft is held until it is renewed.", state: "held",
        draft_content: null,
      }],
      private_drafts: [],
    }),
    humanConversations: () => delay({ conversations: [] }),
    professionalConversations: () => delay({ conversations: [
      { thread_id: "th1", agent_display_name: "Hale & Okafor Housing Desk", agent_handle: "hale-okafor-housing", updated_at: "2026-11-11T09:42:00Z" },
      { thread_id: "th2", agent_display_name: "Hale & Okafor Housing Desk", agent_handle: "hale-okafor-housing", updated_at: "2026-11-10T16:05:00Z" },
    ] }),
    professionalConversation: () => delay(conversation),
    humanConversation: () => delay({ ...conversation, review_id: "rv1" }),
    myProfiles: () => delay([{
      id: "p1", agent_id: "r1", agent_type: "firm", display_name: "Hale & Okafor Housing Desk", organisation_id: "f1",
      jurisdictions: ["England & Wales"], practice_areas: ["Housing"], languages: ["en"],
      publication_state: "draft", verified: true,
      handle: "hale-okafor-housing", handle_state: "pending", handle_expires_at: "2026-12-11T10:00:00Z",
    }]),
    checkHandle: (handle: string) => {
      if (handle.startsWith("northgate-")) {
        return delay({ handle, available: false, reason: "firm_prefix", similar_to: "northgate",
          message: "Handles that start with @northgate- belong to Northgate Tenant Law.",
          suggestions: ["hale-okafor-tenancy"] }, 200);
      }
      const taken: Record<string, string> = { "hale-okafor": "hale-okafor", "haleokafor": "hale-okafor", "ha1e-okafor": "hale-okafor" };
      const holder = taken[handle];
      return delay(holder
        ? { handle, available: false, reason: holder === handle ? "taken" : "too_similar",
            message: holder === handle ? `@${handle} is taken.` : `Too similar to @${holder}.`, similar_to: holder,
            suggestions: ["hale-okafor-lagos", "hale-okafor-housing-2"] }
        : handle === "admin"
          ? { handle, available: false, reason: "reserved", message: "This handle is reserved.", similar_to: null, suggestions: [] }
          : { handle, available: true, reason: null, message: null, similar_to: null, suggestions: [] }, 200);
    },
    claimHandle: (_id: string, handle: string) => delay({ id: "p1", agent_id: "r1", agent_type: "firm",
      display_name: "Hale & Okafor Housing Desk", organisation_id: "f1", jurisdictions: ["England & Wales"],
      practice_areas: ["Housing"], languages: ["en"], publication_state: "draft", verified: true,
      handle, handle_state: "pending", handle_expires_at: "2026-12-11T10:00:00Z" }),
    firms: () => delay({ user_id: "usr_9f2c71", permissions: [], firms: [
      { id: "f1", name: "Hale & Okafor LLP", permissions: ["edit", "publish", "review", "manage_budget", "manage_team"],
        handle: "hale-okafor", handle_state: "active", handle_expires_at: null, handle_rename_after: null,
        handle_revision: 2 },
    ] }),
    claimFirmHandle: (_id: string, handle: string) => delay({ id: "f1", name: "Hale & Okafor LLP",
      permissions: ["edit", "publish", "review", "manage_budget", "manage_team"], handle, handle_state: "active",
      handle_expires_at: null, handle_rename_after: "2026-12-14T10:00:00Z", handle_revision: 3 }),
    firmDomains: () => delay({ domains: firmDomains.filter((d) => d.state !== "removed") }),
    addFirmDomain: (_id: string, domain: string) => {
      const name = domain.toLowerCase();
      const row: FirmDomain = { id: `fd-${firmDomains.length + 1}`, domain: name, state: "pending",
        record_name: `_recourse.${name}`, record_value: "recourse-domain=5c1e9a0b7d3f4e2a8b6c0d9e1f2a3b4c",
        verified_at: null, checked_at: null, last_result: null, message: null };
      firmDomains.push(row);
      return delay(row);
    },
    checkFirmDomain: (_id: string, domainId: string) => {
      const row = firmDomains.find((d) => d.id === domainId)!;
      Object.assign(row, { checked_at: new Date().toISOString(), last_result: "no_record",
        message: "No TXT record found yet. DNS changes can take a while to appear." });
      return delay(row, 300);
    },
    removeFirmDomain: (_id: string, domainId: string) => {
      firmDomains.find((d) => d.id === domainId)!.state = "removed";
      return delay(undefined);
    },
    // Invitations: one waiting, sent two days ago. None addressed to the preview account.
    firmInvitations: () => delay({ email_enabled: true, invitations: previewInvites }),
    inviteColleague: (_id: string, body: { email: string; permissions: string[] }) => {
      const inv = previewInvite(`inv-${Date.now()}`, body.email.trim().toLowerCase(), body.permissions, "2026-11-11T10:00:00Z");
      previewInvites.unshift(inv);
      return delay(inv);
    },
    resendInvitation: (_id: string, invitationId: string) =>
      delay({ ...previewInvites.find((i) => i.id === invitationId)!, sent_at: new Date().toISOString() }),
    revokeInvitation: (_id: string, invitationId: string) => {
      const i = previewInvites.findIndex((x) => x.id === invitationId);
      const [gone] = previewInvites.splice(i, 1);
      return delay({ ...gone, state: "revoked" });
    },
    myInvitations: () => delay({ invitations: [], email_verified: true }),
    team: () => delay({ members: [
      { user_id: "usr_9f2c71", display_name: "Amara Okafor", permissions: ["edit", "publish", "review", "connect", "manage_budget", "manage_team"], active: true, revision: 1 },
      { user_id: "usr_41aa0e", display_name: "Daniel Hale", permissions: ["review"], active: true, revision: 2 },
    ] }),
    builder: () => delay(builder),
    networkingProfiles: () => delay([{ id: "p1", display_name: "Hale & Okafor Housing Desk", available: true }]),
    connections: () => delay({ connections: [
      { id: "cn1", revision: 1, state: "pending", peer_profile_id: "p2", peer_display_name: "Northgate Tenant Law",
        direction: "incoming", blocked_by_you: false, can_request: false, can_respond: true },
      { id: "cn2", revision: 3, state: "accepted", peer_profile_id: "p4", peer_display_name: "Carver Employment Chambers",
        direction: "none", blocked_by_you: false, can_request: false, can_respond: false },
    ], before: null }),
    connectionDirectory: () => delay({ profiles: [
      { id: "p3", display_name: "Westbrook Legal", connection: null, can_request: true },
    ], after: null }),
  });
  installLaterFixtures();
  installWave2PreviewRouter();
}

// Memory, matter lifecycle, lawyer work and consultations (added with their UI).
const now = "2026-11-19T10:00:00Z";
const memory = (id: string, memory_class: string, key: string, value: string, extra: object = {}) => ({
  id, memory_class, origin: "user_assertion", confirmation_state: "confirmed", state: "active", revision: 1,
  inquiry_id: memory_class === "matter" ? "m-1" : null, fact_id: null, key, value, source_turn_id: null,
  source_quote: null, source_pointer: null, provenance_event_id: null, attributed_to_agent_id: null,
  sensitivity: "ordinary", retention_state: "normal", applicable_date: null, supersedes_id: null,
  matters_using: memory_class === "matter" ? ["m-1"] : [], ...extra,
});
const screenings = [{ id: "scr1", recipient_agent_id: "r1", state: "cleared", revision: 3,
  expires_at: "2026-12-19T10:00:00Z", package_hash: "a".repeat(64) }];
const memoryItems = [
  memory("mem1", "profile", "preferred_contact", "Email, weekday mornings"),
  memory("mem2", "matter", "deposit_amount", "£1,450", { origin: "extracted",
    source_quote: "I paid a deposit of £1,450 when I moved in." }),
  memory("mem3", "matter", "tenancy_end", "31 August 2026", { state: "disputed", revision: 2 }),
  memory("mem4", "matter", "tenancy_end", "30 August 2026", { state: "superseded" }),
];
function installLaterFixtures() {
  Object.assign(api, {
    memories: () => delay({ cross_session_preferences_enabled: true, items: [...memoryItems] }),
    rememberPreference: (key: string, value: string) => {
      const item = memory(`mem${memoryItems.length + 1}`, "profile", key, value);
      memoryItems.unshift(item);
      return delay(item);
    },
    matterMemory: (id: string) => delay({ inquiry_id: id, exclude_from_long_term_memory: false,
      minimal_record_notice: "" }),
    setCrossSessionMemory: (enabled: boolean) => delay({ cross_session_preferences_enabled: enabled }),
    matterExports: () => delay({ exports: [{ id: "ex1", matter_id: "m-1", matter_revision: 4, state: "ready",
      format_version: "1", exported_at: "2026-11-18T16:20:00Z", package_hash: "9c1e".padEnd(64, "0"),
      package_reference: null, stale_reason: null, package: null }] }),
    setMatterMemory: (id: string, exclude: boolean) => delay({ inquiry_id: id, exclude_from_long_term_memory: exclude,
      minimal_record_notice: "A minimal record that this chat existed is kept for 30 days." }),
    listMatterScreenings: () => delay({ screenings }),
    sharedPackages: () => delay({ shared_packages: [] }),
    listMatterConsultations: () => delay({ consultations: [{
      id: "cp1", matter_id: "m-1", recipient_agent_id: "r1", recipient_display_name: "Hale & Okafor Housing Desk",
      purpose: "consultation_request", fields: ["facts"], state: "accepted_request", state_reason: null,
      is_terminal: true, revision: 3, package_hash: "b".repeat(64), included_fact_keys: ["deposit_amount"],
      included_file_ids: [], included_excerpt_ids: [], approved_at: now, delivered_at: now, decided_at: now,
      decision_reason_code: "available_for_consultation", is_booking: false, is_engagement: false }] }),
    consultationInbox: () => delay({ consultations: [{
      id: "ci1", package_id: "cp2", recipient_agent_id: "r1", recipient_display_name: "Hale & Okafor Housing Desk",
      client_display_label: "Prospective client", state: "delivered", is_terminal: false,
      package_hash: "c".repeat(64), package_revision: 2, delivered_at: now, decided_at: null,
      decision_reason_code: null, is_booking: false, is_engagement: false,
      approved_payload: { facts: [{ key: "deposit_amount", value: "£1,450" }, { key: "jurisdiction", value: "England & Wales" }],
        open_questions: ["Can I claim three times the deposit?"], summary: "Landlord has not protected or returned the deposit.",
        file_ids: [], excerpt_ids: [] } }] }),
    listNotifications: () => delay({
      notifications: [
        {
          id: "ntf-1",
          type: "billing_update",
          status_code: "quote_sent",
          object_type: "billing",
          object_id: "q-preview-1",
          matter_id: "m-1",
          task_id: null,
          deduplication_key: "billing:q-preview-1:quote_sent",
          created_at: minutesAgo(12),
          read_at: null,
        },
        {
          id: "ntf-2",
          type: "referral_update",
          status_code: "referral_awaiting_lawyer",
          object_type: "referral",
          object_id: "ref-preview-in-1",
          matter_id: null,
          task_id: null,
          deduplication_key: "referral:ref-preview-in-1:awaiting_lawyer",
          created_at: minutesAgo(25),
          read_at: null,
        },
        {
          id: "ntf-3",
          type: "screening_updated",
          status_code: "screening_cleared",
          object_type: "screening",
          object_id: "scr1",
          matter_id: "m-1",
          task_id: null,
          deduplication_key: "screening:scr1:cleared",
          created_at: minutesAgo(45),
          read_at: minutesAgo(30),
        },
      ],
      unread_count: 2,
    }),
    markNotificationRead: (id: string) => delay({
      notification: {
        id,
        type: "billing_update",
        status_code: "quote_sent",
        object_type: "billing",
        object_id: "q-preview-1",
        matter_id: "m-1",
        task_id: null,
        deduplication_key: `billing:${id}:read`,
        created_at: minutesAgo(12),
        read_at: new Date().toISOString(),
      },
      unread_count: 1,
    }),
    previewSubstantiveConsent: (matterId: string, body: { recipient_agent_id: string; purpose: string; permitted_fields: string[] }) => delay({
      matter_id: matterId,
      recipient_agent_id: body.recipient_agent_id,
      screening_id: "scr1",
      screening_revision: 3,
      purpose: body.purpose,
      permitted_fields: body.permitted_fields,
      fact_keys: ["jurisdiction", "tenancy_type", "deposit_amount"],
      file_ids: [],
      excerpt_ids: [],
      package_revision: 1,
      package_hash: "d".repeat(64),
      reply_scope: "legal_advice",
      valid_days: 30,
      gate_open: true,
    }),
    createSubstantiveConsent: (matterId: string, body: {
      recipient_agent_id: string; screening_id: string; screening_revision: number;
      purpose: string; permitted_fields: string[]; fact_keys: string[];
      file_ids: string[]; excerpt_ids: string[]; package_revision: number;
      package_hash: string; reply_scope: string; valid_days: number;
    }) => delay({
      id: "sc-1",
      matter_id: matterId,
      recipient_agent_id: body.recipient_agent_id,
      screening_id: body.screening_id,
      screening_revision: body.screening_revision,
      purpose: body.purpose,
      permitted_fields: body.permitted_fields,
      fact_keys: body.fact_keys,
      file_ids: body.file_ids,
      excerpt_ids: body.excerpt_ids,
      package_revision: body.package_revision,
      package_hash: body.package_hash,
      reply_scope: body.reply_scope,
      expires_at: "2026-12-21T10:00:00Z",
      revoked_at: null,
    }),
  });
  const live = { ...builder, state: "published", candidate: {}, config: { id: "c3", version: 3, hash: "h3", status: "published" },
    scope: { jurisdictions: ["England & Wales", "Wales"], topics: ["housing", "landlord_and_tenant"] },
    versions: [
      { id: "c3", version: 3, status: "published", content_hash: "h3", has_policy: false, published_by_user_id: "u1" },
      { id: "c2", version: 2, status: "revoked", content_hash: "h2", has_policy: false, published_by_user_id: "u1" },
    ] };
  const draftProfiles = [{ id: "p1", agent_id: "r1", agent_type: "firm" as const, display_name: "Hale & Okafor Housing Desk",
    organisation_id: "f1", jurisdictions: ["England & Wales"], practice_areas: ["Housing"], languages: ["en"],
    publication_state: "draft" as const, verified: true, handle: "hale-okafor-housing", handle_state: "pending" as const,
    handle_expires_at: "2026-12-11T10:00:00Z" }];
  const liveProfiles: Array<{
    id: string; agent_id: string; agent_type: "firm"; display_name: string; organisation_id: string;
    jurisdictions: string[]; practice_areas: string[]; languages: string[];
    publication_state: "published" | "paused"; verified: boolean; handle: string; handle_state: "active";
    paused_at?: string | null;
  }> = [{ id: "p1", agent_id: "r1", agent_type: "firm", display_name: "Hale & Okafor Housing Desk",
    organisation_id: "f1", jurisdictions: ["England & Wales"], practice_areas: ["Housing"], languages: ["en"],
    publication_state: "published", verified: true, handle: "hale-okafor-housing", handle_state: "active" }];
  Object.assign(api, {
    builder: () => delay(location.hash === "#live" ? live : builder),
    myProfiles: () => delay(location.hash === "#live" ? liveProfiles : draftProfiles),
    pauseProfile: (id: string) => {
      const pausedAt = new Date().toISOString();
      for (const p of liveProfiles) {
        if (p.id === id) Object.assign(p, { publication_state: "paused", paused_at: pausedAt });
      }
      return delay({ id, publication_state: "paused", paused_at: pausedAt });
    },
    resumeProfile: (id: string) => {
      for (const p of liveProfiles) {
        if (p.id === id) Object.assign(p, { publication_state: "published", paused_at: null });
      }
      return delay({ id, publication_state: "published", paused_at: null });
    },
  });
}
