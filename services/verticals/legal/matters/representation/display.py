"""Display projection for representation context.

These helpers intentionally produce short lawyer-facing labels only. They do
not rewrite court party arrays and they do not decide legal responsibility.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import ClientRole, LegalRepresentationDisplay


def representation_display(
    *,
    represented_side: str,
    represented_parties: list[dict[str, Any]],
    opposing_names: list[str],
    represented_side_total: int,
    selection_mode: str,
) -> LegalRepresentationDisplay:
    client_name = _side_display(
        side=represented_side,
        parties=represented_parties,
        side_total=represented_side_total,
        selection_mode=selection_mode,
    )
    opponent_name = _opponent_display(opposing_names)
    return LegalRepresentationDisplay(
        client_name=_clip_display(client_name) or "Represented parties",
        client_role=ClientRole.petitioner if represented_side == "petitioner" else ClientRole.respondent,
        opponent_name=_clip_display(opponent_name),
    )


def _side_display(
    *,
    side: str,
    parties: list[dict[str, Any]],
    side_total: int,
    selection_mode: str,
) -> str:
    if selection_mode == "all_on_side" or (side_total > 1 and len(parties) == side_total):
        return "All petitioners" if side == "petitioner" else "All respondents"
    if len(parties) == 1:
        return str(parties[0].get("name") or "").strip()
    names = [str(party.get("name") or "").strip() for party in parties if str(party.get("name") or "").strip()]
    if names:
        return ", ".join(names)
    label = "Petitioners" if side == "petitioner" else "Respondents"
    ordinals = ", ".join(str(party.get("ordinal")) for party in parties if party.get("ordinal"))
    return f"{label} {ordinals}" if ordinals else label


def _opponent_display(opposing_names: list[str]) -> str | None:
    return str(opposing_names[0] or "").strip() if opposing_names else None


def _clip_display(value: str | None, max_length: int = 200) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    if len(text) <= max_length:
        return text
    candidate = text[: max_length - 3].rstrip()
    boundary = candidate.rfind(" ")
    if boundary > 40:
        candidate = candidate[:boundary].rstrip()
    return f"{candidate}..." if candidate else text[:max_length]
