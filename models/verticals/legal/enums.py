"""Legal vertical enums and court-status normalization helpers.

This module is the canonical vocabulary for Legal matter state, provider trust,
review states, and court-status classification. Add new enum values here before
using them in services, repositories, or UI contracts.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Literal

# ── Canonical court status classification ──────────────────────────
# One source of truth for determining whether a court case status
# indicates the case is closed (disposed/decided/closed).  Any code
# that needs this check MUST use this helper instead of inlining
# keyword matching, so future keyword additions are always consistent.

_DISPOSED_KEYWORDS = (
    "disposed",
    "closed",
    "decided",
    "dismissed",
    "decreed",
    "withdrawn",
    "compromised",
    "settled",
    "abated",
    "transferred",
    "rejected",
    "allowed",
    "infructuous",
    "acquitted",
    "convicted",
    "award passed",
    "plaint rejected",
    "plaint returned",
    "proceedings stopped",
    "discharged",
)
_STAY_NEGATED_KEYWORDS = (
    "stay vacated",
    "vacated stay",
    "stay refused",
    "stay rejected",
    "stay dismissed",
    "stay application dismissed",
    "stay petition dismissed",
    "stay application rejected",
    "stay petition rejected",
    "stay expired",
    "stay lapsed",
    "stay not granted",
)
_STAYED_KEYWORDS = (
    "stayed",
    "stay granted",
    "stay allowed",
    "stay is allowed",
    "interim stay",
    "stay order",
    "stay",
)

# Provider docs call CNR a 16-character identifier. Their examples and our
# corpus show a 6-character court establishment code: four letters plus two
# alphanumeric bench/court characters, then a 6-digit case number and 4-digit
# filing year.
LEGAL_CNR_NUMBER_PATTERN = re.compile(r"^[A-Z]{4}[A-Z0-9]{2}\d{10}$")
LEGAL_CNR_NUMBER_HELP = "CNR must be four letters, two court-code characters, then ten digits."


def _normalized_status_text(status: str | None) -> str:
    return " ".join(str(status or "").replace("_", " ").replace("-", " ").strip().lower().split())


def is_disposed_court_status(status: str | None) -> bool:
    """Return True if *status* indicates the case is no longer active (disposed/closed/decided)."""
    normalized = _normalized_status_text(status)
    if _has_negated_stay_status(normalized):
        return False
    if _has_stayed_status(normalized):
        return False
    return _has_disposed_status(normalized)


def normalize_court_status(status: str | None) -> str:
    """Map a raw court status string to a canonical MatterStatus value."""
    normalized = _normalized_status_text(status)
    if _has_negated_stay_status(normalized):
        return "active"
    if _has_stayed_status(normalized):
        return "stayed"
    if _has_disposed_status(normalized):
        return "disposed"
    return "active"


def _has_negated_stay_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _STAY_NEGATED_KEYWORDS)


def _has_stayed_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _STAYED_KEYWORDS)


def _has_disposed_status(normalized: str) -> bool:
    return any(keyword in normalized for keyword in _DISPOSED_KEYWORDS)


def normalize_cnr_number(value: str | None) -> str | None:
    """Normalize and validate eCourts CNR values."""
    normalized = "".join(str(value or "").split()).upper()
    if not normalized:
        return None
    if not LEGAL_CNR_NUMBER_PATTERN.fullmatch(normalized):
        raise ValueError(LEGAL_CNR_NUMBER_HELP)
    return normalized


class MatterType(str, Enum):
    litigation = "litigation"
    advisory = "advisory"
    transactional = "transactional"
    arbitration = "arbitration"


class MatterStatus(str, Enum):
    active = "active"
    disposed = "disposed"
    stayed = "stayed"
    inactive_over_limit = "inactive_over_limit"


LegalCaseLifecycleState = Literal[
    "active",
    "disposed",
    "stayed",
    "abated",
    "transferred",
    "unknown",
]
LegalDispositionKind = Literal[
    "default_dismissal",
    "merits_dismissal",
    "decreed",
    "allowed",
    "withdrawn",
    "compromised",
    "abated",
    "transferred",
    "rejected",
    "infructuous",
    "acquitted",
    "convicted",
    "discharged",
    "other",
]
LegalCaseLifecycleUrgency = Literal["normal", "watch", "critical"]
LegalCaseLifecycleConfidence = Literal["high", "medium", "cannot_determine"]
LegalCaseLifecycleDeadlineStatus = Literal["upcoming", "expired", "unknown"]


class CourtType(str, Enum):
    supreme_court = "supreme_court"
    high_court = "high_court"
    district_court = "district_court"
    tribunal = "tribunal"
    consumer_forum = "consumer_forum"
    nclt = "nclt"
    arbitration = "arbitration"
    other = "other"


class LegalProviderSource(str, Enum):
    ecourts_india = "ecourts_india"
    indian_kanoon = "indian_kanoon"
    manual = "manual"


class LegalProviderTrustState(str, Enum):
    provider_verified = "provider_verified"
    user_verified = "user_verified"
    verified = "verified"
    ai_extracted_needs_review = "ai_extracted_needs_review"
    provider_ai_needs_review = "provider_ai_needs_review"
    cannot_determine = "cannot_determine"
    conflicting_sources = "conflicting_sources"
    manual = "manual"


class LegalObligationReviewDecision(str, Enum):
    accept = "accept"
    dismiss = "dismiss"
    verified = "verified"
    dismissed = "dismissed"
    edited = "edited"
    cannot_determine = "cannot_determine"


class LegalSourceType(str, Enum):
    matter_field = "matter_field"
    court_order = "court_order"
    timeline_event = "timeline_event"
    change_signal = "change_signal"
    uploaded_document = "uploaded_document"
    obligation = "obligation"
    authority = "authority"


class LegalReadinessStatus(str, Enum):
    completed = "completed"
    partial = "partial"
    failed = "failed"


class LegalOrderPdfStatus(str, Enum):
    pending = "pending"
    downloading = "downloading"
    downloaded = "downloaded"
    unavailable = "unavailable"
    failed = "failed"


class LegalObligationReviewStatus(str, Enum):
    unreviewed = "unreviewed"
    verified = "verified"
    edited = "edited"
    dismissed = "dismissed"
    cannot_determine = "cannot_determine"


class LegalObligationLifecycleStatus(str, Enum):
    open = "open"
    in_progress = "in_progress"
    completed = "completed"
    superseded = "superseded"


class LegalProofStatus(str, Enum):
    no_proof = "no_proof"
    proof_linked = "proof_linked"
    proof_linked_unprocessed = "proof_linked_unprocessed"


class LegalObligationRelevance(str, Enum):
    our_side = "our_side"
    opponent_side = "opponent_side"
    both = "both"
    unknown = "unknown"


class LegalConfidenceLabel(str, Enum):
    candidate = "candidate"
    needs_careful_review = "needs_careful_review"
    cannot_determine = "cannot_determine"


class LegalTimelineImportance(str, Enum):
    normal = "normal"
    important = "important"
    critical = "critical"


class ReviewState(str, Enum):
    AI_SUGGESTED = "ai_suggested"
    CONFIRMED = "confirmed"
    USER_MODIFIED = "user_modified"
    DISMISSED = "dismissed"
