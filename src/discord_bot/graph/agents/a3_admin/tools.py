"""Executed tools and argument schemas for A3."""

from __future__ import annotations

from typing import Annotated

from langchain_core.tools import InjectedToolArg, tool
from langgraph.prebuilt import ToolRuntime
from pydantic import BaseModel

from discord_bot.domain.config_update import (
    AdminDeferReason,
    ConfigStoreField,
)
from discord_bot.graph.agents.a3_admin.state import (
    A3Context,
    A3State,
    ConfigFieldLookup,
)


class GetConfigFieldArguments(BaseModel):
    """Arguments for one bounded Config Store read."""

    field: ConfigStoreField


class DeferAdminArguments(BaseModel):
    """Explicit A3 abstention or handoff."""

    reason: AdminDeferReason


@tool(response_format="content_and_artifact")
async def get_config_field(
    field: ConfigStoreField,
    runtime: Annotated[ToolRuntime[A3Context, A3State], InjectedToolArg],
) -> tuple[str, ConfigFieldLookup]:
    """Read one published administrative field from Config Store."""
    context = runtime.context
    result = await context.config_store.get_field(
        subject_id=context.subject_id,
        field=field,
    )
    published = result.published()
    if published is not None:
        _value, source_version = published
        content = f"{field.value} is available from source version {source_version}."
    else:
        content = f"{field.value} is not published."
    return content, ConfigFieldLookup(field=field, result=result)


@tool(response_format="content_and_artifact")
def defer_admin(reason: AdminDeferReason) -> tuple[str, AdminDeferReason]:
    """Abstain or hand off without answering administratively."""
    return f"Administrative handling deferred: {reason.value}.", reason


A3_TOOLS = (get_config_field, defer_admin)
