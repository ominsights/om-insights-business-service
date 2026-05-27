from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from adapters import document_storage_adapter as storage_adapter_module
from adapters.document_storage_adapter import DocumentStorageAdapter
from services.documents.document_service import (
    DocumentDeletionCleanupError,
    DocumentService,
)


class FakeDocumentRepository:
    def __init__(self, chunks, document=None, delete_chunks_error=None, duplicate=None):
        self.chunks = chunks
        self.document = document
        self.duplicate = duplicate
        self.delete_chunks_error = delete_chunks_error
        self.inserted_documents = []
        self.deleted_documents = []
        self.deleted_chunks = []
        self.mark_processing_calls = []
        self.timestamp_updates = []

    def insert(self, document):
        self.inserted_documents.append(document)
        self.document = document

    def find_recent_duplicate_upload(self, **_kwargs):
        return self.duplicate

    def find_by_id(self, document_id, business_id):
        if self.document:
            if self.document["document_id"] == document_id and self.document["business_id"] == business_id:
                return self.document
            return None
        if document_id == "doc_1" and business_id == "biz_1":
            return {"document_id": document_id, "business_id": business_id}
        return None

    def find_by_business(self, business_id, page=1, page_size=20):
        if self.document and self.document.get("business_id") == business_id:
            return [self.document], 1
        return [], 0

    def mark_processing_started(self, document_id, business_id):
        self.mark_processing_calls.append((document_id, business_id))
        if (
            self.document
            and self.document["document_id"] == document_id
            and self.document["business_id"] == business_id
        ):
            self.document["status"] = "processing"
            self.document["processing_error"] = None
            return True
        return document_id == "doc_1" and business_id == "biz_1"

    def find_chunks_by_document(self, document_id, business_id):
        chunks = [
            chunk
            for chunk in self.chunks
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


class MissingObjectS3Client:
    def get_object(self, **_kwargs):
        raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")


def _document_service(repo, settings):
    """Build DocumentService with the real storage adapter boundary."""
    return DocumentService(
        repo,
        settings,
        storage_adapter=DocumentStorageAdapter(settings),
    )


def test_storage_read_text_returns_none_for_missing_s3_object():
    settings = SimpleNamespace(
        file_storage_type="s3",
        s3_bucket_name="bucket",
        aws_region="us-east-1",
    )
    adapter = DocumentStorageAdapter(settings)
    adapter._s3_client = MissingObjectS3Client()

    assert adapter.read_text("processed/biz_1/doc_1/parsed.txt") is None


def test_storage_rejects_local_path_traversal(tmp_path):
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    adapter = DocumentStorageAdapter(settings)

    with pytest.raises(storage_adapter_module.DocumentStorageAdapterError):
        adapter.upload_raw("../escape.txt", b"x", "text/plain")


def test_get_parsed_content_falls_back_to_tenant_scoped_chunks(tmp_path):
    repo = FakeDocumentRepository(
        [
            {"document_id": "doc_1", "business_id": "other_biz", "chunk_index": 0, "content": "wrong tenant"},
            {"document_id": "doc_1", "business_id": "biz_1", "chunk_index": 1, "content": "second chunk"},
            {"document_id": "doc_1", "business_id": "biz_1", "chunk_index": 0, "content": "first chunk"},
        ]
    )
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
    )
    service = _document_service(repo, settings)

    assert service.get_parsed_content("doc_1", "biz_1") == "first chunk\n\nsecond chunk"
    assert service.get_parsed_content("doc_1", "other_biz") is None


def test_upload_document_rejects_content_over_service_limit(tmp_path):
    repo = FakeDocumentRepository([])
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
        max_file_size_mb=1,
        document_upload_idempotency_window_minutes=10,
    )
    service = _document_service(repo, settings)

    with pytest.raises(ValueError) as exc:
        service.upload_document(
            business_id="biz_1",
            filename="large.txt",
            content=b"x" * (1024 * 1024 + 1),
            mime_type="text/plain",
        )

    assert "File size exceeds 1MB limit" in str(exc.value)
    assert repo.inserted_documents == []


