"""Application entry point."""

from __future__ import annotations

import argparse
import asyncio
import sys
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Literal

from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.store.postgres.aio import AsyncPostgresStore
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.discord import (
    DiscordClient,
    DiscordCrisisThreadGateway,
    DiscordGuildProvisioningGateway,
    DiscordMembershipReaderAdapter,
    FollowUpCommandGateway,
    MemoryCommandGateway,
    RetryingOutboundDispatcher,
    StudentMentionDiscordClient,
    StudentMessageGateway,
    TeacherCommandGateway,
    public_mention_intents,
)
from discord_bot.adapters.llm import LiteLLMClient, LiteLLMTextEmbeddingClient
from discord_bot.adapters.persistence.pgvector_vector_store import PgVectorVectorStore
from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.adapters.persistence.sqlalchemy_config_store_writer import (
    SqlAlchemyConfigStoreWriter,
)
from discord_bot.adapters.persistence.sqlalchemy_config_update_draft_store import (
    SqlAlchemyConfigUpdateDraftStore,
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
from discord_bot.adapters.persistence.sqlalchemy_ltm_store import SqlAlchemyLtmStore
from discord_bot.adapters.persistence.sqlalchemy_subject_registry import (
    SqlAlchemySubjectRegistry,
)
from discord_bot.application.agents.a1_coordinator import A1Coordinator
from discord_bot.application.agents.a2_tutor import A2TutorAgent
from discord_bot.application.agents.a3_admin import A3AdminAgent
from discord_bot.application.agents.a4_follow_up import A4FollowUpAgent
from discord_bot.application.agents.a5_feedback import A5FeedbackAgent
from discord_bot.application.agents.a6_curator import A6KnowledgeCurator
from discord_bot.application.agents.specialist import SpecialistRegistry
from discord_bot.application.feedback_digest import FeedbackDigestService
from discord_bot.application.kb_indexing import KbIndexRebuilt, KbVectorIndexRebuild
from discord_bot.application.pipeline.student_turn import student_turn
from discord_bot.application.pipeline.teacher_ingest import teacher_ingest
from discord_bot.application.publishing.dm_transfer import (
    dm_transfer_reply_body,
    transfer_dm_fragment,
)
from discord_bot.application.subject_provisioning import SubjectProvisioningService
from discord_bot.domain.models import (
    ActiveSpecialist,
    AssistanceMode,
    ConfigUpdateConfirmationRequest,
    GuildId,
    GuildProvisioningBlocked,
    OriginVisibility,
    SubjectId,
    TeacherIngestRequest,
    TeacherIngestResult,
    TurnContext,
    UserId,
)
from discord_bot.domain.ports.assistance_mode_resolver import AssistanceModeResolver
from discord_bot.domain.ports.config_store import ConfigStore
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.embedding_client import TextEmbeddingClient
from discord_bot.domain.ports.llm_client import LLMClient
from discord_bot.domain.ports.ltm_store import LtmStore
from discord_bot.domain.ports.memory_store import MemoryStore
from discord_bot.domain.ports.observability import NoopTraceRecorder, TraceRecorder
from discord_bot.domain.ports.outbound_dispatcher import (
    OutboundDispatcher,
    OutboundDispatchRequest,
    PublishTarget,
)
from discord_bot.domain.ports.output_policy import OutputPolicy
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.infrastructure.crisis_escalation_protocol import CrisisEscalationProtocol
from discord_bot.infrastructure.dm_subject_candidate_resolver import (
    RegistryBackedDmSubjectCandidateResolver,
)
from discord_bot.infrastructure.in_memory_subject_router import InMemorySubjectRouter
from discord_bot.infrastructure.logging_outbound_delivery_observer import (
    LoggingOutboundDeliveryObserver,
)
from discord_bot.infrastructure.memory_store import (
    DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    InProcessMemoryStore,
)
from discord_bot.infrastructure.outbound_delivery_retry import BoundedOutboundDeliveryRetryPolicy
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from discord_bot.infrastructure.safety_classifier import HybridSafetyClassifier
from discord_bot.infrastructure.scheduler import PeriodicAgentScheduler
from discord_bot.infrastructure.trace_observability import (
    JsonlTraceRecorder,
    LoggingTraceRecorder,
    ObservedLLMClient,
)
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


def build_trace_recorder(settings: AppSettings | None = None) -> TraceRecorder:
    """Construct the runtime trace recorder."""
    resolved = settings or load_settings()
    if not resolved.observability_enabled:
        return NoopTraceRecorder()
    if resolved.observability_recorder == "jsonl":
        return JsonlTraceRecorder(resolved.observability_trace_path)
    return LoggingTraceRecorder()


def build_llm_client(
    settings: AppSettings | None = None,
    *,
    trace_recorder: TraceRecorder | None = None,
) -> LLMClient:
    """Construct the production LLMClient from environment configuration."""
    resolved = settings or load_settings()
    client = LiteLLMClient(model_alias=resolved.litellm_model_default)
    if not resolved.observability_enabled:
        return client
    return ObservedLLMClient(
        inner=client,
        trace_recorder=trace_recorder or build_trace_recorder(resolved),
        model_alias=resolved.litellm_model_default,
    )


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


def build_memory_store(
    *,
    session_inactivity_timeout: timedelta = DEFAULT_SESSION_INACTIVITY_TIMEOUT,
    ltm_store: LtmStore | None = None,
) -> InProcessMemoryStore:
    """Construct the runtime MemoryStore (volatile STM over persistent LTM)."""
    return InProcessMemoryStore(
        session_inactivity_timeout=session_inactivity_timeout,
        ltm_store=ltm_store,
    )


def build_output_policy(*, config_store: ConfigStore) -> OutputPolicy:
    """Construct the runtime OutputPolicy."""
    return ConfigStoreOutputPolicy(config_store)


def build_embedding_client(model_alias: str) -> TextEmbeddingClient | None:
    """Construct the embedding client when semantic retrieval is enabled."""
    if not model_alias:
        return None
    return LiteLLMTextEmbeddingClient(model_alias=model_alias)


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
    if not resolved.litellm_api_key:
        raise RuntimeError("LITELLM_API_KEY is not set (see .env.example)")
    model_id = (
        resolved.litellm_model_review
        if role == "review" and resolved.litellm_model_review
        else resolved.litellm_model_default
    )
    return ChatOpenAI(
        model=model_id,
        base_url=resolved.litellm_base_url,
        api_key=resolved.litellm_api_key,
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
    session: Session,
    llm_client: LLMClient,
    embedding_client: TextEmbeddingClient | None = None,
) -> A6KnowledgeCurator:
    """Construct the A6 curator over the SQL config stores.

    The teacher-facing Discord command surface registers against this curator
    (slash command gateway tracked separately); composition stays here.
    Semantic indexing is enabled only when an embedding client is provided
    (``LITELLM_EMBEDDING_MODEL`` set).
    """
    return A6KnowledgeCurator(
        config_store=SqlAlchemyConfigStore(session),
        config_store_writer=SqlAlchemyConfigStoreWriter(session),
        draft_store=SqlAlchemyConfigUpdateDraftStore(session),
        llm_client=llm_client,
        kb_store=SqlAlchemyKbStore(session),
        vector_store=PgVectorVectorStore(session) if embedding_client is not None else None,
        embedding_client=embedding_client,
    )


def build_live_discord_client(settings: AppSettings | None = None) -> StudentMentionDiscordClient:
    """Wire the live Discord client and public mention gateway."""
    resolved = settings or load_settings()
    trace_recorder = build_trace_recorder(resolved)
    llm_client = build_llm_client(resolved, trace_recorder=trace_recorder)
    embedding_client = build_embedding_client(resolved.litellm_embedding_model)
    engine = create_engine(resolved.database_url)
    session = Session(engine)

    subject_registry = SqlAlchemySubjectRegistry(session)
    config_store = SqlAlchemyConfigStore(session)
    safety_classifier = HybridSafetyClassifier(llm_client)
    a1 = A1Coordinator(llm_client)
    ltm_store = SqlAlchemyLtmStore(session)
    memory_store = build_memory_store(ltm_store=ltm_store)
    output_policy = build_output_policy(config_store=config_store)

    client = StudentMentionDiscordClient(
        intents=public_mention_intents(),
    )
    outbound_dispatcher = build_outbound_dispatcher(
        discord_client=client,
        subject_registry=subject_registry,
    )
    membership_reader = DiscordMembershipReaderAdapter(client)
    dm_disambiguation_store = SqlAlchemyDmDisambiguationStore(session)
    crisis_thread_gateway = DiscordCrisisThreadGateway(
        client=client,
        subject_registry=subject_registry,
    )
    crisis_case_store = SqlAlchemyCrisisCaseStore(session)
    crisis_escalation: CrisisEscalation = CrisisEscalationProtocol(
        case_store=crisis_case_store,
        thread_gateway=crisis_thread_gateway,
        dm_history_reader=crisis_thread_gateway,
    )
    feedback_store = SqlAlchemyFeedbackStore(session)
    specialists: SpecialistRegistry = {
        ActiveSpecialist.TUTOR: A2TutorAgent(
            kb_store=SqlAlchemyKbStore(session),
            llm_client=llm_client,
            vector_store=PgVectorVectorStore(session) if embedding_client is not None else None,
            embedding_client=embedding_client,
        ),
        ActiveSpecialist.ADMIN: A3AdminAgent(
            config_store=config_store,
            llm_client=llm_client,
            human_referral=resolved.a3_human_referral,
        ),
        ActiveSpecialist.FEEDBACK: A5FeedbackAgent(
            feedback_store=feedback_store,
            llm_client=llm_client,
            safety_classifier=safety_classifier,
        ),
    }
    feedback_digest_service = FeedbackDigestService(feedback_store=feedback_store)
    teacher_command_gateway = TeacherCommandGateway(
        subject_registry=subject_registry,
        ingest_handler=_TeacherIngestHandler(
            build_a6_curator(
                session=session,
                llm_client=llm_client,
                embedding_client=embedding_client,
            )
        ),
        outbound_dispatcher=outbound_dispatcher,
        feedback_digest_builder=feedback_digest_service,
    )
    follow_up_store = SqlAlchemyFollowUpStore(session)
    follow_up_agent = A4FollowUpAgent(
        opportunity_source=ltm_store,
        follow_up_store=follow_up_store,
        crisis_case_store=crisis_case_store,
        outbound_dispatcher=outbound_dispatcher,
        llm_client=llm_client,
    )
    scheduler = PeriodicAgentScheduler(
        subject_registry=subject_registry,
        digest_delivery_log=SqlAlchemyDigestDeliveryLog(session),
        follow_up_runner=follow_up_agent,
        digest_builder=feedback_digest_service,
        outbound_dispatcher=outbound_dispatcher,
    )

    client.gateway = StudentMessageGateway(
        subject_router=InMemorySubjectRouter(
            subject_registry,
            dm_candidate_resolver=RegistryBackedDmSubjectCandidateResolver(
                subject_registry=subject_registry,
                membership_reader=membership_reader,
            ),
        ),
        subject_registry=subject_registry,
        turn_handler=_StudentTurnHandler(
            safety_classifier=safety_classifier,
            a1=a1,
            memory_store=memory_store,
            output_policy=output_policy,
            outbound_dispatcher=outbound_dispatcher,
            specialists=specialists,
            crisis_escalation=crisis_escalation,
            assistance_mode_resolver=ConfigStoreOutputPolicy(config_store),
            ltm_store=ltm_store,
            trace_recorder=trace_recorder,
        ),
        dm_disambiguation_store=dm_disambiguation_store,
        memory_store=memory_store,
        outbound_dispatcher=outbound_dispatcher,
        subject_choice_interpreter=a1,
        crisis_command_handler=crisis_escalation,
        teacher_material_command_handler=teacher_command_gateway,
        dm_transfer_handler=_DmTransferHandler(
            safety_classifier=safety_classifier,
            output_policy=output_policy,
            outbound_dispatcher=outbound_dispatcher,
        ),
    )
    client.teacher_command_gateway = teacher_command_gateway
    client.follow_up_command_gateway = FollowUpCommandGateway(
        subject_registry=subject_registry,
        follow_up_store=follow_up_store,
    )
    client.memory_command_gateway = MemoryCommandGateway(
        subject_registry=subject_registry,
        memory_store=memory_store,
        follow_up_store=follow_up_store,
    )
    client.slash_guild_ids_provider = _RegisteredGuildIdsProvider(subject_registry)
    client.guild_join_handler = _GuildJoinHandler(
        provisioning_service=SubjectProvisioningService(
            subject_registry=subject_registry,
            subject_registration_writer=subject_registry,
            guild_provisioning_gateway=DiscordGuildProvisioningGateway(client),
        ),
        outbound_dispatcher=outbound_dispatcher,
    )
    client.scheduler_runner = scheduler.run_forever
    return client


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

    def __init__(self, a6: A6KnowledgeCurator) -> None:
        self._a6 = a6

    async def __call__(
        self,
        request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    ) -> TeacherIngestResult:
        return await teacher_ingest(request=request, a6=self._a6)


class _RegisteredGuildIdsProvider:
    """Adapter-local callable returning registered guild ids for slash sync."""

    def __init__(self, subject_registry: SubjectRegistry) -> None:
        self._subject_registry = subject_registry

    async def __call__(self) -> tuple[str, ...]:
        registrations = await self._subject_registry.list_subject_registrations()
        return tuple(str(registration.guild_id) for registration in registrations)


class _GuildJoinHandler:
    """Adapter-local callable for dynamic subject onboarding on guild join."""

    def __init__(
        self,
        *,
        provisioning_service: SubjectProvisioningService,
        outbound_dispatcher: OutboundDispatcher,
    ) -> None:
        self._provisioning_service = provisioning_service
        self._outbound_dispatcher = outbound_dispatcher

    async def __call__(self, guild_id: str) -> None:
        result = await self._provisioning_service.provision_guild(guild_id=GuildId(guild_id))
        if not isinstance(result, GuildProvisioningBlocked):
            return
        if result.setup_channel_id is None:
            return
        await self._outbound_dispatcher.dispatch(
            OutboundDispatchRequest(
                body=result.body,
                assistance_mode=AssistanceMode.NORMAL,
                publish_target=PublishTarget.channel(str(result.setup_channel_id)),
                subject_id=None,
                user_id=UserId("guild-setup"),
            )
        )


class _StudentTurnHandler:
    """Adapter-local callable that invokes the student_turn application pipeline."""

    def __init__(
        self,
        *,
        safety_classifier: SafetyClassifier,
        a1: A1Coordinator,
        memory_store: MemoryStore,
        output_policy: OutputPolicy,
        outbound_dispatcher: OutboundDispatcher,
        specialists: SpecialistRegistry,
        crisis_escalation: CrisisEscalation | None = None,
        assistance_mode_resolver: AssistanceModeResolver | None = None,
        ltm_store: LtmStore | None = None,
        trace_recorder: TraceRecorder | None = None,
    ) -> None:
        self._safety_classifier = safety_classifier
        self._a1 = a1
        self._memory_store = memory_store
        self._output_policy = output_policy
        self._outbound_dispatcher = outbound_dispatcher
        self._specialists = specialists
        self._crisis_escalation = crisis_escalation
        self._assistance_mode_resolver = assistance_mode_resolver
        self._ltm_store = ltm_store
        self._trace_recorder = trace_recorder

    async def __call__(
        self,
        *,
        turn_context: TurnContext,
        publish_target: PublishTarget,
        content_origin_visibility: OriginVisibility,
    ) -> object:
        return await student_turn(
            turn_context=turn_context,
            publish_target=publish_target,
            content_origin_visibility=content_origin_visibility,
            safety_classifier=self._safety_classifier,
            a1=self._a1,
            memory_store=self._memory_store,
            output_policy=self._output_policy,
            outbound_dispatcher=self._outbound_dispatcher,
            specialists=self._specialists,
            crisis_escalation=self._crisis_escalation,
            assistance_mode_resolver=self._assistance_mode_resolver,
            ltm_store=self._ltm_store,
            trace_recorder=self._trace_recorder,
        )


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
    embedding_client = build_embedding_client(settings.litellm_embedding_model.strip())
    if embedding_client is None:
        print("LITELLM_EMBEDDING_MODEL is not set (see .env.example)", file=sys.stderr)
        raise SystemExit(1)

    engine = create_engine(settings.database_url)
    with Session(engine) as session:
        rebuild = KbVectorIndexRebuild(
            kb_store=SqlAlchemyKbStore(session),
            vector_store=PgVectorVectorStore(session),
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


def main() -> None:
    """Run the live Discord bot."""
    settings = load_settings()
    client = build_live_discord_client(settings)
    client.run(settings.discord_token)


def run() -> int:
    """Run the entry point and return an exit code."""
    main()
    return 0


if __name__ == "__main__":
    sys.exit(run())
