"""Deterministic extraction of code from the current student message."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from pathlib import PurePosixPath

from discord_bot.domain.models import (
    InputExtractionRejected,
    InputExtractionRejectionReason,
    ValidatedCode,
)
from discord_bot.domain.ports.input_extractor import (
    InputExtractionCompleted,
    InputExtractionResult,
    StudentCodeAttachment,
)

_FENCED_CODE = re.compile(
    r"(?P<fence>`{3,})[^\r\n]*\r?\n(?P<code>.*?)(?:\r?\n)?(?P=fence)",
    re.DOTALL,
)
_CODE_REVIEW_REQUEST = re.compile(
    r"\b(?:revis\w*|mir\w*|analiz\w*|debug\w*|depur\w*)\b.*(?:\b(?:c[oó]digo|"
    r"esto|captura|screenshot|imagen|"
    r"foto|mensaje anterior|arriba|link|enlace|url)\b|https?://)|"
    r"\bayud\w*\b.*\bc[oó]digo\b|"
    r"\b(?:por qu[eé] falla|no compila|error en (?:mi|el) c[oó]digo)\b",
    re.IGNORECASE | re.DOTALL,
)
_INDIRECT_CODE_SOURCE = re.compile(
    r"\b(?:c[oó]digo|programa|error|compila|falla)\b.{0,160}"
    r"(?:https?://|\b(?:mensaje anterior|link|enlace|url|captura|screenshot|imagen|foto)\b)|"
    r"(?:https?://|\b(?:mensaje anterior|link|enlace|url|captura|screenshot|imagen|foto)\b)"
    r".{0,160}\b(?:c[oó]digo|programa|error|compila|falla)\b",
    re.IGNORECASE | re.DOTALL,
)
_CODE_PLACEHOLDER = "[código validado del mensaje actual]"
MAX_CODE_BYTES = 64 * 1024
SUPPORTED_CODE_EXTENSIONS = frozenset(
    {
        ".c",
        ".cpp",
        ".cs",
        ".css",
        ".go",
        ".h",
        ".html",
        ".java",
        ".js",
        ".json",
        ".md",
        ".py",
        ".rs",
        ".sh",
        ".sql",
        ".toml",
        ".ts",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }
)

_REJECTION_BODIES = {
    InputExtractionRejectionReason.UNSUPPORTED_TYPE: (
        "Solo puedo revisar bloques de código o archivos de texto/código compatibles. "
        "Pegá el código en un bloque delimitado por tres acentos graves."
    ),
    InputExtractionRejectionReason.TOO_LARGE: (
        "El código supera el máximo de 64 KiB. Enviá únicamente el fragmento relevante."
    ),
    InputExtractionRejectionReason.UNREADABLE: (
        "No pude leer el archivo como texto UTF-8. Pegá el código en un bloque "
        "delimitado por tres acentos graves."
    ),
    InputExtractionRejectionReason.EMPTY: (
        "No encontré código legible en el bloque o archivo. Enviá el fragmento que querés revisar."
    ),
    InputExtractionRejectionReason.MALFORMED_FENCE: (
        "El bloque de código no está cerrado. Cerralo con tres acentos graves y volvé a enviarlo."
    ),
    InputExtractionRejectionReason.MISSING_CODE: (
        "No encontré código en este mensaje. Pegá el fragmento en un bloque delimitado "
        "por tres acentos graves o adjuntá un archivo de texto/código compatible."
    ),
}


class CurrentMessageInputExtractor:
    """Extract fenced code and supported textual attachments."""

    async def extract(
        self,
        *,
        message: str,
        attachments: Sequence[StudentCodeAttachment] = (),
    ) -> InputExtractionResult:
        blocks = [match.group("code").strip() for match in _FENCED_CODE.finditer(message)]
        sanitized = _FENCED_CODE.sub(_CODE_PLACEHOLDER, message).strip()

        if "```" in sanitized:
            return _rejected(
                InputExtractionRejectionReason.MALFORMED_FENCE,
                message=_sanitize_unclosed_fence(sanitized),
            )
        if any(not block for block in blocks):
            return _rejected(InputExtractionRejectionReason.EMPTY, message=sanitized)

        fenced_bytes = sum(len(block.encode("utf-8")) for block in blocks)
        if fenced_bytes > MAX_CODE_BYTES:
            return _rejected(InputExtractionRejectionReason.TOO_LARGE, message=sanitized)

        declared_total = fenced_bytes
        for attachment in attachments:
            if PurePosixPath(attachment.filename.lower()).suffix not in SUPPORTED_CODE_EXTENSIONS:
                return _rejected(
                    InputExtractionRejectionReason.UNSUPPORTED_TYPE,
                    message=sanitized,
                )
            if attachment.size < 0:
                return _rejected(InputExtractionRejectionReason.UNREADABLE, message=sanitized)
            declared_total += attachment.size
            if declared_total > MAX_CODE_BYTES:
                return _rejected(InputExtractionRejectionReason.TOO_LARGE, message=sanitized)

        actual_total = fenced_bytes
        for attachment in attachments:
            try:
                data = await attachment.read()
                actual_total += len(data)
                if actual_total > MAX_CODE_BYTES:
                    return _rejected(
                        InputExtractionRejectionReason.TOO_LARGE,
                        message=sanitized,
                    )
                decoded = data.decode("utf-8")
            except Exception:
                return _rejected(InputExtractionRejectionReason.UNREADABLE, message=sanitized)
            decoded = decoded.replace("\r\n", "\n").replace("\r", "\n").strip()
            if not decoded:
                return _rejected(InputExtractionRejectionReason.EMPTY, message=sanitized)
            if _contains_binary_controls(decoded):
                return _rejected(InputExtractionRejectionReason.UNREADABLE, message=sanitized)
            blocks.append(decoded)
            sanitized = f"{sanitized}\n{_CODE_PLACEHOLDER}".strip()
        if not blocks:
            if _CODE_REVIEW_REQUEST.search(message) or _INDIRECT_CODE_SOURCE.search(message):
                return _rejected(
                    InputExtractionRejectionReason.MISSING_CODE,
                    message=message,
                )
            return InputExtractionCompleted(message=message, validated_code=None)
        return InputExtractionCompleted(
            message=sanitized,
            validated_code=ValidatedCode(text="\n\n".join(blocks)),
        )


def _rejected(
    reason: InputExtractionRejectionReason,
    *,
    message: str,
) -> InputExtractionRejected:
    return InputExtractionRejected(
        message=message,
        reason=reason,
        body=_REJECTION_BODIES[reason],
    )


def _sanitize_unclosed_fence(message: str) -> str:
    fence_start = message.find("```")
    if fence_start < 0:
        return message
    prefix = message[:fence_start].rstrip()
    return f"{prefix}\n{_CODE_PLACEHOLDER}".strip()


def _contains_binary_controls(text: str) -> bool:
    return any(
        unicodedata.category(character) == "Cc" and character not in "\n\r\t" for character in text
    )
