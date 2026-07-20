"""Teacher document extraction — attachments into normalized teacher_ingest text.

Extraction output is never store truth: it feeds `teacher_ingest_request`
normalization only. KB and Config writes stay behind A6 and teacher
confirmation.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from typing import Protocol

from docx import Document
from pypdf import PdfReader

MAX_DOCUMENT_BYTES = 5_000_000
SUPPORTED_EXTENSIONS = frozenset({".txt", ".md", ".pdf", ".docx"})
_PLAIN_TEXT_EXTENSIONS = frozenset({".txt", ".md"})

UNSUPPORTED_TYPE_BODY = (
    "Solo puedo extraer .txt, .md, .pdf o .docx por ahora. "
    "Convertí el documento o pegá el contenido en el mensaje."
)
TOO_LARGE_BODY = (
    "El documento supera el tamaño máximo soportado (5 MB). "
    "Dividilo o pegá la parte relevante en el mensaje."
)
UNREADABLE_BODY = (
    "No pude leer el documento como texto (¿está dañado o en otra codificación?). "
    "Guardalo como UTF-8 / PDF con texto / DOCX y volvé a intentarlo."
)
EMPTY_BODY = "El documento está vacío; no hay contenido para incorporar."
NO_PDF_TEXT_LAYER_BODY = (
    "No encontré texto en el PDF (puede ser un escaneo sin capa de texto). "
    "Usá un PDF con texto seleccionable, un .docx, o pegá el contenido en el mensaje."
)


class ReadableAttachment(Protocol):
    """Minimal attachment shape for teacher document download + extraction."""

    filename: str
    size: int

    async def read(self) -> bytes:
        """Download the attachment bytes."""


@dataclass(frozen=True, slots=True)
class TeacherDocumentExtracted:
    """Normalized text plus its source label, ready for teacher_ingest."""

    text: str
    source_label: str


@dataclass(frozen=True, slots=True)
class TeacherDocumentRejected:
    """Input could not be safely extracted; nothing reaches teacher_ingest."""

    reason: str
    body: str


TeacherDocumentExtractionResult = TeacherDocumentExtracted | TeacherDocumentRejected


@dataclass(frozen=True, slots=True)
class TeacherResolvedInput:
    """Inline text and/or attachment text ready for a teacher command."""

    text: str
    source_label: str | None


def is_supported_document(filename: str) -> bool:
    """Return whether the attachment type is extractable in v1."""
    return PurePosixPath(filename.lower()).suffix in SUPPORTED_EXTENSIONS


def merge_teacher_text_sources(*, inline_text: str, extracted_text: str) -> str:
    """Join optional inline text and extracted attachment text."""
    parts = [part for part in (inline_text.strip(), extracted_text.strip()) if part]
    return "\n\n".join(parts)


def extract_teacher_document(
    *,
    filename: str,
    size: int,
    data: bytes | None,
) -> TeacherDocumentExtractionResult:
    """Normalize one teacher document into text; reject anything unsafe."""
    suffix = PurePosixPath(filename.lower()).suffix
    if suffix not in SUPPORTED_EXTENSIONS:
        return TeacherDocumentRejected(reason="unsupported_type", body=UNSUPPORTED_TYPE_BODY)
    if size > MAX_DOCUMENT_BYTES:
        return TeacherDocumentRejected(reason="too_large", body=TOO_LARGE_BODY)
    if data is None:
        return TeacherDocumentRejected(reason="unreadable", body=UNREADABLE_BODY)
    if len(data) > MAX_DOCUMENT_BYTES:
        return TeacherDocumentRejected(reason="too_large", body=TOO_LARGE_BODY)

    try:
        if suffix in _PLAIN_TEXT_EXTENSIONS:
            normalized = _normalize_newlines(data.decode("utf-8"))
        elif suffix == ".pdf":
            pdf_text = _extract_pdf_text(data)
            if pdf_text is None:
                return TeacherDocumentRejected(
                    reason="no_pdf_text_layer",
                    body=NO_PDF_TEXT_LAYER_BODY,
                )
            normalized = pdf_text
        elif suffix == ".docx":
            normalized = _extract_docx_text(data)
        else:
            return TeacherDocumentRejected(reason="unsupported_type", body=UNSUPPORTED_TYPE_BODY)
    except Exception:
        return TeacherDocumentRejected(reason="unreadable", body=UNREADABLE_BODY)

    if not normalized:
        return TeacherDocumentRejected(reason="empty", body=EMPTY_BODY)
    return TeacherDocumentExtracted(text=normalized, source_label=filename)


async def extract_from_attachment(
    attachment: ReadableAttachment,
) -> TeacherDocumentExtractionResult:
    """Download (when needed) and extract one teacher attachment.

    Any failure reading bytes is treated as unreadable — fail closed so a
    download glitch never crashes the gateway or leaks a partial ingest.
    """
    if not is_supported_document(attachment.filename) or attachment.size > MAX_DOCUMENT_BYTES:
        return extract_teacher_document(
            filename=attachment.filename, size=attachment.size, data=None
        )
    try:
        data: bytes | None = await attachment.read()
    except Exception:
        data = None
    return extract_teacher_document(filename=attachment.filename, size=attachment.size, data=data)


async def resolve_teacher_text_and_attachment(
    *,
    inline_text: str | None,
    attachment: ReadableAttachment | None,
) -> TeacherResolvedInput | TeacherDocumentRejected | None:
    """Resolve slash/mention input from optional text and/or one attachment.

    Returns ``None`` when both sources are empty (caller shows missing-input reply).
    """
    message_text = (inline_text or "").strip()
    if attachment is None:
        if not message_text:
            return None
        return TeacherResolvedInput(text=message_text, source_label=None)

    extraction = await extract_from_attachment(attachment)
    if isinstance(extraction, TeacherDocumentRejected):
        return extraction

    merged = merge_teacher_text_sources(
        inline_text=message_text,
        extracted_text=extraction.text,
    )
    if not merged:
        return None
    return TeacherResolvedInput(
        text=merged,
        source_label=extraction.source_label,
    )


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _extract_pdf_text(data: bytes) -> str | None:
    """Return normalized PDF text, or ``None`` when there is no text layer."""
    reader = PdfReader(BytesIO(data))
    pages = [(page.extract_text() or "") for page in reader.pages]
    joined = _normalize_newlines("\n".join(pages))
    if not joined:
        return None
    return joined


def _extract_docx_text(data: bytes) -> str:
    document = Document(BytesIO(data))
    paragraphs = [paragraph.text for paragraph in document.paragraphs]
    return _normalize_newlines("\n".join(paragraphs))
