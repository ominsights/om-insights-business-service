"""eCourts order normalization.

This mixin owns order-file merging, order identity, safe provider order URLs,
and order-only timeline event support. It has no HTTP download behavior.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urljoin, urlparse

from models.verticals.legal import (
    LegalChangeSignalDraft,
    LegalCourtOrderDraft,
    LegalMatterImportDraft,
    LegalProviderTrustState,
)
from services.verticals.legal.policies.provider_identity import (
    provider_filename_key,
    strip_cnr_filename_prefix,
)


class EcourtsIndiaOrderMixin:
    """Order methods used by the eCourts normalizer."""

    def _orders(self, data: dict[str, Any]) -> list[LegalCourtOrderDraft]:
        raw_orders: list[tuple[str, int, dict[str, Any]]] = []
        for key in ("judgmentOrders", "interimOrders", "orders", "orderDetails"):
            value = data.get(key)
            if isinstance(value, list):
                raw_orders.extend((key, index, item) for index, item in enumerate(value) if isinstance(item, dict))

        # The provider's files.files section contains enriched versions of the same
        # orders (with markdown content and CNR-prefixed filenames). Merge this data
        # INTO the existing orders rather than creating duplicates.
        files_by_base_name: dict[str, tuple[int, dict[str, Any]]] = {}
        if isinstance(data.get("files"), dict) and isinstance(data["files"].get("files"), list):
            for file_index, file_item in enumerate(data["files"]["files"]):
                if not isinstance(file_item, dict):
                    continue
                pdf_file = self._string(file_item.get("pdfFile"))
                if pdf_file:
                    # Strip CNR prefix to get the base order filename
                    # e.g. "APGU000054682016-order-1.pdf" → "order-1.pdf"
                    base_name = self._strip_cnr_prefix(pdf_file)
                    files_by_base_name[base_name.lower()] = (file_index, file_item)

        if not raw_orders and not files_by_base_name:
            return []

        # If we have NO raw_orders but DO have files, use files as the source
        if not raw_orders and files_by_base_name:
            raw_orders = [
                ("files.files", file_index, file_item) for file_index, file_item in files_by_base_name.values()
            ]

        orders: list[LegalCourtOrderDraft] = []
        seen_order_keys: set[str] = set()
        for index, (source_key, source_index, item) in enumerate(raw_orders):
            source_raw_paths = [
                self._source_raw_path(
                    f"files.files[{source_index}]"
                    if source_key == "files.files"
                    else self._case_data_source_ref(data, source_key, index=source_index)
                )
            ]
            order_url_source = self._first_present(
                item,
                [
                    "orderUrl",
                    "order_url",
                    "orderDetailsUrl",
                    "order_details_url",
                    "downloadUrl",
                    "download_url",
                    "pdfUrl",
                    "pdf_url",
                    "pdfFile",
                    "url",
                ],
            )
            order_url = self._safe_order_url(order_url_source)

            # Extract filename from this order entry
            filename = self._order_filename(item, order_url_source)
            if filename:
                filename = self._strip_cnr_prefix(filename)

            # Try to merge enriched data from files.files section
            if filename and filename.lower() in files_by_base_name:
                file_index, enriched = files_by_base_name[filename.lower()]
                source_raw_paths.append(self._source_raw_path(f"files.files[{file_index}]"))
                # Merge markdown content from the enriched version
                if not item.get("markdownContent") and enriched.get("markdownContent"):
                    item = {**item, "markdownContent": enriched["markdownContent"]}
                # Keep the bare filename (e.g. "order-1.pdf") — that's what the
                # order-md endpoint expects. Do NOT use the CNR-prefixed version.

            # Extract a stable order_id — prefer explicit ID fields
            order_id = self._string(
                self._first_present(
                    item,
                    ["orderId", "order_id", "id", "orderNumber", "order_number"],
                )
            )
            if not order_id:
                order_id = filename or str(index)

            # Deduplicate by base filename (strip CNR prefix for comparison)
            dedup_key = provider_filename_key(filename or order_id)
            if dedup_key in seen_order_keys:
                continue
            seen_order_keys.add(dedup_key)

            text = self._first_present(item, ["markdownContent", "markdown", "text", "orderText"])
            order_date = self._order_date(item, text)

            orders.append(
                LegalCourtOrderDraft(
                    provider=self.PROVIDER,
                    order_id=order_id,
                    order_date=order_date,
                    title=self._string(self._first_present(item, ["title", "orderType", "description"])),
                    filename=filename,
                    order_url=order_url,
                    text_available=bool(text),
                    text_excerpt=self._excerpt(text),
                    markdown_available=bool(self._first_present(item, ["markdownContent", "markdown"])),
                    source_ref=f"orders[{index}]",
                    source_raw_path=next((path for path in source_raw_paths if path), None),
                    source_raw_paths=[path for path in source_raw_paths if path],
                    source_raw_keys=list(item.keys()),
                    source_value_excerpt=self._excerpt(text)
                    or self._string(self._first_present(item, ["title", "orderType", "description"]))
                    or filename,
                    trust_state=LegalProviderTrustState.ai_extracted_needs_review,
                )
            )
        return orders

    def _order_date(self, item: dict[str, Any], text: Any) -> str | None:
        explicit = self._string(self._first_present(item, ["orderDate", "order_date", "date"]))
        if explicit:
            return explicit
        return self._order_date_from_text(text)

    def _order_date_from_text(self, text: Any) -> str | None:
        source = self._string(text)
        if not source:
            return None
        for pattern in (
            r"(?im)^\s*Date\s*[:\-]\s*(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})\b",
            r"(?im)^\s*Date\s*[:\-]\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\b",
        ):
            match = re.search(pattern, source)
            if not match:
                continue
            parsed = self._parse_provider_date(match.group(1))
            if parsed:
                return parsed.date().isoformat()
        return None

    def _strip_cnr_prefix(self, filename: str) -> str:
        """Strip CNR number prefix from provider filenames.

        eCourtsIndia returns files with CNR-prefixed names like
        'APGU000054682016-order-1.pdf'. Strip the prefix to get the base
        order filename 'order-1.pdf' for dedup comparison.
        """
        return strip_cnr_filename_prefix(filename)

    def _change_signals(
        self,
        matter: LegalMatterImportDraft,
        orders: list[LegalCourtOrderDraft],
    ) -> list[LegalChangeSignalDraft]:
        # Baseline import facts belong in matter/timeline/order state, not in
        # change signals. "Signal" means changed/new information requiring
        # review after a prior known state exists.
        return []

    def _safe_order_url(self, value: Any) -> str | None:
        raw_url = self._string(value)
        if not raw_url:
            return None
        if not urlparse(raw_url).scheme and not raw_url.startswith("/"):
            return None
        if not urlparse(raw_url).scheme:
            raw_url = urljoin(f"{self._base_url}/", raw_url.lstrip("/"))
        parsed = urlparse(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        provider_host = (urlparse(self._base_url).hostname or "").lower()
        host = (parsed.hostname or "").lower()
        if provider_host and host == provider_host:
            return raw_url
        if self._is_presigned_order_url(raw_url):
            return raw_url
        return None

    def _is_presigned_order_url(self, value: str) -> bool:
        parsed = urlparse(value)
        query = {key.lower() for key in parse_qs(parsed.query)}
        if {"x-amz-signature", "x-amz-credential"} & query:
            return True
        return "amazonaws.com" in parsed.netloc.lower() and bool(parsed.query)

    def _order_filename(self, item: dict[str, Any], order_url_source: Any) -> str | None:
        for value in [
            self._first_present(item, ["filename", "fileName", "pdfFile"]),
            order_url_source,
            self._first_present(item, ["orderUrl", "order_url"]),
            self._first_present(item, ["title"]),
        ]:
            filename = self._bare_pdf_filename(value)
            if filename:
                return filename
        return None

    def _bare_pdf_filename(self, value: Any) -> str | None:
        raw_value = self._string(value)
        if not raw_value:
            return None
        parsed = urlparse(raw_value)
        path = parsed.path if parsed.scheme else raw_value.split("?", 1)[0]
        filename = path.rsplit("/", 1)[-1].strip()
        if filename.lower().endswith(".pdf") and filename not in {".", ".."}:
            return filename
        return None
