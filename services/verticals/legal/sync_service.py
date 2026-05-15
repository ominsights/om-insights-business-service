"""Manual court-data refresh and diffing for legal matters."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from adapters.verticals.legal.contracts import LegalCourtDataProvider
from adapters.verticals.legal.exceptions import LegalProviderError
from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalCourtOrderDraft,
    LegalMatterCheckUpdatesResponse,
    LegalMatterImportDraft,
    LegalObligationCandidateDraft,
    LegalOrderPdfStatus,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    normalize_court_status,
)
from repositories.verticals.legal.repositories import (
    LegalActionLedgerRepository,
    LegalChangeSignalRepository,
    LegalCourtImportRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.verticals.legal.observability import (
    log_provider_failure,
    log_provider_snapshot,
    stable_log_id,
)
from services.verticals.legal.policies.case_lifecycle import build_case_lifecycle_signal
from services.verticals.legal.policies.court_practitioner_signals import (
    status_text_as_proceeding_stage,
)


class LegalMatterSyncService:
    """Checks provider data on demand and records reviewable deltas."""

    def __init__(
        self,
        matter_repository: LegalMatterRepository,
        import_repository: LegalCourtImportRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
        change_signal_repository: LegalChangeSignalRepository,
        court_data_provider: LegalCourtDataProvider | None,
    ):
        self.matter_repository = matter_repository
        self.import_repository = import_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository
        self.change_signal_repository = change_signal_repository
        self.court_data_provider = court_data_provider

    async def check_for_updates(
        self,
        *,
        business_id: str,
        matter_id: str,
        request_id: str,
    ) -> LegalMatterCheckUpdatesResponse:
        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        cnr_number = matter.get("cnr_number")
        if not cnr_number:
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="no_cnr",
            )
            return self._empty_response(
                status="no_cnr",
                message="A CNR is required to check court updates.",
                matter=updated_matter or matter,
            )
        if not self.court_data_provider:
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="provider_unavailable",
            )
            return self._empty_response(
                status="provider_unavailable",
                message="Court data provider is not configured.",
                matter=updated_matter or matter,
                warning=LegalProviderWarning(
                    code="LEGAL_PROVIDER_NOT_CONFIGURED",
                    message="Court data provider is not configured",
                    field="provider",
                    trust_state=LegalProviderTrustState.cannot_determine,
                ),
            )

        try:
            result = await self.court_data_provider.refresh_case(
                str(cnr_number),
                request_id=request_id,
                include_raw=True,
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_refresh_provider_failed",
                business_id=business_id,
                matter_id=matter_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="case_refresh",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code == "LEGAL_PROVIDER_NOT_FOUND":
                return await self._request_missing_case_refresh(
                    business_id=business_id,
                    matter_id=matter_id,
                    matter=matter,
                    cnr_number=str(cnr_number),
                    request_id=request_id,
                    warning=exc,
                )
            updated_matter = self.matter_repository.mark_checked(
                business_id,
                matter_id,
                sync_status="provider_unavailable",
            )
            return self._empty_response(
                status="provider_unavailable",
                message=exc.message,
                matter=updated_matter or matter,
                warning=LegalProviderWarning(
                    code=exc.code,
                    message=exc.message,
                    field="provider",
                    trust_state=LegalProviderTrustState.cannot_determine,
                ),
            )

        fresh_matter = result["matter"]
        warnings = result.get("warnings") or []
        orders = result.get("orders") or []
        timeline_events = result.get("timeline_events") or []
        obligation_candidates = self._candidate_obligations_for_orders(orders)
        normalized_payload = {
            "matter": self._dump_model(fresh_matter),
            "timeline_events": [self._timeline_doc(event) for event in timeline_events],
            "orders": [self._dump_model(order) for order in orders],
            "obligation_candidates": [
                self._action_doc_from_obligation(candidate)
                for candidate in obligation_candidates
            ],
            "change_signals": [],
        }

        snapshot_model = result["snapshot"]
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh",
            provider_request_id=self._snapshot_value(
                snapshot_model, "provider_request_id"
            ),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=self._snapshot_value(snapshot_model, "raw_payload"),
            normalized_payload=normalized_payload,
            warnings=[self._dump_model(warning) for warning in warnings],
        )
        snapshot_id = snapshot["snapshot_id"]

        existing_timeline = self.timeline_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        existing_obligations = self.action_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        existing_signals = self.change_signal_repository.list_by_matter(
            business_id=business_id,
            matter_id=matter_id,
        )
        new_pdf_available_count = self._new_pdf_available_count(
            existing_obligations, orders
        )

        new_timeline_docs = self._new_timeline_docs(existing_timeline, timeline_events)
        created_timeline = self.timeline_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            events=new_timeline_docs,
        )

        new_obligation_docs = self._new_obligation_docs(
            existing_obligations, obligation_candidates
        )
        created_obligations = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            actions=new_obligation_docs,
        )
        fresh_status = self._matter_status_from_import(fresh_matter.status)
        lifecycle_matter = {
            **matter,
            "status": fresh_status or matter.get("status"),
            "next_date": self._safe_date(fresh_matter.next_date),
        }
        lifecycle = build_case_lifecycle_signal(
            lifecycle_matter,
            timeline=[*existing_timeline, *created_timeline],
            obligations=[*existing_obligations, *created_obligations],
        )

        change_docs = self._change_signal_docs(
            matter=matter,
            fresh_matter=fresh_matter,
            provider_status=fresh_status,
            created_timeline_count=len(created_timeline),
            created_obligation_count=len(created_obligations),
            warnings=warnings,
            snapshot_id=snapshot_id,
            existing_signals=existing_signals,
            new_pdf_available_count=new_pdf_available_count,
        )
        created_signals = self.change_signal_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            changes=change_docs,
        )

        provider_state = self._provider_state_update(
            fresh_matter,
            provider_status=fresh_status,
        )
        matter_state_changed = self._matter_state_changed(matter, provider_state)
        changed = bool(
            created_timeline
            or created_obligations
            or created_signals
            or matter_state_changed
        )
        updated_matter = self.matter_repository.mark_checked(
            business_id,
            matter_id,
            sync_status="changes_found" if changed else "no_changes",
            snapshot_id=snapshot_id,
            provider_state=provider_state,
        )
        if updated_matter:
            updated_matter["case_lifecycle"] = lifecycle.model_dump(mode="json")
        checked_at = datetime.now(timezone.utc)
        log_provider_snapshot(
            operation="legal_refresh_snapshot_stored",
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "timeline_event_count": len(timeline_events),
                "order_count": len(orders),
                "obligation_candidate_count": len(obligation_candidates),
                "created_timeline_count": len(created_timeline),
                "created_obligation_count": len(created_obligations),
                "created_change_signal_count": len(created_signals),
                "changed": changed,
            },
        )

        return LegalMatterCheckUpdatesResponse(
            status="changes_found" if changed else "no_changes",
            message=(
                "New court activity was detected."
                if changed
                else "No new court activity found."
            ),
            checked_at=checked_at,
            matter=updated_matter or matter,
            snapshot_id=snapshot_id,
            created_timeline_count=len(created_timeline),
            created_obligation_count=len(created_obligations),
            created_change_signal_count=len(created_signals),
            changed=changed,
            warnings=warnings,
        )

    async def _request_missing_case_refresh(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        cnr_number: str,
        request_id: str,
        warning: LegalProviderError,
    ) -> LegalMatterCheckUpdatesResponse:
        refresh_result = await self.court_data_provider.request_case_refresh(
            cnr_number,
            request_id=f"{request_id}-missing-refresh",
            include_raw=True,
        )
        snapshot_model = refresh_result.get("snapshot")
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh_request",
            provider_request_id=self._snapshot_value(
                snapshot_model, "provider_request_id"
            ),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=self._snapshot_value(snapshot_model, "raw_payload"),
            normalized_payload={
                "status": "refresh_requested",
                "cnr_number": cnr_number.strip().upper(),
                "retry_after_seconds": refresh_result.get("retry_after_seconds") or 10,
            },
            warnings=[
                self._dump_model(item) for item in refresh_result.get("warnings") or []
            ],
            status="refresh_requested",
        )
        log_provider_snapshot(
            operation="legal_refresh_request_snapshot_stored",
            business_id=business_id,
            matter_id=matter_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="case_refresh_request",
            request_id=f"{request_id}-missing-refresh",
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "refresh_requested": True,
                "retry_after_seconds": refresh_result.get("retry_after_seconds") or 10,
            },
        )
        updated_matter = self.matter_repository.mark_checked(
            business_id,
            matter_id,
            sync_status="refresh_requested",
            snapshot_id=snapshot["snapshot_id"],
        )
        return self._empty_response(
            status="refresh_requested",
            message="Court record is being refreshed. Try checking again in 10-30 seconds.",
            matter=updated_matter or matter,
            warning=LegalProviderWarning(
                code=warning.code,
                message=warning.message,
                field="provider",
                trust_state=LegalProviderTrustState.cannot_determine,
            ),
        )

    def _empty_response(
        self,
        *,
        status: str,
        message: str,
        matter: dict[str, Any],
        warning: LegalProviderWarning | None = None,
    ) -> LegalMatterCheckUpdatesResponse:
        checked_at = matter.get("last_synced_at")
        if not isinstance(checked_at, datetime):
            checked_at = datetime.now(timezone.utc)
        return LegalMatterCheckUpdatesResponse(
            status=status,
            message=message,
            checked_at=checked_at,
            matter=matter,
            changed=False,
            warnings=[warning] if warning else [],
        )

    def _new_timeline_docs(
        self,
        existing_timeline: list[dict[str, Any]],
        timeline_events: list[LegalTimelineEventDraft],
    ) -> list[dict[str, Any]]:
        existing_by_ref: dict[str, dict[str, Any]] = {}
        existing_by_identity: dict[str, dict[str, Any]] = {}
        existing_by_date: dict[str, dict[str, Any]] = {}
        for event in existing_timeline:
            if event.get("source_ref"):
                existing_by_ref[str(event["source_ref"])] = event
            identity_key = self._timeline_identity_key(event)
            if identity_key:
                existing_by_identity.setdefault(identity_key, event)
            if event.get("event_date"):
                existing_by_date.setdefault(str(event["event_date"]), event)

        docs: list[dict[str, Any]] = []
        for event in timeline_events:
            event_doc = self._timeline_doc(event)
            existing_event = (
                existing_by_ref.get(str(event_doc.get("source_ref") or ""))
                or existing_by_identity.get(self._timeline_identity_key(event_doc))
                or existing_by_date.get(str(event_doc.get("event_date") or ""))
            )
            if existing_event:
                if self._should_enrich_timeline_entry(existing_event, event_doc):
                    enriched = self._enrich_existing_timeline_entry(
                        existing_event, event_doc
                    )
                    if enriched:
                        if enriched.get("source_ref"):
                            existing_by_ref[str(enriched["source_ref"])] = enriched
                        enriched_identity_key = self._timeline_identity_key(enriched)
                        if enriched_identity_key:
                            existing_by_identity[enriched_identity_key] = enriched
                        if enriched.get("event_date"):
                            existing_by_date[str(enriched["event_date"])] = enriched
                continue
            if event_doc.get("source_ref"):
                existing_by_ref[str(event_doc["source_ref"])] = event_doc
            identity_key = self._timeline_identity_key(event_doc)
            if identity_key:
                existing_by_identity[identity_key] = event_doc
            if event_doc.get("event_date"):
                existing_by_date[str(event_doc["event_date"])] = event_doc
            docs.append(event_doc)
        return docs

    def _should_enrich_timeline_entry(
        self, existing: dict[str, Any], fresh: dict[str, Any]
    ) -> bool:
        """Check if the existing timeline entry should be updated with richer data."""
        existing_desc = str(existing.get("description") or "").strip()
        fresh_desc = str(fresh.get("description") or "").strip()
        existing_title = str(existing.get("title") or "").strip().lower()
        fresh_title = str(fresh.get("title") or "").strip().lower()
        if (
            fresh_desc
            and len(fresh_desc) > len(existing_desc)
            and fresh_desc != existing_desc
        ):
            return True
        if fresh.get("next_hearing_date") and not existing.get("next_hearing_date"):
            return True
        if (
            fresh_title
            and fresh_title != "court hearing"
            and existing_title in {"", "court hearing"}
        ):
            return True
        return False

    def _enrich_existing_timeline_entry(
        self, existing: dict[str, Any], fresh: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update an existing timeline entry with richer description from fresh data."""
        event_id = existing.get("event_id")
        business_id = existing.get("business_id")
        matter_id = existing.get("matter_id")
        if not event_id or not business_id or not matter_id:
            return None
        updates: dict[str, Any] = {}
        if fresh.get("description") and len(str(fresh["description"])) > len(
            str(existing.get("description") or "")
        ):
            updates["description"] = fresh["description"]
        if fresh.get("next_hearing_date") and not existing.get("next_hearing_date"):
            updates["next_hearing_date"] = fresh["next_hearing_date"]
        if (
            fresh.get("title")
            and fresh["title"] != "Court hearing"
            and existing.get("title") == "Court hearing"
        ):
            updates["title"] = fresh["title"]
        if fresh.get("source_ref") and str(existing.get("source_ref") or "").startswith(
            "hearing_history["
        ):
            updates["source_ref"] = fresh["source_ref"]
        if not updates:
            return None
        return self.timeline_repository.update_event_fields(
            business_id=business_id,
            matter_id=matter_id,
            event_id=event_id,
            updates=updates,
        )

    def _new_obligation_docs(
        self,
        existing_obligations: list[dict[str, Any]],
        candidates: list[LegalObligationCandidateDraft],
    ) -> list[dict[str, Any]]:
        existing_order_keys = {
            obligation.get("source_order_id") or obligation.get("source_ref")
            for obligation in existing_obligations
        }
        docs: list[dict[str, Any]] = []
        for candidate in candidates:
            key = candidate.source_order_id or candidate.source_ref
            if key and key in existing_order_keys:
                continue
            if key:
                existing_order_keys.add(key)
            docs.append(self._action_doc_from_obligation(candidate))
        return docs

    def _change_signal_docs(
        self,
        *,
        matter: dict[str, Any],
        fresh_matter: LegalMatterImportDraft,
        provider_status: str | None,
        created_timeline_count: int,
        created_obligation_count: int,
        warnings: list[LegalProviderWarning],
        snapshot_id: str,
        existing_signals: list[dict[str, Any]],
        new_pdf_available_count: int = 0,
    ) -> list[dict[str, Any]]:
        detected_at = datetime.now(timezone.utc)
        candidates: list[LegalChangeSignalDraft] = []
        fresh_status = provider_status or self._matter_status_from_import(
            fresh_matter.status
        )
        fresh_stage = self._fresh_court_stage(fresh_matter)
        fresh_purpose = self._fresh_current_purpose(fresh_matter)
        provider_next_date = self._safe_date(fresh_matter.next_date)
        # Don't compare court lifecycle facts against local workspace lifecycle
        # states; that creates trust-breaking "status changed" signals.
        stored_status = matter.get("status")
        should_compare_status = stored_status not in {"archived", "inactive_over_limit"}
        comparable_stored_status = (
            self._canonical_stored_status(stored_status)
            if should_compare_status
            else stored_status
        )
        self._append_field_change(
            candidates,
            change_kind="next_date_changed",
            title="Next hearing date changed",
            field_label="next hearing date",
            previous_value=matter.get("next_date"),
            new_value=provider_next_date,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:next_date",
        )
        if not provider_next_date and matter.get("next_date"):
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="next_date_cleared",
                    title="Next hearing date not reported",
                    description=(
                        "Provider no longer reports a next hearing date. "
                        "Refresh again before relying on hearing-prep facts."
                    ),
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:next_date",
                    previous_value=matter.get("next_date"),
                    new_value=None,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if should_compare_status:
            self._append_field_change(
                candidates,
                change_kind="status_changed",
                title="Case status changed",
                field_label="case status",
                previous_value=comparable_stored_status,
                new_value=fresh_status,
                detected_at=detected_at,
                source_ref=f"refresh:{snapshot_id}:status",
            )
        self._append_field_change(
            candidates,
            change_kind="stage_changed",
            title="Case stage changed",
            field_label="case stage",
            previous_value=matter.get("court_stage"),
            new_value=fresh_stage,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:stage",
        )
        if self._normalized_text(fresh_purpose) != self._normalized_text(fresh_stage):
            self._append_field_change(
                candidates,
                change_kind="purpose_changed",
                title="Hearing purpose changed",
                field_label="hearing purpose",
                previous_value=matter.get("current_purpose"),
                new_value=fresh_purpose,
                detected_at=detected_at,
                source_ref=f"refresh:{snapshot_id}:purpose",
            )
        self._append_field_change(
            candidates,
            change_kind="last_hearing_changed",
            title="Last hearing updated",
            field_label="last hearing date",
            previous_value=matter.get("last_hearing_date"),
            new_value=self._safe_date(fresh_matter.last_hearing_date),
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:last-hearing",
        )
        self._append_field_change(
            candidates,
            change_kind="last_business_changed",
            title="Court business updated",
            field_label="latest court business",
            previous_value=matter.get("last_business_text"),
            new_value=fresh_matter.last_business_text,
            detected_at=detected_at,
            source_ref=f"refresh:{snapshot_id}:last-business",
        )
        if self._list_changed(matter.get("judges"), fresh_matter.judges):
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="bench_changed",
                    title="Bench changed",
                    description="Provider now reports a different judge or bench.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:bench",
                    previous_value=matter.get("judges") or [],
                    new_value=fresh_matter.judges,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )

        if created_timeline_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_timeline_events",
                    title="New hearing history found",
                    description=f"{created_timeline_count} new timeline event(s) were found in court data.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:timeline",
                    previous_value=0,
                    new_value=created_timeline_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if created_obligation_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_order_records",
                    title="New order records found",
                    description=f"{created_obligation_count} new order review candidate(s) were created.",
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:orders",
                    previous_value=0,
                    new_value=created_obligation_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )
        if new_pdf_available_count:
            candidates.append(
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="new_order_pdf_available",
                    title="New order PDF available",
                    description=(
                        f"{new_pdf_available_count} existing order PDF link(s) are now available from court data."
                    ),
                    detected_at=detected_at,
                    source_type="provider",
                    source_ref=f"refresh:{snapshot_id}:order-pdfs",
                    previous_value=0,
                    new_value=new_pdf_available_count,
                    trust_state=LegalProviderTrustState.provider_verified,
                )
            )

        existing_keys = {
            self._signal_duplicate_key(
                signal.get("change_kind"), signal.get("new_value")
            )
            for signal in existing_signals
            if signal.get("is_new_since_last_review")
        }
        docs: list[dict[str, Any]] = []
        for signal in candidates:
            key = self._signal_duplicate_key(signal.change_kind, signal.new_value)
            if key in existing_keys:
                continue
            existing_keys.add(key)
            docs.append(self._change_doc(signal))
        return docs

    def _provider_state_update(
        self,
        fresh_matter: LegalMatterImportDraft,
        *,
        provider_status: str | None = None,
    ) -> dict[str, Any]:
        status = provider_status or self._matter_status_from_import(fresh_matter.status)
        updates: dict[str, Any] = {}
        if status:
            updates["status"] = status
        provider_next_date = self._safe_date(fresh_matter.next_date)
        if provider_next_date or fresh_matter.next_date is None:
            updates["next_date"] = provider_next_date
            updates["next_date_source"] = LegalProviderSource.ecourts_india.value
        fresh_stage = self._fresh_court_stage(fresh_matter)
        fresh_purpose = self._fresh_current_purpose(fresh_matter)
        optional_fields = {
            "case_type_full": fresh_matter.case_type_full,
            "registration_number": fresh_matter.registration_number,
            "court_stage": fresh_stage,
            "current_purpose": fresh_purpose,
            "last_hearing_date": self._safe_date(fresh_matter.last_hearing_date),
            "last_business_text": fresh_matter.last_business_text,
            "provider_data_modified_at": fresh_matter.provider_data_modified_at,
            "registration_date": self._safe_date(fresh_matter.registration_date),
            "decision_date": self._safe_date(fresh_matter.decision_date),
            "first_hearing_date": self._safe_date(fresh_matter.first_hearing_date),
            "case_duration_days": fresh_matter.case_duration_days,
            "hearing_count": fresh_matter.hearing_count,
            "order_count": fresh_matter.order_count,
            "district": fresh_matter.district,
            "state": fresh_matter.state,
            "judges": fresh_matter.judges,
            "advocates": fresh_matter.advocates,
            "respondent_advocates": fresh_matter.respondent_advocates,
            "acts_sections": fresh_matter.acts_sections,
        }
        for key, value in optional_fields.items():
            if value not in (None, "", []):
                updates[key] = value
        return updates

    def _fresh_court_stage(self, fresh_matter: LegalMatterImportDraft) -> str | None:
        return fresh_matter.stage or status_text_as_proceeding_stage(
            fresh_matter.status
        )

    def _fresh_current_purpose(
        self, fresh_matter: LegalMatterImportDraft
    ) -> str | None:
        return fresh_matter.current_purpose or self._fresh_court_stage(fresh_matter)

    def _matter_state_changed(
        self, matter: dict[str, Any], provider_state: dict[str, Any]
    ) -> bool:
        if "status" in provider_state:
            stored_status = matter.get("status")
            if stored_status not in {"archived", "inactive_over_limit"}:
                if self._canonical_stored_status(stored_status) != str(
                    provider_state.get("status") or ""
                ):
                    return True
        if "next_date" in provider_state and str(matter.get("next_date") or "") != str(
            provider_state.get("next_date") or ""
        ):
            return True
        for key in (
            "court_stage",
            "current_purpose",
            "last_hearing_date",
            "last_business_text",
        ):
            if key in provider_state and self._normalized_text(
                matter.get(key)
            ) != self._normalized_text(provider_state.get(key)):
                return True
        for key in ("judges", "advocates", "respondent_advocates"):
            if key in provider_state and self._list_changed(
                matter.get(key), provider_state.get(key)
            ):
                return True
        return False

    def _canonical_stored_status(self, status: Any) -> str:
        value = str(status or "").strip()
        if not value:
            return ""
        return normalize_court_status(value)

    def _append_field_change(
        self,
        candidates: list[LegalChangeSignalDraft],
        *,
        change_kind: str,
        title: str,
        field_label: str,
        previous_value: Any,
        new_value: Any,
        detected_at: datetime,
        source_ref: str,
    ) -> None:
        if not new_value or self._normalized_text(
            previous_value
        ) == self._normalized_text(new_value):
            return
        candidates.append(
            LegalChangeSignalDraft(
                provider=LegalProviderSource.ecourts_india,
                change_kind=change_kind,
                title=title,
                description=(
                    f"Provider now reports {field_label} as {new_value}. "
                    "Review before relying on refreshed matter facts."
                ),
                detected_at=detected_at,
                source_type="provider",
                source_ref=source_ref,
                previous_value=previous_value,
                new_value=new_value,
                trust_state=LegalProviderTrustState.provider_verified,
            )
        )

    def _normalized_text(self, value: Any) -> str:
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc).isoformat()
        return " ".join(str(value or "").strip().split())

    def _list_changed(self, previous_value: Any, new_value: Any) -> bool:
        previous = self._normalized_string_set(previous_value)
        new = self._normalized_string_set(new_value)
        return bool(new) and previous != new

    def _normalized_string_set(self, value: Any) -> tuple[str, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, list):
            values = value
        else:
            values = [value]
        return tuple(
            sorted(
                {
                    " ".join(str(item or "").strip().lower().split())
                    for item in values
                    if str(item or "").strip()
                }
            )
        )

    def _candidate_obligations_for_orders(
        self,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalObligationCandidateDraft]:
        candidates: list[LegalObligationCandidateDraft] = []
        for order in orders:
            label = (
                order.order_date
                or order.title
                or order.filename
                or order.order_id
                or "refreshed order"
            )
            candidates.append(
                LegalObligationCandidateDraft(
                    provider=LegalProviderSource.ecourts_india,
                    description=f"Review refreshed order record from {label} for possible court directions",
                    source_order_id=order.order_id or order.source_ref,
                    source_order_url=order.order_url,
                    source_order_filename=order.filename,
                    source_order_pdf_status=order.pdf_status,
                    source_order_document_id=order.document_id,
                    source_order_download_attempted_at=order.download_attempted_at,
                    source_order_download_error=order.download_error,
                    source_ref=order.source_ref or order.order_id,
                    proof_required=None,
                    confidence=0.2,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            )
        return candidates

    def _timeline_doc(self, event: LegalTimelineEventDraft) -> dict[str, Any]:
        value = self._dump_model(event)
        value.pop("provider", None)
        value.pop("source_warnings", None)
        return value

    def _action_doc_from_obligation(
        self, obligation: LegalObligationCandidateDraft
    ) -> dict[str, Any]:
        return {
            "action_type": "imported_order_review",
            "description": obligation.description,
            "responsible_party": obligation.responsible_party,
            "owner_user_id": None,
            "due_date": obligation.due_date,
            "priority": "normal",
            "status": "needs_review",
            "source_event_id": None,
            "source_order_id": obligation.source_order_id,
            "source_order_url": obligation.source_order_url,
            "source_order_filename": obligation.source_order_filename,
            "source_document_id": obligation.source_order_document_id,
            "source_order_pdf_status": obligation.source_order_pdf_status,
            "source_order_document_id": obligation.source_order_document_id,
            "source_order_download_attempted_at": obligation.source_order_download_attempted_at,
            "source_order_download_error": obligation.source_order_download_error,
            "source_ref": obligation.source_ref,
            "proof_required": obligation.proof_required,
            "proof_document_ids": [],
            "confidence": obligation.confidence,
            "review_status": obligation.review_status,
            "trust_state": (
                obligation.trust_state.value
                if isinstance(obligation.trust_state, LegalProviderTrustState)
                else obligation.trust_state
            ),
            "client_safe_summary": None,
        }

    def _change_doc(self, signal: LegalChangeSignalDraft) -> dict[str, Any]:
        value = self._dump_model(signal)
        value.pop("provider", None)
        return value

    def _dump_model(self, value: Any) -> Any:
        if hasattr(value, "model_dump"):
            return value.model_dump(mode="json")
        return value

    def _snapshot_value(self, snapshot: Any, field: str) -> Any:
        if isinstance(snapshot, dict):
            return snapshot.get(field)
        return getattr(snapshot, field, None)

    def _timeline_fallback_key(self, event: dict[str, Any]) -> str:
        return "|".join(
            [
                str(event.get("event_date") or ""),
                str(event.get("title") or ""),
                str(event.get("event_type") or ""),
            ]
        )

    def _timeline_identity_key(self, event: dict[str, Any]) -> str:
        event_date = str(event.get("event_date") or "").strip()
        if not event_date:
            return ""
        title = str(event.get("title") or "").strip().lower()
        event_type = str(event.get("event_type") or "").strip().lower()
        return "|".join([event_date, title, event_type])

    def _signal_duplicate_key(self, change_kind: Any, new_value: Any) -> str:
        return f"{change_kind}:{new_value!r}"

    def _new_pdf_available_count(
        self,
        existing_obligations: list[dict[str, Any]],
        orders: list[LegalCourtOrderDraft],
    ) -> int:
        existing_by_order_id = {
            str(obligation.get("source_order_id")): obligation
            for obligation in existing_obligations
            if obligation.get("source_order_id")
        }
        count = 0
        for order in orders:
            order_id = order.order_id or order.source_ref
            if not order_id or not order.order_url:
                continue
            existing = existing_by_order_id.get(str(order_id))
            if not existing or existing.get("source_order_document_id"):
                continue
            status = existing.get("source_order_pdf_status")
            if status in {
                None,
                "",
                LegalOrderPdfStatus.unavailable.value,
                LegalOrderPdfStatus.failed.value,
            }:
                count += 1
        return count

    def _safe_date(self, value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip()
        if len(text) >= 10:
            try:
                return date.fromisoformat(text[:10]).isoformat()
            except ValueError:
                pass
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _matter_status_from_import(self, status: str | None) -> str | None:
        if not status:
            return None
        return normalize_court_status(status)
