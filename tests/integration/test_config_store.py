"""Integration tests for SQLAlchemy-backed Config Store."""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.domain.config_update import (
    ActiveEvaluable,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldUnavailable,
)
from discord_bot.domain.models import (
    AssistanceMode,
    SourceVersion,
    SubjectId,
)
from tests.helpers.config_store_seed import seed_config_store_field, upgrade_config_store_to_head

SUBJECT = SubjectId("algebra")
VERSION = SourceVersion("018f5e12-3c4a-7000-8000-000000000001")


@pytest.mark.integration
async def test_sqlalchemy_config_store_reads_seeded_fields() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'config.db'}"
        engine = create_engine(database_url)
        upgrade_config_store_to_head(database_url)

        with Session(engine) as session:
            seed_config_store_field(
                session,
                subject_id=SUBJECT,
                field=ConfigStoreField.DATES,
                value="Primer parcial: 15 de agosto.",
                source_version=VERSION,
            )
            seed_config_store_field(
                session,
                subject_id=SUBJECT,
                field=ConfigStoreField.ACTIVE_EVALUABLES,
                value=(
                    ActiveEvaluable(label="TP2", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
                ),
                source_version=VERSION,
            )

            store = SqlAlchemyConfigStore(session)

            dates = await store.get_field(subject_id=SUBJECT, field=ConfigStoreField.DATES)
            evaluables = await store.get_field(
                subject_id=SUBJECT,
                field=ConfigStoreField.ACTIVE_EVALUABLES,
            )
            missing = await store.get_field(subject_id=SUBJECT, field=ConfigStoreField.MODALITY)

    assert dates == ConfigStoreFieldAvailable(
        value="Primer parcial: 15 de agosto.",
        source_version=VERSION,
    )
    assert evaluables == ConfigStoreFieldAvailable(
        value=(ActiveEvaluable(label="TP2", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),),
        source_version=VERSION,
    )
    assert missing == ConfigStoreFieldUnavailable()


@pytest.mark.integration
async def test_sqlalchemy_config_store_concurrent_reads_are_safe() -> None:
    """Concurrent get_field calls must not share the sync Session across threads."""
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'config.db'}"
        engine = create_engine(database_url)
        upgrade_config_store_to_head(database_url)

        with Session(engine) as session:
            seed_config_store_field(
                session,
                subject_id=SUBJECT,
                field=ConfigStoreField.DATES,
                value="Primer parcial: 15 de agosto.",
                source_version=VERSION,
            )
            seed_config_store_field(
                session,
                subject_id=SUBJECT,
                field=ConfigStoreField.ACTIVE_EVALUABLES,
                value=(
                    ActiveEvaluable(label="TP2", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
                ),
                source_version=VERSION,
            )

            store = SqlAlchemyConfigStore(session)

            dates_one, evaluables, dates_two = await asyncio.gather(
                store.get_field(subject_id=SUBJECT, field=ConfigStoreField.DATES),
                store.get_field(subject_id=SUBJECT, field=ConfigStoreField.ACTIVE_EVALUABLES),
                store.get_field(subject_id=SUBJECT, field=ConfigStoreField.DATES),
            )

    assert (
        dates_one
        == dates_two
        == ConfigStoreFieldAvailable(
            value="Primer parcial: 15 de agosto.",
            source_version=VERSION,
        )
    )
    assert evaluables == ConfigStoreFieldAvailable(
        value=(ActiveEvaluable(label="TP2", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),),
        source_version=VERSION,
    )
