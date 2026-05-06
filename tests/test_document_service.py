from types import SimpleNamespace

from services.document_service import DocumentService


class FakeDocumentRepository:
    def __init__(self, chunks):
        self.chunks = chunks

    def find_by_id(self, document_id, business_id):
        if document_id == "doc_1" and business_id == "biz_1":
            return {"document_id": document_id, "business_id": business_id}
        return None

    def find_chunks_by_document(self, document_id, business_id):
        chunks = [
            chunk for chunk in self.chunks
            if chunk["document_id"] == document_id and chunk["business_id"] == business_id
        ]
        return sorted(chunks, key=lambda chunk: chunk["chunk_index"])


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
