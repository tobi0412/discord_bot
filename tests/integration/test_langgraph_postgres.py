"""Integration tests for the async Postgres checkpointer/store builders (#123).

These require a real PostgreSQL instance via ``DATABASE_URL`` and are excluded
from the unit ship gate. They own the ``async with … : await .setup()``
lifecycle and prove a real checkpoint/store round-trip — the concern #123 defers
from the unit smoke (which uses the in-memory savers).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import TypedDict
from uuid import uuid4

import pytest
from langgraph.graph import END, START, StateGraph

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.models import (
    AssistanceMode,
    DiscordChannelId,
    DiscordSurface,
    OriginVisibility,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.outbound_dispatcher import PublishTarget
from discord_bot.domain.turn import (
    ActiveSpecialist,
    ChannelMetadata,
    SpecialistReply,
    TurnContext,
)
from discord_bot.graph.agents.a1_coordinator import A1Coordinator
from discord_bot.graph.memory.session_lifecycle import SessionLifecycle
from discord_bot.graph.memory.session_memory import SessionMemory
from discord_bot.graph.pipeline.student_turn import StudentTurnCompleted, build_student_turn
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from discord_bot.main import build_checkpointer, build_store
from discord_bot.settings import AppSettings
from tests.fakes.chat_model import FakeToolCallingChatModel
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.safety_classifier import FakeSafetyClassifier

pytestmark = pytest.mark.integration


def _postgres_settings() -> AppSettings:
    database_url = os.environ.get("DATABASE_URL", "")
    if "postgresql" not in database_url:
        pytest.skip("DATABASE_URL is not set to a PostgreSQL instance")
    return AppSettings(
        discord_token="integration-token",
        database_url=database_url,
        litellm_model_default="openai/gpt-5-mini",
    )


class _State(TypedDict):
    count: int


def _bump(state: _State) -> _State:
    return {"count": state["count"] + 1}


async def test_async_postgres_checkpointer_round_trip() -> None:
    settings = _postgres_settings()
    async with build_checkpointer(settings) as saver:
        await saver.setup()
        graph = StateGraph(_State)
        graph.add_node("bump", _bump)
        graph.add_edge(START, "bump")
        graph.add_edge("bump", END)
        compiled = graph.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": "it-123-checkpointer"}}

        result = await compiled.ainvoke({"count": 0}, config)
        snapshot = await compiled.aget_state(config)

    assert result["count"] == 1
    assert snapshot.values["count"] == 1


async def test_async_postgres_store_round_trip() -> None:
    settings = _postgres_settings()
    async with build_store(settings) as store:
        await store.setup()
        await store.aput(("it-123-ns",), "k", {"v": 1})
        item = await store.aget(("it-123-ns",), "k")

    assert item is not None
    assert item.value == {"v": 1}


class _TopicSpecialist:
    async def handle(
        self,
        *,
        subject_id: SubjectId,
        message: str,
        assistance_mode: AssistanceMode = AssistanceMode.NORMAL,
    ) -> SpecialistReply:
        return SpecialistReply(
            body="Ayuda conceptual",
            handoff_required=False,
            proposed_memory_topic="límites",
        )


async def test_session_turn_wrapper_with_async_postgres_persistence() -> None:
    settings = _postgres_settings()
    suffix = uuid4().hex
    subject_id = SubjectId(f"integration-subject-{suffix}")
    user_id = UserId(f"integration-user-{suffix}")
    now = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=subject_id,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SourceVersion("integration-v1"),
    )

    async with build_checkpointer(settings) as saver, build_store(settings) as store:
        await saver.setup()
        await store.setup()
        session_memory = SessionMemory(store=store, saver=saver)
        student_turn = build_student_turn(
            saver=saver,
            session_memory=session_memory,
            session_lifecycle=SessionLifecycle(session_memory=session_memory, now=lambda: now),
            safety_classifier=FakeSafetyClassifier(),
            a1=A1Coordinator(FakeToolCallingChatModel([])),
            output_policy=ConfigStoreOutputPolicy(config_store),
            outbound_dispatcher=FakeOutboundDispatcher(),
            specialists={ActiveSpecialist.TUTOR: _TopicSpecialist()},
            now=lambda: now,
        )

        result = await student_turn(
            turn_context=TurnContext(
                subject_id=subject_id,
                user_id=user_id,
                message="¿Me ayudás con este ejercicio?",
                origin_visibility=OriginVisibility.PUBLIC,
                role=ParticipantRole.STUDENT,
                channel=ChannelMetadata(
                    discord_surface=DiscordSurface.STUDENT_PUBLIC,
                    channel_id=DiscordChannelId("integration-channel"),
                    guild_id=None,
                ),
                validated_code=None,
                stm=None,
            ),
            publish_target=PublishTarget.surface(DiscordSurface.STUDENT_PUBLIC),
            content_origin_visibility=OriginVisibility.PUBLIC,
        )

        pointer = await session_memory.get_pointer(user_id=user_id, subject_id=subject_id)
        assert isinstance(result, StudentTurnCompleted)
        assert pointer is not None
        snapshot = await session_memory.read_stm(
            user_id=user_id,
            subject_id=subject_id,
            session_token=pointer.session_token,
        )
        assert snapshot is not None
        assert snapshot.active_intent == "límites"
        assert snapshot.origin_visibility == OriginVisibility.PUBLIC
        assert snapshot.active_intent_origin_visibility == OriginVisibility.PUBLIC

        await session_memory.close_session(
            user_id=user_id,
            subject_id=subject_id,
            pointer=pointer,
        )
        assert await session_memory.get_pointer(user_id=user_id, subject_id=subject_id) is None
        assert (
            await session_memory.read_stm(
                user_id=user_id,
                subject_id=subject_id,
                session_token=pointer.session_token,
            )
            is None
        )
        assert (
            await session_memory.latest_topic(
                user_id=user_id,
                subject_id=subject_id,
                target_visibility=OriginVisibility.PUBLIC,
            )
            == "límites"
        )

        await session_memory.clear_ltm(user_id=user_id, subject_id=subject_id)
