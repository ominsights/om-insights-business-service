"""Build representation options and context from checked court facts.

The 2026 raw payload corpus shows `petitioners` and `respondents` are the most
stable provider-facing party arrays across current eCourts shapes. We therefore
anchor v1 selection on side + ordinal + exact provider name, while preserving
optional serial/source-key hints when evidence families provide them.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from models.verticals.legal import (
    LegalCourtRecordFacts,
    LegalMatterImportPartyOption,
    LegalMatterImportPartySelectionOptions,
    LegalMatterPartyRef,
    LegalMatterRepresentationContext,
    LegalMatterRepresentationSelectionRequest,
)
from services.verticals.legal.matters.representation.display import representation_display
from services.verticals.legal.matters.representation.validator import validate_representation_selection


def build_import_party_selection_options(
    facts: LegalCourtRecordFacts,
    *,
    provider_evidence: dict[str, Any] | None = None,
) -> LegalMatterImportPartySelectionOptions:
    return LegalMatterImportPartySelectionOptions(
        petitioners=[
            LegalMatterImportPartyOption(
                party_ref=f"petitioner:{index}",
                ordinal=index + 1,
                name=name,
                serial=_evidence_hint(provider_evidence, side="petitioner", index=index, name=name).get("serial"),
            )
            for index, name in enumerate(facts.petitioners or [])
            if str(name or "").strip()
        ],
        respondents=[
            LegalMatterImportPartyOption(
                party_ref=f"respondent:{index}",
                ordinal=index + 1,
                name=name,
                serial=_evidence_hint(provider_evidence, side="respondent", index=index, name=name).get("serial"),
            )
            for index, name in enumerate(facts.respondents or [])
            if str(name or "").strip()
        ],
        recommended_side=None,
        warnings=[],
    )


def build_representation_context(
    facts: LegalCourtRecordFacts,
    selection: LegalMatterRepresentationSelectionRequest,
    *,
    source_snapshot_id: str,
    provider_evidence: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> LegalMatterRepresentationContext:
    validate_representation_selection(facts, selection)
    timestamp = now or datetime.now(timezone.utc)
    represented = _selected_party_refs(
        facts=facts,
        side=selection.represented_side,
        selected_refs=set(selection.selected_party_refs),
        provider_evidence=provider_evidence,
    )
    opposing_side = "respondent" if selection.represented_side == "petitioner" else "petitioner"
    represented_total = len(_names_for_side(facts, selection.represented_side))
    opposing_names = _names_for_side(facts, opposing_side)
    display = representation_display(
        represented_side=selection.represented_side,
        represented_parties=[party.model_dump(mode="json") for party in represented],
        opposing_names=opposing_names,
        represented_side_total=represented_total,
        selection_mode=selection.selection_mode,
    )
    return LegalMatterRepresentationContext(
        source="court_record_selection",
        status="confirmed",
        represented_side=selection.represented_side,
        selection_mode=selection.selection_mode,
        represented_parties=represented,
        display=display,
        confirmed_at=timestamp,
        updated_at=timestamp,
        source_snapshot_id=source_snapshot_id,
        metadata={
            "party_count_on_represented_side": represented_total,
        },
    )


def _selected_party_refs(
    *,
    facts: LegalCourtRecordFacts,
    side: str,
    selected_refs: set[str],
    provider_evidence: dict[str, Any] | None,
) -> list[LegalMatterPartyRef]:
    return [
        party
        for party in _all_party_refs(facts=facts, side=side, provider_evidence=provider_evidence)
        if party.party_ref in selected_refs
    ]


def _all_party_refs(
    *,
    facts: LegalCourtRecordFacts,
    side: str,
    provider_evidence: dict[str, Any] | None,
) -> list[LegalMatterPartyRef]:
    parties: list[LegalMatterPartyRef] = []
    side_value = "petitioner" if side == "petitioner" else "respondent"
    for index, name in enumerate(_names_for_side(facts, side)):
        if not str(name or "").strip():
            continue
        hint = _evidence_hint(provider_evidence, side=side, index=index, name=name)
        source_party_key = hint.get("source_party_key") or ("petitioners" if side == "petitioner" else "respondents")
        parties.append(
            LegalMatterPartyRef(
                party_ref=f"{side}:{index}",
                side=side_value,
                ordinal=index + 1,
                name=name,
                source_party_key=source_party_key,
                serial=hint.get("serial"),
            )
        )
    return parties


def _names_for_side(facts: LegalCourtRecordFacts, side: str) -> list[str]:
    return list(facts.petitioners or []) if side == "petitioner" else list(facts.respondents or [])


def _evidence_hint(
    provider_evidence: dict[str, Any] | None,
    *,
    side: str,
    index: int,
    name: str,
) -> dict[str, Any]:
    parties = (provider_evidence or {}).get("parties")
    if not isinstance(parties, list):
        return {}
    side_matches = [item for item in parties if isinstance(item, dict) and item.get("side") == side]
    if index < len(side_matches):
        return side_matches[index]
    normalized_name = " ".join(str(name or "").split()).casefold()
    for item in side_matches:
        if " ".join(str(item.get("name") or "").split()).casefold() == normalized_name:
            return item
    return {}
