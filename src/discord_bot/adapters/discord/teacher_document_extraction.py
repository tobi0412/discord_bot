"""Teacher document extraction — attachments into normalized teacher_ingest text.

Extraction output is never store truth: it feeds `teacher_ingest_request`
normalization only. KB and Config writes stay behind A6 and teacher
confirmation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Protocol

MAX_DOCUMENT_BYTES = 200_000
SUPPORTED_EXTENSIONS = frozenset({".txt", ".md"})

UNSUPPORTED_TYPE_BODY = (
    "Solo puedo extraer documentos de texto plano (.txt o .md) por ahora. "
    "Convertí el documento o pegá el contenido en el mensaje."
)
TOO_LARGE_BODY = (
    "El documento supera el tamaño máximo soportado (200 KB). "
    "Dividilo o pegá la parte relevante en el mensaje."
)
UNREADABLE_BODY = (
    "No pude leer el documento como texto (¿está dañado o en otra codificación?). "
    "Guardalo como UTF-8 y volvé a intentarlo."
)
EMPTY_BODY = "El documento está vacío; no hay contenido para incorporar."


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


def is_supported_document(filename: str) -> bool:
    """Return whether the attachment type is extractable in v1."""
    return PurePosixPath(filename.lower()).suffix in SUPPORTED_EXTENSIONS


def extract_teacher_document(
    *,
    filename: str,
    size: int,
    data: bytes | None,
) -> TeacherDocumentExtractionResult:
    """Normalize one teacher document into text; reject anything unsafe."""
    if not is_supported_document(filename):
        return TeacherDocumentRejected(reason="unsupported_type", body=UNSUPPORTED_TYPE_BODY)
    if size > MAX_DOCUMENT_BYTES:
        return TeacherDocumentRejected(reason="too_large", body=TOO_LARGE_BODY)
    if data is None:
        return TeacherDocumentRejected(reason="unreadable", body=UNREADABLE_BODY)
    if len(data) > MAX_DOCUMENT_BYTES:
        return TeacherDocumentRejected(reason="too_large", body=TOO_LARGE_BODY)
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        return TeacherDocumentRejected(reason="unreadable", body=UNREADABLE_BODY)

    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n").strip()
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
