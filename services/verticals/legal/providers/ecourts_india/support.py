"""Generic eCourts provider payload support helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

from models.verticals.legal import (
    LegalCourtImportSnapshot,
    LegalProviderTrustState,
    LegalProviderWarning,
)
from services.verticals.legal.providers.redaction import redact_secret_values


class EcourtsIndiaSupportMixin:
    """Shape, warning, snapshot, and scalar helpers shared by eCourts modules."""

    def _snapshot(
        self,
        *,
        raw: Any,
        normalized: dict[str, Any],
        request_kind: str,
        include_raw: bool,
        warnings: list[LegalProviderWarning],
    ) -> LegalCourtImportSnapshot:
        return LegalCourtImportSnapshot(
            provider=self.PROVIDER,
            provider_request_id=self._provider_request_id(raw),
            request_kind=request_kind,
            request_hash=sha256(repr(normalized).encode("utf-8")).hexdigest(),
            normalized_payload=normalized,
            raw_payload=self._redact(raw) if include_raw else None,
            warnings=warnings,
            created_at=datetime.now(timezone.utc),
            redacted=True,
            stored=False,
        )

    def _response_data(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {"items": raw}
        data = raw.get("data", raw)
        if isinstance(data, dict) and isinstance(data.get("courtCaseData"), dict):
            merged = dict(data["courtCaseData"])
            for key in ("entityInfo", "files", "descriptions", "caseAiAnalysis"):
                if key in data:
                    merged[key] = data[key]
            return merged
        return data if isinstance(data, dict) else {"items": data}

    def _is_refresh_ack(self, data: dict[str, Any]) -> bool:
        status = (self._string(data.get("status")) or "").upper()
        message = self._string(data.get("message"))
        has_case_detail = any(
            key in data and data[key] not in (None, "", [])
            for key in (
                "caseStatus",
                "statusOfCase",
                "courtStatus",
                "caseType",
                "courtName",
                "historyOfCaseHearings",
                "businessOnDateEntries",
                "nextHearingDate",
                "nextDate",
            )
        )
        return not has_case_detail and (
            status in {"QUEUED", "PENDING", "PROCESSING", "IN_PROGRESS"}
            or "refresh request queued" in str(message or "").lower()
        )

    def _provider_request_id(self, raw: Any) -> str | None:
        if not isinstance(raw, dict):
            return None
        meta = raw.get("meta")
        if isinstance(meta, dict):
            return self._string(meta.get("requestId") or meta.get("request_id"))
        return self._string(raw.get("requestId") or raw.get("request_id"))

    def _warnings_for_missing(self, data: dict[str, Any], checks: list[tuple[str, str]]) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for field, message in checks:
            if self._first_present(data, [field]) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    def _warnings_for_missing_aliases(
        self,
        data: dict[str, Any],
        checks: list[tuple[list[str], str, str]],
    ) -> list[LegalProviderWarning]:
        warnings: list[LegalProviderWarning] = []
        for aliases, message, field in checks:
            if self._first_present(data, aliases) in (None, "", []):
                warnings.append(self._warning("FIELD_MISSING", message, field))
        return warnings

    def _warning(self, code: str, message: str, field: str | None = None) -> LegalProviderWarning:
        return LegalProviderWarning(
            code=code,
            message=message,
            field=field,
            trust_state=LegalProviderTrustState.cannot_determine,
        )

    def _first_present(self, data: dict[str, Any], keys: list[str]) -> Any:
        for key in keys:
            if key in data and data[key] not in (None, ""):
                return data[key]
        return None

    def _string_list(self, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict):
            items = list(value.values())
        elif isinstance(value, list):
            items = value
        else:
            items = [value]
        normalized: list[str] = []
        for item in items:
            if isinstance(item, dict):
                text = self._string(self._first_present(item, ["name", "title", "value"]))
            else:
                text = self._string(item)
            if text:
                normalized.append(text)
        return normalized

    def _string(self, value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _positive_int(self, value: Any) -> int | None:
        if value is None:
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed > 0 else None

    def _excerpt(self, value: Any, limit: int = 1800) -> str | None:
        text = self._string(value)
        if not text:
            return None
        return text[:limit]

    def _retry_after(self, response: Any) -> int | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _redact(self, value: Any) -> Any:
        return redact_secret_values(value)
