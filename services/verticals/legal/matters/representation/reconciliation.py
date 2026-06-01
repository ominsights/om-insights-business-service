"""Representation reconciliation after court-party refresh.

Refresh may update court-listed parties. We never silently move representation
to a different party. When a selected side/index no longer matches the checked
record, the matter keeps its prior display but representation status moves to
`needs_review` for a future explicit lawyer correction workflow.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from models.verticals.legal import LegalCourtRecordFacts, LegalMatterRepresentationContext


def reconcile_representation_context_after_refresh(
    context: dict[str, Any] | LegalMatterRepresentationContext | None,
    facts: LegalCourtRecordFacts,
) -> dict[str, Any] | None:
    if not context:
        return None
    current = LegalMatterRepresentationContext.model_validate(context)
    mismatches: list[dict[str, Any]] = []
    for party in current.represented_parties:
        names = facts.petitioners if party.side == "petitioner" else facts.respondents
        expected_index = party.ordinal - 1
        if expected_index < 0 or expected_index >= len(names):
            mismatches.append(
                {
                    "party_ref": party.party_ref,
                    "reason": "party_ref_missing_after_refresh",
                    "previous_name": party.name,
                }
            )
            continue
        fresh_name = str(names[expected_index] or "").strip()
        if fresh_name != party.name:
            mismatches.append(
                {
                    "party_ref": party.party_ref,
                    "reason": "party_name_changed_after_refresh",
                    "previous_name": party.name,
                    "fresh_name": fresh_name,
                }
            )
    if not mismatches:
        return None
    metadata = dict(current.metadata or {})
    metadata["refresh_reconciliation"] = {
        "status": "needs_review",
        "reason": "court_party_selection_changed",
        "mismatches": mismatches,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    updated = current.model_copy(
        update={
            "status": "needs_review",
            "updated_at": datetime.now(timezone.utc),
            "metadata": metadata,
        }
    )
    return updated.model_dump(mode="json")
