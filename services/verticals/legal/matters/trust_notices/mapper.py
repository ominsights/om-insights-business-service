"""Map Legal internal diagnostics into product-safe lawyer notices."""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.trust_notices.codes import (
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_EMPTY,
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_FAILED,
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES,
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_UNAVAILABLE,
    LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED,
    LEGAL_MATTER_SUMMARY_STALE,
    LEGAL_SUMMARY_DELTA_DOCUMENT_EVIDENCE_NOT_COVERED,
    LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED,
    LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED,
    LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED,
)
from services.verticals.legal.matters.trust_notices.models import LegalUserNotice

_INTERNAL_DIAGNOSTIC_MARKERS = (
    "adapter",
    "bedrock",
    "business service",
    "ce response",
    "context engine",
    "exception",
    "file processing",
    "invalid json",
    "json",
    "lambda",
    "llm",
    "malformed",
    "mcp",
    "mongo",
    "openai",
    "parser",
    "redis",
    "schema repair",
    "sqs",
    "stack trace",
    "structured extraction",
    "template output",
    "tool output",
    "traceback",
)

_PUBLIC_WARNING_NOTICES: dict[str, LegalUserNotice] = {
    LEGAL_MATTER_SUMMARY_STALE: LegalUserNotice(
        code=LEGAL_MATTER_SUMMARY_STALE,
        severity="warning",
        message="This brief is from an earlier court snapshot. Update it before relying on new court material.",
        action="retry",
    ),
    LEGAL_SUMMARY_DELTA_DOCUMENT_EVIDENCE_NOT_COVERED: LegalUserNotice(
        code=LEGAL_SUMMARY_DELTA_DOCUMENT_EVIDENCE_NOT_COVERED,
        severity="warning",
        message="One linked document is not searchable yet, so it was not used in this refresh.",
        action="wait",
    ),
    LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED: LegalUserNotice(
        code=LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED,
        severity="warning",
        message="The matter changed while the brief was being prepared. Start a new update.",
        action="retry",
    ),
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_UNAVAILABLE: LegalUserNotice(
        code=LEGAL_MATTER_INTELLIGENCE_RESEARCH_UNAVAILABLE,
        severity="warning",
        message="Legal research could not be included. The matter record remains available.",
        action="retry",
    ),
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_EMPTY: LegalUserNotice(
        code=LEGAL_MATTER_INTELLIGENCE_RESEARCH_EMPTY,
        severity="info",
        message="Legal research did not return usable authority material for this brief.",
        action="review_sources",
    ),
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_FAILED: LegalUserNotice(
        code=LEGAL_MATTER_INTELLIGENCE_RESEARCH_FAILED,
        severity="warning",
        message="Legal research could not be included. The matter record remains available.",
        action="retry",
    ),
    LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES: LegalUserNotice(
        code=LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES,
        severity="info",
        message="No usable authorities were added from legal research.",
        action="review_sources",
    ),
    LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED: LegalUserNotice(
        code=LEGAL_SUMMARY_TEMPORAL_GUARD_APPLIED,
        severity="info",
        message="Court-date wording was adjusted to match the checked record.",
        action="review_sources",
    ),
    LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED: LegalUserNotice(
        code=LEGAL_SUMMARY_OVERDUE_LISTING_GUARD_APPLIED,
        severity="info",
        message="Listing-date wording was adjusted because the checked date is already past.",
        action="review_sources",
    ),
    LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED: LegalUserNotice(
        code=LEGAL_SUMMARY_PAST_SOURCE_LISTING_GUARD_APPLIED,
        severity="info",
        message="Listing-date wording was adjusted because the source-listed date is historical.",
        action="review_sources",
    ),
}


def legal_public_notice_from_warning(warning: Any) -> dict[str, str] | None:
    """Return a safe public notice for a known warning code, otherwise hide it."""

    if not isinstance(warning, dict):
        return None
    code = str(warning.get("code") or "").strip()
    notice = _PUBLIC_WARNING_NOTICES.get(code)
    return notice.to_dict() if notice else None


def legal_public_notice_from_failure(reason: Any) -> dict[str, str] | None:
    """Map stored internal failure reason text to a public product outcome."""

    text = str(reason or "").strip()
    if not text:
        return None
    lower = text.lower()
    if "source state changed" in lower:
        return _notice(
            code=LEGAL_MATTER_INTELLIGENCE_SOURCE_CHANGED,
            severity="warning",
            message="The matter changed while the brief was being prepared. Start a new update.",
            action="retry",
        )
    if "research" in lower:
        return _notice(
            code="LEGAL_MATTER_INTELLIGENCE_RESEARCH_NOT_INCLUDED",
            severity="warning",
            message="Legal research could not be included. The matter record remains available.",
            action="retry",
        )
    if "timed out" in lower or "timeout" in lower or "unavailable" in lower or "adapter" in lower:
        return _notice(
            code="LEGAL_MATTER_INTELLIGENCE_PREPARATION_UNAVAILABLE",
            severity="warning",
            message="The brief could not be prepared right now. Try again.",
            action="retry",
        )
    if "queue" in lower or "transport" in lower or "not configured" in lower:
        return _notice(
            code="LEGAL_MATTER_INTELLIGENCE_QUEUE_UNAVAILABLE",
            severity="warning",
            message="The brief update could not be started. Try again.",
            action="retry",
        )
    if "snapshot" in lower or "source" in lower:
        return _notice(
            code="LEGAL_MATTER_INTELLIGENCE_SOURCE_UNAVAILABLE",
            severity="warning",
            message="The latest matter material could not be read. Try again.",
            action="retry",
        )
    return _notice(
        code="LEGAL_MATTER_INTELLIGENCE_PREPARATION_FAILED",
        severity="warning",
        message="The brief could not be prepared from the latest material. Try again.",
        action="retry",
    )


def legal_public_readiness_warning(warning: Any) -> str | None:
    """Return a safe readiness warning string or hide internal diagnostics."""

    text = str(warning or "").strip()
    if not text:
        return None
    lower = text.lower()
    if any(marker in lower for marker in _INTERNAL_DIAGNOSTIC_MARKERS):
        return None
    if "ai enhancement" in lower or "ai readiness" in lower or "readiness augmentation" in lower:
        return "Preparation detail is limited. The court-record checklist is still available."
    if "ai-suggested" in lower:
        return "Suggested directions need lawyer review before relying."
    if "rejected" in lower and "downgraded" in lower:
        return "Some preparation items need review before relying."
    return text


def _notice(*, code: str, severity: str, message: str, action: str) -> dict[str, str]:
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "action": action,
    }
