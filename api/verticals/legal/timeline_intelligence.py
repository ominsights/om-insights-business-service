"""Generic timeline context classification for legal court events."""

from __future__ import annotations

from dataclasses import dataclass

from .models import LegalTimelineImportance


@dataclass(frozen=True)
class TimelineContextSignal:
    """Human-context hint for one normalized court timeline row."""

    importance: LegalTimelineImportance
    reasons: list[str]


CRITICAL_CONTEXT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("case_disposal_or_dismissal", ("disposed", "dismissed", "decreed", "closed", "restored", "judgment", "judgement")),
    (
        "compliance_or_direction",
        (
            "directed",
            "direction",
            "comply",
            "compliance",
            "costs",
            "cost imposed",
            "pay cost",
            "penalty",
            "last opportunity",
            "last chance",
            "peremptory",
            "no further opportunity",
            "ex parte",
            "ex-parte",
            "exparte",
        ),
    ),
    ("party_death_or_substitution", ("died", "death", "substitution", "legal representative", "lrs")),
)

IMPORTANT_CONTEXT_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("next_step_required", ("for steps", "steps", "memo", "counter", "reply", "written statement", "vakalatnama")),
    ("evidence_or_cross_stage", ("evidence", "cross", "chief examination", "examination", "witness")),
    ("arguments_or_final_hearing", ("argument", "final hearing")),
    ("records_or_notice_pending", ("await lcr", "lcr", "record", "records", "notice", "summons")),
)


def classify_timeline_context(
    *,
    title: str | None,
    description: str | None,
    has_order: bool,
    has_business_text: bool,
) -> TimelineContextSignal:
    """Classify whether a court event needs lawyer context for readiness.

    The classifier is deliberately generic: it looks only at normalized court
    stage/business text and order presence, never at CNR numbers or specific
    cases. The UI can use this as a prompt, not as an authoritative fact.
    """

    haystack = f"{title or ''} {description or ''}".lower()
    reasons: list[str] = []
    importance = LegalTimelineImportance.normal

    for reason, patterns in CRITICAL_CONTEXT_PATTERNS:
        if any(pattern in haystack for pattern in patterns):
            reasons.append(reason)
    if reasons:
        importance = LegalTimelineImportance.critical

    for reason, patterns in IMPORTANT_CONTEXT_PATTERNS:
        if any(pattern in haystack for pattern in patterns):
            reasons.append(reason)

    if has_order:
        reasons.append("order_available")

    if not has_business_text and importance == LegalTimelineImportance.normal:
        reasons.append("missing_business_detail")

    important_reasons = {
        reason
        for reason, _patterns in IMPORTANT_CONTEXT_PATTERNS
        if reason in reasons
    }
    if important_reasons and importance == LegalTimelineImportance.normal:
        importance = LegalTimelineImportance.important

    return TimelineContextSignal(
        importance=importance,
        reasons=_dedupe_reasons(reasons),
    )


def _dedupe_reasons(reasons: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            deduped.append(reason)
    return deduped
