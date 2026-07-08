"""Behavior tests for the teacher_ingest pipeline (/actualizar-catedra path)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from discord_bot.application.agents.a6_curator import A6KnowledgeCurator
from discord_bot.application.pipeline.teacher_ingest import teacher_ingest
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
from tests.fakes.config_store import FakeConfigStore
from tests.fakes.config_store_writer import FakeConfigStoreWriter
from tests.fakes.config_update_draft_store import FakeConfigUpdateDraftStore
from tests.fakes.llm_client import FakeLLMClient

SUBJECT = SubjectId("algebra")
TEACHER = UserId("teacher-1")
NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)

UPDATE_TEXT = "El primer parcial pasa al 20/08. TP1 sigue activo con ayuda guiada."

EXTRACTION_JSON = json.dumps(
    {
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
)


def build_curator(
    *,
    config_store: FakeConfigStore | None = None,
    writer: FakeConfigStoreWriter | None = None,
    draft_store: FakeConfigUpdateDraftStore | None = None,
    llm_client: FakeLLMClient | None = None,
    now: datetime = NOW,
) -> tuple[A6KnowledgeCurator, FakeConfigStore, FakeConfigStoreWriter, FakeConfigUpdateDraftStore]:
    store = config_store or FakeConfigStore()
    resolved_writer = writer or FakeConfigStoreWriter(config_store=store)
    drafts = draft_store or FakeConfigUpdateDraftStore()
    curator = A6KnowledgeCurator(
        config_store=store,
        config_store_writer=resolved_writer,
        draft_store=drafts,
        llm_client=llm_client or FakeLLMClient(responses={UPDATE_TEXT: EXTRACTION_JSON}),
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
    curator, _, _, drafts = build_curator(config_store=config_store)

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


@pytest.mark.asyncio
async def test_fragment_missing_from_text_drops_field_and_avoids_draft() -> None:
    bad_extraction = json.dumps(
        {
            "fields": [
                {
                    "field": "dates",
                    "value": "Primer parcial: 2026-08-20.",
                    "source_fragment": "texto que no aparece en el mensaje",
                }
            ]
        }
    )
    curator, _, _, drafts = build_curator(
        llm_client=FakeLLMClient(responses={UPDATE_TEXT: bad_extraction})
    )

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_unparseable_extraction_produces_no_confirmable_fields() -> None:
    curator, _, _, drafts = build_curator(llm_client=FakeLLMClient(default_response="no soy json"))

    result = await teacher_ingest(request=update_request(), a6=curator)

    assert isinstance(result, ConfigUpdateNoConfirmableFields)
    assert drafts.draft_count() == 0


@pytest.mark.asyncio
async def test_llm_unavailable_fails_closed_without_draft() -> None:
    curator, _, _, drafts = build_curator(llm_client=FakeLLMClient(unavailable=True))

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
        llm_client=FakeLLMClient(unavailable=True),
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
