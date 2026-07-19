"""Pure A6 source-fragment validation tests."""

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.config_update_extraction import (
    ConfigUpdateExtractionCandidate,
    validate_config_update_candidates,
)


def test_config_update_candidates_require_verbatim_source_fragments() -> None:
    candidates = (
        ConfigUpdateExtractionCandidate(
            field=ConfigStoreField.DATES,
            value="Primer parcial: 20/08.",
            source_fragment="El parcial pasa al 20/08",
        ),
        ConfigUpdateExtractionCandidate(
            field=ConfigStoreField.MODALITY,
            value="Virtual.",
            source_fragment="fragmento inventado",
        ),
    )

    validated = validate_config_update_candidates(
        candidates=candidates,
        source_text="El parcial pasa al 20/08. La cursada será presencial.",
    )

    assert validated == (candidates[0],)


def test_config_update_candidates_keep_only_first_proposal_per_field() -> None:
    first = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.RULES,
        value="Se aprueba con 6.",
        source_fragment="Se aprueba con 6",
    )
    duplicate = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.RULES,
        value="Se aprueba con 7.",
        source_fragment="también aparece 7",
    )

    validated = validate_config_update_candidates(
        candidates=(first, duplicate),
        source_text="Se aprueba con 6; también aparece 7.",
    )

    assert validated == (first,)
