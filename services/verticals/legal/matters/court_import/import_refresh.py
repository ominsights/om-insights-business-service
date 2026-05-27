"""Legal matter provider import preview and refresh methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *


class LegalMatterImportRefreshMixin:
    """Internal workflow slice mixed into the Legal service facade."""

    async def check_for_updates(
        self,
        business_id: str,
        matter_id: str,
    ):
        self._ensure_matter_editable(business_id, matter_id)
        current_matter = self.repository.find_by_id(business_id, matter_id)
        current_matter = dict(current_matter) if current_matter else None
        result = await self.sync_service.check_for_updates(
            business_id=business_id,
            matter_id=matter_id,
            request_id=self._request_id(business_id, "check-updates"),
        )
        snapshot_id = getattr(result, "snapshot_id", None)
        if snapshot_id:
            matter = result.matter.model_dump(mode="json") if hasattr(result.matter, "model_dump") else result.matter
            project_id = self._ensure_matter_project(
                business_id=business_id,
                matter=matter,
            )
            self._dispatch_order_pdf_downloads_from_snapshot(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                project_id=project_id,
            )
        enriched_matter = self._enrich_matter_for_detail(business_id, matter_id)
        self._record_active_matter_transition(
            business_id=business_id,
            matter_id=matter_id,
            before=current_matter,
            after=enriched_matter,
            source="vertical_legal_matter_provider_sync",
        )
        self._repair_active_matter_count(
            business_id=business_id,
            source="vertical_legal_matter_provider_sync",
        )
        if enriched_matter and hasattr(result, "model_copy"):
            result = result.__class__.model_validate(
                {
                    **result.model_dump(mode="json"),
                    "matter": enriched_matter,
                }
            )
        return result

    async def preview_import_from_cnr(
        self,
        business_id: str,
        payload: ImportLegalMatterPreviewRequest,
    ) -> LegalMatterImportPreviewResponse | LegalMatterImportRefreshResponse:
        provider = self._court_provider()
        cnr_number = payload.cnr_number.strip().upper()
        request_id = self._request_id(business_id, "import-preview")
        try:
            result = await provider.fetch_case_by_cnr(
                cnr_number,
                request_id=request_id,
                include_raw=True,
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_import_preview_provider_failed",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_cnr_preview",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code != "LEGAL_PROVIDER_NOT_FOUND":
                raise
            if payload.refresh_if_missing:
                try:
                    refresh_result = await self._refresh_case_detail_for_import(
                        provider=provider,
                        cnr_number=cnr_number,
                        request_id=request_id,
                    )
                except LegalProviderError as refresh_exc:
                    log_provider_failure(
                        operation="legal_import_preview_refresh_failed",
                        business_id=business_id,
                        provider=LegalProviderSource.ecourts_india.value,
                        request_kind="import_cnr_preview_refresh",
                        request_id=request_id,
                        cnr_hash=stable_log_id(cnr_number),
                        error=refresh_exc,
                    )
                    if refresh_exc.status_code == 202 or refresh_exc.code in {
                        "LEGAL_PROVIDER_NOT_FOUND",
                        "LEGAL_PROVIDER_REFRESH_PENDING",
                    }:
                        return self._cnr_import_refresh_pending(
                            cnr_number=cnr_number,
                            message="Court refresh was requested. Updated case detail is still being prepared.",
                            warning_code=refresh_exc.code,
                            warning_message=refresh_exc.message,
                        )
                    raise
                if refresh_result.get("matter") is None:
                    return self._store_cnr_import_refresh_result(
                        business_id=business_id,
                        cnr_number=cnr_number,
                        request_id=request_id,
                        refresh_result=refresh_result,
                    )
                return self._store_cnr_import_preview(
                    business_id=business_id,
                    cnr_number=cnr_number,
                    request_id=request_id,
                    result=refresh_result,
                    refreshed=True,
                )
            return self._cnr_import_refresh_pending(
                cnr_number=cnr_number,
                message="Court record is still being refreshed. We will check again shortly.",
                warning_code=exc.code,
                warning_message=exc.message,
            )
        return self._store_cnr_import_preview(
            business_id=business_id,
            cnr_number=cnr_number,
            request_id=request_id,
            result=result,
            refreshed=False,
        )

    async def _refresh_case_detail_for_import(
        self,
        *,
        provider: LegalCourtDataProvider,
        cnr_number: str,
        request_id: str,
    ) -> dict[str, Any]:
        refresh_case_detail = getattr(provider, "refresh_case_detail", None)
        if callable(refresh_case_detail):
            return await refresh_case_detail(
                cnr_number,
                request_id=request_id,
                include_raw=True,
            )
        return await provider.refresh_case(
            cnr_number,
            request_id=request_id,
            include_raw=True,
        )

    def _store_cnr_import_preview(
        self,
        *,
        business_id: str,
        cnr_number: str,
        request_id: str,
        result: dict[str, Any],
        refreshed: bool,
    ) -> LegalMatterImportPreviewResponse:
        obligations = self._candidate_obligations_for_orders(result.get("orders") or [])
        provider_transport = dict(result.get("provider_transport") or {})
        provider_transport["import_freshness"] = "refreshed_case_detail" if refreshed else "cached_case_detail"
        result = {**result, "provider_transport": provider_transport}
        normalized_payload = self._normalized_import_payload(result, obligations)
        snapshot_model = result["snapshot"]
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            provider_request_id=snapshot_model.provider_request_id,
            request_hash=snapshot_model.request_hash,
            raw_payload=snapshot_model.raw_payload,
            normalized_payload=normalized_payload,
            warnings=[warning.model_dump(mode="json") for warning in result.get("warnings") or []],
        )
        log_provider_snapshot(
            operation="legal_import_preview_snapshot_stored",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "timeline_event_count": len(result.get("timeline_events") or []),
                "order_count": len(result.get("orders") or []),
                "obligation_candidate_count": len(obligations),
                "change_signal_count": len(result.get("change_signals") or []),
                "refreshed_case_detail": refreshed,
            },
        )
        matter = result["matter"].model_copy(update={"raw_snapshot_id": snapshot["snapshot_id"]})
        return LegalMatterImportPreviewResponse(
            snapshot_id=snapshot["snapshot_id"],
            snapshot_expires_at=snapshot["expires_at"],
            provider=LegalProviderSource.ecourts_india,
            matter=matter,
            timeline_events=result.get("timeline_events") or [],
            orders=result.get("orders") or [],
            obligation_candidates=obligations,
            change_signals=result.get("change_signals") or [],
            warnings=result.get("warnings") or [],
            court_context=result.get("court_context") or {},
            alternate_identifiers=result.get("alternate_identifiers") or [],
            legal_provisions=result.get("legal_provisions") or [],
            parties=result.get("parties") or [],
            procedural_signals=result.get("procedural_signals") or [],
            monetary_direction_hints=result.get("monetary_direction_hints") or [],
            applications=result.get("applications") or [],
            process_events=result.get("process_events") or [],
            notices=result.get("notices") or [],
            filed_documents=result.get("filed_documents") or [],
            registry_defects=result.get("registry_defects") or [],
            criminal_context=result.get("criminal_context") or {},
            connected_matters=result.get("connected_matters") or [],
            lower_court_context=result.get("lower_court_context") or [],
            caveats=result.get("caveats") or [],
            cause_list_entries=result.get("cause_list_entries") or [],
            provider_analysis=result.get("provider_analysis") or {},
            provider_transport=result.get("provider_transport") or {},
            quality=result.get("quality") or {},
            source_index=(snapshot.get("normalized_payload") or {}).get("source_index")
            or result.get("source_index")
            or {},
        )

    async def _request_cnr_import_refresh(
        self,
        *,
        business_id: str,
        cnr_number: str,
        provider: LegalCourtDataProvider,
    ) -> LegalMatterImportRefreshResponse:
        request_id = self._request_id(business_id, "import-refresh")
        refresh_result = await provider.request_case_refresh(
            cnr_number,
            request_id=request_id,
            include_raw=True,
        )
        return self._store_cnr_import_refresh_result(
            business_id=business_id,
            cnr_number=cnr_number,
            request_id=request_id,
            refresh_result=refresh_result,
        )

    def _store_cnr_import_refresh_result(
        self,
        *,
        business_id: str,
        cnr_number: str,
        request_id: str,
        refresh_result: dict[str, Any],
    ) -> LegalMatterImportRefreshResponse:
        snapshot_model = refresh_result.get("snapshot")
        status = str(refresh_result.get("status") or "refresh_requested")
        normalized_payload = {
            "status": status,
            "cnr_number": cnr_number,
            "retry_after_seconds": self._bounded_retry_after(refresh_result.get("retry_after_seconds")),
        }
        provider_transport = refresh_result.get("provider_transport")
        if isinstance(provider_transport, dict):
            normalized_payload["provider_transport"] = provider_transport
        snapshot = self.import_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_refresh",
            provider_request_id=self._snapshot_value(snapshot_model, "provider_request_id"),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=self._snapshot_value(snapshot_model, "raw_payload"),
            normalized_payload=normalized_payload,
            warnings=[self._dump_model(warning) for warning in refresh_result.get("warnings") or []],
            status=status,
        )
        log_provider_snapshot(
            operation="legal_import_refresh_request_snapshot_stored",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_refresh",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "refresh_requested": True,
                "retry_after_seconds": normalized_payload["retry_after_seconds"],
            },
        )
        message = (
            "Court refresh completed, but the provider still did not return case detail."
            if status == "not_found_after_refresh"
            else "Court record is being refreshed. This usually takes 10-30 seconds."
        )
        return LegalMatterImportRefreshResponse(
            status=status,
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message=message,
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=normalized_payload["retry_after_seconds"],
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            snapshot_id=snapshot["snapshot_id"],
            warnings=refresh_result.get("warnings") or [],
        )

    def _cnr_import_refresh_pending(
        self,
        *,
        cnr_number: str,
        message: str,
        warning_code: str,
        warning_message: str,
    ) -> LegalMatterImportRefreshResponse:
        return LegalMatterImportRefreshResponse(
            status="refresh_pending",
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message=message,
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS,
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            warnings=[
                LegalProviderWarning(
                    code=warning_code,
                    message=warning_message,
                    field="cnr_number",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            ],
        )
