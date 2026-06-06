from __future__ import annotations

import json
import re
import threading
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError
from pymongo.errors import DuplicateKeyError

from adapters.context_engine_adapter import ContextEngineUnavailableError
from adapters.verticals.legal.order_pdf_adapter import LegalOrderPdfTransportAdapter
from models.billing_entitlements.enums import PlanCode
from models.verticals.legal import (
    READINESS_CHANGE_SIGNAL_LIMIT,
    READINESS_HEARING_NOTE_LIMIT,
    READINESS_LINKED_DOCUMENT_LIMIT,
    READINESS_MISSING_INPUT_LIMIT,
    READINESS_TIMELINE_HIGHLIGHT_LIMIT,
    READINESS_VERIFIED_OBLIGATION_LIMIT,
    AugmentLegalReadinessRequest,
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    ImportLegalMatterPreviewRequest,
    LegalCourtOrderDraft,
    LegalCourtRecordFacts,
    LegalCourtSnapshot,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalProviderWarning,
    LegalTimelineEventDraft,
    LinkLegalMatterDocumentsRequest,
    LinkLegalObligationProofDocumentsRequest,
    LinkLegalTimelineDocumentRequest,
    LogLegalHearingOutcomeRequest,
    MatterReadinessContext,
    RequestLegalObligationReviewRunRequest,
    ReviewLegalObligationRequest,
    ReviewState,
    UpdateLegalMatterRequest,
    normalize_court_status,
)
from models.verticals.legal.fingerprints import stable_normalized_payload_hash
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.errors import LegalProviderError
from services.verticals.legal.intelligence import LegalCourtIntelligenceService
from services.verticals.legal.intelligence.observations.writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.rules.registry import LegalIntelligenceRuleRegistry
from services.verticals.legal.matter_service import LegalMatterService
from services.verticals.legal.matters.ai_extraction.validator import (
    LegalAIExtractionValidator,
    ValidationOutcome,
)
from services.verticals.legal.matters.representation import reconcile_representation_context_after_refresh
from services.verticals.legal.matters.support.facade_dependencies import (
    LegalMatterCollaborators,
    LegalMatterDependencies,
    LegalMatterRepositories,
)
from services.verticals.legal.order_pdf_service import LegalOrderPdfDownloadService
from services.verticals.legal.providers.ecourts_india.source_view import EcourtsIndiaSourceViewBuilder
from services.verticals.legal.sync.source_diff import LegalCourtSourceDelta

BASELINE_SIGNAL_KINDS = {"next_date_seen", "orders_seen", "provider_warnings"}


def _source_settled_freshness(*, request_id: str | None = None, reason: str = "test_source_settled") -> dict:
    observed_at = datetime.now(timezone.utc).isoformat()
    return {
        "decision": "freshness_proven",
        "reason": reason,
        "refresh_requested_at": observed_at,
        "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
        "first_observed_provider_data_modified_at": "2026-05-02T00:00:00+00:00",
        "latest_observed_provider_data_modified_at": "2026-05-02T00:00:00+00:00",
        "first_observed_at": observed_at,
        "latest_observed_at": observed_at,
        "observed_at": observed_at,
        "detail_request_ids": [request_id] if request_id else [],
        "poll_attempts": 1,
        "stable_observation_count": 1,
        "elapsed_seconds": 1,
        "baseline_raw_payload_hash": "baseline-raw",
        "observed_raw_payload_hash": "observed-raw",
        "first_raw_payload_hash": "observed-raw",
        "latest_raw_payload_hash": "observed-raw",
        "baseline_source_view_hash": "baseline-source",
        "observed_source_view_hash": "observed-source",
        "first_source_view_hash": "observed-source",
        "latest_source_view_hash": "observed-source",
    }


def _unproven_observation_freshness(
    *,
    request_id: str | None = None,
    observed_at: datetime | None = None,
    raw_payload_hash: str = "observed-raw",
    source_view_hash: str = "observed-source",
) -> dict:
    observed_at_value = (observed_at or datetime.now(timezone.utc)).isoformat()
    return {
        "decision": "still_refreshing",
        "reason": "first_import_observation_without_saved_baseline",
        "baseline_provider_data_modified_at": None,
        "first_observed_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
        "latest_observed_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
        "first_observed_at": observed_at_value,
        "latest_observed_at": observed_at_value,
        "observed_at": observed_at_value,
        "baseline_raw_payload_hash": None,
        "observed_raw_payload_hash": raw_payload_hash,
        "first_raw_payload_hash": raw_payload_hash,
        "latest_raw_payload_hash": raw_payload_hash,
        "baseline_source_view_hash": None,
        "observed_source_view_hash": source_view_hash,
        "first_source_view_hash": source_view_hash,
        "latest_source_view_hash": source_view_hash,
        "detail_request_ids": [request_id] if request_id else [],
        "poll_attempts": 1,
        "stable_observation_count": 1,
        "elapsed_seconds": 1,
    }


def test_import_preview_request_enforces_provider_cnr_shape():
    request = ImportLegalMatterPreviewRequest(cnr_number=" apgu1e0015662025 ")

    assert request.cnr_number == "APGU1E0015662025"

    with pytest.raises(ValidationError):
        ImportLegalMatterPreviewRequest(cnr_number="ABC1234567890123")

    with pytest.raises(ValidationError):
        ImportLegalMatterPreviewRequest(cnr_number="ABCD01001566202X")


def test_generic_matter_create_rejects_browser_authored_representation_context():
    service, *_ = build_service()

    with pytest.raises(ValueError, match="import confirmation"):
        service.create_matter(
            "business-1",
            CreateLegalMatterRequest(
                title="Manual matter",
                court_name="Test Court",
                client_name="Alpha",
                client_role="petitioner",
                representation_context={
                    "source": "manual",
                    "status": "confirmed",
                    "represented_side": "petitioner",
                    "selection_mode": "single",
                    "represented_parties": [
                        {
                            "party_ref": "petitioner:0",
                            "side": "petitioner",
                            "ordinal": 1,
                            "name": "Alpha",
                        }
                    ],
                    "display": {
                        "client_name": "Alpha",
                        "client_role": "petitioner",
                        "opponent_name": None,
                    },
                },
            ),
        )


def test_generic_matter_create_rejects_duplicate_active_cnr():
    service, *_ = build_service()
    payload = CreateLegalMatterRequest(
        title="Manual matter",
        court_name="Test Court",
        client_name="Alpha",
        client_role="petitioner",
        cnr_number="DLHC010001232026",
    )

    service.create_matter("business-1", payload)

    with pytest.raises(ValueError, match="CNR already exists"):
        service.create_matter(
            "business-1",
            CreateLegalMatterRequest(
                title="Duplicate manual matter",
                court_name="Test Court",
                client_name="Alpha",
                client_role="petitioner",
                cnr_number="DLHC010001232026",
            ),
        )


def _normalized_action_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _fake_court_record_facts(
    *,
    cnr_number: str = "DLHC010001232026",
    case_status: str = "PENDING",
    next_date: str | None = "10/05/2026",
    title: str = "Alpha vs Beta",
    petitioners: list[str] | None = None,
    respondents: list[str] | None = None,
    provider_data_modified_at: datetime | None = datetime(2026, 5, 1, tzinfo=timezone.utc),
) -> LegalCourtRecordFacts:
    return LegalCourtRecordFacts(
        cnr_number=cnr_number,
        case_status=case_status,
        case_status_label=case_status.title(),
        petitioners=petitioners or ["Alpha"],
        respondents=respondents or ["Beta"],
        case_type="Writ Petition",
        case_type_label="Writ Petition",
        court_name="Delhi High Court",
        court_code="DLHC01",
        filing_number="Filing 1/2026",
        registration_date="2026-01-02",
        registration_number="WP 1/2026",
        case_number="WP 1/2026",
        filing_date="2026-01-01",
        next_date=next_date,
        advocates=[],
        judges=[],
        title=title,
        provider_data_modified_at=provider_data_modified_at,
        trust_state=LegalProviderTrustState.provider_verified,
    )


def _confirm_request(
    snapshot_id: str,
    *,
    represented_side: str = "petitioner",
    selected_party_refs: list[str] | None = None,
    selection_mode: str = "single",
) -> ConfirmLegalMatterImportRequest:
    return ConfirmLegalMatterImportRequest(
        snapshot_id=snapshot_id,
        representation={
            "represented_side": represented_side,
            "selected_party_refs": selected_party_refs or [f"{represented_side}:0"],
            "selection_mode": selection_mode,
        },
    )


def test_provider_excerpt_fields_trim_before_validation():
    long_text = "Court order text. " * 120

    order = LegalCourtOrderDraft(
        provider=LegalProviderSource.ecourts_india,
        order_id="order-long",
        text_excerpt=long_text,
        source_value_excerpt=long_text,
    )
    event = LegalTimelineEventDraft(
        provider=LegalProviderSource.ecourts_india,
        event_type="court_hearing",
        title="Long business text",
        source_value_excerpt=long_text,
    )

    assert order.text_excerpt is not None
    assert len(order.text_excerpt) == 2000
    assert order.source_value_excerpt is not None
    assert len(order.source_value_excerpt) == 1000
    assert event.source_value_excerpt is not None
    assert len(event.source_value_excerpt) == 1000


def test_court_snapshot_hash_ignores_sync_freshness_metadata_but_not_court_facts():
    base_payload = {
        "court_record_facts": {
            "matter_id": "matter-1",
            "title": "Alpha v Beta",
            "status": "active",
            "next_date": "2026-06-22",
            "provider_data_modified_at": datetime(2026, 5, 14, 0, 9, tzinfo=timezone.utc),
            "last_synced_at": datetime(2026, 5, 14, 0, 15, tzinfo=timezone.utc),
            "last_refresh_snapshot_id": "snap-a",
            "raw_snapshot_id": "raw-a",
            "sync_status": "no_changes",
            "updated_at": datetime(2026, 5, 14, 0, 15, tzinfo=timezone.utc),
        },
        "timeline_events": [
            {
                "event_date": "2026-05-11",
                "title": "CALL WITH IAS",
                "business_text": "IA pending call on 22-06-2026.",
                "raw_snapshot_id": "raw-a",
                "source_snapshot_id": "snap-a",
                "source_raw_path": "data.history[0].businessOnDate",
                "source_value_excerpt": "IA pending call on 22-06-2026.",
                "updated_at": datetime(2026, 5, 14, 0, 15, tzinfo=timezone.utc),
            }
        ],
        "provider_transport": {"request_id": "provider-request-a", "status": "success"},
        "source_index": {
            "business_on_date:2026-05-11": {
                "snapshot_id": "snap-a",
                "retained_until": "2026-08-12T00:00:00+00:00",
                "raw_payload_retained": True,
            }
        },
    }
    refreshed_payload = {
        **base_payload,
        "court_record_facts": {
            **base_payload["court_record_facts"],
            "provider_data_modified_at": datetime(2026, 5, 26, 14, 21, tzinfo=timezone.utc),
            "last_synced_at": datetime(2026, 5, 26, 14, 22, tzinfo=timezone.utc),
            "last_refresh_snapshot_id": "snap-b",
            "raw_snapshot_id": "raw-b",
            "updated_at": datetime(2026, 5, 26, 14, 22, tzinfo=timezone.utc),
        },
        "timeline_events": [
            {
                **base_payload["timeline_events"][0],
                "raw_snapshot_id": "raw-b",
                "source_snapshot_id": "snap-b",
                "source_raw_path": "data.courtCaseData.historyOfCaseHearings[0].businessOnDate",
                "updated_at": datetime(2026, 5, 26, 14, 22, tzinfo=timezone.utc),
            }
        ],
        "provider_transport": {"request_id": "provider-request-b", "status": "success"},
        "source_index": {
            "business_on_date:2026-05-11": {
                "snapshot_id": "snap-b",
                "retained_until": "2026-08-24T00:00:00+00:00",
                "raw_payload_retained": True,
            }
        },
    }
    changed_fact_payload = {
        **refreshed_payload,
        "court_record_facts": {
            **refreshed_payload["court_record_facts"],
            "next_date": "2026-07-01",
        },
    }

    assert stable_normalized_payload_hash(base_payload) == stable_normalized_payload_hash(refreshed_payload)
    assert stable_normalized_payload_hash(base_payload) != stable_normalized_payload_hash(changed_fact_payload)


