from datetime import datetime, timezone
from typing import Any

from models.verticals.legal import LegalMatterDocumentLink
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalCourtSnapshotRepository,
    LegalMatterRepository,
)
from repositories.verticals.legal.common import _dedupe_legacy_post_hearing_directions


def test_court_snapshot_repository_embeds_snapshot_metadata_in_source_index():
    repository = LegalCourtSnapshotRepository.__new__(LegalCourtSnapshotRepository)
    retained_until = datetime(2026, 8, 15, tzinfo=timezone.utc)
    payload = {
        "matter:cnr_number": {
            "source_ref": "matter:cnr_number",
            "raw_path": "$.data.courtCaseData.cnr",
            "raw_paths": ["$.data.courtCaseData.cnr"],
        }
    }

    updated = repository._with_source_index_snapshot_metadata(
        payload,
        snapshot_id="snapshot-1",
        retained_until=retained_until,
        raw_payload_retained=True,
    )

    source = updated["matter:cnr_number"]
    assert source["snapshot_id"] == "snapshot-1"
    assert source["retained_until"] == retained_until.isoformat()
    assert source["raw_payload_retained"] is True
    assert "snapshot_id" not in payload["matter:cnr_number"]


def test_court_snapshot_repository_rewrites_source_index_retention_metadata():
    repository = LegalCourtSnapshotRepository.__new__(LegalCourtSnapshotRepository)
    payload = {
        "timeline:hearing-1": {
            "source_ref": "timeline:hearing-1",
            "raw_path": "$.data.history[0]",
            "retained_until": "2026-08-12T00:00:00+00:00",
            "raw_payload_retained": True,
        }
    }

    updated = repository._with_source_index_snapshot_metadata(
        payload,
        snapshot_id="snapshot-1",
        retained_until=None,
        raw_payload_retained=False,
    )

    source = updated["timeline:hearing-1"]
    assert source["snapshot_id"] == "snapshot-1"
    assert source["raw_payload_retained"] is False
    assert "retained_until" not in source


class FakeCourtSnapshotCursor:
    def __init__(self, docs: list[dict[str, Any]]):
        self.docs = docs

    def sort(self, sort_keys: list[tuple[str, int]]):
        for key, direction in reversed(sort_keys):
            self.docs.sort(key=lambda item: item.get(key), reverse=direction < 0)
        return self

    def __iter__(self):
        return iter(self.docs)


class FakeCourtSnapshotCollection:
    def __init__(self, docs: list[dict[str, Any]]):
        self.docs = docs
        self.update_one_calls = 0

    def find_one(self, query: dict[str, Any]):
        return next((dict(doc) for doc in self.docs if self._matches(doc, query)), None)

    def find(self, query: dict[str, Any], projection: dict[str, Any] | None = None):
        return FakeCourtSnapshotCursor([dict(doc) for doc in self.docs if self._matches(doc, query)])

    def update_one(self, query: dict[str, Any], update: dict[str, Any]):
        self.update_one_calls += 1
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set") or {})
                return FakeUpdateResult(modified_count=1)
        return FakeUpdateResult(modified_count=0)

    def update_many(self, query: dict[str, Any], update: dict[str, Any]):
        count = 0
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set") or {})
                count += 1
        return FakeUpdateResult(modified_count=count)

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, value in query.items():
            if key == "$or":
                if not any(self._matches(doc, clause) for clause in value):
                    return False
                continue
            actual = doc.get(key)
            if isinstance(value, dict):
                if "$exists" in value:
                    exists = key in doc
                    if bool(value["$exists"]) != exists:
                        return False
                    continue
                if "$gt" in value:
                    if actual is None or actual <= value["$gt"]:
                        return False
                    continue
                if "$ne" in value:
                    if actual == value["$ne"]:
                        return False
                    continue
                if "$in" in value:
                    if actual not in value["$in"]:
                        return False
                    continue
            if actual != value:
                return False
        return True


class FakeCourtSnapshotMongo:
    auto_create_indexes = False

    def __init__(self, collection: FakeCourtSnapshotCollection):
        self.db = {LegalCourtSnapshotRepository.COLLECTION_NAME: collection}


