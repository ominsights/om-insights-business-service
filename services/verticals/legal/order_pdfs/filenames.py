"""Legal order PDF filenames methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.verticals.legal.order_pdfs.dependencies import *


class LegalOrderPdfFilenamesMixin:
    """Internal workflow slice mixed into LegalOrderPdfDownloadService."""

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
