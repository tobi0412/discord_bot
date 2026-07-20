"""Executed tools owned by A2."""

from __future__ import annotations

from typing import Any, cast

from langchain.tools import ToolRuntime, tool
from pydantic import BaseModel, ConfigDict

from discord_bot.domain.kb import KbMaterial, VectorSearchCompleted
from discord_bot.domain.ports.embedding_client import TextEmbeddingsCreated
from discord_bot.graph.agents.a2_tutor.state import (
    DEFAULT_MAX_CHARS_PER_MATERIAL,
    A2Context,
    _SearchCompleted,
    _SearchOutcome,
    _SearchUnavailable,
)

SEARCH_LIMIT = 5


class SearchKbArguments(BaseModel):
    """One model-formulated semantic KB query."""

    model_config = ConfigDict(strict=True)

    query: str


@tool(response_format="content_and_artifact")
async def search_kb(
    query: str,
    runtime: ToolRuntime[Any, Any],
) -> tuple[str, _SearchOutcome]:
    """Search the current subject's pedagogical KB using one semantic query."""
    context = cast(A2Context, runtime.context)
    if not query.strip() or context.vector_store is None or context.embedding_client is None:
        return ("retrieval unavailable", _SearchUnavailable())
    try:
        embedding_result = await context.embedding_client.embed_texts(
            texts=(query.strip(),),
            logical_caller="a2.kb_query_embedding",
        )
        if (
            not isinstance(embedding_result, TextEmbeddingsCreated)
            or len(embedding_result.embeddings) != 1
        ):
            return ("retrieval unavailable", _SearchUnavailable())

        search_result = await context.vector_store.search(
            subject_id=context.subject_id,
            embedding=embedding_result.embeddings[0],
            limit=SEARCH_LIMIT,
        )
        if not isinstance(search_result, VectorSearchCompleted):
            return ("retrieval unavailable", _SearchUnavailable())
        if not search_result.hits:
            return ("no materials found", _SearchCompleted(materials=()))

        materials = await context.kb_store.list_materials(subject_id=context.subject_id)
    except Exception:
        return ("retrieval unavailable", _SearchUnavailable())

    canonical = {
        (material.material_id, material.source_version): material for material in materials
    }
    selected: list[KbMaterial] = []
    seen: set[tuple[object, object]] = set()
    for hit in search_result.hits:
        if hit.subject_id != context.subject_id:
            continue
        key = (hit.material_id, hit.source_version)
        if key in seen:
            continue
        material = canonical.get(key)
        if material is None:
            continue
        selected.append(material)
        seen.add(key)
        if len(selected) >= SEARCH_LIMIT:
            break
    content = _format_new_hits(
        selected,
        max_chars_per_material=context.max_chars_per_material,
    )
    return (content, _SearchCompleted(materials=tuple(selected)))


def _format_new_hits(
    materials: list[KbMaterial],
    *,
    max_chars_per_material: int = DEFAULT_MAX_CHARS_PER_MATERIAL,
) -> str:
    if not materials:
        return "no materials found"
    sections: list[str] = []
    for material in materials:
        label = material.source_label or f"material {material.material_id}"
        excerpt = material.content_text[:max_chars_per_material]
        sections.append(f"({label})\n{excerpt}")
    return f"retrieved {len(materials)} materials:\n\n" + "\n\n".join(sections)
