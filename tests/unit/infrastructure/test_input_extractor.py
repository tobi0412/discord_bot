"""Behavior tests for current-message student code extraction."""

from discord_bot.domain.models import (
    InputExtractionRejected,
    InputExtractionRejectionReason,
    ValidatedCode,
)
from discord_bot.domain.ports.input_extractor import (
    InputExtractionCompleted,
    StudentCodeAttachment,
)
from discord_bot.infrastructure.input_extractor import (
    MAX_CODE_BYTES,
    CurrentMessageInputExtractor,
)


async def test_fenced_code_is_extracted_and_removed_from_routing_text() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(
        message="¿Por qué falla?\n```python\nprint('hola')\n```",
    )

    assert result == InputExtractionCompleted(
        message="¿Por qué falla?\n[código validado del mensaje actual]",
        validated_code=ValidatedCode(text="print('hola')"),
    )


async def test_unsupported_attachment_is_rejected_without_downloading_it() -> None:
    extractor = CurrentMessageInputExtractor()
    downloaded = False

    async def read() -> bytes:
        nonlocal downloaded
        downloaded = True
        return b"binary"

    result = await extractor.extract(
        message="¿Podés revisar esta captura?",
        attachments=(StudentCodeAttachment(filename="screen.png", size=6, read=read),),
    )

    assert result == InputExtractionRejected(
        message="¿Podés revisar esta captura?",
        reason=InputExtractionRejectionReason.UNSUPPORTED_TYPE,
        body=(
            "Solo puedo revisar bloques de código o archivos de texto/código "
            "compatibles. Pegá el código en un bloque delimitado por tres acentos graves."
        ),
    )
    assert downloaded is False


async def test_declared_oversized_attachment_is_rejected_without_downloading_it() -> None:
    extractor = CurrentMessageInputExtractor()
    downloaded = False

    async def read() -> bytes:
        nonlocal downloaded
        downloaded = True
        return b"x"

    result = await extractor.extract(
        message="¿Podés revisar esto?",
        attachments=(
            StudentCodeAttachment(filename="huge.py", size=MAX_CODE_BYTES + 1, read=read),
        ),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.TOO_LARGE
    assert downloaded is False


async def test_unreadable_attachment_is_rejected_deterministically() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        raise OSError("provider detail must not leak")

    result = await extractor.extract(
        message="¿Podés revisar esto?",
        attachments=(StudentCodeAttachment(filename="broken.py", size=20, read=read),),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.UNREADABLE
    assert "provider detail" not in result.body


async def test_empty_fenced_code_is_rejected_deterministically() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="¿Qué pasa acá?\n```python\n  \n```")

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.EMPTY


async def test_all_valid_blocks_and_attachments_share_one_bounded_code_context() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"SELECT 1;\n"

    result = await extractor.extract(
        message="Primero:\n```python\nx = 1\n```\nLuego:\n```js\ny = 2;\n```",
        attachments=(StudentCodeAttachment(filename="query.sql", size=10, read=read),),
    )

    assert isinstance(result, InputExtractionCompleted)
    assert result.validated_code == ValidatedCode(text="x = 1\n\ny = 2;\n\nSELECT 1;")
    assert "x = 1" not in result.message
    assert result.message.count("[código validado del mensaje actual]") == 3


async def test_actual_attachment_size_cannot_bypass_the_declared_size_guard() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"x" * (MAX_CODE_BYTES + 1)

    result = await extractor.extract(
        message="Revisá esto",
        attachments=(StudentCodeAttachment(filename="lied.py", size=1, read=read),),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.TOO_LARGE


async def test_non_utf8_attachment_is_rejected_as_unreadable() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"\xff\xfe\x00"

    result = await extractor.extract(
        message="Revisá esto",
        attachments=(StudentCodeAttachment(filename="legacy.c", size=3, read=read),),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.UNREADABLE


async def test_unclosed_fence_is_rejected_instead_of_treated_as_plain_text() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="Revisá esto:\n```python\nprint('hola')")

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.MALFORMED_FENCE
    assert result.message == "Revisá esto:\n[código validado del mensaje actual]"
    assert "print" not in result.message


async def test_explicit_code_review_request_without_code_is_rejected() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="Revisá mi código del mensaje anterior")

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.MISSING_CODE


async def test_ordinary_theory_link_is_not_misclassified_as_missing_code() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="¿Qué explica https://example.edu/limites?")

    assert result == InputExtractionCompleted(
        message="¿Qué explica https://example.edu/limites?",
        validated_code=None,
    )


async def test_code_link_is_rejected_as_an_indirect_source() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="El código está en https://example.com/x")

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.MISSING_CODE


async def test_multiline_indirect_code_reference_is_rejected() -> None:
    extractor = CurrentMessageInputExtractor()

    result = await extractor.extract(message="¿Podés revisar\nla captura donde aparece el error?")

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.MISSING_CODE


async def test_utf8_control_bytes_are_rejected_as_binary_content() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"print('ok')\x00\x01"

    result = await extractor.extract(
        message="Revisá el archivo",
        attachments=(StudentCodeAttachment(filename="binary.py", size=13, read=read),),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.UNREADABLE


async def test_utf8_c1_control_character_is_rejected_as_binary_content() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"ok\xc2\x80"

    result = await extractor.extract(
        message="Revisá el archivo",
        attachments=(StudentCodeAttachment(filename="binary.py", size=4, read=read),),
    )

    assert isinstance(result, InputExtractionRejected)
    assert result.reason is InputExtractionRejectionReason.UNREADABLE


async def test_utf8_source_attachment_is_extracted_as_current_message_code() -> None:
    extractor = CurrentMessageInputExtractor()

    async def read() -> bytes:
        return b"def answer():\n    return 42\n"

    result = await extractor.extract(
        message="¿Me orientás con este archivo?",
        attachments=(StudentCodeAttachment(filename="exercise.py", size=28, read=read),),
    )

    assert result == InputExtractionCompleted(
        message="¿Me orientás con este archivo?\n[código validado del mensaje actual]",
        validated_code=ValidatedCode(text="def answer():\n    return 42"),
    )
