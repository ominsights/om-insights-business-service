"""Legal matter import confirmation and snapshot normalization methods.

Confirm is the final trust boundary in the CNR import flow. It accepts only a
ready import snapshot backed by refreshed Case Detail, then derives court facts
from `court_record_facts` and lawyer/workspace representation from an exact
party selection. The browser may not send a custom matter payload that overrides
provider facts.
"""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from urllib.parse import urlparse

from pymongo.errors import DuplicateKeyError

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterImportConfirmMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    def import_confirm_requires_active_matter_capacity(
        self,
        business_id: str,
        snapshot_id: str,
    ) -> bool:
        """Return whether confirming this trusted snapshot would consume capacity.

        Routes must not infer this from browser payload. The confirm request only
        carries `snapshot_id` and exact representation selection; matter status
        is derived from the retained provider snapshot inside the service trust
        boundary.
        """

        existing = self.repository.find_by_import_snapshot(business_id, snapshot_id)
        if existing:
            return False

        snapshot = self._import_snapshot_or_error(business_id, snapshot_id)
        self._ensure_import_snapshot_is_fresh(snapshot)
        normalized, _source_index = self._normalized_payload_and_source_index_from_snapshot(snapshot)
        court_record_facts = LegalCourtRecordFacts.model_validate(normalized.get("court_record_facts") or {})
        matter_payload = self._court_matter_payload_from_import(court_record_facts)
        if matter_payload.cnr_number and self.repository.find_active_by_cnr(business_id, matter_payload.cnr_number):
            return False
        return self._counts_against_active_matter_limit(matter_payload.status)

    def confirm_import_from_snapshot(
        self,
        business_id: str,
        payload: ConfirmLegalMatterImportRequest,
        *,
        generated_by: str | None = None,
    ) -> LegalMatterImportConfirmResponse:
        existing = self.repository.find_by_import_snapshot(business_id, payload.snapshot_id)
        if existing:
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=existing,
            )
            if project_id and existing.get("linked_project_id") != project_id:
                existing = self.repository.find_by_id(business_id, existing["matter_id"]) or existing
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                project_id=project_id or existing.get("linked_project_id"),
            )
            self._request_matter_ai_summary_from_snapshot(
                business_id=business_id,
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                generated_by=generated_by,
            )
            existing = self._enrich_matter_for_detail(business_id, existing["matter_id"]) or existing
            return LegalMatterImportConfirmResponse(
                matter_id=existing["matter_id"],
                snapshot_id=payload.snapshot_id,
                matter=existing,
                created_new_matter=False,
                timeline_count=len(
                    self.timeline_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                obligation_count=len(
                    self.action_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
                change_signal_count=len(
                    self.change_signal_repository.list_by_matter(
                        business_id=business_id,
                        matter_id=existing["matter_id"],
                    )
                ),
            )

        snapshot = self._import_snapshot_or_error(business_id, payload.snapshot_id)

        self._ensure_import_snapshot_is_fresh(snapshot)
        normalized, source_index = self._normalized_payload_and_source_index_from_snapshot(snapshot)
        court_record_facts = LegalCourtRecordFacts.model_validate(normalized.get("court_record_facts") or {})
        matter_payload = self._court_matter_payload_from_import(court_record_facts)
        if matter_payload.cnr_number:
            duplicate = self.repository.find_active_by_cnr(business_id, matter_payload.cnr_number)
            if duplicate:
                return self._confirm_existing_matter_for_snapshot(
                    business_id=business_id,
                    matter=duplicate,
                    snapshot_id=payload.snapshot_id,
                    generated_by=generated_by,
                )

            # Check if this CNR was recently deleted — warn but allow re-import.
            tombstone = self.repository.find_deleted_by_cnr(business_id, matter_payload.cnr_number)
            if tombstone:
                logger.info(
                    "Re-importing previously deleted CNR",
                    component="LegalMatterService",
                    operation="confirm_import",
                    business_id=business_id,
                    cnr_number=matter_payload.cnr_number,
                    deleted_at=tombstone.get("deleted_at"),
                )

        representation_context = build_representation_context(
            court_record_facts,
            payload.representation,
            source_snapshot_id=payload.snapshot_id,
            provider_evidence=normalized,
        )
        matter_payload = matter_payload.model_copy(
            update={
                "client_name": representation_context.display.client_name,
                "client_role": representation_context.display.client_role,
                "opponent_name": representation_context.display.opponent_name,
                "representation_context": representation_context,
            }
        )

        try:
            matter = self.repository.create_from_import(
                business_id,
                matter_payload.model_dump(mode="json"),
                snapshot_id=payload.snapshot_id,
                provider=snapshot["provider"],
            )
        except DuplicateKeyError:
            existing = self.repository.find_by_import_snapshot(business_id, payload.snapshot_id)
            if not existing and matter_payload.cnr_number:
                existing = self.repository.find_active_by_cnr(business_id, matter_payload.cnr_number)
            if existing:
                return self._confirm_existing_matter_for_snapshot(
                    business_id=business_id,
                    matter=existing,
                    snapshot_id=payload.snapshot_id,
                    generated_by=generated_by,
                )
            raise
        matter_id = matter["matter_id"]
        project_id = self._ensure_matter_project(
            business_id=business_id,
            matter=matter,
        )
        if project_id:
            matter = self.repository.find_by_id(business_id, matter_id) or matter
        if self._counts_against_active_matter_limit(matter.get("status")):
            self._record_active_matter_delta(
                business_id=business_id,
                matter_id=matter_id,
                delta=1,
                source="vertical_legal_matter_import",
            )
        self.snapshot_repository.mark_confirmed(
            business_id,
            payload.snapshot_id,
            matter_id,
            source_index=source_index,
        )
        timeline = self.timeline_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            events=normalized.get("timeline_events") or [],
        )
        obligations = self.action_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            actions=normalized.get("obligation_candidates") or [],
        )
        change_signals = self.change_signal_repository.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            changes=normalized.get("change_signals") or [],
        )
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=matter.get("linked_project_id") or project_id,
            orders=normalized.get("orders") or [],
        )
        self._request_matter_ai_summary_generation_safe(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            normalized_payload=normalized,
            generated_by=generated_by,
        )
        matter = self._enrich_matter_for_detail(business_id, matter_id) or matter
        return LegalMatterImportConfirmResponse(
            matter_id=matter_id,
            snapshot_id=payload.snapshot_id,
            matter=matter,
            created_new_matter=True,
            timeline_count=len(timeline),
            obligation_count=len([item for item in obligations if item.get("is_obligation") is not False]),
            change_signal_count=len(change_signals),
        )

    def _confirm_existing_matter_for_snapshot(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        snapshot_id: str,
        generated_by: str | None = None,
    ) -> LegalMatterImportConfirmResponse:
        project_id = self._ensure_matter_project(business_id=business_id, matter=matter)
        if project_id and matter.get("linked_project_id") != project_id:
            matter = self.repository.find_by_id(business_id, matter["matter_id"]) or matter
        snapshot = self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True) or {}
        _, source_index = self._normalized_payload_and_source_index_from_snapshot(snapshot)
        self.snapshot_repository.mark_confirmed(
            business_id,
            snapshot_id,
            matter["matter_id"],
            source_index=source_index,
        )
        self._dispatch_order_pdf_downloads_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            project_id=project_id or matter.get("linked_project_id"),
        )
        self._request_matter_ai_summary_from_snapshot(
            business_id=business_id,
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            generated_by=generated_by,
        )
        matter = self._enrich_matter_for_detail(business_id, matter["matter_id"]) or matter
        return LegalMatterImportConfirmResponse(
            matter_id=matter["matter_id"],
            snapshot_id=snapshot_id,
            matter=matter,
            created_new_matter=False,
            timeline_count=len(
                self.timeline_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            obligation_count=len(
                self.action_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
            change_signal_count=len(
                self.change_signal_repository.list_by_matter(
                    business_id=business_id,
                    matter_id=matter["matter_id"],
                )
            ),
        )

    def _import_snapshot_or_error(self, business_id: str, snapshot_id: str) -> dict[str, Any]:
        snapshot = self.snapshot_repository.find_by_id(business_id, snapshot_id)
        if snapshot:
            return snapshot
        raise LegalProviderError(
            code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
            message="The import preview was not found or has expired",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=404,
        )

    def get_source_snapshot(
        self,
        business_id: str,
        matter_id: str,
    ) -> LegalMatterSourceSnapshotResponse:
        matter = self.repository.find_by_id(business_id, matter_id)
        if not matter:
            raise LegalProviderError(
                code="LEGAL_MATTER_NOT_FOUND",
                message="Legal matter not found",
                provider="legal",
                status_code=404,
            )

        snapshot_id = matter.get("import_snapshot_id")
        if not snapshot_id:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="No provider snapshot is linked to this matter",
                provider="legal",
                status_code=404,
            )

        snapshot = self.snapshot_repository.find_by_id(business_id, snapshot_id, include_expired=True)
        if not snapshot or snapshot.get("matter_id") not in {None, matter_id}:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The provider snapshot was not found or has expired",
                provider="legal",
                status_code=404,
            )

        expired = self.readiness_service.is_snapshot_expired(snapshot)
        normalized_payload = (
            snapshot.get("normalized_payload") or {}
            if expired
            else self._normalized_payload_from_snapshot(snapshot)
        )
        if not isinstance(normalized_payload, dict):
            normalized_payload = {}
        normalized_payload = {key: value for key, value in normalized_payload.items() if key != "source_index"}
        safe_snapshot = {
            "provider_label": self._source_snapshot_provider_label(snapshot.get("provider")),
            "source_check_label": self._source_snapshot_kind_label(snapshot.get("request_kind")),
            "expires_at": snapshot.get("expires_at"),
            "warnings": self._source_snapshot_display_warnings(snapshot.get("warnings") or []),
            "display_summary": self._source_snapshot_display_summary(
                matter=matter,
                normalized_payload=normalized_payload,
            ),
            "orders": self._source_snapshot_display_orders(normalized_payload),
        }
        if expired:
            safe_snapshot["warnings"] = [
                *(safe_snapshot.get("warnings") or []),
                {
                    "code": "LEGAL_SOURCE_SNAPSHOT_EXPIRED",
                    "message": (
                        "The original provider snapshot is no longer available. "
                        "Saved court facts remain available."
                    ),
                    "trust_state": LegalProviderTrustState.cannot_determine.value,
                },
            ]
        return LegalMatterSourceSnapshotResponse.model_validate(safe_snapshot)

    def _source_snapshot_display_summary(
        self,
        *,
        matter: dict[str, Any],
        normalized_payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Build the browser-safe court-source summary without raw provider internals."""

        facts = normalized_payload.get("court_record_facts")
        facts = facts if isinstance(facts, dict) else {}
        timeline_events = normalized_payload.get("timeline_events")
        orders = normalized_payload.get("orders")
        obligations = normalized_payload.get("obligation_candidates")
        change_signals = normalized_payload.get("change_signals")
        petitioners = self._display_string_list(facts.get("petitioners") or matter.get("petitioners"))
        respondents = self._display_string_list(facts.get("respondents") or matter.get("respondents"))
        parties_line = " vs ".join(
            item for item in [self._first(petitioners), self._first(respondents)] if item
        )
        trust_state = facts.get("trust_state") or matter.get("trust_state") or "source_checked"
        return {
            "title": self._display_text(facts.get("title") or matter.get("title") or "Imported matter"),
            "court_name": self._display_text(facts.get("court_name") or matter.get("court_name")),
            "case_status": self._display_text(
                facts.get("case_status_label")
                or facts.get("case_status")
                or matter.get("status")
            ),
            "parties_line": parties_line,
            "petitioners": petitioners,
            "respondents": respondents,
            "cnr_number": self._display_text(facts.get("cnr_number") or matter.get("cnr_number")),
            "case_number": self._display_text(facts.get("case_number") or matter.get("case_number")),
            "filing_date": self._display_text(facts.get("filing_date") or matter.get("filing_date")),
            "next_date": self._display_text(facts.get("next_date") or matter.get("next_date")),
            "limitation_date": self._display_text(matter.get("limitation_date")),
            "timeline_count": len(timeline_events) if isinstance(timeline_events, list) else 0,
            "order_count": len(orders) if isinstance(orders, list) else 0,
            "obligation_count": len(obligations) if isinstance(obligations, list) else 0,
            "change_signal_count": len(change_signals) if isinstance(change_signals, list) else 0,
            "trust_state": self._display_text(trust_state),
        }

    def _source_snapshot_display_orders(self, normalized_payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Return only order fields the UI can display without raw source paths."""

        orders = normalized_payload.get("orders")
        if not isinstance(orders, list):
            return []
        display_orders: list[dict[str, Any]] = []
        for order in orders[:50]:
            if not isinstance(order, dict):
                continue
            source_warnings = order.get("source_warnings") if isinstance(order.get("source_warnings"), list) else []
            display_orders.append(
                {
                    "order_id": self._display_text(order.get("order_id")),
                    "order_date": self._display_text(order.get("order_date")),
                    "title": self._display_text(order.get("title")),
                    "filename": self._display_text(order.get("filename")),
                    "order_url": self._safe_display_order_url(order.get("order_url")),
                    "pdf_status": self._display_text(order.get("pdf_status")),
                    "document_id": self._display_text(order.get("document_id")),
                    "text_available": bool(order.get("text_available")),
                    "markdown_available": bool(order.get("markdown_available")),
                    "warning_count": len(source_warnings),
                }
            )
        return display_orders

    @staticmethod
    def _source_snapshot_display_warnings(warnings: list[Any]) -> list[dict[str, Any]]:
        """Strip backend-only warning fields before returning source drawer data."""

        safe_warnings: list[dict[str, Any]] = []
        for warning in warnings:
            if hasattr(warning, "model_dump"):
                warning = warning.model_dump()
            if not isinstance(warning, dict):
                continue
            code = str(warning.get("code") or "").strip()
            message = str(warning.get("message") or "").strip()
            if not code or not message:
                continue
            safe_warnings.append(
                {
                    "code": code,
                    "message": message,
                    "trust_state": warning.get("trust_state") or LegalProviderTrustState.cannot_determine.value,
                }
            )
        return safe_warnings

    @staticmethod
    def _display_text(value: Any) -> str | None:
        text = str(value or "").strip()
        return text or None

    @staticmethod
    def _display_string_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item or "").strip() for item in value if str(item or "").strip()]

    @staticmethod
    def _first(values: list[str]) -> str | None:
        return values[0] if values else None

    @staticmethod
    def _safe_display_order_url(value: Any) -> str | None:
        text = str(value or "").strip()
        if not text:
            return None
        try:
            parsed = urlparse(text)
        except ValueError:
            return None
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        is_ecourts_api_pdf = parsed.netloc.lower() == "webapi.ecourtsindia.com" and parsed.path.endswith(".pdf")
        return None if is_ecourts_api_pdf else text

    @staticmethod
    def _source_snapshot_provider_label(provider: Any) -> str:
        value = str(provider or "").strip().lower()
        if value == LegalProviderSource.ecourts_india.value:
            return "eCourts India"
        return " ".join(str(provider or "Court data provider").replace("_", " ").split()).title()

    @staticmethod
    def _source_snapshot_kind_label(request_kind: Any) -> str:
        value = str(request_kind or "").strip().lower()
        if "refresh" in value:
            return "Latest court check"
        if "search" in value:
            return "Search result"
        return "Import baseline"

    def _dispatch_order_pdf_downloads_from_snapshot(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        project_id: str | None,
    ) -> None:
        if not project_id:
            return
        snapshot = self.snapshot_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        normalized = self._normalized_payload_from_snapshot(snapshot or {})
        self._dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=normalized.get("orders") or [],
        )

    def _dispatch_order_pdf_downloads(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str | None,
        orders: list[dict[str, Any]],
    ) -> None:
        if not self.order_pdf_service or not project_id or not orders:
            return
        self.order_pdf_service.dispatch_order_pdf_downloads(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            orders=orders,
        )

    def _request_matter_ai_summary_from_snapshot(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        generated_by: str | None,
    ) -> None:
        snapshot = self.snapshot_repository.find_by_id(
            business_id,
            snapshot_id,
            include_expired=True,
        )
        if not snapshot:
            return
        normalized = self._normalized_payload_from_snapshot(snapshot)
        self._request_matter_ai_summary_generation_safe(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            normalized_payload=normalized,
            generated_by=generated_by,
        )

    def _request_matter_ai_summary_generation_safe(
        self,
        *,
        business_id: str,
        matter_id: str,
        snapshot_id: str,
        normalized_payload: dict[str, Any],
        generated_by: str | None,
    ) -> None:
        try:
            self.request_matter_ai_summary_generation(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                normalized_payload=normalized_payload,
                generated_by=generated_by,
            )
        except Exception as exc:  # noqa: BLE001 - AI summary must not fail import confirmation.
            logger.warning(
                "Legal matter AI summary request failed after import confirmation",
                component="LegalMatterService",
                operation="request_matter_ai_summary_generation",
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                error_type=exc.__class__.__name__,
            )

    def _normalized_import_payload(
        self,
        result: dict[str, Any],
        obligations: list[LegalObligationCandidateDraft],
    ) -> dict[str, Any]:
        payload = {
            "court_record_facts": result["court_record_facts"].model_dump(mode="json"),
            "timeline_events": [
                self._drop_provider_only_fields(event.model_dump(mode="json"))
                for event in result.get("timeline_events") or []
            ],
            "orders": [order.model_dump(mode="json") for order in result.get("orders") or []],
            "obligation_candidates": [self._action_doc_from_obligation(obligation) for obligation in obligations],
            "change_signals": [
                self._drop_provider_only_fields(signal.model_dump(mode="json"))
                for signal in result.get("change_signals") or []
            ],
        }
        return payload

    def _ensure_import_snapshot_is_fresh(self, snapshot: dict[str, Any]) -> None:
        """Allow only importable Case Detail previews to become matters.

        Import truth must come from Case Detail fetched after a refresh request.
        Search/candidate and refresh-request snapshots remain UI state only.
        """
        if snapshot.get("request_kind") != "import_cnr_preview":
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_READY",
                message="Use a ready import preview before confirming this matter.",
                provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
                status_code=409,
            )
        normalized_payload = snapshot.get("normalized_payload") or {}
        if not isinstance(normalized_payload.get("court_record_facts"), dict):
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_READY",
                message="Use a ready import preview before confirming this matter.",
                provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
                status_code=409,
            )
        provider_transport = snapshot.get("provider_transport") or {}
        import_freshness = provider_transport.get("import_freshness") if isinstance(provider_transport, dict) else None
        if import_freshness == "source_settled":
            return
        provider_freshness = (
            provider_transport.get("provider_freshness")
            if isinstance(provider_transport, dict)
            else {}
        )
        log_provider_freshness(
            operation="legal_import_confirm_blocked_unsettled",
            business_id=str(snapshot.get("business_id") or ""),
            provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
            request_kind=str(snapshot.get("request_kind") or "import_cnr_preview"),
            snapshot_id=str(snapshot.get("snapshot_id") or ""),
            provider_freshness=provider_freshness if isinstance(provider_freshness, dict) else {},
        )
        raise LegalProviderError(
            code="LEGAL_IMPORT_REFRESH_REQUIRED",
            message="The latest court record is still being checked. Try again shortly.",
            provider=snapshot.get("provider") or LegalProviderSource.ecourts_india.value,
            status_code=409,
        )

    def _normalized_payload_from_snapshot(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        normalized, _source_index = self._normalized_payload_and_source_index_from_snapshot(snapshot)
        return normalized

    def _normalized_payload_and_source_index_from_snapshot(
        self,
        snapshot: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Apply the current normalizer to retained raw provider payloads.

        This keeps stored previews useful after normalization fixes without
        spending another provider call, and prevents stale normalized snapshots
        from becoming the source of truth during confirm/replay.
        """
        stored_source_index = snapshot.get("source_index") if isinstance(snapshot.get("source_index"), dict) else {}
        raw_payload = snapshot.get("raw_payload")
        normalizer = getattr(self.court_data_provider, "normalize_retained_case_detail", None)
        if isinstance(raw_payload, dict) and callable(normalizer):
            try:
                result = normalizer(
                    raw_payload,
                    request_kind=str(snapshot.get("request_kind") or "retained_case_detail"),
                )
                obligations = self._candidate_obligations_for_orders(result.get("orders") or [])
                source_index = result.get("source_index") or stored_source_index
                normalized = self._normalized_import_payload(result, obligations)
                return self._with_runtime_source_index(normalized, source_index), source_index
            except Exception as exc:
                logger.warning(
                    "Stored legal court source snapshot re-normalization failed; using stored normalized payload",
                    component="LegalMatterService",
                    operation="renormalize_import_snapshot",
                    business_id=snapshot.get("business_id"),
                    snapshot_id=snapshot.get("snapshot_id"),
                    error=str(exc),
                )
        normalized = snapshot.get("normalized_payload") or {}
        return self._with_runtime_source_index(normalized, stored_source_index), stored_source_index

    @staticmethod
    def _with_runtime_source_index(
        normalized_payload: dict[str, Any],
        source_index: dict[str, Any],
    ) -> dict[str, Any]:
        """Attach source-ref proof to runtime packets without duplicating storage.

        Source indexes live as top-level snapshot metadata at rest so court fact
        payloads stay lean. CE-facing packets still need the compact ref guide,
        so hydrate it only when building runtime normalized payloads.
        """
        if not isinstance(normalized_payload, dict) or not isinstance(source_index, dict) or not source_index:
            return normalized_payload
        return {**normalized_payload, "source_index": source_index}

    def _court_matter_payload_from_import(self, facts: LegalCourtRecordFacts) -> CreateLegalMatterRequest:
        # Representation is deliberately filled later from validated lawyer
        # selection. This placeholder must never become the persisted client lens
        # for imported matters.
        placeholder_client = facts.title or facts.cnr_number or "Representation pending"
        respondent = facts.respondents[0] if facts.respondents else None
        status = self._matter_status_from_import(facts.case_status)
        return CreateLegalMatterRequest(
            title=self._clip(facts.title or self._fallback_title(facts), 240),
            matter_type="litigation",
            status=status,
            # eCourts payloads do not provide a reliable hierarchy yet.
            court_type=CourtType.other,
            court_name=self._clip(facts.court_name or facts.court_code or "Court", 240),
            case_type=facts.case_type or None,
            case_type_full=facts.case_type_label,
            case_number=facts.case_number,
            cnr_number=facts.cnr_number,
            filing_number=facts.filing_number or None,
            registration_number=facts.registration_number,
            client_name=self._clip(placeholder_client, 200) or "Representation pending",
            client_role="petitioner",
            opponent_name=self._clip(respondent, 200) if respondent else None,
            petitioners=facts.petitioners,
            respondents=facts.respondents,
            advocates=facts.advocates,
            respondent_advocates=[],
            next_date=self._safe_date(facts.next_date),
            filing_date=self._safe_date(facts.filing_date),
            registration_date=self._safe_date(facts.registration_date),
            decision_date=self._safe_date(facts.decision_date),
            first_hearing_date=self._safe_date(facts.first_hearing_date),
            last_hearing_date=self._safe_date(facts.last_hearing_date),
            provider_data_modified_at=facts.provider_data_modified_at,
            limitation_date=None,
            linked_project_id=None,
            linked_document_ids=[],
            practice_area=facts.case_type or None,
            notes=None,
            tags=["imported", "ecourts"],
            district=None,
            state=None,
            judges=facts.judges,
        )

    def _matter_status_from_import(self, status: str | None) -> str:
        return normalize_court_status(status)

    def _fallback_title(self, facts: LegalCourtRecordFacts) -> str:
        if facts.petitioners and facts.respondents:
            return f"{facts.petitioners[0]} vs {facts.respondents[0]}"
        if facts.cnr_number:
            return f"Matter {facts.cnr_number}"
        return "Imported legal matter"

    def _safe_date(self, value: str | None) -> str | None:
        if not value:
            return None
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return text
        for date_format in ("%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
            try:
                return datetime.strptime(text, date_format).date().isoformat()
            except ValueError:
                continue
        return None

    def _bounded_retry_after(self, value: Any) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS
        return min(max(parsed, 1), 60)

    def _redact_snapshot_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for key, item in value.items():
                key_lower = str(key).lower()
                if any(secret in key_lower for secret in SNAPSHOT_SECRET_KEY_PARTS):
                    continue
                else:
                    redacted[key] = self._redact_snapshot_value(item)
            return redacted
        if isinstance(value, list):
            return [self._redact_snapshot_value(item) for item in value]
        return value

    def _request_id(self, business_id: str, operation: str = "proof") -> str:
        return f"legal-{operation}-{business_id}-{uuid4()}"

    def _drop_provider_only_fields(self, value: dict[str, Any]) -> dict[str, Any]:
        next_value = dict(value)
        next_value.pop("provider", None)
        next_value.pop("source_warnings", None)
        return next_value
