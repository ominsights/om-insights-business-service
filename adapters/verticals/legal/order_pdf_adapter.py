"""Outbound transport adapter for Legal court-order PDF downloads.

Legal services decide product behavior: pending/downloaded/failed status,
dedupe, retry windows, and matter/project linking. This adapter owns the raw
provider/SQS transport details: HTTP requests, provider auth headers, binary
PDF validation, and SQS message submission.
"""

from __future__ import annotations

import json
from base64 import b64decode
from binascii import Error as Base64DecodeError
from ipaddress import ip_address
from time import perf_counter
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx
from shared_layer.logging import StructuredLogger

from services.common.observability import duration_ms, log_fingerprint
from services.verticals.legal.config import LegalVerticalSettings

logger = StructuredLogger.get_logger("business-service.legal-order-pdf-transport")


class LegalOrderPdfTransportError(ValueError):
    """Expected safe failure from the Legal order-PDF transport boundary."""


class LegalOrderPdfTransportAdapter:
    """Transport boundary for eCourts order PDFs and worker queue messages."""

    def __init__(self, settings: LegalVerticalSettings):
        self._settings = settings
        self._sqs_client: Any | None = None

    def download_direct_pdf(self, order_url: str) -> bytes:
        """Download and validate a provider direct/presigned PDF URL."""
        download_url = self._absolute_order_url(order_url)
        try:
            response = self._get_pdf_url(download_url, include_provider_auth=False)
            if response.status_code in {
                401,
                403,
                404,
            } and self._can_retry_with_provider_auth(download_url):
                response = self._get_pdf_url(download_url, include_provider_auth=True)
        except httpx.TimeoutException as exc:
            raise LegalOrderPdfTransportError("Provider PDF URL timed out before download completed") from exc
        except httpx.RequestError as exc:
            raise LegalOrderPdfTransportError("Provider PDF URL could not be downloaded") from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LegalOrderPdfTransportError(f"Provider PDF URL returned HTTP {response.status_code}") from exc
        content = response.content
        self._validate_pdf_size(content, label="Provider PDF")
        if b"%PDF" not in content[:1024]:
            content_type = response.headers.get("content-type")
            if content_type:
                raise LegalOrderPdfTransportError(
                    f"Provider returned non-PDF content ({content_type}; URL may have expired)"
                )
            raise LegalOrderPdfTransportError("Provider returned non-PDF content; URL may have expired")
        return content

    def download_order_markdown_pdf(self, *, cnr_number: str, filename: str) -> bytes:
        """Download the provider order-md PDF generated for a CNR/order file."""
        safe_cnr = quote(cnr_number.strip().upper(), safe="")
        safe_filename = quote(self._validate_provider_filename(filename), safe="")
        url = urljoin(
            f"{self._settings.ecourts_india_base_url.rstrip('/')}/",
            f"api/partner/case/{safe_cnr}/order-md/{safe_filename}",
        )
        try:
            response = self._get_pdf_url(
                url,
                include_provider_auth=True,
                timeout=self._settings.order_pdf_conversion_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise LegalOrderPdfTransportError("Provider order markdown PDF conversion timed out") from exc
        except httpx.RequestError as exc:
            raise LegalOrderPdfTransportError("Provider order markdown PDF could not be downloaded") from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise LegalOrderPdfTransportError(
                f"Provider order markdown PDF returned HTTP {response.status_code}"
            ) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise LegalOrderPdfTransportError("Provider order markdown PDF response was unreadable") from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        pdf_base64 = data.get("pdfBase64") if isinstance(data, dict) else None
        if not isinstance(pdf_base64, str) or not pdf_base64.strip():
            raise LegalOrderPdfTransportError("Provider order markdown PDF response did not include pdfBase64")
        try:
            content = b64decode(pdf_base64, validate=True)
        except (Base64DecodeError, ValueError) as exc:
            raise LegalOrderPdfTransportError(
                "Provider order markdown PDF response contained invalid pdfBase64"
            ) from exc
        self._validate_pdf_size(content, label="Provider order markdown PDF")
        if b"%PDF" not in content[:1024]:
            raise LegalOrderPdfTransportError("Provider order markdown PDF response did not decode to a PDF")
        return content

    def send_download_message(
        self,
        *,
        queue_url: str,
        message: dict[str, Any],
        message_group_id: str,
        deduplication_id: str,
    ) -> None:
        """Send one production worker message to the Legal order-PDF FIFO queue."""
        body = json.dumps(message, sort_keys=True)
        started_at = perf_counter()
        try:
            self._get_sqs_client().send_message(
                QueueUrl=queue_url,
                MessageBody=body,
                MessageGroupId=message_group_id,
                MessageDeduplicationId=deduplication_id,
            )
        except Exception as exc:  # noqa: BLE001 - adapter boundary adds transport context.
            logger.warning(
                "Legal order PDF queue send failed",
                component="LegalOrderPdfTransportAdapter",
                operation="send_download_message",
                queue_name=self._queue_name(queue_url),
                business_id=message.get("business_id"),
                matter_id=message.get("matter_id"),
                order_id=message.get("order_id"),
                body_bytes=len(body.encode("utf-8")),
                duration_ms=duration_ms(started_at),
                deduplication_id_hash=log_fingerprint(deduplication_id),
                error_type=exc.__class__.__name__,
            )
            raise

    @staticmethod
    def _queue_name(queue_url: str) -> str:
        return str(queue_url).rstrip("/").rsplit("/", 1)[-1]

    def _get_sqs_client(self):
        if self._sqs_client is None:
            import boto3

            self._sqs_client = boto3.client("sqs", region_name=self._settings.aws_region)
        return self._sqs_client

    def _absolute_order_url(self, order_url: str) -> str:
        raw_url = str(order_url or "").strip()
        if not raw_url:
            raise LegalOrderPdfTransportError("Provider did not return a PDF URL")
        parsed = urlparse(raw_url)
        if parsed.scheme and parsed.netloc:
            resolved_url = raw_url
        else:
            base_url = self._settings.ecourts_india_base_url.rstrip("/")
            resolved_url = urljoin(f"{base_url}/", raw_url.lstrip("/"))
        self._validate_download_url(resolved_url)
        return resolved_url

    def _validate_download_url(self, order_url: str) -> None:
        parsed = urlparse(order_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise LegalOrderPdfTransportError("Provider PDF URL uses an unsupported scheme")
        if parsed.username or parsed.password:
            raise LegalOrderPdfTransportError("Provider PDF URL must not include credentials")
        host = (parsed.hostname or "").lower()
        if not host:
            raise LegalOrderPdfTransportError("Provider PDF URL is missing a host")
        if host == "localhost" or host.endswith(".local"):
            raise LegalOrderPdfTransportError("Provider PDF URL points to an untrusted host")
        try:
            parsed_ip = ip_address(host)
        except ValueError:
            parsed_ip = None
        if parsed_ip and (
            parsed_ip.is_private
            or parsed_ip.is_loopback
            or parsed_ip.is_link_local
            or parsed_ip.is_multicast
            or parsed_ip.is_unspecified
        ):
            raise LegalOrderPdfTransportError("Provider PDF URL points to an untrusted host")

        provider_host = (urlparse(self._settings.ecourts_india_base_url).hostname or "").lower()
        if provider_host and host == provider_host:
            return
        if self._is_presigned_url(order_url):
            return
        raise LegalOrderPdfTransportError("Provider PDF URL host is not trusted")

    def _get_pdf_url(
        self,
        order_url: str,
        *,
        include_provider_auth: bool,
        timeout: float | None = None,
    ) -> httpx.Response:
        headers = {
            "Accept": "application/pdf,application/octet-stream,*/*",
            "User-Agent": "OmInsights/1.0 legal-order-pdf-downloader",
        }
        current_url = order_url
        timeout_value = timeout or self._settings.ecourts_india_timeout_seconds
        for _redirect_count in range(4):
            self._validate_download_url(current_url)
            request_headers = dict(headers)
            params: dict[str, Any] = {}
            if include_provider_auth and self._is_provider_url(current_url):
                token = self._settings.ecourts_india_api_token
                auth_mode = self._settings.ecourts_india_auth_mode.strip().lower()
                if token and auth_mode == "bearer":
                    request_headers["Authorization"] = f"Bearer {token}"
                elif token and auth_mode == "header":
                    request_headers["X-API-Key"] = str(token)
                elif token and auth_mode == "query_param":
                    params[self._settings.ecourts_india_api_key_query_param] = token
            response = httpx.get(
                current_url,
                headers=request_headers,
                params=params,
                follow_redirects=False,
                timeout=timeout_value,
            )
            if response.status_code not in {301, 302, 303, 307, 308}:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            current_url = urljoin(current_url, location)
        raise LegalOrderPdfTransportError("Provider PDF URL redirected too many times")

    def _can_retry_with_provider_auth(self, order_url: str) -> bool:
        if self._is_presigned_url(order_url):
            return False
        return self._is_provider_url(order_url)

    def _is_presigned_url(self, order_url: str) -> bool:
        parsed = urlparse(order_url)
        host = (parsed.hostname or "").lower()
        if not self._host_is_trusted_presigned_host(host):
            return False
        query = {key.lower() for key in parse_qs(parsed.query)}
        return bool({"x-amz-signature", "x-amz-credential", "x-amz-algorithm"} & query)

    def _is_provider_url(self, order_url: str) -> bool:
        provider_host = (urlparse(self._settings.ecourts_india_base_url).hostname or "").lower()
        order_host = (urlparse(order_url).hostname or "").lower()
        return bool(provider_host and order_host and provider_host == order_host)

    def _host_is_trusted_presigned_host(self, host: str) -> bool:
        for trusted in self._settings.trusted_order_pdf_presigned_hosts:
            if host == trusted or host.endswith(f".{trusted}"):
                return True
        return False

    def _validate_provider_filename(self, filename: str) -> str:
        bare_filename = str(filename or "").strip()
        if (
            not bare_filename
            or "/" in bare_filename
            or "\\" in bare_filename
            or bare_filename in {".", ".."}
            or not bare_filename.lower().endswith(".pdf")
        ):
            raise LegalOrderPdfTransportError("Provider order filename is not a bare PDF filename")
        return bare_filename

    def _validate_pdf_size(self, content: bytes, *, label: str) -> None:
        max_bytes = self._settings.max_file_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise LegalOrderPdfTransportError(f"{label} exceeds {self._settings.max_file_size_mb}MB limit")