class FakeCourtProvider:
    def __init__(self):
        self.refreshed = False
        self.refresh_request_count = 0
        self.refresh_detail_fetch_count = 0
        self.search_count = 0
        self.order_text_fetch_count = 0

    async def fetch_case_by_cnr(self, cnr_number: str, **kwargs):
        now = datetime.now(timezone.utc)
        court_record_facts = _fake_court_record_facts(
            cnr_number=cnr_number,
            next_date="04/05/2026",
        )
        return {
            "court_record_facts": court_record_facts,
            "timeline_events": [
                LegalTimelineEventDraft(
                    provider=LegalProviderSource.ecourts_india,
                    event_type="hearing",
                    event_date="2026-05-04",
                    title="Arguments",
                    description="Listed for arguments",
                    source_type="court_data",
                    source_ref="history-1",
                    confidence=0.8,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "orders": [
                LegalCourtOrderDraft(
                    provider=LegalProviderSource.ecourts_india,
                    order_id="order-1",
                    order_date="2026-04-01",
                    title="Order dated 01 Apr 2026",
                    text_available=False,
                    markdown_available=False,
                    source_ref="order-1",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "change_signals": [],
            "warnings": [],
            "snapshot": LegalCourtSnapshot(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-req-1",
                request_kind="case_by_cnr",
                request_hash="hash-1",
                normalized_payload={},
                raw_payload={"case": {"cnr": cnr_number}},
                warnings=[],
                created_at=now,
                stored=False,
            ),
        }

    async def refresh_case(self, cnr_number: str, **kwargs):
        now = datetime.now(timezone.utc)
        self.refreshed = True
        court_record_facts = _fake_court_record_facts(
            cnr_number=cnr_number,
            next_date="10/05/2026",
        )
        return {
            "court_record_facts": court_record_facts,
            "timeline_events": [
                LegalTimelineEventDraft(
                    provider=LegalProviderSource.ecourts_india,
                    event_type="hearing",
                    event_date="2026-05-10",
                    title="Fresh listing",
                    description="Listed after refresh",
                    source_type="court_data",
                    source_ref="history-2",
                    confidence=0.8,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "orders": [
                LegalCourtOrderDraft(
                    provider=LegalProviderSource.ecourts_india,
                    order_id="order-2",
                    order_date="2026-05-10",
                    title="Order dated 10 May 2026",
                    text_available=False,
                    markdown_available=False,
                    source_ref="order-2",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "change_signals": [],
            "warnings": [],
            "snapshot": LegalCourtSnapshot(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-refresh-1",
                request_kind="case_refresh",
                request_hash="hash-refresh-1",
                normalized_payload={},
                raw_payload={"case": {"cnr": cnr_number, "next": "10/05/2026"}},
                warnings=[],
                created_at=now,
                stored=False,
            ),
        }

    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        self.refresh_detail_fetch_count += 1
        return await self.refresh_case(cnr_number, **kwargs)

    async def request_case_refresh(self, cnr_number: str, **kwargs):
        self.refresh_request_count += 1
        result = await self.refresh_case(cnr_number, **kwargs)
        freshness = _source_settled_freshness(request_id=kwargs.get("request_id"))
        result["refresh_freshness"] = freshness
        result["provider_transport"] = {"provider_freshness": freshness}
        return result

    async def request_case_refresh_ack(self, cnr_number: str, **kwargs):
        now = datetime.now(timezone.utc)
        self.refresh_request_count += 1
        self.refreshed = True
        return {
            "status": "refresh_requested",
            "cnr_number": cnr_number,
            "retry_after_seconds": 10,
            "warnings": [],
            "snapshot": LegalCourtSnapshot(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-refresh-request-1",
                request_kind="case_refresh_request",
                request_hash="hash-refresh-request-1",
                normalized_payload={
                    "status": "refresh_requested",
                    "cnr_number": cnr_number,
                },
                raw_payload={"refresh": {"cnr": cnr_number}},
                warnings=[],
                created_at=now,
                stored=False,
            ),
        }

    async def search_cases(self, query: str, **kwargs):
        self.search_count += 1
        cnr_number = query.strip().upper()
        return {
            "results": [
                {
                    "cnr": cnr_number,
                    "caseType": "Writ Petition",
                    "caseStatus": "PENDING",
                    "nextHearingDate": "04/05/2026",
                    "petitioners": ["Alpha"],
                    "respondents": ["Beta"],
                    "courtCode": "DLHC01",
                    "judges": ["Justice Example"],
                    "registrationNumber": "WP 1/2026",
                }
            ],
            "warnings": [],
        }

    def normalize_retained_case_detail(self, raw: dict, *, request_kind: str = "retained_case_detail"):
        case = raw.get("case") or {}
        cnr_number = case.get("cnr") or "DLHC010001232026"
        next_date = case.get("next") or "04/05/2026"
        now = datetime.now(timezone.utc)
        court_record_facts = _fake_court_record_facts(
            cnr_number=cnr_number,
            next_date=next_date,
            petitioners=case.get("petitioners") or None,
            respondents=case.get("respondents") or None,
        )
        return {
            "court_record_facts": court_record_facts,
            "timeline_events": [
                LegalTimelineEventDraft(
                    provider=LegalProviderSource.ecourts_india,
                    event_type="hearing",
                    event_date="2026-04-01",
                    title="Arguments from retained raw",
                    description="Listed for arguments. Order available.",
                    source_type="court_data",
                    source_ref="cached-history-1",
                    source_order_id="order-1",
                    source_order_ids=["order-1"],
                    confidence=0.8,
                    review_status="unreviewed",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "orders": [
                LegalCourtOrderDraft(
                    provider=LegalProviderSource.ecourts_india,
                    order_id="order-1",
                    order_date="2026-04-01",
                    title="Order dated 01 Apr 2026",
                    filename=(None if (raw.get("case") or {}).get("no_order_filename") else "order-1.pdf"),
                    order_url=(raw.get("case") or {}).get("order_url"),
                    text_available=False,
                    markdown_available=False,
                    source_ref="cached-order-1",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "change_signals": [],
            "warnings": [],
            "source_index": {
                "cached-history-1": {
                    "source_ref": "cached-history-1",
                    "source_type": "timeline_event",
                    "raw_path": "$.case.history[0]",
                    "raw_paths": ["$.case.history[0]"],
                    "raw_keys": ["businessOnDate", "hearingDate"],
                    "raw_value_excerpt": "Listed for arguments. Order available.",
                }
            },
            "snapshot": LegalCourtSnapshot(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-req-1",
                request_kind=request_kind,
                request_hash="hash-renormalized-1",
                normalized_payload={},
                raw_payload=None,
                warnings=[],
                created_at=now,
                stored=False,
            ),
        }

    async def fetch_order_text(self, *args, **kwargs):
        self.order_text_fetch_count += 1
        raise AssertionError("Default legal matter flows must not call provider Order + AI")


class MissingCourtProvider(FakeCourtProvider):
    async def fetch_case_by_cnr(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_NOT_FOUND",
            message="The court record was not found",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=404,
        )

    async def request_case_refresh(self, cnr_number: str, **kwargs):
        return await self.request_case_refresh_ack(cnr_number, **kwargs)

    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_NOT_FOUND",
            message="The court record was not found",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=404,
        )


class RefreshDetailCourtProvider(FakeCourtProvider):
    async def refresh_case_detail(self, cnr_number: str, **kwargs):
        return await self.refresh_case(cnr_number, **kwargs)


class MissingThenRefreshDetailCourtProvider(RefreshDetailCourtProvider):
    async def fetch_case_by_cnr(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_NOT_FOUND",
            message="The court record was not found",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=404,
        )


class PendingRefreshDetailCourtProvider(FakeCourtProvider):
    async def request_case_refresh(self, cnr_number: str, **kwargs):
        return await self.request_case_refresh_ack(cnr_number, **kwargs)

    async def refresh_case_detail(self, cnr_number: str, **kwargs):
        return await self.request_case_refresh_ack(cnr_number, **kwargs)

    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_REFRESH_PENDING",
            message="Refreshed case detail is still being prepared",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=202,
        )


class StaleSuccessfulRefreshDetailCourtProvider(PendingRefreshDetailCourtProvider):
    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        result = await self.refresh_case(cnr_number, **kwargs)
        result["refresh_freshness"] = {
            "decision": "still_refreshing",
            "reason": "provider_date_modified_not_advanced",
            "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "latest_observed_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "baseline_raw_payload_hash": "baseline-raw",
            "observed_raw_payload_hash": "observed-raw",
            "baseline_source_view_hash": "baseline-source",
            "observed_source_view_hash": "baseline-source",
            "detail_request_ids": [kwargs.get("request_id")],
            "poll_attempts": 1,
            "elapsed_seconds": 20,
        }
        return result


class ImmediateUnprovenRefreshDetailCourtProvider(FakeCourtProvider):
    async def request_case_refresh(self, cnr_number: str, **kwargs):
        self.refresh_request_count += 1
        result = await self.refresh_case(cnr_number, **kwargs)
        result["refresh_freshness"] = _unproven_observation_freshness(
            request_id=kwargs.get("request_id")
        )
        result["provider_transport"] = {
            "provider_freshness": result["refresh_freshness"],
        }
        return result

    async def refresh_case_detail(self, cnr_number: str, **kwargs):
        result = await self.refresh_case(cnr_number, **kwargs)
        result["refresh_freshness"] = {
            "decision": "still_refreshing",
            "reason": "provider_date_modified_not_advanced",
            "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "latest_observed_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
            "baseline_raw_payload_hash": "baseline-raw",
            "observed_raw_payload_hash": "observed-raw",
            "baseline_source_view_hash": "baseline-source",
            "observed_source_view_hash": "baseline-source",
            "detail_request_ids": [kwargs.get("request_id")],
            "poll_attempts": 1,
            "elapsed_seconds": 1,
        }
        result["provider_transport"] = {
            "provider_freshness": result["refresh_freshness"],
        }
        return result


class StableObservedRefreshDetailCourtProvider(ImmediateUnprovenRefreshDetailCourtProvider):
    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        self.refresh_detail_fetch_count += 1
        result = await self.refresh_case(cnr_number, **kwargs)
        result["refresh_freshness"] = _unproven_observation_freshness(
            request_id=kwargs.get("request_id"),
        )
        result["provider_transport"] = {
            "provider_freshness": result["refresh_freshness"],
        }
        return result


class PendingRefreshRateLimitedCourtProvider(PendingRefreshDetailCourtProvider):
    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_RATE_LIMITED",
            message="The court data provider rate limit was reached",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=429,
            retry_after_seconds=17,
        )


class MissingThenPendingRefreshDetailCourtProvider(PendingRefreshDetailCourtProvider):
    async def fetch_case_by_cnr(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_NOT_FOUND",
            message="The court record was not found",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=404,
        )


class RetainedCaseDetailButRefreshPendingProvider(FakeCourtProvider):
    async def request_case_refresh(self, cnr_number: str, **kwargs):
        return await self.request_case_refresh_ack(cnr_number, **kwargs)

    async def fetch_case_detail_after_refresh(self, cnr_number: str, **kwargs):
        raise LegalProviderError(
            code="LEGAL_PROVIDER_REFRESH_PENDING",
            message="Refreshed case detail is still being prepared",
            provider=LegalProviderSource.ecourts_india.value,
            status_code=202,
        )


class FakeSnapshotRepository:
    RETENTION_EPHEMERAL_PREVIEW = "ephemeral_preview"
    RETENTION_ACTIVE_SOURCE = "active_matter_source"
    RETENTION_COMPACTED_SOURCE = "compacted_matter_source"
    RETENTION_DELETED_TOMBSTONE = "deleted_matter_tombstone"

    def __init__(self):
        self.snapshots = {}

    def create_snapshot(self, **kwargs):
        now = datetime.now(timezone.utc)
        snapshot_id = kwargs.pop("snapshot_id", None) or str(uuid4())
        matter_id = kwargs.pop("matter_id", None)
        retention_state = kwargs.pop("retention_state", None) or (
            "active_matter_source" if matter_id else "ephemeral_preview"
        )
        expires_at = None if retention_state == "active_matter_source" else now + timedelta(days=90)
        source_index = self._with_source_index_snapshot_metadata(
            kwargs.pop("source_index", {}) or {},
            snapshot_id=snapshot_id,
            raw_payload_retained=kwargs.get("raw_payload") is not None,
        )
        snapshot = {
            "snapshot_id": snapshot_id,
            "business_id": kwargs["business_id"],
            "matter_id": matter_id,
            "status": "previewed",
            "expires_at": expires_at,
            "created_at": now,
            "updated_at": now,
            "retention_state": retention_state,
            "compacted_at": None,
            "source_index": source_index,
            **kwargs,
        }
        self.snapshots[snapshot_id] = snapshot
        return snapshot

    def find_by_id(self, business_id: str, snapshot_id: str, *, include_expired: bool = False):
        snapshot = self.snapshots.get(snapshot_id)
        if snapshot and snapshot["business_id"] == business_id:
            return snapshot
        return None

    def find_latest_import_refresh_by_cnr(self, business_id: str, cnr_number: str):
        matches = [
            snapshot
            for snapshot in self.snapshots.values()
            if snapshot["business_id"] == business_id
            and snapshot.get("request_kind") == "import_refresh_request"
            and (snapshot.get("normalized_payload") or {}).get("cnr_number") == cnr_number
            and snapshot.get("is_active", True)
        ]
        matches.sort(key=lambda item: item.get("created_at"), reverse=True)
        return matches[0] if matches else None

    def find_latest_import_preview_by_cnr(self, business_id: str, cnr_number: str):
        matches = [
            snapshot
            for snapshot in self.snapshots.values()
            if snapshot["business_id"] == business_id
            and snapshot.get("request_kind") == "import_cnr_preview"
            and (snapshot.get("normalized_payload") or {}).get("cnr_number") == cnr_number
            and (snapshot.get("provider_transport") or {}).get("import_freshness") == "source_settled"
            and snapshot.get("is_active", True)
        ]
        matches.sort(key=lambda item: item.get("created_at"), reverse=True)
        return matches[0] if matches else None

    def update_provider_freshness(self, business_id: str, snapshot_id: str, provider_freshness: dict):
        snapshot = self.find_by_id(business_id, snapshot_id, include_expired=True)
        if not snapshot:
            return None
        provider_transport = dict(snapshot.get("provider_transport") or {})
        provider_transport["provider_freshness"] = dict(provider_freshness or {})
        snapshot["provider_transport"] = provider_transport
        snapshot["updated_at"] = datetime.now(timezone.utc)
        return snapshot

    def mark_confirmed(self, business_id: str, snapshot_id: str, matter_id: str, *, source_index: dict | None = None):
        snapshot = self.find_by_id(business_id, snapshot_id)
        if not snapshot:
            return None
        snapshot["matter_id"] = matter_id
        snapshot["status"] = "confirmed"
        snapshot["retention_state"] = "active_matter_source"
        snapshot["expires_at"] = None
        next_source_index = source_index if source_index is not None else snapshot.get("source_index")
        if next_source_index:
            snapshot["source_index"] = self._with_source_index_snapshot_metadata(
                next_source_index,
                snapshot_id=snapshot_id,
                raw_payload_retained=snapshot.get("raw_payload") is not None,
            )
        return snapshot

    def _with_source_index_snapshot_metadata(
        self,
        source_index: dict,
        *,
        snapshot_id: str,
        raw_payload_retained: bool,
    ):
        next_index = {}
        for source_ref, entry in source_index.items():
            if not isinstance(entry, dict):
                continue
            metadata = {
                **entry,
                "snapshot_id": snapshot_id,
                "raw_payload_retained": raw_payload_retained,
            }
            metadata.pop("retained_until", None)
            next_index[str(source_ref)] = metadata
        return next_index

    def soft_delete_by_matter(self, business_id: str, matter_id: str):
        count = 0
        for snapshot in self.snapshots.values():
            if (
                snapshot["business_id"] == business_id
                and snapshot.get("matter_id") == matter_id
                and snapshot.get("is_active", True)
            ):
                snapshot["is_active"] = False
                snapshot["status"] = "deleted"
                count += 1
        return count

    def hard_delete_by_matter(self, business_id: str, matter_id: str):
        matching = [
            snapshot_id
            for snapshot_id, snapshot in self.snapshots.items()
            if snapshot["business_id"] == business_id and snapshot.get("matter_id") == matter_id
        ]
        for snapshot_id in matching:
            self.snapshots.pop(snapshot_id, None)
        return len(matching)

    def compact_active_matter_snapshots(
        self,
        *,
        business_id: str,
        matter_id: str,
        keep_snapshot_ids=None,
        keep_latest_full=2,
    ):
        keep_ids = {str(item) for item in (keep_snapshot_ids or []) if str(item or "").strip()}
        active = [
            snapshot
            for snapshot in self.snapshots.values()
            if snapshot["business_id"] == business_id
            and snapshot.get("matter_id") == matter_id
            and snapshot.get("retention_state") == "active_matter_source"
            and snapshot.get("raw_payload") is not None
        ]
        active.sort(key=lambda item: item.get("created_at"), reverse=True)
        kept_full = set()
        compacted = 0
        for snapshot in active:
            if snapshot["snapshot_id"] in keep_ids:
                kept_full.add(snapshot["snapshot_id"])
                continue
            if len(kept_full) < keep_latest_full:
                kept_full.add(snapshot["snapshot_id"])
                continue
            snapshot["raw_payload"] = None
            snapshot["retention_state"] = "compacted_matter_source"
            snapshot["compacted_at"] = datetime.now(timezone.utc)
            compacted += 1
        return compacted


class FakeMatterRepository:
    def __init__(self):
        self.matters = {}
        self.raise_duplicate_snapshot_once: str | None = None

    def find_by_import_snapshot(self, business_id: str, snapshot_id: str):
        return next(
            (
                matter
                for matter in self.matters.values()
                if matter["business_id"] == business_id
                and matter.get("import_snapshot_id") == snapshot_id
                and matter["is_active"]
            ),
            None,
        )

    def find_active_by_cnr(self, business_id: str, cnr_number: str):
        return next(
            (
                matter
                for matter in self.matters.values()
                if matter["business_id"] == business_id
                and matter.get("cnr_number") == cnr_number
                and matter["is_active"]
            ),
            None,
        )

    def find_active_project_by_cnr(self, business_id: str, cnr_number: str):
        return next(
            (
                matter
                for matter in self.matters.values()
                if matter["business_id"] == business_id
                and matter.get("cnr_number") == cnr_number
                and matter.get("linked_project_id")
                and matter["is_active"]
            ),
            None,
        )

    def find_project_by_cnr(self, business_id: str, cnr_number: str):
        return next(
            (
                matter
                for matter in sorted(
                    self.matters.values(),
                    key=lambda item: (
                        bool(item.get("is_active")),
                        item.get("updated_at"),
                    ),
                    reverse=True,
                )
                if matter["business_id"] == business_id
                and matter.get("cnr_number") == cnr_number
                and matter.get("linked_project_id")
            ),
            None,
        )

    def find_by_id(self, business_id: str, matter_id: str):
        matter = self.matters.get(matter_id)
        if matter and matter["business_id"] == business_id and matter["is_active"]:
            return matter
        return None

    def list(self, business_id: str, **kwargs):
        matters = [
            matter for matter in self.matters.values() if matter["business_id"] == business_id and matter["is_active"]
        ]
        page = max(int(kwargs.get("page") or 1), 1)
        page_size = max(int(kwargs.get("page_size") or len(matters) or 1), 1)
        start = (page - 1) * page_size
        end = start + page_size
        return matters[start:end], len(matters)

    def list_for_dashboard(self, business_id: str):
        matters = [
            matter for matter in self.matters.values() if matter["business_id"] == business_id and matter["is_active"]
        ]
        return matters, len(matters)

    def count_active_matters_by_statuses(self, business_id: str, statuses: list[str] | tuple[str, ...]) -> int:
        status_set = {str(status).lower() for status in statuses}
        return sum(
            1
            for matter in self.matters.values()
            if matter["business_id"] == business_id
            and matter["is_active"]
            and str(matter.get("status") or "").lower() in status_set
        )

    def create(self, business_id: str, payload: dict):
        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        matter = {
            "matter_id": matter_id,
            "business_id": business_id,
            **payload,
            "next_date_source": "manual",
            "last_verified_at": None,
            "import_snapshot_id": None,
            "import_provider": None,
            "imported_at": None,
            "last_synced_at": None,
            "sync_status": None,
            "last_refresh_snapshot_id": None,
            "trust_state": None,
            "pending_brief_update_source_count": 0,
            "last_intelligence_brief_refreshed_at": None,
            "brief_source_status": "clean",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        matter["linked_document_links"] = [
            {"document_id": document_id, "role": "other"} for document_id in matter.get("linked_document_ids") or []
        ]
        self.matters[matter_id] = matter
        return matter

    def create_from_import(
        self,
        business_id: str,
        payload: dict,
        *,
        snapshot_id: str,
        provider: str,
    ):
        if self.raise_duplicate_snapshot_once == snapshot_id:
            self.raise_duplicate_snapshot_once = None
            self.create_from_import(
                business_id,
                payload,
                snapshot_id=snapshot_id,
                provider=provider,
            )
            raise DuplicateKeyError("duplicate import_snapshot_id")
        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        matter = {
            "matter_id": matter_id,
            "business_id": business_id,
            **payload,
            "next_date_source": provider,
            "last_verified_at": None,
            "import_snapshot_id": snapshot_id,
            "import_provider": provider,
            "imported_at": now,
            "last_synced_at": now,
            "sync_status": "imported",
            "last_refresh_snapshot_id": snapshot_id,
            "last_diffed_court_snapshot_id": snapshot_id,
            "last_court_source_diff_at": now,
            "last_court_source_diff_count": 0,
            "last_material_court_source_diff_count": 0,
            "trust_state": "ai_extracted_needs_review",
            "pending_brief_update_source_count": 0,
            "last_intelligence_brief_refreshed_at": None,
            "brief_source_status": "clean",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        matter["linked_document_links"] = [
            {"document_id": document_id, "role": "other"} for document_id in matter.get("linked_document_ids") or []
        ]
        self.matters[matter_id] = matter
        return matter

    def update(self, business_id: str, matter_id: str, payload):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter.update(payload)
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def link_documents(self, business_id: str, matter_id: str, linked_documents: list):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        links = [
            {
                "document_id": link.document_id,
                "role": getattr(link.role, "value", link.role),
            }
            for link in linked_documents
        ]
        matter["linked_document_links"] = links
        matter["linked_document_ids"] = [link["document_id"] for link in links]
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def append_document_link(self, business_id: str, matter_id: str, link):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        links = list(matter.get("linked_document_links") or [])
        if not any(item.get("document_id") == link.document_id for item in links):
            links.append(
                {
                    "document_id": link.document_id,
                    "role": getattr(link.role, "value", link.role),
                }
            )
        matter["linked_document_links"] = links
        matter["linked_document_ids"] = [item["document_id"] for item in links]
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def mark_checked(
        self,
        business_id: str,
        matter_id: str,
        *,
        sync_status: str,
        snapshot_id: str | None = None,
        provider_state: dict | None = None,
        successful: bool = True,
        diff_base_snapshot_id: str | None = None,
        source_diff_count: int | None = None,
        material_source_diff_count: int | None = None,
    ):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        if successful:
            matter["last_synced_at"] = datetime.now(timezone.utc)
        else:
            matter["last_sync_failed_at"] = datetime.now(timezone.utc)
        matter["sync_status"] = sync_status
        matter["last_refresh_snapshot_id"] = snapshot_id
        if successful and snapshot_id:
            matter["last_diffed_court_snapshot_id"] = snapshot_id
        if diff_base_snapshot_id:
            matter["last_court_source_diff_base_snapshot_id"] = diff_base_snapshot_id
        if source_diff_count is not None:
            matter["last_court_source_diff_count"] = source_diff_count
            matter["last_court_source_diff_at"] = datetime.now(timezone.utc)
        if material_source_diff_count is not None:
            matter["last_material_court_source_diff_count"] = material_source_diff_count
        if provider_state:
            matter.update(provider_state)
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def update_next_date_from_hearing_note(self, business_id: str, matter_id: str, *, next_date: str):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter["next_date"] = next_date
        matter["next_date_source"] = "post_hearing_note"
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def hard_delete(self, business_id: str, matter_id: str):
        matter = self.matters.get(matter_id)
        if not matter or matter.get("business_id") != business_id:
            return None
        return self.matters.pop(matter_id)

    def create_deletion_tombstone(self, business_id: str, matter: dict):
        self.deleted_tombstone = {
            "business_id": business_id,
            "matter_id": matter.get("matter_id"),
            "cnr_number": matter.get("cnr_number"),
        }

    def find_deleted_by_cnr(self, business_id: str, cnr_number: str):
        tombstone = getattr(self, "deleted_tombstone", None)
        if tombstone and tombstone["business_id"] == business_id and tombstone.get("cnr_number") == cnr_number:
            return tombstone
        return None

    def mark_brief_update_state(self, business_id: str, matter_id: str, *, pending_count: int, status: str):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter["pending_brief_update_source_count"] = pending_count
        matter["brief_source_status"] = status
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter

    def mark_intelligence_brief_refreshed(self, business_id: str, matter_id: str, *, pending_count: int = 0):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter["pending_brief_update_source_count"] = pending_count
        matter["brief_source_status"] = "clean" if pending_count == 0 else "brief_update_available"
        matter["last_intelligence_brief_refreshed_at"] = datetime.now(timezone.utc)
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter


class FakeDocumentRepository:
    def __init__(self):
        self.documents = {
            "doc-1": {
                "document_id": "doc-1",
                "business_id": "business-1",
                "status": "processed",
                "chunks_count": 1,
                "content_sha256": "doc-1-content",
            },
            "doc-2": {
                "document_id": "doc-2",
                "business_id": "business-1",
                "status": "processed",
                "chunks_count": 1,
                "content_sha256": "doc-2-content",
            },
        }

    def find_by_id(self, document_id: str, business_id: str):
        document = self.documents.get(document_id)
        if document and document["business_id"] == business_id:
            return document
        return None

    def find_by_ids(self, business_id: str, document_ids: list[str]):
        return [
            document
            for document_id in dict.fromkeys(document_ids)
            if (document := self.documents.get(document_id)) and document["business_id"] == business_id
        ]


class FakeWorkflowRepository:
    SOURCE_INDEX_ONLY_TIMELINE_FIELDS = {
        "source_raw_path",
        "source_raw_paths",
        "source_raw_keys",
        "source_value_excerpt",
    }

    def __init__(self, id_key: str):
        self.id_key = id_key
        self.rows = []

    def create_many(self, *, business_id: str, matter_id: str, snapshot_id: str, **kwargs):
        now = datetime.now(timezone.utc)
        source = kwargs.get("events") or kwargs.get("actions") or kwargs.get("changes") or []
        created = []
        for row in source:
            if self.id_key == "event_id":
                row = {key: value for key, value in row.items() if key not in self.SOURCE_INDEX_ONLY_TIMELINE_FIELDS}
            item_id = str(uuid4())
            source_type = (row.get("provenance") or {}).get("source_type")
            if not source_type:
                source_type = "provider_import" if snapshot_id else "user_manual"
            provenance = row.get("provenance") or {
                "source_type": source_type,
                "confidence": ("cannot_determine" if row.get("trust_state") == "cannot_determine" else None),
                "source_snapshot_id": snapshot_id,
                "source_document_ids": ([row["source_document_id"]] if row.get("source_document_id") else None),
                "source_refs": [row["source_ref"]] if row.get("source_ref") else None,
                "extraction_run_id": row.get("extraction_run_id"),
                "tool_slug": row.get("tool_slug"),
                "source_model": None,
                "prompt_version": None,
                "extracted_at": None,
                "metadata": {},
            }
            item = {
                self.id_key: item_id,
                "business_id": business_id,
                "matter_id": matter_id,
                **row,
                "provenance": provenance,
                "review_state": row.get("review_state")
                or (
                    ReviewState.AI_SUGGESTED.value
                    if source_type in {"ai_extracted", "ai_enhanced"}
                    else ReviewState.CONFIRMED.value
                ),
                "source_snapshot_id": snapshot_id,
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
            created.append(item)
            self.rows.append(item)
        return created

    def create_one(self, *, business_id: str, matter_id: str, snapshot_id: str | None, event: dict):
        return self.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=snapshot_id,
            events=[event],
        )[0]

    def list_by_matter(
        self,
        *,
        business_id: str,
        matter_id: str,
        include_dismissed: bool = False,
        review_status: str | None = None,
        lifecycle_status: str | None = None,
        source_type: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ):
        rows = [
            row
            for row in self.rows
            if row["business_id"] == business_id
            and row["matter_id"] == matter_id
            and row["is_active"]
            and row.get("is_obligation") is not False
            and row.get("change_kind") not in BASELINE_SIGNAL_KINDS
            and not self._is_non_material_signal(row)
            and (include_dismissed or row.get("review_status") != "dismissed")
            and (not review_status or row.get("review_status") == review_status)
            and (not lifecycle_status or row.get("lifecycle_status") == lifecycle_status)
            and (not source_type or (row.get("provenance") or {}).get("source_type") == source_type)
        ]
        if offset > 0:
            rows = rows[offset:]
        if limit is not None:
            rows = rows[:limit]
        return rows

    def count_by_matter(self, **kwargs):
        kwargs["limit"] = None
        kwargs["offset"] = 0
        return len(self.list_by_matter(**kwargs))

    def list_by_matters(
        self,
        *,
        business_id: str,
        matter_ids: list[str],
        include_dismissed: bool = False,
    ):
        matter_id_set = set(matter_ids)
        return [
            row
            for row in self.rows
            if row["business_id"] == business_id
            and row["matter_id"] in matter_id_set
            and row["is_active"]
            and row.get("is_obligation") is not False
            and row.get("change_kind") not in BASELINE_SIGNAL_KINDS
            and not self._is_non_material_signal(row)
            and (include_dismissed or row.get("review_status") != "dismissed")
        ]

    def list_order_actions_by_matter(self, *, business_id: str, matter_id: str):
        return [
            row
            for row in self.rows
            if row.get("source_order_id")
            and row["business_id"] == business_id
            and row["matter_id"] == matter_id
            and row["is_active"]
        ]

    def link_document_by_event_id(self, *, business_id: str, matter_id: str, event_id: str, document_id: str):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                row["linked_document_id"] = row.get("linked_document_id") or document_id
                row["linked_document_ids"] = list(
                    dict.fromkeys(
                        [
                            *(row.get("linked_document_ids") or []),
                            document_id,
                        ]
                    )
                )
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def unlink_document_by_event_id(self, *, business_id: str, matter_id: str, event_id: str, document_id: str):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                linked_document_ids = [
                    current_id for current_id in (row.get("linked_document_ids") or []) if current_id != document_id
                ]
                note_document_ids = [
                    current_id for current_id in (row.get("note_document_ids") or []) if current_id != document_id
                ]
                row["linked_document_ids"] = linked_document_ids
                row["note_document_ids"] = note_document_ids
                row["linked_document_id"] = linked_document_ids[0] if linked_document_ids else None
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def link_document_to_order(
        self,
        *,
        business_id: str,
        matter_id: str,
        document_id: str,
        order_id: str | None,
        order_date: str | None,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and (row.get("source_order_id") == order_id or order_id in (row.get("source_order_ids") or []))
                and row["is_active"]
            ):
                row["linked_document_id"] = row.get("linked_document_id") or document_id
                row["linked_document_ids"] = list(
                    dict.fromkeys(
                        [
                            *(row.get("linked_document_ids") or []),
                            document_id,
                        ]
                    )
                )
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_date") == order_date
                and row["is_active"]
            ):
                row["linked_document_id"] = row.get("linked_document_id") or document_id
                row["linked_document_ids"] = list(
                    dict.fromkeys(
                        [
                            *(row.get("linked_document_ids") or []),
                            document_id,
                        ]
                    )
                )
                row["source_order_id"] = row.get("source_order_id") or order_id
                row["source_order_ids"] = list(
                    dict.fromkeys(
                        [
                            *(row.get("source_order_ids") or []),
                            *([order_id] if order_id else []),
                        ]
                    )
                )
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def annotate_event_note(
        self,
        *,
        business_id: str,
        matter_id: str,
        event_id: str,
        note: str,
        directions: list[str],
        document_ids: list[str],
        updated_by: str,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                row["hearing_note"] = note
                row["note_directions"] = directions
                prior_note_document_ids = set(row.get("note_document_ids") or [])
                retained_non_note_links = [
                    current_id
                    for current_id in (row.get("linked_document_ids") or [])
                    if current_id not in prior_note_document_ids
                ]
                row["note_document_ids"] = list(dict.fromkeys(document_ids))
                row["linked_document_ids"] = list(
                    dict.fromkeys(
                        [
                            *retained_non_note_links,
                            *row["note_document_ids"],
                        ]
                    )
                )
                row["linked_document_id"] = row["linked_document_ids"][0] if row["linked_document_ids"] else None
                row["note_updated_at"] = datetime.now(timezone.utc)
                row["note_updated_by"] = updated_by
                row["review_status"] = "verified"
                row["review_state"] = ReviewState.CONFIRMED.value
                row["trust_state"] = "user_verified"
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def replace_post_hearing_directions(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_event_id: str,
        snapshot_id: str | None,
        actions: list[dict],
    ):
        existing = [
            row
            for row in self.rows
            if row["business_id"] == business_id
            and row["matter_id"] == matter_id
            and row.get("source_event_id") == source_event_id
            and row.get("review_metadata", {}).get("created_from") == "post_hearing_quick_capture"
            and row["is_active"]
        ]
        existing_by_key = {}
        for row in existing:
            key = _normalized_action_text(row.get("description"))
            if key and key not in existing_by_key:
                existing_by_key[key] = row
            else:
                row["is_active"] = False
                row["status"] = "superseded"
                row["lifecycle_status"] = "superseded"

        desired_by_key = {
            _normalized_action_text(action.get("description")): action
            for action in actions
            if _normalized_action_text(action.get("description"))
        }
        for key, row in existing_by_key.items():
            if key not in desired_by_key and row.get("review_status") not in {
                "verified",
                "edited",
            }:
                row["is_active"] = False
                row["status"] = "superseded"
                row["lifecycle_status"] = "superseded"

        returned = []
        to_create = []
        for key, action in desired_by_key.items():
            existing_row = existing_by_key.get(key)
            if not existing_row or not existing_row.get("is_active"):
                to_create.append(action)
                continue
            for field in (
                "due_date",
                "source_document_id",
                "source_ref",
                "proof_required",
                "proof_document_ids",
                "review_metadata",
            ):
                if field in action:
                    existing_row[field] = action[field]
            existing_row["updated_at"] = datetime.now(timezone.utc)
            returned.append(existing_row)

        return [
            *returned,
            *self.create_many(
                business_id=business_id,
                matter_id=matter_id,
                snapshot_id=snapshot_id,
                actions=to_create,
            ),
        ]

    def upsert_ai_review_candidates(
        self,
        *,
        business_id: str,
        matter_id: str,
        actions: list[dict],
        extraction_run_id: str,
    ):
        created = self.create_many(
            business_id=business_id,
            matter_id=matter_id,
            snapshot_id=None,
            actions=[
                {
                    **action,
                    "last_seen_run_id": extraction_run_id,
                }
                for action in actions
            ],
        )
        return {
            "created": created,
            "updated": [],
            "linked_to_existing": [],
            "created_count": len(created),
            "updated_count": 0,
            "linked_to_existing_count": 0,
        }

    def update_event_fields(self, *, business_id: str, matter_id: str, event_id: str, updates: dict):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                row.update(updates)
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def find_active_event(self, *, business_id: str, matter_id: str, event_id: str):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                return row
        return None

    def find_active_event_by_source_ref(self, *, business_id: str, matter_id: str, source_ref: str):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("source_ref") == source_ref
                and row["is_active"]
            ):
                return row
        return None

    def update_event_note_fields(self, *, business_id: str, matter_id: str, event_id: str, updates: dict):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("event_id") == event_id
                and row["is_active"]
            ):
                row.update(updates)
                return row
        return None

    def review_action(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        review_status: str | None,
        reviewed_by: str,
        description: str | None = None,
        review_note: str | None = None,
        lifecycle_status: str | None = None,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("action_id") == action_id
                and row["is_active"]
            ):
                if lifecycle_status:
                    row["lifecycle_status"] = lifecycle_status
                if review_status is None:
                    row["updated_at"] = datetime.now(timezone.utc)
                    return row
                if review_status == "verified":
                    row["status"] = "accepted"
                    row["review_status"] = "verified"
                    row["review_state"] = ReviewState.CONFIRMED.value
                    row["trust_state"] = "user_verified"
                elif review_status == "dismissed":
                    row["status"] = "dismissed"
                    row["review_status"] = "dismissed"
                    row["review_state"] = ReviewState.DISMISSED.value
                    row["trust_state"] = "user_verified"
                elif review_status == "edited":
                    row["status"] = "accepted"
                    row["review_status"] = "edited"
                    row["review_state"] = ReviewState.USER_MODIFIED.value
                    row["trust_state"] = "user_verified"
                    row["review_metadata"] = {"original_description": row["description"]}
                    row["provenance"]["metadata"] = {
                        **(row.get("provenance", {}).get("metadata") or {}),
                        "original_description": row["description"],
                    }
                    row["description"] = description
                else:
                    row["status"] = "needs_review"
                    row["review_status"] = "cannot_determine"
                    row["review_state"] = ReviewState.CONFIRMED.value
                    row["trust_state"] = "cannot_determine"
                row["reviewed_at"] = datetime.now(timezone.utc)
                row["reviewed_by"] = reviewed_by
                row["review_note"] = review_note
                return row
        return None

    def find_active_action(self, *, business_id: str, matter_id: str, action_id: str):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("action_id") == action_id
                and row["is_active"]
                and row.get("is_obligation") is not False
            ):
                return row
        return None

    def update_action_fields(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        updates: dict,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("action_id") == action_id
                and row["is_active"]
                and row.get("is_obligation") is not False
            ):
                row.update(updates)
                return row
        return None

    def supersede_ai_suggested_by_run(self, *, business_id: str, matter_id: str, extraction_run_id: str):
        count = 0
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("is_active")
                and row.get("is_obligation") is not False
                and row.get("review_state") == ReviewState.AI_SUGGESTED.value
                and (row.get("provenance") or {}).get("extraction_run_id") == extraction_run_id
            ):
                row["is_active"] = False
                row["status"] = "superseded"
                count += 1
        return count

    def update_proof_documents(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        proof_document_ids: list[str],
        reviewed_by: str,
        proof_status: str | None = None,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("action_id") == action_id
                and row["is_active"]
                and row.get("is_obligation") is not False
            ):
                row["proof_document_ids"] = list(proof_document_ids)
                row["proof_status"] = proof_status or ("proof_linked" if proof_document_ids else "no_proof")
                row["proof_linked_by"] = reviewed_by
                row["proof_linked_at"] = datetime.now(timezone.utc)
                row["updated_at"] = datetime.now(timezone.utc)
                return row
        return None

    def set_order_pdf_status(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        pdf_status: str,
        document_id: str | None = None,
        download_error: str | None = None,
        attempted_at: datetime | None = None,
        set_attempted: bool = True,
    ):
        count = 0
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("source_order_id") == source_order_id
                and row["is_active"]
            ):
                row["source_order_pdf_status"] = pdf_status
                if set_attempted:
                    row["source_order_download_attempted_at"] = attempted_at or datetime.now(timezone.utc)
                row["source_order_download_error"] = download_error
                if document_id:
                    row["source_order_document_id"] = document_id
                    row["source_document_id"] = document_id
                row["updated_at"] = datetime.now(timezone.utc)
                count += 1
        return count

    def claim_order_pdf_download(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_order_id: str,
        attempted_at: datetime,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("source_order_id") == source_order_id
                and row["is_active"]
                and not row.get("source_order_document_id")
                and row.get("source_order_pdf_status") not in {"downloading", "downloaded"}
            ):
                row["source_order_pdf_status"] = "downloading"
                row["source_order_download_attempted_at"] = attempted_at
                row["source_order_download_error"] = None
                row["updated_at"] = datetime.now(timezone.utc)
                return True
        return False

    def review_signal(
        self,
        *,
        business_id: str,
        matter_id: str,
        change_id: str,
        reviewed: bool,
        reviewed_by: str,
        review_note: str | None = None,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("change_id") == change_id
                and row["is_active"]
            ):
                row["is_new_since_last_review"] = not reviewed
                row["reviewed_at"] = datetime.now(timezone.utc) if reviewed else None
                row["reviewed_by"] = reviewed_by if reviewed else None
                row["review_note"] = review_note
                return row
        return None

    def unreviewed_counts_by_matter(self, *, business_id: str, matter_ids: list[str]):
        counts = {}
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] in matter_ids
                and row["is_active"]
                and row.get("is_new_since_last_review") is True
                and row.get("change_kind") not in BASELINE_SIGNAL_KINDS
                and not self._is_non_material_signal(row)
            ):
                summary = counts.setdefault(
                    row["matter_id"],
                    {
                        "unreviewed_change_signal_count": 0,
                        "latest_change_signal_at": row.get("detected_at"),
                    },
                )
                summary["unreviewed_change_signal_count"] += 1
                if row.get("detected_at") and row["detected_at"] > summary["latest_change_signal_at"]:
                    summary["latest_change_signal_at"] = row["detected_at"]
        return counts

    def _is_non_material_signal(self, row: dict) -> bool:
        if row.get("change_kind") == "status_changed":
            previous_status = normalize_court_status(row.get("previous_value"))
            new_status = normalize_court_status(row.get("new_value"))
            return bool(previous_status and new_status and previous_status == new_status)
        return False

    def soft_delete_by_matter(self, business_id: str, matter_id: str):
        count = 0
        for row in self.rows:
            if row["business_id"] == business_id and row["matter_id"] == matter_id and row["is_active"]:
                row["is_active"] = False
                row["deleted_at"] = datetime.now(timezone.utc)
                count += 1
        return count

    def hard_delete_by_matter(self, business_id: str, matter_id: str):
        before = len(self.rows)
        self.rows = [
            row for row in self.rows if not (row["business_id"] == business_id and row["matter_id"] == matter_id)
        ]
        return before - len(self.rows)


class FakeReadinessRepository:
    def __init__(self):
        self.rows = []

    def create(self, packet: dict):
        self.rows.append(packet)
        return packet

    def find_latest(self, business_id: str, matter_id: str):
        rows = [row for row in self.rows if row["business_id"] == business_id and row["matter_id"] == matter_id]
        return rows[-1] if rows else None

    def find_by_id(self, business_id: str, matter_id: str, packet_id: str):
        return next(
            (
                row
                for row in self.rows
                if row["business_id"] == business_id and row["matter_id"] == matter_id and row["packet_id"] == packet_id
            ),
            None,
        )

    def soft_delete_by_matter(self, business_id: str, matter_id: str):
        return 0

    def hard_delete_by_matter(self, business_id: str, matter_id: str):
        before = len(self.rows)
        self.rows = [
            row for row in self.rows if not (row["business_id"] == business_id and row["matter_id"] == matter_id)
        ]
        return before - len(self.rows)


class FakeResourceCounter:
    def __init__(self):
        self.deltas = []
        self.repairs = []

    def record_delta(self, **kwargs):
        self.deltas.append(kwargs)
        return len(self.deltas)

    def repair_count(self, **kwargs):
        self.repairs.append(kwargs)
        return kwargs["count"]


class FakeProjectService:
    def __init__(self):
        self.projects = []

    def create_project(
        self,
        business_id: str,
        name: str,
        description: str = "",
        tags=None,
        is_default: bool = False,
    ):
        project = {
            "project_id": f"proj-{len(self.projects) + 1}",
            "business_id": business_id,
            "name": name,
            "description": description,
            "tags": tags or [],
            "is_default": is_default,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        self.projects.append(project)
        return project

    def delete_project(self, project_id: str, business_id: str):
        before = len(self.projects)
        self.projects = [
            project
            for project in self.projects
            if not (project["project_id"] == project_id and project["business_id"] == business_id)
        ]
        return before != len(self.projects)


class FakeOrderPdfService:
    def __init__(self):
        self.dispatches = []

    def dispatch_order_pdf_downloads(self, **kwargs):
        self.dispatches.append(kwargs)


class FakeOrderDocumentService:
    def __init__(self, documents=None):
        self.documents = list(documents or [])
        self.uploads = []

    def list_project_documents(self, *, business_id: str, project_id: str):
        return [
            document
            for document in self.documents
            if document.get("business_id") == business_id and document.get("project_id") == project_id
        ]

    def upload_document(self, **kwargs):
        self.uploads.append(kwargs)
        document_id = f"doc-order-{len(self.documents) + 1}"
        document = {
            "document_id": document_id,
            "business_id": kwargs["business_id"],
            "project_id": kwargs.get("project_id"),
            "filename": kwargs["filename"],
            "mime_type": kwargs["mime_type"],
            "metadata": kwargs.get("metadata") or {},
        }
        self.documents.append(document)
        return {"document_id": document_id}


class FakeDocumentProcessingTrigger:
    def __init__(self):
        self.calls = []

    def trigger_document_processing(self, payload):
        self.calls.append(payload)


class FakeLegalOrderPdfTransport:
    def __init__(self):
        self.messages = []
        self.direct_downloads = []
        self.markdown_downloads = []
        self.direct_content = b"%PDF-1.4\nfake direct pdf"
        self.markdown_content = b"%PDF-1.4\nfake markdown pdf"

    def download_direct_pdf(self, order_url: str) -> bytes:
        self.direct_downloads.append(order_url)
        return self.direct_content

    def download_order_markdown_pdf(self, *, cnr_number: str, filename: str) -> bytes:
        self.markdown_downloads.append({"cnr_number": cnr_number, "filename": filename})
        return self.markdown_content

    def send_download_message(self, **kwargs):
        self.messages.append(kwargs)


class FakeExtractionRunRepository:
    def __init__(self):
        self.runs = []

    def document_scope_key(self, document_ids: list[str]) -> str:
        return "|".join(sorted({document_id for document_id in document_ids if document_id}))

    def create_or_get(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
    ):
        existing = next(
            (
                run
                for run in self.runs
                if run["business_id"] == business_id and run["idempotency_key"] == idempotency_key
            ),
            None,
        )
        if existing:
            return dict(existing), False

        normalized_docs = sorted({document_id for document_id in document_ids if document_id})
        previous = next(
            (
                run
                for run in reversed(self.runs)
                if run["business_id"] == business_id
                and run["matter_id"] == matter_id
                and run["tool_slug"] == tool_slug
                and run["document_ids"] == normalized_docs
                and run["status"] != "superseded"
            ),
            None,
        )
        now = datetime.now(timezone.utc)
        run = {
            "run_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "tool_slug": tool_slug,
            "document_ids": normalized_docs,
            "idempotency_key": idempotency_key,
            "token_budget": token_budget,
            "actual_tokens": None,
            "cost_units": None,
            "status": "pending",
            "supersedes_run_id": previous["run_id"] if previous else None,
            "candidates_produced": 0,
            "candidates_accepted": 0,
            "candidates_dismissed": 0,
            "degradation_level": "none",
            "degraded_reason": None,
            "started_at": now,
            "completed_at": None,
        }
        self.runs.append(run)
        return dict(run), True

    def create_or_get_matter_source_run(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        workflow_kind: str,
        source_scope_key: str,
        source_packet_hash: str,
        source_manifest: dict,
        covered_manifest: dict,
        source_coverage: dict,
        document_ids: list[str],
        idempotency_key: str,
        token_budget: int,
        plan_code: str | None = None,
        requested_by: str | None = None,
    ):
        existing = next(
            (
                run
                for run in self.runs
                if run["business_id"] == business_id and run["idempotency_key"] == idempotency_key
            ),
            None,
        )
        if existing:
            return dict(existing), False
        previous = next(
            (
                run
                for run in reversed(self.runs)
                if run["business_id"] == business_id
                and run["matter_id"] == matter_id
                and run["tool_slug"] == tool_slug
                and run.get("workflow_kind") == workflow_kind
                and run.get("source_scope_key") == source_scope_key
                and run["status"] != "superseded"
            ),
            None,
        )
        now = datetime.now(timezone.utc)
        run = {
            "run_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "tool_slug": tool_slug,
            "workflow_kind": workflow_kind,
            "document_ids": sorted({document_id for document_id in document_ids if document_id}),
            "source_scope_key": source_scope_key,
            "source_packet_hash": source_packet_hash,
            "source_manifest": source_manifest,
            "covered_manifest": covered_manifest,
            "source_coverage": source_coverage,
            "idempotency_key": idempotency_key,
            "requested_by": requested_by,
            "plan_code": plan_code,
            "token_budget": token_budget,
            "actual_tokens": None,
            "cost_units": None,
            "status": "pending",
            "supersedes_run_id": previous["run_id"] if previous else None,
            "candidates_produced": 0,
            "candidates_created": 0,
            "candidates_updated": 0,
            "candidates_linked_to_existing": 0,
            "candidates_downgraded": 0,
            "candidates_rejected": 0,
            "degradation_level": "none",
            "degraded_reason": None,
            "queued_at": None,
            "started_at": now,
            "completed_at": None,
        }
        self.runs.append(run)
        return dict(run), True

    def find_by_id(self, *, business_id: str, run_id: str):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                return dict(run)
        return None

    def find_latest_for_workflow(self, *, business_id: str, matter_id: str, workflow_kind: str):
        for run in reversed(self.runs):
            if (
                run["business_id"] == business_id
                and run["matter_id"] == matter_id
                and run.get("workflow_kind") == workflow_kind
            ):
                return dict(run)
        return None

    def mark_queued(self, *, business_id: str, run_id: str):
        return self._mark_run(
            business_id=business_id,
            run_id=run_id,
            status="queued",
            queued_at=datetime.now(timezone.utc),
        )

    def mark_started(self, *, business_id: str, run_id: str):
        for run in self.runs:
            if (
                run["business_id"] == business_id
                and run["run_id"] == run_id
                and run.get("status") in {"pending", "queued"}
            ):
                run["status"] = "started"
                run["started_at"] = datetime.now(timezone.utc)
                return dict(run)
        return None

    def find_by_idempotency_key(self, business_id: str, idempotency_key: str):
        for run in self.runs:
            if run["business_id"] == business_id and run["idempotency_key"] == idempotency_key:
                return dict(run)
        return None

    def find_latest_for_scope(
        self,
        *,
        business_id: str,
        matter_id: str,
        tool_slug: str,
        document_ids: list[str],
    ):
        normalized_docs = sorted({document_id for document_id in document_ids if document_id})
        for run in reversed(self.runs):
            if (
                run["business_id"] == business_id
                and run["matter_id"] == matter_id
                and run["tool_slug"] == tool_slug
                and run["document_ids"] == normalized_docs
                and run["status"] != "superseded"
            ):
                return dict(run)
        return None

    def mark_superseded(self, *, business_id: str, run_id: str):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                run["status"] = "superseded"
                run["completed_at"] = datetime.now(timezone.utc)
                return dict(run)
        return None

    def mark_completed(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        cost_units: int | None,
        candidates_produced: int,
        candidates_accepted: int,
        candidates_dismissed: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
    ):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                run.update(
                    {
                        "status": status,
                        "actual_tokens": actual_tokens,
                        "cost_units": cost_units,
                        "candidates_produced": candidates_produced,
                        "candidates_accepted": candidates_accepted,
                        "candidates_dismissed": candidates_dismissed,
                        "degradation_level": degradation_level,
                        "degraded_reason": degraded_reason,
                        "completed_at": datetime.now(timezone.utc),
                    }
                )
                return dict(run)
        return None

    def mark_obligation_review_completed(
        self,
        *,
        business_id: str,
        run_id: str,
        status: str,
        actual_tokens: int | None,
        candidates_produced: int,
        candidates_created: int,
        candidates_updated: int,
        candidates_linked_to_existing: int,
        candidates_downgraded: int,
        candidates_rejected: int,
        degradation_level: str = "none",
        degraded_reason: str | None = None,
    ):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                if run.get("status") != "started":
                    return dict(run)
                run.update(
                    {
                        "status": status,
                        "actual_tokens": actual_tokens,
                        "candidates_produced": candidates_produced,
                        "candidates_created": candidates_created,
                        "candidates_updated": candidates_updated,
                        "candidates_linked_to_existing": candidates_linked_to_existing,
                        "candidates_downgraded": candidates_downgraded,
                        "candidates_rejected": candidates_rejected,
                        "degradation_level": degradation_level,
                        "degraded_reason": degraded_reason,
                        "completed_at": datetime.now(timezone.utc),
                    }
                )
                return dict(run)
        return None

    def mark_failed(
        self,
        *,
        business_id: str,
        run_id: str,
        degraded_reason: str,
        degradation_level: str = "full",
    ):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                if run.get("status") not in {"pending", "queued", "started"}:
                    return dict(run)
                run.update(
                    {
                        "status": "failed",
                        "degraded_reason": degraded_reason,
                        "degradation_level": degradation_level,
                        "completed_at": datetime.now(timezone.utc),
                    }
                )
                return dict(run)
        return None

    def _mark_run(self, *, business_id: str, run_id: str, **updates):
        for run in self.runs:
            if run["business_id"] == business_id and run["run_id"] == run_id:
                run.update(updates)
                return dict(run)
        return None


class FakeMatterAISummaryRepository:
    def __init__(self):
        self.rows: list[dict] = []

    def summary_source_hash_for_payload(self, normalized_payload: dict) -> str:
        return stable_normalized_payload_hash(normalized_payload)

    def idempotency_key(self, matter_id: str, summary_input_hash: str) -> str:
        return f"matter_ai_summary:{matter_id}:{summary_input_hash}"

    def create_or_get_pending(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_snapshot_id: str | None,
        summary_source_hash: str,
        generated_by: str | None,
        generation_mode: str = "initial",
        research_policy: str = "bounded_research",
        summary_input_hash: str | None = None,
        base_summary_id: str | None = None,
        source_manifest: dict | None = None,
        refresh_reason: str = "initial_import",
    ):
        input_hash = summary_input_hash or summary_source_hash
        existing = self.find_by_input_hash(
            business_id=business_id,
            matter_id=matter_id,
            summary_input_hash=input_hash,
        )
        if existing:
            if existing["status"] == "failed":
                return self.reset_failed_to_pending(
                    business_id=business_id,
                    summary_id=existing["summary_id"],
                    generated_by=generated_by,
                    source_snapshot_id=source_snapshot_id,
                    summary_source_hash=summary_source_hash,
                    generation_mode=generation_mode,
                    research_policy=research_policy,
                    summary_input_hash=input_hash,
                    base_summary_id=base_summary_id,
                    source_manifest=source_manifest,
                    refresh_reason=refresh_reason,
                ), False
            return existing, False
        now = datetime.now(timezone.utc)
        previous = next(
            (
                item
                for item in reversed(self.rows)
                if item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item.get("status") in {"completed", "stale", "superseded"}
            ),
            None,
        )
        row = {
            "summary_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "source_snapshot_id": source_snapshot_id,
            "summary_source_hash": summary_source_hash,
            "summary_input_hash": input_hash,
            "idempotency_key": self.idempotency_key(matter_id, input_hash),
            "status": "pending",
            "generation_mode": generation_mode,
            "research_policy": research_policy,
            "base_summary_id": base_summary_id,
            "source_manifest": source_manifest or {},
            "change_log": [],
            "brief_change_summary": {},
            "refresh_reason": refresh_reason,
            "summary_sections": {},
            "research_results": {},
            "research_manifest": {},
            "warnings": [],
            "model_metadata": {},
            "failure_reason": None,
            "generated_by": generated_by,
            "supersedes_summary_id": previous.get("summary_id") if previous else None,
            "queued_at": None,
            "started_at": None,
            "completed_at": None,
            "stale_at": None,
            "superseded_at": None,
            "created_at": now,
            "updated_at": now,
        }
        self.rows.append(row)
        return dict(row), True

    def reset_failed_to_pending(
        self,
        *,
        business_id: str,
        summary_id: str,
        generated_by: str | None = None,
        source_snapshot_id: str | None = None,
        summary_source_hash: str | None = None,
        generation_mode: str | None = None,
        research_policy: str | None = None,
        summary_input_hash: str | None = None,
        base_summary_id: str | None = None,
        source_manifest: dict | None = None,
        refresh_reason: str | None = None,
    ):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row and row["status"] == "failed":
            update = {
                "status": "pending",
                "failure_reason": None,
                "queued_at": None,
                "started_at": None,
                "completed_at": None,
                "summary_sections": {},
                "research_results": {},
                "research_manifest": {},
                "warnings": [],
                "model_metadata": {},
                "change_log": [],
                "brief_change_summary": {},
                "updated_at": datetime.now(timezone.utc),
            }
            optional_updates = {
                "source_snapshot_id": source_snapshot_id,
                "summary_source_hash": summary_source_hash,
                "generation_mode": generation_mode,
                "research_policy": research_policy,
                "summary_input_hash": summary_input_hash,
                "base_summary_id": base_summary_id,
                "source_manifest": source_manifest,
                "refresh_reason": refresh_reason,
            }
            update.update({key: value for key, value in optional_updates.items() if value is not None})
            row.update(update)
            if generated_by is not None:
                row["generated_by"] = generated_by
            self._replace(row)
        return row

    def mark_queued(self, *, business_id: str, summary_id: str):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row:
            row["queued_at"] = datetime.now(timezone.utc)
            self._replace(row)
            return row
        return None

    def mark_started(self, *, business_id: str, summary_id: str):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row:
            row["started_at"] = datetime.now(timezone.utc)
            self._replace(row)
        return row

    def mark_completed(
        self,
        *,
        business_id: str,
        summary_id: str,
        summary_sections: dict,
        research_results: dict,
        warnings: list,
        model_metadata: dict,
        research_manifest: dict | None = None,
        brief_change_summary: dict | None = None,
        source_manifest: dict | None = None,
        change_log: list | None = None,
    ):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row and row["status"] == "pending":
            update = {
                "status": "completed",
                "summary_sections": summary_sections,
                "research_results": research_results,
                "research_manifest": research_manifest or {},
                "brief_change_summary": brief_change_summary or {},
                "warnings": warnings,
                "model_metadata": model_metadata,
                "failure_reason": None,
                "completed_at": datetime.now(timezone.utc),
            }
            if source_manifest is not None:
                update["source_manifest"] = source_manifest
            if change_log is not None:
                update["change_log"] = change_log
            row.update(update)
            self._replace(row)
            return row
        return None

    def mark_failed(
        self,
        *,
        business_id: str,
        summary_id: str,
        failure_reason: str,
        warnings: list | None = None,
        model_metadata: dict | None = None,
        change_log: list | None = None,
    ):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row and row["status"] in {"pending", "failed"}:
            update = {
                "status": "failed",
                "failure_reason": failure_reason,
                "warnings": warnings if warnings is not None else row.get("warnings", []),
                "model_metadata": model_metadata if model_metadata is not None else row.get("model_metadata", {}),
                "completed_at": datetime.now(timezone.utc),
            }
            if change_log is not None:
                update["change_log"] = change_log
            row.update(update)
            self._replace(row)
            return row
        return None

    def mark_stale_for_matter(self, *, business_id: str, matter_id: str, except_source_hash: str):
        count = 0
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row["status"] == "completed"
                and row["summary_source_hash"] != except_source_hash
            ):
                row["status"] = "stale"
                row["stale_at"] = datetime.now(timezone.utc)
                count += 1
        return count

    def mark_superseded(self, *, business_id: str, summary_id: str):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row and row["status"] in {"pending", "completed"}:
            now = datetime.now(timezone.utc)
            row["status"] = "superseded"
            row["superseded_at"] = now
            row["updated_at"] = now
            self._replace(row)
        return row

    def supersede_pending_for_matter_except_hash(
        self,
        *,
        business_id: str,
        matter_id: str,
        summary_input_hash: str,
    ):
        count = 0
        now = datetime.now(timezone.utc)
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row["status"] == "pending"
                and row.get("summary_input_hash") != summary_input_hash
            ):
                row["status"] = "superseded"
                row["superseded_at"] = now
                row["updated_at"] = now
                count += 1
        return count

    def fail_started_pending_older_than(
        self,
        *,
        business_id: str,
        matter_id: str,
        cutoff: datetime,
        failure_reason: str,
    ):
        count = 0
        now = datetime.now(timezone.utc)
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row["status"] == "pending"
                and row.get("started_at") is not None
                and row["started_at"] < cutoff
            ):
                row["status"] = "failed"
                row["failure_reason"] = failure_reason
                row["completed_at"] = now
                row["updated_at"] = now
                row.setdefault("model_metadata", {})["worker_timeout_status"] = "failed_by_read_repair"
                count += 1
        return count

    def find_by_id(self, *, business_id: str, summary_id: str):
        row = next(
            (item for item in self.rows if item["business_id"] == business_id and item["summary_id"] == summary_id),
            None,
        )
        return dict(row) if row else None

    def find_by_source_hash(self, *, business_id: str, matter_id: str, summary_source_hash: str):
        row = next(
            (
                item
                for item in self.rows
                if item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item["summary_source_hash"] == summary_source_hash
            ),
            None,
        )
        return dict(row) if row else None

    def find_by_input_hash(self, *, business_id: str, matter_id: str, summary_input_hash: str):
        row = next(
            (
                item
                for item in self.rows
                if item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item.get("summary_input_hash") == summary_input_hash
            ),
            None,
        )
        return dict(row) if row else None

    def find_latest_completed(self, *, business_id: str, matter_id: str):
        candidates = [
            item
            for item in self.rows
            if item["business_id"] == business_id
            and item["matter_id"] == matter_id
            and item.get("status") == "completed"
        ]
        return dict(candidates[-1]) if candidates else None

    def find_latest_stale(self, *, business_id: str, matter_id: str):
        candidates = [
            item
            for item in self.rows
            if item["business_id"] == business_id
            and item["matter_id"] == matter_id
            and item.get("status") == "stale"
        ]
        return dict(candidates[-1]) if candidates else None

    def patch_legal_intelligence_metadata(
        self,
        *,
        business_id: str,
        summary_id: str,
        legal_intelligence_metadata: dict,
    ):
        row = self.find_by_id(business_id=business_id, summary_id=summary_id)
        if row and row["status"] == "completed":
            row.setdefault("model_metadata", {})["legal_intelligence"] = legal_intelligence_metadata
            self._replace(row)
            return row
        return None

    def find_latest(self, *, business_id: str, matter_id: str, include_stale: bool = True):
        candidates = [
            item
            for item in self.rows
            if item["business_id"] == business_id
            and item["matter_id"] == matter_id
            and (include_stale or item["status"] not in {"stale", "superseded"})
        ]
        return dict(candidates[-1]) if candidates else None

    def hard_delete_by_matter(self, business_id: str, matter_id: str):
        before = len(self.rows)
        self.rows = [
            item for item in self.rows if item["business_id"] != business_id or item["matter_id"] != matter_id
        ]
        return before - len(self.rows)

    def _replace(self, row: dict):
        for index, existing in enumerate(self.rows):
            if existing["summary_id"] == row["summary_id"]:
                self.rows[index] = row
                break


class FakeMatterSourceLedgerRepository:
    def __init__(self):
        self.rows: list[dict] = []

    def upsert_entry(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_type: str,
        source_id: str,
        source_hash: str,
        change_relevant_hash: str | None = None,
        content_hash: str | None = None,
        context_hash: str | None = None,
        processing_hash: str | None = None,
        display_hash: str | None = None,
        fingerprint_version: str | None = None,
        source_role: str | None = None,
        title: str | None = None,
        metadata: dict | None = None,
        linked_at: datetime | None = None,
        updated_at: datetime | None = None,
        deleted_at: datetime | None = None,
    ):
        now = datetime.now(timezone.utc)
        existing = next(
            (
                item
                for item in self.rows
                if item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item["source_type"] == source_type
                and item["source_id"] == source_id
            ),
            None,
        )
        if existing:
            next_metadata = metadata or {}
            if (
                existing.get("source_role") == source_role
                and existing.get("title") == title
                and existing.get("source_hash") == source_hash
                and existing.get("change_relevant_hash") == change_relevant_hash
                and existing.get("content_hash") == content_hash
                and existing.get("context_hash") == context_hash
                and existing.get("processing_hash") == processing_hash
                and existing.get("display_hash") == display_hash
                and existing.get("fingerprint_version") == fingerprint_version
                and existing.get("deleted_at") == deleted_at
                and (existing.get("metadata") or {}) == next_metadata
            ):
                return dict(existing)
            existing.update(
                {
                    "source_role": source_role,
                    "title": title,
                    "source_hash": source_hash,
                    "change_relevant_hash": change_relevant_hash,
                    "content_hash": content_hash,
                    "context_hash": context_hash,
                    "processing_hash": processing_hash,
                    "display_hash": display_hash,
                    "fingerprint_version": fingerprint_version,
                    "updated_at": updated_at or now,
                    "deleted_at": deleted_at,
                    "metadata": next_metadata,
                }
            )
            return dict(existing)
        row = {
            "ledger_entry_id": str(uuid4()),
            "business_id": business_id,
            "matter_id": matter_id,
            "source_type": source_type,
            "source_id": source_id,
            "source_role": source_role,
            "title": title,
            "source_hash": source_hash,
            "change_relevant_hash": change_relevant_hash,
            "content_hash": content_hash,
            "context_hash": context_hash,
            "processing_hash": processing_hash,
            "display_hash": display_hash,
            "fingerprint_version": fingerprint_version,
            "linked_at": linked_at or now,
            "updated_at": updated_at or now,
            "deleted_at": deleted_at,
            "metadata": metadata or {},
        }
        self.rows.append(row)
        return dict(row)

    def list_for_matter(self, *, business_id: str, matter_id: str):
        return [
            dict(item)
            for item in self.rows
            if item["business_id"] == business_id and item["matter_id"] == matter_id and item.get("deleted_at") is None
        ]

    def mark_deleted(self, *, business_id: str, matter_id: str, source_type: str, source_id: str):
        now = datetime.now(timezone.utc)
        for item in self.rows:
            if (
                item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item["source_type"] == source_type
                and item["source_id"] == source_id
                and item.get("deleted_at") is None
            ):
                item["deleted_at"] = now
                item["updated_at"] = now
                return dict(item)
        return None

    def mark_missing_sources_deleted(
        self,
        *,
        business_id: str,
        matter_id: str,
        source_type: str,
        active_source_ids: list[str],
    ):
        now = datetime.now(timezone.utc)
        active = set(active_source_ids)
        count = 0
        for item in self.rows:
            if (
                item["business_id"] == business_id
                and item["matter_id"] == matter_id
                and item["source_type"] == source_type
                and item["source_id"] not in active
                and item.get("deleted_at") is None
            ):
                item["deleted_at"] = now
                item["updated_at"] = now
                count += 1
        return count

    def hard_delete_by_matter(self, business_id: str, matter_id: str):
        before = len(self.rows)
        self.rows = [
            item for item in self.rows if item["business_id"] != business_id or item["matter_id"] != matter_id
        ]
        return before - len(self.rows)


class FakeLegalIntelligenceRepository:
    def __init__(self):
        self.rule_overrides: list[dict] = []
        self.observations: list[dict] = []

    def list_rule_overrides(self):
        return list(self.rule_overrides)

    def record_observation(self, **kwargs):
        observation = {
            "observation_id": str(uuid4()),
            "review_status": "unreviewed",
            **kwargs,
            "created_at": datetime.now(timezone.utc),
        }
        self.observations.append(observation)
        return dict(observation)

    def patch_observation_judge_result(
        self,
        *,
        observation_id: str,
        judge_findings: list[dict],
        judge_verdict: str | None,
        judge_metadata: dict | None = None,
        candidate_rules: list[dict] | None = None,
    ):
        for observation in self.observations:
            if observation["observation_id"] == observation_id:
                observation["judge_findings"] = judge_findings
                observation["judge_verdict"] = judge_verdict
                observation["judge_metadata"] = judge_metadata or {}
                if candidate_rules is not None:
                    observation["candidate_rules"] = candidate_rules
                return dict(observation)
        return None


class FakeLegalIntelligenceJudgeJobRepository:
    def __init__(self):
        self.jobs: list[dict] = []

    def create_or_reuse(self, **kwargs):
        for job in self.jobs:
            if job["summary_id"] == kwargs["summary_id"] and job["status"] not in {"failed", "skipped"}:
                return dict(job), False
        job = {
            "job_id": str(uuid4()),
            "status": "pending",
            "attempt_count": 0,
            "queued_at": datetime.now(timezone.utc),
            "started_at": None,
            "completed_at": None,
            "failure_reason": None,
            "skip_reason": None,
            **kwargs,
        }
        self.jobs.append(job)
        return dict(job), True

    def find_by_id(self, *, job_id: str):
        job = next((item for item in self.jobs if item["job_id"] == job_id), None)
        return dict(job) if job else None

    def mark_started(self, *, job_id: str):
        return self._mark(job_id, status="started", started_at=datetime.now(timezone.utc), attempt_count=1)

    def mark_completed(self, *, job_id: str):
        return self._mark(job_id, status="completed", completed_at=datetime.now(timezone.utc))

    def mark_failed(self, *, job_id: str, failure_reason: str):
        return self._mark(
            job_id,
            status="failed",
            failure_reason=failure_reason,
            completed_at=datetime.now(timezone.utc),
        )

    def mark_skipped(self, *, job_id: str, skip_reason: str):
        return self._mark(job_id, status="skipped", skip_reason=skip_reason, completed_at=datetime.now(timezone.utc))

    def _mark(self, job_id: str, **updates):
        for job in self.jobs:
            if job["job_id"] == job_id:
                job.update(updates)
                job["updated_at"] = datetime.now(timezone.utc)
                return dict(job)
        return None


class FakeMatterAISummaryTransport:
    def __init__(self):
        self.messages: list[dict] = []

    def send_summary_message(
        self,
        *,
        queue_url: str,
        message: dict,
        message_group_id: str,
        deduplication_id: str,
    ):
        self.messages.append(
            {
                "queue_url": queue_url,
                "message": message,
                "message_group_id": message_group_id,
                "deduplication_id": deduplication_id,
            }
        )


class FakeObligationReviewTransport:
    def __init__(self):
        self.messages: list[dict] = []

    def send_obligation_review_message(
        self,
        *,
        queue_url: str,
        message: dict,
        message_group_id: str,
        deduplication_id: str,
    ):
        self.messages.append(
            {
                "queue_url": queue_url,
                "message": message,
                "message_group_id": message_group_id,
                "deduplication_id": deduplication_id,
            }
        )


class FailingObligationReviewTransport:
    def send_obligation_review_message(self, **_kwargs):
        raise RuntimeError("sqs unavailable")


class FakeContextEngineAdapter:
    def __init__(self, response: dict | None = None):
        self.response = response or {
            "status": "completed",
            "degradation_level": "none",
            "pages_analyzed": 2,
            "pages_total": 2,
            "pages_unreadable": [],
            "language_confidence": 0.98,
            "model_name": "unit-test-model",
            "tokens_used": 123,
            "candidates": [
                {
                    "description": "Respondent shall file reply within two weeks.",
                    "lawyer_action": "File reply within two weeks",
                    "obligation_kind": "filing",
                    "responsible_party": "Respondent",
                    "relevance": "our_side",
                    "due_date": "2026-05-24",
                    "priority": "normal",
                    "urgency_reason": "Due before the next listed hearing.",
                    "non_compliance_risk": "Court may refuse further time.",
                    "appears_repeated": True,
                    "likely_already_addressed": False,
                    "is_obligation": True,
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["page 2 para 4"],
                    "confidence": 0.82,
                    "reasoning_summary": "The order uses shall and fixes a filing step.",
                    "condition": None,
                    "proof_required": "Filed reply or court filing receipt",
                }
            ],
        }
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        return {
            "status": self.response.get("status", "completed"),
            "structured_data": self.response,
            "model_name": self.response.get("model_name", "unit-test-model"),
            "token_usage": {"total": self.response.get("tokens_used", 0)},
        }


class CallbackContextEngineAdapter(FakeContextEngineAdapter):
    def __init__(self, response: dict | None = None, callback=None):
        super().__init__(response=response)
        self.callback = callback

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        if self.callback:
            self.callback(payload)
        return super().extract_structured(payload, request_id=request_id)


class UnavailableContextEngineAdapter:
    def __init__(self):
        self.calls: list[dict] = []

    def extract_structured(self, payload: dict, *, request_id: str | None = None):
        self.calls.append({"payload": payload, "request_id": request_id})
        raise ContextEngineUnavailableError("Structured extraction service unavailable")


def build_service(resource_counter_service=None):
    matter_repository = FakeMatterRepository()
    snapshot_repository = FakeSnapshotRepository()
    timeline_repository = FakeWorkflowRepository("event_id")
    action_repository = FakeWorkflowRepository("action_id")
    change_signal_repository = FakeWorkflowRepository("change_id")
    readiness_repository = FakeReadinessRepository()
    matter_ai_summary_repository = FakeMatterAISummaryRepository()
    matter_source_ledger_repository = FakeMatterSourceLedgerRepository()
    legal_intelligence_repository = FakeLegalIntelligenceRepository()
    legal_intelligence_judge_job_repository = FakeLegalIntelligenceJudgeJobRepository()
    court_provider = FakeCourtProvider()
    project_service = FakeProjectService()
    order_pdf_service = FakeOrderPdfService()
    service = LegalMatterService(
        LegalMatterDependencies(
            repositories=LegalMatterRepositories(
                matter=matter_repository,
                snapshots=snapshot_repository,
                timeline=timeline_repository,
                actions=action_repository,
                change_signals=change_signal_repository,
                readiness=readiness_repository,
                documents=FakeDocumentRepository(),
                projects=object(),
                matter_ai_summaries=matter_ai_summary_repository,
                matter_source_ledger=matter_source_ledger_repository,
                intelligence=legal_intelligence_repository,
                intelligence_judge_jobs=legal_intelligence_judge_job_repository,
            ),
            settings=LegalVerticalSettings(),
            court_data_provider=court_provider,
            collaborators=LegalMatterCollaborators(
                resource_counter=resource_counter_service,
                projects=project_service,
                documents=None,
                order_pdfs=order_pdf_service,
                legal_intelligence=LegalCourtIntelligenceService(
                    settings=LegalVerticalSettings(),
                    rule_registry=LegalIntelligenceRuleRegistry(repository=legal_intelligence_repository),
                    observation_writer=LegalIntelligenceObservationWriter(repository=legal_intelligence_repository),
                ),
            ),
        )
    )
    return (
        service,
        snapshot_repository,
        timeline_repository,
        action_repository,
        change_signal_repository,
        readiness_repository,
    )


def test_list_matters_includes_bs_owned_obligation_summary():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha vs Beta",
            court_name="District Court",
            client_name="Alpha",
            opponent_name="Beta",
            client_role="petitioner",
        ),
    )
    today = datetime.now(timezone.utc).date()
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "post_hearing_direction",
                "description": "File reply",
                "priority": "medium",
                "status": "accepted",
                "review_status": "verified",
                "due_date": (today - timedelta(days=1)).isoformat(),
                "proof_document_ids": ["doc-proof"],
                "proof_status": "proof_linked",
            },
            {
                "action_type": "post_hearing_direction",
                "description": "Review IA",
                "priority": "medium",
                "status": "needs_review",
                "review_status": "unreviewed",
                "due_date": (today + timedelta(days=7)).isoformat(),
            },
            {
                "action_type": "post_hearing_direction",
                "description": "Check certified copy",
                "priority": "medium",
                "status": "needs_review",
                "review_status": "cannot_determine",
                "due_date": (today - timedelta(days=2)).isoformat(),
            },
            {
                "action_type": "post_hearing_direction",
                "description": "Dismissed item",
                "priority": "medium",
                "status": "dismissed",
                "review_status": "dismissed",
                "due_date": (today - timedelta(days=3)).isoformat(),
            },
        ],
    )

    matters, total = service.list_matters(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
    )

    assert total == 1
    assert matters[0]["obligation_summary"] == {
        "confirmed": 1,
        "candidates": 2,
        "confirmed_past_due": 1,
        "candidate_past_suggested": 1,
        "proof_linked": 1,
    }


