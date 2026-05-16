"""Trusted explicit document-scope resolution for query proxy requests."""

from __future__ import annotations

from typing import Any, Dict

from shared_layer.logging import StructuredLogger

from services.query.types import EXPLICIT_DOCUMENT_SCOPE_ORIGINS

logger = StructuredLogger.get_logger("business-service.query-proxy")


def _resolve_single_document_scope(
    container, business_id: str, ce_body: Dict[str, Any]
) -> None:
    """
    Translate a single explicitly selected filename into a strict document_id filter.

    Passive uploaded-document inventories must never become scope. A filename is
    trusted only when the caller marks the origin as an explicit document choice.
    """
    if (ce_body.get("filters") or {}).get("document_id"):
        return
    metadata = (
        ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    )
    origin = str(metadata.get("document_scope_origin") or "").strip().lower()
    if origin not in EXPLICIT_DOCUMENT_SCOPE_ORIGINS:
        ce_body.pop("document_filenames", None)
        return
    document_filenames = ce_body.get("document_filenames") or []
    unique_filenames = [
        name
        for name in dict.fromkeys(
            str(filename).strip()
            for filename in document_filenames
            if str(filename).strip()
        )
    ]
    if len(unique_filenames) != 1:
        return
    filename = unique_filenames[0]
    matches = container.document_repo.search_by_filename(business_id, filename, limit=5)
    exact_matches = [
        doc
        for doc in matches
        if str(doc.get("filename", "")).strip().lower() == filename.lower()
    ]
    if len(exact_matches) != 1:
        return
    document_id = exact_matches[0].get("document_id") or exact_matches[0].get("_id")
    if not document_id:
        return
    filters = dict(ce_body.get("filters") or {})
    filters["document_id"] = str(document_id)
    ce_body["filters"] = filters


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
        for value in dict.fromkeys(
            str(item).strip()
            for item in raw_values
            if item is not None and str(item).strip()
        )
    ]


def _normalize_document_ids(values: Any) -> list[str]:
    return _normalize_string_values(values)


def _trusted_explicit_document_ids(
    container: Any | None, business_id: str, ce_body: Dict[str, Any]
) -> list[str]:
    metadata = (
        ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    )
    origin = str(metadata.get("document_scope_origin") or "").strip().lower()
    if origin not in EXPLICIT_DOCUMENT_SCOPE_ORIGINS:
        return []

    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    candidate_ids = _normalize_document_ids(
        [
            filters.get("document_id"),
            *(
                filters.get("document_ids")
                if isinstance(filters.get("document_ids"), list)
                else []
            ),
        ]
    )
    if not candidate_ids:
        return []

    document_repo = getattr(container, "document_repo", None)
    if document_repo is None:
        return []

    try:
        if hasattr(document_repo, "find_by_ids"):
            owned_documents = document_repo.find_by_ids(business_id, candidate_ids)
        else:
            owned_documents = [
                document_repo.find_by_id(document_id, business_id)
                for document_id in candidate_ids
            ]
    except Exception as exc:
        logger.warning(
            "explicit_document_scope_validation_failed",
            business_id=business_id,
            error=str(exc),
        )
        return []

    owned_ids = {
        str(document.get("document_id") or document.get("_id") or "").strip()
        for document in owned_documents or []
        if isinstance(document, dict)
        and str(document.get("document_id") or document.get("_id") or "").strip()
    }
    return [document_id for document_id in candidate_ids if document_id in owned_ids]


def _retrieval_ready_documents(documents: list[dict]) -> list[dict]:
    return [
        document
        for document in documents
        if str(document.get("status") or "").lower() in {"processed", "completed"}
    ]
