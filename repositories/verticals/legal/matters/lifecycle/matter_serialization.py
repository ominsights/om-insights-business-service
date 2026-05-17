"""Serialization and response-shape helpers for legal matter persistence."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from models.verticals.legal import LegalMatterResponse

MISSING_NEXT_DATE_SORT = "9999-12-31"


class LegalMatterSerializationMixin:
    """Convert between Mongo matter documents and the repository's public docs."""

    def _serialize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        serialized: dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, date):
                serialized[key] = value.isoformat()
            elif isinstance(value, list):
                serialized[key] = list(value)
            else:
                serialized[key] = value
        return serialized

    def _search_clauses(self, query_text: str) -> list[dict[str, Any]]:
        escaped = re.escape(query_text.strip())
        regex = {"$regex": escaped, "$options": "i"}
        return [
            {"title": regex},
            {"client_name": regex},
            {"opponent_name": regex},
            {"case_number": regex},
            {"cnr_number": regex},
            {"filing_number": regex},
            {"registration_number": regex},
            {"case_type": regex},
            {"court_name": regex},
            {"petitioners": regex},
            {"respondents": regex},
            {"advocates": regex},
            {"respondent_advocates": regex},
        ]

    def _next_date_sort_value(self, next_date: str | None) -> str:
        return next_date or MISSING_NEXT_DATE_SORT

    def _to_response_doc(self, matter: dict[str, Any]) -> dict[str, Any]:
        response = dict(matter)
        response.pop("_id", None)
        response.pop("next_date_sort", None)
        response.pop("deleted_at", None)
        response.setdefault("provider", response.get("import_provider"))
        response["linked_document_links"] = self._document_links_for_response(response)
        response["linked_document_ids"] = [link["document_id"] for link in response["linked_document_links"]]
        return LegalMatterResponse.model_validate(response).model_dump(mode="json")
