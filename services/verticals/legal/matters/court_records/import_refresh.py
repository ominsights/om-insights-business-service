"""Legal matter provider import preview and refresh methods.

The import preview is progressive, but not permissive: search may show a
candidate so the lawyer can recognize the case, while only refreshed Case Detail
can produce a saveable preview. This file owns that refresh-first workflow and
keeps candidate snapshots separate from importable preview snapshots.

Freshness rule:
An import preview snapshot is saveable only when `provider_transport.import_freshness`
is `refreshed_case_detail`, which now means freshness-proven Case Detail rather
than a merely fetched Case Detail. If the provider returns immediate but unproven
Case Detail, store/continue an import refresh request instead.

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
from services.verticals.legal.providers.ecourts_india.freshness import (
    merge_provider_freshness,
)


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
            if isinstance(freshness, dict) and freshness.get("decision") != "freshness_proven":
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
        if elapsed_seconds < retry_after_seconds:
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=refresh_snapshot,
                status="refreshing",
                message="Checking latest court record. We will look again shortly.",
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
        if isinstance(freshness, dict) and freshness.get("decision") != "freshness_proven":
            self._record_import_refresh_freshness(
                business_id=business_id,
                refresh_snapshot=refresh_snapshot,
                provider_freshness=freshness,
            )
            if freshness.get("decision") == "refresh_timeout" or elapsed_seconds >= max_wait_seconds:
                return self._cnr_import_refresh_response_from_snapshot(
                    snapshot=refresh_snapshot,
                    status="refresh_timeout",
                    message="Court record is still updating. Try again later.",
                )
            return self._cnr_import_refresh_response_from_snapshot(
                snapshot=refresh_snapshot,
                status="refreshing",
                message="Court record is still updating. We will check again shortly.",
            )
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
        provider_transport["import_freshness"] = "refreshed_case_detail"
        if refresh_snapshot_id:
            provider_transport["refresh_snapshot_id"] = refresh_snapshot_id
        result = {**result, "provider_transport": provider_transport}
        normalized_payload = self._normalized_import_payload(result, obligations)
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
                "refreshed_case_detail": True,
            },
        )
        freshness = provider_transport.get("provider_freshness") if isinstance(provider_transport, dict) else None
        log_provider_freshness(
            operation="legal_provider_refresh_freshness_proven",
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
            snapshot_expires_at=snapshot["expires_at"],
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
        normalized_payload = {
            "status": "refreshing",
            "cnr_number": cnr_number,
            "retry_after_seconds": self._bounded_retry_after(refresh_result.get("retry_after_seconds")),
            "max_wait_seconds": CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS,
        }
        if candidate is not None:
            normalized_payload["candidate"] = candidate.model_dump(mode="json")
        provider_transport = refresh_result.get("provider_transport")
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
            provider_transport=provider_transport if isinstance(provider_transport, dict) else {},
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
                "retry_after_seconds": normalized_payload["retry_after_seconds"],
            },
        )
        log_provider_freshness(
            operation="legal_provider_refresh_requested",
            business_id=business_id,
            provider=LegalProviderSource.ecourts_india.value,
            request_kind="import_refresh_request",
            request_id=request_id,
            snapshot_id=snapshot["snapshot_id"],
            cnr_hash=stable_log_id(cnr_number),
            provider_freshness={},
        )
        return LegalMatterImportRefreshResponse(
            status="refreshing",
            cnr_number=cnr_number,
            provider=LegalProviderSource.ecourts_india,
            message="Checking latest court record. You can review the court match while we sync.",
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

    def _bounded_max_wait(self, value: Any) -> int:
        try:
            seconds = int(value)
        except (TypeError, ValueError):
            seconds = CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS
        return max(10, min(seconds, CNR_IMPORT_REFRESH_MAX_WAIT_SECONDS))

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
                "baseline_provider_data_modified_at"
            ) or provider_freshness.get("latest_observed_provider_data_modified_at")
            baseline["baseline_raw_payload_hash"] = (
                provider_freshness.get("baseline_raw_payload_hash")
                or provider_freshness.get("observed_raw_payload_hash")
            )
            baseline["baseline_source_view_hash"] = (
                provider_freshness.get("baseline_source_view_hash")
                or provider_freshness.get("observed_source_view_hash")
            )
        return baseline

    def _record_import_refresh_freshness(
        self,
        *,
        business_id: str,
        refresh_snapshot: dict[str, Any],
        provider_freshness: dict[str, Any],
    ) -> None:
        provider_transport = refresh_snapshot.get("provider_transport") or {}
        existing = (
            provider_transport.get("provider_freshness")
            if isinstance(provider_transport, dict)
            else {}
        )
        merged = merge_provider_freshness(existing if isinstance(existing, dict) else {}, provider_freshness)
        snapshot_id = refresh_snapshot.get("snapshot_id")
        if snapshot_id:
            self.snapshot_repository.update_provider_freshness(
                business_id,
                str(snapshot_id),
                merged,
            )
            decision = merged.get("decision")
            log_provider_freshness(
                operation=(
                    "legal_provider_refresh_timeout"
                    if decision == "refresh_timeout"
                    else "legal_provider_refresh_still_pending"
                ),
                business_id=business_id,
                provider=LegalProviderSource.ecourts_india.value,
                request_kind="import_refresh_check",
                snapshot_id=str(snapshot_id),
                provider_freshness=merged,
            )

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
