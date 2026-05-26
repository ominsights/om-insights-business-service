from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v1.owner_workspace.documents import document_routes as user_routes
from services.documents.document_service import DocumentDeletionCleanupError


class FakeDocumentService:
    def __init__(self, *, upload_error=None, cleanup_error=None, idempotent_replay=False, replay_status="uploaded"):
        self.upload_error = upload_error
        self.cleanup_error = cleanup_error
        self.idempotent_replay = idempotent_replay
        self.replay_status = replay_status
        self.upload_calls = []
        self.delete_calls = []
        self.mark_processing_calls = []

    def upload_document(self, **kwargs):
        self.upload_calls.append(kwargs)
        if self.upload_error:
            raise self.upload_error
        return {
            "document_id": "doc_1",
            "filename": kwargs["filename"],
            "status": self.replay_status if self.idempotent_replay else "uploaded",
            "storage_key": "documents/biz_1/doc_1.txt",
            "idempotent_replay": self.idempotent_replay,
        }

    def mark_processing_started(self, document_id, business_id):
        self.mark_processing_calls.append((document_id, business_id))
        return True

    def delete_document(self, document_id, business_id):
        self.delete_calls.append((document_id, business_id))
        if self.cleanup_error:
            raise self.cleanup_error
        return True


class FakeProjectService:
    def get_default_project_id(self, business_id):
        return "project_general"

    def create_default_project(self, business_id):
        return {"project_id": "project_general"}


class FakeProcessingTriggerService:
    def __init__(self, *, error=None):
        self.error = error
        self.calls = []

    def trigger_document_processing(self, payload):
        self.calls.append(payload)
        if self.error:
            raise self.error


def build_client(monkeypatch, document_service, processing_trigger=None):
    app = FastAPI()
    app.include_router(user_routes.router)
    processing_trigger = processing_trigger or FakeProcessingTriggerService()
    app.dependency_overrides[user_routes.get_current_user] = lambda: {
        "sub": "user_1",
        "business_id": "biz_1",
        "role": "owner",
        "vertical": "all",
    }
    app.dependency_overrides[user_routes.get_document_service] = lambda: document_service
    app.dependency_overrides[user_routes.get_project_service] = lambda: FakeProjectService()
    app.dependency_overrides[user_routes.get_document_processing_trigger_service] = lambda: processing_trigger
    monkeypatch.setattr(user_routes, "check_entitlement", lambda **_kwargs: None)
    monkeypatch.setattr(user_routes, "get_settings", lambda: SimpleNamespace(max_file_size_mb=10))
    return TestClient(app)


def test_upload_trigger_failure_cleans_up_created_document(monkeypatch):
    document_service = FakeDocumentService()
    processing_trigger = FakeProcessingTriggerService(error=RuntimeError("sqs unavailable"))
    usage_calls = []

    monkeypatch.setattr(
        user_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "PROCESSING_TRIGGER_FAILED"
    assert processing_trigger.calls[0]["document_id"] == "doc_1"
    assert document_service.delete_calls == [("doc_1", "biz_1")]
    assert usage_calls == []


def test_upload_trigger_failure_still_returns_error_when_cleanup_fails(monkeypatch):
    document_service = FakeDocumentService(cleanup_error=RuntimeError("cleanup failed"))
    processing_trigger = FakeProcessingTriggerService(error=RuntimeError("sqs unavailable"))
    monkeypatch.setattr(user_routes, "record_entitled_usage", lambda **_kwargs: None)
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "PROCESSING_TRIGGER_FAILED"
    assert document_service.delete_calls == [("doc_1", "biz_1")]


def test_upload_usage_recording_failure_does_not_fail_successful_upload(monkeypatch):
    document_service = FakeDocumentService()
    processing_trigger = FakeProcessingTriggerService()

    monkeypatch.setattr(
        user_routes,
        "record_entitled_usage",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("usage write failed")),
    )
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 201
    assert response.json()["success"] is True
    assert response.json()["data"]["document_id"] == "doc_1"
    assert response.json()["data"]["status"] == "processing"
    assert document_service.mark_processing_calls == [("doc_1", "biz_1")]
    assert processing_trigger.calls[0]["document_id"] == "doc_1"
    assert document_service.delete_calls == []


