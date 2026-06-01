"""Legal matter scope workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterScopeMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def get_matter_document_scope(self, business_id: str, matter_id: str) -> list[str]:
        """Return exact document IDs CE/MCP may use for this matter-scoped operation."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        return [
            link.document_id
            for link in self._active_document_source_links(business_id=business_id, matter=matter)
        ]

    def build_matter_record_ask_context(self, business_id: str, matter_id: str) -> dict[str, Any]:
        """Return the bounded, prompt-visible context for Matter Record Ask V1."""

        matter = self._get_matter_or_raise(business_id, matter_id)
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        change_signals = reviewable_change_signals_for_matter(
            matter,
            self.change_signal_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            ),
        )
        lifecycle = build_case_lifecycle_signal(
            matter,
            timeline=timeline,
            obligations=obligations,
        )
        all_document_ids = [
            link.document_id
            for link in self._active_document_source_links(business_id=business_id, matter=matter)
        ]
        document_ids, skipped_document_ids = self._ready_document_ids_for_extraction(
            business_id=business_id,
            document_ids=all_document_ids,
        )
        recent_events = self._matter_ask_recent_events(timeline)
        checked_directions = self._matter_ask_checked_directions(obligations)
        source_coverage = {
            "linked_document_count": len(document_ids),
            "skipped_unready_document_count": len(skipped_document_ids),
            "timeline_event_count": len(timeline),
            "checked_direction_count": len(checked_directions),
            "pending_court_update_count": len(
                [signal for signal in change_signals if signal.get("is_new_since_last_review") is True]
            ),
        }
        source_blocks: list[dict[str, Any]] = []
        detail_block = self._matter_ask_detail_block(matter, lifecycle)
        if detail_block:
            source_blocks.append(detail_block)
        pending_updates = self._matter_ask_pending_court_updates(change_signals)
        if pending_updates:
            source_blocks.append(
                self._matter_ask_source_block(
                    source_type="record_events",
                    label="Pending checked court updates",
                    lines=[f"- {item}" for item in pending_updates],
                    count=len(pending_updates),
                )
            )
        if recent_events:
            source_blocks.append(
                self._matter_ask_source_block(
                    source_type="record_events",
                    label="Court timeline",
                    lines=[
                        f"- {event['event_date'] or 'Date not set'}: {event['summary']}"
                        for event in recent_events
                    ],
                    count=len(recent_events),
                )
            )
        if checked_directions:
            source_blocks.append(
                self._matter_ask_source_block(
                    source_type="record_actions",
                    label="Checked directions",
                    lines=[f"- {direction['summary']}" for direction in checked_directions],
                    count=len(checked_directions),
                )
            )
        if document_ids or skipped_document_ids:
            source_blocks.append(
                self._matter_ask_source_block(
                    source_type="record_documents",
                    label="Linked matter documents",
                    lines=self._matter_ask_document_lines(document_ids, skipped_document_ids),
                    count=len(document_ids) or len(skipped_document_ids),
                )
            )
        summary_block = self._matter_ask_summary_block(
            business_id=business_id,
            matter_id=matter_id,
        )
        if summary_block:
            source_blocks.append(summary_block)

        return {
            "matter_id": matter_id,
            "document_ids": document_ids,
            "source_blocks": source_blocks,
            "source_coverage": source_coverage,
            "matter": {
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "case_type": matter.get("case_type"),
                "case_number": matter.get("case_number"),
                "cnr_number": matter.get("cnr_number"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "representation_context": matter.get("representation_context"),
                "petitioners": matter.get("petitioners") or [],
                "respondents": matter.get("respondents") or [],
                "next_date": matter.get("next_date"),
                "limitation_date": matter.get("limitation_date"),
                "case_lifecycle": lifecycle.model_dump(mode="json"),
            },
        }

    def derive_token_budget(self, plan_code: PlanCode | str, action: str) -> int:
        plan_value = plan_code.value if isinstance(plan_code, PlanCode) else str(plan_code or "").lower()
        return LEGAL_AI_TOKEN_BUDGETS.get(
            plan_value,
            LEGAL_AI_TOKEN_BUDGETS[PlanCode.FREE.value],
        ).get(action, 4000)

    def _legal_extraction_context(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        document_ids: list[str],
    ) -> dict[str, Any]:
        matter_id = matter["matter_id"]
        timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        return {
            "matter": {
                "matter_id": matter_id,
                "title": matter.get("title"),
                "court_name": matter.get("court_name"),
                "case_type": matter.get("case_type"),
                "case_number": matter.get("case_number"),
                "cnr_number": matter.get("cnr_number"),
                "linked_project_id": matter.get("linked_project_id"),
                "client_role": matter.get("client_role"),
                "client_name": matter.get("client_name"),
                "opponent_name": matter.get("opponent_name"),
                "representation_context": matter.get("representation_context"),
                "petitioners": matter.get("petitioners") or [],
                "respondents": matter.get("respondents") or [],
                "next_date": matter.get("next_date"),
                "limitation_date": matter.get("limitation_date"),
            },
            "document_ids": document_ids,
            "timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "next_hearing_date": event.get("next_hearing_date"),
                    "source_type": event.get("source_type"),
                    "source_ref": event.get("source_ref"),
                    "source_order_id": event.get("source_order_id"),
                    "source_order_ids": event.get("source_order_ids") or [],
                    "linked_document_id": event.get("linked_document_id"),
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "importance": event.get("importance") or "normal",
                    "context_reasons": event.get("context_reasons") or [],
                    "review_state": event.get("review_state"),
                    "trust_state": event.get("trust_state"),
                }
                for event in timeline[-30:]
            ],
            "critical_timeline_events": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                    "importance": event.get("importance"),
                    "context_reasons": event.get("context_reasons") or [],
                }
                for event in timeline
                if event.get("importance") in {"important", "critical"}
            ][-15:],
            "hearing_notes": [
                {
                    "event_id": event.get("event_id"),
                    "event_date": event.get("event_date"),
                    "title": event.get("title"),
                    "description": event.get("description"),
                    "hearing_note": event.get("hearing_note"),
                    "note_directions": event.get("note_directions") or [],
                    "note_document_ids": event.get("note_document_ids") or [],
                    "linked_document_ids": event.get("linked_document_ids") or [],
                }
                for event in timeline
                if event.get("hearing_note")
                or event.get("source_type") in {"lawyer_note", "user_manual"}
                or event.get("event_type") in {"hearing_outcome", "post_hearing_note"}
            ][-10:],
            "existing_obligations": [
                {
                    "action_id": obligation.get("action_id"),
                    "action_type": obligation.get("action_type"),
                    "description": obligation.get("description"),
                    "responsible_party": obligation.get("responsible_party"),
                    "due_date": obligation.get("due_date"),
                    "review_status": obligation.get("review_status"),
                    "lifecycle_status": obligation.get("lifecycle_status"),
                    "relevance": obligation.get("relevance"),
                    "source_event_id": obligation.get("source_event_id"),
                    "source_order_id": obligation.get("source_order_id"),
                    "source_document_id": obligation.get("source_document_id"),
                    "proof_document_ids": obligation.get("proof_document_ids") or [],
                    "priority": obligation.get("priority"),
                    "trust_state": obligation.get("trust_state"),
                }
                for obligation in obligations[-50:]
            ],
        }

    def _matter_ask_checked_directions(self, obligations: list[dict[str, Any]]) -> list[dict[str, str | None]]:
        checked = [
            obligation
            for obligation in obligations
            if obligation.get("review_status") in {"verified", "edited"}
            and obligation.get("is_active", True)
            and obligation.get("lifecycle_status", "open") in {"open", "in_progress"}
        ]
        ordered = sorted(
            checked,
            key=lambda obligation: (
                str(obligation.get("due_date") or "9999-12-31"),
                str(obligation.get("created_at") or ""),
            ),
        )
        results: list[dict[str, str | None]] = []
        for obligation in ordered[:5]:
            text = self._truncate_text(
                obligation.get("lawyer_action") or obligation.get("description"),
                80,
            )
            if not text:
                continue
            due_date = obligation.get("due_date")
            results.append(
                {
                    "summary": f"{text} (due {due_date})" if due_date else text,
                }
            )
        return results

    def _matter_ask_detail_block(self, matter: dict[str, Any], lifecycle: Any) -> dict[str, Any] | None:
        """Build factual matter details for record-scoped Ask AI answers."""

        lines: list[str] = []
        self._append_matter_fact(lines, "Matter", matter.get("title"))
        self._append_matter_fact(lines, "CNR", matter.get("cnr_number"))
        self._append_matter_fact(lines, "Case number", matter.get("case_number"))
        self._append_matter_fact(lines, "Case type", matter.get("case_type"))
        self._append_matter_fact(lines, "Court", matter.get("court_name"))
        self._append_matter_fact(lines, "Client", matter.get("client_name"))
        self._append_matter_fact(lines, "Client role", matter.get("client_role"))
        self._append_matter_fact(lines, "Opponent display name", matter.get("opponent_name"))
        representation = matter.get("representation_context") or {}
        if isinstance(representation, dict):
            represented = representation.get("represented_parties") or []
            if represented:
                labels = [
                    f"{'P' if item.get('side') == 'petitioner' else 'R'}{item.get('ordinal')}: {item.get('name')}"
                    for item in represented
                    if isinstance(item, dict) and item.get("name")
                ]
                if labels:
                    self._append_matter_fact(lines, "Represented parties", "; ".join(labels))
            if representation.get("status") and representation.get("status") != "confirmed":
                self._append_matter_fact(lines, "Representation status", representation.get("status"))
        self._append_matter_fact(lines, "Provider listed date", matter.get("next_date"))
        self._append_matter_fact(lines, "Limitation date", matter.get("limitation_date"))
        self._append_matter_fact(lines, "Lifecycle status", getattr(lifecycle, "state", None))
        self._append_matter_fact(lines, "Next action", getattr(lifecycle, "next_action", None))
        notes = self._matter_ask_clip(matter.get("notes"), 600)
        if notes:
            lines.append(f"Lawyer notes: {notes}")
        lines.extend(self._numbered_party_lines("Petitioners", matter.get("petitioners") or []))
        lines.extend(self._numbered_party_lines("Respondents", matter.get("respondents") or []))
        if not lines:
            return None
        return self._matter_ask_source_block(
            source_type="record_details",
            label="Matter details",
            lines=lines,
            count=1,
        )

    def _matter_ask_summary_block(self, *, business_id: str, matter_id: str) -> dict[str, Any] | None:
        """Build a compact record-summary block from the latest completed brief.

        The intelligence brief is useful working memory, but it is not the
        source of court truth. Keep the block provenance explicit so CE can use
        it as orientation while still preferring record details/timeline for
        current factual questions.
        """

        repository = getattr(self, "matter_ai_summary_repository", None)
        if repository is None:
            return None
        latest = repository.find_latest_completed(business_id=business_id, matter_id=matter_id)
        if not latest:
            return None
        sections = latest.get("summary_sections") if isinstance(latest.get("summary_sections"), dict) else {}
        if not sections:
            return None
        lines: list[str] = [
            "AI-generated intelligence brief summary. Treat as working orientation; "
            "court facts, timeline, and linked evidence remain authoritative.",
        ]
        self._append_matter_fact(lines, "Brief generated at", latest.get("completed_at"))
        change_summary = latest.get("brief_change_summary")
        if isinstance(change_summary, dict):
            self._append_matter_fact(lines, "Brief change headline", change_summary.get("headline"))
        for label, key, limit in (
            ("Case overview", "case_overview", 350),
            ("Current status", "current_status", 350),
            ("Key issues", "key_issues", 500),
            ("Risk flags", "risk_flags", 350),
            ("Lawyer attention points", "lawyer_attention_points", 350),
        ):
            text = self._matter_ask_summary_value(sections.get(key), limit=limit)
            if text:
                lines.append(f"{label}: {text}")
        if len(lines) <= 1:
            return None
        return self._matter_ask_source_block(
            source_type="record_summary",
            label="Latest intelligence brief",
            lines=lines,
            count=1,
        )

    def _matter_ask_summary_value(self, value: Any, *, limit: int) -> str:
        """Normalize a summary section without inventing missing legal meaning."""

        if value in (None, "", [], {}):
            return ""
        if isinstance(value, str):
            return self._matter_ask_clip(value, limit) or ""
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        except TypeError:
            text = str(value)
        return self._matter_ask_clip(text, limit) or ""

    def _matter_ask_recent_events(self, timeline: list[dict[str, Any]]) -> list[dict[str, str | None]]:
        """Return capped event lines for record-scoped Ask AI working memory."""

        ordered = sorted(
            timeline,
            key=lambda event: (
                str(event.get("event_date") or ""),
                str(event.get("created_at") or ""),
            ),
            reverse=True,
        )
        events: list[dict[str, str | None]] = []
        for event in ordered[:3]:
            summary = self._matter_ask_clip(
                event.get("hearing_note")
                or event.get("description")
                or event.get("business")
                or event.get("title")
                or event.get("event_type"),
                140,
            )
            if not summary:
                continue
            directions = [
                self._matter_ask_clip(direction, 90)
                for direction in (event.get("note_directions") or [])[:3]
                if self._matter_ask_clip(direction, 90)
            ]
            if directions:
                summary = f"{summary}; directions captured: {'; '.join(directions)}"
            if event.get("next_hearing_date"):
                summary = f"{summary}; next date captured: {event.get('next_hearing_date')}"
            title = self._matter_ask_clip(event.get("title") or event.get("event_type"), 32)
            events.append(
                {
                    "event_date": event.get("event_date"),
                    "summary": (f"{title}: {summary}" if title and title != summary else summary),
                }
            )
        return events

    def _matter_ask_pending_court_updates(self, change_signals: list[dict[str, Any]]) -> list[str]:
        """Return neutral checked-update lines without exposing source ids."""

        pending = [
            signal
            for signal in change_signals
            if signal.get("is_new_since_last_review") is True
        ]
        pending.sort(key=lambda signal: str(signal.get("detected_at") or ""), reverse=True)
        updates: list[str] = []
        for signal in pending[:3]:
            title = self._matter_ask_clip(signal.get("title") or signal.get("change_kind"), 90)
            description = self._matter_ask_clip(signal.get("description"), 140)
            action_hint = self._matter_ask_clip(signal.get("action_hint"), 120)
            pieces = [piece for piece in [title, description, action_hint] if piece]
            if pieces:
                updates.append(" | ".join(pieces))
        return updates

    @staticmethod
    def _matter_ask_source_block(
        *,
        source_type: str,
        label: str,
        lines: list[str],
        count: int,
    ) -> dict[str, Any]:
        """Return one generic record-context source block."""

        return {
            "source_type": source_type,
            "label": label,
            "content": "\n".join(line for line in lines if str(line or "").strip()),
            "count": max(1, count),
        }

    @staticmethod
    def _append_matter_fact(lines: list[str], label: str, value: Any) -> None:
        text = str(value or "").strip()
        if text:
            lines.append(f"{label}: {text}")

    @staticmethod
    def _numbered_party_lines(label: str, values: list[Any], *, limit: int = 12) -> list[str]:
        names = [str(value or "").strip() for value in values if str(value or "").strip()]
        if not names:
            return []
        lines = [f"{label}:"]
        lines.extend(f"{index}. {name[:240]}" for index, name in enumerate(names[:limit], start=1))
        if len(names) > limit:
            lines.append(f"... {len(names) - limit} more")
        return lines

    @staticmethod
    def _matter_ask_document_lines(document_ids: list[str], skipped_document_ids: list[str]) -> list[str]:
        if document_ids:
            label = "document" if len(document_ids) == 1 else "documents"
            lines = [f"{len(document_ids)} retrieval-ready linked {label} available."]
        else:
            lines = []
        if skipped_document_ids:
            label = "document is" if len(skipped_document_ids) == 1 else "documents are"
            lines.append(f"{len(skipped_document_ids)} linked {label} still processing or unavailable.")
        return lines

    @staticmethod
    def _matter_ask_clip(value: Any, max_length: int) -> str | None:
        text = " ".join(str(value or "").split())
        if not text:
            return None
        if len(text) <= max_length:
            return text
        return f"{text[: max_length - 3].rstrip()}..."
