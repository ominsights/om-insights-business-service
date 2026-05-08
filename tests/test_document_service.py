from types import SimpleNamespace

from services.document_service import DocumentService


class FakeDocumentRepository:
    def __init__(self, chunks, document=None):
        self.chunks = chunks
        self.document = document
        self.deleted_documents = []
        self.deleted_chunks = []
        self.timestamp_updates = []

    def find_by_id(self, document_id, business_id):
        if self.document:
            if self.document["document_id"] == document_id and self.document["business_id"] == business_id:
                return self.document
            return None
        if document_id == "doc_1" and business_id == "biz_1":
            return {"document_id": document_id, "business_id": business_id}
        return None

    def find_chunks_by_document(self, document_id, business_id):
        chunks = [
            chunk for chunk in self.chunks
            if chunk["document_id"] == document_id and chunk["business_id"] == business_id
        ]
        return sorted(chunks, key=lambda chunk: chunk["chunk_index"])

    def delete_chunks(self, document_id, business_id):
        self.deleted_chunks.append((document_id, business_id))
        return 2

    def delete(self, document_id, business_id):
        self.deleted_documents.append((document_id, business_id))
        return True

    def update_project_timestamp(self, project_id, business_id):
        self.timestamp_updates.append((project_id, business_id))


def test_get_parsed_content_falls_back_to_tenant_scoped_chunks(tmp_path):
    repo = FakeDocumentRepository([
        {"document_id": "doc_1", "business_id": "other_biz", "chunk_index": 0, "content": "wrong tenant"},
        {"document_id": "doc_1", "business_id": "biz_1", "chunk_index": 1, "content": "second chunk"},
        {"document_id": "doc_1", "business_id": "biz_1", "chunk_index": 0, "content": "first chunk"},
    ])
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    assert service.get_parsed_content("doc_1", "biz_1") == "first chunk\n\nsecond chunk"
    assert service.get_parsed_content("doc_1", "other_biz") is None


def test_get_document_returns_processing_state_fields(tmp_path):
    repo = FakeDocumentRepository(
        [],
        document={
            "document_id": "doc_1",
            "business_id": "biz_1",
            "filename": "contract.txt",
            "status": "failed",
            "chunks_count": 0,
            "processing_error": "primary vector store unavailable",
            "processed_at": "2026-05-07T12:00:00+00:00",
        },
    )
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    doc = service.get_document("doc_1", "biz_1")

    assert doc["status"] == "failed"
    assert doc["chunks_count"] == 0
    assert doc["processing_error"] == "primary vector store unavailable"
    assert doc["processed_at"] == "2026-05-07T12:00:00+00:00"


def test_delete_document_removes_raw_processed_artifacts_and_chunks(tmp_path):
    raw_key = "documents/biz_1/doc_1.pdf"
    processed_dir = tmp_path / "processed" / "biz_1" / "doc_1"
    raw_file = tmp_path / raw_key
    processed_file = processed_dir / "extracted.md"
    raw_file.parent.mkdir(parents=True)
    processed_dir.mkdir(parents=True)
    raw_file.write_bytes(b"raw")
    processed_file.write_text("parsed", encoding="utf-8")
    repo = FakeDocumentRepository(
        [],
        document={
            "document_id": "doc_1",
            "business_id": "biz_1",
            "storage_key": raw_key,
            "project_id": "proj_1",
        },
    )
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    assert service.delete_document("doc_1", "biz_1") is True
    assert not raw_file.exists()
    assert not processed_dir.exists()
    assert repo.deleted_chunks == [("doc_1", "biz_1")]
    assert repo.deleted_documents == [("doc_1", "biz_1")]
    assert repo.timestamp_updates == [("proj_1", "biz_1")]
