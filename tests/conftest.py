"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from tests.fakes.config_store import FakeConfigStore
from tests.fakes.memory_store import FakeMemoryStore


@pytest.fixture
def memory_store() -> FakeMemoryStore:
    """Fresh in-memory MemoryStore for each test."""
    return FakeMemoryStore()


@pytest.fixture
def config_store() -> FakeConfigStore:
    """Fresh in-memory ConfigStore for each test."""
    return FakeConfigStore()
