"""File Processing outbound adapter.

Business Service owns document metadata; File Processing owns parsing and chunk
publication. This adapter is the only place that knows whether the handoff is
SQS in deployed environments or HTTP in local development.
"""

from __future__ import annotations

import json
from time import perf_counter

import boto3
import httpx
from shared_layer.logging import StructuredLogger

from config.settings import Settings
from services.common.observability import duration_ms
from services.documents.ports import (
    DocumentProcessingMessage,
    FileProcessingHandoffPort,
)

logger = StructuredLogger.get_logger("file-processing-adapter")


class FileProcessingAdapterError(RuntimeError):
    """Raised when a critical document-processing handoff cannot be started."""


class FileProcessingAdapter(FileProcessingHandoffPort):
    """Adapter for queueing or locally invoking File Processing."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._sqs_client = None

    def trigger_processing(self, message: DocumentProcessingMessage) -> None:
        """Start processing or fail explicitly so callers can roll back metadata."""
        queue_url = self._settings.document_processing_input_queue_url
        if getattr(self._settings, "is_local_development", False) and not queue_url:
            self._post_local_processing(message)
            return
        self._send_sqs_message(message)

    def _send_sqs_message(self, message: DocumentProcessingMessage) -> None:
        queue_url = self._settings.document_processing_input_queue_url
        if not queue_url:
            raise FileProcessingAdapterError(
                "DOCUMENT_PROCESSING_INPUT_QUEUE_URL is required outside local-only development"
            )
        if self._sqs_client is None:
            self._sqs_client = boto3.client("sqs", region_name=self._settings.aws_region)
        started_at = perf_counter()
        try:
            self._sqs_client.send_message(
                QueueUrl=queue_url,
                MessageBody=json.dumps(message.as_worker_payload()),
            )
        except Exception as exc:  # noqa: BLE001 - adapter boundary wraps provider failures.
            logger.warning(
                "Document processing queue handoff failed",
                component="FileProcessingAdapter",
                operation="trigger_processing",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                queue_name=self._queue_name(queue_url),
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise FileProcessingAdapterError("File Processing queue handoff failed") from exc
        logger.info(
            "Document queued for processing",
            component="FileProcessingAdapter",
            operation="trigger_processing",
            document_id=message.document_id,
            business_id=message.business_id,
            vertical=message.vertical,
            queue_name=self._queue_name(queue_url),
            duration_ms=duration_ms(started_at),
        )

    def _post_local_processing(self, message: DocumentProcessingMessage) -> None:
        local_url = getattr(
            self._settings,
            "file_processing_local_process_url",
            "http://localhost:8002/process",
        )
        started_at = perf_counter()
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
                raise FileProcessingAdapterError(f"File Processing returned status {response.status_code}")
            logger.info(
                "Local File Processing handoff completed",
                component="FileProcessingAdapter",
                operation="trigger_processing",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                duration_ms=duration_ms(started_at),
            )
        except httpx.ConnectError as exc:
            logger.warning(
                "Local File Processing service is not reachable",
                component="FileProcessingAdapter",
                operation="trigger_processing",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise FileProcessingAdapterError("File Processing local service is not reachable") from exc
        except httpx.RequestError as exc:
            logger.warning(
                "Local File Processing handoff failed",
                component="FileProcessingAdapter",
                operation="trigger_processing",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise FileProcessingAdapterError("File Processing handoff failed") from exc

    @staticmethod
    def _queue_name(queue_url: str) -> str:
        return queue_url.rstrip("/").rsplit("/", 1)[-1]
