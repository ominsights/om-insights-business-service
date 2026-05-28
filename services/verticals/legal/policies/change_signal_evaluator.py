"""Materiality evaluation for legal provider change signals.

Change signals are review prompts, not legal conclusions. This evaluator ranks
provider changes by the operational risk an Indian litigation practice usually
cares about: missed hearings, unread orders, court directions, service/process
issues, and status or listing surprises. Text patterns only add risk hints; the
system still requires lawyer/AI review before creating obligations.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any

from models.verticals.legal import LegalChangeSignalDraft

SEVERITY_ORDER: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

URGENCY_ORDER: dict[str, int] = {
    "overdue": 6,
    "today": 5,
    "tomorrow": 4,
    "this_week": 3,
    "before_next_hearing": 2,
    "later": 1,
    "informational": 0,
}

_BASE_SEVERITY_BY_KIND: dict[str, str] = {
    "next_date_changed": "critical",
    "next_date_cleared": "critical",
    "status_changed": "critical",
    "new_order_records": "critical",
    "new_order_pdf_available": "critical",
    "last_business_changed": "high",
    "last_hearing_changed": "high",
    "new_timeline_events": "high",
    "new_application_records": "high",
    "process_service_update": "high",
    "registry_defect_update": "high",
    "cause_list_update": "high",
    "stage_changed": "medium",
    "purpose_changed": "medium",
    "bench_changed": "medium",
    "notice_update": "medium",
    "filed_document_update": "medium",
    "connected_matter_update": "medium",
    "lower_court_context_update": "medium",
    "caveat_update": "medium",
    "criminal_context_update": "medium",
    "provider_analysis_update": "low",
}

_ACTION_HINT_BY_KIND: dict[str, str] = {
    "next_date_changed": "Verify the new listing date and update hearing preparation.",
    "next_date_cleared": "Verify the listing status before relying on the old listed date.",
    "status_changed": "Review the lifecycle impact before treating the matter as unchanged.",
    "last_business_changed": "Review the latest court business before preparing for the next listing.",
    "last_hearing_changed": "Check what happened at the latest hearing before the next appearance.",
    "new_timeline_events": "Review the new court activity and decide whether it changes preparation.",
    "new_order_records": "Open the new order source and check for directions, costs, or deadlines.",
    "new_order_pdf_available": "Read the newly available order PDF before relying on preparation notes.",
    "bench_changed": "Note the bench change before appearance or argument preparation.",
    "stage_changed": "Review the new procedural stage and adjust preparation if needed.",
    "purpose_changed": "Review the new listed purpose and align hearing preparation.",
    "new_application_records": "Review the new application or IA record and decide if it affects preparation.",
    "process_service_update": "Check the service/process status before the next listing.",
    "registry_defect_update": "Check registry or office-report status; defects can block listing or progress.",
    "cause_list_update": "Verify the listing details against the cause list before appearance.",
    "notice_update": "Review the notice record and confirm whether any follow-up is needed.",
    "filed_document_update": "Review the newly reported filed document record.",
    "connected_matter_update": "Check whether the connected matter affects strategy or next steps.",
    "lower_court_context_update": "Review lower-court context for appeal or revision preparation.",
    "caveat_update": "Review the caveat record before seeking or responding to urgent relief.",
    "criminal_context_update": "Review FIR/criminal context before criminal matter preparation.",
    "provider_analysis_update": "Treat provider analysis as unverified context and review before use.",
}

_FIELD_CHANGE_KINDS = {
    "next_date_changed",
    "next_date_cleared",
    "status_changed",
    "stage_changed",
    "purpose_changed",
    "last_hearing_changed",
    "last_business_changed",
    "bench_changed",
}

_ACTION_DATE_KEYS_BY_KIND: dict[str, tuple[str, ...]] = {
    "connected_matter_update": (
        "next_hearing_date",
        "nextHearingDate",
        "next_date",
        "nextDate",
        "listing_date",
        "listingDate",
        "dateNextList",
    ),
    "lower_court_context_update": (
        "next_hearing_date",
        "nextHearingDate",
        "next_date",
        "nextDate",
        "listing_date",
        "listingDate",
        "decision_date",
        "decisionDate",
    ),
    "caveat_update": ("expiry_date", "expiryDate", "valid_until", "validUntil", "filing_date", "filingDate"),
    "criminal_context_update": ("next_hearing_date", "nextHearingDate", "next_date", "nextDate", "listing_date"),
    "filed_document_update": ("filing_date", "filingDate", "filed_on", "filedOn"),
    "notice_update": (
        "service_date",
        "serviceDate",
        "return_date",
        "returnDate",
        "next_hearing_date",
        "nextHearingDate",
    ),
    "process_service_update": (
        "process_date",
        "processDate",
        "service_date",
        "serviceDate",
        "return_date",
        "returnDate",
    ),
    "registry_defect_update": (
        "defect_due_date",
        "defectDueDate",
        "due_date",
        "dueDate",
        "listing_date",
        "listingDate",
    ),
    "new_application_records": (
        "next_hearing_date",
        "nextHearingDate",
        "next_date",
        "nextDate",
        "listing_date",
        "listingDate",
        "registration_date",
        "registrationDate",
        "filing_date",
        "filingDate",
    ),
}

_PRACTITIONER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ex_parte_risk",
        re.compile(
            r"\bex[- ]?parte\b|\bcalled\s+absent\b|\bnone\s+appear(?:ed|s)?\b|"
            r"\bno\s+appearance\b|\bset\s+ex[- ]?parte\b",
            re.IGNORECASE,
        ),
    ),
    (
        "compliance_deadline_risk",
        re.compile(
            r"\bwithin\s+\d+\s+(?:day|days|week|weeks|month|months)\b|"
            r"\bwithin\s+(?:one|two|three|four|five|six|seven|eight|ten|fifteen)\s+"
            r"(?:day|days|week|weeks|month|months)\b|"
            r"\bby\s+(?:the\s+)?next\s+date\b|"
            r"\blast\s+(?:opportunity|chance)\b|\bno\s+further\s+opportunity\b|"
            r"\bperemptory\b|\bfile\s+(?:reply|counter|rejoinder|affidavit|written\s+statement)\b|"
            r"\bcompliance\s+(?:affidavit|report)\b|\bpay\s+costs?\b|\bcosts?\s+imposed\b|"
            r"\bdeposit\s+(?:the\s+)?(?:amount|costs?|fine|security)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "service_or_warrant_risk",
        re.compile(
            r"\bunserved\b|\bnot\s+served\b|\bprocess\s+not\s+returned\b|"
            r"\bsummons\b|\bnotice\b|\bprocess\s+fee\b|\bdasti\b|"
            r"\bnon[- ]?bailable\s+warrant\b|\bnbw\b|\bbailable\s+warrant\b|\bwarrant\b",
            re.IGNORECASE,
        ),
    ),
    (
        "registry_blocker",
        re.compile(
            r"\bdefects?\b|\bregistry\s+objections?\b|\bobjections?\s+raised\b|"
            r"\boffice\s+report\b|\bscrutiny\b|\bremove\s+defects?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "adverse_order_risk",
        re.compile(
            r"\bdismissed\b|\bdismissed\s+for\s+default\b|\bdisposed\b|\bdecreed\b|"
            r"\bstay\s+vacated\b|\binterim\s+order\s+vacated\b|\battachment\b|"
            r"\bstruck\s+off\b|\bclosed\b",
            re.IGNORECASE,
        ),
    ),
)

_CRITICAL_APPLICATION_CLASSIFICATIONS = {
    "bail_or_warrant",
    "interim_relief",
    "vacate_stay",
}


def evaluate_change_signal(
    signal: LegalChangeSignalDraft,
    *,
    matter: dict[str, Any] | None = None,
    today: date | None = None,
) -> LegalChangeSignalDraft:
    """Return a signal with severity, urgency, score, source refs, and key set."""

    payload = signal.model_dump(mode="python")
    payload.update(evaluation_fields_for_change_signal(payload, matter=matter, today=today))
    return LegalChangeSignalDraft.model_validate(payload)


def evaluated_change_signal_doc(
    signal: dict[str, Any],
    *,
    matter: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Fill evaluator fields on a stored dict without requiring full model validation."""

    payload = dict(signal)
    for key, value in evaluation_fields_for_change_signal(payload, matter=matter, today=today).items():
        if key in {"severity", "urgency", "materiality_score", "reason_codes", "action_hint", "source_refs"}:
            payload[key] = value
        elif payload.get(key) in (None, "", [], {}):
            payload[key] = value
    return payload


