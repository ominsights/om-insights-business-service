"""Shared display helpers for Legal intelligence brief API projections."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterIntelligenceDisplayUtilsMixin(LegalMatterAISummaryHostContract):
    """Small parsing and safety helpers used by display projection modules."""

    def _source_ref_values(self, value: Any) -> list[dict[str, Any] | str]:
        if not isinstance(value, list):
            value = [value] if value not in (None, "", [], {}) else []
        return [item for item in value if isinstance(item, dict) or self._clean_text(item)]

    def _source_ref_label(self, refs: list[dict[str, Any] | str]) -> str | None:
        first = refs[0] if refs else None
        if isinstance(first, dict):
            return self._clean_text(
                first.get("label") or first.get("title") or first.get("source_id") or first.get("locator")
            )
        return self._clean_text(first)

    def _source_ref_url(self, refs: list[dict[str, Any] | str]) -> str | None:
        first = refs[0] if refs else None
        if isinstance(first, dict):
            return self._safe_source_url(first.get("url") or first.get("source_url"))
        return None

    def _display_rank(self, value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    def _parse_datetime(self, value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not value.strip():
            return None
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = f"{normalized[:-1]}+00:00"
        try:
            return datetime.fromisoformat(normalized)
        except ValueError:
            return None

    def _rank_sort_key(self, value: int | None) -> int:
        return value if value is not None else 9999

    def _safe_source_url(self, value: Any) -> str | None:
        url = self._clean_text(value)
        if not url:
            return None
        if url.startswith("/") and not url.startswith("//"):
            return url
        parsed = urlparse(url)
        if parsed.scheme.lower() in {"http", "https"} and parsed.netloc:
            return url
        return None

    def _clean_text(self, value: Any) -> str | None:
        text = " ".join(str(value or "").strip().split())
        return text or None
