"""Deterministic current-status projection for Legal matter summaries."""

from __future__ import annotations

from typing import Any


class LegalMatterCurrentStatusProjector:
    """Project live procedural status from BS-owned court facts.

    This avoids letting the enrichment LLM rewrite `current_status`. The text is
    intentionally factual and boring because busy lawyers need quick court-state
    truth, not a creative narrative.
    """

    def project(
        self,
        *,
        matter: dict[str, Any],
        matter_source_packet: dict[str, Any],
    ) -> dict[str, Any] | None:
        court_delta = self._latest_court_delta(matter_source_packet)
        if not court_delta:
            return None
        source_refs = court_delta.get("source_refs") or []
        if not source_refs:
            return None
        status_text = self._status_text(matter=matter, court_delta=court_delta)
        if not status_text:
            return None
        return {
            "operation": "set_current_status",
            "section": "current_status",
            "stable_key": "current_status",
            "value": status_text,
            "reason": "Court refresh changed live procedural state.",
            "source_refs": source_refs[:8],
        }

    def _latest_court_delta(self, packet: dict[str, Any]) -> dict[str, Any] | None:
        source_delta = packet.get("source_delta") if isinstance(packet, dict) else {}
        changes = source_delta.get("court_snapshot_changes") if isinstance(source_delta, dict) else None
        if not isinstance(changes, list) or not changes:
            return None
        return next((item for item in changes if isinstance(item, dict)), None)

    def _status_text(self, *, matter: dict[str, Any], court_delta: dict[str, Any]) -> str:
        facts = matter if isinstance(matter, dict) else {}
        parts: list[str] = []
        status = self._text(facts.get("status") or facts.get("court_status"))
        if status:
            parts.append(f"Current court status: {status}.")
        next_date = self._text(facts.get("next_date"))
        purpose = self._text(facts.get("current_purpose") or facts.get("court_stage"))
        if next_date and purpose:
            parts.append(f"Next listing is {next_date} for {purpose}.")
        elif next_date:
            parts.append(f"Next listing is {next_date}.")
        elif purpose:
            parts.append(f"Listed purpose/stage: {purpose}.")
        last_business = self._text(facts.get("last_business_text"))
        if last_business:
            parts.append(f"Latest court business: {last_business}.")
        signal_summary = self._signal_summary(court_delta)
        if signal_summary:
            parts.append(signal_summary)
        return " ".join(parts).strip()

    def _signal_summary(self, court_delta: dict[str, Any]) -> str:
        signals = [
            item
            for item in court_delta.get("change_signals") or []
            if isinstance(item, dict) and str(item.get("severity") or "").lower() in {"critical", "high"}
        ][:3]
        if not signals:
            return ""
        labels = [
            self._text(item.get("title") or item.get("change_kind") or item.get("description"))
            for item in signals
        ]
        labels = [label for label in labels if label]
        if not labels:
            return ""
        return "High-priority court changes to review: " + "; ".join(labels) + "."

    def _text(self, value: Any) -> str:
        text = " ".join(str(value or "").strip().split())
        return text[:600]