def test_get_matter_includes_bs_owned_detail_display_fields():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha vs Beta",
            court_name="District Court",
            client_name="Alpha",
            opponent_name="Beta",
            client_role="petitioner",
        ),
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "post_hearing_direction",
                "description": "File reply",
                "priority": "medium",
                "status": "needs_review",
                "review_status": "unreviewed",
            },
        ],
    )

    detail = service.get_matter("business-1", matter["matter_id"])

    assert detail["obligation_summary"]["candidates"] == 1
    assert detail["primary_action"] == {
        "key": "review_directions",
        "label": "Review directions",
        "route": f"/my/business/vertical/legal/matters/{matter['matter_id']}",
        "query_params": None,
        "target_tab": "obligations",
        "disabled": False,
        "reason": None,
    }
    assert detail["summary_line"] == "Active matter, 1 direction to review"


def test_build_matter_record_ask_context_is_capped_prompt_visible_and_source_scoped():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Alpha vs Beta",
            court_name="District Court",
            client_name="Alpha",
            opponent_name="Beta",
            client_role="petitioner",
            petitioners=["Alpha Petitioner"],
            respondents=["Beta Respondent", "Gamma Respondent"],
            next_date="2026-06-15",
            notes="Strategy note: focus on reply and interim stay.",
            linked_document_ids=["doc-1", "doc-2"],
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        events=[
            {
                "event_date": "2026-05-01",
                "title": "Arguments",
                "description": "Listed for arguments after reply filing.",
                "review_status": "verified",
                "trust_state": "provider_verified",
            },
            {
                "event_date": "2026-04-20",
                "title": "HEARING",
                "description": "Petitioner directed to file reply by next date. Last opportunity.",
                "hearing_note": "Hearing happened and reply was directed.",
                "note_directions": ["File reply before next date", "Keep proof of service ready"],
                "next_hearing_date": "2026-06-15",
                "review_status": "verified",
                "trust_state": "provider_verified",
            },
        ],
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "description": "Petitioner shall file reply before the next date.",
                "lawyer_action": "File reply before next date",
                "review_status": "verified",
                "lifecycle_status": "open",
                "due_date": "2026-06-10",
                "trust_state": "user_verified",
            },
            {
                "description": "AI suggestion should not enter verified context.",
                "review_status": "unreviewed",
                "lifecycle_status": "open",
                "trust_state": "ai_extracted_needs_review",
            },
        ],
    )
    change_signal_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-2",
        changes=[
            {
                "change_kind": "next_date_changed",
                "title": "Next listed date changed",
                "description": "Court record now shows 2026-06-30.",
                "detected_at": datetime.now(timezone.utc),
                "source_type": "court_snapshot",
                "trust_state": "provider_verified",
                "severity": "medium",
                "urgency": "informational",
                "action_hint": "Check the old listed date.",
                "is_new_since_last_review": True,
            }
        ],
    )

    context = service.build_matter_record_ask_context("business-1", matter["matter_id"])

    assert context["document_ids"] == ["doc-1", "doc-2"]
    assert context["source_coverage"] == {
        "linked_document_count": 2,
        "skipped_unready_document_count": 0,
        "timeline_event_count": 2,
        "checked_direction_count": 1,
        "pending_court_update_count": 1,
    }
    assert context["source_coverage"]["pending_court_update_count"] == 1
    blocks = {block["label"]: block for block in context["source_blocks"]}
    assert "Matter: Alpha vs Beta" in blocks["Matter details"]["content"]
    assert "Client: Alpha" in blocks["Matter details"]["content"]
    assert "Client role: petitioner" in blocks["Matter details"]["content"]
    assert "Respondents:\n1. Beta Respondent\n2. Gamma Respondent" in blocks["Matter details"]["content"]
    assert "Lawyer notes: Strategy note: focus on reply and interim stay." in blocks["Matter details"]["content"]
    assert "Next listed date changed" in blocks["Pending checked court updates"]["content"]
    assert "Court record now shows 2026-06-30." in blocks["Pending checked court updates"]["content"]
    assert (
        "directions captured: File reply before next date; Keep proof of service ready"
        in blocks["Court timeline"]["content"]
    )
    assert "next date captured: 2026-06-15" in blocks["Court timeline"]["content"]
    assert "File reply before next date (due 2026-06-10)" in blocks["Checked directions"]["content"]
    assert "AI suggestion should not enter verified context" not in blocks["Checked directions"]["content"]


