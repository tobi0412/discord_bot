"""Shared pytest fixtures."""

from __future__ import annotations

import pytest

from tests.fakes.config_store import FakeConfigStore


@pytest.fixture
def config_store() -> FakeConfigStore:
    """Fresh in-memory ConfigStore for each test."""
    return FakeConfigStore()
