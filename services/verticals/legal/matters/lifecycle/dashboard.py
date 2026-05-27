"""Legal matter dashboard workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterDashboardMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def get_dashboard_summary(self, business_id: str) -> dict[str, Any]:
        """Return the server-owned morning dashboard summary for Legal."""
        as_of = datetime.now(timezone.utc)
        today = as_of.date()
        matters, total = self.repository.list_for_dashboard(business_id)
        matters = self._with_change_signal_counts(business_id, matters)
        matter_ids = [matter["matter_id"] for matter in matters]
        obligations = self.action_repository.list_by_matters(
            business_id=business_id,
            matter_ids=matter_ids,
        )
        timelines = self.timeline_repository.list_by_matters(
            business_id=business_id,
            matter_ids=matter_ids,
        )
        obligations_by_matter = self._group_by_matter_id(obligations)
        timelines_by_matter = self._group_by_matter_id(timelines)
        matters = [
            {
                **matter,
                "case_lifecycle": build_case_lifecycle_signal(
                    matter,
                    timeline=timelines_by_matter.get(matter["matter_id"], []),
                    obligations=obligations_by_matter.get(matter["matter_id"], []),
                    today=today,
                ).model_dump(mode="json"),
            }
            for matter in matters
        ]
        matters_by_id = {matter["matter_id"]: matter for matter in matters}
        active_matters = [matter for matter in matters if self._dashboard_lifecycle_state(matter) == "active"]
        today_matters = sorted(
            [matter for matter in active_matters if self._parse_date(matter.get("next_date")) == today],
            key=lambda matter: (
                matter.get("court_name") or "",
                matter.get("title") or "",
            ),
        )
        stale_listing_matters = sorted(
            [
                matter
                for matter in active_matters
                if (next_date := self._parse_date(matter.get("next_date"))) and next_date < today
            ],
            key=lambda matter: (
                matter.get("next_date") or "9999-12-31",
                matter.get("title") or "",
            ),
        )
        week_end = today + timedelta(days=7)
        this_week_matters = sorted(
            [
                matter
                for matter in active_matters
                if (next_date := self._parse_date(matter.get("next_date"))) and today < next_date <= week_end
            ],
            key=lambda matter: (
                matter.get("next_date") or "9999-12-31",
                matter.get("title") or "",
            ),
        )
        upcoming_matters = sorted(
            [
                matter
                for matter in active_matters
                if (next_date := self._parse_date(matter.get("next_date"))) and next_date > today
            ],
            key=lambda matter: (
                matter.get("next_date") or "9999-12-31",
                matter.get("title") or "",
            ),
        )
        overdue_obligations = [
            obligation for obligation in obligations if self._is_dashboard_overdue_obligation(obligation, today=today)
        ]
        overdue_obligations.sort(
            key=lambda obligation: (
                obligation.get("due_date") or "9999-12-31",
                -self._priority_rank(obligation.get("priority")),
                obligation.get("created_at") or "",
            )
        )
        unreviewed_obligations = [
            obligation for obligation in obligations if self._is_dashboard_unreviewed_obligation(obligation)
        ]
        unreviewed_obligations.sort(
            key=lambda obligation: (
                -self._priority_rank(obligation.get("priority")),
                obligation.get("due_date") or "9999-12-31",
                obligation.get("created_at") or "",
            )
        )
        court_update_matters = sorted(
            [matter for matter in matters if (matter.get("unreviewed_change_signal_count") or 0) > 0],
            key=lambda matter: (
                matter.get("unreviewed_change_signal_count") or 0,
                self._parse_datetime(matter.get("latest_change_signal_at"))
                or datetime.min.replace(tzinfo=timezone.utc),
            ),
            reverse=True,
        )
        summary = LegalDashboardSummaryResponse(
            as_of=as_of,
            matter_count=total,
            summarized_matter_count=len(matters),
            active_matter_count=len(active_matters),
            disposed_needing_action_count=sum(
                1 for matter in matters if self._lifecycle_needs_dashboard_attention(matter)
            ),
            today=[self._dashboard_matter_summary(matter, action_label="Prepare") for matter in today_matters[:10]],
            this_week=[
                self._dashboard_matter_summary(matter, action_label="Prepare") for matter in this_week_matters[:10]
            ],
            upcoming=[
                self._dashboard_matter_summary(matter, action_label="Prepare") for matter in upcoming_matters[:10]
            ],
            stale_listings=[
                self._dashboard_matter_summary(matter, action_label="Sync") for matter in stale_listing_matters[:10]
            ],
            overdue_obligations=[
                self._dashboard_obligation_summary(
                    obligation,
                    matter=matters_by_id.get(obligation.get("matter_id") or ""),
                    today=today,
                )
                for obligation in overdue_obligations[:10]
                if matters_by_id.get(obligation.get("matter_id") or "")
            ],
            unreviewed_obligations=[
                self._dashboard_obligation_summary(
                    obligation,
                    matter=matters_by_id.get(obligation.get("matter_id") or ""),
                    today=today,
                )
                for obligation in unreviewed_obligations[:10]
                if matters_by_id.get(obligation.get("matter_id") or "")
            ],
            court_updates=[
                self._dashboard_matter_summary(matter, action_label="Review updates")
                for matter in court_update_matters[:10]
            ],
            stale_listing_count=len(stale_listing_matters),
            overdue_obligation_count=len(overdue_obligations),
            unreviewed_count=len(unreviewed_obligations),
            court_updates_count=sum(matter.get("unreviewed_change_signal_count") or 0 for matter in matters),
            coverage_gaps=self._dashboard_coverage_gaps(
                business_id=business_id,
                active_matters=active_matters,
                obligations=obligations,
            ),
            last_activity_at=self._dashboard_last_activity_at(matters, obligations),
        )
        return summary.model_dump(mode="json")

    def list_dashboard_attention(self, business_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Return legal matter attention records normalized for the Shell dashboard."""
        summary = self.get_dashboard_summary(business_id)
        alerts: list[dict[str, Any]] = []

        for item in summary.get("overdue_obligations", []):
            alerts.append(
                {
                    "id": f"legal:obligation:{item.get('action_id') or item.get('matter_id')}:overdue",
                    "type": "deadline",
                    "title": "Overdue court direction",
                    "message": (f"{item.get('lawyer_action') or item.get('description')} ({item.get('matter_title')})"),
                    "actionLabel": "Open matter",
                    "actionRoute": f"/my/business/vertical/legal/matters/{item['matter_id']}",
                    "timestamp": str(item.get("due_date") or summary.get("as_of") or ""),
                    "icon": "!",
                    "_priority": 0,
                }
            )

        for matter in summary.get("today", []):
            alerts.append(
                {
                    "id": f"legal:matter:{matter['matter_id']}:today",
                    "type": "deadline",
                    "title": "Matter listed today",
                    "message": f"{matter.get('title', 'Matter')} is listed today. Prepare the file before court.",
                    "actionLabel": "Prepare",
                    "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
                    "timestamp": str(matter.get("next_date") or summary.get("as_of") or ""),
                    "icon": "calendar",
                    "_priority": 5,
                }
            )

        for matter in summary.get("stale_listings", []):
            listed_date = matter.get("next_date") or summary.get("as_of") or ""
            alerts.append(
                {
                    "id": f"legal:matter:{matter['matter_id']}:stale-listing",
                    "type": "warning",
                    "title": "Matter has past listed date",
                    "message": (
                        f"{matter.get('title', 'Matter')} still shows {listed_date}. "
                        "Sync before relying on the next court date."
                    ),
                    "actionLabel": "Sync matter",
                    "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
                    "timestamp": str(listed_date),
                    "icon": "!",
                    "_priority": 10,
                }
            )

        for matter in summary.get("court_updates", []):
            alerts.append(
                {
                    "id": f"legal:matter:{matter['matter_id']}:changes",
                    "type": "info",
                    "title": "Matter has court updates",
                    "message": f"{matter.get('title', 'Matter')} has court updates waiting for review.",
                    "actionLabel": "Review updates",
                    "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
                    "timestamp": str(matter.get("last_synced_at") or summary.get("as_of") or ""),
                    "icon": "i",
                    "_priority": 20,
                }
            )

        alerts.sort(key=lambda item: (item.pop("_priority", 99), item["timestamp"]))
        return alerts[: max(1, min(limit, 10))]

    def _group_by_matter_id(self, rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            matter_id = str(row.get("matter_id") or "")
            if matter_id:
                grouped.setdefault(matter_id, []).append(row)
        return grouped

    def _dashboard_lifecycle_state(self, matter: dict[str, Any]) -> str:
        lifecycle = matter.get("case_lifecycle") if isinstance(matter.get("case_lifecycle"), dict) else {}
        state = str(lifecycle.get("state") or "").strip().lower()
        if state:
            return state
        return normalize_court_status(matter.get("status"))

    def _lifecycle_needs_dashboard_attention(self, matter: dict[str, Any]) -> bool:
        lifecycle = matter.get("case_lifecycle") if isinstance(matter.get("case_lifecycle"), dict) else {}
        state = str(lifecycle.get("state") or "").strip().lower()
        if state in {"abated", "transferred"}:
            return True
        if state != "disposed":
            return False
        return lifecycle.get("deadline_status") == "upcoming" or lifecycle.get("urgency") == "critical"

    def _dashboard_matter_summary(
        self,
        matter: dict[str, Any],
        *,
        action_label: str,
    ) -> LegalDashboardMatterSummary:
        lifecycle_state = self._dashboard_lifecycle_state(matter)
        return LegalDashboardMatterSummary(
            matter_id=matter["matter_id"],
            title=matter.get("title") or "Matter",
            court_name=matter.get("court_name"),
            cnr_number=matter.get("cnr_number"),
            next_date=matter.get("next_date"),
            hearing_purpose=self._dashboard_hearing_purpose(matter),
            status=matter.get("status"),
            sync_status=matter.get("sync_status"),
            lifecycle_state=(
                lifecycle_state
                if lifecycle_state
                in {
                    "active",
                    "disposed",
                    "stayed",
                    "abated",
                    "transferred",
                    "unknown",
                }
                else "unknown"
            ),
            action_label=action_label,
            last_synced_at=self._parse_datetime(matter.get("last_synced_at")),
        )

    def _dashboard_hearing_purpose(self, matter: dict[str, Any]) -> str | None:
        for field in ("current_purpose", "court_stage", "last_business_text"):
            value = self._dashboard_purpose_value(matter.get(field))
            if value:
                return value
        return None

    def _dashboard_purpose_value(self, value: Any) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        if text.lower() in {"active", "pending", "disposed", "dismissed", "stayed", "unknown", "not available"}:
            return None
        if len(text) > 120:
            return f"{text[:117].rstrip()}..."
        return text

    def _dashboard_obligation_summary(
        self,
        obligation: dict[str, Any],
        *,
        matter: dict[str, Any] | None,
        today: date,
    ) -> LegalDashboardObligationSummary:
        due_date = self._parse_date(obligation.get("due_date"))
        return LegalDashboardObligationSummary(
            action_id=obligation.get("action_id"),
            matter_id=obligation.get("matter_id") or "",
            matter_title=(matter or {}).get("title") or "Matter",
            description=obligation.get("description") or "Court direction",
            lawyer_action=obligation.get("lawyer_action"),
            due_date=due_date.isoformat() if due_date else None,
            days_overdue=((today - due_date).days if due_date and due_date < today else None),
            priority=obligation.get("priority"),
            relevance=self._dashboard_relevance(obligation),
        )

    def _dashboard_relevance(self, obligation: dict[str, Any]) -> str:
        value = str(obligation.get("relevance") or LegalObligationRelevance.unknown.value).strip().lower()
        if value in {
            LegalObligationRelevance.our_side.value,
            LegalObligationRelevance.opponent_side.value,
            LegalObligationRelevance.both.value,
            LegalObligationRelevance.unknown.value,
        }:
            return value
        return LegalObligationRelevance.unknown.value

    def _is_dashboard_overdue_obligation(self, obligation: dict[str, Any], *, today: date) -> bool:
        due_date = self._parse_date(obligation.get("due_date"))
        return bool(
            due_date
            and due_date < today
            and self._is_dashboard_verified_obligation(obligation)
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
        )

    def _is_dashboard_unreviewed_obligation(self, obligation: dict[str, Any]) -> bool:
        review_status = str(obligation.get("review_status") or obligation.get("status") or "").lower()
        return (
            review_status in {"", "needs_review", "unreviewed", "cannot_determine"}
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
            and self._is_dashboard_actionable_suggestion(obligation)
        )

    def _is_dashboard_actionable_suggestion(self, obligation: dict[str, Any]) -> bool:
        action_type = str(obligation.get("action_type") or "").strip().lower()
        if action_type != "imported_order_review":
            return True
        priority = str(obligation.get("priority") or "").strip().lower()
        return bool(
            obligation.get("due_date")
            or obligation.get("lawyer_action")
            or obligation.get("proof_required")
            or priority in {"high", "critical"}
        )

    def _is_dashboard_verified_obligation(self, obligation: dict[str, Any]) -> bool:
        review_status = str(obligation.get("review_status") or obligation.get("status") or "").lower()
        return review_status in {
            "accepted",
            "approved",
            "verified",
            "reviewed",
            "edited",
        }

    def _is_dashboard_open_obligation(self, obligation: dict[str, Any]) -> bool:
        return str(obligation.get("lifecycle_status") or "open").lower() in {
            "open",
            "in_progress",
        }

    def _is_dashboard_lawyer_relevant(self, obligation: dict[str, Any]) -> bool:
        return self._dashboard_relevance(obligation) != LegalObligationRelevance.opponent_side.value

    def _priority_rank(self, value: Any) -> int:
        priority = str(value or "").lower()
        if priority == "high":
            return 3
        if priority == "medium":
            return 2
        return 1

    def _dashboard_coverage_gaps(
        self,
        *,
        business_id: str,
        active_matters: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
    ) -> LegalDashboardCoverageGaps:
        order_document_ids: list[str] = []
        matters_without_order_pdf = 0
        for matter in active_matters:
            matter_order_ids = [
                link.get("document_id")
                for link in matter.get("linked_document_links") or []
                if link.get("role") == LegalMatterDocumentRole.order.value and link.get("document_id")
            ]
            if not matter_order_ids:
                matters_without_order_pdf += 1
            order_document_ids.extend(matter_order_ids)
        documents = {
            document.get("document_id"): document
            for document in self.document_repository.find_by_ids(business_id, order_document_ids)
        }
        processed_order_pdfs = 0
        for document_id in dict.fromkeys(order_document_ids):
            status = str((documents.get(document_id) or {}).get("status") or "").lower()
            if status in {"processed", "completed"}:
                processed_order_pdfs += 1
        linked_order_pdfs = len(list(dict.fromkeys(order_document_ids)))
        obligations_without_proof = sum(
            1
            for obligation in obligations
            if self._is_dashboard_verified_obligation(obligation)
            and self._is_dashboard_open_obligation(obligation)
            and self._is_dashboard_lawyer_relevant(obligation)
            and obligation.get("proof_required")
            and not obligation.get("proof_document_ids")
        )
        return LegalDashboardCoverageGaps(
            matters_without_order_pdf=matters_without_order_pdf,
            linked_order_pdfs=linked_order_pdfs,
            processed_order_pdfs=processed_order_pdfs,
            unprocessed_order_pdfs=max(linked_order_pdfs - processed_order_pdfs, 0),
            obligations_without_proof=obligations_without_proof,
        )

    def _dashboard_last_activity_at(
        self,
        matters: list[dict[str, Any]],
        obligations: list[dict[str, Any]],
    ) -> datetime | None:
        candidates: list[datetime] = []
        for item in [*matters, *obligations]:
            for field in (
                "latest_change_signal_at",
                "updated_at",
                "last_synced_at",
                "created_at",
            ):
                parsed = self._parse_datetime(item.get(field))
                if parsed:
                    candidates.append(parsed)
        return max(candidates) if candidates else None
