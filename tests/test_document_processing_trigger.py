import json
from types import SimpleNamespace

from services import document_processing_trigger as trigger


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
    monkeypatch.setattr(
        trigger,
        "get_settings",
        lambda: SimpleNamespace(
            is_production=True,
            document_processing_input_queue_url="https://sqs.example/input",
            aws_region="ap-south-1",
            s3_bucket_name="ominsights-documents-prod",
        ),
    )
    monkeypatch.setattr(trigger, "_get_sqs_client", lambda: fake_sqs)

    trigger.trigger_document_processing(_document_meta("doc_1"))
    trigger.trigger_document_processing(_document_meta("doc_2"))

    payloads = [json.loads(message["MessageBody"]) for message in fake_sqs.messages]
    assert [payload["idempotency_key"] for payload in payloads] == ["doc_1:parse", "doc_2:parse"]
    assert payloads[0]["filename"] == payloads[1]["filename"]
    assert payloads[0]["file_size"] == payloads[1]["file_size"]


def test_prod_trigger_requires_queue_url(monkeypatch):
    monkeypatch.setattr(
        trigger,
        "get_settings",
        lambda: SimpleNamespace(
            is_production=True,
            document_processing_input_queue_url=None,
            aws_region="ap-south-1",
            s3_bucket_name="ominsights-documents-prod",
        ),
    )

    try:
        trigger.trigger_document_processing(_document_meta("doc_1"))
    except RuntimeError as exc:
        assert "DOCUMENT_PROCESSING_INPUT_QUEUE_URL" in str(exc)
    else:
        raise AssertionError("Expected missing production queue URL to fail fast")
