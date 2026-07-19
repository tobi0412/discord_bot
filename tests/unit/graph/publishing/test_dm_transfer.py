"""Behavior tests for traced DM-to-public fragment transfer."""

from __future__ import annotations

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.models import (
    CrisisLevel,
    DiscordSurface,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.graph.publishing.dm_transfer import (
    DmTransferBlocked,
    DmTransferEmptyFragment,
    DmTransferPublished,
    DmTransferUnavailable,
    dm_transfer_reply_body,
    transfer_dm_fragment,
)
from discord_bot.infrastructure.output_policy import ConfigStoreOutputPolicy
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.outbound_dispatcher import FakeOutboundDispatcher
from tests.fakes.safety_classifier import FakeSafetyClassifier

SUBJECT = SubjectId("algebra")
USER = UserId("student-1")


def _policy() -> ConfigStoreOutputPolicy:
    store = FakeConfigStore()
    store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=SourceVersion("v1"),
    )
    return ConfigStoreOutputPolicy(store)


async def test_explicit_fragment_publishes_with_trace_note() -> None:
    dispatcher = FakeOutboundDispatcher()

    result = await transfer_dm_fragment(
        fragment_text="Armamos grupo de estudio el jueves",
        subject_id=SUBJECT,
        user_id=USER,
        safety_classifier=FakeSafetyClassifier(),
        output_policy=_policy(),
        outbound_dispatcher=dispatcher,
    )

    assert isinstance(result, DmTransferPublished)
    assert len(dispatcher.publishes) == 1
    publish = dispatcher.publishes[0]
    assert publish.publish_target.discord_surface is DiscordSurface.STUDENT_PUBLIC
    assert publish.body.startswith("Armamos grupo de estudio el jueves")
    assert "compartido desde un DM" in publish.body
    assert f"<@{USER}>" in publish.body


async def test_crisis_fragment_never_publishes() -> None:
    dispatcher = FakeOutboundDispatcher()

    result = await transfer_dm_fragment(
        fragment_text="no doy más con todo esto",
        subject_id=SUBJECT,
        user_id=USER,
        safety_classifier=FakeSafetyClassifier(crisis_level=CrisisLevel.SELF_HARM_EXPLICIT),
        output_policy=_policy(),
        outbound_dispatcher=dispatcher,
    )

    assert isinstance(result, DmTransferBlocked)
    assert result.reason == "crisis"
    assert dispatcher.publishes == []


async def test_empty_fragment_is_rejected_without_calls() -> None:
    dispatcher = FakeOutboundDispatcher()

    result = await transfer_dm_fragment(
        fragment_text="   ",
        subject_id=SUBJECT,
        user_id=USER,
        safety_classifier=FakeSafetyClassifier(unavailable=True),
        output_policy=_policy(),
        outbound_dispatcher=dispatcher,
    )

    assert isinstance(result, DmTransferEmptyFragment)
    assert dispatcher.publishes == []


async def test_safety_outage_fails_closed() -> None:
    dispatcher = FakeOutboundDispatcher()

    result = await transfer_dm_fragment(
        fragment_text="hola equipo",
        subject_id=SUBJECT,
        user_id=USER,
        safety_classifier=FakeSafetyClassifier(unavailable=True),
        output_policy=_policy(),
        outbound_dispatcher=dispatcher,
    )

    assert isinstance(result, DmTransferUnavailable)
    assert dispatcher.publishes == []


async def test_dispatch_failure_reports_unavailable() -> None:
    dispatcher = FakeOutboundDispatcher(unavailable=True)

    result = await transfer_dm_fragment(
        fragment_text="hola equipo",
        subject_id=SUBJECT,
        user_id=USER,
        safety_classifier=FakeSafetyClassifier(),
        output_policy=_policy(),
        outbound_dispatcher=dispatcher,
    )

    assert isinstance(result, DmTransferUnavailable)


def test_reply_bodies_cover_every_outcome() -> None:
    assert "publiqué" in dm_transfer_reply_body(DmTransferPublished())
    assert "publicar:" in dm_transfer_reply_body(DmTransferEmptyFragment())
    assert "No puedo publicar" in dm_transfer_reply_body(DmTransferBlocked(reason="crisis"))
    assert "No pude publicar" in dm_transfer_reply_body(DmTransferUnavailable())
