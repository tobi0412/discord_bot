"""Unit tests for teacher document extraction."""

from __future__ import annotations

from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter

from discord_bot.adapters.discord.teacher_document_extraction import (
    MAX_DOCUMENT_BYTES,
    TeacherDocumentExtracted,
    TeacherDocumentRejected,
    TeacherResolvedInput,
    extract_from_attachment,
    extract_teacher_document,
    merge_teacher_text_sources,
    resolve_teacher_text_and_attachment,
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


def _docx_bytes(text: str) -> bytes:
    document = Document()
    document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _blank_pdf_bytes() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def _pdf_with_text(text: str) -> bytes:
    """Minimal PDF-1.4 with a Helvetica text operators stream."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 50 50 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        (
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] "
            b"/Contents 4 0 R /Resources<< /Font<< /F1 5 0 R >> >> >>endobj\n"
        ),
        (
            f"4 0 obj<< /Length {len(stream)} >>stream\n".encode()
            + stream
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(output))
        output.extend(obj)
    xref_pos = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        (f"trailer<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n").encode()
    )
    return bytes(output)


def test_markdown_document_is_normalized_with_source_label() -> None:
    result = extract_teacher_document(
        filename="apunte-limites.md",
        size=64,
        data=b"# Limites\r\n\r\nDefinicion epsilon-delta.\r\n",
    )

    assert isinstance(result, TeacherDocumentExtracted)
    assert result.text == "# Limites\n\nDefinicion epsilon-delta."
    assert result.source_label == "apunte-limites.md"


def test_pdf_with_text_layer_is_extracted() -> None:
    data = _pdf_with_text("Primer parcial: 20/08/2026")
    result = extract_teacher_document(
        filename="cronograma.pdf",
        size=len(data),
        data=data,
    )

    assert isinstance(result, TeacherDocumentExtracted)
    assert "Primer parcial: 20/08/2026" in result.text
    assert result.source_label == "cronograma.pdf"


def test_pdf_without_text_layer_is_rejected() -> None:
    data = _blank_pdf_bytes()
    result = extract_teacher_document(
        filename="escaneo.pdf",
        size=len(data),
        data=data,
    )

    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "no_pdf_text_layer"


def test_docx_document_is_extracted() -> None:
    data = _docx_bytes("Modalidad: virtual sincrónica.")
    result = extract_teacher_document(
        filename="reglas.docx",
        size=len(data),
        data=data,
    )

    assert isinstance(result, TeacherDocumentExtracted)
    assert result.text == "Modalidad: virtual sincrónica."
    assert result.source_label == "reglas.docx"


def test_unsupported_pptx_is_rejected() -> None:
    result = extract_teacher_document(filename="clase.pptx", size=64, data=None)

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


def test_merge_teacher_text_sources_joins_non_empty_parts() -> None:
    assert (
        merge_teacher_text_sources(
            inline_text="Nota del docente",
            extracted_text="Fechas del PDF",
        )
        == "Nota del docente\n\nFechas del PDF"
    )


@pytest.mark.asyncio
async def test_resolve_text_and_pdf_attachment_for_actualizar_catedra() -> None:
    data = _pdf_with_text("Parcial: 20/08/2026")
    attachment = _FakeAttachment(
        filename="fechas.pdf",
        size=len(data),
        data=data,
    )

    resolved = await resolve_teacher_text_and_attachment(
        inline_text="Actualizar fechas oficiales",
        attachment=attachment,
    )

    assert isinstance(resolved, TeacherResolvedInput)
    assert resolved.text.startswith("Actualizar fechas oficiales\n\n")
    assert "Parcial: 20/08/2026" in resolved.text
    assert resolved.source_label == "fechas.pdf"


@pytest.mark.asyncio
async def test_resolve_attachment_only_is_enough() -> None:
    data = _docx_bytes("Regla: asistencia 75%.")
    attachment = _FakeAttachment(filename="reglas.docx", size=len(data), data=data)

    resolved = await resolve_teacher_text_and_attachment(
        inline_text=None,
        attachment=attachment,
    )

    assert isinstance(resolved, TeacherResolvedInput)
    assert resolved.text == "Regla: asistencia 75%."


@pytest.mark.asyncio
async def test_resolve_missing_both_sources_returns_none() -> None:
    assert await resolve_teacher_text_and_attachment(inline_text="  ", attachment=None) is None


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
    attachment = _FakeAttachment(filename="clase.pptx", size=64, data=b"x")

    result = await extract_from_attachment(attachment)

    assert attachment.read_calls == 0
    assert isinstance(result, TeacherDocumentRejected)
    assert result.reason == "unsupported_type"