def test_upload_document_replays_recent_duplicate_without_storage_write(tmp_path):
    duplicate = {
        "document_id": "doc_existing",
        "business_id": "biz_1",
        "filename": "contract.txt",
        "storage_key": "documents/biz_1/doc_existing.txt",
        "content_sha256": "existing-hash",
        "url": "/uploads/doc_existing",
        "size_bytes": 13,
    }
    repo = FakeDocumentRepository([], duplicate=duplicate)
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
        max_file_size_mb=1,
        document_upload_idempotency_window_minutes=10,
    )
    service = _document_service(repo, settings)

    result = service.upload_document(
        business_id="biz_1",
        filename="contract.txt",
        content=b"contract text",
        mime_type="text/plain",
    )

    assert result["document_id"] == "doc_existing"
    assert result["idempotent_replay"] is True
    assert repo.inserted_documents == []
    assert not (tmp_path / "documents").exists()


def test_upload_document_stores_content_hash_and_storage_key(tmp_path):
    repo = FakeDocumentRepository([])
    settings = SimpleNamespace(
        file_storage_type="local",
        local_upload_dir=str(tmp_path),
        aws_region="us-east-1",
        max_file_size_mb=1,
        document_upload_idempotency_window_minutes=10,
    )
    service = _document_service(repo, settings)

    result = service.upload_document(
        business_id="biz_1",
        filename="contract.txt",
        content=b"contract text",
        mime_type="text/plain",
        project_id="proj_1",
    )

    assert result["document_id"].startswith("doc_")
    assert result["storage_key"].startswith("documents/biz_1/")
    assert result["content_sha256"]
    assert result["idempotent_replay"] is False
    assert repo.inserted_documents[0]["content_sha256"] == result["content_sha256"]
    assert repo.timestamp_updates == [("proj_1", "biz_1")]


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
    service = _document_service(repo, settings)

    doc = service.get_document("doc_1", "biz_1")

    assert doc["status"] == "failed"
    assert doc["chunks_count"] == 0
    assert doc["processing_error"] == "primary vector store unavailable"
    assert doc["processed_at"] == "2026-05-07T12:00:00+00:00"


def test_list_documents_returns_processing_error_for_failed_upload(tmp_path):
    repo = FakeDocumentRepository(
        [],
        document={
            "document_id": "doc_1",
            "business_id": "biz_1",
            "filename": "scan.pdf",
            "status": "failed",
            "processing_error": "Parser returned empty text",
        },
    )
    service = _document_service(
        repo,
        SimpleNamespace(file_storage_type="local", local_upload_dir=str(tmp_path)),
    )

    result = service.list_documents("biz_1")

    assert result["documents"][0]["status"] == "failed"
    assert result["documents"][0]["processing_error"] == "Parser returned empty text"


def test_mark_processing_started_updates_owned_document_state(tmp_path):
    document = {
        "document_id": "doc_1",
        "business_id": "biz_1",
        "status": "failed",
        "processing_error": "previous handoff failed",
    }
    repo = FakeDocumentRepository([], document=document)
    service = _document_service(
        repo,
        SimpleNamespace(file_storage_type="local", local_upload_dir=str(tmp_path)),
    )

    assert service.mark_processing_started("doc_1", "biz_1") is True

    assert repo.mark_processing_calls == [("doc_1", "biz_1")]
    assert document["status"] == "processing"
    assert document["processing_error"] is None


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
    service = _document_service(repo, settings)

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
    service = _document_service(repo, settings)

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
    monkeypatch.setattr(storage_adapter_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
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
    service = _document_service(repo, settings)

    assert service.delete_document("doc_1", "biz_1") is True

    deleted = [item for call in fake_s3.delete_objects_calls for item in call["Delete"]["Objects"]]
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
    monkeypatch.setattr(storage_adapter_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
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
    service = _document_service(repo, settings)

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
    monkeypatch.setattr(storage_adapter_module.boto3, "client", lambda *_args, **_kwargs: fake_s3)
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
    service = _document_service(repo, settings)

    with pytest.raises(DocumentDeletionCleanupError):
        service.delete_document("doc_1", "biz_1")

    assert repo.deleted_chunks == []
    assert repo.deleted_documents == []
