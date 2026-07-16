"""Ports (interfaces) that application depends on; implemented in adapters or infrastructure."""

from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.config_store_writer import (
    ConfigStoreFieldPublished,
    ConfigStoreWriter,
    ConfigStoreWriteResult,
    ConfigStoreWriteUnavailable,
)
from discord_bot.domain.ports.config_update_draft_store import ConfigUpdateDraftStore
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.discord_membership import DiscordMembershipReader
from discord_bot.domain.ports.dm_disambiguation_store import DmDisambiguationStore
from discord_bot.domain.ports.dm_subject_binding import DmSubjectBinding
from discord_bot.domain.ports.dm_subject_candidate_resolver import DmSubjectCandidateResolver
from discord_bot.domain.ports.embedding_client import (
    TextEmbeddingClient,
    TextEmbeddingResult,
    TextEmbeddingsCreated,
    TextEmbeddingUnavailable,
)
from discord_bot.domain.ports.feedback_store import (
    FeedbackEntryStored,
    FeedbackStore,
    FeedbackWriteResult,
    FeedbackWriteUnavailable,
)
from discord_bot.domain.ports.follow_up_opportunity_source import FollowUpOpportunitySource
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.guild_provisioning import GuildProvisioningGateway
from discord_bot.domain.ports.kb_store import (
    KbMaterialWritten,
    KbStore,
    KbWriteResult,
    KbWriteUnavailable,
)
from discord_bot.domain.ports.llm_client import (
    LLMClient,
    LlmCompletionRequest,
    LlmCompletionResult,
    LlmCompletionSuccess,
    LlmCompletionUnavailable,
)
from discord_bot.domain.ports.observability import (
    NoopTraceRecorder,
    SpanId,
    TraceAttributes,
    TraceContext,
    TraceEvent,
    TraceEventKind,
    TraceEventPhase,
    TraceId,
    TraceOutcome,
    TraceRecorder,
)
from discord_bot.domain.ports.outbound_delivery_observer import OutboundDeliveryObserver
from discord_bot.domain.ports.outbound_delivery_retry import OutboundDeliveryRetryPolicy
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatchDelivered,
    OutboundDispatcher,
    OutboundDispatchFailed,
    OutboundDispatchRequest,
    OutboundDispatchResult,
    OutboundDispatchUnavailable,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import (
    BlockedReason,
    OutputPolicy,
    OutputPolicyApproved,
    OutputPolicyBlocked,
    OutputPolicyRequest,
    OutputPolicyResult,
    OutputPolicyUnavailable,
)
from discord_bot.domain.ports.safety_classifier import (
    SafetyClassification,
    SafetyClassificationResult,
    SafetyClassificationUnavailable,
    SafetyClassifier,
)
from discord_bot.domain.ports.student_memory_admin import StudentMemoryAdmin
from discord_bot.domain.ports.subject_registry import SubjectRegistrationWriter, SubjectRegistry
from discord_bot.domain.ports.subject_router import SubjectRouter, SubjectRouterRequest
from discord_bot.domain.ports.vector_store import VectorStore

__all__ = [
    "AssistanceModeResolver",
    "BlockedReason",
    "ConfigStore",
    "ConfigStoreFieldPublished",
    "ConfigStoreWriteResult",
    "ConfigStoreWriteUnavailable",
    "ConfigStoreWriter",
    "ConfigUpdateDraftStore",
    "CrisisEscalation",
    "DiscordMembershipReader",
    "DmDisambiguationStore",
    "KbMaterialWritten",
    "KbStore",
    "KbWriteResult",
    "KbWriteUnavailable",
    "DmSubjectBinding",
    "DmSubjectCandidateResolver",
    "FeedbackEntryStored",
    "FeedbackStore",
    "FeedbackWriteResult",
    "FeedbackWriteUnavailable",
    "FollowUpOpportunitySource",
    "FollowUpStore",
    "GuildProvisioningGateway",
    "LLMClient",
    "LlmCompletionRequest",
    "LlmCompletionResult",
    "LlmCompletionSuccess",
    "LlmCompletionUnavailable",
    "NoopTraceRecorder",
    "OutboundDeliveryObserver",
    "OutboundDeliveryRetryPolicy",
    "OutboundDispatchDelivered",
    "OutboundDispatchFailed",
    "OutboundDispatchRequest",
    "OutboundDispatchResult",
    "OutboundDispatchUnavailable",
    "OutboundDispatcher",
    "OutputPolicy",
    "OutputPolicyApproved",
    "OutputPolicyBlocked",
    "OutputPolicyRequest",
    "OutputPolicyResult",
    "OutputPolicyUnavailable",
    "PublishTarget",
    "SafetyClassification",
    "SafetyClassificationResult",
    "SafetyClassificationUnavailable",
    "SafetyClassifier",
    "StudentMemoryAdmin",
    "SubjectRegistry",
    "SubjectRegistrationWriter",
    "SubjectRouter",
    "SubjectRouterRequest",
    "TextEmbeddingClient",
    "TextEmbeddingResult",
    "TextEmbeddingUnavailable",
    "TextEmbeddingsCreated",
    "SpanId",
    "TraceAttributes",
    "TraceContext",
    "TraceEvent",
    "TraceEventKind",
    "TraceEventPhase",
    "TraceId",
    "TraceOutcome",
    "TraceRecorder",
    "VectorStore",
]
