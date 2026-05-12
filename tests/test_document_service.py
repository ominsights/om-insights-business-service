from types import SimpleNamespace

import pytest

from services import document_service as document_service_module
from services.document_service import DocumentDeletionCleanupError, DocumentService


class FakeDocumentRepository:
    def __init__(self, chunks, document=None, delete_chunks_error=None):
        self.chunks = chunks
        self.document = document
        self.delete_chunks_error = delete_chunks_error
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
        if self.delete_chunks_error:
            raise self.delete_chunks_error
        return 2

    def delete(self, document_id, business_id):
        self.deleted_documents.append((document_id, business_id))
        return True

    def update_project_timestamp(self, project_id, business_id):
        self.timestamp_updates.append((project_id, business_id))


class FakeS3Paginator:
    def __init__(self, pages_by_prefix):
        self.pages_by_prefix = pages_by_prefix

    def paginate(self, **kwargs):
        return self.pages_by_prefix.get(kwargs["Prefix"], [])


class FakeS3Client:
    def __init__(self, *, version_pages=None, object_pages=None, fail_delete_prefixes=None):
        self.version_pages = version_pages or {}
        self.object_pages = object_pages or {}
        self.fail_delete_prefixes = fail_delete_prefixes or []
        self.delete_objects_calls = []
        self.delete_object_calls = []

    def get_paginator(self, operation_name):
        if operation_name == "list_object_versions":
            return FakeS3Paginator(self.version_pages)
        if operation_name == "list_objects_v2":
            return FakeS3Paginator(self.object_pages)
        raise AssertionError(f"Unexpected paginator: {operation_name}")

    def delete_objects(self, **kwargs):
        objects = kwargs.get("Delete", {}).get("Objects", [])
        for item in objects:
            key = item.get("Key", "")
            if any(key.startswith(prefix) for prefix in self.fail_delete_prefixes):
                raise RuntimeError(f"delete failed for {key}")
        self.delete_objects_calls.append(kwargs)
        return {}

    def delete_object(self, **kwargs):
        self.delete_object_calls.append(kwargs)
        return {}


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
    chunks_file = processed_dir / "chunks.jsonl"
    raw_file.parent.mkdir(parents=True)
    processed_dir.mkdir(parents=True)
    raw_file.write_bytes(b"raw")
    processed_file.write_text("parsed", encoding="utf-8")
    chunks_file.write_text('{"chunk_index":0}\n', encoding="utf-8")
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


def test_delete_document_fails_closed_when_chunk_cleanup_fails(tmp_path):
    raw_key = "documents/biz_1/doc_1.pdf"
    raw_file = tmp_path / raw_key
    raw_file.parent.mkdir(parents=True)
    raw_file.write_bytes(b"raw")
    repo = FakeDocumentRepository(
        [],
        document={
            "document_id": "doc_1",
            "business_id": "biz_1",
            "storage_key": raw_key,
        },
        delete_chunks_error=RuntimeError("mongo unavailable"),
    )
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    with pytest.raises(DocumentDeletionCleanupError):
        service.delete_document("doc_1", "biz_1")

    assert repo.deleted_chunks == [("doc_1", "biz_1")]
    assert repo.deleted_documents == []


def test_delete_document_purges_s3_object_versions(monkeypatch):
    raw_key = "documents/biz_1/doc_1.pdf"
    processed_prefix = "processed/biz_1/doc_1/"
    fake_s3 = FakeS3Client(
        version_pages={
            raw_key: [
                {
                    "Versions": [
                        {"Key": raw_key, "VersionId": "raw-current"},
                        {"Key": raw_key, "VersionId": "raw-old"},
                    ],
                    "DeleteMarkers": [{"Key": raw_key, "VersionId": "raw-marker"}],
                }
            ],
            processed_prefix: [
                {
                    "Versions": [
                        {"Key": f"{processed_prefix}extracted.md", "VersionId": "parsed-v1"},
                        {"Key": f"{processed_prefix}metadata.json", "VersionId": "meta-v1"},
                        {"Key": f"{processed_prefix}chunks.jsonl", "VersionId": "chunks-v1"},
                    ],
                    "DeleteMarkers": [],
                }
            ],
        }
    )
    monkeypatch.setattr(document_service_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
    repo = FakeDocumentRepository(
        [],
        document={
            "document_id": "doc_1",
            "business_id": "biz_1",
            "storage_key": raw_key,
        },
    )
    settings = SimpleNamespace(
        file_storage_type="s3",
        s3_bucket_name="documents-bucket",
        local_upload_dir="/unused",
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    assert service.delete_document("doc_1", "biz_1") is True

    deleted = [
        item
        for call in fake_s3.delete_objects_calls
        for item in call["Delete"]["Objects"]
    ]
    assert {"Key": raw_key, "VersionId": "raw-current"} in deleted
    assert {"Key": raw_key, "VersionId": "raw-old"} in deleted
    assert {"Key": raw_key, "VersionId": "raw-marker"} in deleted
    assert {"Key": f"{processed_prefix}chunks.jsonl", "VersionId": "chunks-v1"} in deleted
    assert fake_s3.delete_object_calls == []


def test_delete_document_fails_closed_when_raw_s3_cleanup_fails(monkeypatch):
    raw_key = "documents/biz_1/doc_1.pdf"
    fake_s3 = FakeS3Client(
        version_pages={
            raw_key: [{"Versions": [{"Key": raw_key, "VersionId": "raw-current"}], "DeleteMarkers": []}],
        },
        fail_delete_prefixes=[raw_key],
    )
    monkeypatch.setattr(document_service_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
    repo = FakeDocumentRepository(
        [],
        document={"document_id": "doc_1", "business_id": "biz_1", "storage_key": raw_key},
    )
    settings = SimpleNamespace(
        file_storage_type="s3",
        s3_bucket_name="documents-bucket",
        local_upload_dir="/unused",
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    with pytest.raises(DocumentDeletionCleanupError):
        service.delete_document("doc_1", "biz_1")

    assert repo.deleted_chunks == []
    assert repo.deleted_documents == []


def test_delete_document_fails_closed_when_processed_s3_cleanup_fails(monkeypatch):
    raw_key = "documents/biz_1/doc_1.pdf"
    processed_prefix = "processed/biz_1/doc_1/"
    fake_s3 = FakeS3Client(
        version_pages={
            raw_key: [{"Versions": [{"Key": raw_key, "VersionId": "raw-current"}], "DeleteMarkers": []}],
            processed_prefix: [
                {
                    "Versions": [{"Key": f"{processed_prefix}chunks.jsonl", "VersionId": "chunks-v1"}],
                    "DeleteMarkers": [],
                }
            ],
        },
        fail_delete_prefixes=[processed_prefix],
    )
    monkeypatch.setattr(document_service_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
    repo = FakeDocumentRepository(
        [],
        document={"document_id": "doc_1", "business_id": "biz_1", "storage_key": raw_key},
    )
    settings = SimpleNamespace(
        file_storage_type="s3",
        s3_bucket_name="documents-bucket",
        local_upload_dir="/unused",
        aws_region="us-east-1",
    )
    service = DocumentService(repo, settings)

    with pytest.raises(DocumentDeletionCleanupError):
        service.delete_document("doc_1", "biz_1")

    assert repo.deleted_chunks == []
    assert repo.deleted_documents == []
