"""Test helpers for building SlashCommandIngress with fakes."""

from __future__ import annotations

from typing import cast

from discord_bot.adapters.discord.slash_command_ingress import SlashCommandIngress
from discord_bot.adapters.discord.subject_switch_command_gateway import SubjectSwitchCommandGateway
from discord_bot.adapters.discord.teacher_command_gateway import TeacherCommandGateway
from discord_bot.domain.ports.crisis_escalation import CrisisEscalation
from discord_bot.domain.ports.feedback_intake import FeedbackIntake
from discord_bot.domain.ports.follow_up_store import FollowUpStore
from discord_bot.domain.ports.safety_classifier import SafetyClassifier
from discord_bot.domain.ports.student_memory_admin import StudentMemoryAdmin
from discord_bot.domain.ports.subject_registry import SubjectRegistry
from discord_bot.infrastructure.in_memory_subject_registry import InMemorySubjectRegistry
from tests.fakes.crisis_escalation import FakeCrisisEscalation
from tests.fakes.follow_up import FakeFollowUpStore
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.fakes.student_memory_admin import FakeStudentMemoryAdmin


def make_slash_command_ingress(
    *,
    subject_registry: SubjectRegistry | None = None,
    follow_up_store: FollowUpStore | None = None,
    safety_classifier: SafetyClassifier | None = None,
    crisis_escalation: CrisisEscalation | None = None,
    feedback_intake: FeedbackIntake | None = None,
    memory_admin: StudentMemoryAdmin | None = None,
    teacher_gateway: TeacherCommandGateway | None = None,
    subject_switch_gateway: SubjectSwitchCommandGateway | None = None,
) -> SlashCommandIngress:
    """Build ingress with fakes for any omitted collaborator."""
    return SlashCommandIngress(
        subject_registry=subject_registry or InMemorySubjectRegistry(),
        follow_up_store=follow_up_store or FakeFollowUpStore(),
        safety_classifier=safety_classifier or FakeSafetyClassifier(),
        crisis_escalation=crisis_escalation or FakeCrisisEscalation(),
        feedback_intake=feedback_intake or cast(FeedbackIntake, object()),
        memory_admin=memory_admin or FakeStudentMemoryAdmin(),
        teacher_gateway=teacher_gateway or cast(TeacherCommandGateway, object()),
        subject_switch_gateway=subject_switch_gateway
        or cast(SubjectSwitchCommandGateway, object()),
    )
