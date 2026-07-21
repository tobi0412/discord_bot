"""Behavior tests for the teacher_ingest pipeline (/actualizar-catedra path)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftFieldStatus,
    ConfigUpdateDraftNotFound,
    ConfigUpdateNoConfirmableFields,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestUnavailable,
)
from discord_bot.domain.models import (
    AssistanceMode,
    ConfigUpdateDraftId,
    DiscordSurface,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator
from discord_bot.graph.memory.a6_draft_index import A6DraftIndex
from discord_bot.graph.pipeline.a6_confirmation import A6ConfirmationRunner
from discord_bot.graph.pipeline.teacher_ingest import teacher_ingest
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.config_store_writer import FakeConfigStoreWriter

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)

UPDATE_TEXT = "El primer parcial pasa al 20/08. TP1 sigue activo con ayuda guiada."

EXTRACTION_ARGS = {
    "operations": [
        {
            "kind": "agregar_fecha",
            "line": "Primer parcial: 2026-08-20.",
            "source_fragment": "El primer parcial pasa al 20/08",
        },
        {
            "kind": "activar_evaluable",
            "label": "TP1",
            "assistance_mode_floor": "guided_only",
            "source_fragment": "TP1 sigue activo con ayuda guiada",
        },
    ]
}

EXTRACTION_TOOL_CALL = tool_call(
    "ProposeConfigOperations",
    EXTRACTION_ARGS,
)


def build_pipeline(
    *,
    config_store: FakeConfigStore | None = None,
    writer: FakeConfigStoreWriter | None = None,
    chat_model: FakeToolCallingChatModel | None = None,
    now: Callable[[], datetime] | None = None,
) -> tuple[
    A6ConfirmationRunner,
    A6KnowledgeCurator,
    FakeConfigStore,
    FakeConfigStoreWriter,
    InMemoryStore,
]:
    store = config_store or FakeConfigStore()
    resolved_writer = writer or FakeConfigStoreWriter(config_store=store)
    curator = A6KnowledgeCurator(
        config_store=store,
        chat_model=chat_model or FakeToolCallingChatModel([EXTRACTION_TOOL_CALL]),
    )
    lang_store = InMemoryStore()
    runner = A6ConfirmationRunner(
        saver=InMemorySaver(),
        store=lang_store,
        curator=curator,
        config_store=store,
        config_store_writer=resolved_writer,
        now=now or (lambda: NOW),
        draft_id_factory=lambda: ConfigUpdateDraftId("draft-1"),
    )
    return runner, curator, store, resolved_writer, lang_store


async def _ingest(
    request: TeacherIngestRequest | ConfigUpdateConfirmationRequest,
    *,
    runner: A6ConfirmationRunner,
    curator: A6KnowledgeCurator,
):
    return await teacher_ingest(
        request=request,
        a6=curator,
        a6_confirmation=runner,
    )


def update_request(
    *,
    role: ParticipantRole = ParticipantRole.TEACHER,
    surface: DiscordSurface = DiscordSurface.TEACHER_MATERIAL,
    text: str = UPDATE_TEXT,
) -> TeacherIngestRequest:
    return TeacherIngestRequest(
        subject_id=SUBJECT,
        user_id=TEACHER,
        role=role,
        surface=surface,
        command=TeacherCommand.ACTUALIZAR_CATEDRA,
        text=text,
    )


def confirmation_request(
    *,
    fields: tuple[ConfigStoreField, ...],
    role: ParticipantRole = ParticipantRole.TEACHER,
    surface: DiscordSurface = DiscordSurface.TEACHER_MATERIAL,
    draft_id: str = "draft-1",
) -> ConfigUpdateConfirmationRequest:
    return ConfigUpdateConfirmationRequest(
        subject_id=SUBJECT,
        user_id=TEACHER,
        role=role,
        surface=surface,
        draft_id=ConfigUpdateDraftId(draft_id),
        fields=fields,
    )


@pytest.mark.asyncio
async def test_student_role_is_rejected_before_any_draft_write() -> None:
    runner, curator, _, writer, lang_store = build_pipeline()

    result = await _ingest(
        update_request(role=ParticipantRole.STUDENT),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.UNAUTHORIZED_ROLE
    assert await A6DraftIndex(lang_store).list_refs() == ()
    assert writer.published == []


@pytest.mark.asyncio
async def test_wrong_surface_is_rejected_before_any_draft_write() -> None:
    runner, curator, _, _, lang_store = build_pipeline()

    result = await _ingest(
        update_request(surface=DiscordSurface.STUDENT_PUBLIC),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.WRONG_SURFACE
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_teacher_update_creates_pending_draft_with_source_fragments() -> None:
    config_store = FakeConfigStore()
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-10.",
        source_version=SourceVersion("old-1"),
    )
    chat_model = FakeToolCallingChatModel([EXTRACTION_TOOL_CALL])
    runner, curator, _, _, lang_store = build_pipeline(
        config_store=config_store,
        chat_model=chat_model,
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, ConfigUpdateDraftCreated)
    dates = next(
        (
            candidate
            for candidate in result.draft.fields
            if candidate.field is ConfigStoreField.DATES
        ),
        None,
    )
    assert dates is not None
    assert dates.status is ConfigUpdateDraftFieldStatus.PENDING
    assert dates.proposed_value == "Primer parcial: 2026-08-20."
    assert dates.source_fragment == "El primer parcial pasa al 20/08"
    assert dates.observed_source_version == SourceVersion("old-1")
    assert result.draft.expires_at == NOW + timedelta(hours=24)
    assert await A6DraftIndex(lang_store).get(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1")
    )

    by_field = {proposal.field: proposal for proposal in result.proposals}
    assert by_field[ConfigStoreField.DATES].conflicts_with_current is True
    assert by_field[ConfigStoreField.DATES].current_value == "Primer parcial: 2026-08-10."
    assert by_field[ConfigStoreField.ACTIVE_EVALUABLES].current_value is None
    assert "Cambios propuestos" in result.body
    assert "draft-1" not in result.body
    assert chat_model.bindings[0][1] == "any"
    schema = chat_model.bindings[0][0][0].model_json_schema()
    assert set(schema["properties"]) == {"operations"}


@pytest.mark.asyncio
async def test_fragment_missing_from_text_drops_field_and_avoids_draft() -> None:
    bad_extraction = tool_call(
        "ProposeConfigOperations",
        {
            "operations": [
                {
                    "kind": "agregar_fecha",
                    "line": "Primer parcial: 2026-08-20.",
                    "source_fragment": "texto que no aparece en el mensaje",
                }
            ]
        },
    )
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel([bad_extraction])
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_unparseable_extraction_fails_closed_as_unavailable() -> None:
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel([AIMessage(content="no tool call")])
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, TeacherIngestUnavailable)
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_empty_proposal_list_is_explicit_abstention() -> None:
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel(
            [tool_call("ProposeConfigOperations", {"operations": []})]
        )
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_multiple_forced_proposal_calls_use_first_match() -> None:
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel(
            [
                tool_calls(
                    ("ProposeConfigOperations", EXTRACTION_ARGS),
                    ("ProposeConfigOperations", {"operations": []}),
                )
            ]
        )
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, ConfigUpdateDraftCreated)
    assert await A6DraftIndex(lang_store).list_refs() != ()


@pytest.mark.asyncio
async def test_operation_schema_rejects_wrong_value_shape() -> None:
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel(
            [
                tool_call(
                    "ProposeConfigOperations",
                    {
                        "operations": [
                            {
                                "kind": "activar_evaluable",
                                "label": 123,
                                "source_fragment": "TP1 sigue activo",
                            }
                        ]
                    },
                )
            ]
        )
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, TeacherIngestUnavailable)
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_llm_unavailable_fails_closed_without_draft() -> None:
    runner, curator, _, _, lang_store = build_pipeline(
        chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")])
    )

    result = await _ingest(update_request(), runner=runner, curator=curator)

    assert isinstance(result, TeacherIngestUnavailable)
    assert await A6DraftIndex(lang_store).list_refs() == ()


@pytest.mark.asyncio
async def test_confirmation_publishes_selected_field_and_marks_it_confirmed() -> None:
    runner, curator, _, writer, lang_store = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert [item.field for item in result.published] == [ConfigStoreField.DATES]
    assert writer.published == [(SUBJECT, ConfigStoreField.DATES, "Primer parcial: 2026-08-20.")]
    assert await A6DraftIndex(lang_store).get(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1")
    )


@pytest.mark.asyncio
async def test_confirmed_active_evaluables_publish_as_complete_list() -> None:
    runner, curator, _, writer, _ = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.ACTIVE_EVALUABLES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert writer.published == [
        (
            SUBJECT,
            ConfigStoreField.ACTIVE_EVALUABLES,
            (ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),),
        )
    ]


@pytest.mark.asyncio
async def test_stale_published_field_is_skipped_not_overwritten() -> None:
    runner, curator, config_store, writer, _ = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-25.",
        source_version=SourceVersion("changed-after-draft"),
    )

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.published == ()
    assert result.stale == (ConfigStoreField.DATES,)
    assert writer.published == []


@pytest.mark.asyncio
async def test_field_cannot_be_confirmed_twice_from_the_same_draft() -> None:
    runner, curator, _, writer, _ = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)
    await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.published == ()
    assert result.not_confirmable == (ConfigStoreField.DATES,)
    assert len(writer.published) == 1


@pytest.mark.asyncio
async def test_field_absent_from_draft_is_not_confirmable() -> None:
    runner, curator, _, writer, _ = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.MODALITY,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.not_confirmable == (ConfigStoreField.MODALITY,)
    assert writer.published == []


@pytest.mark.asyncio
async def test_expired_draft_cannot_be_confirmed() -> None:
    current = [NOW]
    runner, curator, _, writer, _ = build_pipeline(now=lambda: current[0])
    await _ingest(update_request(), runner=runner, curator=curator)
    current[0] = NOW + timedelta(hours=25)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, ConfigUpdateDraftNotFound)
    assert writer.published == []


@pytest.mark.asyncio
async def test_confirmation_revalidates_role_before_publishing() -> None:
    runner, curator, _, writer, _ = build_pipeline()
    await _ingest(update_request(), runner=runner, curator=curator)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,), role=ParticipantRole.STUDENT),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.UNAUTHORIZED_ROLE
    assert writer.published == []


@pytest.mark.asyncio
async def test_writer_unavailable_fails_closed_without_marking_confirmed() -> None:
    config_store = FakeConfigStore()
    writer = FakeConfigStoreWriter(config_store=config_store, unavailable=True)
    runner, curator, _, _, lang_store = build_pipeline(config_store=config_store, writer=writer)
    await _ingest(update_request(), runner=runner, curator=curator)

    result = await _ingest(
        confirmation_request(fields=(ConfigStoreField.DATES,)),
        runner=runner,
        curator=curator,
    )

    assert isinstance(result, TeacherIngestUnavailable)
    assert await A6DraftIndex(lang_store).get(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1")
    )
