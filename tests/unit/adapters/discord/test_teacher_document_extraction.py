"""Unit tests for teacher document extraction."""

from __future__ import annotations

from discord_bot.adapters.discord.teacher_document_extraction import (
    MAX_DOCUMENT_BYTES,
    TeacherDocumentExtracted,
    TeacherDocumentRejected,
    extract_teacher_document,
)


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
