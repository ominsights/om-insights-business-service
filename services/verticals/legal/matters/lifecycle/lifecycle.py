"""Legal matter lifecycle workflow methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from models.verticals.legal.fingerprints import stable_hash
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
        return (
            self._with_case_lifecycle_signals(business_id, matters, include_matter_graph=False),
            total,
        )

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
        if matter.get("linked_document_ids") and self._matter_document_sources_need_reconcile(
            business_id=business_id,
            matter=matter,
        ):
            self._record_matter_document_sources(business_id=business_id, matter=matter)
            matter = self.repository.find_by_id(business_id, matter_id) or matter
        matter = self._with_change_signal_counts(business_id, [matter])[0]
        return self._with_case_lifecycle_signals(business_id, [matter], include_matter_graph=False)[0]

    def update_matter(
        self,
        business_id: str,
        matter_id: str,
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        self._ensure_matter_editable(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        values = payload.model_dump(exclude_unset=True)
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

    def delete_matter(self, business_id: str, matter_id: str) -> bool:
        """Hard-delete a matter and all its associated data."""
        self._ensure_matter_exists(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        matter = self.repository.hard_delete(business_id, matter_id)
        if not matter:
            return False

        # Store lightweight tombstone for 60-day dedup safety
        if matter.get("cnr_number"):
            self.repository.create_deletion_tombstone(business_id, matter)

        # Cascade hard-delete all associated data
        self.timeline_repository.hard_delete_by_matter(business_id, matter_id)
        self.action_repository.hard_delete_by_matter(business_id, matter_id)
        self.change_signal_repository.hard_delete_by_matter(business_id, matter_id)
        self.snapshot_repository.hard_delete_by_matter(business_id, matter_id)
        self.readiness_repository.hard_delete_by_matter(business_id, matter_id)
        if self.matter_ai_summary_repository and hasattr(self.matter_ai_summary_repository, "hard_delete_by_matter"):
            self.matter_ai_summary_repository.hard_delete_by_matter(business_id, matter_id)
        if self.matter_source_ledger_repository and hasattr(
            self.matter_source_ledger_repository,
            "hard_delete_by_matter",
        ):
            self.matter_source_ledger_repository.hard_delete_by_matter(business_id, matter_id)

        # Delete the matter's project and documents
        project_id = matter.get("linked_project_id")
        if project_id and self.project_service:
            try:
                self.project_service.delete_project(project_id, business_id)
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

    def _record_matter_document_sources(self, *, business_id: str, matter: dict[str, Any]) -> None:
        if not self.matter_source_ledger_repository:
            return
        active_document_links = self._active_document_source_links(business_id=business_id, matter=matter)
        active_document_ids = [link.document_id for link in active_document_links]
        active_roles = {
            link.document_id: link.role.value if hasattr(link.role, "value") else str(link.role)
            for link in active_document_links
        }
        documents = self.document_repository.find_by_ids(
            business_id,
            active_document_ids,
        )
        for document in documents:
            document_id = str(document.get("document_id") or "").strip()
            if not document_id:
                continue
            link = {"document_id": document_id, "role": active_roles.get(document_id) or "other"}
            title = self._matter_document_source_title(document, document_id)
            source_hash = self._matter_document_source_hash(
                document_id=document_id,
                document=document,
                link=link,
                title=title,
            )
            self.matter_source_ledger_repository.upsert_entry(
                business_id=business_id,
                matter_id=matter["matter_id"],
                source_type="uploaded_document",
                source_id=document_id,
                source_role=link.get("role") or "other",
                title=title,
                source_hash=source_hash,
                metadata={"status": document.get("status"), "project_id": matter.get("linked_project_id")},
            )
        if hasattr(self.matter_source_ledger_repository, "mark_missing_sources_deleted"):
            self.matter_source_ledger_repository.mark_missing_sources_deleted(
                business_id=business_id,
                matter_id=matter["matter_id"],
                source_type="uploaded_document",
                active_source_ids=active_document_ids,
            )
        self._refresh_summary_delta_counter(business_id=business_id, matter=matter)

    def _matter_document_sources_need_reconcile(self, *, business_id: str, matter: dict[str, Any]) -> bool:
        if not self.matter_source_ledger_repository:
            return False
        active_document_links = self._active_document_source_links(business_id=business_id, matter=matter)
        active_document_ids = [link.document_id for link in active_document_links]
        active_roles = {
            link.document_id: link.role.value if hasattr(link.role, "value") else str(link.role)
            for link in active_document_links
        }
        documents = self.document_repository.find_by_ids(business_id, active_document_ids)
        documents_by_id = {str(document.get("document_id") or ""): document for document in documents}
        ledger_entries = self.matter_source_ledger_repository.list_for_matter(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        uploaded_entries = {
            str(entry.get("source_id") or ""): entry
            for entry in ledger_entries
            if entry.get("source_type") == "uploaded_document"
        }
        active_ids = set(active_document_ids)
        if any(source_id and source_id not in active_ids for source_id in uploaded_entries):
            return True
        for document_id in active_document_ids:
            document = documents_by_id.get(document_id)
            if not document:
                continue
            link = {"document_id": document_id, "role": active_roles.get(document_id) or "other"}
            title = self._matter_document_source_title(document, document_id)
            expected_hash = self._matter_document_source_hash(
                document_id=document_id,
                document=document,
                link=link,
                title=title,
            )
            existing = uploaded_entries.get(document_id)
            if not existing:
                return True
            if existing.get("source_hash") != expected_hash:
                return True
            if str(existing.get("source_role") or "other") != str(link.get("role") or "other"):
                return True
            if str(existing.get("title") or "") != title:
                return True
        return False

    def _active_document_source_links(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
    ) -> list[LegalMatterDocumentLink]:
        matter_links = [
            LegalMatterDocumentLink(
                document_id=str(link.get("document_id") or ""),
                role=link.get("role") or LegalMatterDocumentRole.other,
            )
            for link in matter.get("linked_document_links") or []
            if link.get("document_id")
        ]
        if not matter_links:
            matter_links = self._document_links_for_requested_ids(matter, matter.get("linked_document_ids") or [])
        workflow_links = self._workflow_document_links(
            business_id=business_id,
            matter_id=str(matter.get("matter_id") or ""),
        )
        return self._merge_document_links(matter_links, workflow_links)

    def _workflow_document_links(self, *, business_id: str, matter_id: str) -> list[LegalMatterDocumentLink]:
        if not matter_id:
            return []
        links: list[LegalMatterDocumentLink] = []
        for event in self.timeline_repository.list_by_matter(business_id=business_id, matter_id=matter_id):
            for document_id in event.get("linked_document_ids") or [event.get("linked_document_id")]:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.order,
                        )
                    )
            for document_id in event.get("note_document_ids") or []:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.note,
                        )
                    )
        for obligation in self.action_repository.list_by_matter(business_id=business_id, matter_id=matter_id):
            for document_id in obligation.get("proof_document_ids") or []:
                if document_id:
                    links.append(
                        LegalMatterDocumentLink(
                            document_id=str(document_id),
                            role=LegalMatterDocumentRole.evidence,
                        )
                    )
        return links

    @staticmethod
    def _merge_document_links(
        primary_links: list[LegalMatterDocumentLink],
        protected_links: list[LegalMatterDocumentLink],
    ) -> list[LegalMatterDocumentLink]:
        merged: dict[str, LegalMatterDocumentLink] = {}
        for link in [*primary_links, *protected_links]:
            document_id = str(link.document_id or "").strip()
            if not document_id or document_id in merged:
                continue
            merged[document_id] = LegalMatterDocumentLink(document_id=document_id, role=link.role)
        return list(merged.values())

    @staticmethod
    def _document_links_for_requested_ids(
        current_matter: dict[str, Any],
        document_ids: list[str],
    ) -> list[LegalMatterDocumentLink]:
        current_roles = {
            str(link.get("document_id") or ""): link.get("role") or LegalMatterDocumentRole.other
            for link in current_matter.get("linked_document_links") or []
            if link.get("document_id")
        }
        return [
            LegalMatterDocumentLink(
                document_id=str(document_id),
                role=current_roles.get(str(document_id), LegalMatterDocumentRole.other),
            )
            for document_id in document_ids
            if document_id
        ]

    @staticmethod
    def _matter_document_source_title(document: dict[str, Any], document_id: str) -> str:
        return str(
            document.get("title")
            or document.get("filename")
            or document.get("original_filename")
            or document_id
        )

    @staticmethod
    def _matter_document_source_hash(
        *,
        document_id: str,
        document: dict[str, Any],
        link: dict[str, Any],
        title: str,
    ) -> str:
        return stable_hash(
            {
                "document_id": document_id,
                "status": document.get("status"),
                "title": title,
                "role": link.get("role"),
            }
        )

    def _record_matter_note_source(self, *, business_id: str, matter: dict[str, Any]) -> None:
        if not self.matter_source_ledger_repository:
            return
        notes = str(matter.get("notes") or "").strip()
        if not notes:
            marker = f"matter:{matter['matter_id']}:notes"
            if hasattr(self.matter_source_ledger_repository, "mark_deleted"):
                self.matter_source_ledger_repository.mark_deleted(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                    source_type="lawyer_note",
                    source_id=marker,
                )
            self._refresh_summary_delta_counter(business_id=business_id, matter=matter)
            return
        self.matter_source_ledger_repository.upsert_entry(
            business_id=business_id,
            matter_id=matter["matter_id"],
            source_type="lawyer_note",
            source_id=f"matter:{matter['matter_id']}:notes",
            title="Matter notes",
            source_hash=stable_hash({"notes": notes}),
            metadata={"char_count": len(notes), "text_excerpt": notes[:4000]},
        )
        self._refresh_summary_delta_counter(business_id=business_id, matter=matter)

    def _refresh_summary_delta_counter(self, *, business_id: str, matter: dict[str, Any]) -> None:
        if not self.matter_ai_summary_repository:
            return
        latest = self.matter_ai_summary_repository.find_latest_completed(
            business_id=business_id,
            matter_id=matter["matter_id"],
        )
        if not latest:
            return
        packet = self._build_matter_source_packet(business_id=business_id, matter=matter, base_summary=latest)
        source_delta = packet.get("source_delta") or {}
        count = self._source_delta_count(source_delta)
        self.repository.mark_summary_delta(
            business_id,
            matter["matter_id"],
            pending_count=count,
            status="has_delta" if count else "clean",
        )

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
        return self._with_case_lifecycle_signals(
            business_id,
            [matter],
            include_matter_graph=include_matter_graph,
        )[0]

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
