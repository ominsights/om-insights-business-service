"""Practitioner-facing court proceeding signal helpers.

These helpers identify standard Indian court proceeding cues that affect
readiness. They must not be used as canonical case status; provider status and
next listing remain the primary court facts.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

PART_HEARD_PATTERNS = ("part heard", "partheard")
RESERVED_PATTERNS = (
    "reserved for judgment",
    "reserved for judgement",
    "judgment reserved",
    "judgement reserved",
    "reserved for order",
    "reserved for orders",
    "order reserved",
    "orders reserved",
    "heard and reserved",
)
SINE_DIE_PATTERNS = ("sine die",)
COMPLIANCE_PATTERNS = (
    "for compliance",
    "compliance",
    "to comply",
    "compliance affidavit",
    "compliance report",
)
EX_PARTE_PATTERNS = (
    "set exparte",
    "set ex parte",
    "proceeded exparte",
    "proceeded ex parte",
    "placed exparte",
    "placed ex parte",
    "exparte evidence",
    "ex parte evidence",
)
REOPENED_OR_SET_ASIDE_PATTERNS = (
    "restored",
    "restoration allowed",
    "relisted",
    "revived",
    "reopened",
    "set aside",
    "recall allowed",
    "order recalled",
    "exparte set aside",
    "ex parte set aside",
)

_STATUS_STAGE_PATTERNS = (
    *PART_HEARD_PATTERNS,
    *RESERVED_PATTERNS,
    *SINE_DIE_PATTERNS,
    *COMPLIANCE_PATTERNS,
    *EX_PARTE_PATTERNS,
    "admitted",
    "listed",
)
_GENERIC_STATUS_VALUES = {
    "active",
    "pending",
    "disposed",
    "stayed",
    "unknown",
    "not available",
}
_INTERLOCUTORY_APPLICATION_RE = re.compile(
    r"\b(?:i\s*\.?\s*a\s*\.?|ia|ias|interlocutory application(?:s)?)\b"
    r"(?:\s*(?:no\.?|nos\.?|number)?\s*[\w./-]+)?",
    re.IGNORECASE,
)


def court_signal_text(*values: Any) -> str:
    """Return normalized text suitable for court proceeding signal checks."""

    return _normalize_text(" ".join(_flatten_text(values)))


def has_part_heard_signal(text: Any) -> bool:
    return _has_pattern(text, PART_HEARD_PATTERNS)


def has_reserved_signal(text: Any) -> bool:
    return _has_pattern(text, RESERVED_PATTERNS)


def has_sine_die_signal(text: Any) -> bool:
    return _has_pattern(text, SINE_DIE_PATTERNS)


def has_compliance_signal(text: Any) -> bool:
    return _has_pattern(text, COMPLIANCE_PATTERNS)


def has_exparte_signal(text: Any) -> bool:
    return _has_pattern(text, EX_PARTE_PATTERNS)


def has_reopened_or_set_aside_signal(text: Any) -> bool:
    return _has_pattern(text, REOPENED_OR_SET_ASIDE_PATTERNS)


def has_interlocutory_application_signal(text: Any) -> bool:
    return bool(_INTERLOCUTORY_APPLICATION_RE.search(court_signal_text(text)))


def status_text_as_proceeding_stage(value: Any) -> str | None:
    """Preserve meaningful proceeding-like status text as stage/purpose fallback.

    Some providers put phrases such as PART HEARD or ADJOURNED SINE DIE in the
    case-status field. The stored canonical status should still normalize to
    active/stayed/disposed, but the proceeding phrase is useful as court stage.
    """

    raw = str(value or "").strip()
    normalized = court_signal_text(raw)
    if not raw or normalized in _GENERIC_STATUS_VALUES:
        return None
    if any(pattern in normalized for pattern in _STATUS_STAGE_PATTERNS):
        return raw
    return None


def _has_pattern(text: Any, patterns: Iterable[str]) -> bool:
    normalized = court_signal_text(text)
    return any(pattern in normalized for pattern in patterns)


def _flatten_text(values: Iterable[Any]) -> list[str]:
    parts: list[str] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            parts.extend(_flatten_text(value))
        else:
            parts.append(str(value))
    return parts


def _normalize_text(value: str) -> str:
    return " ".join(value.replace("_", " ").replace("-", " ").strip().lower().split())
