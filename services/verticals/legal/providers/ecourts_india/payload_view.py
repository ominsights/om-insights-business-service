"""Provider payload access for eCourts Case Detail responses.

The provider can return `courtCaseData` plus sibling blocks such as
`tribunalCaseData`, `files`, and `descriptions`. This view keeps courtCaseData
as the primary block and attaches sidecars without merging every sibling value
into one synthetic object. Field-specific modules may read targeted sidecars
when a rule proves the fallback is safe.
"""

from __future__ import annotations

from typing import Any

from .source_index import CASE_DATA_RAW_BLOCKS, CASE_DATA_SOURCE_MAP_KEY


class EcourtsIndiaPayloadViewMixin:
    """Expose a stable court-case view without broad sibling-block merging."""

    def _response_data(self, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            return {"items": raw}
        data = raw.get("data", raw)
        if isinstance(data, dict) and isinstance(data.get("courtCaseData"), dict):
            # Keep provenance simple: courtCaseData owns normal field lookup;
            # sidecar case blocks stay nested unless a trusted fact asks for one.
            court_case = dict(data["courtCaseData"])
            source_map = {key: "courtCaseData" for key in court_case}
            for key, value in data.items():
                if key == "courtCaseData":
                    continue
                if key in {"entityInfo", "files", "descriptions", "caseAiAnalysis"}:
                    court_case[key] = value
                elif key in CASE_DATA_RAW_BLOCKS or key.endswith("CaseData"):
                    court_case[key] = value
            court_case[CASE_DATA_SOURCE_MAP_KEY] = source_map
            return court_case
        return data if isinstance(data, dict) else {"items": data}

    def _case_data_block(self, data: dict[str, Any], block_key: str) -> dict[str, Any]:
        if block_key == "courtCaseData":
            return data
        value = data.get(block_key)
        return value if isinstance(value, dict) else {}

    def _case_block_value_with_source(
        self,
        data: dict[str, Any],
        block_key: str,
        aliases: list[str],
    ) -> tuple[str | None, Any]:
        block = self._case_data_block(data, block_key)
        for alias in aliases:
            if alias in block and self._meaningful(block.get(alias)):
                return f"{block_key}.{alias}", block.get(alias)
        return None, None

    def _first_case_block_value_with_source(
        self,
        data: dict[str, Any],
        block_keys: list[str],
        aliases: list[str],
    ) -> tuple[str | None, Any]:
        for block_key in block_keys:
            source_ref, value = self._case_block_value_with_source(data, block_key, aliases)
            if source_ref:
                return source_ref, value
        return None, None
