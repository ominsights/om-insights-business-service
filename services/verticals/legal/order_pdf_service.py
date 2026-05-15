"""Provider court-order PDF download orchestration for legal matters."""

from __future__ import annotations

import json
import re
import threading
from base64 import b64decode
from binascii import Error as Base64DecodeError
from datetime import datetime, timezone
from ipaddress import ip_address
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx
from shared_layer.logging import StructuredLogger

from config.settings import Settings
from models.verticals.legal import (
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalOrderPdfStatus,
)
from repositories.verticals.legal.repositories import (
    LegalActionLedgerRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.document_processing_trigger import trigger_document_processing
from services.verticals.legal.policies.provider_identity import (
    provider_filename_key,
    strip_cnr_filename_prefix,
)

logger = StructuredLogger.get_logger("business-service")
_sqs_client: Any | None = None
_local_order_pdf_upload_lock = threading.Lock()

ORDER_PDF_SQS_MESSAGE_SCHEMA_VERSION = "1.0.0"
ORDER_PDF_SQS_MESSAGE_SHAPE: dict[str, Any] = {
    "schema_version": "1.0.0",
    "action": "download_legal_order_pdf",
    "business_id": "<business_id>",
    "matter_id": "<matter_id>",
    "project_id": "<project_id>",
    "order_id": "<provider_order_id>",
    "order_date": "<YYYY-MM-DD>",
    "filename": "<provider_order_filename.pdf>",
    "order_url": "<provider_presigned_pdf_url_or_null>",
    "user_id": "<requesting_user_id_or_null>",
    "order_md_endpoint": "/api/partner/case/<cnr>/order-md/<filename>",
    "metadata": {
        "document_type": "court_order",
        "matter_id": "<matter_id>",
        "project_id": "<project_id>",
        "source": "provider_auto_download",
    },
    "idempotency_key": "legal-order-pdf:<business_id>:<project_id>:<order_id>",
}


def _get_sqs_client(region_name: str):
    global _sqs_client
    if _sqs_client is None:
        import boto3

        _sqs_client = boto3.client("sqs", region_name=region_name)
    return _sqs_client


class LegalOrderPdfDownloadService:
    """Downloads provider order PDFs into the matter-owned project.

    Local/dev uses a daemon thread to keep CNR confirmation fast. Production
    enqueues a dedicated SQS/Lambda worker message because Lambda request
    lifetimes cannot safely own fire-and-forget threads.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        document_service: Any,
        matter_repository: LegalMatterRepository,
        timeline_repository: LegalTimelineRepository,
        action_repository: LegalActionLedgerRepository,
    ) -> None:
        self.settings = settings
        self.document_service = document_service
        self.matter_repository = matter_repository
        self.timeline_repository = timeline_repository
        self.action_repository = action_repository

    def dispatch_order_pdf_downloads(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str | None,
        orders: list[dict[str, Any]],
        user_id: str | None = None,
    ) -> None:
        """Schedule available provider PDF URLs without blocking confirm/refresh."""
        if not project_id or not orders:
            return

        existing_by_order_id = self._existing_order_actions_by_id(
            business_id=business_id,
            matter_id=matter_id,
        )

        # Also check if the project already has documents for these orders.
        # This handles duplicate dispatches/re-confirm flows without storing
        # the same court order PDF twice.
        existing_project_docs = self._existing_project_order_docs(
            business_id=business_id,
            project_id=project_id,
        )
        matter = self.matter_repository.find_by_id(business_id, matter_id) or {}

        for order in self._dedupe_orders(orders):
            order_id = self._order_identity(order)
            if not order_id:
                logger.warning(
                    "Skipping legal order PDF without stable provider identity",
                    component="LegalOrderPdfDownloadService",
                    operation="dispatch_order_pdf_downloads",
                    business_id=business_id,
                    matter_id=matter_id,
                )
                continue

            existing = existing_by_order_id.get(order_id) or {}
            existing_status = existing.get("source_order_pdf_status")
            if (
                existing.get("source_order_document_id")
                or existing_status == LegalOrderPdfStatus.downloaded.value
            ):
                continue
            if existing_status == LegalOrderPdfStatus.downloading.value:
                if not self._download_claim_is_stale(existing):
                    continue
                self.action_repository.set_order_pdf_status(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_order_id=order_id,
                    pdf_status=LegalOrderPdfStatus.pending.value,
                    download_error="Previous download attempt did not finish; retrying",
                    set_attempted=False,
                )

            # Check if the project already has this order's document.
            existing_doc_id = self._find_existing_order_document_id(
                existing_project_docs,
                order=order,
                order_id=order_id,
                matter=matter,
            )
            if existing_doc_id:
                # Document already exists in project — just link it to this matter without re-downloading
                self._link_existing_order_document(
                    business_id=business_id,
                    matter_id=matter_id,
                    order_id=order_id,
                    order=order,
                    document_id=existing_doc_id,
                )
                continue

            if not self._has_download_source(order, matter=matter):
                self.action_repository.set_order_pdf_status(
                    business_id=business_id,
                    matter_id=matter_id,
                    source_order_id=order_id,
                    pdf_status=LegalOrderPdfStatus.unavailable.value,
                    download_error="Provider did not return a downloadable PDF source",
                )
                continue

            attempted_at = datetime.now(timezone.utc)
            if self.settings.is_production:
                self._queue_order_pdf_download(
                    business_id=business_id,
                    matter_id=matter_id,
                    project_id=project_id,
                    order_id=order_id,
                    order=order,
                    user_id=user_id,
                    attempted_at=attempted_at,
                )
                continue

            claimed = self.action_repository.claim_order_pdf_download(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                attempted_at=attempted_at,
            )
            if not claimed:
                continue
            thread = threading.Thread(
                target=self._download_and_store_order_pdf,
                kwargs={
                    "business_id": business_id,
                    "matter_id": matter_id,
                    "project_id": project_id,
                    "order": dict(order),
                    "order_id": order_id,
                    "user_id": user_id,
                    "attempted_at": attempted_at,
                },
                daemon=True,
            )
            thread.start()

    def process_order_pdf_download_message(self, message: dict[str, Any]) -> None:
        """Process one production SQS order-PDF download message."""
        if message.get("action") != "download_legal_order_pdf":
            raise ValueError("Unsupported legal order PDF worker action")

        business_id = self._required_message_string(message, "business_id")
        matter_id = self._required_message_string(message, "matter_id")
        project_id = self._required_message_string(message, "project_id")
        order_id = self._required_message_string(message, "order_id")
        user_id = str(message.get("user_id") or "").strip() or None
        order = self._order_from_download_message(message, order_id=order_id)

        matter = self.matter_repository.find_by_id(business_id, matter_id)
        if not matter:
            logger.warning(
                "Skipping legal order PDF worker message because matter no longer exists",
                component="LegalOrderPdfDownloadService",
                operation="process_order_pdf_download_message",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
            )
            return

        existing = (
            self._existing_order_actions_by_id(
                business_id=business_id,
                matter_id=matter_id,
            ).get(order_id)
            or {}
        )
        if (
            existing.get("source_order_document_id")
            or existing.get("source_order_pdf_status")
            == LegalOrderPdfStatus.downloaded.value
        ):
            return

        attempted_at = datetime.now(timezone.utc)
        if (
            existing.get("source_order_pdf_status")
            != LegalOrderPdfStatus.downloading.value
        ):
            claimed = self.action_repository.claim_order_pdf_download(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                attempted_at=attempted_at,
            )
            if not claimed:
                return
        else:
            attempted_at = (
                self._coerce_datetime(
                    existing.get("source_order_download_attempted_at")
                )
                or attempted_at
            )

        self._download_and_store_order_pdf(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            order=order,
            order_id=order_id,
            user_id=user_id,
            attempted_at=attempted_at,
        )

    def _download_and_store_order_pdf(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order: dict[str, Any],
        order_id: str,
        user_id: str | None,
        attempted_at: datetime,
    ) -> None:
        try:
            with _local_order_pdf_upload_lock:
                matter = self.matter_repository.find_by_id(business_id, matter_id) or {}
                existing_doc_id = self._find_existing_order_document_id(
                    self._existing_project_order_docs(
                        business_id=business_id, project_id=project_id
                    ),
                    order=order,
                    order_id=order_id,
                    matter=matter,
                )
                if existing_doc_id:
                    self._link_existing_order_document(
                        business_id=business_id,
                        matter_id=matter_id,
                        order_id=order_id,
                        order=order,
                        document_id=existing_doc_id,
                    )
                    return
                content = self._download_order_pdf(order, matter=matter)
                filename = self._order_filename(order, order_id)
                result = self.document_service.upload_document(
                    business_id=business_id,
                    filename=filename,
                    content=content,
                    mime_type="application/pdf",
                    project_id=project_id,
                    metadata=self._order_document_metadata(
                        matter=matter,
                        matter_id=matter_id,
                        project_id=project_id,
                        order=order,
                        order_id=order_id,
                    ),
                )
            document_id = result["document_id"]
            self.matter_repository.append_document_link(
                business_id,
                matter_id,
                LegalMatterDocumentLink(
                    document_id=document_id,
                    role=LegalMatterDocumentRole.order,
                ),
            )
            self.timeline_repository.link_document_to_order(
                business_id=business_id,
                matter_id=matter_id,
                document_id=document_id,
                order_id=order_id,
                order_date=order.get("order_date"),
            )
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=LegalOrderPdfStatus.downloaded.value,
                document_id=document_id,
                attempted_at=attempted_at,
            )
            self._trigger_processing(
                business_id=business_id,
                matter_id=matter_id,
                matter=matter,
                project_id=project_id,
                document_id=document_id,
                filename=filename,
                file_size=len(content),
                user_id=user_id,
                order=order,
                order_id=order_id,
            )
            logger.info(
                "Downloaded legal order PDF into matter project",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order_id=order_id,
                document_id=document_id,
            )
        except (
            Exception
        ) as exc:  # noqa: BLE001 - boundary logs and records provider/runtime failure.
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=self._failure_status(exc).value,
                download_error=self._error_message(exc),
                attempted_at=attempted_at,
            )
            logger.warning(
                "Legal order PDF download failed",
                component="LegalOrderPdfDownloadService",
                operation="download_order_pdf",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                error=str(exc),
            )

    def _dedupe_orders(self, orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep one provider order per stable identity before queueing downloads."""
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for order in orders:
            order_id = self._order_identity(order)
            provider_filename = self._provider_order_filename(order)
            keys: set[str] = set()
            if order_id:
                keys.add(f"source_order_id:{order_id.strip().lower()}")
            if provider_filename:
                keys.add(f"source_order_filename:{provider_filename.strip().lower()}")
                keys.update(self._filename_dedup_keys(provider_filename))
            if keys and keys & seen:
                continue
            seen.update(keys)
            deduped.append(order)
        return deduped

    def _download_order_pdf(
        self, order: dict[str, Any], *, matter: dict[str, Any]
    ) -> bytes:
        """Download order PDF using the provider's documented order-md endpoint.

        Primary path: order-md endpoint (₹1.25/call, reliable, returns pdfBase64).
        Fallback: direct order_url download (only if order-md is unavailable).

        The order_url field from case detail responses is NOT confirmed to be a
        free downloadable link from eCourtsIndia. The documented and predictable
        way to get order PDFs is through the order-md endpoint.
        """
        cnr_number = str(matter.get("cnr_number") or "").strip()
        filename = self._provider_order_filename(order)

        # Primary: use the documented order-md endpoint (predictable, paid)
        if cnr_number and filename:
            return self._download_order_markdown_pdf(
                cnr_number=cnr_number, filename=filename
            )

        # Fallback: attempt direct URL only if order-md is not possible
        order_url = str(order.get("order_url") or "").strip()
        if order_url:
            return self._download_pdf(order_url)

        raise ValueError(
            "Provider did not return a downloadable PDF source (no filename for order-md and no order_url)"
        )

    def _download_pdf(self, order_url: str) -> bytes:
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
            raise ValueError(
                "Provider PDF URL timed out before download completed"
            ) from exc
        except httpx.RequestError as exc:
            raise ValueError("Provider PDF URL could not be downloaded") from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(
                f"Provider PDF URL returned HTTP {response.status_code}"
            ) from exc
        content = response.content
        max_bytes = self.settings.max_file_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise ValueError(
                f"Provider PDF exceeds {self.settings.max_file_size_mb}MB limit"
            )
        if b"%PDF" not in content[:1024]:
            content_type = response.headers.get("content-type")
            if content_type:
                raise ValueError(
                    f"Provider returned non-PDF content ({content_type}; URL may have expired)"
                )
            raise ValueError("Provider returned non-PDF content; URL may have expired")
        return content

    def _download_order_markdown_pdf(self, *, cnr_number: str, filename: str) -> bytes:
        safe_cnr = quote(cnr_number.strip().upper(), safe="")
        safe_filename = quote(self._validate_provider_filename(filename), safe="")
        url = urljoin(
            f"{self.settings.legal_ecourts_india_base_url.rstrip('/')}/",
            f"api/partner/case/{safe_cnr}/order-md/{safe_filename}",
        )
        try:
            response = self._get_pdf_url(
                url,
                include_provider_auth=True,
                timeout=self.settings.legal_order_pdf_conversion_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise ValueError(
                "Provider order markdown PDF conversion timed out"
            ) from exc
        except httpx.RequestError as exc:
            raise ValueError(
                "Provider order markdown PDF could not be downloaded"
            ) from exc
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ValueError(
                f"Provider order markdown PDF returned HTTP {response.status_code}"
            ) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise ValueError(
                "Provider order markdown PDF response was unreadable"
            ) from exc
        data = payload.get("data") if isinstance(payload, dict) else None
        pdf_base64 = data.get("pdfBase64") if isinstance(data, dict) else None
        if not isinstance(pdf_base64, str) or not pdf_base64.strip():
            raise ValueError(
                "Provider order markdown PDF response did not include pdfBase64"
            )
        try:
            content = b64decode(pdf_base64, validate=True)
        except (Base64DecodeError, ValueError) as exc:
            raise ValueError(
                "Provider order markdown PDF response contained invalid pdfBase64"
            ) from exc
        max_bytes = self.settings.max_file_size_mb * 1024 * 1024
        if len(content) > max_bytes:
            raise ValueError(
                f"Provider order markdown PDF exceeds {self.settings.max_file_size_mb}MB limit"
            )
        if b"%PDF" not in content[:1024]:
            raise ValueError(
                "Provider order markdown PDF response did not decode to a PDF"
            )
        return content

    def _absolute_order_url(self, order_url: str) -> str:
        raw_url = str(order_url or "").strip()
        if not raw_url:
            raise ValueError("Provider did not return a PDF URL")
        parsed = urlparse(raw_url)
        if parsed.scheme and parsed.netloc:
            resolved_url = raw_url
        else:
            base_url = self.settings.legal_ecourts_india_base_url.rstrip("/")
            resolved_url = urljoin(f"{base_url}/", raw_url.lstrip("/"))
        self._validate_download_url(resolved_url)
        return resolved_url

    def _validate_download_url(self, order_url: str) -> None:
        parsed = urlparse(order_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Provider PDF URL uses an unsupported scheme")
        if parsed.username or parsed.password:
            raise ValueError("Provider PDF URL must not include credentials")
        host = (parsed.hostname or "").lower()
        if not host:
            raise ValueError("Provider PDF URL is missing a host")
        if host == "localhost" or host.endswith(".local"):
            raise ValueError("Provider PDF URL points to an untrusted host")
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
            raise ValueError("Provider PDF URL points to an untrusted host")

        provider_host = (
            urlparse(self.settings.legal_ecourts_india_base_url).hostname or ""
        ).lower()
        if provider_host and host == provider_host:
            return
        if self._is_presigned_url(order_url):
            return
        raise ValueError("Provider PDF URL host is not trusted")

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
        params: dict[str, Any] = {}
        if include_provider_auth:
            token = self.settings.legal_ecourts_india_api_token
            auth_mode = self.settings.legal_ecourts_india_auth_mode.strip().lower()
            if token and auth_mode == "bearer":
                headers["Authorization"] = f"Bearer {token}"
            elif token and auth_mode == "header":
                headers["X-API-Key"] = str(token)
            elif token and auth_mode == "query_param":
                params[self.settings.legal_ecourts_india_api_key_query_param] = token
        return httpx.get(
            order_url,
            headers=headers,
            params=params,
            follow_redirects=True,
            timeout=timeout or self.settings.legal_ecourts_india_timeout_seconds,
        )

    def _can_retry_with_provider_auth(self, order_url: str) -> bool:
        if self._is_presigned_url(order_url):
            return False
        provider_host = urlparse(self.settings.legal_ecourts_india_base_url).netloc
        order_host = urlparse(order_url).netloc
        return bool(provider_host and order_host and provider_host == order_host)

    def _is_presigned_url(self, order_url: str) -> bool:
        parsed = urlparse(order_url)
        query = {key.lower() for key in parse_qs(parsed.query)}
        if {"x-amz-signature", "x-amz-credential"} & query:
            return True
        return "amazonaws.com" in parsed.netloc.lower() and bool(parsed.query)

    def _trigger_processing(
        self,
        *,
        business_id: str,
        matter_id: str,
        matter: dict[str, Any],
        project_id: str,
        document_id: str,
        filename: str,
        file_size: int,
        user_id: str | None,
        order: dict[str, Any],
        order_id: str,
    ) -> None:
        file_ext = filename.rsplit(".", 1)[-1] if "." in filename else "pdf"
        trigger_document_processing(
            {
                "document_id": document_id,
                "user_id": user_id or "system:legal-provider",
                "business_id": business_id,
                "filename": filename,
                "mime_type": "application/pdf",
                "storage_key": f"documents/{business_id}/{document_id}.{file_ext}",
                "file_size": file_size,
                "vertical": "legal",
                "metadata": self._order_document_metadata(
                    matter=matter,
                    matter_id=matter_id,
                    project_id=project_id,
                    order=order,
                    order_id=order_id,
                ),
            }
        )

    def _queue_order_pdf_download(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
        user_id: str | None,
        attempted_at: datetime,
    ) -> None:
        if not self.settings.legal_order_pdf_download_queue_url:
            self._record_production_queue_gap(
                business_id=business_id,
                matter_id=matter_id,
                project_id=project_id,
                order_id=order_id,
                order=order,
            )
            return

        claimed = self.action_repository.claim_order_pdf_download(
            business_id=business_id,
            matter_id=matter_id,
            source_order_id=order_id,
            attempted_at=attempted_at,
        )
        if not claimed:
            return

        message = self._order_pdf_download_message(
            business_id=business_id,
            matter_id=matter_id,
            project_id=project_id,
            order_id=order_id,
            order=order,
            user_id=user_id,
        )
        try:
            _get_sqs_client(self.settings.aws_region).send_message(
                QueueUrl=self.settings.legal_order_pdf_download_queue_url,
                MessageBody=json.dumps(message, sort_keys=True),
                MessageGroupId=f"legal-order-pdf:{business_id}:{matter_id}",
                MessageDeduplicationId=message["idempotency_key"],
            )
            logger.info(
                "Queued legal order PDF download",
                component="LegalOrderPdfDownloadService",
                operation="queue_order_pdf_download",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
            )
        except Exception as exc:  # noqa: BLE001 - SQS boundary records retryable state.
            self.action_repository.set_order_pdf_status(
                business_id=business_id,
                matter_id=matter_id,
                source_order_id=order_id,
                pdf_status=LegalOrderPdfStatus.failed.value,
                download_error=f"Could not queue order PDF download: {self._error_message(exc)}",
                attempted_at=attempted_at,
            )
            logger.warning(
                "Could not queue legal order PDF download",
                component="LegalOrderPdfDownloadService",
                operation="queue_order_pdf_download",
                business_id=business_id,
                matter_id=matter_id,
                order_id=order_id,
                error=str(exc),
            )

    def _record_production_queue_gap(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
    ) -> None:
        self.action_repository.set_order_pdf_status(
            business_id=business_id,
            matter_id=matter_id,
            source_order_id=order_id,
            pdf_status=LegalOrderPdfStatus.pending.value,
            attempted_at=datetime.now(timezone.utc),
            set_attempted=False,
        )
        message_shape = {
            **ORDER_PDF_SQS_MESSAGE_SHAPE,
            "business_id": business_id,
            "matter_id": matter_id,
            "project_id": project_id,
            "order_id": order_id,
            "order_date": order.get("order_date"),
            "filename": self._order_filename(order, order_id),
            "order_url": "<redacted-provider-presigned-url-or-null>",
            "order_md_endpoint": "/api/partner/case/<cnr>/order-md/<filename>",
            "idempotency_key": f"legal-order-pdf:{business_id}:{project_id}:{order_id}",
        }
        logger.warning(
            "Production legal order PDF download worker is not wired yet",
            component="LegalOrderPdfDownloadService",
            operation="dispatch_order_pdf_downloads",
            business_id=business_id,
            matter_id=matter_id,
            order_id=order_id,
            sqs_message_shape=message_shape,
        )

    def _order_pdf_download_message(
        self,
        *,
        business_id: str,
        matter_id: str,
        project_id: str,
        order_id: str,
        order: dict[str, Any],
        user_id: str | None,
    ) -> dict[str, Any]:
        provider_filename = self._provider_order_filename(order)
        return {
            "schema_version": ORDER_PDF_SQS_MESSAGE_SCHEMA_VERSION,
            "action": "download_legal_order_pdf",
            "business_id": business_id,
            "matter_id": matter_id,
            "project_id": project_id,
            "order_id": order_id,
            "order_date": order.get("order_date"),
            "filename": provider_filename,
            "order_number": order.get("order_number"),
            "order_url": order.get("order_url"),
            "title": order.get("title"),
            "source_ref": order.get("source_ref"),
            "user_id": user_id,
            "metadata": {
                "document_type": "court_order",
                "matter_id": matter_id,
                "project_id": project_id,
                "source": "provider_auto_download",
            },
            "idempotency_key": f"legal-order-pdf:{business_id}:{project_id}:{order_id}",
        }

    def _order_from_download_message(
        self, message: dict[str, Any], *, order_id: str
    ) -> dict[str, Any]:
        return {
            "order_id": order_id,
            "order_date": message.get("order_date"),
            "order_number": message.get("order_number"),
            "filename": message.get("filename"),
            "order_url": message.get("order_url"),
            "title": message.get("title"),
            "source_ref": message.get("source_ref"),
        }

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal order PDF worker message missing {key}")
        return value

    def _download_claim_is_stale(self, existing: dict[str, Any]) -> bool:
        attempted_at = self._coerce_datetime(
            existing.get("source_order_download_attempted_at")
        )
        if not attempted_at:
            return False
        age_seconds = (datetime.now(timezone.utc) - attempted_at).total_seconds()
        return age_seconds > 15 * 60

    def _coerce_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, str) and value.strip():
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        return None

    def _existing_order_actions_by_id(
        self,
        *,
        business_id: str,
        matter_id: str,
    ) -> dict[str, dict[str, Any]]:
        if hasattr(self.action_repository, "list_order_actions_by_matter"):
            actions = self.action_repository.list_order_actions_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        else:
            actions = self.action_repository.list_by_matter(
                business_id=business_id,
                matter_id=matter_id,
            )
        return {
            str(action.get("source_order_id")): action
            for action in actions
            if action.get("source_order_id")
        }

    def _existing_project_order_docs(
        self,
        *,
        business_id: str,
        project_id: str,
    ) -> dict[str, str]:
        """Check if the project already has order documents.

        Returns a dict of stable order-document dedup keys -> document_id.
        Metadata keys are preferred for new documents; filename keys preserve
        compatibility with older provider order PDFs already in the project.
        """
        try:
            if hasattr(self.document_service, "list_project_documents"):
                docs = self.document_service.list_project_documents(
                    business_id=business_id, project_id=project_id
                )
            else:
                return {}
            result: dict[str, str] = {}
            for doc in docs:
                doc_id = doc.get("document_id") or doc.get("_id")
                if not doc_id:
                    continue
                for key in self._document_dedup_keys(doc):
                    result[key] = str(doc_id)
            return result
        except (
            Exception
        ) as exc:  # noqa: BLE001 - dedup is best-effort; download path still validates.
            logger.warning(
                "Could not inspect existing project order documents for dedup",
                component="LegalOrderPdfDownloadService",
                operation="existing_project_order_docs",
                business_id=business_id,
                project_id=project_id,
                error=str(exc),
            )
            return {}

    def _find_existing_order_document_id(
        self,
        existing_docs: dict[str, str],
        *,
        order: dict[str, Any],
        order_id: str,
        matter: dict[str, Any],
    ) -> str | None:
        for key in self._order_dedup_keys(
            order=order, order_id=order_id, matter=matter
        ):
            document_id = existing_docs.get(key)
            if document_id:
                return document_id
        return None

    def _order_document_metadata(
        self,
        *,
        matter: dict[str, Any],
        matter_id: str,
        project_id: str,
        order: dict[str, Any],
        order_id: str,
    ) -> dict[str, Any]:
        provider_filename = self._provider_order_filename(order)
        return {
            "document_type": "court_order",
            "matter_id": matter_id,
            "matter_title": matter.get("title"),
            "matter_cnr_number": matter.get("cnr_number"),
            "matter_case_number": matter.get("case_number"),
            "matter_court_name": matter.get("court_name"),
            "project_id": project_id,
            "source": "provider_auto_download",
            "source_provider": "ecourts_india",
            "source_cnr_number": matter.get("cnr_number"),
            "source_order_id": order_id,
            "source_order_filename": provider_filename,
            "source_order_key": self._source_order_key(
                matter=matter, provider_filename=provider_filename
            ),
            "order_date": order.get("order_date"),
            "order_number": order.get("order_number"),
            "source_ref": order.get("source_ref"),
        }

    def _order_dedup_keys(
        self,
        *,
        order: dict[str, Any],
        order_id: str,
        matter: dict[str, Any],
    ) -> set[str]:
        keys: set[str] = set()
        provider_filename = self._provider_order_filename(order)
        source_key = self._source_order_key(
            matter=matter, provider_filename=provider_filename
        )
        if source_key:
            keys.add(f"source_order_key:{source_key}")
        if order_id:
            keys.add(f"source_order_id:{order_id.strip().lower()}")
        if provider_filename:
            keys.add(f"source_order_filename:{provider_filename.lower()}")
            keys.add(f"filename:{provider_filename.lower()}")
        keys.update(self._filename_dedup_keys(self._order_filename(order, order_id)))
        return keys

    def _document_dedup_keys(self, doc: dict[str, Any]) -> set[str]:
        keys: set[str] = set()
        metadata = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
        for metadata_key, prefix in [
            ("source_order_key", "source_order_key"),
            ("source_order_id", "source_order_id"),
            ("source_order_filename", "source_order_filename"),
        ]:
            value = str(metadata.get(metadata_key) or "").strip().lower()
            if value:
                keys.add(f"{prefix}:{value}")
        keys.update(self._filename_dedup_keys(str(doc.get("filename") or "")))
        return keys

    def _filename_dedup_keys(self, filename: str) -> set[str]:
        normalized = str(filename or "").strip().lower()
        if not normalized or not normalized.endswith(".pdf"):
            return set()
        keys = {f"filename:{normalized}"}
        cnr_stripped = provider_filename_key(normalized)
        if cnr_stripped != normalized and cnr_stripped.endswith(".pdf"):
            keys.add(f"filename:{cnr_stripped}")
            keys.add(f"source_order_filename:{cnr_stripped}")
        if "_" in normalized:
            suffix = normalized.rsplit("_", 1)[-1]
            if suffix.endswith(".pdf"):
                keys.add(f"filename:{suffix}")
                keys.add(f"source_order_filename:{suffix}")
        return keys

    def _source_order_key(
        self, *, matter: dict[str, Any], provider_filename: str | None
    ) -> str | None:
        cnr_number = str(matter.get("cnr_number") or "").strip().upper()
        filename = str(provider_filename or "").strip().lower()
        if not cnr_number or not filename:
            return None
        return f"ecourts_india:{cnr_number}:{filename}"

    def _link_existing_order_document(
        self,
        *,
        business_id: str,
        matter_id: str,
        order_id: str,
        order: dict[str, Any],
        document_id: str,
    ) -> None:
        """Link an already-existing project document to the new matter without re-downloading."""
        self.matter_repository.append_document_link(
            business_id,
            matter_id,
            LegalMatterDocumentLink(
                document_id=document_id,
                role=LegalMatterDocumentRole.order,
            ),
        )
        self.timeline_repository.link_document_to_order(
            business_id=business_id,
            matter_id=matter_id,
            document_id=document_id,
            order_id=order_id,
            order_date=order.get("order_date"),
        )
        self.action_repository.set_order_pdf_status(
            business_id=business_id,
            matter_id=matter_id,
            source_order_id=order_id,
            pdf_status=LegalOrderPdfStatus.downloaded.value,
            document_id=document_id,
        )
        logger.info(
            "Linked existing project document to re-imported matter",
            component="LegalOrderPdfDownloadService",
            operation="link_existing_order_document",
            business_id=business_id,
            matter_id=matter_id,
            order_id=order_id,
            document_id=document_id,
        )

    def _order_identity(self, order: dict[str, Any]) -> str | None:
        return (
            str(order.get("order_id") or order.get("source_ref") or "").strip() or None
        )

    def _has_download_source(
        self, order: dict[str, Any], *, matter: dict[str, Any]
    ) -> bool:
        """Check if we have a viable path to download this order's PDF.

        Primary: CNR + filename → order-md endpoint (documented, ₹1.25/call).
        Fallback: direct order_url (unconfirmed reliability from eCourtsIndia).
        """
        cnr_number = str(matter.get("cnr_number") or "").strip()
        if cnr_number and self._provider_order_filename(order):
            return True
        return bool(str(order.get("order_url") or "").strip())

    def _provider_order_filename(self, order: dict[str, Any]) -> str | None:
        """Extract the bare PDF filename for the order-md endpoint.

        The order-md endpoint expects the bare filename (e.g. 'order-1.pdf').
        The adapter stores the bare filename on the order record.
        """
        for value in [
            order.get("filename"),
            order.get("order_filename"),
            order.get("order_id"),
        ]:
            raw_value = str(value or "").strip()
            if not raw_value:
                continue
            path = (
                urlparse(raw_value).path
                if urlparse(raw_value).scheme
                else raw_value.split("?", 1)[0]
            )
            filename = path.rsplit("/", 1)[-1].strip()
            if filename.lower().endswith(".pdf"):
                return self._strip_provider_filename_prefix(filename)
        return None

    def _strip_provider_filename_prefix(self, filename: str) -> str:
        """Return the bare provider order filename expected by order-md."""
        return strip_cnr_filename_prefix(filename)

    def _validate_provider_filename(self, filename: str) -> str:
        bare_filename = str(filename or "").strip()
        if (
            not bare_filename
            or "/" in bare_filename
            or "\\" in bare_filename
            or bare_filename in {".", ".."}
            or not bare_filename.lower().endswith(".pdf")
        ):
            raise ValueError("Provider order filename is not a bare PDF filename")
        return bare_filename

    def _order_filename(self, order: dict[str, Any], order_id: str) -> str:
        """Generate a human-readable filename for the downloaded order PDF.

        Uses the provider filename as the base (since that's what the order-md
        endpoint requires), prefixed with the order date for easy identification.
        """
        provider_filename = self._provider_order_filename(order)
        order_date = str(order.get("order_date") or "").strip()[:10]

        if provider_filename:
            # Provider filename exists — prefix with date for clarity
            # e.g. "order-1.pdf" → "2023-05-04_order-1.pdf"
            if order_date and not provider_filename.startswith(order_date):
                base_name = f"{order_date}_{provider_filename}"
            else:
                base_name = provider_filename
            base_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", base_name).strip(" ._")
            return base_name[:180]

        # No provider filename — build from available metadata
        raw_title = str(order.get("title") or "").strip()
        parts: list[str] = ["Order"]
        if order_date:
            parts.append(order_date)
        generic_titles = {
            "order",
            "court order",
            "interim order",
            "copy of order/copy final order",
        }
        if raw_title and raw_title.lower() not in generic_titles:
            clean_title = re.sub(r"[^A-Za-z0-9 -]+", "", raw_title)[:40].strip()
            if clean_title:
                parts.append(clean_title)
        elif not order_date:
            parts.append(order_id[:20])

        base_name = "-".join(parts)
        base_name = re.sub(r"[^A-Za-z0-9._ -]+", "_", base_name).strip(" ._")
        if not base_name:
            base_name = f"court-order-{order_id}"
        if not base_name.lower().endswith(".pdf"):
            base_name = f"{base_name}.pdf"
        return base_name[:180]

    def _failure_status(self, exc: Exception) -> LegalOrderPdfStatus:
        message = str(exc).lower()
        if "403" in message or "404" in message or "expired" in message:
            return LegalOrderPdfStatus.unavailable
        return LegalOrderPdfStatus.failed

    def _error_message(self, exc: Exception) -> str:
        return str(exc)[:300] or "Order PDF download failed"
