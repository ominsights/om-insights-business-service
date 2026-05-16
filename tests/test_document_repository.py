from repositories.documents import DocumentRepository


class _DeleteResult:
    def __init__(self, deleted_count):
        self.deleted_count = deleted_count


def _get_nested(document, dotted_key):
    value = document
    for part in dotted_key.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _matches(document, query):
    if "$or" in query:
        return any(_matches(document, item) for item in query["$or"])
    return all(_get_nested(document, key) == value for key, value in query.items())


class _FakeCollection:
    def __init__(self, documents):
        self.documents = list(documents)
        self.last_delete_query = None

    def delete_many(self, query):
        self.last_delete_query = query
        before = len(self.documents)
        self.documents = [document for document in self.documents if not _matches(document, query)]
        return _DeleteResult(before - len(self.documents))


class _FakeMongoDB:
    def __init__(self, chunks):
        self.document_chunks = _FakeCollection(chunks)
        self.db = {"document_chunks": self.document_chunks}
        self.index_calls = []

    def ensure_collection_exists(self, collection, indexes):
        self.index_calls.append((collection, indexes))


def test_delete_chunks_removes_published_and_staged_chunks_for_document():
    mongodb = _FakeMongoDB(
        [
            {"_id": "published", "document_id": "doc_1", "business_id": "biz_1"},
            {
                "_id": "staged",
                "document_id": "doc_1",
                "business_id": "__indexing__:biz_1",
                "target_business_id": "biz_1",
            },
            {
                "_id": "legacy_staged",
                "metadata": {
                    "document_id": "doc_1",
                    "business_id": "__indexing__:biz_1",
                    "target_business_id": "biz_1",
                },
            },
            {
                "_id": "other_doc",
                "document_id": "doc_2",
                "business_id": "__indexing__:biz_1",
                "target_business_id": "biz_1",
            },
            {"_id": "other_business", "document_id": "doc_1", "business_id": "other_biz"},
        ]
    )
    repository = DocumentRepository(mongodb)

    deleted = repository.delete_chunks("doc_1", "biz_1")

    assert deleted == 3
    assert [document["_id"] for document in mongodb.document_chunks.documents] == ["other_doc", "other_business"]
    assert {"document_id": "doc_1", "target_business_id": "biz_1"} in mongodb.document_chunks.last_delete_query["$or"]
