from datetime import datetime, timezone
from typing import Any

from api.verticals.legal.repository import LegalMatterRepository
from api.verticals.legal.models import LegalMatterDocumentLink


class FakeLegalMatterCollection:
    def __init__(self, matter: dict[str, Any]):
        self.matter = matter
        self.last_update: dict[str, Any] | None = None

    def find_one_and_update(self, query: dict[str, Any], update: dict[str, Any], return_document):
        self.last_update = update
        if any(self.matter.get(key) != value for key, value in query.items()):
            return None
        self.matter.update(update.get("$set", {}))
        return dict(self.matter)


class FakeMongoDB:
    def __init__(self, collection: FakeLegalMatterCollection):
        self.db = {LegalMatterRepository.COLLECTION_NAME: collection}

    def ensure_collection_exists(self, collection_name: str, indexes: list[dict[str, Any]]) -> None:
        return None


def test_link_documents_replaces_current_set_and_allows_clearing():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection({
        "_id": "matter-1",
        "matter_id": "matter-1",
        "business_id": "business-1",
        "title": "Readiness matter",
        "matter_type": "litigation",
        "status": "active",
        "court_type": "district_court",
        "court_name": "City Civil Court",
        "client_name": "Acme",
        "client_role": "petitioner",
        "linked_document_ids": ["doc-1", "doc-2"],
        "linked_document_links": [
            {"document_id": "doc-1", "role": "order"},
            {"document_id": "doc-2", "role": "evidence"},
        ],
        "next_date_source": "manual",
        "is_active": True,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    })
    repository = LegalMatterRepository(FakeMongoDB(collection))

    updated = repository.link_documents(
        "business-1",
        "matter-1",
        [
            LegalMatterDocumentLink(document_id="doc-2", role="evidence"),
            LegalMatterDocumentLink(document_id="doc-2", role="order"),
        ],
    )

    assert updated["linked_document_ids"] == ["doc-2"]
    assert updated["linked_document_links"] == [{"document_id": "doc-2", "role": "evidence"}]
    assert "$addToSet" not in (collection.last_update or {})

    cleared = repository.link_documents("business-1", "matter-1", [])

    assert cleared["linked_document_ids"] == []
    assert cleared["linked_document_links"] == []
