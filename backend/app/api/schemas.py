"""API request/response schemas. Distinct from ORM models and LLM output models.

Response schemas distinguish lifecycle states (draft/sent/delivered/...) and never
leak storage keys or other users' data.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class CoverageResponse(BaseModel):
    jurisdictions: list[str]
    topics: list[str]
    languages: list[str]
    note: str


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


class InquiryResponse(BaseModel):
    id: str
    jurisdiction: str | None
    topic: str | None
    conversation_language: str
    desired_outcome: str | None
    status: str
    revision: int


class InquirySummaryResponse(BaseModel):
    inquiry: InquiryResponse
    confirmed_facts: list[FactView]
    open_questions: list[FactView] = Field(
        default_factory=list, description="candidate facts awaiting confirmation"
    )


class AddFactRequest(BaseModel):
    key: str
    value: str
    origin: str = "user_assertion"


class CorrectFactRequest(BaseModel):
    new_value: str


# --- Network and durable-task schemas ---------------------------------------

class MyAgentResponse(BaseModel):
    agent_id: str
    agent_type: str
    display_name: str
    status: str


class GrantMandateRequest(BaseModel):
    grantee_agent_id: str
    matter_id: str | None = None
    goal: str
    allowed_recipient_agent_ids: list[str] = Field(default_factory=list)
    allowed_message_types: list[str] = Field(default_factory=list)
    shareable_fact_keys: list[str] = Field(default_factory=list)
    max_messages: int = 6
    max_hop_depth: int = 0


class MandateResponse(BaseModel):
    id: str
    goal: str
    state: str
    allowed_recipient_agent_ids: list[str]
    allowed_message_types: list[str]
    shareable_fact_keys: list[str]
    max_messages: int


class CreateTaskRequest(BaseModel):
    agent_id: str
    matter_id: str | None = None
    goal: str
    max_messages: int = 6


class TaskResponse(BaseModel):
    id: str
    goal: str
    state: str
    state_revision: int
    messages_used: int
    max_messages: int
    cancel_requested: bool


class MessageView(BaseModel):
    id: str
    client_message_id: str
    sender_agent_id: str
    recipient_agent_id: str
    message_type: str
    purpose: str | None
    provenance: str | None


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

class AskAgentRequest(BaseModel):
    message: str
    # If true, the client asserts this message as a confirmed fact too.
    remember_as: str | None = None


class AgentReplyResponse(BaseModel):
    text: str
    model: str
    is_legal_authority: bool
    confirmed_facts: list[FactView]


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
    id: str
    agent_id: str
    agent_type: str
    display_name: str
    jurisdictions: list[str]
    practice_areas: list[str]
    languages: list[str]
    publication_state: str
    verified: bool


class SubmitVerificationEvidenceRequest(BaseModel):
    # Owners submit evidence only. They cannot set the outcome, reviewer or expiry.
    check_type: str
    evidence_reference: str | None = None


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
    review_id: str
    reviewer_agent_id: str
    recipient_agent_id: str
    draft_content: str
    content_hash: str
    state: str


class ReviewInboxResponse(BaseModel):
    reviews: list[ReviewItem]


class ApproveReviewRequest(BaseModel):
    approved_content: str


class ReviewDecisionResponse(BaseModel):
    review_id: str
    state: str
    sent_message_id: str | None


# --- Agent registry (discovery) + dispatch result ---------------------------

class RegistryAgent(BaseModel):
    agent_id: str
    display_name: str
    profile_id: str
    jurisdictions: list[str]
    practice_areas: list[str]
    verified: bool


class AgentRegistryResponse(BaseModel):
    agents: list[RegistryAgent]


class SendAcceptedView(BaseModel):
    """The request is stored and its processing is queued durably."""
    message_id: str
    job_id: str | None           # None when the recipient is not a professional
    state: str                   # queued | running | done | failed | delivered


class JobStatusView(BaseModel):
    job_id: str
    state: str
    outcome: str | None          # answered | review_opened | declined | failed
    reply_message_id: str | None
    review_opened: bool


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
