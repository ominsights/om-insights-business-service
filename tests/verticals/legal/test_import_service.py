from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from api.verticals.legal.models import (
    ConfirmLegalMatterImportRequest,
    CreateLegalMatterRequest,
    ImportLegalMatterPreviewRequest,
    LegalChangeSignalDraft,
    LegalCourtImportSnapshot,
    LegalCourtOrderDraft,
    LegalMatterImportDraft,
    LegalProviderSource,
    LegalProviderTrustState,
    LegalTimelineEventDraft,
    LinkLegalMatterDocumentsRequest,
    ReviewLegalObligationRequest,
)
from api.verticals.legal.service import LegalMatterService
from config.settings import Settings


class FakeCourtProvider:
    async def fetch_case_by_cnr(self, cnr_number: str, **kwargs):
        now = datetime.now(timezone.utc)
        return {
            "matter": LegalMatterImportDraft(
                provider=LegalProviderSource.ecourts_india,
                provider_request_id="provider-req-1",
                cnr_number=cnr_number,
                court_type="high_court",
                court_name="Delhi High Court",
                case_type="Writ Petition",
                case_number="WP 1/2026",
                title="Alpha vs Beta",
                petitioners=["Alpha"],
                respondents=["Beta"],
                next_date="04/05/2026",
                filing_date="2026-01-01",
                trust_state=LegalProviderTrustState.ai_extracted_needs_review,
            ),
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
            "change_signals": [
                LegalChangeSignalDraft(
                    provider=LegalProviderSource.ecourts_india,
                    change_kind="next_date_seen",
                    title="Next date found",
                    description="Provider returned a next hearing date",
                    detected_at=now,
                    source_type="provider",
                    source_ref="case-detail",
                    new_value="2026-05-04",
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            ],
            "warnings": [],
            "snapshot": LegalCourtImportSnapshot(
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


class FakeImportRepository:
    def __init__(self):
        self.snapshots = {}

    def create_snapshot(self, **kwargs):
        now = datetime.now(timezone.utc)
        snapshot_id = str(uuid4())
        snapshot = {
            "snapshot_id": snapshot_id,
            "business_id": kwargs["business_id"],
            "matter_id": None,
            "status": "previewed",
            "expires_at": now + timedelta(days=90),
            "created_at": now,
            "updated_at": now,
            **kwargs,
        }
        self.snapshots[snapshot_id] = snapshot
        return snapshot

    def find_by_id(self, business_id: str, snapshot_id: str):
        snapshot = self.snapshots.get(snapshot_id)
        if snapshot and snapshot["business_id"] == business_id:
            return snapshot
        return None

    def mark_confirmed(self, business_id: str, snapshot_id: str, matter_id: str):
        snapshot = self.find_by_id(business_id, snapshot_id)
        if not snapshot:
            return None
        snapshot["matter_id"] = matter_id
        snapshot["status"] = "confirmed"
        return snapshot


class FakeMatterRepository:
    def __init__(self):
        self.matters = {}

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

    def find_by_id(self, business_id: str, matter_id: str):
        matter = self.matters.get(matter_id)
        if matter and matter["business_id"] == business_id and matter["is_active"]:
            return matter
        return None

    def list(self, business_id: str, **kwargs):
        matters = [
            matter
            for matter in self.matters.values()
            if matter["business_id"] == business_id and matter["is_active"]
        ]
        return matters, len(matters)

    def create_from_import(
        self,
        business_id: str,
        payload: CreateLegalMatterRequest,
        *,
        snapshot_id: str,
        provider: str,
    ):
        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        matter = {
            "matter_id": matter_id,
            "business_id": business_id,
            **payload.model_dump(mode="json"),
            "next_date_source": provider,
            "last_verified_at": None,
            "import_snapshot_id": snapshot_id,
            "import_provider": provider,
            "imported_at": now,
            "last_synced_at": now,
            "sync_status": "imported",
            "trust_state": "ai_extracted_needs_review",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
        }
        self.matters[matter_id] = matter
        return matter

    def link_documents(self, business_id: str, matter_id: str, linked_document_ids: list[str]):
        matter = self.find_by_id(business_id, matter_id)
        if not matter:
            return None
        matter["linked_document_ids"] = list(linked_document_ids)
        matter["updated_at"] = datetime.now(timezone.utc)
        return matter


class FakeDocumentRepository:
    def __init__(self):
        self.documents = {
            "doc-1": {"document_id": "doc-1", "business_id": "business-1"},
            "doc-2": {"document_id": "doc-2", "business_id": "business-1"},
        }

    def find_by_id(self, document_id: str, business_id: str):
        document = self.documents.get(document_id)
        if document and document["business_id"] == business_id:
            return document
        return None


class FakeWorkflowRepository:
    def __init__(self, id_key: str):
        self.id_key = id_key
        self.rows = []

    def create_many(self, *, business_id: str, matter_id: str, snapshot_id: str, **kwargs):
        now = datetime.now(timezone.utc)
        source = kwargs.get("events") or kwargs.get("actions") or kwargs.get("changes") or []
        created = []
        for row in source:
            item_id = str(uuid4())
            item = {
                self.id_key: item_id,
                "business_id": business_id,
                "matter_id": matter_id,
                **row,
                "source_snapshot_id": snapshot_id,
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
            created.append(item)
            self.rows.append(item)
        return created

    def list_by_matter(self, *, business_id: str, matter_id: str):
        return [
            row
            for row in self.rows
            if row["business_id"] == business_id and row["matter_id"] == matter_id and row["is_active"]
        ]

    def review_action(
        self,
        *,
        business_id: str,
        matter_id: str,
        action_id: str,
        decision: str,
        reviewed_by: str,
    ):
        for row in self.rows:
            if (
                row["business_id"] == business_id
                and row["matter_id"] == matter_id
                and row.get("action_id") == action_id
                and row["is_active"]
            ):
                row["status"] = "accepted" if decision == "accept" else "dismissed"
                row["review_status"] = "verified" if decision == "accept" else "dismissed"
                row["trust_state"] = "verified"
                row["reviewed_at"] = datetime.now(timezone.utc)
                row["reviewed_by"] = reviewed_by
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
            ):
                summary = counts.setdefault(row["matter_id"], {
                    "unreviewed_change_signal_count": 0,
                    "latest_change_signal_at": row.get("detected_at"),
                })
                summary["unreviewed_change_signal_count"] += 1
                if row.get("detected_at") and row["detected_at"] > summary["latest_change_signal_at"]:
                    summary["latest_change_signal_at"] = row["detected_at"]
        return counts


def build_service():
    matter_repository = FakeMatterRepository()
    import_repository = FakeImportRepository()
    timeline_repository = FakeWorkflowRepository("event_id")
    action_repository = FakeWorkflowRepository("action_id")
    change_signal_repository = FakeWorkflowRepository("change_id")
    service = LegalMatterService(
        repository=matter_repository,
        import_repository=import_repository,
        timeline_repository=timeline_repository,
        action_repository=action_repository,
        change_signal_repository=change_signal_repository,
        document_repository=FakeDocumentRepository(),
        project_repository=object(),
        settings=Settings(legal_provider_proof_enabled=True),
        court_data_provider=FakeCourtProvider(),
        legal_research_provider=None,
    )
    return service, import_repository, timeline_repository, action_repository, change_signal_repository


@pytest.mark.asyncio
async def test_import_preview_stores_raw_snapshot_and_confirm_links_workflow_rows():
    service, import_repository, timeline_repository, action_repository, change_signal_repository = build_service()

    preview = await service.preview_import_from_cnr(
        "business-1",
        ImportLegalMatterPreviewRequest(cnr_number="DLHC010001232026"),
    )

    snapshot = import_repository.snapshots[preview.snapshot_id]
    assert preview.snapshot_id
    assert snapshot["raw_payload"] == {"case": {"cnr": "DLHC010001232026"}}
    assert snapshot["normalized_payload"]["matter"]["cnr_number"] == "DLHC010001232026"
    assert len(preview.obligation_candidates) == 1

    confirmed = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id),
    )

    assert confirmed.snapshot_id == preview.snapshot_id
    assert confirmed.matter.import_snapshot_id == preview.snapshot_id
    assert confirmed.matter_id == confirmed.matter.matter_id
    assert confirmed.timeline_count == 1
    assert confirmed.obligation_count == 1
    assert confirmed.change_signal_count == 1
    assert import_repository.snapshots[preview.snapshot_id]["matter_id"] == confirmed.matter_id
    assert timeline_repository.rows[0]["source_snapshot_id"] == preview.snapshot_id
    assert action_repository.rows[0]["source_snapshot_id"] == preview.snapshot_id
    assert change_signal_repository.rows[0]["source_snapshot_id"] == preview.snapshot_id

    source_snapshot = service.get_source_snapshot("business-1", confirmed.matter_id)
    assert source_snapshot.snapshot_id == preview.snapshot_id
    assert source_snapshot.matter_id == confirmed.matter_id
    assert source_snapshot.raw_payload == {"case": {"cnr": "DLHC010001232026"}}

    replay = service.confirm_import_from_snapshot(
        "business-1",
        ConfirmLegalMatterImportRequest(snapshot_id=preview.snapshot_id),
    )

    assert replay.matter_id == confirmed.matter_id
    assert len(timeline_repository.rows) == 1
    assert len(action_repository.rows) == 1
    assert len(change_signal_repository.rows) == 1

    matters, total = service.list_matters(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
    )

    assert total == 1
    assert matters[0]["unreviewed_change_signal_count"] == 1

    reviewed = service.review_obligation(
        "business-1",
        confirmed.matter_id,
        action_repository.rows[0]["action_id"],
        ReviewLegalObligationRequest(decision="accept"),
        reviewed_by="user-1",
    )

    assert reviewed["status"] == "accepted"
    assert reviewed["review_status"] == "verified"
    assert reviewed["trust_state"] == "verified"
    assert reviewed["reviewed_by"] == "user-1"

    linked = service.link_documents(
        "business-1",
        confirmed.matter_id,
        LinkLegalMatterDocumentsRequest(linked_document_ids=["doc-1", "doc-1", "doc-2"]),
    )

    assert linked["linked_document_ids"] == ["doc-1", "doc-2"]
