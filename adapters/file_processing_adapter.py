"""File Processing outbound adapter.

Business Service owns document metadata; File Processing owns parsing and chunk
publication. This adapter is the only place that knows whether the handoff is
SQS in deployed environments or HTTP in local development.
"""

from __future__ import annotations

import json
import threading
from time import perf_counter
from urllib.parse import urlsplit, urlunsplit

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
        if self._settings.is_local_development and not queue_url:
            if self._settings.file_processing_local_async_handoff:
                self._post_local_processing_async(message)
                return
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
        local_url = self._settings.file_processing_local_process_url
        started_at = perf_counter()
        try:
            response = httpx.post(
                local_url,
                json=message.as_worker_payload(),
                timeout=self._settings.file_processing_local_timeout_seconds,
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

    def _post_local_processing_async(self, message: DocumentProcessingMessage) -> None:
        """Submit local File Processing without blocking the browser upload response."""

        self._ensure_local_processing_available(message)
        thread = threading.Thread(
            target=self._post_local_processing_in_background,
            args=(message,),
            daemon=True,
            name=f"fp-local-{message.document_id}",
        )
        thread.start()
        logger.info(
            "Local File Processing handoff started asynchronously",
            component="FileProcessingAdapter",
            operation="trigger_processing",
            document_id=message.document_id,
            business_id=message.business_id,
            vertical=message.vertical,
        )

    def _post_local_processing_in_background(self, message: DocumentProcessingMessage) -> None:
        try:
            self._post_local_processing(message)
        except Exception as exc:  # noqa: BLE001 - local background boundary logs sanitized failure.
            logger.warning(
                "Local File Processing background handoff failed",
                component="FileProcessingAdapter",
                operation="trigger_processing_background",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                error_type=exc.__class__.__name__,
            )

    def _ensure_local_processing_available(self, message: DocumentProcessingMessage) -> None:
        """Fail fast when the local FP service is down before accepting upload state."""

        health_url = self._local_health_url()
        timeout_seconds = min(float(getattr(self._settings, "file_processing_local_timeout_seconds", 2.0)), 2.0)
        started_at = perf_counter()
        try:
            response = httpx.get(health_url, timeout=timeout_seconds)
            if response.status_code != 200:
                raise FileProcessingAdapterError(f"File Processing health returned status {response.status_code}")
        except httpx.RequestError as exc:
            logger.warning(
                "Local File Processing health check failed",
                component="FileProcessingAdapter",
                operation="trigger_processing_health_check",
                document_id=message.document_id,
                business_id=message.business_id,
                vertical=message.vertical,
                duration_ms=duration_ms(started_at),
                error_type=exc.__class__.__name__,
            )
            raise FileProcessingAdapterError("File Processing local service is not reachable") from exc

    def _local_health_url(self) -> str:
        parsed = urlsplit(str(self._settings.file_processing_local_process_url))
        return urlunsplit((parsed.scheme, parsed.netloc, "/health", "", ""))

    @staticmethod
    def _queue_name(queue_url: str) -> str:
        return queue_url.rstrip("/").rsplit("/", 1)[-1]