def test_court_snapshot_find_by_id_does_not_clear_expired_raw_payload():
    expired_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    collection = FakeCourtSnapshotCollection(
        [
            {
                "snapshot_id": "snapshot-1",
                "business_id": "business-1",
                "is_active": True,
                "raw_payload": {"case": "raw"},
                "expires_at": expired_at,
            }
        ]
    )
    repository = LegalCourtSnapshotRepository(FakeCourtSnapshotMongo(collection))

    snapshot = repository.find_by_id("business-1", "snapshot-1", include_expired=True)

    assert snapshot["raw_payload"] == {"case": "raw"}
    assert collection.docs[0]["raw_payload"] == {"case": "raw"}
    assert collection.update_one_calls == 0


def test_court_snapshot_compaction_keeps_current_and_previous_full_raw_snapshots():
    now = datetime(2026, 5, 28, tzinfo=timezone.utc)
    docs = [
        {
            "snapshot_id": f"snapshot-{index}",
            "business_id": "business-1",
            "matter_id": "matter-1",
            "is_active": True,
            "raw_payload": {"index": index},
            "source_index": {
                f"timeline:hearing-{index}": {
                    "source_ref": f"timeline:hearing-{index}",
                    "raw_path": f"$.data.history[{index}]",
                    "retained_until": "2026-08-12T00:00:00+00:00",
                    "raw_payload_retained": True,
                }
            },
            "retention_state": LegalCourtSnapshotRepository.RETENTION_ACTIVE_SOURCE,
            "created_at": now.replace(day=20 + index),
        }
        for index in range(1, 5)
    ]
    collection = FakeCourtSnapshotCollection(docs)
    repository = LegalCourtSnapshotRepository(FakeCourtSnapshotMongo(collection))

    compacted = repository.compact_active_matter_snapshots(
        business_id="business-1",
        matter_id="matter-1",
        keep_snapshot_ids={"snapshot-4", "snapshot-3"},
        keep_latest_full=2,
    )

    assert compacted == 2
    assert next(doc for doc in docs if doc["snapshot_id"] == "snapshot-4")["raw_payload"] == {"index": 4}
    assert next(doc for doc in docs if doc["snapshot_id"] == "snapshot-3")["raw_payload"] == {"index": 3}
    snapshot_2 = next(doc for doc in docs if doc["snapshot_id"] == "snapshot-2")
    snapshot_1 = next(doc for doc in docs if doc["snapshot_id"] == "snapshot-1")
    assert snapshot_2["raw_payload"] is None
    assert snapshot_1["raw_payload"] is None
    assert snapshot_2["source_index"]["timeline:hearing-2"]["raw_payload_retained"] is False
    assert snapshot_1["source_index"]["timeline:hearing-1"]["raw_payload_retained"] is False
    assert "retained_until" not in snapshot_2["source_index"]["timeline:hearing-2"]
    assert "retained_until" not in snapshot_1["source_index"]["timeline:hearing-1"]


class FakeLegalMatterCollection:
    def __init__(self, matter: dict[str, Any] | list[dict[str, Any]]):
        self.matters = matter if isinstance(matter, list) else [matter]
        self.matter = self.matters[0] if self.matters else {}
        self.last_update: dict[str, Any] | None = None
        self.indexes: list[dict[str, Any]] = []

    def insert_one(self, matter: dict[str, Any]):
        self.matters.append(matter)
        self.matter = matter
        return None

    def count_documents(self, query: dict[str, Any]) -> int:
        return len([matter for matter in self.matters if self._matches(matter, query)])

    def find(self, query: dict[str, Any]):
        return FakeLegalMatterCursor([dict(matter) for matter in self.matters if self._matches(matter, query)])

    def find_one(self, query: dict[str, Any]):
        return next(
            (dict(matter) for matter in self.matters if self._matches(matter, query)),
            None,
        )

    def find_one_and_update(self, query: dict[str, Any], update: dict[str, Any], return_document):
        self.last_update = update
        for matter in self.matters:
            if self._matches(matter, query):
                matter.update(update.get("$set", {}))
                for field in update.get("$unset", {}) or {}:
                    matter.pop(field, None)
                return dict(matter)
        return None

    def find_one_and_delete(self, query: dict[str, Any]):
        for index, matter in enumerate(self.matters):
            if self._matches(matter, query):
                deleted = self.matters.pop(index)
                self.matter = self.matters[0] if self.matters else {}
                return dict(deleted)
        return None

    def update_one(self, query: dict[str, Any], update: dict[str, Any]):
        self.last_update = update
        for matter in self.matters:
            if self._matches(matter, query):
                matter.update(update.get("$set", {}))
                for field in update.get("$unset", {}) or {}:
                    matter.pop(field, None)
                return FakeUpdateResult(modified_count=1)
        return FakeUpdateResult(modified_count=0)

    def list_indexes(self):
        return list(self.indexes)

    def create_index(self, keys, name=None, **kwargs):
        index_name = name or "_".join(f"{key}_{direction}" for key, direction in keys)
        self.indexes = [index for index in self.indexes if index.get("name") != index_name]
        self.indexes.append(
            {
                "name": index_name,
                "key": dict(keys),
                **kwargs,
            }
        )
        return index_name

    def drop_index(self, name: str):
        self.indexes = [index for index in self.indexes if index.get("name") != name]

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
            if isinstance(value, dict) and "$ne" in value:
                if matter.get(key) == value["$ne"]:
                    return False
                continue
            if isinstance(value, dict) and ("$gte" in value or "$lte" in value):
                candidate = matter.get(key)
                if candidate is None:
                    return False
                if "$gte" in value and candidate < value["$gte"]:
                    return False
                if "$lte" in value and candidate > value["$lte"]:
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


