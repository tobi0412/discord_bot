"""Behavior tests for the teacher_ingest pipeline (/actualizar-catedra path)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage

from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    ConfigUpdateConfirmationRequest,
    ConfigUpdateConfirmed,
    ConfigUpdateDraftCreated,
    ConfigUpdateDraftId,
    ConfigUpdateDraftNotFound,
    ConfigUpdateNoConfirmableFields,
    DiscordSurface,
    ParticipantRole,
    SourceVersion,
    SubjectId,
    TeacherCommand,
    TeacherIngestRejected,
    TeacherIngestRejectionReason,
    TeacherIngestRequest,
    TeacherIngestUnavailable,
    UserId,
)
from discord_bot.graph.agents.a6_curator import A6KnowledgeCurator
from discord_bot.graph.pipeline.teacher_ingest import teacher_ingest
from tests.fakes.chat_model import FakeToolCallingChatModel, tool_call, tool_calls
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.config_store_writer import FakeConfigStoreWriter
from tests.fakes.config_update_draft_store import FakeConfigUpdateDraftStore

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)

UPDATE_TEXT = "El primer parcial pasa al 20/08. TP1 sigue activo con ayuda guiada."

EXTRACTION_ARGS = {
    "fields": [
        {
            "field": "dates",
            "value": "Primer parcial: 2026-08-20.",
            "source_fragment": "El primer parcial pasa al 20/08",
        },
        {
            "field": "active_evaluables",
            "value": [{"label": "TP1", "assistance_mode_floor": "guided_only"}],
            "source_fragment": "TP1 sigue activo con ayuda guiada",
        },
    ]
}

EXTRACTION_TOOL_CALL = tool_call(
    "propose_config_fields",
    EXTRACTION_ARGS,
)


def build_curator(
    *,
    config_store: FakeConfigStore | None = None,
    writer: FakeConfigStoreWriter | None = None,
    draft_store: FakeConfigUpdateDraftStore | None = None,
    chat_model: FakeToolCallingChatModel | None = None,
    now: datetime = NOW,
) -> tuple[A6KnowledgeCurator, FakeConfigStore, FakeConfigStoreWriter, FakeConfigUpdateDraftStore]:
    store = config_store or FakeConfigStore()
    resolved_writer = writer or FakeConfigStoreWriter(config_store=store)
    drafts = draft_store or FakeConfigUpdateDraftStore()
    curator = A6KnowledgeCurator(
        config_store=store,
        config_store_writer=resolved_writer,
        draft_store=drafts,
        chat_model=chat_model or FakeToolCallingChatModel([EXTRACTION_TOOL_CALL]),
        now=lambda: now,
        draft_id_factory=lambda: ConfigUpdateDraftId("draft-1"),
    )
    return curator, store, resolved_writer, drafts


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
    curator, _, writer, drafts = build_curator()

    result = await teacher_ingest(request=update_request(role=ParticipantRole.STUDENT), a6=curator)

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.UNAUTHORIZED_ROLE
    assert drafts.draft_count() == 0
    assert writer.published == []


@pytest.mark.asyncio
async def test_wrong_surface_is_rejected_before_any_draft_write() -> None:
    curator, _, _, drafts = build_curator()

    result = await teacher_ingest(
        request=update_request(surface=DiscordSurface.STUDENT_PUBLIC), a6=curator
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.WRONG_SURFACE
    assert drafts.draft_count() == 0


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
    curator, _, _, drafts = build_curator(
        config_store=config_store,
        chat_model=chat_model,
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateDraftCreated)
    stored = drafts.stored_draft(subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1"))
    assert stored is not None
    dates = stored.field_for(ConfigStoreField.DATES)
    assert dates is not None
    assert dates.proposed_value == "Primer parcial: 2026-08-20."
    assert dates.source_fragment == "El primer parcial pasa al 20/08"
    assert dates.observed_source_version == SourceVersion("old-1")
    assert stored.expires_at == NOW + timedelta(hours=24)

    by_field = {proposal.field: proposal for proposal in result.proposals}
    assert by_field[ConfigStoreField.DATES].conflicts_with_current is True
    assert by_field[ConfigStoreField.DATES].current_value == "Primer parcial: 2026-08-10."
    assert by_field[ConfigStoreField.ACTIVE_EVALUABLES].current_value is None
    assert "draft-1" in result.body
    assert chat_model.bindings[0][1] == "propose_config_fields"
    schema = chat_model.bindings[0][0][0].model_json_schema()
    assert set(schema["properties"]) == {"fields"}


@pytest.mark.asyncio
async def test_fragment_missing_from_text_drops_field_and_avoids_draft() -> None:
    bad_extraction = tool_call(
        "propose_config_fields",
        {
            "fields": [
                {
                    "field": "dates",
                    "value": "Primer parcial: 2026-08-20.",
                    "source_fragment": "texto que no aparece en el mensaje",
                }
            ]
        },
    )
    curator, _, _, drafts = build_curator(chat_model=FakeToolCallingChatModel([bad_extraction]))

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_unparseable_extraction_produces_no_confirmable_fields() -> None:
    curator, _, _, drafts = build_curator(
        chat_model=FakeToolCallingChatModel([AIMessage(content="no tool call")])
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_empty_proposal_list_is_explicit_abstention() -> None:
    curator, _, _, drafts = build_curator(
        chat_model=FakeToolCallingChatModel([tool_call("propose_config_fields", {"fields": []})])
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_multiple_forced_proposal_calls_are_rejected() -> None:
    curator, _, _, drafts = build_curator(
        chat_model=FakeToolCallingChatModel(
            [
                tool_calls(
                    ("propose_config_fields", EXTRACTION_ARGS),
                    ("propose_config_fields", {"fields": []}),
                )
            ]
        )
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_field_discriminated_schema_rejects_wrong_value_shape() -> None:
    curator, _, _, drafts = build_curator(
        chat_model=FakeToolCallingChatModel(
            [
                tool_call(
                    "propose_config_fields",
                    {
                        "fields": [
                            {
                                "field": "active_evaluables",
                                "value": "TP1",
                                "source_fragment": "TP1 sigue activo",
                            }
                        ]
                    },
                )
            ]
        )
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_llm_unavailable_fails_closed_without_draft() -> None:
    curator, _, _, drafts = build_curator(
        chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")])
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, TeacherIngestUnavailable)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_confirmation_publishes_selected_field_and_marks_it_confirmed() -> None:
    curator, config_store, writer, drafts = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=curator
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert [item.field for item in result.published] == [ConfigStoreField.DATES]
    assert writer.published == [(SUBJECT, ConfigStoreField.DATES, "Primer parcial: 2026-08-20.")]
    stored = drafts.stored_draft(subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1"))
    assert stored is not None
    dates = stored.field_for(ConfigStoreField.DATES)
    assert dates is not None and dates.confirmed is True
    evaluables = stored.field_for(ConfigStoreField.ACTIVE_EVALUABLES)
    assert evaluables is not None and evaluables.confirmed is False


@pytest.mark.asyncio
async def test_confirmed_active_evaluables_publish_as_complete_list() -> None:
    curator, _, writer, _ = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.ACTIVE_EVALUABLES,)),
        a6=curator,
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
    curator, config_store, writer, _ = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)
    config_store.seed_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-25.",
        source_version=SourceVersion("changed-after-draft"),
    )

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=curator
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.published == ()
    assert result.stale == (ConfigStoreField.DATES,)
    assert writer.published == []


@pytest.mark.asyncio
async def test_field_cannot_be_confirmed_twice_from_the_same_draft() -> None:
    curator, _, writer, _ = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)
    await teacher_ingest(request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=curator
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.published == ()
    assert result.not_confirmable == (ConfigStoreField.DATES,)
    assert len(writer.published) == 1


@pytest.mark.asyncio
async def test_field_absent_from_draft_is_not_confirmable() -> None:
    curator, _, writer, _ = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.MODALITY,)), a6=curator
    )

    assert isinstance(result, ConfigUpdateConfirmed)
    assert result.not_confirmable == (ConfigStoreField.MODALITY,)
    assert writer.published == []


@pytest.mark.asyncio
async def test_expired_draft_cannot_be_confirmed() -> None:
    curator, config_store, writer, drafts = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)

    late_curator = A6KnowledgeCurator(
        config_store=config_store,
        config_store_writer=writer,
        draft_store=drafts,
        chat_model=FakeToolCallingChatModel([RuntimeError("model unavailable")]),
        now=lambda: NOW + timedelta(hours=25),
        draft_id_factory=lambda: ConfigUpdateDraftId("unused"),
    )
    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=late_curator
    )

    assert isinstance(result, ConfigUpdateDraftNotFound)
    assert writer.published == []


@pytest.mark.asyncio
async def test_confirmation_revalidates_role_before_publishing() -> None:
    curator, _, writer, _ = build_curator()
    await teacher_ingest(request=update_request(), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(
            fields=(ConfigStoreField.DATES,), role=ParticipantRole.STUDENT
        ),
        a6=curator,
    )

    assert isinstance(result, TeacherIngestRejected)
    assert result.reason is TeacherIngestRejectionReason.UNAUTHORIZED_ROLE
    assert writer.published == []


@pytest.mark.asyncio
async def test_writer_unavailable_fails_closed_without_marking_confirmed() -> None:
    config_store = FakeConfigStore()
    writer = FakeConfigStoreWriter(config_store=config_store, unavailable=True)
    curator, _, _, drafts = build_curator(config_store=config_store, writer=writer)
    await teacher_ingest(request=update_request(), a6=curator)

    result = await teacher_ingest(
        request=confirmation_request(fields=(ConfigStoreField.DATES,)), a6=curator
    )

    assert isinstance(result, TeacherIngestUnavailable)
    stored = drafts.stored_draft(subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1"))
    assert stored is not None
    dates = stored.field_for(ConfigStoreField.DATES)
    assert dates is not None and dates.confirmed is False
