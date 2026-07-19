"""Unit tests for SqlAlchemyCrisisCaseStore using isolated SQLite."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from discord_bot.adapters.persistence.migrations import upgrade_to_head
from discord_bot.adapters.persistence.models import CrisisCaseRow, CrisisTranscriptAccessAuditRow
from discord_bot.adapters.persistence.sqlalchemy_crisis_case_store import (
    SqlAlchemyCrisisCaseStore,
)
from discord_bot.domain.crisis import (
    CrisisCaseClosureAudit,
    CrisisPackage,
    CrisisTranscriptAccessAudit,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    CrisisThreadRef,
    OriginVisibility,
    SubjectId,
    UserId,
)

NOW = datetime(2026, 7, 8, 12, 0, tzinfo=UTC)
SUBJECT = SubjectId("algebra")
USER = UserId("student-1")


def _package() -> CrisisPackage:
    return CrisisPackage(
        subject_id=SUBJECT,
        user_id=USER,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        origin_visibility=OriginVisibility.DM,
        occurred_at=NOW,
        trigger_message="no doy más",
        bot_response="mensaje de contención",
        session_transcript="no doy más",
    )


async def test_crisis_case_survives_restart_with_thread_ref() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'crisis.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyCrisisCaseStore(
                session, case_id_factory=lambda: CrisisCaseId("case-1")
            )
            created = await store.create_active_case(_package())
            await store.save_thread_ref(
                case_id=created.case_id, thread_ref=CrisisThreadRef("thread-9")
            )

        with Session(engine) as fresh_session:
            fresh_store = SqlAlchemyCrisisCaseStore(fresh_session)
            found = await fresh_store.find_active_case(user_id=USER, subject_id=SUBJECT)
            by_thread = await fresh_store.find_active_case_by_thread_ref(
                CrisisThreadRef("thread-9")
            )

    assert found is not None
    assert found.case_id == CrisisCaseId("case-1")
    assert found.thread_ref == CrisisThreadRef("thread-9")
    assert found.crisis_level == CrisisLevel.SELF_HARM_EXPLICIT
    assert by_thread == found


async def test_find_active_case_is_partitioned_by_user_and_subject() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'crisis.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyCrisisCaseStore(session)
            await store.create_active_case(_package())

            other_user = await store.find_active_case(
                user_id=UserId("student-2"), subject_id=SUBJECT
            )
            other_subject = await store.find_active_case(
                user_id=USER, subject_id=SubjectId("otra-materia")
            )
            unknown_thread = await store.find_active_case_by_thread_ref(CrisisThreadRef("missing"))

    assert other_user is None
    assert other_subject is None
    assert unknown_thread is None


async def test_close_active_case_persists_audit_and_safety_hold() -> None:
    safety_hold_until = NOW + timedelta(days=7)

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'crisis.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyCrisisCaseStore(
                session, case_id_factory=lambda: CrisisCaseId("case-1")
            )
            created = await store.create_active_case(_package())
            audit = await store.close_active_case(
                case_id=created.case_id,
                closed_by_user_id=UserId("teacher-1"),
                closed_at=NOW,
                safety_hold_until=safety_hold_until,
            )
            active = await store.find_active_case(user_id=USER, subject_id=SUBJECT)
            hold = await store.safety_hold_until(user_id=USER, subject_id=SUBJECT)
            row = session.scalar(select(CrisisCaseRow).where(CrisisCaseRow.case_id == "case-1"))

        with Session(engine) as fresh_session:
            fresh_store = SqlAlchemyCrisisCaseStore(fresh_session)
            fresh_active = await fresh_store.find_active_case(user_id=USER, subject_id=SUBJECT)
            fresh_hold = await fresh_store.safety_hold_until(user_id=USER, subject_id=SUBJECT)

    assert audit == CrisisCaseClosureAudit(
        case_id=CrisisCaseId("case-1"),
        closed_by_user_id=UserId("teacher-1"),
        closed_at=NOW,
        safety_hold_until=safety_hold_until,
    )
    assert active is None
    assert fresh_active is None
    assert hold == safety_hold_until
    assert fresh_hold == safety_hold_until
    assert row is not None
    assert row.active is False
    assert row.closed_by_user_id == "teacher-1"
    assert row.closed_at == NOW.isoformat()
    assert row.safety_hold_until == safety_hold_until.isoformat()


async def test_transcript_access_audit_is_recorded_without_content() -> None:
    audit = CrisisTranscriptAccessAudit(
        case_id=CrisisCaseId("case-1"),
        requester_user_id=UserId("teacher-1"),
        requested_at=NOW,
        outcome="published",
        message_count=12,
    )

    with tempfile.TemporaryDirectory() as tmpdir:
        database_url = f"sqlite:///{Path(tmpdir) / 'crisis.db'}"
        engine = create_engine(database_url)
        upgrade_to_head(database_url)

        with Session(engine) as session:
            store = SqlAlchemyCrisisCaseStore(session)
            await store.record_transcript_access_audit(audit)
            rows = session.scalars(select(CrisisTranscriptAccessAuditRow)).all()

    assert len(rows) == 1
    assert rows[0].case_id == "case-1"
    assert rows[0].requester_user_id == "teacher-1"
    assert rows[0].outcome == "published"
    assert rows[0].message_count == 12