class FakeTombstoneCollection:
    def __init__(self):
        self.docs: list[dict[str, Any]] = []
        self.indexes: list[dict[str, Any]] = []

    def list_indexes(self):
        return list(self.indexes)

    def create_index(self, keys, name=None, expireAfterSeconds=None):  # noqa: N803
        """Match pymongo's camelCase keyword used by the repository contract."""
        self.indexes = [index for index in self.indexes if index.get("name") != name]
        self.indexes.append(
            {
                "name": name or "_".join(f"{key}_{direction}" for key, direction in keys),
                "key": dict(keys),
                "expireAfterSeconds": expireAfterSeconds,
            }
        )

    def drop_index(self, name: str):
        self.indexes = [index for index in self.indexes if index.get("name") != name]

    def insert_one(self, doc: dict[str, Any]):
        self.docs.append(dict(doc))

    def find_one(self, query: dict[str, Any]):
        return next((dict(doc) for doc in self.docs if self._matches(doc, query)), None)

    def _matches(self, doc: dict[str, Any], query: dict[str, Any]) -> bool:
        for key, value in query.items():
            actual = doc.get(key)
            if isinstance(value, dict) and "$regex" in value:
                needle = str(value["$regex"]).strip("^$").lower()
                if str(actual or "").lower() != needle:
                    return False
                continue
            if actual != value:
                return False
        return True


class FakeMongoDB:
    def __init__(
        self,
        collection: FakeLegalMatterCollection,
        extra_collections: dict[str, Any] | None = None,
    ):
        self.tombstones = FakeTombstoneCollection()
        self.db = {
            LegalMatterRepository.COLLECTION_NAME: collection,
            "vertical_legal_deleted_matters": self.tombstones,
        }
        self.db.update(extra_collections or {})

    def ensure_collection_exists(self, collection_name: str, indexes: list[dict[str, Any]]) -> None:
        return None


def test_link_documents_replaces_current_set_and_allows_clearing():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection(
        {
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
        }
    )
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
    assert "linked_document_ids" not in collection.matter

    cleared = repository.link_documents("business-1", "matter-1", [])

    assert cleared["linked_document_ids"] == []
    assert cleared["linked_document_links"] == []
    assert "linked_document_ids" not in collection.matter