def sort_change_signals(
    signals: list[dict[str, Any]],
    *,
    matter: dict[str, Any] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Sort review prompts by lawyer-visible risk, then recency."""

    evaluated = [evaluated_change_signal_doc(signal, matter=matter, today=today) for signal in signals]
    return sorted(
        evaluated,
        key=lambda signal: (
            _safe_int(signal.get("materiality_score")),
            SEVERITY_ORDER.get(str(signal.get("severity") or "").lower(), 0),
            URGENCY_ORDER.get(str(signal.get("urgency") or "").lower(), 0),
            str(signal.get("detected_at") or signal.get("created_at") or ""),
        ),
        reverse=True,
    )


def evaluation_fields_for_change_signal(
    signal: dict[str, Any],
    *,
    matter: dict[str, Any] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    kind = str(signal.get("change_kind") or "").strip()
    reason_codes = _dedupe_strings(signal.get("reason_codes") or [])
    reason_codes.extend(_text_reason_codes(signal))
    reason_codes.extend(_structured_reason_codes(signal))
    reason_codes = _dedupe_strings(reason_codes)

    severity = _max_severity(
        str(signal.get("severity") or ""),
        _BASE_SEVERITY_BY_KIND.get(kind) or "medium",
        _severity_from_reasons(kind, reason_codes),
    )
    review_date = _review_date_for_signal(signal, matter=matter)
    urgency = _urgency_for_review_date(review_date, today=today)
    materiality_score = _materiality_score(severity, urgency, reason_codes)
    source_refs = _source_refs_for_signal(signal)

    return {
        "severity": severity,
        "urgency": urgency,
        "materiality_score": materiality_score,
        "reason_codes": reason_codes,
        "action_hint": signal.get("action_hint") or _ACTION_HINT_BY_KIND.get(kind),
        "review_by": signal.get("review_by") or (review_date.isoformat() if review_date else None),
        "source_refs": source_refs,
        "resolution_key": signal.get("resolution_key") or _resolution_key(signal, source_refs=source_refs),
    }


def _text_reason_codes(signal: dict[str, Any]) -> list[str]:
    text = _flatten_text(
        signal.get("title"),
        signal.get("description"),
        signal.get("previous_value"),
        signal.get("new_value"),
    )
    if not text:
        return []
    return [reason for reason, pattern in _PRACTITIONER_PATTERNS if pattern.search(text)]


def _structured_reason_codes(signal: dict[str, Any]) -> list[str]:
    value = signal.get("new_value")
    if not isinstance(value, dict):
        return []
    codes: list[str] = []
    for record in value.get("records") or []:
        if not isinstance(record, dict):
            continue
        classification = str(record.get("classification") or "")
        if classification in _CRITICAL_APPLICATION_CLASSIFICATIONS:
            codes.append(f"application_{classification}")
        service_outcome = str(record.get("service_outcome") or "")
        if service_outcome in {"unserved", "returned"}:
            codes.append(f"service_{service_outcome}")
    return codes


def _severity_from_reasons(kind: str, reason_codes: list[str]) -> str:
    reasons = set(reason_codes)
    if reasons.intersection({"ex_parte_risk", "adverse_order_risk"}):
        return "critical"
    if any(reason.startswith("application_") for reason in reasons):
        return "critical"
    if "compliance_deadline_risk" in reasons and kind in {"last_business_changed", "new_timeline_events"}:
        return "critical"
    if reasons.intersection({"registry_blocker", "service_or_warrant_risk"}):
        return "high"
    if any(reason.startswith("service_") for reason in reasons):
        return "high"
    return "low"


def _review_date_for_signal(signal: dict[str, Any], *, matter: dict[str, Any] | None) -> date | None:
    kind = str(signal.get("change_kind") or "")
    if kind in {"next_date_changed", "cause_list_update"}:
        value_date = _first_date(signal.get("new_value"))
        if value_date:
            return value_date
    if signal.get("review_by"):
        review_by_date = _first_date(signal.get("review_by"))
        if review_by_date:
            return review_by_date
    if kind in {
        "last_business_changed",
        "last_hearing_changed",
        "new_timeline_events",
        "new_order_records",
        "new_order_pdf_available",
        "bench_changed",
        "stage_changed",
        "purpose_changed",
    }:
        matter_date = _first_date((matter or {}).get("next_date"))
        if matter_date:
            return matter_date
    action_date_keys = _ACTION_DATE_KEYS_BY_KIND.get(kind)
    if action_date_keys:
        return _first_date_for_keys(signal.get("new_value"), action_date_keys)
    return None


def _first_date_for_keys(value: Any, keys: tuple[str, ...]) -> date | None:
    if value in (None, "", [], {}):
        return None
    if isinstance(value, dict):
        for key in keys:
            parsed = _first_date(value.get(key))
            if parsed:
                return parsed
        for item in value.values():
            parsed = _first_date_for_keys(item, keys)
            if parsed:
                return parsed
        return None
    if isinstance(value, (list, tuple, set)):
        dates = [parsed for item in value if (parsed := _first_date_for_keys(item, keys))]
        return min(dates) if dates else None
    return None


def _urgency_for_review_date(review_date: date | None, *, today: date | None) -> str:
    if not review_date:
        return "informational"
    current = today or datetime.now(timezone.utc).date()
    delta = (review_date - current).days
    if delta < 0:
        return "overdue"
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    if delta <= 7:
        return "this_week"
    if delta <= 30:
        return "before_next_hearing"
    return "later"


def _materiality_score(severity: str, urgency: str, reason_codes: list[str]) -> int:
    base = {
        "critical": 80,
        "high": 64,
        "medium": 46,
        "low": 24,
    }.get(severity, 46)
    urgency_bonus = {
        "overdue": 14,
        "today": 12,
        "tomorrow": 10,
        "this_week": 8,
        "before_next_hearing": 4,
        "later": 1,
        "informational": 0,
    }.get(urgency, 0)
    reason_bonus = min(len(reason_codes) * 2, 8)
    return min(100, max(0, base + urgency_bonus + reason_bonus))


def _max_severity(*values: str | None) -> str:
    best = "low"
    for value in values:
        key = str(value or "").strip().lower()
        if SEVERITY_ORDER.get(key, 0) > SEVERITY_ORDER.get(best, 0):
            best = key
    return best


def _source_refs_for_signal(signal: dict[str, Any]) -> list[str]:
    values: list[Any] = []
    values.extend(signal.get("source_refs") or [])
    if signal.get("source_ref"):
        values.append(signal.get("source_ref"))
    return _dedupe_strings(values)


def _resolution_key(signal: dict[str, Any], *, source_refs: list[str]) -> str:
    kind = str(signal.get("change_kind") or "")
    if kind in _FIELD_CHANGE_KINDS:
        return f"{kind}:{_stable_value(signal.get('new_value'))}"
    if source_refs:
        return f"{kind}:sources:{_stable_value(source_refs)}"
    return f"{kind}:{_stable_value(signal.get('new_value'))}"


def _first_date(value: Any) -> date | None:
    if value in (None, "", [], {}):
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).date()
    if isinstance(value, date):
        return value
    if isinstance(value, dict):
        for key in (
            "review_by",
            "listing_date",
            "next_hearing_date",
            "next_date",
            "event_date",
            "order_date",
            "process_date",
            "filing_date",
        ):
            parsed = _first_date(value.get(key))
            if parsed:
                return parsed
        for item in value.values():
            parsed = _first_date(item)
            if parsed:
                return parsed
        return None
    if isinstance(value, (list, tuple, set)):
        dates = [parsed for item in value if (parsed := _first_date(item))]
        return min(dates) if dates else None
    text = str(value).strip()
    if not text:
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|[T\\s])", text):
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            pass
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _flatten_text(*values: Any) -> str:
    parts: list[str] = []
    for value in values:
        if value in (None, "", [], {}):
            continue
        if isinstance(value, dict):
            parts.append(" ".join(_flatten_text(key, item) for key, item in value.items()))
        elif isinstance(value, (list, tuple, set)):
            parts.append(" ".join(_flatten_text(item) for item in value))
        else:
            parts.append(str(value))
    return " ".join(" ".join(parts).split())


def _stable_value(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, default=str, ensure_ascii=True)
    except TypeError:
        return repr(value)


def _safe_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _dedupe_strings(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result
