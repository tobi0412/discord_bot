"""Behavior tests for in-memory ConfigStore fake."""

from __future__ import annotations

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
from tests.fakes.config_store import FakeConfigStore

ALGEBRA = SubjectId("algebra")
CALCULUS = SubjectId("calculus")
VERSION = SourceVersion("018f5e12-3c4a-7000-8000-000000000001")


async def test_fake_config_store_returns_unavailable_when_field_not_seeded(
    config_store: FakeConfigStore,
) -> None:
    result = await config_store.get_field(subject_id=ALGEBRA, field=ConfigStoreField.DATES)

    assert result == ConfigStoreFieldUnavailable()


async def test_fake_config_store_returns_string_field_with_source_version(
    config_store: FakeConfigStore,
) -> None:
    config_store.seed_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.MODALITY,
        value="Presencial los martes y jueves.",
        source_version=VERSION,
    )

    result = await config_store.get_field(subject_id=ALGEBRA, field=ConfigStoreField.MODALITY)

    assert result == ConfigStoreFieldAvailable(
        value="Presencial los martes y jueves.",
        source_version=VERSION,
    )


async def test_fake_config_store_round_trips_active_evaluables(
    config_store: FakeConfigStore,
) -> None:
    evaluables = (
        ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),
        ActiveEvaluable(label="Parcial 1", assistance_mode_floor=AssistanceMode.REFUSE_SOLUTION),
    )
    config_store.seed_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=evaluables,
        source_version=VERSION,
    )

    result = await config_store.get_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
    )

    assert result == ConfigStoreFieldAvailable(value=evaluables, source_version=VERSION)


async def test_fake_config_store_treats_empty_active_evaluables_as_available(
    config_store: FakeConfigStore,
) -> None:
    config_store.seed_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=(),
        source_version=VERSION,
    )

    result = await config_store.get_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
    )

    assert result == ConfigStoreFieldAvailable(value=(), source_version=VERSION)


async def test_fake_config_store_get_active_evaluables_returns_typed_tuple(
    config_store: FakeConfigStore,
) -> None:
    evaluables = (ActiveEvaluable(label="TP1", assistance_mode_floor=AssistanceMode.GUIDED_ONLY),)
    config_store.seed_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.ACTIVE_EVALUABLES,
        value=evaluables,
        source_version=VERSION,
    )

    result = await config_store.get_active_evaluables(subject_id=ALGEBRA)

    assert result == evaluables


async def test_fake_config_store_get_active_evaluables_unavailable_when_missing(
    config_store: FakeConfigStore,
) -> None:
    result = await config_store.get_active_evaluables(subject_id=ALGEBRA)

    assert result == ConfigStoreFieldUnavailable()


async def test_fake_config_store_partitions_by_subject_id(config_store: FakeConfigStore) -> None:
    config_store.seed_field(
        subject_id=ALGEBRA,
        field=ConfigStoreField.RULES,
        value="Algebra rules",
        source_version=VERSION,
    )
    config_store.seed_field(
        subject_id=CALCULUS,
        field=ConfigStoreField.RULES,
        value="Calculus rules",
        source_version=SourceVersion("018f5e12-3c4a-7000-8000-000000000002"),
    )

    algebra = await config_store.get_field(subject_id=ALGEBRA, field=ConfigStoreField.RULES)
    calculus = await config_store.get_field(subject_id=CALCULUS, field=ConfigStoreField.RULES)
    missing = await config_store.get_field(subject_id=CALCULUS, field=ConfigStoreField.DATES)

    assert algebra == ConfigStoreFieldAvailable(value="Algebra rules", source_version=VERSION)
    assert calculus == ConfigStoreFieldAvailable(
        value="Calculus rules",
        source_version=SourceVersion("018f5e12-3c4a-7000-8000-000000000002"),
    )
    assert missing == ConfigStoreFieldUnavailable()