def test_build_matter_record_ask_context_allows_read_only_plan_locked_matter():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Retained closed matter",
            status="inactive_over_limit",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1"],
        ),
    )

    context = service.build_matter_record_ask_context("business-1", matter["matter_id"])

    assert context["matter_id"] == matter["matter_id"]
    assert context["document_ids"] == ["doc-1"]
    assert "Matter: Retained closed matter" in context["source_blocks"][0]["content"]


def test_inactive_and_disposed_matter_create_do_not_consume_active_counter():
    counter = FakeResourceCounter()
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service(resource_counter_service=counter)

    service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Inactive matter",
            status="inactive_over_limit",
            court_name="District Court",
            client_name="Alpha",
        ),
    )
    service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Disposed matter",
            status="disposed",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    assert counter.deltas == []

    active_matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Active matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    assert len(counter.deltas) == 1
    assert counter.deltas[0]["resource"] == "active_matters"
    assert counter.deltas[0]["delta"] == 1
    assert counter.deltas[0]["metadata"] == {"matter_id": active_matter["matter_id"]}


def test_inactive_over_limit_matter_is_read_only_but_deletable():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Locked matter",
            status="inactive_over_limit",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    with pytest.raises(LegalProviderError) as exc_info:
        service.update_matter(
            "business-1",
            matter["matter_id"],
            UpdateLegalMatterRequest(title="Should not save"),
        )

    assert exc_info.value.code == "LEGAL_MATTER_INACTIVE_OVER_LIMIT"
    assert exc_info.value.status_code == 403
    ask_context = service.build_matter_record_ask_context("business-1", matter["matter_id"])
    assert ask_context["matter_id"] == matter["matter_id"]
    assert ask_context["document_ids"] == []
    assert service.delete_matter("business-1", matter["matter_id"]) is True
    assert service.get_matter("business-1", matter["matter_id"]) is None


@pytest.mark.asyncio
async def test_inactive_over_limit_matter_cannot_run_provider_refresh():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Locked matter",
            status="inactive_over_limit",
            court_name="District Court",
            client_name="Alpha",
            cnr_number="MHDC010001232026",
        ),
    )

    with pytest.raises(LegalProviderError) as exc_info:
        await service.check_for_updates("business-1", matter["matter_id"])

    assert exc_info.value.code == "LEGAL_MATTER_INACTIVE_OVER_LIMIT"
    assert exc_info.value.status_code == 403


def test_dashboard_summary_separates_stale_listings_from_overdue_obligations():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    tomorrow = today + timedelta(days=1)

    stale_listing = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Stale listing matter",
            court_name="District Court",
            client_name="Client",
            next_date=yesterday,
        ),
    )
    today_matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Today matter",
            court_name="District Court",
            client_name="Client",
            next_date=today,
        ),
    )
    week_matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Tomorrow matter",
            court_name="District Court",
            client_name="Client",
            next_date=tomorrow,
            current_purpose="FOR COMPLIANCE",
        ),
    )
    service.document_repository.documents["doc-3"] = {
        "document_id": "doc-3",
        "business_id": "business-1",
        "status": "uploaded",
    }
    service.link_documents(
        "business-1",
        today_matter["matter_id"],
        LinkLegalMatterDocumentsRequest(
            linked_documents=[{"document_id": "doc-1", "role": "order"}],
        ),
    )
    service.link_documents(
        "business-1",
        week_matter["matter_id"],
        LinkLegalMatterDocumentsRequest(
            linked_documents=[{"document_id": "doc-3", "role": "order"}],
        ),
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=stale_listing["matter_id"],
        snapshot_id=None,
        actions=[
            {
                "action_type": "manual_obligation",
                "description": "File written statement before next date",
                "lawyer_action": "File written statement",
                "due_date": yesterday.isoformat(),
                "priority": "high",
                "status": "accepted",
                "review_status": "verified",
                "lifecycle_status": "open",
                "proof_required": "Filing receipt",
                "proof_document_ids": [],
                "relevance": "our_side",
                "trust_state": "user_verified",
            },
            {
                "action_type": "manual_obligation",
                "description": "Opponent shall file reply",
                "lawyer_action": "Track opponent reply",
                "due_date": yesterday.isoformat(),
                "priority": "high",
                "status": "accepted",
                "review_status": "verified",
                "lifecycle_status": "open",
                "proof_required": "Reply copy",
                "proof_document_ids": [],
                "relevance": "opponent_side",
                "trust_state": "user_verified",
            },
            {
                "action_type": "imported_order_review",
                "description": "Review imported order record for possible court directions",
                "priority": "normal",
                "status": "needs_review",
                "review_status": "needs_review",
                "lifecycle_status": "open",
                "relevance": "unknown",
                "trust_state": "ai_extracted_needs_review",
            },
        ],
    )

    summary = service.get_dashboard_summary("business-1")

    assert summary["active_matter_count"] == 3
    assert [item["title"] for item in summary["today"]] == ["Today matter"]
    assert [item["title"] for item in summary["this_week"]] == ["Tomorrow matter"]
    assert [item["title"] for item in summary["upcoming"]] == ["Tomorrow matter"]
    assert summary["upcoming"][0]["hearing_purpose"] is None
    assert [item["title"] for item in summary["stale_listings"]] == ["Stale listing matter"]
    assert summary["stale_listing_count"] == 1
    assert summary["overdue_obligation_count"] == 1
    assert summary["unreviewed_count"] == 0
    assert summary["unreviewed_obligations"] == []
    assert summary["overdue_obligations"][0]["matter_id"] == stale_listing["matter_id"]
    assert summary["overdue_obligations"][0]["days_overdue"] == 1
    assert summary["coverage_gaps"] == {
        "matters_without_order_pdf": 1,
        "linked_order_pdfs": 2,
        "processed_order_pdfs": 1,
        "unprocessed_order_pdfs": 1,
        "obligations_without_proof": 1,
    }

    alerts = service.list_dashboard_attention("business-1")
    assert "Overdue matter date" not in {alert["title"] for alert in alerts}
    assert any(alert["title"] == "Matter has past listed date" for alert in alerts)
    assert any(alert["title"] == "Checked direction past due" for alert in alerts)


def test_dashboard_summary_includes_matters_beyond_first_page():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    target_matter = None

    for index in range(120):
        matter = service.create_matter(
            "business-1",
            CreateLegalMatterRequest(
                title=f"Active matter {index + 1}",
                court_name="District Court",
                client_name="Client",
            ),
        )
        if index == 119:
            target_matter = matter

    assert target_matter is not None
    action_repository.create_many(
        business_id="business-1",
        matter_id=target_matter["matter_id"],
        snapshot_id=None,
        actions=[
            {
                "action_type": "manual_obligation",
                "description": "File compliance affidavit",
                "lawyer_action": "File compliance affidavit",
                "due_date": yesterday.isoformat(),
                "priority": "high",
                "status": "accepted",
                "review_status": "verified",
                "lifecycle_status": "open",
                "relevance": "our_side",
                "trust_state": "user_verified",
            }
        ],
    )

    summary = service.get_dashboard_summary("business-1")

    assert summary["matter_count"] == 120
    assert summary["summarized_matter_count"] == 120
    assert summary["active_matter_count"] == 120
    assert summary["overdue_obligation_count"] == 1
    assert summary["overdue_obligations"][0]["matter_id"] == target_matter["matter_id"]


@pytest.mark.asyncio
async def test_check_updates_returns_no_cnr_status_without_throwing():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    result = await service.check_for_updates("business-1", matter["matter_id"])

    assert result.status == "no_cnr"
    assert result.changed is False
    assert result.matter.sync_status == "no_cnr"
    assert result.snapshot_id is None


def test_readiness_packet_does_not_count_missing_matter_fields_as_sources():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    packet = service.prepare_readiness_packet(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
    )

    source_refs = {source["source_ref"] for source in packet["source_list"]}
    assert "matter:title" in source_refs
    assert "matter:court_name" in source_refs
    assert "matter:next_date" not in source_refs
    assert "matter:cnr_number" not in source_refs
    assert all(source["excerpt"] for source in packet["source_list"] if source["source_ref"].startswith("matter:"))
    next_hearing_section = next(
        section for section in packet["sections"] if section["section_key"] == "next_hearing_status"
    )
    assert next_hearing_section["source_refs"] == []
    assert next_hearing_section["warnings"] == ["No next listed date is available."]
    court_sync_section = next(
        section for section in packet["sections"] if section["section_key"] == "court_sync_status"
    )
    assert court_sync_section["source_refs"] == []


def test_readiness_warnings_are_lifecycle_and_overdue_aware():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    disposed = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Disposed matter",
            status="disposed",
            court_name="District Court",
            client_name="Alpha",
        ),
    )
    disposed_packet = service.prepare_readiness_packet(
        "business-1",
        disposed["matter_id"],
        generated_by="user-1",
    )
    assert "Matter has no next listed date." not in disposed_packet["warnings"]

    stale_active = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Stale active matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            next_date="2025-01-01",
        ),
    )
    stale_packet = service.prepare_readiness_packet(
        "business-1",
        stale_active["matter_id"],
        generated_by="user-1",
    )
    assert any("over 6 months ago" in warning for warning in stale_packet["warnings"])

    active = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Active matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            next_date="2026-06-01",
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=active["matter_id"],
        snapshot_id=None,
        events=[{"event_type": "hearing", "event_date": "2026-05-01", "title": "For steps"}],
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=active["matter_id"],
        snapshot_id=None,
        actions=[
            {
                "description": "File restoration application",
                "due_date": "2026-01-01",
                "review_status": "verified",
                "lifecycle_status": "open",
            }
        ],
    )

    active_packet = service.prepare_readiness_packet(
        "business-1",
        active["matter_id"],
        generated_by="user-1",
    )
    assert any("Checked direction past due" in warning for warning in active_packet["warnings"])


def test_readiness_warnings_use_source_backed_practitioner_court_states():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    weak_part_heard = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Weak part heard matter",
            status="active",
            court_name="High Court",
            client_name="Alpha",
            court_stage="PART HEARD",
        ),
    )
    weak_part_heard_packet = service.prepare_readiness_packet(
        "business-1",
        weak_part_heard["matter_id"],
        generated_by="user-1",
    )
    assert not any("Part-heard matter has no next listing" in warning for warning in weak_part_heard_packet["warnings"])

    weak_compliance = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Weak compliance matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            current_purpose="FOR COMPLIANCE",
            next_date="2026-06-01",
        ),
    )
    weak_compliance_packet = service.prepare_readiness_packet(
        "business-1",
        weak_compliance["matter_id"],
        generated_by="user-1",
    )
    assert not any("Compliance listing on 2026-06-01" in warning for warning in weak_compliance_packet["warnings"])

    exparte = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Ex-parte matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            next_date="2026-06-01",
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=exparte["matter_id"],
        snapshot_id=None,
        events=[
            {
                "event_type": "hearing",
                "event_date": "2026-05-01",
                "title": "EX-PARTE EVIDENCE",
                "description": "Defendant called absent. Hence defendant set exparte.",
            }
        ],
    )
    exparte_packet = service.prepare_readiness_packet(
        "business-1",
        exparte["matter_id"],
        generated_by="user-1",
    )
    assert any("Ex-parte event recorded on 2026-05-01" in warning for warning in exparte_packet["warnings"])

    restored_exparte = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Restored ex-parte matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            next_date="2026-06-01",
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=restored_exparte["matter_id"],
        snapshot_id=None,
        events=[
            {
                "event_type": "hearing",
                "event_date": "2026-05-01",
                "title": "EX-PARTE EVIDENCE",
                "description": "Defendant called absent. Hence defendant set exparte.",
            },
            {
                "event_type": "hearing",
                "event_date": "2026-05-15",
                "title": "Restored",
                "description": "Ex parte order set aside and matter restored.",
            },
        ],
    )
    restored_packet = service.prepare_readiness_packet(
        "business-1",
        restored_exparte["matter_id"],
        generated_by="user-1",
    )
    assert not any("Ex-parte event recorded" in warning for warning in restored_packet["warnings"])


def test_readiness_practitioner_warnings_use_explicit_court_stage_and_purpose_hints():
    service, *_ = build_service()

    warnings = service.readiness_service._practitioner_readiness_warnings(
        {"status": "active", "current_purpose": "FOR COMPLIANCE", "next_date": "2099-06-01"},
        [],
    )

    assert any("Compliance listing on 2099-06-01" in warning for warning in warnings)

    warnings = service.readiness_service._practitioner_readiness_warnings(
        {"status": "active", "court_stage": "PART HEARD"},
        [],
    )

    assert any("Part-heard matter has no next listing" in warning for warning in warnings)


def test_readiness_packet_log_preserves_safe_source_state_breadcrumbs(monkeypatch):
    from services.verticals.legal.readiness import assembly as readiness_assembly

    service, *_ = build_service()
    logged: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        readiness_assembly.logger,
        "info",
        lambda message, **fields: logged.append((message, fields)),
    )

    service.readiness_service._log_readiness_packet_created(
        packet={
            "business_id": "business-1",
            "matter_id": "matter-1",
            "packet_id": "packet-1",
            "status": "completed",
            "warnings": ["Compliance listing on 2099-06-01."],
            "staleness_warnings": [],
            "source_list": [{"source_ref": "matter:court_record"}],
            "sections": [{"section_key": "next_hearing_status"}],
            "degradation_level": "none",
        },
        matter={"court_stage": "PART HEARD", "current_purpose": "FOR COMPLIANCE"},
        timeline=[{"event_id": "event-1"}],
        obligations=[{"action_id": "action-1"}],
        documents=[{"document_id": "doc-1"}],
        change_signals=[],
        source_snapshot={"snapshot_id": "snapshot-1"},
        source_coverage={"orders_analyzed": 1, "orders_missing_pdf": 0},
        latency_ms=12,
    )

    assert logged
    message, fields = logged[0]
    assert message == "Legal readiness packet created"
    assert fields["operation"] == "readiness_packet_created"
    assert fields["packet_id"] == "packet-1"
    assert fields["warning_count"] == 1
    assert fields["source_count"] == 1
    assert fields["source_snapshot_id"] == "snapshot-1"
    assert fields["source_hint_fields"] == ["court_stage", "current_purpose"]
    assert "FOR COMPLIANCE" not in str(fields)


def test_import_payload_does_not_invent_stage_from_case_status():
    service, *_ = build_service()
    payload = service._court_matter_payload_from_import(
        LegalCourtRecordFacts(
            cnr_number="DLHC010001232026",
            case_status="ADJOURNED SINE DIE",
            petitioners=["Alpha"],
            respondents=["Beta"],
            case_type="WP",
            court_name="High Court",
            court_code="DLHC01",
            filing_number="Filing 1/2026",
            registration_date="2026-01-02",
            case_number="WP 1/2026",
            title="Alpha vs Beta",
            trust_state=LegalProviderTrustState.provider_verified,
        )
    )

    assert payload.status == "active"
    assert payload.notes is None
    assert not hasattr(payload, "court_stage")
    assert not hasattr(payload, "current_purpose")


@pytest.mark.asyncio
async def test_check_updates_marks_provider_unavailable_without_throwing():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    previous_synced_at = confirmed.matter.last_synced_at
    service.sync_service.court_data_provider = None

    result = await service.check_for_updates("business-1", confirmed.matter_id)

    assert result.status == "provider_unavailable"
    assert result.changed is False
    assert result.matter.sync_status == "provider_unavailable"
    assert result.matter.last_synced_at == previous_synced_at
    assert result.warnings[0].code == "LEGAL_PROVIDER_NOT_CONFIGURED"


@pytest.mark.asyncio
async def test_check_updates_records_refresh_requested_when_detail_not_ready():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    provider = PendingRefreshDetailCourtProvider()
    service.court_data_provider = provider
    service.sync_service.court_data_provider = provider

    result = await service.check_for_updates("business-1", confirmed.matter_id)

    assert result.status == "refresh_requested"
    assert result.changed is False
    assert result.snapshot_id is not None
    assert result.matter.sync_status == "refresh_requested"
    snapshots = list(snapshot_repository.snapshots.values())
    refresh_snapshot = next(snapshot for snapshot in snapshots if snapshot["request_kind"] == "case_refresh_request")
    assert refresh_snapshot["status"] == "refresh_requested"
    assert refresh_snapshot["normalized_payload"]["status"] == "refresh_requested"


@pytest.mark.asyncio
async def test_check_updates_continues_pending_refresh_instead_of_marking_stale_detail_no_changes():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    pending_provider = PendingRefreshDetailCourtProvider()
    service.court_data_provider = pending_provider
    service.sync_service.court_data_provider = pending_provider

    first = await service.check_for_updates("business-1", confirmed.matter_id)

    assert first.status == "refresh_requested"
    refresh_snapshot_id = first.snapshot_id
    assert refresh_snapshot_id
    stale_provider = StaleSuccessfulRefreshDetailCourtProvider()
    service.court_data_provider = stale_provider
    service.sync_service.court_data_provider = stale_provider

    second = await service.check_for_updates("business-1", confirmed.matter_id)

    assert second.status == "refresh_requested"
    assert second.changed is False
    assert second.snapshot_id == refresh_snapshot_id
    assert second.matter.sync_status == "refresh_requested"
    assert stale_provider.refresh_request_count == 0
    refresh_snapshot = snapshot_repository.snapshots[refresh_snapshot_id]
    assert refresh_snapshot["provider_transport"]["provider_freshness"]["decision"] == "still_refreshing"
    assert (
        len(
            [
                item
                for item in snapshot_repository.snapshots.values()
                if item["request_kind"] == "case_refresh_request"
            ]
        )
        == 1
    )


@pytest.mark.asyncio
async def test_prepare_readiness_packet_returns_phase_3_ready_contract():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )

    packet = service.prepare_readiness_packet(
        "business-1",
        confirmed.matter_id,
        generated_by="user-1",
    )

    section_keys = {section["section_key"] for section in packet["sections"]}
    assert {
        "matter_facts",
        "next_hearing_status",
        "recent_timeline_changes",
        "open_obligations",
        "document_readiness",
        "source_list",
    } <= section_keys
    assert packet["source_map"] == packet["source_list"]
    assert packet["linked_document_ids"] == ["doc-1"]
    assert packet["timeline_event_ids"]
    assert packet["obligation_ids"] == []
    assert packet["change_signal_ids"] == []
    assert packet["ai_sections"] == "not_included"
    assert packet["model_metadata"]["ce_invoked"] is False
    assert packet["model_metadata"]["mcp_invoked"] is False
    assert packet["model_metadata"]["mode"] == "bs_deterministic_pre_phase_3"
    assert packet["model_metadata"]["ai_sections_included"] is False
    assert packet["model_metadata"]["degradation_level"] == "none"
    assert "source_coverage" not in packet["model_metadata"]
    assert packet["degradation_level"] == "none"
    assert packet["degraded_sections"] == []
    assert packet["degraded_reason"] is None
    assert packet["ai_sections_included"] is False
    assert packet["step_trace"]
    assert {step["step"] for step in packet["step_trace"]} >= {
        "matter_load",
        "timeline_assembly",
        "obligation_assembly",
        "section_assembly",
        "deterministic_packet_complete",
    }
    assert packet["staleness_warnings"] == []
    assert isinstance(packet["latency_ms"], int)
    assert all(section["source_refs"] for section in packet["sections"] if section["items"])
    assert all(section["provenance"] for section in packet["sections"])
    assert (
        readiness_repository.find_latest(
            "business-1",
            confirmed.matter_id,
        )["packet_id"]
        == packet["packet_id"]
    )


@pytest.mark.asyncio
async def test_import_preview_stores_raw_snapshot_and_confirm_links_workflow_rows():
    (
        service,
        snapshot_repository,
        timeline_repository,
        action_repository,
        change_signal_repository,
        readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    assert service.court_data_provider.order_text_fetch_count == 0

    snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    assert preview.snapshot_id
    assert snapshot["raw_payload"] == {"case": {"cnr": "DLHC010001232026", "next": "10/05/2026"}}
    assert snapshot["provider_transport"]["import_freshness"] == "source_settled"
    snapshot["raw_payload"]["secret_token"] = "hidden"
    snapshot["raw_payload"]["case"]["order_url"] = (
        "https://webapi.ecourtsindia.com/api/partner/case/DLHC010001232026/order-md/order-1.pdf"
    )
    assert snapshot["normalized_payload"]["court_record_facts"]["cnr_number"] == "DLHC010001232026"
    assert preview.obligation_candidates == []
    assert preview.party_selection_options.petitioners[0].party_ref == "petitioner:0"
    assert preview.party_selection_options.respondents[0].party_ref == "respondent:0"
    assert service.import_confirm_requires_active_matter_capacity("business-1", preview.snapshot_id) is True

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert confirmed.snapshot_id == preview.snapshot_id
    assert confirmed.created_new_matter is True
    assert confirmed.matter.import_snapshot_id == preview.snapshot_id
    assert confirmed.matter.petitioners == ["Alpha"]
    assert confirmed.matter.respondents == ["Beta"]
    assert confirmed.matter_id == confirmed.matter.matter_id
    assert confirmed.matter.case_lifecycle is not None
    assert confirmed.matter.case_lifecycle.state == "active"
    assert confirmed.timeline_count == 1
    assert confirmed.obligation_count == 0
    assert confirmed.change_signal_count == 0
    assert snapshot_repository.snapshots[preview.snapshot_id]["matter_id"] == confirmed.matter_id
    assert timeline_repository.rows[0]["source_snapshot_id"] == preview.snapshot_id
    assert timeline_repository.rows[0]["title"] == "Arguments from retained raw"
    assert timeline_repository.rows[0]["source_order_ids"] == ["order-1"]
    assert "source_raw_path" not in timeline_repository.rows[0]
    assert "source_raw_paths" not in timeline_repository.rows[0]
    assert "source_raw_keys" not in timeline_repository.rows[0]
    assert "source_value_excerpt" not in timeline_repository.rows[0]
    assert action_repository.list_by_matter(business_id="business-1", matter_id=confirmed.matter_id) == []
    assert action_repository.rows[0]["action_type"] == "order_source_tracking"
    assert action_repository.rows[0]["is_obligation"] is False
    assert action_repository.rows[0]["source_snapshot_id"] == preview.snapshot_id
    assert change_signal_repository.rows == []

    source_snapshot = service.get_source_snapshot("business-1", confirmed.matter_id)
    assert source_snapshot.provider_label == "eCourts India"
    assert source_snapshot.source_check_label == "Import baseline"
    assert source_snapshot.display_summary["cnr_number"] == "DLHC010001232026"
    assert source_snapshot.display_summary["timeline_count"] == 1
    assert source_snapshot.display_summary["order_count"] == 1
    assert source_snapshot.orders[0]["order_id"] == "order-1"
    assert source_snapshot.orders[0]["order_url"] is None
    assert all(not hasattr(warning, "field") for warning in source_snapshot.warnings)
    assert not hasattr(source_snapshot, "raw_payload")
    assert not hasattr(source_snapshot, "source_index")
    assert not hasattr(source_snapshot, "provider_transport")
    assert not hasattr(source_snapshot, "quality")
    assert not hasattr(source_snapshot, "snapshot_id")
    assert not hasattr(source_snapshot, "raw_snapshot_id")
    assert not hasattr(source_snapshot, "raw_payload_hash")
    assert not hasattr(source_snapshot, "source_view_hash")
    runtime_payload = service._normalized_payload_from_snapshot(snapshot_repository.snapshots[preview.snapshot_id])
    assert runtime_payload["source_index"]["cached-history-1"]["raw_path"] == "$.case.history[0]"
    assert "source_index" not in snapshot_repository.snapshots[preview.snapshot_id]["normalized_payload"]
    assert len(service.matter_ai_summary_repository.rows) == 1
    summary = service.matter_ai_summary_repository.rows[0]
    assert summary["business_id"] == "business-1"
    assert summary["matter_id"] == confirmed.matter_id
    assert summary["source_snapshot_id"] == preview.snapshot_id
    assert summary["status"] == "failed"
    assert summary["failure_reason"] == "Legal matter AI summary queue is not configured"
    assert summary["idempotency_key"].startswith(f"matter_ai_summary:{confirmed.matter_id}:")

    replay = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert replay.matter_id == confirmed.matter_id
    assert replay.created_new_matter is False
    assert service.import_confirm_requires_active_matter_capacity("business-1", preview.snapshot_id) is False
    assert replay.matter.case_lifecycle is not None
    assert len(timeline_repository.rows) == 1
    assert action_repository.list_by_matter(business_id="business-1", matter_id=confirmed.matter_id) == []
    assert len(action_repository.rows) == 1
    assert len(change_signal_repository.rows) == 0
    assert len(service.matter_ai_summary_repository.rows) == 1

    matters, total = service.list_matters(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
    )

    assert total == 1
    assert matters[0]["unreviewed_change_signal_count"] == 0

    obligation = action_repository.create_many(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        snapshot_id=preview.snapshot_id,
        actions=[
            {
                "action_type": "manual_obligation",
                "description": "Review certified copy before hearing",
                "priority": "normal",
                "status": "needs_review",
                "review_status": "unreviewed",
                "trust_state": "user_added",
            }
        ],
    )[0]

    reviewed = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        obligation["action_id"],
        ReviewLegalObligationRequest(decision="accept"),
        reviewed_by="user-1",
    )

    assert reviewed["status"] == "accepted"
    assert reviewed["review_status"] == "verified"
    assert reviewed["trust_state"] == "user_verified"
    assert reviewed["reviewed_by"] == "user-1"

    edited = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        obligation["action_id"],
        ReviewLegalObligationRequest(review_status="edited", description="Review certified copy before hearing"),
        reviewed_by="user-1",
    )

    assert edited["review_status"] == "edited"
    assert edited["description"] == "Review certified copy before hearing"
    assert edited["review_metadata"]["original_description"]

    cannot_determine = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        obligation["action_id"],
        ReviewLegalObligationRequest(review_status="cannot_determine"),
        reviewed_by="user-1",
    )

    assert cannot_determine["review_status"] == "cannot_determine"
    assert cannot_determine["trust_state"] == "cannot_determine"

    linked = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(
            linked_documents=[
                {"document_id": "doc-1", "role": "order"},
                {"document_id": "doc-1", "role": "evidence"},
                {"document_id": "doc-2", "role": "evidence"},
            ]
        ),
    )

    assert linked["linked_document_ids"] == ["doc-1", "doc-2"]
    assert linked["linked_document_links"] == [
        {"document_id": "doc-1", "role": "order"},
        {"document_id": "doc-2", "role": "evidence"},
    ]

    proof_linked = service.link_obligation_proof_documents(
        "business-1",
        confirmed.matter_id,
        obligation["action_id"],
        LinkLegalObligationProofDocumentsRequest(proof_document_ids=["doc-1", "doc-1"]),
        reviewed_by="user-1",
    )

    assert proof_linked["proof_document_ids"] == ["doc-1"]

    proof_unlinked = service.unlink_obligation_proof_document(
        "business-1",
        confirmed.matter_id,
        obligation["action_id"],
        "doc-1",
        reviewed_by="user-1",
    )

    assert proof_unlinked["proof_document_ids"] == []

    hearing = service.log_hearing_outcome(
        "business-1",
        confirmed.matter_id,
        LogLegalHearingOutcomeRequest(
            hearing_date="2026-05-04",
            outcome="Court directed respondent to file counter.",
            next_date="2026-05-20",
            directions=["File rejoinder", "Serve advance copy"],
        ),
        created_by="user-1",
    )

    assert hearing.matter.next_date == "2026-05-20"
    assert hearing.timeline_event.event_type == "hearing_outcome"
    assert hearing.timeline_event.trust_state == "user_verified"
    assert len(hearing.obligation_candidates) == 2
    assert {candidate.trust_state for candidate in hearing.obligation_candidates} == {"user_verified"}

    provider_event = timeline_repository.create_many(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        snapshot_id="snapshot-1",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2026-05-20",
                "title": "FOR STEPS",
                "description": "Before: Court · For steps",
                "source_type": "court_data",
                "source_ref": "business_on_date:2026-05-20:abc:0",
                "confidence": 0.9,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            }
        ],
    )[0]
    annotated = service.log_hearing_outcome(
        "business-1",
        confirmed.matter_id,
        LogLegalHearingOutcomeRequest(
            event_id=provider_event["event_id"],
            hearing_date="2026-05-20",
            outcome="Filed memo and court granted time for rejoinder.",
            next_date="2026-06-10",
            directions=["File rejoinder"],
            document_ids=["doc-2"],
        ),
        created_by="user-1",
    )

    assert annotated.timeline_event.event_id == provider_event["event_id"]
    assert annotated.timeline_event.hearing_note == "Filed memo and court granted time for rejoinder."
    assert annotated.timeline_event.note_document_ids == ["doc-2"]
    assert annotated.timeline_event.linked_document_ids == ["doc-2"]
    assert annotated.obligation_candidates[0].source_event_id == provider_event["event_id"]
    assert annotated.obligation_candidates[0].source_document_id == "doc-2"

    reannotated = service.log_hearing_outcome(
        "business-1",
        confirmed.matter_id,
        LogLegalHearingOutcomeRequest(
            event_id=provider_event["event_id"],
            hearing_date="2026-05-20",
            outcome="Filed memo and court granted time for rejoinder. Corrected typo.",
            next_date="2026-05-25",
            directions=["File rejoinder"],
            document_ids=[],
        ),
        created_by="user-1",
    )

    assert reannotated.matter.next_date == "2026-06-10"
    assert reannotated.timeline_event.event_id == provider_event["event_id"]
    assert reannotated.timeline_event.note_document_ids == []
    assert reannotated.timeline_event.linked_document_ids == []
    quick_directions = [
        row
        for row in action_repository.rows
        if row.get("source_event_id") == provider_event["event_id"]
        and row.get("review_metadata", {}).get("created_from") == "post_hearing_quick_capture"
        and row.get("is_active")
    ]
    assert len(quick_directions) == 1

    relinked_event = service.link_timeline_document(
        "business-1",
        confirmed.matter_id,
        provider_event["event_id"],
        LinkLegalTimelineDocumentRequest(document_id="doc-2"),
    )
    assert relinked_event["linked_document_ids"] == ["doc-2"]

    unlinked_event = service.unlink_timeline_document(
        "business-1",
        confirmed.matter_id,
        provider_event["event_id"],
        "doc-2",
    )
    assert unlinked_event["linked_document_ids"] == []

    note_packet = service.prepare_readiness_packet(
        "business-1",
        confirmed.matter_id,
        generated_by="user-1",
    )
    hearing_note_section = next(
        section for section in note_packet["sections"] if section["section_key"] == "post_hearing_notes"
    )
    note_item = next(
        item
        for item in hearing_note_section["items"]
        if item.get("hearing_note") == "Filed memo and court granted time for rejoinder. Corrected typo."
    )
    assert note_item["event_date"] == provider_event["event_date"]
    assert note_item["source_ref"] == provider_event["source_ref"]
    assert "event_id" not in note_item
    assert "business_id" not in note_item
    assert "matter_id" not in note_item
    assert "is_active" not in note_item
    extraction_context = service._legal_extraction_context(
        business_id="business-1",
        matter=service.repository.matters[confirmed.matter_id],
        document_ids=["doc-2"],
    )
    assert any(
        note.get("event_id") == provider_event["event_id"]
        and note.get("hearing_note") == "Filed memo and court granted time for rejoinder. Corrected typo."
        for note in extraction_context["hearing_notes"]
    )
    assert any(
        event.get("event_id") == provider_event["event_id"]
        and event.get("context_reasons") is not None
        and "note_directions" in event
        for event in extraction_context["timeline_events"]
    )

    relinked = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-2"]),
    )

    assert relinked["linked_document_ids"] == ["doc-2"]

    cleared_links = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=[]),
    )

    assert cleared_links["linked_document_ids"] == []

    refresh = await service.check_for_updates("business-1", confirmed.matter_id)

    assert refresh.status == "no_changes"
    assert service.court_data_provider.order_text_fetch_count == 0
    assert refresh.changed is False
    assert refresh.snapshot_id
    assert refresh.created_timeline_count == 1
    assert refresh.created_obligation_count == 0
    assert refresh.created_change_signal_count == 0
    assert refresh.matter.sync_status == "no_changes"
    assert refresh.matter.last_refresh_snapshot_id == refresh.snapshot_id
    assert refresh.matter.next_date == "2026-05-10"
    assert refresh.matter.next_date_source == LegalProviderSource.ecourts_india.value
    assert [
        signal
        for signal in change_signal_repository.list_by_matter(
            business_id="business-1",
            matter_id=confirmed.matter_id,
        )
        if signal.get("source_snapshot_id") == refresh.snapshot_id and signal.get("change_kind") != "provider_warnings"
    ] == []

    packet = service.prepare_readiness_packet(
        "business-1",
        confirmed.matter_id,
        generated_by="user-1",
    )

    allowed_source_types = {
        "matter_field",
        "court_order",
        "timeline_event",
        "change_signal",
        "uploaded_document",
        "obligation",
        "authority",
        "court_record_fact",
    }
    section_keys = {section["section_key"] for section in packet["sections"]}
    assert "matter_facts" in section_keys
    assert "open_obligations" in section_keys
    assert packet["ai_sections"] == "not_included"
    assert packet["model_metadata"]["ce_invoked"] is False
    assert packet["source_list"]
    assert {source["source_type"] for source in packet["source_list"]} <= allowed_source_types
    assert {source["source_type"] for source in packet["source_map"]} <= allowed_source_types

    assert "change_signal" not in {source["source_type"] for source in packet["source_list"]}
    assert all(section["source_refs"] for section in packet["sections"] if section["items"])
    assert readiness_repository.find_latest("business-1", confirmed.matter_id)["packet_id"] == packet["packet_id"]
    open_section = next(section for section in packet["sections"] if section["section_key"] == "open_obligations")
    assert open_section["items"]
    assert "court_sync_status" in section_keys
    assert "document_roles" in section_keys
    assert "proof_link_status" in section_keys
    assert "post_hearing_notes" in section_keys
    proof_section = next(section for section in packet["sections"] if section["section_key"] == "proof_link_status")
    assert all("has_proof" in item for item in proof_section["items"])
    document_section = next(section for section in packet["sections"] if section["section_key"] == "document_readiness")
    assert all("role_label" in item for item in document_section["items"])

    assert service.delete_matter("business-1", confirmed.matter_id) is True
    assert service.get_matter("business-1", confirmed.matter_id) is None
    assert service.repository.find_by_import_snapshot("business-1", preview.snapshot_id) is None
    assert preview.snapshot_id not in snapshot_repository.snapshots
    assert not timeline_repository.list_by_matter(business_id="business-1", matter_id=confirmed.matter_id)
    assert not action_repository.list_by_matter(business_id="business-1", matter_id=confirmed.matter_id)
    assert not change_signal_repository.list_by_matter(business_id="business-1", matter_id=confirmed.matter_id)