def test_mark_checked_applies_provider_owned_display_fields():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection(
        {
            "_id": "matter-1",
            "matter_id": "matter-1",
            "business_id": "business-1",
            "title": "Imported matter",
            "matter_type": "litigation",
            "status": "disposed",
            "court_type": "high_court",
            "court_name": "HCHC",
            "case_type": "IA",
            "client_name": "Petitioner A",
            "client_role": "petitioner",
            "linked_document_ids": [],
            "linked_document_links": [],
            "next_date_source": "ecourts_india",
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
    )
    repository = LegalMatterRepository(FakeMongoDB(collection))

    updated = repository.mark_checked(
        "business-1",
        "matter-1",
        sync_status="changes_found",
        provider_state={
            "court_name": "Bombay High Court, Mumbai, Maharashtra",
            "court_type": "high_court",
            "case_type": "IA",
            "case_type_full": "Interlocutory Application",
            "case_number": "233700022892021",
            "filing_number": "13786/2021",
            "registration_number": "2289/2021",
            "petitioners": ["Kisanrao Dhavaji Rathod"],
            "respondents": ["The State of Maharashtra"],
        },
    )

    assert updated["court_name"] == "Bombay High Court, Mumbai, Maharashtra"
    assert updated["case_type_full"] == "Interlocutory Application"
    assert updated["case_number"] == "233700022892021"
    assert updated["filing_number"] == "13786/2021"
    assert updated["registration_number"] == "2289/2021"
    assert updated["petitioners"] == ["Kisanrao Dhavaji Rathod"]
    assert updated["respondents"] == ["The State of Maharashtra"]
    assert updated["client_name"] == "Petitioner A"


def test_action_ledger_list_by_matter_hides_dismissed_unless_requested():
    now = datetime.now(timezone.utc)
    action_collection = FakeLegalMatterCollection(
        [
            _action_doc("open-action", now, review_status="unreviewed"),
            _action_doc("dismissed-action", now, review_status="dismissed"),
            _action_doc("other-matter", now, matter_id="matter-2", review_status="unreviewed"),
        ]
    )
    repository = LegalActionLedgerRepository(
        FakeMongoDB(
            FakeLegalMatterCollection(_matter_doc("matter-1", now, status="active", is_active=True)),
            extra_collections={LegalActionLedgerRepository.COLLECTION_NAME: action_collection},
        )
    )

    visible = repository.list_by_matter(business_id="business-1", matter_id="matter-1")
    audit_visible = repository.list_by_matter(
        business_id="business-1",
        matter_id="matter-1",
        include_dismissed=True,
    )

    assert [action["action_id"] for action in visible] == ["open-action"]
    assert {action["action_id"] for action in audit_visible} == {
        "open-action",
        "dismissed-action",
    }


def test_list_status_filters_keep_inactive_records_out_of_active_views():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection(
        [
            _matter_doc("active-matter", now, status="active", is_active=True),
            _matter_doc("disposed-matter", now, status="disposed", is_active=True),
            _matter_doc("inactive-disposed-matter", now, status="disposed", is_active=False),
            _matter_doc("legacy-inactive", now, status="active", is_active=False),
        ]
    )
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
    inactive_disposed, total_inactive_disposed = repository.list(
        "business-1",
        status="disposed",
        query_text=None,
        page=1,
        page_size=25,
    )

    assert total_visible == 2
    assert {matter["matter_id"] for matter in all_visible} == {
        "active-matter",
        "disposed-matter",
    }
    assert total_disposed == 1
    assert disposed[0]["matter_id"] == "disposed-matter"
    assert total_inactive_disposed == 1
    assert inactive_disposed[0]["matter_id"] == "disposed-matter"
    assert inactive_disposed[0]["is_active"] is True


def test_list_search_matches_all_court_number_fields_and_parties():
    now = datetime.now(timezone.utc)
    first = _matter_doc("target-matter", now, status="active", is_active=True)
    first.update(
        {
            "case_number": "OS 459/2025",
            "filing_number": "FILING-7894-2025",
            "registration_number": "REG-459-2025",
            "cnr_number": "APGU1E0015662025",
            "petitioners": ["Alpha Petitioner"],
            "respondents": ["Beta Respondent"],
        }
    )
    second = _matter_doc("other-matter", now, status="active", is_active=True)
    repository = LegalMatterRepository(FakeMongoDB(FakeLegalMatterCollection([first, second])))

    by_filing, filing_total = repository.list(
        "business-1",
        status=None,
        query_text="7894",
        page=1,
        page_size=25,
    )
    by_registration, registration_total = repository.list(
        "business-1",
        status=None,
        query_text="REG",
        page=1,
        page_size=25,
    )
    by_party, party_total = repository.list(
        "business-1",
        status=None,
        query_text="Respondent",
        page=1,
        page_size=25,
    )

    assert filing_total == 1
    assert by_filing[0]["matter_id"] == "target-matter"
    assert registration_total == 1
    assert by_registration[0]["matter_id"] == "target-matter"
    assert party_total == 1
    assert by_party[0]["matter_id"] == "target-matter"


def test_list_filters_by_next_hearing_date_range():
    now = datetime.now(timezone.utc)
    today = _matter_doc("today-matter", now, status="active", is_active=True)
    today.update({"next_date": "2026-05-14", "next_date_sort": "2026-05-14"})
    week = _matter_doc("week-matter", now, status="active", is_active=True)
    week.update({"next_date": "2026-05-18", "next_date_sort": "2026-05-18"})
    later = _matter_doc("later-matter", now, status="active", is_active=True)
    later.update({"next_date": "2026-06-01", "next_date_sort": "2026-06-01"})
    no_date = _matter_doc("no-date-matter", now, status="active", is_active=True)
    repository = LegalMatterRepository(FakeMongoDB(FakeLegalMatterCollection([later, no_date, week, today])))

    listed, total = repository.list(
        "business-1",
        status=None,
        query_text=None,
        page=1,
        page_size=25,
        next_date_from="2026-05-14",
        next_date_to="2026-05-21",
    )

    assert total == 2
    assert [matter["matter_id"] for matter in listed] == ["today-matter", "week-matter"]


def test_hard_delete_removes_matter_without_leaving_inactive_ghost():
    now = datetime.now(timezone.utc)
    collection = FakeLegalMatterCollection(_matter_doc("matter-1", now, status="active", is_active=True))
    repository = LegalMatterRepository(FakeMongoDB(collection))

    deleted = repository.hard_delete("business-1", "matter-1")

    assert deleted
    assert deleted["matter_id"] == "matter-1"
    assert collection.find_one({"business_id": "business-1", "matter_id": "matter-1"}) is None


def test_create_deletion_tombstone_keeps_only_short_lived_cnr_safety_record():
    collection = FakeLegalMatterCollection([])
    mongodb = FakeMongoDB(collection)
    repository = LegalMatterRepository(mongodb)

    repository.create_deletion_tombstone(
        "business-1",
        {
            "matter_id": "matter-1",
            "cnr_number": "APGU000054682016",
            "title": "Deleted matter",
        },
    )

    tombstone = repository.find_deleted_by_cnr("business-1", "apgu000054682016")

    assert tombstone
    assert tombstone["matter_id"] == "matter-1"
    assert tombstone["title"] == "Deleted matter"
    assert tombstone["expires_at"] > tombstone["deleted_at"]
    ttl_index = next(index for index in mongodb.tombstones.indexes if index["name"] == "expires_at_1")
    assert ttl_index["expireAfterSeconds"] == 0


def test_legacy_post_hearing_direction_dedupe_keeps_best_duplicate_for_display():
    base = {
        "matter_id": "matter-1",
        "business_id": "business-1",
        "action_type": "post_hearing_direction",
        "description": "File written statement",
        "source_event_id": "event-1",
        "review_metadata": {"created_from": "post_hearing_quick_capture"},
        "proof_document_ids": [],
    }
    deduped = _dedupe_legacy_post_hearing_directions(
        [
            {
                **base,
                "action_id": "older",
                "review_status": "unreviewed",
                "created_at": "2026-05-12T01:00:00Z",
                "updated_at": "2026-05-12T01:00:00Z",
            },
            {
                **base,
                "action_id": "verified",
                "review_status": "verified",
                "created_at": "2026-05-12T01:01:00Z",
                "updated_at": "2026-05-12T01:01:00Z",
            },
            {
                **base,
                "action_id": "different-direction",
                "description": "Pay costs before next hearing",
                "review_status": "unreviewed",
                "created_at": "2026-05-12T01:02:00Z",
                "updated_at": "2026-05-12T01:02:00Z",
            },
            {
                **base,
                "action_id": "manual-copy",
                "action_type": "manual_obligation",
                "review_status": "unreviewed",
                "created_at": "2026-05-12T01:03:00Z",
                "updated_at": "2026-05-12T01:03:00Z",
            },
        ]
    )

    assert [item["action_id"] for item in deduped] == [
        "verified",
        "different-direction",
        "manual-copy",
    ]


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


def _action_doc(
    action_id: str,
    now: datetime,
    *,
    matter_id: str = "matter-1",
    review_status: str,
) -> dict[str, Any]:
    return {
        "_id": action_id,
        "action_id": action_id,
        "matter_id": matter_id,
        "business_id": "business-1",
        "action_type": "ai_extracted_obligation",
        "description": f"Direction {action_id}",
        "priority": "normal",
        "status": "needs_review" if review_status != "dismissed" else "dismissed",
        "review_status": review_status,
        "trust_state": "ai_extracted_needs_review",
        "source_snapshot_id": None,
        "source_ref": "page 1",
        "proof_document_ids": [],
        "is_active": True,
        "due_date": "2026-05-24",
        "created_at": now,
        "updated_at": now,
    }
