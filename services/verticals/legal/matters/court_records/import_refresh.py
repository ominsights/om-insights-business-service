"""Legal matter provider import preview and refresh methods.

The import preview is progressive, but not permissive: search may show a
candidate so the lawyer can recognize the case, while only refreshed Case Detail
can produce a saveable preview. This file owns that refresh-first workflow and
keeps candidate snapshots separate from importable preview snapshots.

Freshness rule:
An import preview snapshot is saveable only when `provider_transport.import_freshness`
is `source_settled`. Provider-level `refreshed_case_detail` means the eCourts
refresh response was freshness-proven, but first-import saveability still uses
the import settlement state. If the provider returns immediate but unproven Case
Detail, store/continue an import refresh request instead.

Production-learning rule:
if real imports show high timeout, 429, or credit-error rates, solve that with a
Legal-owned refresh queue/status orchestration that respects provider limits.
Do not reintroduce cache-first import or search-result normalization to make the
UI feel faster; that would undo the import trust boundary.

Reference:
`ominsights-docs/verticals/legal/LEGAL_ECOURTS_REFRESH_FRESHNESS_PROOF_2026_06_02.md`.
"""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.matters.support.dependencies import *
from services.verticals.legal.providers.ecourts_india.freshness import merge_provider_freshness

IMPORT_REFRESH_PENDING_STATUSES = {"refreshing", "observed_case_detail"}
IMPORT_SETTLED_FRESHNESS = "source_settled"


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
        # Always start with provider refresh. There is intentionally no
        # cache-first or refresh-if-missing path for import.
        provider = self._court_provider()
        cnr_number = payload.cnr_number.strip().upper()
        request_id = self._request_id(business_id, "import-preview")
        reusable_snapshot = self._active_cnr_import_snapshot(
            business_id=business_id,
            cnr_number=cnr_number,
        )
        if reusable_snapshot:
            if reusable_snapshot.get("request_kind") == "import_cnr_preview":
                return self._cnr_import_preview_response_from_snapshot(reusable_snapshot)
            log_provider_freshness(
                operation="legal_import_refresh_reused_pending",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_refresh_request",
                request_id=request_id,
                snapshot_id=reusable_snapshot.get("snapshot_id"),
                cnr_hash=stable_log_id(cnr_number),
                provider_freshness=self._provider_freshness_from_snapshot(reusable_snapshot),
            )
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=reusable_snapshot,
                status=self._refresh_snapshot_status(reusable_snapshot),
                message=self._import_refresh_message(self._refresh_snapshot_status(reusable_snapshot)),
            )
        try:
            refresh_result = await provider.request_case_refresh(
                cnr_number,
                request_id=request_id,
                include_raw=True,
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_import_preview_refresh_request_failed",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_refresh_request",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            return self._cnr_import_terminal_refresh_status(
                cnr_number=cnr_number,
                error=exc,
            )

        if refresh_result.get("court_record_facts") is not None:
            freshness = refresh_result.get("refresh_freshness")
            if not isinstance(freshness, dict) or freshness.get("decision") != "freshness_proven":
                candidate = await self._search_cnr_import_candidate(
                    provider=provider,
                    cnr_number=cnr_number,
                    request_id=request_id,
                    business_id=business_id,
                )
                return self._store_cnr_import_refresh_request(
                    business_id=business_id,
                    cnr_number=cnr_number,
                    request_id=request_id,
                    refresh_result=refresh_result,
                    candidate=candidate,
                )
            return self._store_cnr_import_preview(
                business_id=business_id,
                cnr_number=cnr_number,
                request_id=request_id,
                result=refresh_result,
                refresh_snapshot_id=None,
            )
        # Search is display-only and runs only when refresh is asynchronous.
        # It must never be normalized into a Legal matter.
        candidate = await self._search_cnr_import_candidate(
            provider=provider,
            cnr_number=cnr_number,
            request_id=request_id,
            business_id=business_id,
        )
        return self._store_cnr_import_refresh_request(
            business_id=business_id,
            cnr_number=cnr_number,
            request_id=request_id,
            refresh_result=refresh_result,
            candidate=candidate,
        )

    async def check_cnr_import_refresh(
        self,
        business_id: str,
        refresh_snapshot_id: str,
    ) -> LegalMatterImportPreviewResponse | LegalMatterImportRefreshResponse:
        # Continue the same refresh request. Starting another scrape here would
        # add provider load and make the UI's "Check now" semantics misleading.
        refresh_snapshot = self.snapshot_repository.find_by_id(business_id, refresh_snapshot_id)
        if not refresh_snapshot or refresh_snapshot.get("request_kind") != "import_refresh_request":
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_FOUND",
                message="The import refresh was not found or has expired",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=404,
            )

        normalized = refresh_snapshot.get("normalized_payload") or {}
        cnr_number = str(normalized.get("cnr_number") or "").strip().upper()
        if not cnr_number:
            raise LegalProviderError(
                code="LEGAL_IMPORT_SNAPSHOT_NOT_READY",
                message="Use a valid import refresh before checking this matter.",
                provider=LegalProviderSource.ecourts_india.value,
                status_code=409,
            )

        retry_after_seconds = self._bounded_retry_after(normalized.get("retry_after_seconds"))
        max_wait_seconds = self._bounded_max_wait(normalized.get("max_wait_seconds"))
        elapsed_seconds = self._refresh_elapsed_seconds(refresh_snapshot)
        retry_elapsed_seconds = self._refresh_retry_elapsed_seconds(refresh_snapshot)
        if retry_elapsed_seconds < retry_after_seconds:
            status = self._refresh_snapshot_status(refresh_snapshot)
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=refresh_snapshot,
                status=status,
                message=self._import_refresh_message(status),
            )

        provider = self._court_provider()
        request_id = self._request_id(business_id, "import-refresh-check")
        try:
            result = await provider.fetch_case_detail_after_refresh(
                cnr_number,
                request_id=request_id,
                include_raw=True,
                freshness_baseline=self._import_refresh_freshness_baseline(
                    refresh_snapshot,
                    max_wait_seconds=max_wait_seconds,
                ),
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_import_refresh_check_provider_failed",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_refresh_check",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            if exc.code == "LEGAL_PROVIDER_NOT_FOUND":
                if elapsed_seconds >= max_wait_seconds:
                    return self._cnr_import_refresh_response_from_snapshot(
                        snapshot=refresh_snapshot,
                        status="not_found_after_refresh",
                        message="No matching court record was found after checking the provider.",
                        warning=exc,
                    )
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refreshing",
                    message="Court record is still updating. We will check again shortly.",
                    warning=exc,
                )
            if exc.status_code == 202 or exc.code == "LEGAL_PROVIDER_REFRESH_PENDING":
                if elapsed_seconds >= max_wait_seconds:
                    return self._cnr_import_refresh_response_from_snapshot(
                        snapshot=refresh_snapshot,
                        status="refresh_timeout",
                        message="Court record is still updating. Try again later.",
                        warning=exc,
                    )
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refreshing",
                    message="Court record is still updating. We will check again shortly.",
                    warning=exc,
                )
            if exc.code in {
                "LEGAL_PROVIDER_RATE_LIMITED",
                "LEGAL_PROVIDER_TIMEOUT",
                "LEGAL_PROVIDER_UNAVAILABLE",
            }:
                if elapsed_seconds >= max_wait_seconds:
                    return self._cnr_import_refresh_response_from_snapshot(
                        snapshot=refresh_snapshot,
                        status="refresh_timeout",
                        message="Court record is still updating. Try again later.",
                        warning=exc,
                    )
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refreshing",
                    message="Court record is still updating. We will check again shortly.",
                    warning=exc,
                    retry_after_seconds=getattr(exc, "retry_after_seconds", None),
                )
            return self._cnr_import_terminal_refresh_status(
                cnr_number=cnr_number,
                error=exc,
                refresh_snapshot=refresh_snapshot,
            )
        freshness = result.get("refresh_freshness")
        if not isinstance(freshness, dict):
            if elapsed_seconds >= max_wait_seconds:
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refresh_timeout",
                    message="Court record is still updating. Try again later.",
                )
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=refresh_snapshot,
                status=self._refresh_snapshot_status(refresh_snapshot),
                message="Court record is still updating. We will check again shortly.",
            )
        if freshness.get("decision") != "freshness_proven":
            updated_refresh_snapshot = self._record_import_refresh_freshness(
                business_id=business_id,
                refresh_snapshot=refresh_snapshot,
                provider_freshness=freshness,
            ) or refresh_snapshot
            provider_freshness = self._provider_freshness_from_snapshot(updated_refresh_snapshot)
            if self._first_import_source_is_settled(
                provider_freshness,
                elapsed_seconds=elapsed_seconds,
            ):
                self._mark_import_freshness_source_settled(result, provider_freshness)
                log_provider_freshness(
                    operation="legal_import_source_settled",
                    business_id=business_id,
                    provider=LegalProviderSource.ecourts_india.value,
                    request_kind="import_refresh_check",
                    request_id=request_id,
                    snapshot_id=refresh_snapshot_id,
                    cnr_hash=stable_log_id(cnr_number),
                    provider_freshness=provider_freshness,
                )
                return self._store_cnr_import_preview(
                    business_id=business_id,
                    cnr_number=cnr_number,
                    request_id=request_id,
                    result=result,
                    refresh_snapshot_id=refresh_snapshot_id,
                )
            if freshness.get("decision") == "refresh_timeout" or elapsed_seconds >= max_wait_seconds:
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refresh_timeout",
                    message="Court record is still updating. Try again later.",
                )
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=updated_refresh_snapshot,
                status=self._refresh_snapshot_status(updated_refresh_snapshot),
                message="Court record is still updating. We will check again shortly.",
            )
        updated_refresh_snapshot = self._record_import_refresh_freshness(
            business_id=business_id,
            refresh_snapshot=refresh_snapshot,
            provider_freshness=freshness,
        )
        provider_freshness = self._provider_freshness_from_snapshot(updated_refresh_snapshot or refresh_snapshot)
        self._mark_import_freshness_source_settled(result, provider_freshness)
        return self._store_cnr_import_preview(
            business_id=business_id,
            cnr_number=cnr_number,
            request_id=request_id,
            result=result,
            refresh_snapshot_id=refresh_snapshot_id,
        )

    async def _search_cnr_import_candidate(
        self,
        *,
        provider: LegalCourtDataProvider,
        cnr_number: str,
        request_id: str,
        business_id: str,
    ) -> LegalMatterImportCandidate | None:
        try:
            result = await provider.search_cases(
                cnr_number,
                request_id=f"{request_id}-candidate",
                include_raw=True,
            )
        except LegalProviderError as exc:
            log_provider_failure(
                operation="legal_import_candidate_search_failed",
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_candidate_search",
                request_id=request_id,
                cnr_hash=stable_log_id(cnr_number),
                error=exc,
            )
            return None
        return self._candidate_from_search_results(cnr_number, result.get("results") or [])

    def _store_cnr_import_preview(
        self,
        *,
        business_id: str,
        cnr_number: str,
        request_id: str,
        result: dict[str, Any],
        refresh_snapshot_id: str | None,
    ) -> LegalMatterImportPreviewResponse:
        obligations = self._candidate_obligations_for_orders(result.get("orders") or [])
        provider_transport = dict(result.get("provider_transport") or {})
        provider_transport["import_freshness"] = IMPORT_SETTLED_FRESHNESS
        provider_freshness = provider_transport.get("provider_freshness")
        if isinstance(provider_freshness, dict):
            provider_transport["provider_freshness"] = {
                **provider_freshness,
                "settlement_decision": IMPORT_SETTLED_FRESHNESS,
                "settlement_reason": provider_freshness.get("settlement_reason")
                or provider_freshness.get("reason")
                or "freshness_proven",
            }
        if refresh_snapshot_id:
            provider_transport["refresh_snapshot_id"] = refresh_snapshot_id
        result = {**result, "provider_transport": provider_transport}
        normalized_payload = self._normalized_import_payload(result, obligations)
        normalized_payload["status"] = IMPORT_SETTLED_FRESHNESS
        normalized_payload["cnr_number"] = cnr_number
        snapshot_model = result["snapshot"]
        raw_payload = snapshot_model.raw_payload
        source_view_builder = EcourtsIndiaSourceViewBuilder()
        source_view = source_view_builder.build(raw_payload)
        snapshot = self.snapshot_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            provider_request_id=snapshot_model.provider_request_id,
            request_hash=snapshot_model.request_hash,
            raw_payload=raw_payload,
            normalized_payload=normalized_payload,
            provider_transport=provider_transport,
            quality=result.get("quality") or {},
            source_index=result.get("source_index") or {},
            raw_payload_hash=source_view_builder.raw_payload_hash(raw_payload),
            source_view_version=source_view["view_version"],
            source_view_hash=source_view["source_view_hash"],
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
                "obligation_candidate_count": 0,
                "order_source_tracking_count": len(obligations),
                "change_signal_count": len(result.get("change_signals") or []),
                "source_settled": True,
            },
        )
        freshness = provider_transport.get("provider_freshness") if isinstance(provider_transport, dict) else None
        log_provider_freshness(
            operation="legal_import_source_settled",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_cnr_preview",
            request_id=request_id,
            snapshot_id=snapshot["snapshot_id"],
            cnr_hash=stable_log_id(cnr_number),
            provider_freshness=freshness if isinstance(freshness, dict) else {},
        )
        court_record_facts = result["court_record_facts"].model_copy(
            update={"raw_snapshot_id": snapshot["snapshot_id"]}
        )
        return LegalMatterImportPreviewResponse(
            snapshot_id=snapshot["snapshot_id"],
            snapshot_expires_at=self._snapshot_expires_at(snapshot),
            provider=LegalProviderSource.ecourts_india,
            checked_at=snapshot["created_at"],
            court_record_facts=court_record_facts,
            party_selection_options=build_import_party_selection_options(
                court_record_facts,
                provider_evidence=result,
            ),
            timeline_events=result.get("timeline_events") or [],
            orders=result.get("orders") or [],
            obligation_candidates=[],
            change_signals=result.get("change_signals") or [],
            warnings=result.get("warnings") or [],
        )

    def _store_cnr_import_refresh_request(
        self,
        *,
        business_id: str,
        cnr_number: str,
        request_id: str,
        refresh_result: dict[str, Any],
        candidate: LegalMatterImportCandidate | None,
    ) -> LegalMatterImportRefreshResponse:
        snapshot_model = refresh_result.get("snapshot")
        observed_case_detail = refresh_result.get("court_record_facts") is not None
        status = "observed_case_detail" if observed_case_detail else "refreshing"
        provider_transport = (
            dict(refresh_result.get("provider_transport") or {})
            if isinstance(refresh_result.get("provider_transport"), dict)
            else {}
        )
        freshness = refresh_result.get("refresh_freshness")
        if isinstance(freshness, dict):
            provider_transport["provider_freshness"] = merge_provider_freshness(
                provider_transport.get("provider_freshness")
                if isinstance(provider_transport.get("provider_freshness"), dict)
                else {},
                freshness,
            )
        provider_transport["import_freshness"] = status
        normalized_payload = {
            "status": status,
            "cnr_number": cnr_number,
            "retry_after_seconds": self._bounded_retry_after(refresh_result.get("retry_after_seconds")),
            "max_wait_seconds": CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
        }
        if candidate is not None:
            normalized_payload["candidate"] = candidate.model_dump(mode="json")
        raw_payload = self._snapshot_value(snapshot_model, "raw_payload")
        source_view_builder = EcourtsIndiaSourceViewBuilder()
        source_view = source_view_builder.build(raw_payload)
        snapshot = self.snapshot_repository.create_snapshot(
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_refresh_request",
            provider_request_id=self._snapshot_value(snapshot_model, "provider_request_id"),
            request_hash=self._snapshot_value(snapshot_model, "request_hash"),
            raw_payload=raw_payload,
            normalized_payload=normalized_payload,
            provider_transport=provider_transport,
            raw_payload_hash=source_view_builder.raw_payload_hash(raw_payload),
            source_view_version=source_view["view_version"],
            source_view_hash=source_view["source_view_hash"],
            warnings=[self._dump_model(warning) for warning in refresh_result.get("warnings") or []],
            status="refreshing",
        )
        log_provider_snapshot(
            operation="legal_import_refresh_request_snapshot_stored",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_refresh_request",
            request_id=request_id,
            snapshot=snapshot,
            cnr_hash=stable_log_id(cnr_number),
            counts={
                "refresh_requested": True,
                "observed_case_detail": observed_case_detail,
                "retry_after_seconds": normalized_payload["retry_after_seconds"],
            },
        )
        log_provider_freshness(
            operation=(
                "legal_import_case_detail_observed"
                if observed_case_detail
                else "legal_import_refresh_requested"
            ),
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_refresh_request",
            request_id=request_id,
            snapshot_id=snapshot["snapshot_id"],
            cnr_hash=stable_log_id(cnr_number),
            provider_freshness=self._provider_freshness_from_snapshot(snapshot),
        )
        return LegalMatterImportRefreshResponse(
            status=status,
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message=self._import_refresh_message(status),
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=normalized_payload["retry_after_seconds"],
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            refresh_snapshot_id=snapshot["snapshot_id"],
            candidate=candidate,
            warnings=refresh_result.get("warnings") or [],
        )

    def _cnr_import_refresh_response_from_snapshot(
        self,
        *,
        snapshot: dict[str, Any],
        status: str,
        message: str,
        warning: LegalProviderError | None = None,
        retry_after_seconds: int | None = None,
    ) -> LegalMatterImportRefreshResponse:
        normalized = snapshot.get("normalized_payload") or {}
        candidate = self._candidate_from_payload(normalized.get("candidate"))
        warnings = [self._dump_model(item) for item in snapshot.get("warnings") or []]
        if warning is not None:
            warnings.append(
                LegalProviderWarning(
                    code=warning.code,
                    message=warning.message,
                    field="cnr_number",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            )
        return LegalMatterImportRefreshResponse(
            status=status,
            cnr_number=str(normalized.get("cnr_number") or "").strip().upper(),
            provider=LegalProviderSource.ecourts_india,
            message=message,
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=self._bounded_retry_after(
                retry_after_seconds or normalized.get("retry_after_seconds")
            ),
            max_wait_seconds=self._bounded_max_wait(normalized.get("max_wait_seconds")),
            refresh_snapshot_id=snapshot.get("snapshot_id"),
            candidate=candidate,
            warnings=warnings,
        )

    def _cnr_import_terminal_refresh_status(
        self,
        *,
        cnr_number: str,
        error: LegalProviderError,
        refresh_snapshot: dict[str, Any] | None = None,
    ) -> LegalMatterImportRefreshResponse:
        if error.code == "LEGAL_PROVIDER_NOT_FOUND":
            status = "not_found_after_refresh"
            message = "No matching court record was found after checking the provider."
        elif error.code in {"LEGAL_PROVIDER_TIMEOUT", "LEGAL_PROVIDER_UNAVAILABLE", "LEGAL_PROVIDER_RATE_LIMITED"}:
            status = "provider_unavailable"
            message = "Court data provider is unavailable. Try again shortly."
        else:
            raise error
        candidate = self._candidate_from_payload(
            (refresh_snapshot or {}).get("normalized_payload", {}).get("candidate")
        )
        return LegalMatterImportRefreshResponse(
            status=status,
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message=message,
            checked_at=datetime.now(timezone.utc),
            retry_after_seconds=CNR_IMPORT_REFRESH_RETRY_AFTER_SECONDS,
            max_wait_seconds=CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
            refresh_snapshot_id=(refresh_snapshot or {}).get("snapshot_id"),
            candidate=candidate,
            warnings=[
                LegalProviderWarning(
                    code=error.code,
                    message=error.message,
                    field="cnr_number",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            ],
        )

    def _candidate_from_search_results(
        self,
        cnr_number: str,
        results: list[Any],
    ) -> LegalMatterImportCandidate | None:
        if not results:
            return None
        preferred = None
        for item in results:
            if not isinstance(item, dict):
                continue
            item_cnr = self._candidate_text(self._first_present_value(item, ["cnr", "cnrNumber", "cino"]))
            if item_cnr and item_cnr.strip().upper() == cnr_number:
                preferred = item
                break
            if preferred is None:
                preferred = item
        if not isinstance(preferred, dict):
            return None
        petitioners = self._candidate_string_list(
            self._first_present_value(preferred, ["petitioners", "petitioner", "appellants"])
        )
        respondents = self._candidate_string_list(
            self._first_present_value(preferred, ["respondents", "respondent"])
        )
        title = self._candidate_text(self._first_present_value(preferred, ["caseTitle", "title"]))
        if not title and (petitioners or respondents):
            petitioner_name = petitioners[0] if petitioners else "Petitioner"
            respondent_name = respondents[0] if respondents else "Respondent"
            title = f"{petitioner_name} vs {respondent_name}"
        return LegalMatterImportCandidate(
            cnr_number=self._candidate_text(self._first_present_value(preferred, ["cnr", "cnrNumber", "cino"])),
            title=self._candidate_clip(title, 240),
            court_name=self._candidate_clip(
                self._candidate_text(self._first_present_value(preferred, ["courtName", "court", "establishmentName"])),
                240,
            ),
            court_code=self._candidate_clip(
                self._candidate_text(self._first_present_value(preferred, ["courtCode", "court_code"])),
                80,
            ),
            case_type=self._candidate_clip(
                self._candidate_text(self._first_present_value(preferred, ["caseType", "type", "caseTypeRaw"])),
                120,
            ),
            case_number=self._candidate_clip(
                self._candidate_text(
                    self._first_present_value(preferred, ["caseNumber", "caseNo", "registrationNumber"])
                ),
                120,
            ),
            status=self._candidate_clip(
                self._candidate_text(
                    self._first_present_value(preferred, ["caseStatus", "case_status", "statusOfCase", "status"])
                ),
                120,
            ),
            next_hearing_date=self._candidate_clip(
                self._candidate_text(
                    self._first_present_value(preferred, ["nextHearingDate", "nextDate", "next_date", "dateNextList"])
                ),
                80,
            ),
            filing_date=self._candidate_clip(
                self._candidate_text(self._first_present_value(preferred, ["filingDate", "filing_date"])),
                80,
            ),
            registration_number=self._candidate_clip(
                self._candidate_text(self._first_present_value(preferred, ["registrationNumber", "regNo"])),
                120,
            ),
            petitioners=petitioners,
            respondents=respondents,
            judges=self._candidate_string_list(self._first_present_value(preferred, ["judges", "judge", "bench"])),
        )

    def _candidate_from_payload(self, value: Any) -> LegalMatterImportCandidate | None:
        if isinstance(value, LegalMatterImportCandidate):
            return value
        if isinstance(value, dict):
            return LegalMatterImportCandidate.model_validate(value)
        return None

    def _refresh_elapsed_seconds(self, snapshot: dict[str, Any]) -> int:
        created_at = snapshot.get("created_at")
        if not isinstance(created_at, datetime):
            return CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return max(0, int((datetime.now(timezone.utc) - created_at).total_seconds()))

    def _refresh_retry_elapsed_seconds(self, snapshot: dict[str, Any]) -> int:
        provider_freshness = self._provider_freshness_from_snapshot(snapshot)
        last_observed_at = self._datetime_from_metadata(
            provider_freshness.get("latest_observed_at")
            or provider_freshness.get("observed_at")
        )
        if not last_observed_at:
            return self._refresh_elapsed_seconds(snapshot)
        return max(0, int((datetime.now(timezone.utc) - last_observed_at).total_seconds()))

    def _bounded_max_wait(self, value: Any) -> int:
        try:
            seconds = int(value)
        except (TypeError, ValueError):
            seconds = CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS
        return max(10, min(seconds, CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS))

    def _active_cnr_import_snapshot(
        self,
        *,
        business_id: str,
        cnr_number: str,
    ) -> dict[str, Any] | None:
        preview_lookup = getattr(self.snapshot_repository, "find_latest_import_preview_by_cnr", None)
        if callable(preview_lookup):
            preview = preview_lookup(business_id, cnr_number)
            if (
                preview
                and not self._snapshot_is_expired(preview)
                and self._refresh_elapsed_seconds(preview) < CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS
            ):
                return preview

        refresh_lookup = getattr(self.snapshot_repository, "find_latest_import_refresh_by_cnr", None)
        if not callable(refresh_lookup):
            return None
        refresh_snapshot = refresh_lookup(business_id, cnr_number)
        if not refresh_snapshot:
            return None
        max_wait_seconds = self._bounded_max_wait(
            (refresh_snapshot.get("normalized_payload") or {}).get("max_wait_seconds")
        )
        if self._refresh_elapsed_seconds(refresh_snapshot) >= max_wait_seconds:
            return None
        if self._refresh_snapshot_status(refresh_snapshot) not in IMPORT_REFRESH_PENDING_STATUSES:
            return None
        return refresh_snapshot

    def _cnr_import_preview_response_from_snapshot(
        self,
        snapshot: dict[str, Any],
    ) -> LegalMatterImportPreviewResponse:
        normalized, _source_index = self._normalized_payload_and_source_index_from_snapshot(snapshot)
        court_record_facts = LegalCourtRecordFacts.model_validate(normalized.get("court_record_facts") or {})
        court_record_facts = court_record_facts.model_copy(
            update={"raw_snapshot_id": snapshot.get("snapshot_id")}
        )
        return LegalMatterImportPreviewResponse(
            snapshot_id=snapshot["snapshot_id"],
            snapshot_expires_at=self._snapshot_expires_at(snapshot),
            provider=LegalProviderSource.ecourts_india,
            checked_at=snapshot["created_at"],
            court_record_facts=court_record_facts,
            party_selection_options=build_import_party_selection_options(
                court_record_facts,
                provider_evidence=normalized,
            ),
            timeline_events=[
                LegalTimelineEventDraft.model_validate(self._preview_item_with_provider(item, snapshot))
                for item in normalized.get("timeline_events") or []
            ],
            orders=[
                LegalCourtOrderDraft.model_validate(self._preview_item_with_provider(item, snapshot))
                for item in normalized.get("orders") or []
            ],
            obligation_candidates=[],
            change_signals=[
                LegalChangeSignalDraft.model_validate(self._preview_item_with_provider(item, snapshot))
                for item in normalized.get("change_signals") or []
            ],
            warnings=[
                LegalProviderWarning.model_validate(item)
                for item in snapshot.get("warnings") or []
            ],
        )

    def _snapshot_expires_at(self, snapshot: dict[str, Any]) -> datetime:
        expires_at = snapshot.get("expires_at")
        if isinstance(expires_at, datetime):
            return expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        created_at = snapshot.get("created_at")
        if isinstance(created_at, datetime):
            created_at = created_at if created_at.tzinfo else created_at.replace(tzinfo=timezone.utc)
            return created_at + timedelta(days=90)
        return datetime.now(timezone.utc) + timedelta(days=90)

    def _snapshot_is_expired(self, snapshot: dict[str, Any]) -> bool:
        expires_at = snapshot.get("expires_at")
        if not isinstance(expires_at, datetime):
            return False
        expires_at = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)

    def _preview_item_with_provider(self, item: Any, snapshot: dict[str, Any]) -> Any:
        if not isinstance(item, dict):
            return item
        if item.get("provider"):
            return item
        provider = snapshot.get("provider") or LegalProviderSource.ecourts_india.value
        if isinstance(provider, LegalProviderSource):
            provider = provider.value
        return {**item, "provider": provider}

    def _refresh_snapshot_status(self, snapshot: dict[str, Any]) -> str:
        normalized = snapshot.get("normalized_payload") if isinstance(snapshot.get("normalized_payload"), dict) else {}
        status = str(normalized.get("status") or snapshot.get("status") or "refreshing")
        return status if status in IMPORT_REFRESH_PENDING_STATUSES else "refreshing"

    def _import_refresh_message(self, status: str) -> str:
        if status == "observed_case_detail":
            return "Checking that the latest court record has settled before saving."
        return "Checking latest court record. You can review the court match while we sync."

    def _import_refresh_freshness_baseline(
        self,
        refresh_snapshot: dict[str, Any],
        *,
        max_wait_seconds: int,
    ) -> dict[str, Any]:
        provider_transport = refresh_snapshot.get("provider_transport") or {}
        provider_freshness = (
            provider_transport.get("provider_freshness")
            if isinstance(provider_transport, dict)
            else None
        )
        baseline: dict[str, Any] = {
            "refresh_requested_at": refresh_snapshot.get("created_at"),
            "max_wait_seconds": max_wait_seconds,
        }
        if isinstance(provider_freshness, dict):
            baseline["baseline_provider_data_modified_at"] = provider_freshness.get(
                "first_observed_provider_data_modified_at"
            ) or provider_freshness.get("baseline_provider_data_modified_at")
            baseline["baseline_raw_payload_hash"] = (
                provider_freshness.get("first_raw_payload_hash")
                or provider_freshness.get("baseline_raw_payload_hash")
            )
            baseline["baseline_source_view_hash"] = (
                provider_freshness.get("first_source_view_hash")
                or provider_freshness.get("baseline_source_view_hash")
            )
        return baseline

    def _record_import_refresh_freshness(
        self,
        *,
        business_id: str,
        refresh_snapshot: dict[str, Any],
        provider_freshness: dict[str, Any],
    ) -> dict[str, Any] | None:
        provider_transport = refresh_snapshot.get("provider_transport") or {}
        existing = (
            provider_transport.get("provider_freshness")
            if isinstance(provider_transport, dict)
            else {}
        )
        merged = merge_provider_freshness(existing if isinstance(existing, dict) else {}, provider_freshness)
        snapshot_id = refresh_snapshot.get("snapshot_id")
        if snapshot_id:
            updated_snapshot = self.snapshot_repository.update_provider_freshness(
                business_id,
                str(snapshot_id),
                merged,
            )
            decision = merged.get("decision")
            log_provider_freshness(
                operation=(
                    "legal_import_refresh_timeout"
                    if decision == "refresh_timeout"
                    else "legal_import_source_still_settling"
                ),
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_refresh_check",
                snapshot_id=str(snapshot_id),
                provider_freshness=merged,
            )
            return updated_snapshot
        return None

    def _provider_freshness_from_snapshot(self, snapshot: dict[str, Any] | None) -> dict[str, Any]:
        provider_transport = (snapshot or {}).get("provider_transport")
        if not isinstance(provider_transport, dict):
            return {}
        provider_freshness = provider_transport.get("provider_freshness")
        return dict(provider_freshness) if isinstance(provider_freshness, dict) else {}

    def _first_import_source_is_settled(
        self,
        provider_freshness: dict[str, Any],
        *,
        elapsed_seconds: int,
    ) -> bool:
        if not provider_freshness:
            return False
        if provider_freshness.get("decision") == "freshness_proven":
            return True
        first_observed_at = self._datetime_from_metadata(provider_freshness.get("first_observed_at"))
        latest_observed_at = self._datetime_from_metadata(provider_freshness.get("latest_observed_at"))
        if not first_observed_at or not latest_observed_at:
            return False
        stable_seconds = max(0, int((latest_observed_at - first_observed_at).total_seconds()))
        return (
            int(provider_freshness.get("stable_observation_count") or 0) >= 2
            and stable_seconds >= CNR_IMPORT_STABLE_OBSERVATION_SECONDS
            and elapsed_seconds >= CNR_IMPORT_STABLE_OBSERVATION_SECONDS
        )

    def _mark_import_freshness_source_settled(
        self,
        result: dict[str, Any],
        provider_freshness: dict[str, Any],
    ) -> None:
        settled_freshness = {
            **provider_freshness,
            "settlement_decision": IMPORT_SETTLED_FRESHNESS,
            "settlement_reason": provider_freshness.get("reason") or "source_observation_settled",
        }
        provider_transport = dict(result.get("provider_transport") or {})
        provider_transport["provider_freshness"] = settled_freshness
        result["provider_transport"] = provider_transport
        result["refresh_freshness"] = settled_freshness

    def _datetime_from_metadata(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if value in (None, ""):
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _first_present_value(self, data: dict[str, Any], keys: list[str]) -> Any:
        for key in keys:
            if key in data and data[key] not in (None, "", [], {}):
                return data[key]
        return None

    def _candidate_text(self, value: Any) -> str | None:
        if value in (None, "", [], {}):
            return None
        return str(value).strip() or None

    def _candidate_clip(self, value: str | None, limit: int) -> str | None:
        if value is None:
            return None
        return value[:limit].strip() or value[:limit]

    def _candidate_string_list(self, value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item or "").strip()]
        text = self._candidate_text(value)
        return [text] if text else []