@pytest.mark.asyncio
async def test_confirm_import_uses_exact_respondent_representation_context():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(
            preview.snapshot_id,
            represented_side="respondent",
            selected_party_refs=["respondent:0"],
        ),
    )

    assert confirmed.matter.client_name == "Beta"
    assert confirmed.matter.client_role == "respondent"
    assert confirmed.matter.opponent_name == "Alpha"
    assert confirmed.matter.representation_context is not None
    assert confirmed.matter.representation_context.represented_side == "respondent"
    assert confirmed.matter.representation_context.represented_parties[0].party_ref == "respondent:0"
    assert confirmed.matter.representation_context.represented_parties[0].name == "Beta"
    assert set(confirmed.matter.representation_context.model_dump(mode="json")) == {
        "source",
        "status",
        "represented_side",
        "selection_mode",
        "represented_parties",
        "display",
        "confirmed_at",
        "updated_at",
        "source_snapshot_id",
        "version",
        "metadata",
    }
    snapshot = snapshot_repository.find_by_id("business-1", preview.snapshot_id, include_expired=True)
    normalized = service._normalized_payload_from_snapshot(snapshot)
    court_source_hash = stable_normalized_payload_hash(normalized)
    pending_summary = service.matter_ai_summary_repository.rows[0]
    assert pending_summary["summary_source_hash"] != court_source_hash
    assert pending_summary["source_manifest"]["court_snapshot"]["source_hash"] == court_source_hash
    assert pending_summary["source_manifest"]["representation_context"][0]["source_type"] == "representation_context"
    assert (
        pending_summary["source_manifest"]["representation_context"][0]["metadata"]["represented_side"]
        == "respondent"
    )
    ledger = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=confirmed.matter_id,
    )
    court_ledger = next(item for item in ledger if item["source_type"] == "court_snapshot")
    assert court_ledger["source_hash"] == court_source_hash


@pytest.mark.asyncio
async def test_confirm_import_persists_provider_data_modified_at():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert confirmed.matter.provider_data_modified_at == datetime(2026, 5, 1, tzinfo=timezone.utc)


@pytest.mark.asyncio
async def test_confirm_import_supports_multiple_represented_parties_without_guessing_client():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    snapshot_repository.snapshots[preview.snapshot_id]["raw_payload"]["case"]["respondents"] = [
        "Respondent One",
        "Respondent Two",
        "Respondent Three",
    ]

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(
            preview.snapshot_id,
            represented_side="respondent",
            selected_party_refs=["respondent:0", "respondent:2"],
            selection_mode="multiple",
        ),
    )

    assert confirmed.matter.client_name == "Respondent One, Respondent Three"
    assert confirmed.matter.opponent_name == "Alpha"
    represented = confirmed.matter.representation_context.represented_parties
    assert [party.party_ref for party in represented] == ["respondent:0", "respondent:2"]
    assert [party.name for party in represented] == ["Respondent One", "Respondent Three"]


@pytest.mark.asyncio
async def test_confirm_import_all_on_side_supports_large_party_sets():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    respondents = [f"Government Respondent {index}" for index in range(1, 31)]
    snapshot_repository.snapshots[preview.snapshot_id]["raw_payload"]["case"]["respondents"] = respondents

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(
            preview.snapshot_id,
            represented_side="respondent",
            selected_party_refs=[f"respondent:{index}" for index in range(len(respondents))],
            selection_mode="all_on_side",
        ),
    )

    assert confirmed.matter.client_name == "All respondents"
    assert confirmed.matter.respondents == respondents
    assert confirmed.matter.representation_context.selection_mode == "all_on_side"
    assert len(confirmed.matter.representation_context.represented_parties) == len(respondents)


@pytest.mark.asyncio
async def test_confirm_import_duplicate_snapshot_race_returns_existing_matter():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    service.repository.raise_duplicate_snapshot_once = preview.snapshot_id

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert confirmed.created_new_matter is False
    assert confirmed.snapshot_id == preview.snapshot_id
    assert snapshot_repository.snapshots[preview.snapshot_id]["matter_id"] == confirmed.matter_id
    assert len(service.repository.matters) == 1


@pytest.mark.asyncio
async def test_confirm_import_duplicate_cnr_does_not_validate_new_representation_selection():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    first_preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    first = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(first_preview.snapshot_id),
    )

    duplicate_preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    duplicate = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(
            duplicate_preview.snapshot_id,
            represented_side="respondent",
            selected_party_refs=["petitioner:0"],
        ),
    )

    assert duplicate.created_new_matter is False
    assert duplicate.matter_id == first.matter_id
    assert len(service.repository.matters) == 1


@pytest.mark.asyncio
async def test_confirm_import_rejects_invalid_representation_selection():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    with pytest.raises(LegalProviderError) as exc:
        service.confirm_import_from_snapshot(
            "business-1",
            _confirm_request(
                preview.snapshot_id,
                represented_side="respondent",
                selected_party_refs=["petitioner:0"],
            ),
        )

    assert exc.value.code == "LEGAL_IMPORT_REPRESENTATION_INVALID"
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_provider_refresh_marks_representation_needs_review_when_party_changes():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    snapshot_repository.snapshots[preview.snapshot_id]["raw_payload"]["case"]["respondents"] = [
        "Respondent One",
        "Respondent Two",
    ]
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(
            preview.snapshot_id,
            represented_side="respondent",
            selected_party_refs=["respondent:1"],
        ),
    )

    updated = reconcile_representation_context_after_refresh(
        confirmed.matter.representation_context,
        _fake_court_record_facts(
            respondents=[
                "Respondent One",
                "Different Respondent Two",
            ]
        ),
    )

    assert updated is not None
    assert updated["status"] == "needs_review"
    mismatch = updated["metadata"]["refresh_reconciliation"]["mismatches"][0]
    assert mismatch["party_ref"] == "respondent:1"
    assert mismatch["reason"] == "party_name_changed_after_refresh"


def test_obligation_relevance_uses_exact_partial_representation_before_role_aliases():
    service, *_ = build_service()
    matter = {
        "petitioners": ["Alpha"],
        "respondents": ["Beta One", "Beta Two", "Beta Three"],
    }
    representation_context = {
        "represented_side": "respondent",
        "selection_mode": "single",
        "represented_parties": [
            {"party_ref": "respondent:1", "side": "respondent", "ordinal": 2, "name": "Beta Two"},
        ],
        "metadata": {"party_count_on_represented_side": 3},
    }

    assert (
        service._relevance_for_responsible_party(
            responsible_party="R2",
            client_role="respondent",
            representation_context=representation_context,
            matter=matter,
        )
        == "our_side"
    )
    assert (
        service._relevance_for_responsible_party(
            responsible_party="Respondents",
            client_role="respondent",
            representation_context=representation_context,
            matter=matter,
        )
        == "unknown"
    )
    assert (
        service._relevance_for_responsible_party(
            responsible_party="Petitioner",
            client_role="respondent",
            representation_context=representation_context,
            matter=matter,
        )
        == "opponent_side"
    )
    assert (
        service._relevance_for_responsible_party(
            responsible_party="Alpha",
            client_role="respondent",
            representation_context=representation_context,
            matter=matter,
        )
        == "opponent_side"
    )


@pytest.mark.asyncio
async def test_import_confirm_queues_matter_ai_summary_when_worker_queue_is_configured():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    transport = FakeMatterAISummaryTransport()
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = transport

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
        generated_by="user-1",
    )

    assert len(transport.messages) == 1
    queued = transport.messages[0]["message"]
    assert queued["action"] == "generate_legal_matter_ai_summary"
    assert queued["business_id"] == "business-1"
    assert queued["matter_id"] == confirmed.matter_id
    assert queued["source_snapshot_id"] == preview.snapshot_id
    assert queued["user_id"] == "user-1"
    assert service.matter_ai_summary_repository.rows[0]["queued_at"] is not None


@pytest.mark.asyncio
async def test_import_confirm_marks_matter_ai_summary_failed_in_strict_runtime_without_queue():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.settings = LegalVerticalSettings(environment="prod", provider_sync_enabled=False)

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
        generated_by="user-1",
    )

    summary = service.matter_ai_summary_repository.rows[0]
    assert summary["status"] == "failed"
    assert summary["failure_reason"] == "Legal matter AI summary queue is not configured"


@pytest.mark.asyncio
async def test_matter_ai_summary_worker_builds_intelligence_packet_and_stores_completed_summary():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.context_engine_adapter = FakeContextEngineAdapter(
        {
            "matter_ai_summary": {
                "summary_sections": {
                    "case_overview": "Alpha challenges Beta's action.",
                    "precedents": "Legal authorities were considered.",
                    "risks": ["Limitation and maintainability need review."],
                    "lawyer_watchouts": ["Verify court order text before filing."],
                },
                "research_results": {
                    "issues": ["writ maintainability"],
                    "authorities": [{"title": "Alpha v Beta", "provider": "indian_kanoon"}],
                },
                "warnings": [{"code": "VERIFY_AUTHORITY", "message": "Review citations before use."}],
            },
            "model_name": "unit-test-summary-model",
            "tokens_used": 321,
        }
    )
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = FakeMatterAISummaryTransport()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
        generated_by="user-1",
    )
    pending = service.matter_ai_summary_repository.rows[0]

    completed = service.process_matter_ai_summary_message(
        {
            "schema_version": "1.0.0",
            "action": "generate_legal_matter_ai_summary",
            "business_id": "business-1",
            "matter_id": confirmed.matter_id,
            "summary_id": pending["summary_id"],
            "source_snapshot_id": preview.snapshot_id,
            "summary_source_hash": pending["summary_source_hash"],
            "user_id": "user-1",
            "idempotency_key": pending["idempotency_key"],
        }
    )

    assert completed["status"] == "completed"
    assert completed["summary_sections"]["case_overview"] == "Alpha challenges Beta's action."
    assert completed["research_results"]["issues"] == ["writ maintainability"]
    assert completed["warnings"][0]["code"] == "VERIFY_AUTHORITY"
    assert service.context_engine_adapter.calls[0]["payload"]["active_tools"] == [
        "legal_research_query_builder",
        "legal_authority_search",
        "precedent_research",
    ]
    call = next(
        item["payload"]
        for item in service.context_engine_adapter.calls
        if item["payload"]["metadata"]["operation"] == "legal_case_intelligence_brief"
    )
    assert call["active_tools"] == ["legal_case_intelligence_brief"]
    assert call["response_mode"] == "raw_json"
    assert call["metadata"]["operation"] == "legal_case_intelligence_brief"
    assert call["metadata"]["generation_mode"] == "initial"
    assert call["metadata"]["research_policy"] == "bounded_research"
    assert call["metadata"]["execution_policy"]["max_tool_calls"] == 2
    assert call["metadata"]["execution_policy"]["return_artifacts"] == ["research_results", "research_manifest"]
    assert call["metadata"]["execution_policy"]["skip_cache"] is True
    assert call["metadata"]["execution_policy"]["tool_stage_deadline_seconds"] == 120
    assert call["metadata"]["execution_policy"]["tool_execution_timeout_seconds"] == 120
    assert "matter_intelligence_packet" in call["metadata"]
    packet = call["metadata"]["matter_intelligence_packet"]
    assert packet["generation_mode"] == "initial"
    assert packet["research_policy"] == "bounded_research"
    assert packet["matter"]["cnr_number"] == "DLHC010001232026"
    assert packet["truncated"] is False
    assert len(json.dumps(packet, default=str)) <= service.settings.matter_ai_summary_intelligence_packet_max_chars
    assert "DLHC010001232026" not in call["query"]


@pytest.mark.asyncio
async def test_matter_ai_summary_worker_observes_unsupported_legal_claims_without_blocking_persistence():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.context_engine_adapter = FakeContextEngineAdapter(
        {
            "matter_ai_summary": {
                "summary_sections": {
                    "case_overview": "Alpha vs Beta involves pending IAs.",
                    "current_status": "The matter is pending.",
                    "key_issues": ["Order XXXIX temporary injunction"],
                    "precedent_summary": "No provider-backed authorities were found for this issue.",
                    "risk_flags": [{"detail": "Order XXXIX injunction risk is central."}],
                    "lawyer_attention_points": ["Verify IA papers."],
                    "source_refs": ["order-1"],
                },
                "research_results": {"key_precedents": [], "authority_refs": []},
                "warnings": [],
            },
            "model_name": "unit-test-summary-model",
            "tokens_used": 321,
        }
    )
    service.settings = LegalVerticalSettings(
        matter_ai_summary_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-summary.fifo"
    )
    service.matter_ai_summary_transport = FakeMatterAISummaryTransport()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    snapshot["normalized_payload"]["orders"][0]["title"] = "Order on IA"
    snapshot["normalized_payload"]["orders"][0]["text_available"] = True
    snapshot["normalized_payload"]["orders"][0]["text_excerpt"] = (
        "The matter was called with IAs. No relief type or CPC order is visible."
    )
    snapshot["raw_payload"] = None

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
        generated_by="user-1",
    )
    pending = service.matter_ai_summary_repository.rows[0]

    completed = service.process_matter_ai_summary_message(
        {
            "schema_version": "1.0.0",
            "action": "generate_legal_matter_ai_summary",
            "business_id": "business-1",
            "matter_id": confirmed.matter_id,
            "summary_id": pending["summary_id"],
            "source_snapshot_id": preview.snapshot_id,
            "summary_source_hash": pending["summary_source_hash"],
            "user_id": "user-1",
            "idempotency_key": pending["idempotency_key"],
        }
    )

    assert completed["status"] == "completed"
    assert completed["model_metadata"]["legal_intelligence"]["evaluation_status"] in {"observed", "warn"}
    assert completed["model_metadata"]["legal_intelligence"]["rule_finding_count"] >= 1
    assert service.legal_intelligence_repository.observations
    observation = service.legal_intelligence_repository.observations[-1]
    assert observation["deterministic_findings"]
    assert observation["review_status"] == "unreviewed"
    assert service.matter_ai_summary_repository.find_by_id(
        business_id="business-1",
        summary_id=pending["summary_id"],
    )["summary_sections"]["key_issues"] == ["Order XXXIX temporary injunction"]


@pytest.mark.asyncio
async def test_refresh_disposed_provider_record_withholds_terminal_next_listing():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Disposed legacy matter",
            status="active",
            court_name="APHC",
            client_name="Alpha",
            cnr_number="APHC010571632023",
            next_date="2023-05-04",
        ),
    )

    class DisposedRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="DISPOSED",
                    next_date=None,
                    title="Alpha vs State",
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-disposed",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-disposed",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number, "status": "DISPOSED"}},
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = DisposedRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.matter.status == "disposed"
    assert refresh.matter.next_date is None
    assert refresh.matter.next_date_source == LegalProviderSource.ecourts_india.value
    signals = change_signal_repository.list_by_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )
    assert signals == []
    assert refresh.refresh_summary.headline == "Fresh court record checked. Baseline was reset."


@pytest.mark.asyncio
async def test_refresh_disposed_provider_record_without_listing_clears_stale_next_date():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Disposed no listing matter",
            status="active",
            court_name="APHC",
            client_name="Alpha",
            cnr_number="APHC010571632023",
            next_date="2023-05-04",
        ),
    )

    class DisposedNoListingRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="DISPOSED",
                    next_date=None,
                    title="Alpha vs State",
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-disposed-no-listing",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-disposed-no-listing",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number, "status": "DISPOSED"}},
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = DisposedNoListingRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.matter.status == "disposed"
    assert refresh.matter.next_date is None
    signal_kinds = [
        signal["change_kind"]
        for signal in change_signal_repository.list_by_matter(
            business_id="business-1",
            matter_id=matter["matter_id"],
        )
    ]
    assert signal_kinds == []
    assert refresh.refresh_summary.headline == "Fresh court record checked. Baseline was reset."


@pytest.mark.asyncio
async def test_provider_sync_to_disposed_releases_active_matter_capacity():
    counter = FakeResourceCounter()
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service(resource_counter_service=counter)

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Active matter later disposed",
            status="active",
            court_name="APHC",
            client_name="Alpha",
            cnr_number="APHC010571632023",
            next_date="2023-05-04",
        ),
    )

    class DisposedNoListingRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="DISPOSED",
                    next_date=None,
                    title="Alpha vs State",
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-disposed-counter",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-disposed-counter",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number, "status": "DISPOSED"}},
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = DisposedNoListingRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.matter.status == "disposed"
    assert [delta["delta"] for delta in counter.deltas] == [1, -1]
    assert counter.deltas[-1]["source"] == "vertical_legal_matter_provider_sync"
    assert counter.deltas[-1]["metadata"] == {"matter_id": matter["matter_id"]}
    assert counter.repairs[-1]["source"] == "vertical_legal_matter_provider_sync"
    assert counter.repairs[-1]["resource"] == "active_matters"
    assert counter.repairs[-1]["count"] == 0


@pytest.mark.asyncio
async def test_refresh_active_provider_missing_next_date_clears_stale_next_date():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Previously listed matter",
            status="active",
            court_name="APHC",
            client_name="Alpha",
            cnr_number="APHC010571632023",
            next_date="2026-06-20",
        ),
    )

    class ActiveNoNextDateRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            warnings = [
                LegalProviderWarning(
                    code="FIELD_MISSING",
                    message="Provider did not return a next hearing date.",
                    field="next_date",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            ]
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="ACTIVE",
                    next_date=None,
                    title="Alpha vs State",
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": warnings,
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-no-next-date",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-no-next-date",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number, "status": "ACTIVE"}},
                    warnings=warnings,
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = ActiveNoNextDateRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.matter.status == "active"
    assert refresh.matter.next_date is None
    assert refresh.matter.next_date_source == LegalProviderSource.ecourts_india.value
    signals = change_signal_repository.list_by_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )
    signal_kinds = [signal["change_kind"] for signal in signals]
    assert signal_kinds == []
    assert refresh.refresh_summary.headline == "Fresh court record checked. Baseline was reset."


@pytest.mark.asyncio
async def test_refresh_current_provider_status_wins_over_old_disposal_evidence():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Default dismissal matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            cnr_number="APGU000054682016",
            next_date=None,
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        events=[
            {
                "event_type": "court_order",
                "event_date": "2023-05-04",
                "title": "Disposed",
                "description": "Appeal dismissed for default.",
                "source_type": "court_data",
                "source_ref": "orders[0]",
                "source_order_id": "order-1",
                "review_status": "confirmed",
                "trust_state": "provider_verified",
            }
        ],
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "court_order_direction",
                "description": "Appeal is dismissed for default without costs.",
                "priority": "normal",
                "status": "accepted",
                "source_order_id": "order-1",
                "source_order_document_id": "doc-1",
                "source_ref": "doc-1/Page 1",
                "review_status": "verified",
                "trust_state": "user_verified",
            }
        ],
    )

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.matter.status == "active"
    assert refresh.matter.next_date == "2026-05-10"
    assert refresh.matter.case_lifecycle is not None
    assert refresh.matter.case_lifecycle.state == "active"
    assert refresh.matter.case_lifecycle.disposition_kind is None
    signals = change_signal_repository.list_by_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )
    status_signals = [signal for signal in signals if signal["change_kind"] == "status_changed"]
    assert all(signal["new_value"] != "disposed" for signal in status_signals)


def test_readiness_context_carries_source_backed_case_lifecycle():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Default dismissal context matter",
            status="disposed",
            court_name="District Court",
            client_name="Alpha",
            cnr_number="APGU000054682016",
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        events=[
            {
                "event_type": "court_order",
                "event_date": "2023-05-04",
                "title": "Disposed",
                "description": "Appeal dismissed for default.",
                "source_type": "court_data",
                "source_ref": "orders[0]",
                "source_order_id": "order-1",
                "review_status": "confirmed",
                "trust_state": "provider_verified",
            }
        ],
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "court_order_direction",
                "description": "Appeal is dismissed for default without costs.",
                "priority": "normal",
                "status": "accepted",
                "source_order_id": "order-1",
                "source_order_document_id": "doc-1",
                "source_ref": "doc-1/Page 1",
                "review_status": "verified",
                "trust_state": "user_verified",
            }
        ],
    )

    context = service.readiness_service.build_matter_readiness_context(
        "business-1",
        matter["matter_id"],
    )

    lifecycle = context.matter["case_lifecycle"]
    assert lifecycle["state"] == "disposed"
    assert lifecycle["disposition_kind"] == "default_dismissal"
    assert "Restoration deadline has passed" in lifecycle["next_action"]


def test_mutating_matter_responses_return_fresh_case_lifecycle():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual lifecycle matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    updated = service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(status="disposed"),
    )

    assert updated["case_lifecycle"]["state"] == "disposed"
    assert updated["case_lifecycle"]["disposition_kind"] == "other"


def test_hearing_note_response_refreshes_lifecycle_without_reload():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Stayed matter",
            status="stayed",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    result = service.log_hearing_outcome(
        "business-1",
        matter["matter_id"],
        LogLegalHearingOutcomeRequest(
            hearing_date=datetime(2026, 5, 1, tzinfo=timezone.utc).date(),
            outcome="Stay vacated. Matter relisted for 20-06-2026.",
        ),
        created_by="user-1",
    )

    assert result.matter.case_lifecycle is not None
    assert result.matter.case_lifecycle.state == "active"
    assert "stay was vacated" in result.matter.case_lifecycle.next_action.lower()


def test_hearing_note_client_request_replay_updates_one_event_and_direction_set():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Replay-safe matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    first = service.log_hearing_outcome(
        "business-1",
        matter["matter_id"],
        LogLegalHearingOutcomeRequest(
            client_request_id="quick-capture-1",
            hearing_date="2026-05-01",
            outcome="Court granted time for memo.",
            next_date="2026-06-10",
            directions=["File memo"],
        ),
        created_by="user-1",
    )

    replay = service.log_hearing_outcome(
        "business-1",
        matter["matter_id"],
        LogLegalHearingOutcomeRequest(
            client_request_id="quick-capture-1",
            hearing_date="2026-05-01",
            outcome="Court granted time for memo. Corrected note.",
            next_date="2026-06-10",
            directions=["File memo"],
            document_ids=["doc-1"],
        ),
        created_by="user-1",
    )

    assert replay.timeline_event.event_id == first.timeline_event.event_id
    assert replay.timeline_event.hearing_note == "Court granted time for memo. Corrected note."
    events = [
        row
        for row in timeline_repository.rows
        if row.get("source_ref") == "post_hearing:quick-capture-1" and row.get("is_active")
    ]
    assert len(events) == 1
    directions = [
        row
        for row in action_repository.rows
        if row.get("source_event_id") == first.timeline_event.event_id
        and row.get("review_metadata", {}).get("created_from") == "post_hearing_quick_capture"
        and row.get("is_active")
    ]
    assert len(directions) == 1
    assert directions[0]["source_ref"] == "post_hearing:quick-capture-1"
    assert directions[0]["proof_document_ids"] == ["doc-1"]


