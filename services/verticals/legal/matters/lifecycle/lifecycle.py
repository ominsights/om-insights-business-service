"""Legal matter lifecycle workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterLifecycleMixin:
    """Internal workflow slice mixed into LegalMatterService."""

    def list_matters(
        self,
        business_id: str,
        *,
        status: str | None,
        query_text: str | None,
        page: int,
        page_size: int,
        date_filter: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        next_date_from, next_date_to = self._matter_list_next_date_range(date_filter)
        matters, total = self.repository.list(
            business_id,
            status=status,
            query_text=query_text,
            next_date_from=next_date_from,
            next_date_to=next_date_to,
            page=page,
            page_size=page_size,
        )
        matters = self._with_change_signal_counts(business_id, matters)
        matters = self._with_obligation_summaries(business_id, matters)
        return (
            self._with_case_lifecycle_signals(business_id, matters, include_matter_graph=False),
            total,
        )

    def _with_obligation_summaries(self, business_id: str, matters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        matter_ids = [str(matter.get("matter_id") or "").strip() for matter in matters if matter.get("matter_id")]
        if not matter_ids:
            return matters

        today = datetime.now(timezone.utc).date()
        summaries = {matter_id: self._empty_obligation_summary() for matter_id in dict.fromkeys(matter_ids)}
        for obligation in self.action_repository.list_by_matters(
            business_id=business_id,
            matter_ids=matter_ids,
            include_dismissed=False,
        ):
            matter_id = str(obligation.get("matter_id") or "").strip()
            if matter_id not in summaries:
                continue
            summary = summaries[matter_id]
            review_status = str(obligation.get("review_status") or obligation.get("status") or "").lower()
            proof_status = str(obligation.get("proof_status") or "").lower()
            due_date = self._parse_date(obligation.get("due_date"))
            if review_status in {"verified", "edited"}:
                summary["confirmed"] += 1
                if due_date and due_date < today:
                    summary["confirmed_past_due"] += 1
            elif review_status in {"", "needs_review", "unreviewed", "cannot_determine"}:
                summary["candidates"] += 1
                if due_date and due_date < today:
                    summary["candidate_past_suggested"] += 1
            if proof_status in {"proof_linked", "proof_linked_unprocessed"} or obligation.get("proof_document_ids"):
                summary["proof_linked"] += 1

        return [
            {
                **matter,
                "obligation_summary": summary if any(summary.values()) else None,
            }
            for matter in matters
            for summary in [summaries.get(matter.get("matter_id")) or self._empty_obligation_summary()]
        ]

    def _empty_obligation_summary(self) -> dict[str, int]:
        return {
            "confirmed": 0,
            "candidates": 0,
            "confirmed_past_due": 0,
            "candidate_past_suggested": 0,
            "proof_linked": 0,
        }

    def _matter_list_next_date_range(
        self,
        date_filter: str | None,
        *,
        today: date | None = None,
    ) -> tuple[str | None, str | None]:
        if not date_filter:
            return None, None
        today = today or datetime.now(timezone.utc).date()
        if date_filter == "today":
            today_iso = today.isoformat()
            return today_iso, today_iso
        if date_filter == "week":
            return today.isoformat(), (today + timedelta(days=7)).isoformat()
        if date_filter == "this_month":
            return today.isoformat(), self._month_end(today).isoformat()
        if date_filter == "next_month":
            next_month_start = self._next_month_start(today)
            return (
                next_month_start.isoformat(),
                self._month_end(next_month_start).isoformat(),
            )
        return None, None

    def _next_month_start(self, day: date) -> date:
        if day.month == 12:
            return date(day.year + 1, 1, 1)
        return date(day.year, day.month + 1, 1)

    def _month_end(self, day: date) -> date:
        return self._next_month_start(day) - timedelta(days=1)

    def create_matter(self, business_id: str, payload: CreateLegalMatterRequest) -> dict[str, Any]:
        self._validate_user_supplied_representation_context(payload.representation_context)
        self._validate_active_cnr_uniqueness(business_id, payload.cnr_number)
        self._validate_links(
            business_id,
            linked_project_id=payload.linked_project_id,
            linked_document_ids=payload.linked_document_ids,
        )
        matter = self.repository.create(business_id, payload.model_dump(mode="json"))
        if matter.get("linked_document_ids"):
            self._record_matter_document_sources(business_id=business_id, matter=matter)
        if matter.get("notes"):
            self._record_matter_note_source(business_id=business_id, matter=matter)
        if self._counts_against_active_matter_limit(matter.get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter["matter_id"],
                delta=1,
                source="vertical_legal_matter_create",
            )
        return self._enrich_matter_for_detail(business_id, matter["matter_id"]) or matter

    def get_matter(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return None
        self._reconcile_matter_sources(business_id=business_id, matter=matter)
        matter = self.repository.find_by_id(business_id, matter_id) or matter
        matter = self._with_change_signal_counts(business_id, [matter])[0]
        matter = self._with_obligation_summaries(business_id, [matter])[0]
        matter = self._with_case_lifecycle_signals(business_id, [matter], include_matter_graph=True)[0]
        return self._with_matter_detail_display(business_id, [matter])[0]

    def update_matter(
        self,
        business_id: str,
        matter_id: str,
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        self._ensure_matter_editable(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        values = payload.model_dump(exclude_unset=True)
        if "representation_context" in values:
            self._validate_user_supplied_representation_context(values.get("representation_context"))
        if "cnr_number" in values:
            self._validate_active_cnr_uniqueness(
                business_id,
                values.get("cnr_number"),
                current_matter_id=matter_id,
            )
        if "linked_document_ids" in values:
            requested_links = self._document_links_for_requested_ids(
                current_matter or {},
                values.get("linked_document_ids") or [],
            )
            protected_links = self._workflow_document_links(business_id=business_id, matter_id=matter_id)
            merged_links = self._merge_document_links(requested_links, protected_links)
            values["linked_document_ids"] = [link.document_id for link in merged_links]
            values["linked_document_links"] = [link.model_dump(mode="json") for link in merged_links]
        self._validate_links(
            business_id,
            linked_project_id=values.get("linked_project_id"),
            linked_document_ids=values.get("linked_document_ids"),
        )
        updated_matter = self.repository.update(
            business_id,
            matter_id,
            values,
        )
        if updated_matter and "notes" in values:
            self._record_matter_note_source(business_id=business_id, matter=updated_matter)
        if updated_matter and "linked_document_ids" in values:
            self._record_matter_document_sources(business_id=business_id, matter=updated_matter)
        self._record_active_matter_transition(
            business_id=business_id,
            matter_id=matter_id,
            before=current_matter,
            after=updated_matter,
            source="vertical_legal_matter_status_update",
        )
        return self._enrich_matter_for_detail(business_id, matter_id) or updated_matter

    def _validate_user_supplied_representation_context(self, context: Any) -> None:
        """Keep provider-backed representation inside import confirm.

        Manual matters can still describe their represented party in
        `client_name/client_role/opponent_name`. A future explicit edit workflow
        can create validated representation context, but generic matter create or
        patch must not author this AI-facing lens.
        """

        if not context:
            return
        raise ValueError("Representation context can only be set through import confirmation.")

    def _validate_active_cnr_uniqueness(
        self,
        business_id: str,
        cnr_number: Any,
        *,
        current_matter_id: str | None = None,
    ) -> None:
        cnr_value = str(cnr_number or "").strip()
        if not cnr_value:
            return
        duplicate = self.repository.find_active_by_cnr(business_id, cnr_value)
        if duplicate and duplicate.get("matter_id") != current_matter_id:
            raise ValueError("An active Legal matter with this CNR already exists.")

    def delete_matter(self, business_id: str, matter_id: str) -> bool:
        """Hard-delete a matter and all its associated data."""
        self._ensure_matter_exists(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        matter = self.repository.hard_delete(business_id, matter_id)
        if not matter:
            return False

        cascade_deleted_counts = {"vertical_legal_matters": 1}

        # Store lightweight tombstone for 60-day dedup safety
        tombstone_created = False
        if matter.get("cnr_number"):
            self.repository.create_deletion_tombstone(business_id, matter)
            tombstone_created = True
        cascade_deleted_counts["vertical_legal_deleted_matters"] = int(tombstone_created)

        # Cascade hard-delete all associated data
        cascade_deleted_counts["vertical_legal_matter_timeline"] = self.timeline_repository.hard_delete_by_matter(
            business_id,
            matter_id,
        )
        cascade_deleted_counts["vertical_legal_action_ledger"] = self.action_repository.hard_delete_by_matter(
            business_id,
            matter_id,
        )
        cascade_deleted_counts["vertical_legal_change_signals"] = self.change_signal_repository.hard_delete_by_matter(
            business_id,
            matter_id,
        )
        cascade_deleted_counts["vertical_legal_court_snapshots"] = self.snapshot_repository.hard_delete_by_matter(
            business_id,
            matter_id,
        )
        cascade_deleted_counts["vertical_legal_readiness_packets"] = self.readiness_repository.hard_delete_by_matter(
            business_id,
            matter_id,
        )
        if self.matter_ai_summary_repository and hasattr(self.matter_ai_summary_repository, "hard_delete_by_matter"):
            cascade_deleted_counts["vertical_legal_matter_ai_summaries"] = (
                self.matter_ai_summary_repository.hard_delete_by_matter(business_id, matter_id)
            )
        if self.matter_source_ledger_repository and hasattr(
            self.matter_source_ledger_repository,
            "hard_delete_by_matter",
        ):
            cascade_deleted_counts["vertical_legal_matter_source_ledger"] = (
                self.matter_source_ledger_repository.hard_delete_by_matter(business_id, matter_id)
            )
        if self.legal_intelligence_repository and hasattr(self.legal_intelligence_repository, "hard_delete_by_matter"):
            cascade_deleted_counts["vertical_legal_intelligence_observations"] = (
                self.legal_intelligence_repository.hard_delete_by_matter(business_id, matter_id)
            )
        if self.legal_intelligence_judge_job_repository and hasattr(
            self.legal_intelligence_judge_job_repository,
            "hard_delete_by_matter",
        ):
            cascade_deleted_counts["vertical_legal_intelligence_judge_jobs"] = (
                self.legal_intelligence_judge_job_repository.hard_delete_by_matter(business_id, matter_id)
            )

        # Delete the matter's project and documents
        project_id = matter.get("linked_project_id")
        linked_project_document_count = None
        if project_id and self.project_service:
            if hasattr(self.document_repository, "find_by_project"):
                try:
                    linked_project_document_count = len(
                        self.document_repository.find_by_project(project_id, business_id)
                    )
                except Exception as exc:
                    logger.warning(
                        "legal_matter_project_document_count_failed",
                        business_id=business_id,
                        matter_id=matter_id,
                        project_id=project_id,
                        error=str(exc),
                    )
            try:
                project_deleted = self.project_service.delete_project(project_id, business_id)
                cascade_deleted_counts["projects"] = int(bool(project_deleted))
            except Exception as exc:
                logger.warning(
                    "legal_matter_project_delete_failed",
                    business_id=business_id,
                    matter_id=matter_id,
                    project_id=project_id,
                    error=str(exc),
                )

        if self._counts_against_active_matter_limit((current_matter or {}).get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=-1,
                source="vertical_legal_matter_delete",
            )

        logger.info(
            "Legal matter hard-deleted",
            component="LegalMatterService",
            operation="delete_matter",
            business_id=business_id,
            matter_id=matter_id,
            cnr_number=matter.get("cnr_number"),
            linked_project_id=project_id,
            linked_project_document_count=linked_project_document_count,
            cascade_deleted_counts=cascade_deleted_counts,
        )
        return True

    def link_documents(
        self,
        business_id: str,
        matter_id: str,
        payload: LinkLegalMatterDocumentsRequest,
    ) -> dict[str, Any]:
        self._ensure_matter_editable(business_id, matter_id)
        linked_documents = self._merge_document_links(
            payload.normalized_links(),
            self._workflow_document_links(business_id=business_id, matter_id=matter_id),
        )
        self._validate_documents_for_matter_link(
            business_id,
            [link.document_id for link in linked_documents],
        )
        matter = self.repository.link_documents(
            business_id,
            matter_id,
            linked_documents,
        )
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )
        self._record_matter_document_sources(business_id=business_id, matter=matter)
        return self._enrich_matter_for_detail(business_id, matter_id) or matter

    def _validate_links(
        self,
        business_id: str,
        *,
        linked_project_id: str | None,
        linked_document_ids: list[str] | None,
    ) -> None:
        if linked_project_id:
            project = self.project_repository.find_by_id(linked_project_id, business_id)
            if not project:
                raise ValueError("Linked project was not found for this business")

        for document_id in linked_document_ids or []:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                raise ValueError(f"Linked document was not found: {document_id}")

    def _validate_documents_for_matter_link(
        self,
        business_id: str,
        linked_document_ids: list[str],
    ) -> None:
        for document_id in linked_document_ids:
            document = self.document_repository.find_by_id(document_id, business_id)
            if not document:
                raise LegalProviderError(
                    code="LEGAL_LINKED_DOCUMENT_NOT_FOUND",
                    message="Linked document was not found for this business",
                    provider="legal",
                    status_code=404,
                )

    def _ensure_matter_exists(self, business_id: str, matter_id: str) -> None:
        self._get_matter_or_raise(business_id, matter_id)

    def _ensure_matter_editable(self, business_id: str, matter_id: str) -> None:
        matter = self._get_matter_or_raise(business_id, matter_id)
        if matter.get("status") == "inactive_over_limit":
            raise LegalProviderError(
                code="LEGAL_MATTER_INACTIVE_OVER_LIMIT",
                message="This matter is read-only because it is inactive under the current plan.",
                provider="legal",
                status_code=403,
            )

    def _get_matter_or_raise(self, business_id: str, matter_id: str) -> dict[str, Any]:
        matter = self.repository.find_by_id(business_id, matter_id)
        if matter:
            return matter
        raise LegalProviderError(
            code="LEGAL_MATTER_NOT_FOUND",
            message="Legal matter not found",
            provider="legal",
            status_code=404,
        )

    def _enrich_matter_for_detail(
        self,
        business_id: str,
        matter_id: str,
        *,
        include_matter_graph: bool = False,
    ) -> dict[str, Any] | None:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter = self._with_change_signal_counts(business_id, [matter])[0]
        matter = self._with_obligation_summaries(business_id, [matter])[0]
        matter = self._with_case_lifecycle_signals(
            business_id,
            [matter],
            include_matter_graph=include_matter_graph,
        )[0]
        return self._with_matter_detail_display(business_id, [matter])[0]

    def _with_matter_detail_display(self, business_id: str, matters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        enriched: list[dict[str, Any]] = []
        for matter in matters:
            matter_id = str(matter.get("matter_id") or "").strip()
            timeline_events: list[dict[str, Any]] = []
            latest_readiness_packet: dict[str, Any] | None = None
            if matter_id:
                timeline_events = self.timeline_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter_id,
                )
                latest_readiness_packet = self.readiness_repository.find_latest(business_id, matter_id)
            enriched.append(
                {
                    **matter,
                    "primary_action": build_matter_detail_primary_action(
                        matter,
                        timeline_events=timeline_events,
                        latest_readiness_packet=latest_readiness_packet,
                    ),
                    "summary_line": build_matter_detail_summary_line(matter),
                }
            )
        return enriched

    def _matter_alert(
        self,
        matter: dict[str, Any],
        *,
        alert_id: str,
        alert_type: str,
        title: str,
        message: str,
        priority: int,
    ) -> dict[str, Any]:
        return {
            "id": alert_id,
            "type": alert_type,
            "title": title,
            "message": message,
            "actionLabel": "Open matter",
            "actionRoute": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
            "timestamp": str(matter.get("next_date") or matter.get("updated_at") or ""),
            "icon": "!",
            "_priority": priority,
        }

    def _ensure_matter_project(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> str | None:
        project_id = matter.get("linked_project_id")
        if project_id:
            return str(project_id)
        if not self.project_service:
            logger.warning(
                "Legal matter project service is unavailable",
                component="LegalMatterService",
                operation="ensure_matter_project",
                business_id=business_id,
                matter_id=matter.get("matter_id"),
            )
            return None

        cnr_number = matter.get("cnr_number")
        if cnr_number:
            existing_matter = self.repository.find_project_by_cnr(business_id, cnr_number)
            if existing_matter:
                project_id = str(existing_matter["linked_project_id"])
                if self._project_exists(business_id, project_id):
                    updated = self.repository.update(
                        business_id,
                        matter["matter_id"],
                        {"linked_project_id": project_id},
                    )
                    if updated:
                        matter.update(updated)
                    return project_id

        project = self.project_service.create_project(
            business_id=business_id,
            name=self._matter_project_name(matter),
            description="Document home for this legal matter.",
            tags=["legal", "matter", "court-data"],
            is_default=False,
        )
        project_id = str(project["project_id"])
        updated = self.repository.update(
            business_id,
            matter["matter_id"],
            {"linked_project_id": project_id},
        )
        if updated:
            matter.update(updated)
        logger.info(
            "Created legal matter project",
            component="LegalMatterService",
            operation="ensure_matter_project",
            business_id=business_id,
            matter_id=matter.get("matter_id"),
            project_id=project_id,
        )
        return project_id

    def _project_exists(self, business_id: str, project_id: str) -> bool:
        if not self.project_repository or not hasattr(self.project_repository, "find_by_id"):
            return True
        return bool(self.project_repository.find_by_id(project_id, business_id))

    def _matter_project_name(self, matter: dict[str, Any]) -> str:
        title = str(matter.get("title") or "Legal matter").strip()
        cnr_number = str(matter.get("cnr_number") or "").strip()
        name = f"{title} — {cnr_number}" if cnr_number else title
        return self._clip(name, 120)

    def _record_active_matter_delta(
        self,
        *,
        business_id: str,
        matter_id: str,
        delta: int,
        source: str,
        idempotency_key: str | None = None,
    ) -> None:
        if not self.resource_counter_service:
            return
        self.resource_counter_service.record_delta(
            business_id=business_id,
            resource="active_matters",
            delta=delta,
            source=source,
            idempotency_key=idempotency_key or f"{source}:{matter_id}",
            metadata={"matter_id": matter_id},
        )

    def _record_active_matter_transition(
        self,
        *,
        business_id: str,
        matter_id: str,
        before: dict[str, Any] | None,
        after: dict[str, Any] | None,
        source: str,
    ) -> None:
        if not before or not after:
            return
        before_counts = self._counts_against_active_matter_limit(before.get("status"))
        after_counts = self._counts_against_active_matter_limit(after.get("status"))
        if before_counts == after_counts:
            return
        transition_key = f"{before.get('status')}->{after.get('status')}:{after.get('updated_at') or uuid4()}"
        self._record_active_matter_delta(
            business_id=business_id,
            matter_id=matter_id,
            delta=1 if after_counts else -1,
            source=source,
            idempotency_key=f"{source}:{matter_id}:{transition_key}",
        )

    def _repair_active_matter_count(self, *, business_id: str, source: str) -> None:
        if not self.resource_counter_service or not hasattr(self.resource_counter_service, "repair_count"):
            return
        if not hasattr(self.repository, "count_active_matters_by_statuses"):
            return
        statuses = tuple(status for status in ("active", "stayed") if self._counts_against_active_matter_limit(status))
        self.resource_counter_service.repair_count(
            business_id=business_id,
            resource="active_matters",
            count=self.repository.count_active_matters_by_statuses(business_id, statuses),
            source=source,
        )

    @staticmethod
    def _counts_against_active_matter_limit(status: str | None) -> bool:
        return counts_against_active_matter_limit(status)

    def _court_provider(self) -> LegalCourtDataProvider:
        if not self.court_data_provider:
            raise LegalProviderError(
                code="LEGAL_PROVIDER_NOT_CONFIGURED",
                message="Court data provider is not configured",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=503,
            )
        return self.court_data_provider
