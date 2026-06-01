"""Validate imported matter representation against checked court parties."""

from __future__ import annotations

from models.verticals.legal import (
    LegalCourtRecordFacts,
    LegalMatterRepresentationSelectionRequest,
    LegalProviderSource,
)
from services.verticals.legal.errors import LegalProviderError


def validate_representation_selection(
    facts: LegalCourtRecordFacts,
    selection: LegalMatterRepresentationSelectionRequest,
) -> None:
    parties = _party_names(facts, selection.represented_side)
    if not parties:
        _raise_invalid("No court-listed parties are available for that side.")

    valid_refs = {f"{selection.represented_side}:{index}" for index, _name in enumerate(parties)}
    selected_refs = set(selection.selected_party_refs or [])
    if not selected_refs:
        _raise_invalid("Select at least one court-listed party you represent.")
    if any(not ref.startswith(f"{selection.represented_side}:") for ref in selected_refs):
        _raise_invalid("Select parties from one court-listed side only.")
    unknown_refs = sorted(selected_refs - valid_refs)
    if unknown_refs:
        _raise_invalid("Selected represented party is not present in the checked court record.")
    if selection.selection_mode == "single" and len(selected_refs) != 1:
        _raise_invalid("Single-party representation must include exactly one party.")
    if selection.selection_mode == "multiple" and len(selected_refs) < 2:
        _raise_invalid("Multiple-party representation must include at least two parties.")
    if selection.selection_mode == "all_on_side" and selected_refs != valid_refs:
        _raise_invalid("All-on-side representation must include every court-listed party on that side.")


def _party_names(facts: LegalCourtRecordFacts, side: str) -> list[str]:
    return list(facts.petitioners or []) if side == "petitioner" else list(facts.respondents or [])


def _raise_invalid(message: str) -> None:
    raise LegalProviderError(
        code="LEGAL_IMPORT_REPRESENTATION_INVALID",
        message=message,
        provider=LegalProviderSource.ecourts_india.value,
        status_code=422,
    )
