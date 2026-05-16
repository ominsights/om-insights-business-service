"""Legal readiness court/hearing/obligation section methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.readiness.dependencies import *


class LegalReadinessSectionsMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def _matter_facts_section(
        self,
        matter: dict[str, Any],
        source_list: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        source_refs = [
            source["source_ref"]
            for source in source_list
            if source["source_ref"].startswith("matter:")
        ]
        facts = [
            {"label": "Court", "value": matter.get("court_name")},
            {"label": "Parties", "value": self._matter_parties(matter)},
            {"label": "Status", "value": matter.get("status")},
            {"label": "Next date", "value": matter.get("next_date")},
            {"label": "CNR", "value": matter.get("cnr_number")},
        ]
        return LegalReadinessSection(
            section_key="matter_facts",
            title="Matter facts",
            content="Core matter facts assembled by Business Service.",
            items=facts,
            source_refs=source_refs,
            trust_state=(
                "provider_verified"
                if matter.get("import_provider")
                else "user_verified"
            ),
            warnings=[],
        )

    def _next_hearing_section(self, matter: dict[str, Any]) -> LegalReadinessSection:
        next_date = self._parse_date(matter.get("next_date"))
        item: dict[str, Any] = {
            "date": matter.get("next_date"),
            "status": "no_date",
            "days_until": None,
        }
        warnings: list[str] = []
        if next_date:
            days_until = (next_date - datetime.now(timezone.utc).date()).days
            if days_until < 0:
                status = "overdue"
            elif days_until == 0:
                status = "today"
            else:
                status = "upcoming"
            item = {
                "date": next_date.isoformat(),
                "status": status,
                "days_until": days_until,
            }
        else:
            warnings.append("No next hearing date is available.")
        return LegalReadinessSection(
            section_key="next_hearing_status",
            title="Next hearing status",
            content=item["status"],
            items=[item],
            source_refs=["matter:next_date"] if matter.get("next_date") else [],
            trust_state=(
                "provider_verified"
                if matter.get("next_date_source")
                else "cannot_determine"
            ),
            warnings=warnings,
        )

    def _court_sync_section(
        self,
        matter: dict[str, Any],
        change_signals: list[dict[str, Any]],
    ) -> LegalReadinessSection:
        unreviewed = [
            signal
            for signal in change_signals
            if signal.get("is_new_since_last_review")
        ]
        status = matter.get("sync_status") or "not_checked"
        last_checked = matter.get("last_synced_at")
        warnings: list[str] = []
        if not last_checked:
            warnings.append("Court data has not been checked after matter creation.")
        if status in {"refresh_failed", "provider_unavailable"}:
            warnings.append("Last court-data check failed.")
        if status == "no_cnr":
            warnings.append("Court sync is unavailable until a CNR is linked.")
        if unreviewed:
            warnings.append(
                "Review court change signals before relying on packet facts."
            )
        return LegalReadinessSection(
            section_key="court_sync_status",
            title="Court sync status",
            content=f"{status} with {len(unreviewed)} unreviewed change signal(s).",
            items=[
                {
                    "last_checked_at": last_checked,
                    "sync_status": status,
                    "unreviewed_change_signals": len(unreviewed),
                    "last_refresh_snapshot_id": matter.get("last_refresh_snapshot_id"),
                }
            ],
            source_refs=(
                self._change_signal_source_refs(unreviewed)
                or (["matter:cnr_number"] if matter.get("cnr_number") else [])
            ),
            trust_state=(
                "unreviewed"
                if unreviewed
                else "provider_verified" if last_checked else "cannot_determine"
            ),
            warnings=warnings,
        )

    def _recent_timeline_section(
        self, timeline: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        recent = sorted(
            timeline,
            key=lambda event: (
                event.get("event_date") or "",
                event.get("created_at") or "",
            ),
            reverse=True,
        )[:5]
        return LegalReadinessSection(
            section_key="recent_timeline_changes",
            title="Recent timeline changes",
            content=f"{len(recent)} recent timeline events.",
            items=[
                {
                    "date": event.get("event_date") or "-",
                    "event": event.get("title") or "-",
                }
                for event in recent
            ],
            source_refs=[self._timeline_source_ref(event) for event in recent],
            trust_state="provider_verified" if recent else "cannot_determine",
            warnings=[] if recent else ["No timeline events are available."],
        )

    def _open_obligations_section(
        self, obligations: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        needs_review = [
            obligation
            for obligation in obligations
            if (obligation.get("review_status") or "unreviewed")
            in {"unreviewed", "cannot_determine"}
            and obligation.get("is_active", True)
        ]
        verified_open = [
            obligation
            for obligation in obligations
            if (obligation.get("review_status") or "") in {"verified", "edited"}
            and (obligation.get("lifecycle_status") or "open")
            in {"open", "in_progress"}
            and (obligation.get("relevance") or "unknown")
            in {"our_side", "both", "unknown"}
            and obligation.get("is_active", True)
        ]
        open_items = verified_open + needs_review
        return LegalReadinessSection(
            section_key="open_obligations",
            title="Open obligations",
            content=(
                f"{len(verified_open)} verified obligation(s) are active. "
                f"{len(needs_review)} suggested obligation(s) need lawyer review."
            ),
            items=[
                {
                    "description": item.get("description") or "-",
                    "due_date": item.get("due_date") or "-",
                    "party": item.get("responsible_party") or "-",
                    "review_status": item.get("review_status") or "-",
                    "lifecycle_status": item.get("lifecycle_status") or "-",
                }
                for item in open_items
            ],
            source_refs=[self._obligation_source_ref(item) for item in open_items],
            trust_state="unreviewed" if needs_review else "user_verified",
            warnings=(
                []
                if not needs_review
                else ["AI-suggested obligations are not trusted facts until reviewed."]
            ),
        )

    def _hearing_notes_section(
        self, timeline: list[dict[str, Any]]
    ) -> LegalReadinessSection:
        recent = self._recent_hearing_note_events(timeline)
        return LegalReadinessSection(
            section_key="post_hearing_notes",
            title="Post-hearing notes",
            content=f"{len(recent)} lawyer-captured hearing note(s).",
            items=[self._hearing_note_readiness_item(event) for event in recent],
            source_refs=[self._timeline_source_ref(event) for event in recent],
            trust_state="user_verified" if recent else "cannot_determine",
            warnings=[] if recent else ["No post-hearing notes have been captured."],
        )

    def _hearing_note_readiness_item(self, event: dict[str, Any]) -> dict[str, Any]:
        """Shape hearing notes for packet display without leaking internal row fields."""
        item = {
            "event_date": event.get("event_date"),
            "title": event.get("title") or event.get("event_type") or "Hearing",
            "description": event.get("description"),
            "hearing_note": event.get("hearing_note") or event.get("description"),
            "note_directions": event.get("note_directions") or [],
            "note_document_ids": event.get("note_document_ids") or [],
            "linked_document_ids": event.get("linked_document_ids") or [],
            "source_ref": self._timeline_source_ref(event),
        }
        return {
            key: value for key, value in item.items() if value not in (None, "", [])
        }

    def _recent_hearing_note_events(
        self, timeline: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        notes = [
            event
            for event in timeline
            if event.get("hearing_note")
            or event.get("event_type") in {"post_hearing_note", "hearing_outcome"}
        ]
        return sorted(
            notes,
            key=lambda event: (
                event.get("event_date") or "",
                event.get("created_at") or "",
            ),
            reverse=True,
        )[:3]