@pytest.mark.asyncio
async def test_refresh_status_alias_and_provider_warnings_do_not_create_review_updates():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Legacy listed matter",
            status="active",
            court_name="APHC",
            client_name="Alpha",
            cnr_number="APHC010571632023",
            next_date="2026-06-20",
        ),
    )
    service.repository.matters[matter["matter_id"]]["status"] = "listed"

    class WarningOnlyRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            warnings = [
                LegalProviderWarning(
                    code="FIELD_MISSING",
                    message="Provider did not return a filing number.",
                    field="filing_number",
                    trust_state=LegalProviderTrustState.cannot_determine,
                )
            ]
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="ACTIVE",
                    next_date="2026-06-20",
                    title="Alpha vs State",
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": warnings,
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-warning-only",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-warning-only",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number, "status": "ACTIVE"}},
                    warnings=warnings,
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = WarningOnlyRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.changed is False
    assert refresh.created_change_signal_count == 0
    assert refresh.matter.status == "active"
    assert refresh.warnings[0].code == "FIELD_MISSING"

    change_signal_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="legacy-snapshot",
        changes=[
            {
                "provider": LegalProviderSource.ecourts_india,
                "change_kind": "status_changed",
                "title": "Case status changed",
                "description": "Legacy alias-only signal should not be lawyer-reviewable.",
                "detected_at": datetime.now(timezone.utc),
                "source_type": "provider",
                "source_ref": "refresh:legacy-snapshot:status",
                "previous_value": "listed",
                "new_value": "active",
                "trust_state": LegalProviderTrustState.ai_extracted_needs_review,
                "is_new_since_last_review": True,
            }
        ],
    )
    change_signal_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="legacy-snapshot-active",
        changes=[
            {
                "provider": LegalProviderSource.ecourts_india,
                "change_kind": "status_changed",
                "title": "Case status changed",
                "description": "Applied active status should not remain in the current review banner.",
                "detected_at": datetime.now(timezone.utc),
                "source_type": "provider",
                "source_ref": "refresh:legacy-snapshot-active:status",
                "previous_value": "disposed",
                "new_value": "active",
                "trust_state": LegalProviderTrustState.ai_extracted_needs_review,
                "is_new_since_last_review": True,
            }
        ],
    )

    assert service.list_change_signals("business-1", matter["matter_id"]) == []
    assert service.get_matter("business-1", matter["matter_id"])["unreviewed_change_signal_count"] == 0
    packet = service.prepare_readiness_packet(
        "business-1",
        matter["matter_id"],
        generated_by="tester",
    )
    court_sync_section = next(
        section for section in packet["sections"] if section["section_key"] == "court_sync_status"
    )
    assert court_sync_section["items"][0]["unreviewed_change_signals"] == 0
    assert court_sync_section["trust_state"] == "provider_verified"


@pytest.mark.asyncio
async def test_refresh_enriches_existing_timeline_with_rich_business_text_without_duplicate():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Appeal matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            cnr_number="APGU000054682016",
            next_date="2023-03-21",
        ),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2023-03-10",
                "title": "HEARING",
                "description": "Before: Prl. District and Sessions Judge",
                "source_ref": "hearing_history[48]",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            }
        ],
    )

    class RichTimelineRefreshProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": _fake_court_record_facts(
                    cnr_number=cnr_number,
                    case_status="PENDING",
                    next_date=None,
                ),
                "timeline_events": [
                    LegalTimelineEventDraft(
                        provider=LegalProviderSource.ecourts_india,
                        event_type="court_hearing",
                        event_date="2023-03-10",
                        title="HEARING",
                        description=(
                            "Before: Prl. District and Sessions Judge · For hearing, at request of "
                            "appellant counsel adjourned on payment of costs of Rs.100/- payable to respondents."
                        ),
                        next_hearing_date="2023-03-21",
                        source_ref="business_on_date:2023-03-10:abc123:0",
                        confidence=0.9,
                    )
                ],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-rich",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-rich",
                    normalized_payload={},
                    raw_payload={"case": {"cnr": cnr_number}},
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = RichTimelineRefreshProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])
    timeline = timeline_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"])

    assert refresh.created_timeline_count == 0
    assert len(timeline) == 1
    assert "payment of costs" in timeline[0]["description"]
    assert timeline[0]["next_hearing_date"] == "2023-03-21"
    assert timeline[0]["source_ref"].startswith("business_on_date:")


def test_timeline_diff_does_not_date_match_when_multiple_rows_share_date():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = [
        {
            "event_id": "event-1",
            "business_id": "business-1",
            "matter_id": "matter-1",
            "event_type": "hearing",
            "event_date": "2026-05-01",
            "title": "Court hearing",
            "description": "Listed for steps",
            "source_ref": "courtCaseData.historyOfCaseHearings[0]",
        },
        {
            "event_id": "event-2",
            "business_id": "business-1",
            "matter_id": "matter-1",
            "event_type": "order",
            "event_date": "2026-05-01",
            "title": "Order uploaded",
            "description": "Order record",
            "source_ref": "courtCaseData.interimOrders[0]",
        },
    ]
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="hearing",
            event_date="2026-05-01",
            title="Arguments heard",
            description="Arguments heard and posted for orders",
            source_ref="courtCaseData.businessOnDateEntries[1]",
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert len(new_docs) == 1
    assert new_docs[0]["title"] == "Arguments heard"


def test_timeline_diff_does_not_date_match_single_same_day_different_event_type():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = timeline_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "order",
                "event_date": "2026-05-01",
                "title": "Order uploaded",
                "description": "Order record for the day",
                "source_ref": "courtCaseData.interimOrders[0]",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            }
        ],
    )
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="court_hearing",
            event_date="2026-05-01",
            title="HEARING",
            description="Detailed hearing business",
            source_ref="courtCaseData.businessOnDateEntries[0]",
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert len(new_docs) == 1
    assert new_docs[0]["description"] == "Detailed hearing business"
    assert timeline_repository.rows == existing


def test_timeline_diff_matches_generic_hearing_title_drift_without_date_only_fallback():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = timeline_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2026-05-01",
                "title": "Court hearing",
                "description": "Before: Court",
                "source_ref": "courtCaseData.historyOfCaseHearings[0]",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
            {
                "event_type": "order",
                "event_date": "2026-05-01",
                "title": "Order uploaded",
                "description": "Order record",
                "source_ref": "courtCaseData.interimOrders[0]",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
        ],
    )
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="court_hearing",
            event_date="2026-05-01",
            title="HEARING",
            description="Detailed business text",
            source_ref="courtCaseData.businessOnDateEntries[0]",
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert new_docs == []
    assert len(timeline_repository.rows) == 2
    hearing = next(row for row in timeline_repository.rows if row["event_type"] == "court_hearing")
    assert hearing["description"] == "Detailed business text"
    assert hearing["source_ref"] == "courtCaseData.businessOnDateEntries[0]"


def test_timeline_diff_refreshes_provider_fields_for_same_hearing_when_payload_gets_richer():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = timeline_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2026-03-25",
                "title": "Arguments",
                "description": "Next: 2026-05-07",
                "next_hearing_date": "2026-05-07",
                "next_purpose": "Arguments",
                "source_ref": "hearing_history:2026-03-25:e8d5f0a9ef7d:32",
                "source_raw_path": "$.data.courtCaseData.historyOfCaseHearings[32]",
                "source_raw_paths": ["$.data.courtCaseData.historyOfCaseHearings[32]"],
                "source_raw_keys": ["businessOnDate", "hearingDate", "purposeOfListing"],
                "linked_document_ids": ["lawyer-doc-1"],
                "hearing_note": "Preserve lawyer note",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            }
        ],
    )
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="court_hearing",
            event_date="2026-03-25",
            title="Arguments",
            description="Next: 2026-05-07",
            next_hearing_date="2026-05-07",
            next_purpose="Further Consideration",
            source_ref="hearing_history:2026-03-25:e8d5f0a9ef7d:32",
            source_raw_path="$.data.tribunalCaseData.historyOfCaseHearings[32]",
            source_raw_paths=["$.data.tribunalCaseData.historyOfCaseHearings[32]"],
            source_raw_keys=[
                "businessOnDate",
                "hearingDate",
                "purposeOfListing",
                "courtNo",
                "actionTaken",
                "caseStatusAtHearing",
                "nextPurpose",
            ],
            source_value_excerpt="Next: 2026-05-07",
            importance="important",
            context_reasons=["arguments_or_final_hearing"],
            confidence=0.7,
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert new_docs == []
    assert len(timeline_repository.rows) == 1
    hearing = timeline_repository.rows[0]
    assert hearing["next_purpose"] == "Further Consideration"
    assert "source_raw_path" not in hearing
    assert "source_raw_paths" not in hearing
    assert "source_raw_keys" not in hearing
    assert "source_value_excerpt" not in hearing
    assert hearing["linked_document_ids"] == ["lawyer-doc-1"]
    assert hearing["hearing_note"] == "Preserve lawyer note"


def test_timeline_diff_does_not_semantic_match_ambiguous_generic_same_date():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = timeline_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2026-05-01",
                "title": "Court hearing",
                "description": "Morning board business",
                "source_ref": "historyOfCaseHearings:2026-05-01:morning:0",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
            {
                "event_type": "hearing",
                "event_date": "2026-05-01",
                "title": "HEARING",
                "description": "Afternoon board business",
                "source_ref": "historyOfCaseHearings:2026-05-01:afternoon:1",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
        ],
    )
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="business_on_date",
            event_date="2026-05-01",
            title="Business on date",
            description="Detailed business text that could be either row",
            source_ref="businessOnDateEntries:2026-05-01:fresh:0",
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert len(new_docs) == 1
    assert new_docs[0]["description"] == "Detailed business text that could be either row"
    assert [row["description"] for row in timeline_repository.rows] == [
        "Morning board business",
        "Afternoon board business",
    ]


def test_timeline_diff_uses_unique_description_identity_for_same_date_generic_rows():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    existing = timeline_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-old",
        events=[
            {
                "event_type": "court_hearing",
                "event_date": "2026-05-01",
                "title": "Court hearing",
                "description": "Morning board business",
                "source_ref": "historyOfCaseHearings:2026-05-01:morning:0",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
            {
                "event_type": "hearing",
                "event_date": "2026-05-01",
                "title": "HEARING",
                "description": "Afternoon board business",
                "source_ref": "historyOfCaseHearings:2026-05-01:afternoon:1",
                "confidence": 0.7,
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
            },
        ],
    )
    fresh = [
        LegalTimelineEventDraft(
            provider=LegalProviderSource.ecourts_india,
            event_type="business_on_date",
            event_date="2026-05-01",
            title="Business on date",
            description="Afternoon board business",
            next_hearing_date="2026-05-20",
            source_ref="businessOnDateEntries:2026-05-01:afternoon-rich:0",
            trust_state=LegalProviderTrustState.ai_extracted_needs_review,
        )
    ]

    new_docs = service.sync_service._new_timeline_docs(existing, fresh)

    assert new_docs == []
    assert len(timeline_repository.rows) == 2
    morning = next(row for row in timeline_repository.rows if row["description"] == "Morning board business")
    afternoon = next(row for row in timeline_repository.rows if row["description"] == "Afternoon board business")
    assert morning.get("next_hearing_date") is None
    assert afternoon["next_hearing_date"] == "2026-05-20"


def test_source_delta_diff_creates_source_cited_change_signal():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    docs = service.sync_service._change_signal_docs(
        matter={"status": "active", "next_date": "2026-05-20"},
        snapshot_id="snapshot-ia-1",
        existing_signals=[],
        source_deltas=[
            LegalCourtSourceDelta(
                family="applications",
                change_type="added",
                identity_key="application:ia-1-2026",
                source_ref="courtCaseData.interlocutoryApplications[0]",
                source_refs=["courtCaseData.interlocutoryApplications[0]"],
                changed_fields=["regNo", "status"],
                previous_value=None,
                new_value={"regNo": "IA/1/2026", "status": "Pending"},
                materiality="review_signal",
                signal_kind="new_application_records",
                reason_codes=["applications_record_added"],
                content_hash="hash-ia-1",
            )
        ],
    )

    assert len(docs) == 1
    assert docs[0]["change_kind"] == "new_application_records"
    assert docs[0]["severity"] == "high"
    assert "applications_record_added" in docs[0]["reason_codes"]
    assert docs[0]["source_refs"] == ["courtCaseData.interlocutoryApplications[0]"]
    assert docs[0]["resolution_key"].startswith("new_application_records:")


def test_source_delta_diff_uses_resolution_key_to_avoid_repeat_review_signal():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    source_deltas = [
        LegalCourtSourceDelta(
            family="registry_defects",
            change_type="added",
            identity_key="registry_defect:defect-pending",
            source_ref="courtCaseData.officeReports[0]",
            source_refs=["courtCaseData.officeReports[0]"],
            changed_fields=["status"],
            previous_value=None,
            new_value={"status": "Defect pending"},
            materiality="review_signal",
            signal_kind="registry_defect_update",
            reason_codes=["registry_defects_record_added"],
            content_hash="hash-registry-1",
        )
    ]
    first_docs = service.sync_service._change_signal_docs(
        matter={"status": "active"},
        snapshot_id="snapshot-registry-1",
        existing_signals=[],
        source_deltas=source_deltas,
    )

    second_docs = service.sync_service._change_signal_docs(
        matter={"status": "active"},
        snapshot_id="snapshot-registry-2",
        existing_signals=[{**first_docs[0], "is_new_since_last_review": True}],
        source_deltas=source_deltas,
    )

    assert len(first_docs) == 1
    assert first_docs[0]["change_kind"] == "registry_defect_update"
    assert second_docs == []


@pytest.mark.asyncio
async def test_check_updates_uses_raw_baseline_for_review_signals():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()
    cnr_number = "APGU000054682016"
    baseline_raw = {
        "data": {
            "courtCaseData": {
                "cnr": cnr_number,
                "caseStatus": "PENDING",
                "petitioners": ["Alpha"],
                "respondents": ["Beta"],
                "caseType": "CS",
                "cnrCourtCode": "APGU1E",
                "filingNumber": "F-1",
                "registrationNumber": "R-1",
                "registrationDate": "2026-01-01",
                "nextHearingDate": "2026-06-15",
                "historyOfCaseHearings": [
                    {"businessOnDate": "2026-05-20", "purposeOfListing": "Arguments", "judge": "Judge A"}
                ],
            }
        }
    }
    baseline_facts = _fake_court_record_facts(cnr_number=cnr_number, next_date="2026-06-15")
    baseline_snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-import",
        request_hash="hash-import",
        raw_payload=baseline_raw,
        normalized_payload={"court_record_facts": baseline_facts.model_dump(mode="json")},
        warnings=[],
    )
    matter_payload = service._court_matter_payload_from_import(baseline_facts).model_dump(mode="json")
    matter = service.repository.create_from_import(
        "business-1",
        matter_payload,
        snapshot_id=baseline_snapshot["snapshot_id"],
        provider=LegalProviderSource.ecourts_india.value,
    )
    snapshot_repository.mark_confirmed("business-1", baseline_snapshot["snapshot_id"], matter["matter_id"])

    class RawDiffProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            fresh_raw = {
                "data": {
                    "courtCaseData": {
                        "cnr": cnr_number,
                        "caseStatus": "PENDING",
                        "petitioners": ["Alpha"],
                        "respondents": ["Beta"],
                        "caseType": "CS",
                        "cnrCourtCode": "APGU1E",
                        "filingNumber": "F-1",
                        "registrationNumber": "R-1",
                        "registrationDate": "2026-01-01",
                        "nextHearingDate": "2026-07-10",
                        "historyOfCaseHearings": [
                            {
                                "businessOnDate": "2026-05-20",
                                "purposeOfListing": "Arguments",
                                "judge": "Judge A",
                            },
                            {
                                "businessOnDate": "2026-06-15",
                                "purposeOfListing": "Orders",
                                "judge": "Judge B",
                            },
                        ],
                        "interlocutoryApplications": [
                            {"regNo": "IA-1-2026", "filingDate": "2026-06-01", "status": "Pending"}
                        ],
                    }
                }
            }
            return {
                "court_record_facts": _fake_court_record_facts(cnr_number=cnr_number, next_date="2026-07-10"),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-raw-diff",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-raw-diff",
                    normalized_payload={},
                    raw_payload=fresh_raw,
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = RawDiffProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])
    signal_kinds = {
        signal["change_kind"]
        for signal in change_signal_repository.list_by_matter(
            business_id="business-1",
            matter_id=matter["matter_id"],
        )
    }

    assert refresh.status == "changes_found"
    assert refresh.changed is True
    assert refresh.refresh_summary.headline == "1 new hearing, 1 IA/application update, next date moved to 10 Jul."
    assert signal_kinds >= {"next_date_changed", "new_timeline_events", "new_application_records"}
    assert service.repository.matters[matter["matter_id"]]["last_diffed_court_snapshot_id"] == refresh.snapshot_id


@pytest.mark.asyncio
async def test_check_updates_uses_raw_payload_hash_fast_path_for_unchanged_source(monkeypatch):
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()
    cnr_number = "ABCD123456789012"
    raw_payload = {
        "data": {
            "courtCaseData": {
                "cnr": cnr_number,
                "caseStatus": "PENDING",
                "petitioners": ["Alpha"],
                "respondents": ["Beta"],
                "caseType": "CS",
                "cnrCourtCode": "APGU1E",
                "filingNumber": "F-1",
                "registrationNumber": "R-1",
                "registrationDate": "2026-01-01",
                "nextHearingDate": "2026-06-15",
            }
        }
    }
    facts = _fake_court_record_facts(cnr_number=cnr_number, next_date="2026-06-15")
    builder = EcourtsIndiaSourceViewBuilder()
    source_view = builder.build(raw_payload)
    baseline_snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-import",
        request_hash="hash-import",
        raw_payload=raw_payload,
        normalized_payload={"court_record_facts": facts.model_dump(mode="json")},
        raw_payload_hash=builder.raw_payload_hash(raw_payload),
        source_view_version=source_view["view_version"],
        source_view_hash=source_view["source_view_hash"],
        warnings=[],
    )
    matter = service.repository.create_from_import(
        "business-1",
        service._court_matter_payload_from_import(facts).model_dump(mode="json"),
        snapshot_id=baseline_snapshot["snapshot_id"],
        provider=LegalProviderSource.ecourts_india.value,
    )
    snapshot_repository.mark_confirmed("business-1", baseline_snapshot["snapshot_id"], matter["matter_id"])

    class SameRawProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": facts,
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-same-raw",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-same-raw",
                    normalized_payload={},
                    raw_payload=raw_payload,
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    def fail_build(self, payload):
        raise AssertionError("source view build should be skipped when canonical raw payload hash is unchanged")

    service.sync_service.court_data_provider = SameRawProvider()
    monkeypatch.setattr(EcourtsIndiaSourceViewBuilder, "build", fail_build)

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.source_diff_count == 0
    assert refresh.changed is False
    assert change_signal_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"]) == []


@pytest.mark.asyncio
async def test_check_updates_marks_no_changes_when_freshness_proven_but_source_view_unchanged():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()
    cnr_number = "ABCD123456789012"
    raw_payload = {
        "data": {
            "courtCaseData": {
                "cnr": cnr_number,
                "caseStatus": "PENDING",
                "petitioners": ["Alpha"],
                "respondents": ["Beta"],
                "caseType": "CS",
                "cnrCourtCode": "APGU1E",
                "filingNumber": "F-1",
                "registrationNumber": "R-1",
                "registrationDate": "2026-01-01",
                "nextHearingDate": "2026-06-15",
            }
        }
    }
    baseline_facts = _fake_court_record_facts(
        cnr_number=cnr_number,
        next_date="2026-06-15",
        provider_data_modified_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    builder = EcourtsIndiaSourceViewBuilder()
    source_view = builder.build(raw_payload)
    baseline_snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-import",
        request_hash="hash-import",
        raw_payload=raw_payload,
        normalized_payload={"court_record_facts": baseline_facts.model_dump(mode="json")},
        raw_payload_hash=builder.raw_payload_hash(raw_payload),
        source_view_version=source_view["view_version"],
        source_view_hash=source_view["source_view_hash"],
        warnings=[],
    )
    matter = service.repository.create_from_import(
        "business-1",
        service._court_matter_payload_from_import(baseline_facts).model_dump(mode="json"),
        snapshot_id=baseline_snapshot["snapshot_id"],
        provider=LegalProviderSource.ecourts_india.value,
    )
    snapshot_repository.mark_confirmed("business-1", baseline_snapshot["snapshot_id"], matter["matter_id"])

    class ProvenFreshSameSourceProvider(FakeCourtProvider):
        async def refresh_case(self, cnr_number: str, **kwargs):
            now = datetime.now(timezone.utc)
            return {
                "court_record_facts": baseline_facts.model_copy(
                    update={"provider_data_modified_at": datetime(2026, 5, 2, tzinfo=timezone.utc)}
                ),
                "timeline_events": [],
                "orders": [],
                "change_signals": [],
                "warnings": [],
                "refresh_freshness": {
                    "decision": "freshness_proven",
                    "reason": "provider_date_modified_advanced",
                    "baseline_provider_data_modified_at": "2026-05-01T00:00:00+00:00",
                    "latest_observed_provider_data_modified_at": "2026-05-02T00:00:00+00:00",
                    "baseline_source_view_hash": source_view["source_view_hash"],
                    "observed_source_view_hash": source_view["source_view_hash"],
                    "detail_request_ids": [kwargs.get("request_id")],
                    "poll_attempts": 1,
                    "elapsed_seconds": 1,
                },
                "snapshot": LegalCourtSnapshot(
                    provider=LegalProviderSource.ecourts_india,
                    provider_request_id="provider-refresh-same-source",
                    request_kind="case_refresh",
                    request_hash="hash-refresh-same-source",
                    normalized_payload={},
                    raw_payload=raw_payload,
                    warnings=[],
                    created_at=now,
                    stored=False,
                ),
            }

    service.sync_service.court_data_provider = ProvenFreshSameSourceProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "no_changes"
    assert refresh.changed is False
    assert refresh.source_diff_count == 0
    assert refresh.matter.provider_data_modified_at == datetime(2026, 5, 2, tzinfo=timezone.utc)
    assert refresh.matter.sync_status == "no_changes"
    assert change_signal_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"]) == []


@pytest.mark.asyncio
async def test_check_updates_immediate_unproven_detail_stores_pending_refresh_snapshot():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()
    cnr_number = "ABCD123456789012"
    raw_payload = {
        "data": {
            "courtCaseData": {
                "cnr": cnr_number,
                "caseStatus": "PENDING",
                "petitioners": ["Alpha"],
                "respondents": ["Beta"],
                "caseType": "CS",
                "nextHearingDate": "2026-06-15",
            },
            "entityInfo": {"dateModified": "2026-05-01T00:00:00Z"},
        }
    }
    baseline_facts = _fake_court_record_facts(
        cnr_number=cnr_number,
        next_date="2026-06-15",
        provider_data_modified_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    builder = EcourtsIndiaSourceViewBuilder()
    source_view = builder.build(raw_payload)
    baseline_snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-import",
        request_hash="hash-import",
        raw_payload=raw_payload,
        normalized_payload={"court_record_facts": baseline_facts.model_dump(mode="json")},
        raw_payload_hash=builder.raw_payload_hash(raw_payload),
        source_view_version=source_view["view_version"],
        source_view_hash=source_view["source_view_hash"],
        warnings=[],
    )
    matter = service.repository.create_from_import(
        "business-1",
        service._court_matter_payload_from_import(baseline_facts).model_dump(mode="json"),
        snapshot_id=baseline_snapshot["snapshot_id"],
        provider=LegalProviderSource.ecourts_india.value,
    )
    snapshot_repository.mark_confirmed("business-1", baseline_snapshot["snapshot_id"], matter["matter_id"])
    service.sync_service.court_data_provider = ImmediateUnprovenRefreshDetailCourtProvider()

    refresh = await service.check_for_updates("business-1", matter["matter_id"])

    assert refresh.status == "refresh_requested"
    assert refresh.changed is False
    assert refresh.snapshot_id
    pending_snapshot = snapshot_repository.snapshots[refresh.snapshot_id]
    assert pending_snapshot["request_kind"] == "case_refresh_request"
    assert pending_snapshot["provider_transport"]["provider_freshness"]["decision"] == "still_refreshing"
    assert change_signal_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"]) == []


def test_order_pdf_dispatch_claims_download_before_thread_start(monkeypatch):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            }
        ],
    )
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(environment="dev", ecourts_india_base_url="https://provider.example"),
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    calls = []

    monkeypatch.setattr(service, "_download_and_store_order_pdf", lambda **kwargs: calls.append(kwargs))

    order = {
        "order_id": "order-1",
        "order_date": "2026-04-01",
        "order_url": "https://provider.example/order-1.pdf",
    }
    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[order],
    )
    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[order],
    )

    assert len(calls) == 1
    assert action_repository.rows[0]["source_order_pdf_status"] == "downloading"
    assert action_repository.rows[0]["source_order_download_attempted_at"]


def test_order_pdf_production_gap_keeps_order_retryable_without_attempt_timestamp():
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "unavailable",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            }
        ],
    )
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(environment="prod"),
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )

    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[
            {
                "order_id": "order-1",
                "order_date": "2026-04-01",
                "order_url": "https://provider.example/order-1.pdf",
            }
        ],
    )

    assert action_repository.rows[0]["source_order_pdf_status"] == "pending"
    assert "source_order_download_attempted_at" not in action_repository.rows[0]


def test_order_pdf_production_dispatch_queues_sqs_message(monkeypatch):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1.pdf",
                "source_order_pdf_status": "unavailable",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            }
        ],
    )
    sent_messages = []
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(
            environment="prod",
            order_pdf_download_queue_url="https://sqs.ap-south-1.amazonaws.com/123/legal-order-pdf.fifo",
        ),
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    monkeypatch.setattr(
        service.transport_adapter,
        "send_download_message",
        lambda **kwargs: sent_messages.append(kwargs),
    )

    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[
            {
                "order_id": "order-1.pdf",
                "order_date": "2026-04-01",
                "order_url": "https://provider.example/order-1.pdf",
            }
        ],
        user_id="user-1",
    )

    assert len(sent_messages) == 1
    assert sent_messages[0]["queue_url"].endswith("legal-order-pdf.fifo")
    assert sent_messages[0]["message_group_id"] == "legal-order-pdf:business-1:matter-1"
    assert sent_messages[0]["deduplication_id"] == "legal-order-pdf:business-1:proj-1:order-1.pdf"
    assert sent_messages[0]["message"]["action"] == "download_legal_order_pdf"
    assert action_repository.rows[0]["source_order_pdf_status"] == "downloading"
    assert action_repository.rows[0]["source_order_download_attempted_at"]


def test_order_pdf_download_rejects_non_pdf_provider_content(monkeypatch):
    settings = LegalVerticalSettings(environment="dev", ecourts_india_base_url="https://provider.example")
    service = LegalOrderPdfDownloadService(
        settings=settings,
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=FakeWorkflowRepository("action_id"),
        transport_adapter=LegalOrderPdfTransportAdapter(settings),
    )

    def fake_get(url, **kwargs):
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html>expired</html>",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("adapters.verticals.legal.order_pdf_adapter.httpx.get", fake_get)

    with pytest.raises(ValueError, match="Provider returned non-PDF content"):
        service._download_pdf("https://provider.example/expired")