def test_upload_idempotent_replay_skips_processing_and_usage(monkeypatch):
    document_service = FakeDocumentService(idempotent_replay=True, replay_status="processing")
    processing_trigger = FakeProcessingTriggerService()
    usage_calls = []

    monkeypatch.setattr(
        user_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 201
    assert response.json()["success"] is True
    assert response.json()["data"]["idempotent_replay"] is True
    assert processing_trigger.calls == []
    assert document_service.mark_processing_calls == []
    assert usage_calls == []


def test_upload_idempotent_replay_retries_stale_upload_without_usage(monkeypatch):
    document_service = FakeDocumentService(idempotent_replay=True, replay_status="uploaded")
    processing_trigger = FakeProcessingTriggerService()
    usage_calls = []

    monkeypatch.setattr(
        user_routes,
        "record_entitled_usage",
        lambda **kwargs: usage_calls.append(kwargs),
    )
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 201
    assert response.json()["success"] is True
    assert response.json()["data"]["idempotent_replay"] is True
    assert response.json()["data"]["status"] == "processing"
    assert document_service.mark_processing_calls == [("doc_1", "biz_1")]
    assert processing_trigger.calls[0]["document_id"] == "doc_1"
    assert usage_calls == []


def test_upload_storage_failure_does_not_trigger_processing(monkeypatch):
    document_service = FakeDocumentService(upload_error=RuntimeError("storage failed"))
    processing_trigger = FakeProcessingTriggerService()

    monkeypatch.setattr(user_routes, "record_entitled_usage", lambda **_kwargs: None)
    client = build_client(monkeypatch, document_service, processing_trigger)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("contract.txt", b"contract text", "text/plain")},
    )

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "UPLOAD_FAILED"
    assert processing_trigger.calls == []
    assert document_service.delete_calls == []


def test_upload_size_limit_uses_settings(monkeypatch):
    document_service = FakeDocumentService()
    client = build_client(monkeypatch, document_service)
    monkeypatch.setattr(user_routes, "get_settings", lambda: SimpleNamespace(max_file_size_mb=1))

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("large.txt", b"x" * (1024 * 1024 + 1), "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "FILE_TOO_LARGE",
        "message": "File size exceeds 1MB limit",
    }
    assert document_service.upload_calls == []


def test_upload_rejects_empty_file_before_storage(monkeypatch):
    document_service = FakeDocumentService()
    client = build_client(monkeypatch, document_service)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("empty.txt", b"", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "EMPTY_FILE",
        "message": "Uploaded file is empty",
    }
    assert document_service.upload_calls == []


def test_upload_rejects_whitespace_only_text_before_storage(monkeypatch):
    document_service = FakeDocumentService()
    client = build_client(monkeypatch, document_service)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("empty.txt", b" \n\t ", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "EMPTY_FILE",
        "message": "Uploaded file is empty",
    }
    assert document_service.upload_calls == []


def test_upload_rejects_legacy_doc_until_secure_parser_support_exists(monkeypatch):
    document_service = FakeDocumentService()
    client = build_client(monkeypatch, document_service)

    response = client.post(
        "/businesses/me/documents",
        files={"file": ("legacy.doc", b"legacy word bytes", "application/msword")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == {
        "code": "INVALID_FILE_TYPE",
        "message": "Only PDF, DOCX, and TXT files are supported",
    }
    assert document_service.upload_calls == []


def test_delete_document_cleanup_failure_returns_500(monkeypatch):
    document_service = FakeDocumentService(cleanup_error=DocumentDeletionCleanupError("chunks remain searchable"))
    client = build_client(monkeypatch, document_service)

    response = client.delete("/businesses/me/documents/doc_1")

    assert response.status_code == 500
    assert response.json()["detail"] == {
        "code": "DELETE_CLEANUP_FAILED",
        "message": "Document could not be fully deleted. Please retry or contact support.",
    }
    assert document_service.delete_calls == [("doc_1", "biz_1")]
