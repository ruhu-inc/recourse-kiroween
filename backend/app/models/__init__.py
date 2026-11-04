"""SQLAlchemy models. Importing registers all tables on Base.metadata."""
from app.models.base import Base
from app.models.conversation import ConversationTurn, MatterSummary
from app.models.durable import ApplicationStepCommit, DurableTask, OutboxEvent, ProcessingJob
from app.models.identity import AgentIdentity, Membership, Organisation, User
from app.models.inquiry import Fact, Inquiry
from app.models.network import (
    AgentInboxReceipt,
    AgentMandate,
    AgentMessage,
    HumanReview,
    MandatePreview,
    NetworkThread,
)
from app.models.professional import (
    AgentConfiguration,
    AgentCoverageRecord,
    LawyerProfile,
    Verification,
)

__all__ = [
    "Base",
    "User", "Organisation", "Membership", "AgentIdentity",
    "Inquiry", "Fact",
    "ConversationTurn", "MatterSummary",
    "DurableTask", "ApplicationStepCommit", "OutboxEvent", "ProcessingJob",
    "AgentMandate", "MandatePreview", "NetworkThread", "AgentMessage",
    "AgentInboxReceipt", "HumanReview",
    "LawyerProfile", "Verification", "AgentConfiguration", "AgentCoverageRecord",
]