def test_order_pdf_download_rejects_untrusted_provider_url_before_http(monkeypatch):
    settings = LegalVerticalSettings(environment="dev")
    service = LegalOrderPdfDownloadService(
        settings=settings,
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=FakeWorkflowRepository("action_id"),
        transport_adapter=LegalOrderPdfTransportAdapter(settings),
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("untrusted provider URL must not reach httpx")

    monkeypatch.setattr("adapters.verticals.legal.order_pdf_adapter.httpx.get", fail_if_called)

    with pytest.raises(ValueError, match="untrusted host"):
        service._download_pdf("http://169.254.169.254/latest/meta-data")


def test_order_pdf_download_validates_redirect_and_does_not_leak_provider_auth(
    monkeypatch,
):
    settings = LegalVerticalSettings(
        environment="dev",
        ecourts_india_base_url="https://provider.example",
        ecourts_india_api_token="secret-token",
    )
    service = LegalOrderPdfDownloadService(
        settings=settings,
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=FakeWorkflowRepository("action_id"),
        transport_adapter=LegalOrderPdfTransportAdapter(settings),
    )
    calls = []

    def fake_get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if len(calls) == 1:
            return httpx.Response(403, request=httpx.Request("GET", url))
        if len(calls) == 2:
            return httpx.Response(
                302,
                headers={"location": "https://orders.s3.amazonaws.com/order.pdf?X-Amz-Signature=sig"},
                request=httpx.Request("GET", url),
            )
        return httpx.Response(
            200,
            content=b"%PDF-1.4\nprovider pdf",
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("adapters.verticals.legal.order_pdf_adapter.httpx.get", fake_get)

    assert service._download_pdf("https://provider.example/order.pdf").startswith(b"%PDF")
    assert calls[1]["headers"]["Authorization"] == "Bearer secret-token"
    assert "Authorization" not in calls[2]["headers"]
    assert calls[2]["params"] == {}


def test_order_pdf_download_uses_order_markdown_endpoint_for_provider_filename(
    monkeypatch,
):
    settings = LegalVerticalSettings(
        environment="dev",
        ecourts_india_base_url="https://webapi.ecourtsindia.com",
        ecourts_india_api_token="token",
    )
    service = LegalOrderPdfDownloadService(
        settings=settings,
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=FakeWorkflowRepository("action_id"),
        transport_adapter=LegalOrderPdfTransportAdapter(settings),
    )
    pdf_bytes = b"%PDF-1.4\nreal provider pdf"
    calls = []

    def fake_get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return httpx.Response(
            200,
            json={"data": {"pdfBase64": b64encode(pdf_bytes).decode("ascii")}},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("adapters.verticals.legal.order_pdf_adapter.httpx.get", fake_get)

    content = service._download_order_pdf(
        {"filename": "order-1.pdf"},
        matter={"cnr_number": "APGU000054682016"},
    )

    assert content == pdf_bytes
    assert calls[0]["url"] == ("https://webapi.ecourtsindia.com/api/partner/case/APGU000054682016/order-md/order-1.pdf")
    assert calls[0]["headers"]["Authorization"] == "Bearer token"
    assert calls[0]["timeout"] == service.settings.order_pdf_conversion_timeout_seconds


def test_order_pdf_download_strips_cnr_prefix_before_order_markdown_endpoint(
    monkeypatch,
):
    settings = LegalVerticalSettings(
        environment="dev",
        ecourts_india_base_url="https://webapi.ecourtsindia.com",
        ecourts_india_api_token="token",
    )
    service = LegalOrderPdfDownloadService(
        settings=settings,
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=FakeWorkflowRepository("action_id"),
        transport_adapter=LegalOrderPdfTransportAdapter(settings),
    )
    pdf_bytes = b"%PDF-1.4\nreal provider pdf"
    calls = []

    def fake_get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return httpx.Response(
            200,
            json={"data": {"pdfBase64": b64encode(pdf_bytes).decode("ascii")}},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr("adapters.verticals.legal.order_pdf_adapter.httpx.get", fake_get)

    content = service._download_order_pdf(
        {"filename": "APGU000054682016-order-1.pdf"},
        matter={"cnr_number": "APGU000054682016"},
    )

    assert content == pdf_bytes
    assert calls[0]["url"] == ("https://webapi.ecourtsindia.com/api/partner/case/APGU000054682016/order-md/order-1.pdf")


def test_order_pdf_dispatch_reuses_existing_project_document_when_present(monkeypatch):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-new",
        snapshot_id="snapshot-new",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            }
        ],
    )
    matter_repository = FakeMatterRepository()
    matter_repository.matters["matter-new"] = {
        "matter_id": "matter-new",
        "business_id": "business-1",
        "title": "Alpha vs Beta",
        "cnr_number": "APGU000054682016",
        "linked_document_links": [],
        "linked_document_ids": [],
        "is_active": True,
    }
    document_service = FakeOrderDocumentService(
        [
            {
                "document_id": "doc-existing",
                "business_id": "business-1",
                "project_id": "proj-1",
                "filename": "2023-05-04_order-1.pdf",
                "mime_type": "application/pdf",
            }
        ]
    )
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(
            environment="dev",
            ecourts_india_base_url="https://webapi.ecourtsindia.com",
        ),
        document_service=document_service,
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=matter_repository,
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )

    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-new",
        project_id="proj-1",
        orders=[
            {
                "order_id": "order-1",
                "filename": "order-1.pdf",
                "order_date": "2023-05-04",
            }
        ],
    )

    assert document_service.uploads == []
    assert matter_repository.matters["matter-new"]["linked_document_ids"] == ["doc-existing"]
    assert action_repository.rows[0]["source_order_pdf_status"] == "downloaded"
    assert action_repository.rows[0]["source_order_document_id"] == "doc-existing"


def test_order_pdf_download_stores_source_metadata_for_future_project_dedup(
    monkeypatch,
):
    action_repository = FakeWorkflowRepository("action_id")
    matter_repository = FakeMatterRepository()
    matter_repository.matters["matter-1"] = {
        "matter_id": "matter-1",
        "business_id": "business-1",
        "title": "Alpha vs Beta",
        "cnr_number": "APGU000054682016",
        "case_number": "AS 335/2016",
        "court_name": "District Court",
        "linked_document_links": [],
        "linked_document_ids": [],
        "is_active": True,
    }
    document_service = FakeOrderDocumentService()
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(
            environment="dev",
            ecourts_india_base_url="https://webapi.ecourtsindia.com",
        ),
        document_service=document_service,
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=matter_repository,
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    monkeypatch.setattr(service, "_download_order_pdf", lambda order, matter: b"%PDF-1.4\norder")
    service._download_and_store_order_pdf(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        order={
            "order_id": "order-1",
            "filename": "order-1.pdf",
            "order_date": "2023-05-04",
        },
        order_id="order-1",
        user_id="user-1",
        attempted_at=datetime.now(timezone.utc),
    )

    metadata = document_service.uploads[0]["metadata"]
    assert metadata["source_provider"] == "ecourts_india"
    assert metadata["source_cnr_number"] == "APGU000054682016"
    assert metadata["source_order_id"] == "order-1"
    assert metadata["source_order_filename"] == "order-1.pdf"
    assert metadata["source_order_key"] == "ecourts_india:APGU000054682016:order-1.pdf"


def test_order_pdf_dispatch_dedupes_duplicate_provider_orders(monkeypatch):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            },
            {
                "action_type": "imported_order_review",
                "description": "Duplicate review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            },
        ],
    )
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(environment="dev", ecourts_india_base_url="https://provider.example"),
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    calls = []

    monkeypatch.setattr(service, "_download_and_store_order_pdf", lambda **kwargs: calls.append(kwargs))

    order = {
        "order_id": "order-1",
        "filename": "order-1.pdf",
        "order_date": "2023-05-04",
        "order_url": "https://provider.example/order-1.pdf",
    }
    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[order, dict(order)],
    )

    assert len(calls) == 1


def test_order_pdf_dispatch_dedupes_same_pdf_filename_with_different_provider_ids(
    monkeypatch,
):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review first provider shape",
                "source_order_id": "provider-id-a",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            },
            {
                "action_type": "imported_order_review",
                "description": "Review duplicate provider shape",
                "source_order_id": "provider-id-b",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            },
        ],
    )
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(environment="dev", ecourts_india_base_url="https://provider.example"),
        document_service=object(),
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=FakeMatterRepository(),
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    calls = []

    monkeypatch.setattr(service, "_download_and_store_order_pdf", lambda **kwargs: calls.append(kwargs))

    service.dispatch_order_pdf_downloads(
        business_id="business-1",
        matter_id="matter-1",
        project_id="proj-1",
        orders=[
            {
                "order_id": "provider-id-a",
                "filename": "order-1.pdf",
                "order_date": "2023-05-04",
                "order_url": "https://provider.example/order-1.pdf",
            },
            {
                "order_id": "provider-id-b",
                "filename": "APGU000054682016-order-1.pdf",
                "order_date": "2023-05-04",
                "order_url": "https://provider.example/order-1.pdf",
            },
        ],
    )

    assert len(calls) == 1


def test_order_pdf_concurrent_local_upload_rechecks_project_docs_before_duplicate_upload(
    monkeypatch,
):
    action_repository = FakeWorkflowRepository("action_id")
    action_repository.create_many(
        business_id="business-1",
        matter_id="matter-1",
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "imported_order_review",
                "description": "Review order",
                "source_order_id": "order-1",
                "source_order_pdf_status": "pending",
                "review_status": "unreviewed",
                "trust_state": "cannot_determine",
            }
        ],
    )
    matter_repository = FakeMatterRepository()
    matter_repository.matters["matter-1"] = {
        "matter_id": "matter-1",
        "business_id": "business-1",
        "title": "Alpha vs Beta",
        "cnr_number": "APGU000054682016",
        "linked_document_links": [],
        "linked_document_ids": [],
        "is_active": True,
    }

    class RacingOrderDocumentService(FakeOrderDocumentService):
        def __init__(self):
            super().__init__()
            self._barrier = threading.Barrier(2)
            self._list_calls = 0

        def list_project_documents(self, *, business_id: str, project_id: str):
            self._list_calls += 1
            if self._list_calls <= 2:
                try:
                    self._barrier.wait(timeout=0.2)
                except threading.BrokenBarrierError:
                    pass
            return super().list_project_documents(business_id=business_id, project_id=project_id)

    document_service = RacingOrderDocumentService()
    service = LegalOrderPdfDownloadService(
        settings=LegalVerticalSettings(
            environment="dev",
            ecourts_india_base_url="https://webapi.ecourtsindia.com",
        ),
        document_service=document_service,
        processing_trigger_service=FakeDocumentProcessingTrigger(),
        matter_repository=matter_repository,
        timeline_repository=FakeWorkflowRepository("event_id"),
        action_repository=action_repository,
        transport_adapter=FakeLegalOrderPdfTransport(),
    )
    monkeypatch.setattr(service, "_download_order_pdf", lambda order, matter: b"%PDF-1.4\norder")
    kwargs = {
        "business_id": "business-1",
        "matter_id": "matter-1",
        "project_id": "proj-1",
        "order": {
            "order_id": "order-1",
            "filename": "order-1.pdf",
            "order_date": "2023-05-04",
        },
        "order_id": "order-1",
        "user_id": "user-1",
        "attempted_at": datetime.now(timezone.utc),
    }
    threads = [
        threading.Thread(target=service._download_and_store_order_pdf, kwargs=kwargs),
        threading.Thread(target=service._download_and_store_order_pdf, kwargs=kwargs),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(document_service.uploads) == 1
    assert matter_repository.matters["matter-1"]["linked_document_ids"] == ["doc-order-1"]


@pytest.mark.asyncio
async def test_confirm_import_creates_matter_project_and_dispatches_order_pdf_download():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    snapshot["raw_payload"]["case"]["order_url"] = "https://provider.example/order-1.pdf"

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert confirmed.matter.linked_project_id == "proj-1"
    assert service.project_service.projects[0]["name"] == "Alpha vs Beta — DLHC010001232026"
    assert action_repository.rows[0]["source_order_pdf_status"] == "pending"
    dispatched_orders = service.order_pdf_service.dispatches[0]["orders"]
    assert dispatched_orders[0]["order_url"] == "https://provider.example/order-1.pdf"
    assert service.order_pdf_service.dispatches == [
        {
            "business_id": "business-1",
            "matter_id": confirmed.matter_id,
            "project_id": "proj-1",
            "orders": dispatched_orders,
        }
    ]

    replay = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    assert replay.matter_id == confirmed.matter_id
    assert replay.matter.linked_project_id == "proj-1"
    assert len(service.project_service.projects) == 1


@pytest.mark.asyncio
async def test_reimport_after_delete_creates_fresh_project():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    first_preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )
    first = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(first_preview.snapshot_id),
    )

    assert first.matter.linked_project_id == "proj-1"
    assert service.delete_matter("business-1", first.matter_id) is True
    assert service.project_service.projects == []

    second_preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )
    second = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(second_preview.snapshot_id),
    )

    assert second.matter_id != first.matter_id
    assert second.matter.linked_project_id == "proj-1"
    assert len(service.project_service.projects) == 1


@pytest.mark.asyncio
async def test_check_updates_dispatches_newly_available_existing_order_pdf():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    service.snapshot_repository.snapshots[preview.snapshot_id]["raw_payload"]["case"]["no_order_filename"] = True
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    assert action_repository.rows[0]["source_order_pdf_status"] == "unavailable"

    async def refresh_case(cnr_number: str, **kwargs):
        now = datetime.now(timezone.utc)
        return {
            "court_record_facts": _fake_court_record_facts(
                cnr_number=cnr_number,
                next_date="10/05/2026",
            ),
            "timeline_events": [],
            "orders": [
                LegalCourtOrderDraft(
                    provider=LegalProviderSource.ecourts_india,
                    order_id="order-1",
                    order_date="2026-04-01",
                    title="Order dated 01 Apr 2026",
                    filename="order-1.pdf",
                    order_url="https://provider.example/order-1.pdf",
                    source_ref="order-1",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "change_signals": [],
            "warnings": [],
            "snapshot": LegalCourtSnapshot(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-refresh-pdf-1",
                request_kind="case_refresh",
                request_hash="hash-refresh-pdf-1",
                normalized_payload={},
                raw_payload={
                    "case": {
                        "cnr": cnr_number,
                        "order_pdf": True,
                        "order_url": "https://provider.example/order-1.pdf",
                    }
                },
                warnings=[],
                created_at=now,
                stored=False,
            ),
        }

    service.court_data_provider.refresh_case = refresh_case

    refresh = await service.check_for_updates("business-1", confirmed.matter_id)

    assert refresh.status == "no_changes"
    assert refresh.created_obligation_count == 0
    assert refresh.created_change_signal_count == 0
    assert service.order_pdf_service.dispatches[-1]["orders"][0]["order_url"] == (
        "https://provider.example/order-1.pdf"
    )


@pytest.mark.asyncio
async def test_link_timeline_document_updates_event_and_matter_document_role():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )
    event_id = timeline_repository.rows[0]["event_id"]

    event = service.link_timeline_document(
        "business-1",
        confirmed.matter_id,
        event_id,
        LinkLegalTimelineDocumentRequest(document_id="doc-1", role="evidence"),
    )

    assert event["linked_document_id"] == "doc-1"
    matter = service.repository.find_by_id("business-1", confirmed.matter_id)
    assert matter["linked_document_links"] == [{"document_id": "doc-1", "role": "evidence"}]
    ledger = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=confirmed.matter_id,
    )
    assert [
        {
            "source_type": "uploaded_document",
            "source_id": "doc-1",
            "source_role": "evidence",
        }
    ] == [
        {
            "source_type": entry["source_type"],
            "source_id": entry["source_id"],
            "source_role": entry["source_role"],
        }
        for entry in ledger
        if entry["source_type"] == "uploaded_document"
    ]

    cleared_while_timeline_linked = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=[]),
    )
    assert cleared_while_timeline_linked["linked_document_links"] == [{"document_id": "doc-1", "role": "order"}]
    assert service.get_matter_document_scope("business-1", confirmed.matter_id) == ["doc-1"]

    service.unlink_timeline_document("business-1", confirmed.matter_id, event_id, "doc-1")
    cleared_after_timeline_unlink = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=[]),
    )
    assert cleared_after_timeline_unlink["linked_document_links"] == []
    assert service.get_matter_document_scope("business-1", confirmed.matter_id) == []
    assert [
        entry
        for entry in service.matter_source_ledger_repository.list_for_matter(
            business_id="business-1",
            matter_id=confirmed.matter_id,
        )
        if entry["source_type"] == "uploaded_document"
    ] == []


def test_noop_matter_source_updates_do_not_touch_ledger_timestamps():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Alpha v Beta", court_name="Delhi High Court", client_name="Alpha"),
    )
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1"]),
    )
    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Review the disposal order.", linked_document_ids=["doc-1"]),
    )
    first_entries = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )
    first_by_type = {entry["source_type"]: entry for entry in first_entries}

    service.update_matter(
        "business-1",
        matter["matter_id"],
        UpdateLegalMatterRequest(notes="Review the disposal order.   ", linked_document_ids=["doc-1"]),
    )
    second_entries = service.matter_source_ledger_repository.list_for_matter(
        business_id="business-1",
        matter_id=matter["matter_id"],
    )
    second_by_type = {entry["source_type"]: entry for entry in second_entries}

    assert second_by_type["lawyer_note"]["source_hash"] == first_by_type["lawyer_note"]["source_hash"]
    assert second_by_type["lawyer_note"]["updated_at"] == first_by_type["lawyer_note"]["updated_at"]
    assert second_by_type["uploaded_document"]["source_hash"] == first_by_type["uploaded_document"]["source_hash"]
    assert second_by_type["uploaded_document"]["updated_at"] == first_by_type["uploaded_document"]["updated_at"]


@pytest.mark.asyncio
async def test_import_preview_requests_provider_refresh_when_valid_cnr_is_missing():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = MissingCourtProvider()
    service.court_data_provider = provider

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="apgu000054682016"),
    )

    assert result.status == "refreshing"
    assert result.cnr_number == "APGU000054682016"
    assert result.retry_after_seconds == 10
    assert result.refresh_snapshot_id
    assert result.candidate is not None
    assert result.candidate.cnr_number == "APGU000054682016"
    assert provider.search_count == 1
    snapshot = snapshot_repository.snapshots[result.refresh_snapshot_id]
    assert snapshot["status"] == "refreshing"
    assert snapshot["request_kind"] == "import_refresh_request"
    assert snapshot["normalized_payload"]["cnr_number"] == "APGU000054682016"


@pytest.mark.asyncio
async def test_import_preview_uses_freshness_proven_detail_for_source_settled_preview():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = RefreshDetailCourtProvider()
    service.court_data_provider = provider

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert preview.status == "ready"
    assert provider.refresh_request_count == 1
    assert provider.refreshed is True
    assert provider.search_count == 0
    assert preview.court_record_facts.next_date == "10/05/2026"
    snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    assert snapshot["status"] == "previewed"
    assert snapshot["provider_transport"]["import_freshness"] == "source_settled"


@pytest.mark.asyncio
async def test_import_preview_does_not_reuse_old_source_settled_preview_as_fresh_import():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = RefreshDetailCourtProvider()
    service.court_data_provider = provider

    first = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    snapshot_repository.snapshots[first.snapshot_id]["created_at"] -= timedelta(seconds=601)
    second = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert first.status == "ready"
    assert second.status == "ready"
    assert second.snapshot_id != first.snapshot_id
    assert provider.refresh_request_count == 2


@pytest.mark.asyncio
async def test_import_preview_uses_refresh_detail_when_case_detail_is_missing():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = MissingThenRefreshDetailCourtProvider()
    service.court_data_provider = provider

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert preview.status == "ready"
    assert provider.refresh_request_count == 1
    assert provider.refreshed is True
    assert preview.court_record_facts.next_date == "10/05/2026"
    snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    assert snapshot["status"] == "previewed"
    assert snapshot["provider_transport"]["import_freshness"] == "source_settled"


def test_confirm_import_request_rejects_custom_matter_payload():
    with pytest.raises(ValidationError) as exc:
        ConfirmLegalMatterImportRequest(
            snapshot_id="snapshot-1",
            representation={
                "represented_side": "petitioner",
                "selected_party_refs": ["petitioner:0"],
                "selection_mode": "single",
            },
            matter={"title": "Caller supplied title"},
        )

    assert "matter" in str(exc.value)


@pytest.mark.asyncio
async def test_import_preview_returns_refreshing_without_stale_import_snapshot():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.court_data_provider = MissingThenPendingRefreshDetailCourtProvider()

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert result.status == "refreshing"
    assert result.refresh_snapshot_id
    snapshot = snapshot_repository.snapshots[result.refresh_snapshot_id]
    assert snapshot["status"] == "refreshing"
    assert snapshot["request_kind"] == "import_refresh_request"
    assert snapshot["normalized_payload"]["status"] == "refreshing"
    assert "matter" not in snapshot["normalized_payload"]


@pytest.mark.asyncio
async def test_import_refresh_stale_successful_detail_remains_unsaveable():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.court_data_provider = StaleSuccessfulRefreshDetailCourtProvider()

    refresh = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert refresh.status == "refreshing"
    assert refresh.refresh_snapshot_id
    snapshot_repository.snapshots[refresh.refresh_snapshot_id]["created_at"] -= timedelta(seconds=11)
    checked = await service.check_cnr_import_refresh("business-1", refresh.refresh_snapshot_id)

    assert checked.status == "refreshing"
    assert checked.refresh_snapshot_id == refresh.refresh_snapshot_id
    refresh_snapshot = snapshot_repository.snapshots[refresh.refresh_snapshot_id]
    assert refresh_snapshot["provider_transport"]["provider_freshness"]["decision"] == "still_refreshing"
    assert [
        snapshot
        for snapshot in snapshot_repository.snapshots.values()
        if snapshot["request_kind"] == "import_cnr_preview"
    ] == []


@pytest.mark.asyncio
async def test_import_preview_immediate_unproven_detail_remains_unsaveable():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = ImmediateUnprovenRefreshDetailCourtProvider()
    service.court_data_provider = provider

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert result.status == "observed_case_detail"
    assert result.refresh_snapshot_id
    assert provider.refresh_request_count == 1
    refresh_snapshot = snapshot_repository.snapshots[result.refresh_snapshot_id]
    assert refresh_snapshot["request_kind"] == "import_refresh_request"
    assert refresh_snapshot["status"] == "refreshing"
    assert refresh_snapshot["provider_transport"]["provider_freshness"]["decision"] == "still_refreshing"
    assert [
        snapshot
        for snapshot in snapshot_repository.snapshots.values()
        if snapshot["request_kind"] == "import_cnr_preview"
    ] == []


@pytest.mark.asyncio
async def test_import_preview_reuses_pending_refresh_for_same_cnr():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = MissingCourtProvider()
    service.court_data_provider = provider

    first = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )
    second = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )

    assert first.status == "refreshing"
    assert second.status == "refreshing"
    assert second.refresh_snapshot_id == first.refresh_snapshot_id
    assert provider.refresh_request_count == 1


@pytest.mark.asyncio
async def test_import_refresh_stable_first_observation_becomes_source_settled_preview():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = StableObservedRefreshDetailCourtProvider()
    service.court_data_provider = provider

    refresh = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert refresh.status == "observed_case_detail"
    refresh_snapshot = snapshot_repository.snapshots[refresh.refresh_snapshot_id]
    first_observed_at = datetime.now(timezone.utc) - timedelta(seconds=31)
    refresh_snapshot["created_at"] = first_observed_at
    provider_freshness = refresh_snapshot["provider_transport"]["provider_freshness"]
    provider_freshness["first_observed_at"] = first_observed_at.isoformat()
    provider_freshness["latest_observed_at"] = first_observed_at.isoformat()
    provider_freshness["observed_at"] = first_observed_at.isoformat()
    provider_freshness["observations"][0]["observed_at"] = first_observed_at.isoformat()

    preview = await service.check_cnr_import_refresh("business-1", refresh.refresh_snapshot_id)

    assert preview.status == "ready"
    assert preview.snapshot_id != refresh.refresh_snapshot_id
    preview_snapshot = snapshot_repository.snapshots[preview.snapshot_id]
    assert preview_snapshot["provider_transport"]["import_freshness"] == "source_settled"
    assert preview_snapshot["provider_transport"]["refresh_snapshot_id"] == refresh.refresh_snapshot_id


@pytest.mark.asyncio
async def test_import_refresh_retry_after_uses_latest_observation_time():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = StableObservedRefreshDetailCourtProvider()
    service.court_data_provider = provider

    refresh = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert refresh.status == "observed_case_detail"
    assert refresh.refresh_snapshot_id
    checked = await service.check_cnr_import_refresh("business-1", refresh.refresh_snapshot_id)

    assert checked.status == "observed_case_detail"
    assert checked.refresh_snapshot_id == refresh.refresh_snapshot_id
    assert provider.refresh_detail_fetch_count == 0


@pytest.mark.asyncio
async def test_import_refresh_rate_limit_keeps_same_refresh_pending():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.court_data_provider = PendingRefreshRateLimitedCourtProvider()

    refresh = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    assert refresh.status == "refreshing"
    snapshot_repository.snapshots[refresh.refresh_snapshot_id]["created_at"] -= timedelta(seconds=11)
    checked = await service.check_cnr_import_refresh("business-1", refresh.refresh_snapshot_id)

    assert checked.status == "refreshing"
    assert checked.refresh_snapshot_id == refresh.refresh_snapshot_id
    assert checked.retry_after_seconds == 17
    assert [
        snapshot
        for snapshot in snapshot_repository.snapshots.values()
        if snapshot["request_kind"] == "import_cnr_preview"
    ] == []


@pytest.mark.asyncio
async def test_confirm_rejects_refresh_request_snapshot_without_case_detail():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.court_data_provider = MissingThenPendingRefreshDetailCourtProvider()

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    with pytest.raises(LegalProviderError) as exc:
        service.confirm_import_from_snapshot(
            "business-1",
            _confirm_request(result.refresh_snapshot_id),
        )

    assert exc.value.code == "LEGAL_IMPORT_SNAPSHOT_NOT_READY"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_transport",
    [
        {},
        {"import_freshness": None},
        {"import_freshness": "unexpected_freshness"},
        None,
    ],
)
async def test_confirm_rejects_missing_or_unknown_import_freshness(provider_transport):
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    retained_result = await service.court_data_provider.fetch_case_by_cnr(
        "DLHC010001232026",
        request_id="unknown-freshness-import-test",
        include_raw=True,
    )
    normalized_payload = {
        "court_record_facts": retained_result["court_record_facts"].model_dump(mode="json"),
    }
    if provider_transport is not None:
        snapshot_provider_transport = provider_transport
    else:
        snapshot_provider_transport = None
    snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-unknown-freshness-1",
        request_hash="hash-unknown-freshness-1",
        raw_payload={"case": {"cnr": "DLHC010001232026"}},
        normalized_payload=normalized_payload,
        provider_transport=snapshot_provider_transport,
        warnings=[],
    )

    with pytest.raises(LegalProviderError) as exc:
        service.confirm_import_from_snapshot(
            "business-1",
            _confirm_request(snapshot["snapshot_id"]),
        )

    assert exc.value.code == "LEGAL_IMPORT_REFRESH_REQUIRED"


@pytest.mark.asyncio
async def test_import_preview_poll_returns_pending_without_retriggering_refresh():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = MissingCourtProvider()
    service.court_data_provider = provider

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )

    assert result.status == "refreshing"
    assert result.cnr_number == "APGU000054682016"
    assert provider.refresh_request_count == 1
    assert result.refresh_snapshot_id
    snapshot_repository.snapshots[result.refresh_snapshot_id]["created_at"] -= timedelta(seconds=11)

    checked = await service.check_cnr_import_refresh("business-1", result.refresh_snapshot_id)

    assert checked.status == "refreshing"
    assert provider.refresh_request_count == 1


@pytest.mark.asyncio
async def test_import_preview_check_does_not_use_retained_case_detail_after_refresh_pending():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = RetainedCaseDetailButRefreshPendingProvider()
    service.court_data_provider = provider

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    assert result.status == "refreshing"
    assert result.refresh_snapshot_id
    snapshot_repository.snapshots[result.refresh_snapshot_id]["created_at"] -= timedelta(seconds=11)

    checked = await service.check_cnr_import_refresh("business-1", result.refresh_snapshot_id)

    assert checked.status == "refreshing"
    assert checked.refresh_snapshot_id == result.refresh_snapshot_id
    assert provider.refresh_request_count == 1
    assert all(
        snapshot["request_kind"] != "import_cnr_preview"
        for snapshot in snapshot_repository.snapshots.values()
    )


@pytest.mark.asyncio
async def test_import_preview_check_returns_not_found_after_refresh_window():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    provider = MissingCourtProvider()
    service.court_data_provider = provider

    result = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="APGU000054682016"),
    )
    assert result.status == "refreshing"
    assert result.refresh_snapshot_id
    snapshot_repository.snapshots[result.refresh_snapshot_id]["created_at"] -= timedelta(seconds=601)

    checked = await service.check_cnr_import_refresh("business-1", result.refresh_snapshot_id)

    assert checked.status == "not_found_after_refresh"
    assert checked.refresh_snapshot_id == result.refresh_snapshot_id
    assert provider.refresh_request_count == 1


@pytest.mark.asyncio
async def test_confirm_rejects_non_source_settled_preview():
    (
        service,
        snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    stale_result = await service.court_data_provider.fetch_case_by_cnr(
        "DLHC010001232026",
        request_id="stale-import-test",
        include_raw=True,
    )
    stale_snapshot = snapshot_repository.create_snapshot(
        business_id="business-1",
        provider=LegalProviderSource.ecourts_india.value,
        request_kind="import_cnr_preview",
        provider_request_id="provider-stale-1",
        request_hash="hash-stale-1",
        raw_payload={"case": {"cnr": "DLHC010001232026"}},
        normalized_payload={
            "court_record_facts": stale_result["court_record_facts"].model_dump(mode="json"),
        },
        provider_transport={"import_freshness": "retained_case_detail"},
        warnings=[],
    )

    with pytest.raises(LegalProviderError) as exc:
        service.confirm_import_from_snapshot(
            "business-1",
            _confirm_request(stale_snapshot["snapshot_id"])
        )

    assert exc.value.code == "LEGAL_IMPORT_REFRESH_REQUIRED"


@pytest.mark.asyncio
async def test_pre_ce_provenance_defaults_and_review_lifecycle():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )
    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        _confirm_request(preview.snapshot_id),
    )

    provider_event = timeline_repository.rows[0]
    provider_obligation = action_repository.rows[0]
    assert provider_event["provenance"]["source_type"] == "provider_import"
    assert provider_event["provenance"]["source_snapshot_id"] == preview.snapshot_id
    assert provider_event["review_state"] == ReviewState.CONFIRMED.value
    assert provider_obligation["provenance"]["source_type"] == "provider_import"
    assert provider_obligation["review_state"] == ReviewState.CONFIRMED.value

    user_obligation = action_repository.create_many(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        snapshot_id=None,
        actions=[
            {
                "action_type": "manual_note",
                "description": "Call client before hearing",
                "priority": "normal",
                "status": "needs_review",
                "source_ref": "manual:client-call",
                "review_status": "unreviewed",
                "trust_state": "user_verified",
            }
        ],
    )[0]
    assert user_obligation["provenance"]["source_type"] == "user_manual"
    assert user_obligation["review_state"] == ReviewState.CONFIRMED.value

    ai_obligation = action_repository.create_many(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        snapshot_id=None,
        actions=[
            {
                "action_type": "ai_direction",
                "description": "AI candidate obligation",
                "priority": "normal",
                "status": "needs_review",
                "source_ref": "doc-1:p3",
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
                "provenance": {
                    "source_type": "ai_extracted",
                    "confidence": "medium",
                    "source_snapshot_id": None,
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["doc-1:p3"],
                    "extraction_run_id": "run-ai-1",
                    "tool_slug": "legal_matter_obligation_extraction",
                    "source_model": "test-model",
                    "prompt_version": "legal_matter_obligation_extraction_v1",
                    "extracted_at": datetime.now(timezone.utc).isoformat(),
                    "metadata": {},
                },
            }
        ],
    )[0]
    assert ai_obligation["review_state"] == ReviewState.AI_SUGGESTED.value

    edited = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        ai_obligation["action_id"],
        ReviewLegalObligationRequest(
            review_status="edited",
            description="Lawyer verified edited obligation",
        ),
        reviewed_by="user-1",
    )
    assert edited["review_state"] == ReviewState.USER_MODIFIED.value
    assert edited["provenance"]["metadata"]["original_description"] == "AI candidate obligation"

    dismissed = action_repository.create_many(
        business_id="business-1",
        matter_id=confirmed.matter_id,
        snapshot_id=None,
        actions=[
            {
                "action_type": "ai_direction",
                "description": "Dismiss this AI suggestion",
                "priority": "normal",
                "status": "needs_review",
                "source_ref": "doc-1:p4",
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
                "provenance": {
                    "source_type": "ai_extracted",
                    "confidence": "medium",
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["doc-1:p4"],
                    "extraction_run_id": "run-ai-2",
                    "tool_slug": "obligation_extraction",
                    "metadata": {},
                },
            }
        ],
    )[0]
    reviewed = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        dismissed["action_id"],
        ReviewLegalObligationRequest(review_status="dismissed"),
        reviewed_by="user-1",
    )
    assert reviewed["review_state"] == ReviewState.DISMISSED.value
    active_obligations = service.list_obligations("business-1", confirmed.matter_id)
    audit_obligations = service.list_obligations(
        "business-1",
        confirmed.matter_id,
        include_dismissed=True,
    )
    assert dismissed["action_id"] not in {item["action_id"] for item in active_obligations}
    assert dismissed["action_id"] in {item["action_id"] for item in audit_obligations}


