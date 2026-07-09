"""In-memory LtmStore fake for tests."""

from __future__ import annotations

from discord_bot.domain.models import LtmFact, SubjectId, UserId


class FakeLtmStore:
    """Fact storage keyed by (user_id, subject_id), newest last."""

    def __init__(self) -> None:
        self.facts: list[LtmFact] = []

    async def record_fact(self, fact: LtmFact) -> None:
        self.facts.append(fact)

    async def latest_topic(
        self,
        *,
        user_id: UserId,
        subject_id: SubjectId,
    ) -> LtmFact | None:
        matches = [
            fact for fact in self.facts if fact.user_id == user_id and fact.subject_id == subject_id
        ]
        if not matches:
            return None
        return max(matches, key=lambda fact: fact.session_closed_at)

    async def clear_facts(self, *, user_id: UserId, subject_id: SubjectId) -> None:
        self.facts = [
            fact
            for fact in self.facts
            if not (fact.user_id == user_id and fact.subject_id == subject_id)
        ]
