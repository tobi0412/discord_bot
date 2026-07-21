"""Behavior tests for crisis_escalation protocol."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from discord_bot.domain.crisis import (
    CrisisCase,
    CrisisCaseClosed,
    CrisisCaseClosureAudit,
    CrisisDmHistoryFetched,
    CrisisDmHistoryMessage,
    CrisisPackage,
    CrisisThreadCommandIgnored,
    CrisisThreadCommandRequest,
    CrisisThreadCreated,
    CrisisThreadNotFound,
    CrisisThreadUpdated,
    CrisisTranscriptAccessAudit,
    CrisisTranscriptExpansion,
    CrisisTranscriptExpansionPublished,
    GatewayFailed,
    GatewayUnavailable,
)
from discord_bot.domain.models import (
    CrisisCaseId,
    CrisisLevel,
    CrisisThreadRef,
    OriginVisibility,
    SubjectId,
    UserId,
)
from discord_bot.infrastructure.crisis_escalation_protocol import CrisisEscalationProtocol

SUBJECT = SubjectId("algebra")
USER = UserId("12345")
CASE_ID = CrisisCaseId("case-1")
THREAD_REF = CrisisThreadRef("777")
NOW = datetime(2026, 7, 7, 12, 0, tzinfo=UTC)


class FakeCrisisCaseStore:
    def __init__(self, active_case: CrisisCase | None) -> None:
        self.active_case = active_case
        self.saved_thread_refs: list[tuple[CrisisCaseId, CrisisThreadRef]] = []
        self.audits: list[CrisisTranscriptAccessAudit] = []
        self.closure_audits: list[CrisisCaseClosureAudit] = []

    async def find_active_case(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisCase | None:
        if self.active_case is None:
            return None
        if self.active_case.user_id == user_id and self.active_case.subject_id == subject_id:
            return self.active_case
        return None

    async def create_active_case(self, package: CrisisPackage) -> CrisisCase:
        self.active_case = CrisisCase(
            case_id=CASE_ID,
            user_id=package.user_id,
            subject_id=package.subject_id,
            crisis_level=package.crisis_level,
            opened_at=package.occurred_at,
            thread_ref=None,
        )
        return self.active_case

    async def save_thread_ref(
        self,
        *,
        case_id: CrisisCaseId,
        thread_ref: CrisisThreadRef,
    ) -> None:
        self.saved_thread_refs.append((case_id, thread_ref))
        if self.active_case is not None and self.active_case.case_id == case_id:
            self.active_case = replace(self.active_case, thread_ref=thread_ref)

    async def find_active_case_by_thread_ref(
        self,
        thread_ref: CrisisThreadRef,
    ) -> CrisisCase | None:
        if self.active_case is not None and self.active_case.thread_ref == thread_ref:
            return self.active_case
        return None

    async def record_transcript_access_audit(
        self,
        audit: CrisisTranscriptAccessAudit,
    ) -> None:
        self.audits.append(audit)

    async def close_active_case(
        self,
        *,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        closed_at: datetime,
        safety_hold_until: datetime,
    ) -> CrisisCaseClosureAudit | None:
        if self.active_case is None or self.active_case.case_id != case_id:
            return None
        audit = CrisisCaseClosureAudit(
            case_id=case_id,
            closed_by_user_id=closed_by_user_id,
            closed_at=closed_at,
            safety_hold_until=safety_hold_until,
        )
        self.closure_audits.append(audit)
        self.active_case = None
        return audit

    async def safety_hold_until(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> datetime | None:
        for audit in reversed(self.closure_audits):
            if user_id == USER and subject_id == SUBJECT:
                return audit.safety_hold_until
        return None


class FakeCrisisThreadGateway:
    def __init__(self) -> None:
        self.created_packages: list[CrisisPackage] = []
        self.updated_packages: list[tuple[CrisisThreadRef, CrisisPackage]] = []
        self.published_expansions: list[tuple[CrisisThreadRef, CrisisTranscriptExpansion]] = []
        self.published_closed_notices: list[
            tuple[CrisisThreadRef, CrisisCaseId, UserId, datetime]
        ] = []
        self.create_result: CrisisThreadCreated | GatewayFailed | GatewayUnavailable = (
            CrisisThreadCreated(thread_ref=THREAD_REF)
        )
        self.update_result: (
            CrisisThreadUpdated | CrisisThreadNotFound | GatewayFailed | GatewayUnavailable
        ) = CrisisThreadUpdated(thread_ref=THREAD_REF)
        self.publish_result: (
            CrisisTranscriptExpansionPublished | GatewayFailed | GatewayUnavailable
        ) = CrisisTranscriptExpansionPublished(message_count=0)
        self.publish_closed_result: CrisisThreadUpdated | GatewayFailed | GatewayUnavailable = (
            CrisisThreadUpdated(thread_ref=THREAD_REF)
        )

    async def create_thread(
        self,
        package: CrisisPackage,
    ) -> CrisisThreadCreated | GatewayFailed | GatewayUnavailable:
        self.created_packages.append(package)
        return self.create_result

    async def update_thread(
        self,
        *,
        thread_ref: CrisisThreadRef,
        package: CrisisPackage,
    ) -> CrisisThreadUpdated | CrisisThreadNotFound | GatewayFailed | GatewayUnavailable:
        self.updated_packages.append((thread_ref, package))
        return self.update_result

    async def publish_case_closed_notice(
        self,
        *,
        thread_ref: CrisisThreadRef,
        case_id: CrisisCaseId,
        closed_by_user_id: UserId,
        safety_hold_until: datetime,
    ) -> CrisisThreadUpdated | GatewayFailed | GatewayUnavailable:
        self.published_closed_notices.append(
            (thread_ref, case_id, closed_by_user_id, safety_hold_until),
        )
        return self.publish_closed_result

    async def publish_transcript_expansion(
        self,
        *,
        thread_ref: CrisisThreadRef,
        expansion: CrisisTranscriptExpansion,
    ) -> CrisisTranscriptExpansionPublished | GatewayFailed | GatewayUnavailable:
        self.published_expansions.append((thread_ref, expansion))
        if isinstance(self.publish_result, CrisisTranscriptExpansionPublished):
            return CrisisTranscriptExpansionPublished(message_count=len(expansion.messages))
        return self.publish_result


class FakeDmHistoryReader:
    def __init__(self) -> None:
        self.fetches: list[tuple[UserId, SubjectId]] = []
        self.result: CrisisDmHistoryFetched | GatewayFailed | GatewayUnavailable = (
            CrisisDmHistoryFetched(
                messages=(
                    CrisisDmHistoryMessage(
                        occurred_at=NOW,
                        author_label="student",
                        content="mensaje viejo",
                    ),
                ),
            )
        )

    async def fetch_dm_history(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> CrisisDmHistoryFetched | GatewayFailed | GatewayUnavailable:
        self.fetches.append((user_id, subject_id))
        return self.result


async def test_escalation_creates_teacher_thread_and_persists_ref_for_new_case() -> None:
    store = FakeCrisisCaseStore(active_case=None)
    gateway = FakeCrisisThreadGateway()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)
    package = _package()

    result = await protocol.escalate(package)

    assert result.thread_ref == THREAD_REF
    assert gateway.created_packages == [package.with_case_id(CASE_ID)]
    assert store.saved_thread_refs == [(CASE_ID, THREAD_REF)]
    assert store.active_case == CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )


async def test_escalation_updates_existing_teacher_thread_without_creating_duplicate() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_AMBIGUOUS,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)
    package = _package()

    result = await protocol.escalate(package)

    assert result.thread_ref == THREAD_REF
    assert gateway.created_packages == []
    assert gateway.updated_packages == [(THREAD_REF, package.with_case_id(CASE_ID))]
    assert store.saved_thread_refs == []


async def test_escalation_does_not_recreate_when_stored_thread_is_not_found() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    gateway.update_result = CrisisThreadNotFound(thread_ref=THREAD_REF)
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.escalate(_package())

    assert result.reason == "crisis_thread_not_found"
    assert gateway.created_packages == []
    assert store.saved_thread_refs == []


async def test_thread_command_expands_dm_history_and_records_restricted_audit() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    history_reader = FakeDmHistoryReader()
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result.message_count == 1
    assert history_reader.fetches == [(USER, SUBJECT)]
    assert len(gateway.published_expansions) == 1
    published_thread, expansion = gateway.published_expansions[0]
    assert published_thread == THREAD_REF
    assert expansion.case_id == CASE_ID
    assert expansion.messages[0].content == "mensaje viejo"
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="published",
            message_count=1,
        ),
    ]


async def test_thread_command_empty_dm_history_is_published_and_audited() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    history_reader = FakeDmHistoryReader()
    history_reader.result = CrisisDmHistoryFetched(messages=())
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == CrisisTranscriptExpansionPublished(message_count=0)
    assert gateway.published_expansions[0][1].messages == ()
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="published",
            message_count=0,
        ),
    ]


async def test_thread_command_rejects_mismatched_expected_case_id() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot cerrar-caso",
            requested_at=NOW,
            expected_case_id=CrisisCaseId("other-case"),
        ),
    )

    assert result == CrisisThreadCommandIgnored(reason="crisis_case_mismatch")
    assert store.active_case is existing
    assert gateway.published_closed_notices == []


async def test_thread_command_closes_active_case_and_records_hold_audit() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot cerrar-caso",
            requested_at=NOW,
        ),
    )

    assert result == CrisisCaseClosed(
        case_id=CASE_ID,
        safety_hold_until=NOW + timedelta(days=7),
    )
    assert store.active_case is None
    assert store.closure_audits == [
        CrisisCaseClosureAudit(
            case_id=CASE_ID,
            closed_by_user_id=UserId("teacher-1"),
            closed_at=NOW,
            safety_hold_until=NOW + timedelta(days=7),
        ),
    ]
    assert gateway.published_closed_notices == [
        (THREAD_REF, CASE_ID, UserId("teacher-1"), NOW + timedelta(days=7)),
    ]


async def test_thread_command_is_ignored_outside_active_crisis_thread() -> None:
    store = FakeCrisisCaseStore(active_case=None)
    gateway = FakeCrisisThreadGateway()
    history_reader = FakeDmHistoryReader()
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == CrisisThreadCommandIgnored(reason="inactive_crisis_thread")
    assert history_reader.fetches == []
    assert gateway.published_expansions == []
    assert store.audits == []


async def test_escalation_create_failure_preserves_gateway_reason_token() -> None:
    store = FakeCrisisCaseStore(active_case=None)
    gateway = FakeCrisisThreadGateway()
    gateway.create_result = GatewayFailed(reason="channel_not_found")
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.escalate(_package())

    assert result == GatewayFailed(reason="channel_not_found")
    assert store.saved_thread_refs == []


async def test_escalation_create_unavailable_fails_closed() -> None:
    store = FakeCrisisCaseStore(active_case=None)
    gateway = FakeCrisisThreadGateway()
    gateway.create_result = GatewayUnavailable()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.escalate(_package())

    assert result == GatewayUnavailable()
    assert store.saved_thread_refs == []


async def test_escalation_update_failure_preserves_gateway_reason_token() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    gateway.update_result = GatewayFailed(reason="discord_permission_denied")
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.escalate(_package())

    assert result == GatewayFailed(reason="discord_permission_denied")
    assert gateway.created_packages == []


async def test_escalation_update_unavailable_fails_closed() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    gateway.update_result = GatewayUnavailable()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.escalate(_package())

    assert result == GatewayUnavailable()
    assert gateway.created_packages == []


async def test_thread_command_dm_fetch_failure_preserves_reason_token_and_audits() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    history_reader = FakeDmHistoryReader()
    history_reader.result = GatewayFailed(reason="dm_user_not_found")
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == GatewayFailed(reason="dm_user_not_found")
    assert gateway.published_expansions == []
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="fetch_failed:dm_user_not_found",
            message_count=0,
        ),
    ]


async def test_thread_command_dm_fetch_unavailable_fails_closed_and_audits() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    history_reader = FakeDmHistoryReader()
    history_reader.result = GatewayUnavailable()
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == GatewayUnavailable()
    assert gateway.published_expansions == []
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="fetch_unavailable",
            message_count=0,
        ),
    ]


async def test_thread_command_publish_failure_preserves_reason_token_and_audits() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    gateway.publish_result = GatewayFailed(
        reason="discord_permission_denied",
    )
    history_reader = FakeDmHistoryReader()
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == GatewayFailed(reason="discord_permission_denied")
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="publish_failed:discord_permission_denied",
            message_count=1,
        ),
    ]


async def test_thread_command_publish_unavailable_fails_closed_and_audits() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    gateway.publish_result = GatewayUnavailable()
    history_reader = FakeDmHistoryReader()
    protocol = CrisisEscalationProtocol(
        case_store=store,
        thread_gateway=gateway,
        dm_history_reader=history_reader,
    )

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == GatewayUnavailable()
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="publish_unavailable",
            message_count=1,
        ),
    ]


async def test_thread_command_without_dm_reader_fails_closed_and_audits() -> None:
    existing = CrisisCase(
        case_id=CASE_ID,
        user_id=USER,
        subject_id=SUBJECT,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        opened_at=NOW,
        thread_ref=THREAD_REF,
    )
    store = FakeCrisisCaseStore(active_case=existing)
    gateway = FakeCrisisThreadGateway()
    protocol = CrisisEscalationProtocol(case_store=store, thread_gateway=gateway)

    result = await protocol.handle_thread_text_command(
        CrisisThreadCommandRequest(
            thread_ref=THREAD_REF,
            requester_user_id=UserId("teacher-1"),
            body="@bot ampliar-historial-dm",
            requested_at=NOW,
        ),
    )

    assert result == GatewayUnavailable()
    assert store.audits == [
        CrisisTranscriptAccessAudit(
            case_id=CASE_ID,
            requester_user_id=UserId("teacher-1"),
            requested_at=NOW,
            outcome="dm_history_reader_unavailable",
            message_count=0,
        ),
    ]


def _package() -> CrisisPackage:
    return CrisisPackage(
        subject_id=SUBJECT,
        user_id=USER,
        crisis_level=CrisisLevel.SELF_HARM_EXPLICIT,
        origin_visibility=OriginVisibility.DM,
        occurred_at=NOW,
        trigger_message="No puedo seguir",
        bot_response="Estoy acá. Buscá ayuda de una persona de confianza.",
        session_transcript="student: No puedo seguir\nbot: Estoy acá.",
    )
