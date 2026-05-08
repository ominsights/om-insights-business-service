from datetime import datetime, timezone
from typing import Any

from api.verticals.legal.models import CreateLegalMatterRequest, LegalMatterDocumentLink
from api.verticals.legal.repository import LegalMatterRepository


class FakeLegalMatterCollection:
    def __init__(self, matter: dict[str, Any] | list[dict[str, Any]]):
        self.matters = matter if isinstance(matter, list) else [matter]
        self.matter = self.matters[0] if self.matters else {}
        self.last_update: dict[str, Any] | None = None

    def insert_one(self, matter: dict[str, Any]):
        self.matters.append(matter)
        self.matter = matter
        return None

    def count_documents(self, query: dict[str, Any]) -> int:
        return len([matter for matter in self.matters if self._matches(matter, query)])

    def find(self, query: dict[str, Any]):
        return FakeLegalMatterCursor(
            [dict(matter) for matter in self.matters if self._matches(matter, query)]
        )

    def find_one(self, query: dict[str, Any]):
        return next((dict(matter) for matter in self.matters if self._matches(matter, query)), None)

    def find_one_and_update(self, query: dict[str, Any], update: dict[str, Any], return_document):
        self.last_update = update
        for matter in self.matters:
            if self._matches(matter, query):
                matter.update(update.get("$set", {}))
                return dict(matter)
        return None

    def update_one(self, query: dict[str, Any], update: dict[str, Any]):
        self.last_update = update
        for matter in self.matters:
            if self._matches(matter, query):
                matter.update(update.get("$set", {}))
                return FakeUpdateResult(modified_count=1)
        return FakeUpdateResult(modified_count=0)

    def _matches(self, matter: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, value in query.items():
            if key == "$or":
                if not any(self._matches(matter, clause) for clause in value):
                    return False
                continue
            if isinstance(value, dict) and "$regex" in value:
                needle = str(value["$regex"]).lower()
                haystack = str(matter.get(key) or "").lower()
                if needle not in haystack:
                    return False
                continue
            if matter.get(key) != value:
                return False
        return True


class FakeLegalMatterCursor:
    def __init__(self, matters: list[dict[str, Any]]):
        self.matters = matters

    def sort(self, sort_keys: list[tuple[str, int]]):
        for key, direction in reversed(sort_keys):
            self.matters.sort(
                key=lambda matter: matter.get(key) or "",
                reverse=direction < 0,
            )
        return self

    def skip(self, count: int):
        self.matters = self.matters[count:]
        return self

    def limit(self, count: int):
        self.matters = self.matters[:count]
        return self

    def __iter__(self):
        return iter(self.matters)


class FakeUpdateResult:
    def __init__(self, *, modified_count: int):
        self.modified_count = modified_count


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


def test_list_status_filters_keep_archived_out_of_active_views():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection([
        _matter_doc("active-matter", now, status="active", is_active=True),
        _matter_doc("disposed-matter", now, status="disposed", is_active=True),
        _matter_doc("archived-matter", now, status="archived", is_active=False),
        _matter_doc("legacy-inactive", now, status="active", is_active=False),
    ])
    repository = LegalMatterRepository(FakeMongoDB(collection))

    all_visible, total_visible = repository.list(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
    )
    disposed, total_disposed = repository.list(
        "business-1",
        status="disposed",
        query_text=None,
        page=1,
        page_size=25,
    )
    archived, total_archived = repository.list(
        "business-1",
        status="archived",
        query_text=None,
        page=1,
        page_size=25,
    )

    assert total_visible == 2
    assert {matter["matter_id"] for matter in all_visible} == {"active-matter", "disposed-matter"}
    assert total_disposed == 1
    assert disposed[0]["matter_id"] == "disposed-matter"
    assert total_archived == 1
    assert archived[0]["matter_id"] == "archived-matter"
    assert archived[0]["status"] == "archived"
    assert archived[0]["is_active"] is False


def test_soft_delete_marks_matter_as_archived_and_inactive():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection(_matter_doc("matter-1", now, status="active", is_active=True))
    repository = LegalMatterRepository(FakeMongoDB(collection))

    assert repository.soft_delete("business-1", "matter-1") is True

    archived = collection.matter
    assert archived["status"] == "archived"
    assert archived["is_active"] is False
    assert archived["deleted_at"] is not None
    assert collection.last_update
    assert collection.last_update["$set"]["status"] == "archived"


def test_create_archived_matter_is_filterable_as_archived_not_active():
    collection = FakeLegalMatterCollection([])
    repository = LegalMatterRepository(FakeMongoDB(collection))

    created = repository.create(
        "business-1",
        CreateLegalMatterRequest(
            title="Already archived",
            status="archived",
            court_name="City Civil Court",
            client_name="Acme",
        ),
    )

    active, total_active = repository.list(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
    )
    archived, total_archived = repository.list(
        "business-1",
        status="archived",
        query_text=None,
        page=1,
        page_size=25,
    )

    assert created["status"] == "archived"
    assert created["is_active"] is False
    assert collection.matter["deleted_at"] is not None
    assert total_active == 0
    assert active == []
    assert total_archived == 1
    assert archived[0]["matter_id"] == created["matter_id"]


def _matter_doc(
    matter_id: str,
    now: datetime,
    *,
    status: str,
    is_active: bool,
) -> dict[str, Any]:
    return {
        "_id": matter_id,
        "matter_id": matter_id,
        "business_id": "business-1",
        "title": matter_id.replace("-", " ").title(),
        "matter_type": "litigation",
        "status": status,
        "court_type": "district_court",
        "court_name": "City Civil Court",
        "client_name": "Acme",
        "client_role": "petitioner",
        "linked_document_ids": [],
        "linked_document_links": [],
        "next_date_source": "manual",
        "next_date_sort": "9999-12-31",
        "is_active": is_active,
        "created_at": now,
        "updated_at": now,
        "deleted_at": None,
    }
