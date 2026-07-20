"""Pure A6 source-fragment validation tests."""

from discord_bot.domain.config_update import ConfigStoreField
from discord_bot.domain.config_update_extraction import (
    ConfigUpdateExtractionCandidate,
    validate_config_update_candidates,
)

_CRONO_SOURCE = (
    "1 5-Ago Introducción. Oferta y Demanda de Mercado. Elasticidades 1,2,3 X\n"
    "2 12-Ago Producción. Costos de Producción 4 X\n"
    "9 30-set Parcial 1\n"
    "15 11-Nov Parcial 2\n"
    "17 25-Nov Recuperatorio"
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


def test_config_update_candidates_recover_ellipsis_source_fragments() -> None:
    """LLM cronograma extracts often abbreviate long spans with '...'."""
    abbreviated = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.DATES,
        value="5 de agosto a 25 de noviembre",
        source_fragment=(
            "1 5-Ago Introducción. Oferta y Demanda de Mercado. Elasticidades 1,2,3 X"
            "\n...\n"
            "17 25-Nov Recuperatorio"
        ),
    )

    validated = validate_config_update_candidates(
        candidates=(abbreviated,),
        source_text=_CRONO_SOURCE,
    )

    assert len(validated) == 1
    assert validated[0].field is ConfigStoreField.DATES
    assert validated[0].source_fragment == _CRONO_SOURCE
    assert "..." not in validated[0].source_fragment


def test_config_update_candidates_reject_ellipsis_when_anchors_missing() -> None:
    candidate = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.DATES,
        value="fechas",
        source_fragment="1 5-Ago Introducción\n...\nfecha inventada",
    )

    validated = validate_config_update_candidates(
        candidates=(candidate,),
        source_text=_CRONO_SOURCE,
    )

    assert validated == ()


def test_config_update_candidates_recover_stitched_cronograma_lines() -> None:
    """Model often joins evaluable rows and drops the weeks in between."""
    source = (
        "9 30-set Parcial 1\n"
        "10 7-Oct La Información Contable 7 X\n"
        "15 11-Nov Parcial 2\n"
        "16 18-Nov Consultas\n"
        "17 25-Nov Recuperatorio"
    )
    stitched = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.DATES,
        value="Parciales y recuperatorio",
        source_fragment=("9 30-set Parcial 1\n15 11-Nov Parcial 2\n17 25-Nov Recuperatorio"),
    )

    validated = validate_config_update_candidates(
        candidates=(stitched,),
        source_text=source,
    )

    assert len(validated) == 1
    assert validated[0].source_fragment == source


def test_config_update_candidates_recover_when_header_line_omitted() -> None:
    omitted_header = ConfigUpdateExtractionCandidate(
        field=ConfigStoreField.DATES,
        value="cronograma",
        source_fragment=(
            "4 26-Ago Monopolio. Competencia Monopolística. Oligopolio 5 X\n"
            "5 2-set Introducción. PBI. Ciclos de Negocios y Empleo. Inflación 9,1 X"
        ),
    )
    source = (
        "4 26-Ago Monopolio. Competencia Monopolística. Oligopolio 5 X\n"
        "Macroeconomía\n"
        "5 2-set Introducción. PBI. Ciclos de Negocios y Empleo. Inflación 9,1 X"
    )

    validated = validate_config_update_candidates(
        candidates=(omitted_header,),
        source_text=source,
    )

    assert len(validated) == 1
    assert validated[0].source_fragment == source