def test_legal_ai_extraction_validator_accepts_downgrades_and_rejects_candidates():
    validator = LegalAIExtractionValidator()

    accepted = validator.validate_obligation(
        {
            "description": "File reply by 2026-06-15",
            "due_date": "2026-06-15",
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p3"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert accepted.outcome == ValidationOutcome.ACCEPTED
    assert accepted.confidence == "high"

    rejected_doc = validator.validate_obligation(
        {
            "description": "File reply",
            "due_date": "2026-06-15",
            "source_document_ids": ["doc-9"],
            "source_refs": ["doc-9:p1"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert rejected_doc.outcome == ValidationOutcome.REJECTED
    assert "not linked" in rejected_doc.reason

    rejected_date = validator.validate_obligation(
        {
            "description": "File reply",
            "due_date": "15th of next monsoon",
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p4"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert rejected_date.outcome == ValidationOutcome.REJECTED
    assert "parseable" in rejected_date.reason

    downgraded_date = validator.validate_obligation(
        {
            "description": "Possibly file reply",
            "due_date": "uncertain in June",
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p4"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert downgraded_date.outcome == ValidationOutcome.DOWNGRADED
    assert downgraded_date.confidence == "cannot_determine"

    rejected_disposition = validator.validate_obligation(
        {
            "description": "Appeal is dismissed for default without costs.",
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p5"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert rejected_disposition.outcome == ValidationOutcome.REJECTED
    assert "disposition fact" in rejected_disposition.reason

    downgraded_mixed_disposition = validator.validate_obligation(
        {
            "description": "Appeal dismissed for default and respondent is directed to pay costs within 7 days.",
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p6"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert downgraded_mixed_disposition.outcome == ValidationOutcome.DOWNGRADED
    assert "disposition fact" in downgraded_mixed_disposition.reason

    rejected_non_obligation = validator.validate_obligation(
        {
            "description": "Appeal dismissed for default without costs.",
            "is_obligation": False,
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p7"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert rejected_non_obligation.outcome == ValidationOutcome.REJECTED
    assert "non-obligation" in rejected_non_obligation.reason

    downgraded_already_addressed = validator.validate_obligation(
        {
            "description": "Respondent shall file reply within two weeks.",
            "likely_already_addressed": True,
            "source_document_ids": ["doc-1"],
            "source_refs": ["doc-1:p8"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert downgraded_already_addressed.outcome == ValidationOutcome.DOWNGRADED
    assert "already be addressed" in downgraded_already_addressed.reason

    downgraded_source = validator.validate_packet_section(
        {
            "title": "Facts",
            "content": "Court may have directed a reply.",
            "source_document_ids": ["doc-1"],
        },
        matter_linked_doc_ids=["doc-1"],
    )
    assert downgraded_source.outcome == ValidationOutcome.DOWNGRADED

    empty = validator.validate_timeline_event(
        {"event_date": "2026-06-15", "source_refs": ["doc-1:p1"]},
        matter_linked_doc_ids=["doc-1"],
    )
    assert empty.outcome == ValidationOutcome.REJECTED
    assert "empty" in empty.reason


def test_matter_document_scope_and_token_budget_are_plan_aware():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter_a = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Matter A",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1", "doc-2"],
        ),
    )
    matter_b = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Matter B",
            court_name="District Court",
            client_name="Beta",
            linked_document_ids=["doc-2"],
        ),
    )

    assert service.get_matter_document_scope("business-1", matter_a["matter_id"]) == [
        "doc-1",
        "doc-2",
    ]
    assert service.get_matter_document_scope("business-1", matter_b["matter_id"]) == ["doc-2"]
    assert "doc-1" not in service.get_matter_document_scope("business-1", matter_b["matter_id"])

    assert service.derive_token_budget(PlanCode.FREE, "readiness_augmentation") == 4000
    assert service.derive_token_budget(PlanCode.PROFESSIONAL, "readiness_augmentation") == 16000
    assert service.derive_token_budget(PlanCode.ENTERPRISE, "obligation_extraction") == -1
    assert service.derive_token_budget("unknown", "new_ai_action") == 4000


def test_readiness_packet_degrades_to_deterministic_when_ce_unavailable():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
        ),
    )

    deterministic = service.prepare_readiness_packet_with_ai(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
        ce_available=True,
    )
    assert deterministic["degradation_level"] == "none"
    assert deterministic["ai_sections_included"] is False

    degraded = service.prepare_readiness_packet_with_ai(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
        ce_available=False,
    )
    assert degraded["degradation_level"] == "full"
    assert degraded["degraded_sections"] == ["ai_enhancement"]
    assert degraded["degraded_reason"] == "AI enhancement unavailable"
    assert "AI enhancement unavailable" not in degraded["warnings"]
    assert "Preparation detail is limited. The court-record checklist is still available." in degraded["warnings"]
    assert degraded["model_metadata"]["ce_invoked"] is False
    assert degraded["model_metadata"]["mcp_invoked"] is False


def test_request_matter_obligation_review_queues_source_packet_without_order_pdf_gate():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    transport = FakeObligationReviewTransport()
    service.obligation_review_transport = transport
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )

    result = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    assert result.status == "queued"
    assert result.can_review_sources is False
    assert len(transport.messages) == 1
    message = transport.messages[0]["message"]
    assert message["action"] == "generate_legal_obligation_review"
    assert message["business_id"] == "business-1"
    assert message["matter_id"] == matter["matter_id"]
    assert len(transport.messages[0]["message_group_id"]) <= 128
    assert transport.messages[0]["message_group_id"].startswith("legal-obligation-review:")
    assert len(transport.messages[0]["deduplication_id"]) <= 128
    assert transport.messages[0]["deduplication_id"].startswith("legal-obligation-review:")
    assert transport.messages[0]["deduplication_id"] != message["idempotency_key"]
    stored_run = service.extraction_run_repository.find_by_id(business_id="business-1", run_id=result.run_id)
    assert stored_run["requested_by"] == "user-1"
    assert stored_run["plan_code"] == PlanCode.PROFESSIONAL.value
    assert stored_run["token_budget"] == 8000
    assert stored_run["source_packet_hash"]


def test_order_source_tracking_rows_do_not_leak_into_obligation_workflows():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(title="Manual matter", court_name="District Court", client_name="Alpha"),
    )
    tracking = action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id="snapshot-1",
        actions=[
            {
                "action_type": "order_source_tracking",
                "description": "Track imported court order source",
                "status": "source_tracking",
                "review_status": "source_tracking",
                "source_order_id": "order-1",
                "is_obligation": False,
            }
        ],
    )[0]

    assert service.list_obligations("business-1", matter["matter_id"]) == []
    assert action_repository.list_by_matters(business_id="business-1", matter_ids=[matter["matter_id"]]) == []
    with pytest.raises(LegalProviderError):
        service.review_obligation(
            "business-1",
            matter["matter_id"],
            tracking["action_id"],
            ReviewLegalObligationRequest(decision="accept"),
            reviewed_by="user-1",
        )
    with pytest.raises(LegalProviderError):
        service.link_obligation_proof_documents(
            "business-1",
            matter["matter_id"],
            tracking["action_id"],
            LinkLegalObligationProofDocumentsRequest(proof_document_ids=["doc-1"]),
            reviewed_by="user-1",
        )


def test_obligation_review_queue_send_failure_marks_run_failed_without_raising():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FailingObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )

    result = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    assert result.status == "failed"
    assert result.degraded_reason == "Source review could not be queued. Try again in a few minutes."


def test_obligation_review_worker_does_not_reprocess_already_started_run():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    adapter = FakeContextEngineAdapter()
    service.context_engine_adapter = adapter
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    run = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )
    service.extraction_run_repository.mark_started(business_id="business-1", run_id=run.run_id)

    replay = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": run.source_packet_hash,
        }
    )

    assert replay["status"] == "started"
    assert adapter.calls == []


def test_obligation_review_message_matter_mismatch_fails_before_ce():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    adapter = FakeContextEngineAdapter()
    service.context_engine_adapter = adapter
    first_matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="First matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    second_matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Second matter",
            court_name="District Court",
            client_name="Beta",
            notes="Court directed petitioner to file affidavit within one week.",
        ),
    )
    run = service.request_obligation_review_run(
        "business-1",
        first_matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )
    stored_run = service.extraction_run_repository.find_by_id(business_id="business-1", run_id=run.run_id)

    failed = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": second_matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": run.source_packet_hash,
            "idempotency_key": stored_run["idempotency_key"],
        }
    )

    assert failed["status"] == "failed"
    assert failed["degraded_reason"] == "The review job no longer matches this matter. Start a fresh source review."
    assert adapter.calls == []


def test_obligation_review_ce_unavailable_uses_product_safe_failure_reason():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    service.context_engine_adapter = UnavailableContextEngineAdapter()
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    run = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    failed = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": run.source_packet_hash,
        }
    )

    assert failed["status"] == "failed"
    assert failed["degraded_reason"] == "Source review service is unavailable. Try again in a few minutes."
    assert action_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"]) == []


def test_obligation_review_late_bad_packet_message_does_not_corrupt_completed_run():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    adapter = FakeContextEngineAdapter()
    service.context_engine_adapter = adapter
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    run = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )
    completed = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": run.source_packet_hash,
        }
    )
    assert completed["status"] == "completed"

    replay = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": "wrong-packet-hash",
        }
    )

    assert replay["status"] == "completed"
    assert service.extraction_run_repository.find_by_id(business_id="business-1", run_id=run.run_id)[
        "status"
    ] == "completed"


def test_process_matter_obligation_review_accepts_non_document_matter_notes_source():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    note_source_id = f"matter:{matter['matter_id']}:notes"
    service.context_engine_adapter = FakeContextEngineAdapter(
        response={
            "status": "completed",
            "degradation_level": "none",
            "model_name": "unit-test-model",
            "tokens_used": 321,
            "candidates": [
                {
                    "description": "Respondent shall file reply within two weeks.",
                    "lawyer_action": "File reply within two weeks",
                    "obligation_kind": "filing",
                    "responsible_party": "Respondent",
                    "relevance": "our_side",
                    "priority": "normal",
                    "source_refs": [
                        {
                            "type": "lawyer_note",
                            "source_id": note_source_id,
                            "label": "Matter notes",
                        }
                    ],
                    "source_document_ids": [],
                    "confidence": 0.82,
                    "reasoning_summary": "Matter notes record a concrete filing direction.",
                    "is_obligation": True,
                }
            ],
        }
    )
    run = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    completed = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
        }
    )

    assert completed["status"] == "completed"
    assert completed["candidates_created"] == 1
    created = action_repository.rows[-1]
    assert created["source_document_ids"] == []
    assert created["source_refs"] == [
        {
            "type": "lawyer_note",
            "source_id": note_source_id,
            "label": "Matter notes",
            "url": f"/matters/{matter['matter_id']}#notes",
        }
    ]
    assert created["source_labels"] == [
        {
            "label": "Matter notes",
            "type": "lawyer_note",
            "source_id": note_source_id,
            "locator": None,
            "url": f"/matters/{matter['matter_id']}#notes",
        }
    ]
    assert created["provenance"]["source_refs"] == [f"lawyer_note:{note_source_id}"]
    assert created["provenance"]["tool_slug"] == "legal_matter_obligation_extraction"
    ce_payload = service.context_engine_adapter.calls[-1]["payload"]
    assert ce_payload["active_tools"] == ["legal_matter_obligation_extraction"]
    assert ce_payload["tier"] == "pro"
    assert ce_payload["token_budget"] == 8000
    packet = ce_payload["metadata"]["matter_obligation_packet"]
    assert packet["rules"]["brief_is_evidence"] is False
    assert any(ref["source_id"] == note_source_id for ref in packet["allowed_source_refs"])


def test_obligation_review_fails_closed_when_sources_change_after_ce_call():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )

    def mutate_sources(_payload):
        service.repository.update(
            "business-1",
            matter["matter_id"],
            {"notes": "Court later varied the direction and no reply is due yet."},
        )

    service.context_engine_adapter = CallbackContextEngineAdapter(callback=mutate_sources)
    run = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    completed = service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": run.run_id,
            "source_packet_hash": run.source_packet_hash,
        }
    )

    assert completed["status"] == "failed"
    assert "while obligation review was running" in completed["degraded_reason"]
    assert action_repository.list_by_matter(business_id="business-1", matter_id=matter["matter_id"]) == []


def test_obligation_review_rerun_supersedes_prior_unreviewed_ai_suggestions():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()
    service.obligation_review_transport = FakeObligationReviewTransport()
    service.settings.obligation_review_queue_url = "https://sqs.example/legal-obligation-review"
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            notes="Court directed respondent to file reply within two weeks.",
        ),
    )
    service.context_engine_adapter = FakeContextEngineAdapter()
    first = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(force_rerun=True),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )
    service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": first.run_id,
            "source_packet_hash": first.source_packet_hash,
        }
    )
    stale = action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id=None,
        actions=[
            {
                "action_type": "court_direction",
                "description": "Old unmatched AI suggestion",
                "status": "needs_review",
                "review_status": "unreviewed",
                "review_state": ReviewState.AI_SUGGESTED.value,
                "trust_state": "ai_extracted_needs_review",
                "provenance": {
                    "source_type": "ai_extracted",
                    "extraction_run_id": first.run_id,
                    "metadata": {},
                },
            }
        ],
    )[0]

    second = service.request_obligation_review_run(
        "business-1",
        matter["matter_id"],
        RequestLegalObligationReviewRunRequest(force_rerun=True),
        requested_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )
    assert second.run_id != first.run_id
    assert service.extraction_run_repository.find_by_id(business_id="business-1", run_id=second.run_id)[
        "supersedes_run_id"
    ] == first.run_id
    service.process_legal_obligation_review_message(
        {
            "action": "generate_legal_obligation_review",
            "business_id": "business-1",
            "matter_id": matter["matter_id"],
            "run_id": second.run_id,
            "source_packet_hash": second.source_packet_hash,
        }
    )

    stale_row = next(row for row in action_repository.rows if row["action_id"] == stale["action_id"])
    assert stale_row["is_active"] is False
    assert service.extraction_run_repository.find_by_id(business_id="business-1", run_id=first.run_id)[
        "status"
    ] == "superseded"


def test_ai_extraction_run_idempotency_supersedes_only_unreviewed_ai_candidates():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.extraction_run_repository = FakeExtractionRunRepository()

    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Manual matter",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1"],
        ),
    )
    matter_id = matter["matter_id"]

    run_1 = service.create_ai_extraction_run(
        business_id="business-1",
        matter_id=matter_id,
        tool_slug="obligation_extraction",
        document_ids=["doc-1"],
        idempotency_key=f"extract:{matter_id}:doc-1:v1",
        token_budget=4000,
    )
    replay = service.create_ai_extraction_run(
        business_id="business-1",
        matter_id=matter_id,
        tool_slug="obligation_extraction",
        document_ids=["doc-1"],
        idempotency_key=f"extract:{matter_id}:doc-1:v1",
        token_budget=4000,
    )
    assert replay["run_id"] == run_1["run_id"]
    assert len(service.extraction_run_repository.runs) == 1

    ai_candidate = action_repository.create_many(
        business_id="business-1",
        matter_id=matter_id,
        snapshot_id=None,
        actions=[
            {
                "action_type": "ai_direction",
                "description": "Replace this unreviewed AI suggestion",
                "priority": "normal",
                "status": "needs_review",
                "source_ref": "doc-1:p1",
                "review_status": "unreviewed",
                "trust_state": "ai_extracted_needs_review",
                "provenance": {
                    "source_type": "ai_extracted",
                    "confidence": "medium",
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["doc-1:p1"],
                    "extraction_run_id": run_1["run_id"],
                    "tool_slug": "obligation_extraction",
                    "metadata": {},
                },
            }
        ],
    )[0]
    confirmed_candidate = action_repository.create_many(
        business_id="business-1",
        matter_id=matter_id,
        snapshot_id=None,
        actions=[
            {
                "action_type": "ai_direction",
                "description": "Confirmed AI suggestion must survive re-extraction",
                "priority": "normal",
                "status": "accepted",
                "source_ref": "doc-1:p2",
                "review_status": "verified",
                "review_state": ReviewState.CONFIRMED.value,
                "trust_state": "user_verified",
                "provenance": {
                    "source_type": "ai_extracted",
                    "confidence": "high",
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["doc-1:p2"],
                    "extraction_run_id": run_1["run_id"],
                    "tool_slug": "obligation_extraction",
                    "metadata": {},
                },
            }
        ],
    )[0]

    run_2 = service.create_ai_extraction_run(
        business_id="business-1",
        matter_id=matter_id,
        tool_slug="obligation_extraction",
        document_ids=["doc-1"],
        idempotency_key=f"extract:{matter_id}:doc-1:v2",
        token_budget=4000,
    )

    assert run_2["supersedes_run_id"] == run_1["run_id"]
    assert service.extraction_run_repository.runs[0]["status"] == "pending"
    service._mark_prior_extraction_replaced(
        business_id="business-1",
        matter_id=matter_id,
        superseded_run_id=run_2["supersedes_run_id"],
    )
    assert service.extraction_run_repository.runs[0]["status"] == "superseded"
    superseded_candidate = next(row for row in action_repository.rows if row["action_id"] == ai_candidate["action_id"])
    confirmed_row = next(row for row in action_repository.rows if row["action_id"] == confirmed_candidate["action_id"])
    assert superseded_candidate["is_active"] is False
    assert confirmed_row["is_active"] is True

    service.complete_ai_extraction_run(
        business_id="business-1",
        run_id=run_2["run_id"],
        status="completed",
        actual_tokens=1200,
        cost_units=3,
        candidates_produced=2,
        candidates_accepted=1,
        candidates_dismissed=1,
        duration_ms=42,
    )
    assert service.extraction_run_repository.runs[-1]["status"] == "completed"

    with pytest.raises(Exception) as error:
        service.create_ai_extraction_run(
            business_id="business-1",
            matter_id=matter_id,
            tool_slug="obligation_extraction",
            document_ids=["doc-2"],
            idempotency_key=f"extract:{matter_id}:doc-2:v1",
            token_budget=4000,
        )
    assert "AI extraction can only use documents linked to this matter" in str(error.value)


def test_matter_readiness_context_enforces_hard_caps():
    context = MatterReadinessContext.model_validate(
        {
            "matter": {"title": "Cap test"},
            "document_ids": [f"doc-{index}" for index in range(60)],
            "timeline_highlights": [{"description": "x" * 500, "title": f"Event {index}"} for index in range(8)],
            "hearing_notes": [{"hearing_note": "y" * 500} for _ in range(5)],
            "verified_obligations": [{"description": "z" * 500} for _ in range(20)],
            "missing_or_untrusted_inputs": [{"message": "missing"} for _ in range(20)],
            "linked_documents": [{"document_id": f"doc-{index}", "title": "d" * 500} for index in range(60)],
            "change_signals": [{"change_id": f"change-{index}", "description": "c" * 500} for index in range(20)],
            "staleness_warnings": ["w" * 500 for _ in range(20)],
        }
    )

    assert len(context.document_ids) == READINESS_LINKED_DOCUMENT_LIMIT
    assert len(context.timeline_highlights) == 5
    assert len(context.timeline_highlights[0]["description"]) == 300
    assert len(context.hearing_notes) == 3
    assert len(context.hearing_notes[0]["hearing_note"]) == 300
    assert len(context.verified_obligations) == 15
    assert len(context.verified_obligations[0]["description"]) == 120
    assert len(context.missing_or_untrusted_inputs) == 10
    assert len(context.linked_documents) == READINESS_LINKED_DOCUMENT_LIMIT
    assert len(context.linked_documents[0]["title"]) == 300
    assert len(context.change_signals) == READINESS_CHANGE_SIGNAL_LIMIT
    assert len(context.change_signals[0]["description"]) == 300
    assert len(context.staleness_warnings) == READINESS_MISSING_INPUT_LIMIT
    assert len(context.staleness_warnings[0]) == 300


@pytest.mark.parametrize(
    ("field", "limit", "items"),
    [
        (
            "timeline_highlights",
            READINESS_TIMELINE_HIGHLIGHT_LIMIT,
            [{"description": str(index)} for index in range(20)],
        ),
        (
            "hearing_notes",
            READINESS_HEARING_NOTE_LIMIT,
            [{"hearing_note": str(index)} for index in range(20)],
        ),
        (
            "verified_obligations",
            READINESS_VERIFIED_OBLIGATION_LIMIT,
            [{"description": str(index)} for index in range(20)],
        ),
        (
            "missing_or_untrusted_inputs",
            READINESS_MISSING_INPUT_LIMIT,
            [{"message": str(index)} for index in range(20)],
        ),
        (
            "linked_documents",
            READINESS_LINKED_DOCUMENT_LIMIT,
            [{"document_id": f"doc-{index}"} for index in range(60)],
        ),
        (
            "change_signals",
            READINESS_CHANGE_SIGNAL_LIMIT,
            [{"change_id": f"change-{index}"} for index in range(20)],
        ),
        (
            "staleness_warnings",
            READINESS_MISSING_INPUT_LIMIT,
            [str(index) for index in range(20)],
        ),
        (
            "document_ids",
            READINESS_LINKED_DOCUMENT_LIMIT,
            [f"doc-{index}" for index in range(60)],
        ),
    ],
)
def test_matter_readiness_context_caps_each_list_field(field, limit, items):
    context = MatterReadinessContext.model_validate({field: items})

    assert len(getattr(context, field)) == limit


def test_readiness_packet_surfaces_coverage_line_and_unanalyzed_sources():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.document_repository.documents["doc-1"]["status"] = "processing"
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Coverage matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1"],
        ),
    )
    service.link_documents(
        "business-1",
        matter["matter_id"],
        LinkLegalMatterDocumentsRequest(linked_documents=[{"document_id": "doc-1", "role": "order"}]),
    )
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id=None,
        events=[
            {
                "event_type": "hearing",
                "event_date": "2026-05-20",
                "title": "For hearing",
                "description": "Listed for hearing.",
                "source_type": "provider_import",
                "source_ref": "timeline:2026-05-20",
                "trust_state": "provider_verified",
                "review_status": "unreviewed",
            }
        ],
    )

    packet = service.prepare_readiness_packet(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
    )

    assert packet["coverage_summary"] == "Based on 0 orders analyzed out of 1 hearing. 0 orders have no PDF."
    assert "Latest hearing has no order or note. Readiness may be incomplete." in packet["warnings"]
    section = next(section for section in packet["sections"] if section["section_key"] == "unanalyzed_sources")
    assert section["trust_state"] == "cannot_determine"
    assert {item["kind"] for item in section["items"]} == {
        "order_pdf_not_analyzed",
        "latest_hearing_missing_source",
    }


def test_timeline_highlights_balance_human_context_and_recent_critical_events():
    service, *_ = build_service()
    timeline = [
        {
            "event_id": f"critical-{index}",
            "event_date": f"2018-01-{index + 1:02d}",
            "title": f"Old critical {index}",
            "description": "Old critical context",
            "importance": "critical",
            "source_ref": f"critical:{index}",
        }
        for index in range(6)
    ]
    timeline.append(
        {
            "event_id": "important-note",
            "event_date": "2026-05-12",
            "title": "Fresh lawyer note",
            "description": "Recent important note",
            "importance": "important",
            "hearing_note": "Judge directed counsel to file proof before next date.",
            "source_ref": "important:note",
        }
    )

    highlights = service.readiness_service._timeline_highlights_for_context(timeline)

    assert len(highlights) == READINESS_TIMELINE_HIGHLIGHT_LIMIT
    assert highlights[0]["event_id"] == "important-note"
    assert sum(1 for item in highlights if item["importance"] == "critical") == 4
    assert all(item["event_id"] != "critical-0" for item in highlights)


def test_readiness_augmentation_progressively_merges_sourced_ai_sections():
    (
        service,
        _snapshot_repository,
        timeline_repository,
        action_repository,
        _change_signal_repository,
        readiness_repository,
    ) = build_service()
    service.context_engine_adapter = FakeContextEngineAdapter(
        {
            "status": "completed",
            "degradation_level": "none",
            "coverage_estimate": 0.9,
            "model_name": "unit-test-readiness-model",
            "tokens_used": 456,
            "sections": [
                {
                    "section_key": "last_order_summary",
                    "title": "Last order summary",
                    "content": "The last order directed respondent to file reply.",
                    "items": [
                        {
                            "label": "Direction",
                            "value": "File reply",
                            "source_refs": ["page 1 para 3"],
                            "trust_state": "ai_extracted_needs_review",
                        }
                    ],
                    "source_document_ids": ["doc-1"],
                    "source_refs": ["page 1 para 3"],
                    "trust_state": "ai_extracted_needs_review",
                    "confidence": "high",
                    "assumptions": [],
                    "cannot_determine": [],
                    "warnings": [],
                }
            ],
        }
    )
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Readiness augmentation matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1"],
        ),
    )
    service.repository.matters[matter["matter_id"]]["linked_document_links"] = [
        {"document_id": "doc-1", "role": "order"}
    ]
    timeline_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id=None,
        events=[
            {
                "event_type": "hearing",
                "event_date": "2026-05-01",
                "title": "For reply",
                "description": "Respondent to file reply.",
                "source_type": "provider_import",
                "source_ref": "timeline:2026-05-01",
                "trust_state": "provider_verified",
                "review_status": "unreviewed",
            }
        ],
    )
    action_repository.create_many(
        business_id="business-1",
        matter_id=matter["matter_id"],
        snapshot_id=None,
        actions=[
            {
                "action_type": "court_direction",
                "description": "Respondent shall file reply.",
                "priority": "normal",
                "status": "accepted",
                "source_document_id": "doc-1",
                "source_ref": "page 1 para 3",
                "review_status": "verified",
                "lifecycle_status": "open",
                "proof_status": "no_proof",
                "trust_state": "user_verified",
            }
        ],
    )

    base_packet = service.prepare_readiness_packet(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
    )
    augmented = service.augment_readiness_packet(
        "business-1",
        matter["matter_id"],
        AugmentLegalReadinessRequest(base_packet_id=base_packet["packet_id"]),
        generated_by="user-1",
        plan_code=PlanCode.PROFESSIONAL,
    )

    assert readiness_repository.rows[0]["packet_id"] == base_packet["packet_id"]
    assert augmented["packet_id"] != base_packet["packet_id"]
    assert augmented["ai_sections_included"] is True
    ai_section = next(section for section in augmented["sections"] if section["section_key"] == "last_order_summary")
    assert ai_section["provenance"]["source_type"] == "ai_enhanced"
    assert ai_section["provenance"]["tool_slug"] == "legal_readiness_augmentation"
    assert ai_section["source_refs"] == ["page 1 para 3"]
    call = service.context_engine_adapter.calls[-1]["payload"]
    assert call["active_tools"] == ["legal_readiness_augmentation"]
    assert call["document_ids"] == ["doc-1"]
    assert call["response_mode"] == "raw_json"
    assert call["token_budget"] == 16000
    assert len(call["metadata"]["matter_context"]["timeline_highlights"]) <= 5
    assert call["metadata"]["context_stats"]["payload_bytes"] > 0
    assert call["metadata"]["context_stats"]["counts"]["document_ids"] == 1
    assert call["metadata"]["context_stats"]["counts"]["timeline_highlights"] <= 5


def test_readiness_augmentation_rejects_out_of_scope_ai_section_sources():
    (
        service,
        _snapshot_repository,
        _timeline_repository,
        _action_repository,
        _change_signal_repository,
        _readiness_repository,
    ) = build_service()
    service.context_engine_adapter = FakeContextEngineAdapter(
        {
            "status": "completed",
            "degradation_level": "none",
            "model_name": "unit-test-readiness-model",
            "tokens_used": 50,
            "sections": [
                {
                    "section_key": "next_hearing_preparation",
                    "title": "Prepare",
                    "content": "Prepare using a different matter document.",
                    "items": [
                        {
                            "label": "Bad source",
                            "value": "Wrong document",
                            "source_refs": ["page 2"],
                            "trust_state": "ai_extracted_needs_review",
                        }
                    ],
                    "source_document_ids": ["doc-2"],
                    "source_refs": ["page 2"],
                    "trust_state": "ai_extracted_needs_review",
                    "confidence": "high",
                }
            ],
        }
    )
    matter = service.create_matter(
        "business-1",
        CreateLegalMatterRequest(
            title="Scope rejection matter",
            status="active",
            court_name="District Court",
            client_name="Alpha",
            linked_document_ids=["doc-1"],
        ),
    )

    base_packet = service.prepare_readiness_packet(
        "business-1",
        matter["matter_id"],
        generated_by="user-1",
    )
    augmented = service.augment_readiness_packet(
        "business-1",
        matter["matter_id"],
        AugmentLegalReadinessRequest(base_packet_id=base_packet["packet_id"]),
        generated_by="user-1",
        plan_code=PlanCode.FREE,
    )

    assert augmented["ai_sections_included"] is False
    assert augmented["degradation_level"] == "full"
    assert not any(section["section_key"] == "next_hearing_preparation" for section in augmented["sections"])
