"""Unit tests for the config update draft store and Config Store writer adapters."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.models import ConfigStoreFieldHistoryRow
from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.adapters.persistence.sqlalchemy_config_store_writer import (
    SqlAlchemyConfigStoreWriter,
)
from discord_bot.adapters.persistence.sqlalchemy_config_update_draft_store import (
    SqlAlchemyConfigUpdateDraftStore,
)
from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigUpdateDraft,
    ConfigUpdateDraftField,
    ConfigUpdateDraftId,
    SourceVersion,
    SubjectId,
    UserId,
)
from discord_bot.domain.ports.config_store_writer import ConfigStoreFieldPublished

NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
SUBJECT = SubjectId("algebra")


@pytest.fixture
def session() -> Iterator[Session]:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'drafts.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)
        with Session(engine) as sql_session:
            yield sql_session


def sample_draft(*, expires_at: datetime = NOW + timedelta(hours=24)) -> ConfigUpdateDraft:
    return ConfigUpdateDraft(
        draft_id=ConfigUpdateDraftId("draft-1"),
        subject_id=SUBJECT,
        created_by=UserId("teacher-1"),
        created_at=NOW,
        expires_at=expires_at,
        fields=(
            ConfigUpdateDraftField(
                field=ConfigStoreField.DATES,
                proposed_value="Primer parcial: 2026-08-20.",
                source_fragment="el parcial pasa al 20/08",
                observed_source_version=SourceVersion("old-1"),
            ),
            ConfigUpdateDraftField(
                field=ConfigStoreField.ACTIVE_EVALUABLES,
                proposed_value=(
                    ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
                ),
                source_fragment="TP1 sigue activo",
                observed_source_version=None,
            ),
        ),
    )


async def test_draft_store_round_trips_draft_with_fields(session: Session) -> None:
    store = SqlAlchemyConfigUpdateDraftStore(session)
    draft = sample_draft()

    await store.create(draft=draft)
    loaded = await store.get_active(subject_id=SUBJECT, draft_id=draft.draft_id, now=NOW)

    assert loaded is not None
    assert loaded.field_for(ConfigStoreField.DATES) == draft.field_for(ConfigStoreField.DATES)
    assert loaded.field_for(ConfigStoreField.ACTIVE_EVALUABLES) == draft.field_for(
        ConfigStoreField.ACTIVE_EVALUABLES
    )


async def test_draft_store_hides_expired_and_foreign_subject_drafts(
    session: Session,
) -> None:
    store = SqlAlchemyConfigUpdateDraftStore(session)
    await store.create(draft=sample_draft(expires_at=NOW + timedelta(hours=24)))

    expired = await store.get_active(
        subject_id=SUBJECT,
        draft_id=ConfigUpdateDraftId("draft-1"),
        now=NOW + timedelta(hours=25),
    )
    foreign = await store.get_active(
        subject_id=SubjectId("otra-materia"),
        draft_id=ConfigUpdateDraftId("draft-1"),
        now=NOW,
    )

    assert expired is None
    assert foreign is None


async def test_draft_store_marks_fields_confirmed(session: Session) -> None:
    store = SqlAlchemyConfigUpdateDraftStore(session)
    await store.create(draft=sample_draft())

    await store.mark_fields_confirmed(
        subject_id=SUBJECT,
        draft_id=ConfigUpdateDraftId("draft-1"),
        fields=(ConfigStoreField.DATES,),
    )
    loaded = await store.get_active(
        subject_id=SUBJECT, draft_id=ConfigUpdateDraftId("draft-1"), now=NOW
    )

    assert loaded is not None
    dates = loaded.field_for(ConfigStoreField.DATES)
    evaluables = loaded.field_for(ConfigStoreField.ACTIVE_EVALUABLES)
    assert dates is not None and dates.confirmed is True
    assert evaluables is not None and evaluables.confirmed is False


async def test_writer_publishes_field_and_preserves_history(session: Session) -> None:
    versions = iter((SourceVersion("v-new-1"), SourceVersion("v-new-2")))
    writer = SqlAlchemyConfigStoreWriter(
        session,
        now=lambda: NOW,
        source_version_factory=lambda: next(versions),
    )
    reader = SqlAlchemyConfigStore(session)

    first = await writer.publish_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-20.",
    )
    second = await writer.publish_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.DATES,
        value="Primer parcial: 2026-08-27.",
    )
    current = await reader.get_field(subject_id=SUBJECT, field=ConfigStoreField.DATES)

    assert isinstance(first, ConfigStoreFieldPublished)
    assert isinstance(second, ConfigStoreFieldPublished)
    assert isinstance(current, ConfigStoreFieldAvailable)
    assert current.value == "Primer parcial: 2026-08-27."
    assert current.source_version == SourceVersion("v-new-2")

    history = session.scalars(
        select(ConfigStoreFieldHistoryRow).order_by(ConfigStoreFieldHistoryRow.source_version)
    ).all()
    assert [(row.source_version, row.value_text) for row in history] == [
        ("v-new-1", "Primer parcial: 2026-08-20."),
        ("v-new-2", "Primer parcial: 2026-08-27."),
    ]


async def test_writer_round_trips_active_evaluables(session: Session) -> None:
    writer = SqlAlchemyConfigStoreWriter(session, now=lambda: NOW)
    reader = SqlAlchemyConfigStore(session)
    evaluables = (ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),)

    result = await writer.publish_field(
        subject_id=SUBJECT,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=evaluables,
    )
    current = await reader.get_field(subject_id=SUBJECT, field=ConfigStoreField.ACTIVE_EVALUABLES)

    assert isinstance(result, ConfigStoreFieldPublished)
    assert isinstance(current, ConfigStoreFieldAvailable)
    assert current.value == evaluables
