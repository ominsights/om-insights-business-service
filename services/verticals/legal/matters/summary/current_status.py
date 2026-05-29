"""Deterministic current-status projection for Legal matter summaries."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any


class LegalMatterCurrentStatusProjector:
    """Project live procedural status from BS-owned court facts.

    This avoids letting the LLM creatively rewrite `current_status`. The text is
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
        status_text = self._status_text(
            matter=matter,
            court_delta=court_delta,
            matter_source_packet=matter_source_packet,
        )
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

    def project_from_normalized_snapshot(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Project current status from the current court snapshot.

        This is used for initial/court-refresh summary generation where the
        full normalized provider payload is available. It keeps the visible
        `current_status` section tied to BS-owned facts instead of allowing CE
        to miss high-value tribunal/NCLT application posture.
        """

        if not isinstance(normalized_payload, dict):
            return None
        source_refs = self._source_refs_from_snapshot(normalized_payload)
        status_text = self._status_text_from_snapshot(matter=matter, normalized_payload=normalized_payload)
        if not status_text:
            return None
        return {
            "operation": "set_current_status",
            "section": "current_status",
            "stable_key": "current_status",
            "value": status_text,
            "reason": "Current status projected from normalized court snapshot.",
            "source_refs": source_refs[:10],
        }

    def _latest_court_delta(self, packet: dict[str, Any]) -> dict[str, Any] | None:
        source_delta = packet.get("source_delta") if isinstance(packet, dict) else {}
        changes = source_delta.get("court_snapshot_changes") if isinstance(source_delta, dict) else None
        if not isinstance(changes, list) or not changes:
            return None
        return next((item for item in changes if isinstance(item, dict)), None)

    def _status_text(
        self,
        *,
        matter: dict[str, Any],
        court_delta: dict[str, Any],
        matter_source_packet: dict[str, Any],
    ) -> str:
        facts = matter if isinstance(matter, dict) else {}
        parts: list[str] = []
        status = self._text(facts.get("status") or facts.get("court_status"))
        if status:
            parts.append(f"Current court status: {status}.")
        next_date = self._text(facts.get("next_date"))
        purpose = self._text(facts.get("current_purpose") or facts.get("court_stage"))
        listing_text = self._listing_text(next_date=next_date, purpose=purpose)
        if listing_text:
            parts.append(listing_text)
        elif purpose:
            parts.append(f"Listed purpose/stage: {purpose}.")
        last_business = self._text(facts.get("last_business_text"))
        if last_business:
            parts.append(f"Latest court business: {last_business}.")
        signal_summary = self._signal_summary(court_delta)
        if signal_summary:
            parts.append(signal_summary)
        clarity_note = self._reference_clarity_note(matter_source_packet)
        if clarity_note:
            parts.append(clarity_note)
        return " ".join(parts).strip()

    def _status_text_from_snapshot(self, *, matter: dict[str, Any], normalized_payload: dict[str, Any]) -> str:
        source_matter = (
            normalized_payload.get("court_record_facts")
            if isinstance(normalized_payload.get("court_record_facts"), dict)
            else {}
        )
        facts = {**source_matter, **(matter if isinstance(matter, dict) else {})}
        parts: list[str] = []
        status = self._text(facts.get("status") or facts.get("case_status") or facts.get("court_status"))
        if status:
            parts.append(f"Current court status: {status}.")
        last_hearing = self._text(facts.get("last_hearing_date"))
        if last_hearing:
            parts.append(f"Last completed hearing: {last_hearing}.")
        next_date = self._text(facts.get("next_date"))
        purpose = self._text(facts.get("current_purpose") or facts.get("court_stage") or facts.get("stage"))
        listing_text = self._listing_text(next_date=next_date, purpose=purpose)
        if listing_text:
            parts.append(listing_text)
        elif purpose:
            parts.append(f"Listed purpose/stage: {purpose}.")
        last_business = self._text(facts.get("last_business_text"))
        if last_business:
            parts.append(f"Latest court business: {last_business}.")
        application_summary = self._application_summary(normalized_payload, last_hearing_date=last_hearing)
        if application_summary:
            parts.append(application_summary)
        return " ".join(parts).strip()

    def _reference_clarity_note(self, packet: dict[str, Any]) -> str:
        context = packet.get("reference_context") if isinstance(packet, dict) else None
        if not isinstance(context, dict):
            return ""
        ambiguities = [item for item in context.get("ambiguities") or [] if isinstance(item, dict)]
        raw_terms = {str(item.get("raw_text") or "").lower() for item in ambiguities}
        if "call with ias" in raw_terms or any(item.get("reference_type") == "application" for item in ambiguities):
            return (
                "IA/application purpose is not identified by the checked source; verify IA papers before naming "
                "relief."
            )
        if "disposed" in raw_terms:
            return (
                "Disposal basis is not identified by the checked source; verify final order text before treating "
                "it as merits disposal."
            )
        return ""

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

    def _listing_text(self, *, next_date: str, purpose: str) -> str:
        if not next_date:
            return ""
        parsed = self._parse_date(next_date)
        display_date = parsed.isoformat() if parsed else next_date
        purpose_text = f" for {purpose}" if purpose else ""
        today = self._today()
        if parsed and parsed < today:
            return (
                f"Provider-reported listed date: {display_date}{purpose_text}. "
                f"That date is already past as of {today.isoformat()}; verify the latest cause list "
                "or registry update before preparation."
            )
        return f"Next listing is {display_date}{purpose_text}."

    def _application_summary(self, normalized_payload: dict[str, Any], *, last_hearing_date: str) -> str:
        applications = [
            item
            for item in normalized_payload.get("applications") or []
            if isinstance(item, dict)
        ]
        if not applications:
            return ""
        pending = [item for item in applications if self._is_pending_application(item)]
        latest = self._latest_application(pending or applications)
        parts = [f"Applications on record: {len(applications)}"]
        if pending:
            parts.append(f"{len(pending)} pending")
        sentence = "; ".join(parts) + "."
        if latest:
            sentence += " " + self._latest_application_sentence(latest, last_hearing_date=last_hearing_date)
        return sentence

    def _is_pending_application(self, item: dict[str, Any]) -> bool:
        status = self._text(item.get("status")).lower()
        action = self._text(item.get("action_type")).lower()
        if any(marker in status for marker in ("disposed", "dismissed", "allowed", "rejected", "closed")):
            return False
        if any(marker in action for marker in ("disposed", "dismissed", "allowed", "rejected", "closed")):
            return False
        return "pending" in status or not status

    def _latest_application(self, applications: list[dict[str, Any]]) -> dict[str, Any] | None:
        dated: list[tuple[date, int, dict[str, Any]]] = []
        undated: list[tuple[int, dict[str, Any]]] = []
        for index, item in enumerate(applications):
            parsed = self._parse_date(item.get("registration_date")) or self._parse_date(item.get("filing_date"))
            if parsed:
                dated.append((parsed, index, item))
            else:
                undated.append((index, item))
        if dated:
            return max(dated, key=lambda candidate: (candidate[0], candidate[1]))[2]
        if undated:
            return undated[-1][1]
        return None

    def _latest_application_sentence(self, item: dict[str, Any], *, last_hearing_date: str) -> str:
        label = self._text(item.get("ia_number")) or self._text(item.get("particular")) or "Latest application"
        details: list[str] = [f"Latest pending/application record: {label}"]
        particular = self._text(item.get("particular"))
        if particular and particular != label:
            details.append(particular)
        filed_by = self._text(item.get("filed_by"))
        if filed_by:
            details.append(f"filed by {filed_by}")
        filing_date = self._text(item.get("filing_date"))
        if filing_date:
            details.append(f"filed on {filing_date}")
        registration_date = self._text(item.get("registration_date"))
        if registration_date:
            details.append(f"registered on {registration_date}")
        respondent = self._text(item.get("respondent"))
        if respondent:
            details.append(f"respondent {respondent}")
        sentence = ", ".join(details) + "."
        latest_date = self._parse_date(registration_date) or self._parse_date(filing_date)
        last_hearing = self._parse_date(last_hearing_date)
        if latest_date and last_hearing and latest_date > last_hearing:
            sentence += (
                " This application activity is after the last completed hearing; "
                "verify IA papers and registry status before preparation."
            )
        else:
            sentence += " Verify IA papers and registry status before naming relief."
        return sentence

    def _source_refs_from_snapshot(self, normalized_payload: dict[str, Any]) -> list[str]:
        refs: list[str] = []
        for ref in (
            "matter:status",
            "matter:last_hearing_date",
            "matter:next_date",
            "matter:current_purpose",
            "matter:stage",
            "matter:last_business_text",
        ):
            source_index = normalized_payload.get("source_index")
            if isinstance(source_index, dict) and isinstance(source_index.get(ref), dict):
                refs.append(ref)
        for item in normalized_payload.get("applications") or []:
            if isinstance(item, dict) and item.get("source_ref"):
                refs.append(str(item["source_ref"]))
            if len(refs) >= 10:
                break
        return list(dict.fromkeys(refs))

    def _parse_date(self, value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        raw = self._text(value)
        if not raw:
            return None
        try:
            if "T" in raw:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
            return date.fromisoformat(raw[:10])
        except ValueError:
            return None

    def _today(self) -> date:
        return datetime.now(timezone.utc).date()

    def _text(self, value: Any) -> str:
        text = " ".join(str(value or "").strip().split())
        return text[:600]
