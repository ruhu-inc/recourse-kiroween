"""SQLAlchemy models. Importing registers all tables on Base.metadata."""
from app.models.advisory import (
                                AdviceAdmissionDecision,
                                AdvisoryCategoryApproval,
                                AdvisoryCategoryTransitionReceipt,
                                AdvisoryCategoryVersion,
                                EvaluationRun,
)
from app.models.base import Base
from app.models.billing import (
                                BillingDispute,
                                BillingOperationKey,
                                BillingSettings,
                                BillingTimelineEvent,
                                Invoice,
                                InvoiceEvent,
                                PayeeInvoiceCounter,
                                PaymentRecord,
                                Quote,
                                QuoteAcceptance,
                                QuoteApproval,
                                QuoteRevision,
                                RefundRecord,
)
from app.models.builder import (
                                AgentBuilderDraft,
                                BuilderCommand,
                                BuilderGeneration,
                                BuilderRequirement,
)
from app.models.connection import ConnectionCommand, ProfessionalConnection
from app.models.consultation import (
                                ConsultationEvent,
                                ConsultationInboxItem,
                                ConsultationPackage,
)
from app.models.conversation import (
                                ConversationExtraction,
                                ConversationRequest,
                                ConversationTurn,
                                MatterSummary,
)
from app.models.delegation_runtime import (
                                AgentSimulationRun,
                                DelegationExecution,
                                DelegationFollowup,
                                DelegationGuard,
)
from app.models.direct_chat import (
                                DirectChatGrant,
                                DirectChatHeldMessage,
                                DirectChatPreview,
)
from app.models.documents import (
                                ContractSetMember,
                                ContractSetVersion,
                                DocumentFact,
                                DocumentReadingVersion,
                                DocumentWork,
                                ExtractionVersion,
                                PrivateDocument,
                                PrivateDocumentAnchor,
                                PrivateDocumentVersion,
                                ReviewScope,
)
from app.models.durable import (
                                ApplicationStepCommit,
                                AuthorityDecision,
                                DurableTask,
                                ModelAccountingRepair,
                                ModelAdmission,
                                ModelAllocationReconstruction,
                                ModelAllowance,
                                ModelBudgetPolicy,
                                ModelBudgetPolicyVersion,
                                ModelCall,
                                ModelCallAllowance,
                                ModelCallBudgetPolicy,
                                ModelUsageDisputeDecision,
                                ModelUsageObservation,
                                ModelUsageResolution,
                                OutboxEvent,
                                ProcessingJob,
                                TaskProjection,
)
from app.models.held_review import HeldAssessmentReviewRequest
from app.models.identity import AgentIdentity, FirmInvitation, Membership, Organisation, User
from app.models.inquiry import Fact, Inquiry
from app.models.lawyer_sources import (
    LawyerAddedSource,
    LawyerAddedSourceVersion,
    LawyerSourceVerificationReceipt,
)
from app.models.legal_agents import (
    LegalAgentCapabilityVersion,
    LegalAgentInstance,
    LegalTaskTypeVersion,
    LegalWorkOrder,
    LegalWorkOrderRevision,
    LegalWorkProduct,
)
from app.models.legal_agents_phases import (
    BulkReviewDocumentCoverage,
    BulkReviewSet,
    FilingPackage,
    FilingSubmission,
    LegalWorkPlan,
    LegalWorkPlanStep,
    NegotiationAuthority,
    NegotiationPosition,
    WebResearchFinding,
)
from app.models.matter_lifecycle import (
                                MatterDeletionIntent,
                                MatterDeletionRequest,
                                MatterExportPackage,
)
from app.models.memory import (
                                AgentMemoryItem,
                                MemoryDependency,
                                MemoryEmbedding,
                                MemoryPreference,
                                MemoryRevision,
                                MemoryTombstone,
)
from app.models.message_budget import (
                                MessageAdmission,
                                MessageAdmissionScope,
                                MessageAllowance,
                                MessageBudgetEpoch,
                                MessageBudgetLegacyMessage,
                                MessageBudgetPolicy,
                                MessageBudgetVersion,
                                MessageSenderGuard,
                                TaskBudgetResume,
                                TaskBudgetWait,
)
from app.models.network import (
                                AgentInboxReceipt,
                                AgentMandate,
                                AgentMessage,
                                HumanReview,
                                MandatePreview,
                                NetworkThread,
                                ProfessionalThreadControl,
                                ThreadControlOperation,
)
from app.models.notification import InAppNotification
from app.models.professional import (
                                AgentConfiguration,
                                AgentCoverageRecord,
                                AgentHandle,
                                AgentWorkflowVersion,
                                DelegationPolicyVersion,
                                FirmDomain,
                                LawyerProfile,
                                Verification,
                                VerificationDecision,
)
from app.models.referrals import MatterReferral, ReferralEvent
from app.models.research import (
                                ChangeFeedCursor,
                                EvidenceSnapshot,
                                LegalAssessmentRevision,
                                ResearchDocumentCoverage,
                                ResearchIssue,
                                ResearchModelOutput,
                                ResearchPlan,
                                ResearchQueryRecord,
                                ResearchReadWindow,
                                ResearchRequestedItem,
                                ResearchRunMetrics,
                                ResearchSupportVerdict,
)
from app.models.screening import (
                                ConflictScreening,
                                DisclosureRequest,
                                HeldRequest,
                                ScreeningConsent,
                                ScreeningEvent,
                                ScreeningRead,
                                SubstantiveConsent,
)
from app.models.translation import Translation

