"""Application entry point."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.base import BaseStore
from langgraph.store.postgres.aio import AsyncPostgresStore
from pydantic import ValidationError

from discord_bot.adapters.discord import (
    DiscordClient,
    DiscordCrisisThreadGateway,
    DiscordGuildProvisioningGateway,
    DiscordMembershipReaderAdapter,
    RetryingOutboundDispatcher,
    SlashCommandIngress,
    StudentClientDeps,
    StudentMentionDiscordClient,
    StudentMessageGateway,
    SubjectSwitchCommandGateway,
    TeacherCommandGateway,
    public_mention_intents,
)
from discord_bot.adapters.discord.dm_message_path import DmMessagePath
from discord_bot.adapters.llm import (
    ChatModelCrisisLevelLlm,
    OpenAITextEmbeddingClient,
    build_openai_embeddings,
)
from discord_bot.adapters.persistence.pgvector_vector_store import PgVectorVectorStore
from discord_bot.adapters.persistence.session_scope import (
    AsyncSessionFactory,
    create_async_session_factory,
)
from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.adapters.persistence.sqlalchemy_config_store_writer import (
    SqlAlchemyConfigStoreWriter,
)
from discord_bot.adapters.persistence.sqlalchemy_crisis_case_store import (
    SqlAlchemyCrisisCaseStore,
)
from discord_bot.adapters.persistence.sqlalchemy_digest_delivery_log import (
    SqlAlchemyDigestDeliveryLog,
)
from discord_bot.adapters.persistence.sqlalchemy_dm_disambiguation_store import (
    SqlAlchemyDmDisambiguationStore,
)
from discord_bot.adapters.persistence.sqlalchemy_feedback_store import (
    SqlAlchemyFeedbackStore,
)
from discord_bot.adapters.persistence.sqlalchemy_follow_up_store import (
    SqlAlchemyFollowUpStore,
)
from discord_bot.adapters.persistence.sqlalchemy_kb_store import SqlAlchemyKbStore
from discord_bot.adapters.persistence.sqlalchemy_subject_registry import (
    SqlAlchemySubjectRegistry,
)
from discord_bot.adapters.scheduler import PeriodicAgentScheduler
from discord_bot.application.feedback_digest import FeedbackDigestService
from discord_bot.application.hostile_feedback_escalation import HostileFeedbackEscalationService
from discord_bot.application.kb_indexing import KbIndexRebuilt, KbVectorIndexRebuild
from discord_bot.application.subject_provisioning import SubjectProvisioningService
from discord_bot.domain.config_update import (
    ConfigUpdateConfirmationRequest,
    TeacherIngestRequest,
    TeacherIngestResult,
)
from discord_bot.domain.models import (
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.crisis_case_store import CrisisCaseStore
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.crisis_level_llm import CrisisLevelLlm
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.feedback_store import FeedbackStore
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.outbound_dispatcher import OutboundDispatcher
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.domain.turn import ActiveSpecialist
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.agents.a2_tutor import A2TutorAgent
from discord_bot.graph.agents.a3_admin import A3AdminAgent
from discord_bot.graph.agents.a4_follow_up import A4FollowUpAgent
from discord_bot.graph.agents.a5_feedback import A5FeedbackAgent
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator
from discord_bot.graph.agents.specialist import SpecialistRegistry
from discord_bot.graph.date_reminder_cycle import DateReminderCycle
from discord_bot.graph.memory.a6_draft_index import A6DraftIndex
from discord_bot.graph.memory.dm_binding import StoreDmSubjectBinding
from discord_bot.graph.memory.memory_admin import CheckpointerStudentMemoryAdmin
from discord_bot.graph.memory.retention_sweep import RetentionSweep
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory
from discord_bot.graph.pipeline.a6_confirmation import A6ConfirmationRunner
from discord_bot.graph.pipeline.student_turn import build_student_turn
from discord_bot.graph.pipeline.teacher_ingest import teacher_ingest
from discord_bot.graph.publishing.dm_transfer import (
    dm_transfer_reply_body,
    transfer_dm_fragment,
)
from discord_bot.infrastructure.crisis_escalation_protocol import CrisisEscalationProtocol
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter
from discord_bot.infrastructure.input_extractor import CurrentMessageInputExtractor
from discord_bot.infrastructure.logging_outbound_delivery_observer import (
    LoggingOutboundDeliveryObserver,
)
from discord_bot.infrastructure.outbound_delivery_retry import BoundedOutboundDeliveryRetryPolicy
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from discord_bot.settings import AppSettings, KbIndexRebuildSettings


def load_settings() -> AppSettings:
    """Load required runtime settings or raise a concise startup error."""
    try:
        return AppSettings()
    except ValidationError as exc:
        missing = sorted(
            ".".join(str(part) for part in error["loc"])
            for error in exc.errors()
            if error["type"] == "missing"
        )
        if missing:
            joined = ", ".join(name.upper() for name in missing)
            raise RuntimeError(f"Missing required settings: {joined}") from exc
        raise RuntimeError("Invalid application settings") from exc


def build_crisis_level_llm(
    settings: AppSettings | None = None,
) -> CrisisLevelLlm:
    """Construct the fail-closed ``CrisisLevelLlm`` over the proxy ``ChatOpenAI``."""
    resolved = settings or load_settings()
    return ChatModelCrisisLevelLlm(build_chat_model(settings=resolved))


def build_outbound_dispatcher(
    *,
    discord_client: DiscordClient,
    subject_registry: SubjectRegistry,
) -> OutboundDispatcher:
    """Construct the Discord writer without owning client lifecycle."""
    return RetryingOutboundDispatcher(
        client=discord_client,
        subject_registry=subject_registry,
        retry_policy=BoundedOutboundDeliveryRetryPolicy(),
        delivery_observer=LoggingOutboundDeliveryObserver(),
    )


def build_output_policy(*, config_store: ConfigStore) -> OutputPolicy:
    """Construct the runtime OutputPolicy."""
    return ConfigStoreOutputPolicy(config_store)


def build_embedding_client(
    model_alias: str,
    *,
    base_url: str,
    api_key: str,
    timeout_seconds: float = 120.0,
) -> TextEmbeddingClient | None:
    """Construct the embedding client when semantic retrieval is enabled.

    Fails closed on missing proxy credentials when an embedding model is set —
    same contract as :func:`build_chat_model`.
    """
    if not model_alias:
        return None
    if not base_url:
        raise RuntimeError("LITELLM_BASE_URL is not set (see .env.example)")
    if not api_key:
        raise RuntimeError("LITELLM_API_KEY is not set (see .env.example)")
    return OpenAITextEmbeddingClient(
        build_openai_embeddings(
            model=model_alias,
            base_url=base_url,
            api_key=api_key,
            timeout_seconds=timeout_seconds,
        ),
        timeout_seconds=timeout_seconds,
    )


def psycopg_dsn_from_database_url(database_url: str) -> str:
    """Derive a plain psycopg DSN from a SQLAlchemy ``DATABASE_URL``.

    LangGraph's Postgres saver/store take a psycopg connection string, not the
    SQLAlchemy dialect form (``postgresql+psycopg://``). Strip the ``+driver``
    suffix from the scheme while preserving credentials, host, path, and query.
    """
    scheme, separator, rest = database_url.partition("://")
    if not separator:
        return database_url
    base_scheme = scheme.split("+", 1)[0]
    return f"{base_scheme}://{rest}"


def build_chat_model(
    role: Literal["default", "review"] = "default",
    *,
    settings: AppSettings | None = None,
) -> ChatOpenAI:
    """Build a LangChain chat model pointed at the deployed LiteLLM proxy.

    Fails closed: raises when the proxy ``base_url``/``api_key`` are unset rather
    than silently defaulting to the public OpenAI endpoint. Model ids come from
    the ``LITELLM_MODEL_DEFAULT`` / ``LITELLM_MODEL_REVIEW`` aliases (review falls
    back to default when unset) — never hard-coded, no direct ``litellm`` import.
    """
    resolved = settings or load_settings()
    if not resolved.litellm_base_url:
        raise RuntimeError("LITELLM_BASE_URL is not set (see .env.example)")
    api_key = resolved.litellm_api_key.get_secret_value()
    if not api_key:
        raise RuntimeError("LITELLM_API_KEY is not set (see .env.example)")
    model_id = (
        resolved.litellm_model_review
        if role == "review" and resolved.litellm_model_review
        else resolved.litellm_model_default
    )
    return ChatOpenAI(
        model=model_id,
        base_url=resolved.litellm_base_url,
        api_key=api_key,
    )


def build_checkpointer(
    settings: AppSettings | None = None,
) -> AbstractAsyncContextManager[AsyncPostgresSaver]:
    """Return the (unopened) async Postgres checkpointer context manager.

    Construction only — the connection opens on ``__aenter__``; the live turn
    lifecycle is the session wrapper's job (#128). Callers/tests own the
    ``async with``.
    """
    resolved = settings or load_settings()
    return AsyncPostgresSaver.from_conn_string(psycopg_dsn_from_database_url(resolved.database_url))


def build_store(
    settings: AppSettings | None = None,
) -> AbstractAsyncContextManager[AsyncPostgresStore]:
    """Return the (unopened) async Postgres store context manager."""
    resolved = settings or load_settings()
    return AsyncPostgresStore.from_conn_string(psycopg_dsn_from_database_url(resolved.database_url))


async def setup_langgraph_schema(database_url: str) -> None:
    """Create LangGraph's checkpoint + store tables (idempotent).

    Driven from the migrate entrypoint; needs only ``DATABASE_URL`` (not the full
    runtime settings). Alembic stays authoritative for the domain tables.
    """
    dsn = psycopg_dsn_from_database_url(database_url)
    async with AsyncPostgresSaver.from_conn_string(dsn) as saver:
        await saver.setup()
    async with AsyncPostgresStore.from_conn_string(dsn) as store:
        await store.setup()


def build_a6_curator(
    *,
    session_factory: AsyncSessionFactory,
    chat_model: BaseChatModel,
    embedding_client: TextEmbeddingClient | None = None,
) -> A6KnowledgeCurator:
    """Construct the A6 curator over the SQL config and KB stores.

    The teacher-facing Discord command surface registers against this curator
    (slash command gateway tracked separately); composition stays here.
    Semantic indexing is enabled only when an embedding client is provided
    (``LITELLM_EMBEDDING_MODEL`` set).
    """
    return A6KnowledgeCurator(
        config_store=SqlAlchemyConfigStore(session_factory),
        chat_model=chat_model,
        kb_store=SqlAlchemyKbStore(session_factory),
        vector_store=(
            PgVectorVectorStore(session_factory) if embedding_client is not None else None
        ),
        embedding_client=embedding_client,
    )


def build_live_discord_client(
    settings: AppSettings | None = None,
    *,
    saver: BaseCheckpointSaver[Any],
    store: BaseStore,
) -> StudentMentionDiscordClient:
    """Wire the live Discord client and public mention gateway.

    The (already-opened) async checkpointer + Store are injected by the entrypoint;
    STM rides the checkpointer and LTM / DM binding ride the Store via the session
    wrapper and the ``graph/memory`` units.
    """
    resolved = settings or load_settings()
    crisis_level_llm = build_crisis_level_llm(resolved)
    chat_model = build_chat_model(settings=resolved)
    embedding_client = build_embedding_client(
        resolved.litellm_embedding_model,
        base_url=resolved.litellm_base_url,
        api_key=resolved.litellm_api_key.get_secret_value(),
        timeout_seconds=resolved.litellm_embedding_timeout_seconds,
    )
    session_factory = create_async_session_factory(resolved.database_url)

    subject_registry = SqlAlchemySubjectRegistry(session_factory)
    config_store = SqlAlchemyConfigStore(session_factory)
    safety_classifier = HybridSafetyClassifier(crisis_level_llm)
    a1 = A1Coordinator(chat_model)
    output_policy = build_output_policy(config_store=config_store)
    session_memory = SessionMemory(store=store, saver=saver)
    session_lifecycle = SessionLifecycle(
        session_memory=session_memory,
        timeout=timedelta(seconds=resolved.session_inactivity_timeout_seconds),
    )
    dm_binding = StoreDmSubjectBinding(store=store)
    memory_admin = CheckpointerStudentMemoryAdmin(
        session_memory=session_memory,
        session_lifecycle=session_lifecycle,
        dm_binding=dm_binding,
    )
    crisis_case_store = SqlAlchemyCrisisCaseStore(session_factory)
    feedback_store = SqlAlchemyFeedbackStore(session_factory)
    follow_up_store = SqlAlchemyFollowUpStore(session_factory)
    dm_disambiguation_store = SqlAlchemyDmDisambiguationStore(session_factory)
    specialists = _build_specialists(
        chat_model=chat_model,
        session_factory=session_factory,
        embedding_client=embedding_client,
        config_store=config_store,
        feedback_store=feedback_store,
        safety_classifier=safety_classifier,
    )
    feedback_digest_service = FeedbackDigestService(feedback_store=feedback_store)
    a6_curator = build_a6_curator(
        session_factory=session_factory,
        chat_model=chat_model,
        embedding_client=embedding_client,
    )
    a6_confirmation = A6ConfirmationRunner(
        saver=saver,
        store=store,
        curator=a6_curator,
        config_store=config_store,
        config_store_writer=SqlAlchemyConfigStoreWriter(session_factory),
    )

    def wire(client: StudentMentionDiscordClient) -> StudentClientDeps:
        outbound_dispatcher = build_outbound_dispatcher(
            discord_client=client,
            subject_registry=subject_registry,
        )
        hostile_escalation = HostileFeedbackEscalationService(
            outbound_dispatcher=outbound_dispatcher,
        )
        wired_specialists = {
            **specialists,
            ActiveSpecialist.FEEDBACK: A5FeedbackAgent(
                feedback_store=feedback_store,
                chat_model=chat_model,
                safety_classifier=safety_classifier,
                hostile_escalation=hostile_escalation,
            ),
        }
        dm_candidate_resolver = RegistryBackedDmSubjectCandidateResolver(
            subject_registry=subject_registry,
            membership_reader=DiscordMembershipReaderAdapter(client),
        )
        crisis_escalation = _build_crisis_stack(
            client=client,
            subject_registry=subject_registry,
            crisis_case_store=crisis_case_store,
        )
        slash_stack = _build_slash_command_ingress(
            subject_registry=subject_registry,
            outbound_dispatcher=outbound_dispatcher,
            a6_curator=a6_curator,
            a6_confirmation=a6_confirmation,
            feedback_digest_service=feedback_digest_service,
            follow_up_store=follow_up_store,
            safety_classifier=safety_classifier,
            crisis_escalation=crisis_escalation,
            specialists=wired_specialists,
            memory_admin=memory_admin,
            dm_candidate_resolver=dm_candidate_resolver,
            dm_binding=dm_binding,
        )
        scheduler = _build_scheduler(
            session_factory=session_factory,
            store=store,
            saver=saver,
            subject_registry=subject_registry,
            session_memory=session_memory,
            session_lifecycle=session_lifecycle,
            follow_up_store=follow_up_store,
            crisis_case_store=crisis_case_store,
            config_store=config_store,
            outbound_dispatcher=outbound_dispatcher,
            chat_model=chat_model,
            feedback_digest_service=feedback_digest_service,
            a4_min_seconds_after_session=resolved.a4_min_seconds_after_session,
            a4_max_seconds_after_session=resolved.a4_max_seconds_after_session,
            a4_contact_interval_seconds=resolved.a4_contact_interval_seconds,
            a4_opportunity_lookback_seconds=resolved.a4_opportunity_lookback_seconds,
        )
        provisioning = SubjectProvisioningService(
            subject_registry=subject_registry,
            subject_registration_writer=subject_registry,
            guild_provisioning_gateway=DiscordGuildProvisioningGateway(client),
            outbound_dispatcher=outbound_dispatcher,
        )
        subject_router = InMemorySubjectRouter(
            subject_registry,
            dm_candidate_resolver=dm_candidate_resolver,
        )
        student_turn = build_student_turn(
            saver=saver,
            session_memory=session_memory,
            session_lifecycle=session_lifecycle,
            safety_classifier=safety_classifier,
            a1=a1,
            output_policy=output_policy,
            outbound_dispatcher=outbound_dispatcher,
            specialists=wired_specialists,
            crisis_escalation=crisis_escalation,
            assistance_mode_resolver=ConfigStoreOutputPolicy(config_store),
        )
        input_extractor = CurrentMessageInputExtractor()
        dm_message_path = DmMessagePath(
            subject_router=subject_router,
            subject_registry=subject_registry,
            student_turn=student_turn,
            input_extractor=input_extractor,
            dm_disambiguation_store=dm_disambiguation_store,
            dm_binding=dm_binding,
            outbound_dispatcher=outbound_dispatcher,
            subject_choice_interpreter=a1,
            dm_transfer_handler=_DmTransferHandler(
                safety_classifier=safety_classifier,
                output_policy=output_policy,
                outbound_dispatcher=outbound_dispatcher,
            ),
        )
        return StudentClientDeps(
            gateway=StudentMessageGateway(
                subject_router=subject_router,
                subject_registry=subject_registry,
                student_turn=student_turn,
                outbound_dispatcher=outbound_dispatcher,
                crisis_command_handler=crisis_escalation,
                teacher_material_command_handler=slash_stack.teacher,
                dm_message_path=dm_message_path,
                input_extractor=input_extractor,
            ),
            slash_command_ingress=slash_stack.ingress,
            slash_guild_ids_provider=_RegisteredGuildIdsProvider(subject_registry),
            scheduler_tick=scheduler.tick,
            guild_join_handler=provisioning.on_guild_joined,
            guild_surface_sync_handler=provisioning.sync_guild_surfaces,
            tick_interval_seconds=resolved.scheduler_tick_interval_seconds,
        )

    return StudentMentionDiscordClient.wired(
        intents=public_mention_intents(),
        wire=wire,
    )


@dataclass(frozen=True, slots=True)
class _SlashCommandStack:
    ingress: SlashCommandIngress
    teacher: TeacherCommandGateway


def _build_specialists(
    *,
    chat_model: BaseChatModel,
    session_factory: AsyncSessionFactory,
    embedding_client: TextEmbeddingClient | None,
    config_store: ConfigStore,
    feedback_store: FeedbackStore,
    safety_classifier: SafetyClassifier,
) -> SpecialistRegistry:
    return {
        ActiveSpecialist.TUTOR: A2TutorAgent(
            chat_model=chat_model,
            kb_store=SqlAlchemyKbStore(session_factory),
            vector_store=(
                PgVectorVectorStore(session_factory) if embedding_client is not None else None
            ),
            embedding_client=embedding_client,
            config_store=config_store,
        ),
        ActiveSpecialist.ADMIN: A3AdminAgent(
            config_store=config_store,
            chat_model=chat_model,
        ),
        ActiveSpecialist.FEEDBACK: A5FeedbackAgent(
            feedback_store=feedback_store,
            chat_model=chat_model,
            safety_classifier=safety_classifier,
        ),
    }


def _build_crisis_stack(
    *,
    client: DiscordClient,
    subject_registry: SubjectRegistry,
    crisis_case_store: CrisisCaseStore,
) -> CrisisEscalation:
    crisis_thread_gateway = DiscordCrisisThreadGateway(
        client=client,
        subject_registry=subject_registry,
    )
    return CrisisEscalationProtocol(
        case_store=crisis_case_store,
        thread_gateway=crisis_thread_gateway,
        dm_history_reader=crisis_thread_gateway,
    )


def _build_slash_command_ingress(
    *,
    subject_registry: SubjectRegistry,
    outbound_dispatcher: OutboundDispatcher,
    a6_curator: A6KnowledgeCurator,
    a6_confirmation: A6ConfirmationRunner,
    feedback_digest_service: FeedbackDigestService,
    follow_up_store: FollowUpStore,
    safety_classifier: SafetyClassifier,
    crisis_escalation: CrisisEscalation,
    specialists: SpecialistRegistry,
    memory_admin: CheckpointerStudentMemoryAdmin,
    dm_candidate_resolver: RegistryBackedDmSubjectCandidateResolver,
    dm_binding: StoreDmSubjectBinding,
) -> _SlashCommandStack:
    teacher = TeacherCommandGateway(
        subject_registry=subject_registry,
        ingest_handler=_TeacherIngestHandler(
            a6=a6_curator,
            a6_confirmation=a6_confirmation,
        ),
        outbound_dispatcher=outbound_dispatcher,
        feedback_digest_builder=feedback_digest_service,
    )
    subject_switch = SubjectSwitchCommandGateway(
        subject_registry=subject_registry,
        dm_candidate_resolver=dm_candidate_resolver,
        dm_binding=dm_binding,
    )
    ingress = SlashCommandIngress(
        subject_registry=subject_registry,
        follow_up_store=follow_up_store,
        safety_classifier=safety_classifier,
        crisis_escalation=crisis_escalation,
        feedback_intake=specialists[ActiveSpecialist.FEEDBACK],
        memory_admin=memory_admin,
        teacher_gateway=teacher,
        subject_switch_gateway=subject_switch,
    )
    return _SlashCommandStack(ingress=ingress, teacher=teacher)


def _build_scheduler(
    *,
    session_factory: AsyncSessionFactory,
    store: BaseStore,
    saver: BaseCheckpointSaver[Any],
    subject_registry: SubjectRegistry,
    session_memory: SessionMemory,
    session_lifecycle: SessionLifecycle,
    follow_up_store: FollowUpStore,
    crisis_case_store: CrisisCaseStore,
    config_store: ConfigStore,
    outbound_dispatcher: OutboundDispatcher,
    chat_model: BaseChatModel,
    feedback_digest_service: FeedbackDigestService,
    a4_min_seconds_after_session: float = 172_800.0,
    a4_max_seconds_after_session: float = 432_000.0,
    a4_contact_interval_seconds: float = 604_800.0,
    a4_opportunity_lookback_seconds: float = 518_400.0,
) -> PeriodicAgentScheduler:
    follow_up_agent = A4FollowUpAgent(
        store=store,
        follow_up_store=follow_up_store,
        crisis_case_store=crisis_case_store,
        outbound_dispatcher=outbound_dispatcher,
        chat_model=chat_model,
        contact_interval=timedelta(seconds=a4_contact_interval_seconds),
        min_after_session=timedelta(seconds=a4_min_seconds_after_session),
        max_after_session=timedelta(seconds=a4_max_seconds_after_session),
        opportunity_lookback=timedelta(seconds=a4_opportunity_lookback_seconds),
    )
    return PeriodicAgentScheduler(
        subject_registry=subject_registry,
        digest_delivery_log=SqlAlchemyDigestDeliveryLog(session_factory),
        retention_sweep_runner=RetentionSweep(
            session_memory=session_memory,
            session_lifecycle=session_lifecycle,
            a6_draft_index=A6DraftIndex(store),
            saver=saver,
        ),
        date_reminder_runner=DateReminderCycle(
            store=store,
            config_store=config_store,
            follow_up_store=follow_up_store,
            crisis_case_store=crisis_case_store,
            outbound_dispatcher=outbound_dispatcher,
        ),
        follow_up_runner=follow_up_agent,
        digest_builder=feedback_digest_service,
        outbound_dispatcher=outbound_dispatcher,
    )


class _DmTransferHandler:
    """Adapter-local callable running the traced DM-to-public transfer flow."""

    def __init__(
        self,
        *,
        safety_classifier: SafetyClassifier,
        output_policy: OutputPolicy,
        outbound_dispatcher: OutboundDispatcher,
    ) -> None:
        self._safety_classifier = safety_classifier
        self._output_policy = output_policy
        self._outbound_dispatcher = outbound_dispatcher

    async def __call__(
        self,
        *,
        fragment_text: str,
        subject_id: SubjectId,
        user_id: UserId,
    ) -> str:
        result = await transfer_dm_fragment(
            fragment_text=fragment_text,
            subject_id=subject_id,
            user_id=user_id,
            safety_classifier=self._safety_classifier,
            output_policy=self._output_policy,
            outbound_dispatcher=self._outbound_dispatcher,
        )
        return dm_transfer_reply_body(result)


class _TeacherIngestHandler:
    """Adapter-local callable that invokes the teacher_ingest application pipeline."""

    def __init__(
        self,
        *,
        a6: A6KnowledgeCurator,
        a6_confirmation: A6ConfirmationRunner,
    ) -> None:
        self._a6 = a6
        self._a6_confirmation = a6_confirmation

    async def __call__(
        self,
        request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    ) -> TeacherIngestResult:
        return await teacher_ingest(
            request=request,
            a6=self._a6,
            a6_confirmation=self._a6_confirmation,
        )


class _RegisteredGuildIdsProvider:
    """Adapter-local callable returning registered guild ids for slash sync."""

    def __init__(self, subject_registry: SubjectRegistry) -> None:
        self._subject_registry = subject_registry

    async def __call__(self) -> tuple[str, ...]:
        registrations = await self._subject_registry.list_subject_registrations()
        return tuple(str(registration.guild_id) for registration in registrations)


def rebuild_kb_index_main() -> None:
    """Rebuild one subject's vector index from canonical KB Store contents."""
    parser = argparse.ArgumentParser(
        description="Recreate the pgvector KB index for one subject from KB Store."
    )
    parser.add_argument("--subject", required=True, help="subject_id to rebuild")
    args = parser.parse_args()

    settings = KbIndexRebuildSettings()
    if settings.database_url.strip() == "":
        print("DATABASE_URL is not set (see .env.example)", file=sys.stderr)
        raise SystemExit(1)
    try:
        embedding_client = build_embedding_client(
            settings.litellm_embedding_model.strip(),
            base_url=settings.litellm_base_url.strip(),
            api_key=settings.litellm_api_key.get_secret_value().strip(),
            timeout_seconds=settings.litellm_embedding_timeout_seconds,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc
    if embedding_client is None:
        print("LITELLM_EMBEDDING_MODEL is not set (see .env.example)", file=sys.stderr)
        raise SystemExit(1)

    session_factory = create_async_session_factory(settings.database_url)
    rebuild = KbVectorIndexRebuild(
        kb_store=SqlAlchemyKbStore(session_factory),
        vector_store=PgVectorVectorStore(session_factory),
        embedding_client=embedding_client,
    )
    result = asyncio.run(rebuild.rebuild_subject(subject_id=SubjectId(args.subject)))

    if not isinstance(result, KbIndexRebuilt):
        print(f"vector index rebuild failed for {args.subject}", file=sys.stderr)
        raise SystemExit(1)
    print(f"vector index rebuilt for {args.subject}: {result.chunk_count} chunks")


def migrate_main() -> None:
    """Apply Alembic domain migrations, then create LangGraph's checkpoint/store schema.

    Domain tables stay Alembic-owned (in ``adapters/persistence``); LangGraph owns
    its own checkpoint/store tables via ``.setup()``, driven from here so the
    langgraph dependency stays out of the persistence adapter (ADR-0004 §3).
    Needs only ``DATABASE_URL`` — not the full runtime settings.
    """
    from discord_bot.adapters.persistence import migrations

    migrations.main()  # Alembic domain tables; exits 1 if DATABASE_URL is unset.
    asyncio.run(setup_langgraph_schema(migrations.database_url_from_env()))


async def _run_live_bot(settings: AppSettings) -> None:
    """Open the async checkpointer + Store once, build the client, and run it.

    The connections stay open for the whole process lifetime (STM/LTM/DM binding
    all ride them) and close on shutdown when the ``async with`` blocks exit.
    """
    async with build_checkpointer(settings) as saver, build_store(settings) as store:
        client = build_live_discord_client(settings, saver=saver, store=store)
        async with client:
            await client.start(settings.discord_token.get_secret_value())


def _configure_logging() -> None:
    """Install a root log handler for the live bot process.

    The async composition root drives discord.py via ``client.start()`` which —
    unlike ``client.run()`` — does not set up logging, and nothing else does. Without
    this the process runs silently (discord.py + application ``INFO`` logs, including
    "logged in" and guild provisioning, are dropped). ``basicConfig`` is a no-op when
    logging is already configured.
    """
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main() -> None:
    """Run the live Discord bot."""
    _configure_logging()
    settings = load_settings()
    asyncio.run(_run_live_bot(settings))


def run() -> int:
    """Run the entry point and return an exit code."""
    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
