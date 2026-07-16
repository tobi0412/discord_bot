"""Shared pytest fixtures."""

from __future__ import annotations

import os

import pytest

from tests.fakes.config_store import FakeConfigStore

# Unit/integration tests never emit LangSmith traffic, even if a developer's shell
# has tracing enabled. Privacy flags match the production posture as well.
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGSMITH_HIDE_INPUTS"] = "true"
os.environ["LANGSMITH_HIDE_OUTPUTS"] = "true"


@pytest.fixture
def config_store() -> FakeConfigStore:
    """Fresh in-memory ConfigStore for each test."""
    return FakeConfigStore()
