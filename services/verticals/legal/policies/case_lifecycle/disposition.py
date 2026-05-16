"""Terminal disposition phrase classification for Legal matters.

This module is intentionally conservative. It only returns a terminal kind when
the text speaks about the case result, and callers still gate terminal state on
the provider/current matter status.
"""

from __future__ import annotations

from typing import Any

from services.verticals.legal.policies.case_lifecycle.text_utils import normalized_text

RESTORED_PATTERNS = (
    "restored",
    "restoration allowed",
    "readmitted",
    "re admitted",
    "re-admitted",
    "relisted",
    "re listed",
    "re-listed",
    "revived",
    "reopened",
    "set aside",
    "recall allowed",
    "order recalled",
    "exparte set aside",
    "ex parte set aside",
)
STAY_REOPENED_PATTERNS = (
    "stay vacated",
    "vacated stay",
    "stay lifted",
    "stay expired",
    "stay lapsed",
    "stay rejected",
    "stay refused",
    "stay not granted",
)
_DEFAULT_DISMISSAL_PATTERNS = (
    "dismissed for default",
    "dismissed in default",
    "dismissal for default",
    "dismissed for non prosecution",
    "dismissed for non-prosecution",
    "dismissed for want of prosecution",
    "want of prosecution",
)
_DEFAULT_DISMISSAL_SUPPORT_PATTERNS = (
    "called absent",
    "no representation",
    "absence of appellant",
    "appellant absent",
)
_MERITS_DISMISSAL_SUBJECT_PATTERNS = (
    "case dismissed",
    "suit dismissed",
    "appeal dismissed",
    "petition dismissed",
    "complaint dismissed",
)
_COMPROMISE_PATTERNS = (
    "case compromised",
    "suit compromised",
    "matter compromised",
    "compromised between parties",
    "compromise decree",
    "compromise memo",
    "compromise recorded",
    "compromise accepted",
    "compromise petition allowed",
    "settled between parties",
    "matter settled",
    "case settled",
    "suit settled",
    "settlement recorded",
    "settlement arrived",
    "settled before lok adalat",
    "settled in lok adalat",
    "lok adalat award",
    "award passed by lok adalat",
)
_DISPOSITION_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("default_dismissal", _DEFAULT_DISMISSAL_PATTERNS),
    ("compromised", _COMPROMISE_PATTERNS),
    ("withdrawn", ("withdrawn", "dismissed as withdrawn")),
    ("abated", ("abated", "abatement")),
    ("transferred", ("transferred", "transfer to")),
    ("decreed", ("decreed", "decree passed", "suit decreed")),
    ("allowed", ("appeal allowed", "petition allowed", "suit allowed", "case allowed")),
    (
        "rejected",
        ("plaint rejected", "appeal rejected", "petition rejected", "case rejected"),
    ),
    ("infructuous", ("infructuous",)),
    ("acquitted", ("acquitted",)),
    ("convicted", ("convicted",)),
    ("discharged", ("discharged",)),
    (
        "merits_dismissal",
        (
            "dismissed on merits",
            "dismissed after hearing",
            *_MERITS_DISMISSAL_SUBJECT_PATTERNS,
        ),
    ),
)
ACTIONABLE_DIRECTION_MARKERS = (
    "shall",
    "directed to",
    "is directed",
    "are directed",
    "ordered to",
    "is ordered",
    "are ordered",
    "to deposit",
    "to pay",
    "to file",
    "to furnish",
    "to produce",
    "to serve",
    "to comply",
    "take steps",
    "costs to be paid",
    "pay costs",
)


def classify_disposition_kind(text: Any) -> str | None:
    """Return a terminal disposition kind when text describes the case result."""
    return disposition_kind(text)


def is_pure_disposition_fact(text: Any) -> bool:
    """Return true when text is a case result, not a party obligation."""
    normalized = normalized_text(text)
    if not classify_disposition_kind(normalized):
        return False
    return not any(marker in normalized for marker in ACTIONABLE_DIRECTION_MARKERS)


def disposition_kind(text: Any) -> str | None:
    """Classify terminal result text into the normalized lifecycle vocabulary."""
    normalized = normalized_text(text)
    if not normalized:
        return None
    if any(pattern in normalized for pattern in RESTORED_PATTERNS):
        return None
    if "dismiss" in normalized and any(
        pattern in normalized for pattern in _DEFAULT_DISMISSAL_SUPPORT_PATTERNS
    ):
        return "default_dismissal"
    for kind, patterns in _DISPOSITION_PATTERNS:
        if any(pattern in normalized for pattern in patterns):
            return kind
    return None


def next_action_for_kind(kind: str) -> str:
    """Return the lawyer-facing next action for a terminal disposition kind."""
    return {
        "default_dismissal": "Check restoration/readmission steps and whether the limitation window is still open.",
        "merits_dismissal": "Check appeal, review, or certified-copy steps before treating the matter as closed.",
        "decreed": "Check execution, compliance, or appeal steps from the decree.",
        "allowed": "Check compliance, execution, or further appeal steps from the order.",
        "withdrawn": "Confirm liberty to file fresh proceedings before closing the matter.",
        "compromised": "Check compromise terms and proof of compliance before closing the matter.",
        "abated": "Check substitution or revival steps for legal representatives.",
        "transferred": "Track the matter in the receiving court and update the file.",
        "rejected": "Check appeal or correction steps before treating the matter as closed.",
        "infructuous": "Confirm no further client action is required before closing the matter.",
        "acquitted": "Check release/compliance steps and any appeal window.",
        "convicted": "Check sentencing, appeal, and suspension-of-sentence steps.",
        "discharged": "Confirm discharge order and any further proceedings.",
    }.get(
        kind, "Case is disposed. Check the order to confirm closure or further remedy."
    )
