"""Behavior tests for durable A6 configuration confirmation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import (
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateDraftNotFound,
    ConfigUpdateNoConfirmableFields,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRequest,
    TeacherIngestUnavailable,
)
from discord_bot.domain.models import (
    ConfigUpdateDraftId,
    DiscordSurface,
    ParticipantRole,
    SubjectId,
    UserId,
)
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator, build_a6_graph
from discord_bot.graph.memory.a6_draft_index import (
    A6DraftIndex,
    a6_confirmation_thread_id,
)
from discord_bot.graph.pipeline.a6_confirmation import A6ConfirmationRunner
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.config_store_writer import FakeConfigStoreWriter

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)


def test_a6_graph_has_explicit_confirmation_flow() -> None:
    graph = build_a6_graph(InMemorySaver()).get_graph()

    assert {"extract", "pause", "resume_guard", "publish"} <= set(graph.nodes)
    edges = {(edge.source, edge.target) for edge in graph.edges}
    assert {
        ("__start__", "extract"),
        ("extract", "pause"),
        ("pause", "resume_guard"),
        ("resume_guard", "publish"),
    } <= edges


def _request() -> TeacherIngestRequest:
    return TeacherIngestRequest(
        subject_id=SUBJECT,
        user_id=TEACHER,
        role=ParticipantRole.TEACHER,
        surface=DiscordSurface.TEACHER_MATERIAL,
        command=TeacherCommand.ACTUALIZAR_CATEDRA,
        text="El primer parcial pasa al 20/08. Se permite calculadora.",
    )


def _runner(
    *,
    now: Callable[[], datetime] = lambda: NOW,
    writer_unavailable: bool = False,
    empty_proposal: bool = False,
) -> tuple[
    A6ConfirmationRunner,
    FakeConfigStoreWriter,
    FakeConfigStore,
    InMemorySaver,
    InMemoryStore,
]:
    config_store = FakeConfigStore()
    writer = FakeConfigStoreWriter(
        config_store=config_store,
        unavailable=writer_unavailable,
    )
    curator = A6KnowledgeCurator(
        config_store=config_store,
        chat_model=FakeToolCallingChatModel(
            [
                tool_call(
                    "ProposeConfigOperations",
                    {
                        "operations": []
                        if empty_proposal
                        else [
                            {
                                "kind": "agregar_fecha",
                                "line": "Primer parcial: 2026-08-20.",
                                "source_fragment": "El primer parcial pasa al 20/08",
                            },
                            {
                                "kind": "actualizar_reglas",
                                "text": "Se permite calculadora.",
                                "source_fragment": "Se permite calculadora",
                            },
                        ]
                    },
                )
            ]
        ),
    )
    saver = InMemorySaver()
    store = InMemoryStore()
    return (
        A6ConfirmationRunner(
            saver=saver,
            store=store,
            curator=curator,
            config_store=config_store,
            config_store_writer=writer,
            now=now,
            draft_id_factory=lambda: ConfigUpdateDraftId("draft-1"),
        ),
        writer,
        config_store,
        saver,
        store,
    )


async def _has_checkpoint(
    saver: InMemorySaver,
    *,
    subject_id: SubjectId = SUBJECT,
) -> bool:
    checkpoint = await saver.aget_tuple(
        {
            "configurable": {
                "thread_id": a6_confirmation_thread_id(
                    subject_id,
                    ConfigUpdateDraftId("draft-1"),
                )
            }
        }
    )
    return checkpoint is not None


@pytest.mark.asyncio
async def test_start_returns_a_paused_confirmation_draft() -> None:
    runner, _, _, saver, store = _runner()
    result = await runner.start(request=_request())

    assert isinstance(result, ConfigUpdateDraftCreated)
    assert result.draft.draft_id == ConfigUpdateDraftId("draft-1")
    assert result.draft.created_at == NOW
    assert result.draft.fields[0].status is ConfigUpdateDraftFieldStatus.PENDING
    assert await A6DraftIndex(store).get(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1")
    )
    assert await _has_checkpoint(saver)


@pytest.mark.asyncio
async def test_no_confirmable_fields_leave_no_checkpoint_or_index() -> None:
    runner, _, _, saver, store = _runner(empty_proposal=True)

    result = await runner.start(request=_request())

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert not await _has_checkpoint(saver)
    assert await A6DraftIndex(store).list_refs() == ()


def _confirmation(*fields: ConfigStoreField) -> ConfigUpdateConfirmationRequest:
    return ConfigUpdateConfirmationRequest(
        subject_id=SUBJECT,
        user_id=TEACHER,
        role=ParticipantRole.TEACHER,
        surface=DiscordSurface.TEACHER_MATERIAL,
        draft_id=ConfigUpdateDraftId("draft-1"),
        fields=fields,
    )


@pytest.mark.asyncio
async def test_partial_confirmation_repauses_until_every_field_is_resolved() -> None:
    runner, writer, _, saver, store = _runner()
    await runner.start(request=_request())

    first = await runner.resume(request=_confirmation(ConfigStoreField.DATES))

    assert isinstance(first, ConfigUpdateConfirmed)
    assert [item.field for item in first.published] == [ConfigStoreField.DATES]
    assert writer.published == [(SUBJECT, ConfigStoreField.DATES, "Primer parcial: 2026-08-20.")]
    assert await A6DraftIndex(store).get(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1")
    )
    assert await _has_checkpoint(saver)

    second = await runner.resume(request=_confirmation(ConfigStoreField.RULES))

    assert isinstance(second, ConfigUpdateConfirmed)
    assert [item.field for item in second.published] == [ConfigStoreField.RULES]
    assert writer.published[-1] == (
        SUBJECT,
        ConfigStoreField.RULES,
        "Se permite calculadora.",
    )
    assert (
        await A6DraftIndex(store).get(subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1"))
        is None
    )
    assert not await _has_checkpoint(saver)
    assert isinstance(
        await runner.resume(request=_confirmation(ConfigStoreField.RULES)),
        ConfigUpdateDraftNotFound,
    )


@pytest.mark.asyncio
async def test_partial_confirmation_does_not_refresh_the_24_hour_deadline() -> None:
    current = [NOW]
    runner, writer, _, saver, _ = _runner(now=lambda: current[0])
    await runner.start(request=_request())
    current[0] = NOW + timedelta(hours=23)
    await runner.resume(request=_confirmation(ConfigStoreField.DATES))

    current[0] = NOW + timedelta(hours=24, seconds=1)
    expired = await runner.resume(request=_confirmation(ConfigStoreField.RULES))

    assert isinstance(expired, ConfigUpdateDraftNotFound)
    assert writer.published == [(SUBJECT, ConfigStoreField.DATES, "Primer parcial: 2026-08-20.")]
    assert not await _has_checkpoint(saver)


@pytest.mark.asyncio
async def test_unauthorized_resume_repauses_without_destroying_the_draft() -> None:
    runner, writer, _, saver, _ = _runner()
    await runner.start(request=_request())

    rejected = await runner.resume(
        request=replace(
            _confirmation(ConfigStoreField.DATES),
            role=ParticipantRole.STUDENT,
        )
    )

    assert isinstance(rejected, TeacherIngestRejected)
    assert writer.published == []
    assert await _has_checkpoint(saver)
    confirmed = await runner.resume(request=_confirmation(ConfigStoreField.DATES))
    assert isinstance(confirmed, ConfigUpdateConfirmed)


@pytest.mark.asyncio
async def test_wrong_surface_repauses_without_destroying_the_draft() -> None:
    runner, writer, _, saver, _ = _runner()
    await runner.start(request=_request())

    rejected = await runner.resume(
        request=replace(
            _confirmation(ConfigStoreField.DATES),
            surface=DiscordSurface.TEACHER_DIGEST,
        )
    )

    assert isinstance(rejected, TeacherIngestRejected)
    assert writer.published == []
    assert await _has_checkpoint(saver)
    assert isinstance(
        await runner.resume(request=_confirmation(ConfigStoreField.DATES)),
        ConfigUpdateConfirmed,
    )


@pytest.mark.asyncio
async def test_subject_mismatch_repauses_the_canonical_draft_non_destructively() -> None:
    runner, writer, _, saver, store = _runner()
    await runner.start(request=_request())

    hidden = await runner.resume(
        request=replace(
            _confirmation(ConfigStoreField.DATES),
            subject_id=SubjectId("geometry"),
        )
    )

    assert isinstance(hidden, ConfigUpdateDraftNotFound)
    assert writer.published == []
    assert await _has_checkpoint(saver)
    assert await A6DraftIndex(store).get(
        subject_id=SUBJECT,
        draft_id=ConfigUpdateDraftId("draft-1"),
    )
    assert isinstance(
        await runner.resume(request=_confirmation(ConfigStoreField.DATES)),
        ConfigUpdateConfirmed,
    )


@pytest.mark.asyncio
async def test_any_authorized_teacher_can_resume_the_draft() -> None:
    runner, _, _, _, _ = _runner()
    await runner.start(request=_request())

    confirmed = await runner.resume(
        request=replace(
            _confirmation(ConfigStoreField.DATES),
            user_id=UserId("assistant-2"),
            role=ParticipantRole.ASSISTANT,
        )
    )

    assert isinstance(confirmed, ConfigUpdateConfirmed)
    assert [item.field for item in confirmed.published] == [ConfigStoreField.DATES]


@pytest.mark.asyncio
async def test_stale_field_is_resolved_without_publication() -> None:
    runner, writer, config_store, _, _ = _runner()
    await runner.start(request=_request())
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-25.",
        source_version="changed-after-draft",
    )

    stale = await runner.resume(request=_confirmation(ConfigStoreField.DATES))

    assert isinstance(stale, ConfigUpdateConfirmed)
    assert stale.stale == (ConfigStoreField.DATES,)
    assert writer.published == []
    completed = await runner.resume(request=_confirmation(ConfigStoreField.RULES))
    assert isinstance(completed, ConfigUpdateConfirmed)


@pytest.mark.asyncio
async def test_writer_unavailable_keeps_the_pending_field_resumable() -> None:
    runner, writer, _, saver, _ = _runner(writer_unavailable=True)
    await runner.start(request=_request())

    unavailable = await runner.resume(request=_confirmation(ConfigStoreField.DATES))

    assert isinstance(unavailable, TeacherIngestUnavailable)
    assert writer.published == []
    assert await _has_checkpoint(saver)
    writer.set_unavailable(False)
    retried = await runner.resume(request=_confirmation(ConfigStoreField.DATES))
    assert isinstance(retried, ConfigUpdateConfirmed)
