"""API request/response schemas. Distinct from ORM models and LLM output models.
Response schemas distinguish lifecycle states (draft/sent/delivered/...) and never
leak storage keys or other users' data.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator


class BillingCapabilitiesSummary(BaseModel):
    capabilities: dict[str, Literal["not_built", "disabled", "blocked", "available"]]
    live_charging_enabled: bool = False
    agent_money_actions_allowed: bool = False
    note: str


class CoverageResponse(BaseModel):
    jurisdictions: list[str]
    topics: list[str]
    languages: list[str]
    note: str
    # Present only when the live corpus flag is on.
    status: str | None = None
    code: str | None = None
    counts: dict[str, int | None] | None = None
    jurisdiction_document_counts: dict[str, int] | None = None
    # Present only when public-API legal adapters or web grounding are explicitly enabled.
    # Strictly separated from `jurisdictions` (verified `open_alvary_official` corpus).
    public_api_jurisdictions: list[str] | None = None
    grounded_jurisdictions: list[str] | None = None
    # Present when requested via `include_billing=true` or when live provider billing is enabled.
    billing_capabilities: BillingCapabilitiesSummary | None = None


class CreateInquiryRequest(BaseModel):
    jurisdiction: str | None = None
    topic: str | None = None
    conversation_language: str = "en"
    desired_outcome: str | None = None


class FactView(BaseModel):
    id: str
    key: str
    value: str
    origin: str
    confirmation_state: str
    version: int
    # Provenance for extracted candidate facts: the turn and exact quote they
    # were proposed from, and whether a controlled domain key was used.
    source_turn_id: str | None = None
    source_quote: str | None = None
    controlled_key: bool = True


class InquiryResponse(BaseModel):
    id: str
    jurisdiction: str | None
    topic: str | None
    conversation_language: str
    desired_outcome: str | None
    status: str
    revision: int
    # The owner's own name for the chat, when they gave one (owner-only).
    title: str | None = None


class InquirySummaryResponse(BaseModel):
    inquiry: InquiryResponse
    confirmed_facts: list[FactView]
    open_questions: list[FactView] = Field(
        default_factory=list, description="candidate facts awaiting confirmation"
    )


class TimelineTurnView(BaseModel):
    id: str
    role: str                    # user | agent | system | event
    text: str
    kind: str | None = None      # event subtype for role == event
    data: dict[str, Any] = Field(default_factory=dict)
    seq: int
    created_at: str | None = None  # ISO 8601; shown as the message time


class TimelineResponse(BaseModel):
    turns: list[TimelineTurnView]


class MatterSummaryItem(BaseModel):
    id: str
    topic: str | None
    jurisdiction: str | None
    status: str
    created_at: str
    # The start of the owner's first message, so chats without a topic are
    # told apart in the list. Owner-only, like the rest of this response.
    preview: str | None = None
    # The owner's own name for the chat, when they gave one.
    title: str | None = None


class MatterListResponse(BaseModel):
    matters: list[MatterSummaryItem]


class AddFactRequest(BaseModel):
    key: str
    value: str
    origin: str = "user_assertion"


class CorrectFactRequest(BaseModel):
    new_value: str


class RenameInquiryRequest(BaseModel):
    # Empty clears the name, and the chat is named from its topic or first message again.
    title: str = Field(max_length=200)


class RenameAgentRequest(BaseModel):
    # Empty goes back to the default name.
    display_name: str = Field(max_length=200)


class UpdateInquiryRequest(BaseModel):
    jurisdiction: str | None = None
    topic: str | None = None
    desired_outcome: str | None = None


# --- Network and durable-task schemas ---------------------------------------
class AccountView(BaseModel):
    # "personal", "professional", or null when not chosen yet.
    account_role: str | None
    # Whether the person owns a professional profile (and so has a practice).
    has_practice: bool
    # Server-derived platform operator flag (configured via OPERATOR_SUBJECTS).
    is_operator: bool = False
    # A signed-out visitor using guest chat (.kiro/drafts/guest-chat.md).
    is_guest: bool = False
    # The interface language the person chose (.kiro/drafts/multilingual).
    preferred_language: str = "en"
    # Languages chat (and translation) works in now; English is always one.
    chat_languages: list[str] = Field(default_factory=lambda: ["en"])
    # The person's own handle, without the @ (D54). Private: only its owner is
    # ever shown it. Null for a guest.
    handle: str | None = None
    # When the person may next change their handle; null when they may now.
    handle_rename_after: datetime | None = None


class AccountLanguageUpdate(BaseModel):
    language: str = Field(min_length=2, max_length=16)


class GuestSessionResponse(BaseModel):
    token: str
    expires_at: datetime
    free_replies: int


class GuestStatusResponse(BaseModel):
    free_replies: int
    replies_used: int
    expires_at: datetime


class GuestClaimRequest(BaseModel):
    token: str = Field(min_length=1, max_length=4096)


class GuestClaimResponse(BaseModel):
    outcome: Literal["adopted"]
    matter_ids: list[str]


class AccountRoleUpdate(BaseModel):
    account_role: Literal["personal", "professional"]


class AccountHandleUpdate(BaseModel):
    handle: str = Field(max_length=64)


# The looks a person can choose for their own agent: a body shape, a face and a
# colour. Every look has a face with eyes, so "your agent" never looks like a
# professional's agent (a rounded square with initials).
AGENT_AVATAR_STYLES = ("classic", "smile", "calm", "wink", "owl", "specs", "spark", "sprout")
AGENT_AVATAR_SHAPES = ("pebble", "blob", "cloud", "flower", "cookie", "shield", "arch", "hex")
AGENT_AVATAR_COLORS = (
    "blue", "indigo", "violet", "plum", "rose", "orange", "gold", "olive", "cyan",
)
AgentAvatarStyle = Literal["classic", "smile", "calm", "wink", "owl", "specs", "spark", "sprout"]
AgentAvatarColor = Literal[
    "blue", "indigo", "violet", "plum", "rose", "orange", "gold", "olive", "cyan",
]
AgentAvatarShape = Literal["pebble", "blob", "cloud", "flower", "cookie", "shield", "arch", "hex"]


class AgentAppearance(BaseModel):
    style: AgentAvatarStyle
    color: AgentAvatarColor
    # Looks saved before shapes existed are round: "pebble".
    shape: AgentAvatarShape = "pebble"


class MyAgentResponse(BaseModel):
    agent_id: str
    agent_type: str
    display_name: str
    status: str
    # Null until the person picks a look; the app then shows the default.
    appearance: AgentAppearance | None = None


class GrantMandateRequest(BaseModel):
    """Grant a mandate from a confirmed disclosure preview.

    The scope (recipients, message types, shareable fact keys, jurisdiction,
    budget) is NOT taken from this request: it is taken from the server-stored
    preview identified by `preview_hash`. The grant is refused (409 stale) if
    live state no longer matches the previewed package.
    """

    preview_hash: str


class PreviewMandateRequest(BaseModel):
    grantee_agent_id: str
    matter_id: str
    goal: str
    # The exact question the user wants asked. Part of the previewed/hashed
    # package so the user consents to exactly what is sent; the send refuses a
    # payload question that differs from this.
    question: str
    recipient_agent_ids: list[str] = Field(default_factory=list)
    message_types: list[str] = Field(default_factory=list)
    # Confirmed fact keys the user chose to share. Default none (minimal).
    requested_fact_keys: list[str] = Field(default_factory=list)
    max_messages: int = Field(default=6, ge=0)
    max_hop_depth: int = Field(default=0, ge=0, le=32)
    max_tokens: int | None = Field(default=None, ge=0, le=1000000000)
    max_cost_usd_nanos: int | None = Field(default=None, ge=0, le=1000000000000)
    max_model_calls: int | None = Field(default=None, ge=0, le=1000000, strict=True)


class DisclosureRecipientView(BaseModel):
    agent_id: str
    display_name: str
    agent_type: str
    owner_display_name: str
    verified: bool
    jurisdictions: list[str]
    practice_areas: list[str]
    # Shown beside the name where the person approves sharing (docs/14).
    handle: str | None = None
    # The firm's handle and the domains it has shown it controls (Requirement 37.9).
    firm_handle: str | None = None
    domains: list[str] = Field(default_factory=list)


class DisclosureFactView(BaseModel):
    key: str
    value: str
    confirmation_state: str


class MandatePreviewResponse(BaseModel):
    """Exactly what will be shared, shown before any mandate or message. The
    user confirms this package; the grant binds to `preview_hash`."""

    preview_hash: str
    grantee_agent_id: str
    matter_id: str
    goal: str
    question: str
    message_types: list[str]
    recipients: list[DisclosureRecipientView]
    jurisdiction: str
    shared_facts: list[DisclosureFactView]
    max_messages: int
    max_hop_depth: int
    max_tokens: int
    max_cost_usd_nanos: int
    max_model_calls: int


class MandateResponse(BaseModel):
    id: str
    goal: str
    state: str
    allowed_recipient_agent_ids: list[str]
    allowed_message_types: list[str]
    shareable_fact_keys: list[str]
    max_messages: int


class MandateListResponse(BaseModel):
    mandates: list[MandateResponse]


class CreateTaskRequest(BaseModel):
    agent_id: str
    matter_id: str | None = None
    goal: str = Field(min_length=1, max_length=10000)
    max_messages: int = Field(default=6, ge=0)
    max_hop_depth: int = Field(default=0, ge=0, le=32)
    parent_task_id: str | None = None
    recipient_agent_id: str | None = None
    expires_at: AwareDatetime | None = None
    max_tokens: int | None = Field(default=None, ge=0, le=1000000000)
    max_cost_usd_nanos: int | None = Field(default=None, ge=0, le=1000000000000)
    max_model_calls: int | None = Field(default=None, ge=0, le=1000000, strict=True)


class TaskResponse(BaseModel):
    id: str
    goal: str
    state: str
    state_revision: int
    messages_used: int
    max_messages: int
    cancel_requested: bool
    paused_from_state: str | None = None
    budget_wait_id: str | None = None
    stop_reason: str | None = None
    parent_task_id: str | None = None
    recipient_agent_id: str | None = None
    max_hop_depth: int = 0
    expires_at: datetime | None = None
    max_tokens: int
    tokens_used: int
    tokens_reserved: int
    max_cost_usd_nanos: int
    max_model_calls: int | None
    cost_accounted_usd_nanos: int
    cost_reserved_usd_nanos: int


class MessageView(BaseModel):
    id: str
    client_message_id: str
    sender_agent_id: str
    recipient_agent_id: str
    message_type: str
    purpose: str | None
    provenance: str | None
    # The sender's own words, returned only to the person who sent them.
    own_text: str | None = None


class ThreadView(BaseModel):
    thread_id: str
    participants: list[str]
    messages: list[MessageView]


# --- Peer-message send schemas ----------------------------------------------
class OpenThreadRequest(BaseModel):
    initiator_agent_id: str
    recipient_agent_id: str
    matter_id: str | None = None
    purpose: str | None = None


class OpenThreadResponse(BaseModel):
    thread_id: str
    initiator_agent_id: str
    recipient_agent_id: str


class SendMessageRequest(BaseModel):
    thread_id: str
    client_message_id: str
    recipient_agent_id: str
    message_type: str
    purpose: str
    payload: str = "{}"
    task_id: str | None = None
    mandate_id: str | None = None
    disclosed_fact_keys: list[str] = Field(default_factory=list)


# --- Agent conversation schemas ---------------------------------------------
class TranslationRequest(BaseModel):
    """Translate one chat text (.kiro/drafts/multilingual, Requirement 11)."""
    matter_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=8000, pattern=r"\S")
    target_language: str = Field(min_length=2, max_length=16)
    client_request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class TranslationView(BaseModel):
    id: str
    # queued | running | done | failed
    state: str
    target_language: str
    source_language: str | None
    # The translation once done; never the original.
    text: str | None
    # The text was already in the target language and is shown unchanged.
    same_language: bool
    error_code: str | None


class RerunReplyRequest(BaseModel):
    # The failed attempt's task, as the client last saw it. A repeat after the
    # reply was already run again returns the current request unchanged.
    expected_task_id: str = Field(min_length=1, max_length=64)


class AskAgentRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000, pattern=r"\S")
    client_request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    # Deprecated: facts are now extracted as discrete candidates with provenance
    # and confirmed explicitly by the user. Kept optional for compatibility; it
    # no longer collapses the message into a single confirmed "note".
    remember_as: str | None = None


class AgentReplyResponse(BaseModel):
    text: str
    model: str
    is_legal_authority: bool
    confirmed_facts: list[FactView]
    # Discrete candidate facts the model proposed from this message, awaiting the
    # user's confirm/reject. Never shared until confirmed.
    candidate_facts: list[FactView] = Field(default_factory=list)
    # Typed research-release reply (research-reply-1) when this turn is a legal
    # assessment outcome; None for ordinary preparation replies.
    assessment: dict[str, Any] | None = None


class ConversationRequestView(BaseModel):
    request_id: str
    client_request_id: str
    user_turn_id: str
    task_id: str
    job_id: str
    state: str
    task_state: str
    dispatch_state: str
    reason: str | None = None
    reply: AgentReplyResponse | None = None


# --- Firm reply and review-gate schemas -------------------------------------
class FirmReplyRequest(BaseModel):
    thread_id: str
    firm_agent_id: str
    client_message_id: str
    # "service_information" -> automated-under-policy result
    # "review_request"      -> opens a lawyer-review gate (substantive)
    kind: str
    purpose: str
    substantive_content: str | None = None


class ReviewGateView(BaseModel):
    review_id: str
    task_id: str | None
    reviewer_agent_id: str
    state: str
    content_hash: str


class FirmReplyResponse(BaseModel):
    message: MessageView | None
    review_gate: ReviewGateView | None


# --- Professional profile / configuration schemas ---------------------------
class CreateProfileRequest(BaseModel):
    display_name: str
    # Optional: create the profile for an organisation (firm agent). The caller
    # must be an active member with the 'publish' permission.
    organisation_id: str | None = None
    jurisdictions: list[str] = Field(default_factory=list)
    practice_areas: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=lambda: ["en"])


class ProfileResponse(BaseModel):
    organisation_id: str | None = None
    id: str
    agent_id: str
    agent_type: str
    display_name: str
    jurisdictions: list[str]
    practice_areas: list[str]
    languages: list[str]
    publication_state: str
    verified: bool
    # The latest verification check for the owner's set-up view: none | pending |
    # verified | rejected | revoked, and when its evidence was sent.
    verification_status: str = "none"
    verification_submitted_at: str | None = None
    # The agent's handle (docs/14): active once published, pending for a draft.
    handle: str | None = None
    handle_state: str | None = None
    handle_expires_at: str | None = None
    # When the handle can next be changed, for a published agent.
    handle_rename_after: str | None = None
    paused_at: str | None = None
    suspended_at: str | None = None
    suspension_reason: str | None = None


class ProfileModerationReasonRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class HandleClaimRequest(BaseModel):
    handle: str = Field(max_length=64)
    expected_revision: int | None = None


class HandleCheckResponse(BaseModel):
    handle: str
    available: bool
    reason: str | None = None
    message: str | None = None
    similar_to: str | None = None
    suggestions: list[str] = Field(default_factory=list)


class HandleAgent(BaseModel):
    """One Listed agent of a firm, as a firm handle resolves."""
    agent_id: str
    profile_id: str
    handle: str
    display_name: str
    agent_type: str
    verified: bool


class HandleResolution(BaseModel):
    handle: str
    # active | moved | unavailable
    status: str
    moved_to: str | None = None
    agent_id: str | None = None
    profile_id: str | None = None
    display_name: str | None = None
    agent_type: str | None = None
    verified: bool | None = None
    # "agent", or "firm" for a firm handle or a verified domain (Requirement 34).
    kind: str = "agent"
    organisation_id: str | None = None
    firm_name: str | None = None
    firm_handle: str | None = None
    domains: list[str] = Field(default_factory=list)
    agents: list[HandleAgent] = Field(default_factory=list)


class SubmitVerificationEvidenceRequest(BaseModel):
    # Owners submit evidence only. They cannot set the outcome, reviewer or expiry.
    check_type: str = Field(min_length=1, max_length=64)
    evidence_reference: str | None = Field(default=None, max_length=255)


class VerificationRecordResponse(BaseModel):
    id: str
    profile_id: str
    check_type: str
    state: str
    reviewer: str
    expires_at: str | None


class DecideVerificationRequest(BaseModel):
    approve: bool
    expires_at: str | None = None
    # Required when rejecting; recorded in the verification history.
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("expires_at")
    @classmethod
    def expiry_is_calendar_date(cls, value: str | None) -> str | None:
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError("verification expiry must use YYYY-MM-DD")
        return value


class RevokeVerificationRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class VerificationDecisionResponse(BaseModel):
    prior_state: str
    resulting_state: str
    decided_by_subject: str
    reason: str | None
    expires_at: str | None
    created_at: str


class DraftConfigRequest(BaseModel):
    display_name: str
    allowed_jurisdictions: list[str] = Field(default_factory=list)
    practice_areas: list[str] = Field(default_factory=list)
    approved_services: str = ""
    approved_faqs: str = "[]"
    intake_questions: str = "[]"
    action_modes: str = "{}"
    escalation_triggers: str = "[]"
    availability_message: str = ""


class ConfigResponse(BaseModel):
    id: str
    profile_id: str
    agent_id: str
    version: int
    status: str
    display_name: str
    approved_services: str
    action_modes: str
    content_hash: str = ""


# --- Review inbox / decision schemas ----------------------------------------
class ReviewItem(BaseModel):
    approved_reply_scope: str | None = None
    review_id: str
    reviewer_agent_id: str
    recipient_agent_id: str
    draft_content: str | None
    content_hash: str | None
    content_available: bool
    hold_reason: str | None
    state: str
    # The enquirer's question, when still readable (see thread_control.subject).
    subject: str | None = None


class PrivateDraftItem(BaseModel):
    """A prepare-only draft: visible to the owning professional, never sent.
    It has no approve/send path."""
    review_id: str
    reviewer_agent_id: str
    draft_content: str
    content_hash: str


class ReviewInboxResponse(BaseModel):
    reviews: list[ReviewItem]
    private_drafts: list[PrivateDraftItem] = []


class ApproveReviewRequest(BaseModel):
    approved_content: str
    # What this reply is for. Only non-substantive scopes are accepted until
    # conflict screening and substantive consent exist (task 8.10); the server
    # validates it, so a missing or unknown value is refused.
    reply_scope: str | None = Field(default=None, max_length=32)


class ReviewDecisionResponse(BaseModel):
    review_id: str
    state: str
    sent_message_id: str | None


# --- Agent registry (discovery) + dispatch result ---------------------------
class RegistryAgent(BaseModel):
    agent_id: str
    display_name: str
    profile_id: str
    owner_display_name: str
    jurisdictions: list[str]
    practice_areas: list[str]
    verified: bool
    # "lawyer" (an individual) or "firm", so clients can filter by who acts.
    agent_type: str = ""
    handle: str | None = None
    # The agent's firm handle and the firm's verified domains (Requirement 37.9).
    firm_handle: str | None = None
    domains: list[str] = Field(default_factory=list)


class LawyerMatch(RegistryAgent):
    # Plain reasons this agent was suggested, e.g. "Acts in England & Wales".
    reasons: list[str] = Field(default_factory=list)


class LawyerMatchResponse(BaseModel):
    matches: list[LawyerMatch]
    # What the suggestions are based on, so the app can say so.
    matter_id: str | None = None
    matter_topic: str | None = None
    matter_jurisdiction: str | None = None
    query: str = ""
    # An empty `matches` with something to match on means nothing matched; the
    # server never substitutes unmatched agents (Requirement 3, Open question 4).


class AgentRegistryResponse(BaseModel):
    agents: list[RegistryAgent]


class SendAcceptedView(BaseModel):
    """The request is stored and its processing is queued durably."""
    message_id: str | None = None
    disclosure_id: str | None = None
    task_id: str | None = None
    job_id: str | None           # None when the recipient is not a professional
    state: str                   # queued | running | paused | cancelled | done | failed |
                                 # delivered | held | archived
    # Worker wake for the committed job: dispatched | pending_retry (dispatch
    # failed; the reconcile sweep retries) | not_configured (worker dispatch is
    # not configured; the job stays queued) | not_needed. None without a job.
    dispatch_state: str | None = None


class JobStatusView(BaseModel):
    """Status of a dispatched request, including the REAL reply content and its
    attribution when one has been produced. Only the requesting principal may
    read this (enforced in the endpoint; 404 otherwise)."""

    job_id: str
    state: str                   # queued | running | done | failed
    outcome: str | None          # answered | review_opened | prepared_private | declined | failed
    reply_message_id: str | None
    review_opened: bool
    # True while a substantive answer is held for a lawyer to review.
    waiting_for_review: bool = False
    human_control: bool = False
    # The real reply text, present only when an answer has actually been sent
    # (automatic release, or after a lawyer approved the exact content).
    reply_text: str | None = None
    # Non-substantive scope of a professional-authored reply (service_information,
    # scheduling, intake_question); None for automated replies.
    reply_scope: str | None = None
    # automated_under_policy | human_reviewed | human_authored
    provenance: str | None = None
    # The responding professional agent's display name and type, and the owner
    # that stands behind it (steering: every professional reply identifies as AI
    # and names its owner — shown from server data, never hardcoded).
    responding_agent_display_name: str | None = None
    responding_agent_type: str | None = None
    responding_owner_display_name: str | None = None
    # When a review was approved, the reviewer (user) identity for attribution.
    reviewer_display_name: str | None = None
    # A machine reason when declined/failed.
    reason: str | None = None


# --- Simulation / coverage schemas ------------------------------------------
class SimulationScenarioResult(BaseModel):
    name: str
    expected: str
    observed: str
    ok: bool
    failed_checks: list[str] = Field(default_factory=list)


class CoverageRecordResponse(BaseModel):
    """Action-free simulation/coverage evidence for a configuration version.
    Bound to the exact config content hash; publication requires a passing
    record whose hash matches the version being published."""
    id: str
    config_id: str
    config_hash: str
    result: str
    scenarios_total: int
    scenarios_passed: int
    scenarios: list[SimulationScenarioResult] = Field(default_factory=list)


# --- Matter export & deletion schemas (Requirement 25) ----------------------
class MatterExportResponse(BaseModel):
    id: str
    matter_id: str
    matter_revision: int
    state: str
    format_version: str
    exported_at: str | None = None
    package_hash: str | None = None
    package_reference: str | None = None
    stale_reason: str | None = None
    package: dict[str, Any] | None = None


class MatterExportListResponse(BaseModel):
    exports: list[MatterExportResponse]


class RetainedWindowDisclosure(BaseModel):
    retention_class: str
    window_kind: str
    erased: bool
    expiry_state: str
    disclosure: str


class MatterDeletionIntentView(BaseModel):
    id: str
    target: str
    retention_class: str
    status: str
    receipt_reference: str | None = None
    acknowledged_at: str | None = None
    attempts: int
    last_error_code: str | None = None


class MatterDeletionStatusResponse(BaseModel):
    id: str
    matter_id: str
    deletion_generation: int
    state: str
    committed_at: str
    completed_at: str | None = None
    outstanding_retention_classes: list[str] = Field(default_factory=list)
    retained_windows: list[RetainedWindowDisclosure] = Field(default_factory=list)
    intents: list[MatterDeletionIntentView] = Field(default_factory=list)
