"""In-memory port fakes for unit and behavior tests."""

from tests.fakes.discord_membership import FakeDiscordMembershipReader
from tests.fakes.dm_disambiguation_store import FakeDmDisambiguationStore
from tests.fakes.dm_subject_binding import FakeDmSubjectBinding
from tests.fakes.llm_client import FakeLLMClient
from tests.fakes.safety_classifier import FakeSafetyClassifier
from tests.fakes.student_memory_admin import FakeStudentMemoryAdmin
from tests.fakes.subject_registry import make_subject_registration, make_subject_registry

__all__ = [
    "FakeDiscordMembershipReader",
    "FakeDmDisambiguationStore",
    "FakeDmSubjectBinding",
    "FakeLLMClient",
    "FakeSafetyClassifier",
    "FakeStudentMemoryAdmin",
    "make_subject_registration",
    "make_subject_registry",
]
