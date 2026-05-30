"""Shared Ask AI document-scope normalization helpers."""

from __future__ import annotations

from typing import Any


def _normalize_string_values(values: Any) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        raw_values = [values]
    else:
        try:
            raw_values = list(values)
        except TypeError:
            raw_values = [values]
    return [
        value
        for value in dict.fromkeys(str(item).strip() for item in raw_values if item is not None and str(item).strip())
    ]


def _normalize_document_ids(values: Any) -> list[str]:
    return _normalize_string_values(values)


def _retrieval_ready_documents(documents: list[dict]) -> list[dict]:
    return [
        document for document in documents if str(document.get("status") or "").lower() in {"processed", "completed"}
    ]