__all__ = [
    "AdvisoryCategoryVersion", "AdvisoryCategoryApproval", "EvaluationRun",
    "AdvisoryCategoryTransitionReceipt", "AdviceAdmissionDecision",
    "ConflictScreening", "ScreeningConsent", "ScreeningEvent", "ScreeningRead",
    "DisclosureRequest", "SubstantiveConsent", "HeldRequest",
    "ConsultationPackage", "ConsultationInboxItem", "ConsultationEvent",
    "ResearchPlan", "ResearchIssue", "ResearchQueryRecord", "EvidenceSnapshot",
    "ResearchDocumentCoverage", "ResearchModelOutput", "ResearchReadWindow",
    "ResearchRequestedItem", "ResearchRunMetrics", "ResearchSupportVerdict",
    "LawyerAddedSource", "LawyerAddedSourceVersion", "LawyerSourceVerificationReceipt",
    "LegalAssessmentRevision", "ChangeFeedCursor",
    "AgentSimulationRun", "DelegationExecution", "DelegationGuard", "DelegationFollowup",
    "DirectChatPreview", "DirectChatGrant", "DirectChatHeldMessage",
    "HeldAssessmentReviewRequest",
    "Base", "AgentBuilderDraft", "BuilderCommand", "BuilderGeneration", "BuilderRequirement",
    "BillingSettings", "PayeeInvoiceCounter", "Quote", "QuoteRevision", "QuoteApproval",
    "QuoteAcceptance", "Invoice", "InvoiceEvent", "PaymentRecord", "RefundRecord",
    "BillingDispute", "BillingTimelineEvent", "BillingOperationKey",
    "ProfessionalConnection", "ConnectionCommand",
    "MatterReferral", "ReferralEvent",
    "User", "Organisation", "Membership", "FirmInvitation", "AgentIdentity",
    "Inquiry", "Fact",
    "MatterExportPackage", "MatterDeletionRequest", "MatterDeletionIntent",
    "AgentMemoryItem", "MemoryRevision", "MemoryDependency",
    "MemoryEmbedding", "MemoryTombstone", "MemoryPreference",
    "ConversationTurn", "MatterSummary", "ConversationRequest", "ConversationExtraction",
    "DurableTask", "ApplicationStepCommit", "AuthorityDecision", "TaskProjection",
    "OutboxEvent", "ProcessingJob", "ModelCall",
    "ModelAllowance", "ModelCallAllowance", "ModelUsageResolution", "ModelUsageObservation",
    "ModelAllocationReconstruction",
    "ModelAccountingRepair",
    "ModelAdmission",
    "MessageAdmission", "MessageAdmissionScope", "MessageAllowance",
    "MessageBudgetEpoch",
    "MessageBudgetLegacyMessage",
    "MessageSenderGuard",
    "MessageBudgetPolicy", "MessageBudgetVersion",
    "TaskBudgetWait", "TaskBudgetResume",
    "ModelUsageDisputeDecision",
    "ModelBudgetPolicy", "ModelBudgetPolicyVersion", "ModelCallBudgetPolicy",
    "AgentMandate", "MandatePreview", "NetworkThread", "AgentMessage",
    "AgentInboxReceipt", "HumanReview", "InAppNotification",
    "ProfessionalThreadControl", "ThreadControlOperation",
    "LawyerProfile", "Verification", "VerificationDecision",
    "AgentConfiguration", "AgentCoverageRecord",
    "AgentHandle", "FirmDomain",
    "AgentWorkflowVersion", "DelegationPolicyVersion",
    "PrivateDocument", "PrivateDocumentVersion", "ExtractionVersion",
    "PrivateDocumentAnchor", "DocumentFact", "ReviewScope",
    "DocumentReadingVersion", "DocumentWork", "ContractSetVersion", "ContractSetMember",
    "LegalAgentCapabilityVersion", "LegalTaskTypeVersion", "LegalAgentInstance",
    "LegalWorkOrder", "LegalWorkOrderRevision", "LegalWorkProduct",
    "LegalWorkPlan", "LegalWorkPlanStep",
    "BulkReviewSet", "BulkReviewDocumentCoverage",
    "WebResearchFinding",
    "NegotiationAuthority", "NegotiationPosition",
    "FilingPackage", "FilingSubmission",
    "Translation",
]
