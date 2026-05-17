"""Hint-only timeline/order evidence extraction for eCourts data.

These detectors make provider text easier to review; they do not create action
ledger items, legal duties, due dates, merits conclusions, or readiness advice.
Each output is marked `hint_only_needs_review` so downstream AI/lawyer review can
decide whether the source text actually contains an obligation.
"""

from __future__ import annotations

import re
from typing import Any


class EcourtsIndiaEvidenceHintMixin:
    """Extract review-priority hints without creating legal obligations."""

    _COMPLIANCE_PATTERNS: tuple[tuple[str, str], ...] = (
        (
            "deadline_language",
            r"\bwithin\s+\d+\s+(?:day|days|week|weeks|month|months)\b",
        ),
        (
            "deadline_language",
            r"\bwithin\s+(?:one|two|three|four|six|eight)\s+"
            r"(?:day|days|week|weeks|month|months)\b",
        ),
        ("by_next_date", r"\bby\s+(?:the\s+)?next\s+date\b"),
        ("compliance_direction", r"\bcompliance\b"),
        ("steps_direction", r"\b(?:take|fresh)\s+steps\b|\bsteps\b"),
        (
            "reply_direction",
            r"\b(?:file|filing)\s+"
            r"(?:reply|counter|affidavit|objection|written statement)\b",
        ),
        ("service_direction", r"\b(?:serve|service|notice|summons|process fee|dasti)\b"),
        (
            "appearance_direction",
            r"\bpersonal\s+appearance\b|\baccused\s+present\b|"
            r"\bappearance\s+(?:exempted|dispensed)\b",
        ),
    )

    _PROCEDURAL_PATTERNS: tuple[tuple[str, str], ...] = (
        ("ex_parte_or_absence", r"\bex[- ]?parte\b|\bcalled\s+absent\b|\babsent\b"),
        ("no_effective_hearing", r"\bno\s+effective\s+hearing\b|\bno\s+progress\b"),
        (
            "adjournment_reason",
            r"\bjudge\s+on\s+leave\b|\blawyers?\s+abstain\b|"
            r"\bat\s+request\s+of\s+counsel\b",
        ),
        (
            "awaiting_record",
            r"\b(?:await|awaiting|called\s+for)\s+"
            r"(?:lcr|tcr|r&p|record|records)\b|"
            r"\b(?:lcr|tcr|r&p)\s+(?:awaited|not\s+received|received)\b",
        ),
        ("unserved_process", r"\bunserved\b|\bnot\s+served\b|\bprocess\s+not\s+returned\b"),
    )

    _MONETARY_PATTERNS: tuple[tuple[str, str], ...] = (
        ("costs", r"\bcosts?\b"),
        ("deposit", r"\bdeposit(?:ed|ing)?\b"),
        ("security", r"\bsecurity\s+(?:amount|deposit)?\b"),
        ("compensation", r"\b(?:interim\s+)?compensation\b"),
        ("court_fee", r"\bcourt\s+fee\b"),
        ("process_fee", r"\bprocess\s+fee\b"),
        ("fine", r"\bfine\b"),
        ("arrears", r"\barrears\b"),
        ("back_wages", r"\bback\s+wages\b"),
    )

    def _procedural_signals(self, timeline: list[Any]) -> list[dict[str, Any]]:
        signals: list[dict[str, Any]] = []
        for event in timeline:
            source_ref = getattr(event, "source_ref", None)
            text = " ".join(
                value
                for value in [
                    getattr(event, "title", None),
                    getattr(event, "business_text", None),
                    getattr(event, "description", None),
                    getattr(event, "next_purpose", None),
                ]
                if value
            )
            for signal_kind, pattern in (
                *self._COMPLIANCE_PATTERNS,
                *self._PROCEDURAL_PATTERNS,
            ):
                if not re.search(pattern, text, flags=re.IGNORECASE):
                    continue
                signals.append(
                    {
                        **self._envelope(
                            source_ref or "timeline_event",
                            source_type="timeline_event",
                            raw_keys=[
                                "title",
                                "business_text",
                                "description",
                                "next_purpose",
                            ],
                        ),
                        "signal_kind": signal_kind,
                        "event_date": getattr(event, "event_date", None),
                        "title": getattr(event, "title", None),
                        "text_excerpt": self._excerpt(text, limit=500),
                        "extraction_status": "hint_only_needs_review",
                    }
                )
        return self._dedupe_records(signals, ["source_ref", "signal_kind"])

    def _monetary_direction_hints(
        self, timeline: list[Any], data: dict[str, Any]
    ) -> list[dict[str, Any]]:
        hints: list[dict[str, Any]] = []
        for event in timeline:
            text = " ".join(
                value
                for value in [
                    getattr(event, "title", None),
                    getattr(event, "business_text", None),
                    getattr(event, "description", None),
                ]
                if value
            )
            hints.extend(
                self._matched_hints(
                    source_ref=getattr(event, "source_ref", None) or "timeline_event",
                    source_type="timeline_event",
                    text=text,
                    event_date=getattr(event, "event_date", None),
                )
            )
        analysis = data.get("caseAiAnalysis")
        if analysis:
            hints.extend(
                self._matched_hints(
                    source_ref="caseAiAnalysis",
                    source_type="provider_ai",
                    text=str(analysis),
                    event_date=None,
                    trust_state=self._PROVIDER_AI_TRUST,
                )
            )
        return self._dedupe_records(hints, ["source_ref", "hint_kind"])

    def _matched_hints(
        self,
        *,
        source_ref: str,
        source_type: str,
        text: str,
        event_date: str | None,
        trust_state: str | None = None,
    ) -> list[dict[str, Any]]:
        if not text:
            return []
        hints: list[dict[str, Any]] = []
        for hint_kind, pattern in self._MONETARY_PATTERNS:
            if not re.search(pattern, text, flags=re.IGNORECASE):
                continue
            hints.append(
                {
                    **self._envelope(
                        source_ref,
                        source_type=source_type,
                        raw_keys=["text"],
                        trust_state=trust_state,
                    ),
                    "hint_kind": hint_kind,
                    "event_date": event_date,
                    "text_excerpt": self._excerpt(text, limit=500),
                    "extraction_status": "hint_only_needs_review",
                }
            )
        return hints
