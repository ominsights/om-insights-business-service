"""File Processing outbound adapter.

Business Service owns document metadata; File Processing owns parsing and chunk
publication. This adapter is the only place that knows whether the handoff is
SQS in deployed environments or HTTP in local development.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import boto3
import httpx
from shared_layer.logging import StructuredLogger

from config.settings import Settings

logger = StructuredLogger.get_logger("file-processing-adapter")


class FileProcessingAdapterError(RuntimeError):
    """Raised when a critical document-processing handoff cannot be started."""


@dataclass(frozen=True)
class DocumentProcessingMessage:
    """Canonical BS -> FP processing handoff payload."""

    document_id: str
    user_id: str
    business_id: str
    filename: str
    mime_type: str
    storage_key: str
    file_size: int
    action: str = "parse"
    vertical: str = "all"
    s3_bucket: str | None = None
    metadata: dict[str, Any] | None = None
    processing_mode: str = "default"

    @classmethod
    def from_meta(cls, document_meta: dict[str, Any], *, default_bucket: str) -> "DocumentProcessingMessage":
        """Build a typed message from legacy dict metadata."""
        return cls(
            document_id=str(document_meta["document_id"]),
            user_id=str(document_meta["user_id"]),
            business_id=str(document_meta["business_id"]),
            filename=str(document_meta["filename"]),
            mime_type=str(document_meta["mime_type"]),
            storage_key=str(document_meta["storage_key"]),
            file_size=int(document_meta["file_size"]),
            action=str(document_meta.get("action") or "parse"),
            vertical=str(document_meta.get("vertical") or "all"),
            s3_bucket=document_meta.get("s3_bucket") or default_bucket,
            metadata=document_meta.get("metadata"),
            processing_mode=str(document_meta.get("processing_mode") or "default"),
        )

    @property
    def idempotency_key(self) -> str:
        """Document/action identity lets same-name uploads process independently."""
        return f"{self.document_id}:{self.action}"

    def as_worker_payload(self) -> dict[str, Any]:
        """Payload consumed by File Processing workers."""
        return {
            "schema_version": "1.0.0",
            "action": self.action,
            "document_id": self.document_id,
            "user_id": self.user_id,
            "business_id": self.business_id,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "s3_bucket": self.s3_bucket,
            "s3_key": self.storage_key,
            "file_size": self.file_size,
            "vertical": self.vertical,
            "metadata": self.metadata,
            "processing_mode": self.processing_mode,
            "idempotency_key": self.idempotency_key,
        }


class FileProcessingAdapter:
    """Adapter for queueing or locally invoking File Processing."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._sqs_client = None

    def trigger_processing(self, message: DocumentProcessingMessage) -> None:
        """Start processing or fail explicitly so callers can roll back metadata."""
        if self._settings.is_production:
            self._send_sqs_message(message)
            return
        self._post_local_processing(message)

    def _send_sqs_message(self, message: DocumentProcessingMessage) -> None:
        queue_url = self._settings.document_processing_input_queue_url
        if not queue_url:
            raise FileProcessingAdapterError(
                "DOCUMENT_PROCESSING_INPUT_QUEUE_URL is required in production"
            )
        if self._sqs_client is None:
            self._sqs_client = boto3.client("sqs", region_name=self._settings.aws_region)
        self._sqs_client.send_message(
            QueueUrl=queue_url,
            MessageBody=json.dumps(message.as_worker_payload()),
        )
        logger.info(
            "Document queued for processing",
            document_id=message.document_id,
            business_id=message.business_id,
            queue_url=queue_url,
        )

    def _post_local_processing(self, message: DocumentProcessingMessage) -> None:
        local_url = getattr(
            self._settings,
            "file_processing_local_process_url",
            "http://localhost:8002/process",
        )
        try:
            response = httpx.post(
                local_url,
                json=message.as_worker_payload(),
                timeout=getattr(
                    self._settings,
                    "file_processing_local_timeout_seconds",
                    300,
                ),
            )
            if response.status_code != 200:
                raise FileProcessingAdapterError(
                    f"File Processing returned status {response.status_code}"
                )
            logger.info(
                "Local File Processing handoff completed",
                document_id=message.document_id,
                business_id=message.business_id,
            )
        except httpx.ConnectError as exc:
            raise FileProcessingAdapterError(
                "File Processing local service is not reachable"
            ) from exc
        except httpx.RequestError as exc:
            raise FileProcessingAdapterError("File Processing handoff failed") from exc

