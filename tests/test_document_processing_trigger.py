import json
from types import SimpleNamespace

from adapters import file_processing_adapter
from adapters.file_processing_adapter import FileProcessingAdapter
from services.documents.processing_trigger import DocumentProcessingTriggerService


class FakeSqsClient:
    def __init__(self):
        self.messages = []

    def send_message(self, **kwargs):
        self.messages.append(kwargs)
        return {"MessageId": f"msg-{len(self.messages)}"}


def _document_meta(document_id: str, *, filename: str = "contract.pdf", file_size: int = 1234):
    return {
        "document_id": document_id,
        "user_id": "user_1",
        "business_id": "biz_1",
        "filename": filename,
        "mime_type": "application/pdf",
        "storage_key": f"documents/biz_1/{document_id}.pdf",
        "file_size": file_size,
        "action": "parse",
        "vertical": "all",
    }


def test_prod_trigger_uses_document_action_idempotency_key(monkeypatch):
    """Same-name/same-size uploads must still produce distinct FIFO dedup keys."""
    fake_sqs = FakeSqsClient()
    settings = SimpleNamespace(
        is_production=True,
        is_local_development=False,
        document_processing_input_queue_url="https://sqs.example/input",
        aws_region="ap-south-1",
        s3_bucket_name="ominsights-documents-prod",
    )
    monkeypatch.setattr(file_processing_adapter.boto3, "client", lambda *_args, **_kwargs: fake_sqs)
    service = DocumentProcessingTriggerService(
        FileProcessingAdapter(settings),
        default_bucket=settings.s3_bucket_name,
    )

    service.trigger_document_processing(_document_meta("doc_1"))
    service.trigger_document_processing(_document_meta("doc_2"))

    payloads = [json.loads(message["MessageBody"]) for message in fake_sqs.messages]
    assert [payload["idempotency_key"] for payload in payloads] == ["doc_1:parse", "doc_2:parse"]
    assert payloads[0]["filename"] == payloads[1]["filename"]
    assert payloads[0]["file_size"] == payloads[1]["file_size"]


def test_staging_trigger_uses_sqs_instead_of_local_http(monkeypatch):
    fake_sqs = FakeSqsClient()
    settings = SimpleNamespace(
        is_production=False,
        is_local_development=False,
        document_processing_input_queue_url="https://sqs.example/staging-input",
        aws_region="ap-south-1",
        s3_bucket_name="ominsights-documents-stage",
    )
    monkeypatch.setattr(file_processing_adapter.boto3, "client", lambda *_args, **_kwargs: fake_sqs)
    service = DocumentProcessingTriggerService(
        FileProcessingAdapter(settings),
        default_bucket=settings.s3_bucket_name,
    )

    service.trigger_document_processing(_document_meta("doc_stage"))

    payload = json.loads(fake_sqs.messages[0]["MessageBody"])
    assert payload["document_id"] == "doc_stage"
    assert payload["s3_bucket"] == "ominsights-documents-stage"


def test_prod_trigger_requires_queue_url(monkeypatch):
    settings = SimpleNamespace(
        is_production=True,
        is_local_development=False,
        document_processing_input_queue_url=None,
        aws_region="ap-south-1",
        s3_bucket_name="ominsights-documents-prod",
    )
    service = DocumentProcessingTriggerService(
        FileProcessingAdapter(settings),
        default_bucket=settings.s3_bucket_name,
    )

    try:
        service.trigger_document_processing(_document_meta("doc_1"))
    except RuntimeError as exc:
        assert "DOCUMENT_PROCESSING_INPUT_QUEUE_URL" in str(exc)
    else:
        raise AssertionError("Expected missing production queue URL to fail fast")
