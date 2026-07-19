"""STM durability: StmSnapshot survives the checkpoint serde as real types (#128).

The durable ``stm`` channel is the one thing that must round-trip cleanly across a
resume, since ``fan_out``/routing call ``.value``/``isinstance`` on its
``active_specialist``. The default checkpoint serializer encodes enums + dataclasses
+ datetimes with type info, so no custom serializer registration is needed.
"""

from __future__ import annotations

from datetime import UTC, datetime

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from discord_bot.domain.models import (
    OriginVisibility,
    SubjectId,
)
from discord_bot.domain.turn import (
    ActiveSpecialist,
    StmSnapshot,
)
from discord_bot.graph.pipeline.turn_graph import build_turn_graph

_SNAP = StmSnapshot(
    subject_id=SubjectId("algebra"),
    active_intent="límites",
    last_turn_at=datetime(2026, 7, 15, 12, 0, tzinfo=UTC),
    confidence=0.8,
    active_specialist=ActiveSpecialist.TUTOR,
    origin_visibility=OriginVisibility.DM,
    active_intent_origin_visibility=OriginVisibility.PUBLIC,
)


def test_stm_snapshot_round_trips_to_real_types() -> None:
    serde = JsonPlusSerializer()
    restored = serde.loads_typed(serde.dumps_typed(_SNAP))
    assert restored == _SNAP
    assert isinstance(restored, StmSnapshot)
    assert restored.active_specialist is ActiveSpecialist.TUTOR
    assert restored.origin_visibility is OriginVisibility.DM
    assert restored.active_intent_origin_visibility is OriginVisibility.PUBLIC
    assert isinstance(restored.last_turn_at, datetime)


def test_turn_graph_compiles_with_the_store_free_context() -> None:
    # Guards the Context field order (turn_started_at is non-default) and node wiring.
    assert build_turn_graph(InMemorySaver()) is not None
