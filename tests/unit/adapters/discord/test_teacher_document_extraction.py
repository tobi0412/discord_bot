"""Unit tests for teacher document extraction."""

from __future__ import annotations

import pytest

from discord_bot.adapters.discord.teacher_document_extraction import (
    MAX_DOCUMENT_BYTES,
    TeacherDocumentExtracted,
    TeacherDocumentRejected,
    extract_from_attachment,
    extract_teacher_document,
)


class _FakeAttachment:
    def __init__(
        self,
        *,
        filename: str,
        size: int,
        data: bytes | None = None,
        read_error: BaseException | None = None,
    ) -> None:
        self.filename = filename
        self.size = size
        self._data = data
        self._read_error = read_error
        self.read_calls = 0

    async def read(self) -> bytes:
        self.read_calls += 1
        if self._read_error is not None:
            raise self._read_error
        assert self._data is not None
        return self._data


def test_markdown_document_is_normalized_with_source_label() -> None:
    result = extract_teacher_document(
        filename="apunte-limites.md",
        size=64,
        data=b"# Limites\r\n\r\nDefinicion epsilon-delta.\r\n",
    )

    assert isinstance(result, TeacherDocumentExtracted)
    assert result.text == "# Limites\n\nDefinicion epsilon-delta."
    assert result.source_label == "apunte-limites.md"


def test_unsupported_binary_type_is_rejected_without_reading() -> None:
    result = extract_teacher_document(filename="programa.pdf", size=64, data=None)

    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "unsupported_type"


def test_oversized_document_is_rejected() -> None:
    result = extract_teacher_document(
        filename="apunte.txt",
        size=MAX_DOCUMENT_BYTES + 1,
        data=None,
    )

    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "too_large"


def test_non_utf8_content_is_rejected_as_unreadable() -> None:
    result = extract_teacher_document(
        filename="apunte.txt",
        size=4,
        data=b"\xff\xfe\x00\x01",
    )

    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "unreadable"


def test_empty_document_is_rejected() -> None:
    result = extract_teacher_document(filename="apunte.txt", size=3, data=b"  \n")

    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "empty"


@pytest.mark.asyncio
async def test_extract_from_attachment_maps_any_read_failure_to_unreadable() -> None:
    """Unified guard: any Exception from read() becomes unreadable (not only HTTP)."""
    attachment = _FakeAttachment(
        filename="apunte.txt",
        size=12,
        read_error=RuntimeError("connection reset"),
    )

    result = await extract_from_attachment(attachment)

    assert attachment.read_calls == 1
    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "unreadable"


@pytest.mark.asyncio
async def test_extract_from_attachment_skips_read_for_unsupported_type() -> None:
    attachment = _FakeAttachment(filename="programa.pdf", size=64, data=b"x")

    result = await extract_from_attachment(attachment)

    assert attachment.read_calls == 0
    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "unsupported_type"
