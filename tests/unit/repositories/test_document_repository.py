from datetime import datetime, timezone

from repositories.document_repository import DocumentRepository


class FakeCursor(list):
    def sort(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self


class CapturingCollection:
    def __init__(self):
        self.find_queries = []

    def find(self, query):
        self.find_queries.append(query)
        return FakeCursor()


class FakeMongo:
    def __init__(self):
        self.documents = CapturingCollection()
        self.db = {"documents": self.documents}

    def ensure_collection_exists(self, *_args, **_kwargs):
        return None


def test_recent_duplicate_upload_query_is_project_scoped():
    mongo = FakeMongo()
    repo = DocumentRepository(mongo)

    repo.find_recent_duplicate_upload(
        business_id="biz_1",
        filename="contract.pdf",
        content_sha256="hash",
        created_after=datetime.now(timezone.utc),
        project_id="project_1",
    )

    assert mongo.documents.find_queries[-1]["project_id"] == "project_1"
    assert "$or" not in mongo.documents.find_queries[-1]


def test_recent_duplicate_upload_without_project_only_matches_projectless_records():
    mongo = FakeMongo()
    repo = DocumentRepository(mongo)

    repo.find_recent_duplicate_upload(
        business_id="biz_1",
        filename="contract.pdf",
        content_sha256="hash",
        created_after=datetime.now(timezone.utc),
        project_id=None,
    )

    assert mongo.documents.find_queries[-1]["$or"] == [
        {"project_id": {"$exists": False}},
        {"project_id": None},
    ]
