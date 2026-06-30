"""Integration tests for SQLAlchemy-backed Config Store."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.sqlalchemy_config_store import SqlAlchemyConfigStore
from discord_bot.domain.models import (
    ActiveEvaluable,
    AssistanceMode,
    ConfigStoreField,
    ConfigStoreFieldAvailable,
    ConfigStoreFieldUnavailable,
    SourceVersion,
    SubjectId,
)
from tests.helpers.config_store_seed import seed_config_store_field, upgrade_config_store_to_head

SUBJECT = SubjectId("algebra")
VERSION = SourceVersion("018f5e12-3c4a-7000-8000-000000000001")


@pytest.mark.integration
def test_sqlalchemy_config_store_reads_seeded_fields() -> None:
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

            dates = store.get_field(subject_id=SUBJECT, field=ConfigStoreField.DATES)
            evaluables = store.get_field(
                subject_id=SUBJECT,
                field=ConfigStoreField.ACTIVE_EVALUABLES,
            )
            missing = store.get_field(subject_id=SUBJECT, field=ConfigStoreField.MODALITY)

    assert dates == ConfigStoreFieldAvailable(
        value="Primer parcial: 15 de agosto.",
        source_version=VERSION,
    )
    assert evaluables == ConfigStoreFieldAvailable(
        value=(ActiveEvaluable(label="TP2", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),),
        source_version=VERSION,
    )
    assert missing == ConfigStoreFieldUnavailable()
