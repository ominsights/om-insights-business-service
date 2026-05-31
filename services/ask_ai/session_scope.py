"""Business Service-owned Ask AI session scope.

The browser sends typed user intent through ``selected_context``. This module
turns that intent into a trusted stored scope and then into the CE payload. CE
still owns orchestration; BS owns the product-visible scope state.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from time import time
from typing import Any

from models.ask_ai.schemas import SelectedContextMutation
from services.ask_ai.document_scope import _normalize_document_ids, _normalize_string_values
from services.ask_ai.record_context import (
    RECORD_CONTEXT_VERSION,
    build_record_context_payload,
    record_context_has_sources,
    record_context_hash,
    record_scope_metadata_from_context,
)
from services.ask_ai.record_scope import (
    _empty_record_payload,
    _record_scope_metadata,
    _resolve_record_scope_context,
)
from services.ask_ai.types import (
    SCOPE_MODE_DOCUMENT,
    SCOPE_MODE_EMPTY_RECORD,
    SCOPE_MODE_GENERAL,
    SCOPE_MODE_RECORD,
    SCOPE_MODE_WORKSPACE_SEARCH,
    AskAiProxyServiceError,
)

PUBLIC_SCOPE_GENERAL = "general"
PUBLIC_SCOPE_WORKSPACE = "workspace"
PUBLIC_SCOPE_DOCUMENTS = "documents"
PUBLIC_SCOPE_RECORD = "record"
RECORD_CONTEXT_REUSE_MAX_AGE_SECONDS = 5 * 60
_RECORD_FRESHNESS_QUERY_MARKERS = (
    "latest",
    "current",
    "currently",
    "as of now",
    "today",
    "updated",
    "changed",
    "any change",
    "anything change",
    "refresh",
    "check update",
    "next date",
    "next hearing",
    "next listing",
    "new order",
    "new hearing",
    "after last check",
    "recent",
    "what happened",
    "since",
    "status",
    "last order",
    "last hearing",
    "pending",
    "deadline",
    "tomorrow",
    "kal",
    "aaj",
    "tarikh",
    "date",
    "listing",
    "cause list",
    "order aaya",
    "disposed",
    "notice",
    "summons",
    "stay",
    "interim",
    "compliance",
    "due",
    "todo",
    "to do",
    "what should",
    "document",
    "documents",
)


@dataclass(frozen=True)
class ResolvedCeScopePayload:
    """Trusted scope material to merge into the CE request."""

    filters: dict[str, Any]
    metadata: dict[str, Any]
    record_context: dict[str, Any] | None
    active_context: dict[str, Any]
    scope_mode: str
    record_scope_metadata: dict[str, Any] | None = None
    empty_payload: dict[str, Any] | None = None


def default_session_scope(*, revision: int = 0) -> dict[str, Any]:
    """Return a normalized general scope document."""
    return {
        "mode": PUBLIC_SCOPE_GENERAL,
        "documents": {"ids": [], "labels": []},
        "record": None,
        "knowledge": {"entry_ids": [], "labels": []},
        "origin": None,
        "revision": revision,
    }


def normalize_session_scope(scope: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize legacy/missing scope documents into the current shape."""
    if not isinstance(scope, dict):
        return default_session_scope()
    normalized = default_session_scope(revision=int(scope.get("revision") or scope.get("scope_revision") or 0))
    mode = str(scope.get("mode") or PUBLIC_SCOPE_GENERAL).strip().lower()
    if mode in {PUBLIC_SCOPE_GENERAL, PUBLIC_SCOPE_WORKSPACE, PUBLIC_SCOPE_DOCUMENTS, PUBLIC_SCOPE_RECORD}:
        normalized["mode"] = mode
    documents = scope.get("documents") if isinstance(scope.get("documents"), dict) else {}
    normalized["documents"] = {
        "ids": _normalize_document_ids(documents.get("ids")),
        "labels": _normalize_string_values(documents.get("labels")),
    }
    record = scope.get("record") if isinstance(scope.get("record"), dict) else None
    if record:
        normalized["record"] = {
            "domain": str(record.get("domain") or "").strip().lower() or None,
            "kind": str(record.get("kind") or "").strip().lower(),
            "id": str(record.get("id") or "").strip(),
            "label": str(record.get("label") or "").strip() or None,
        }
        _copy_record_context_memory_fields(record, normalized["record"])
        if not normalized["record"]["kind"] or not normalized["record"]["id"]:
            normalized["record"] = None
            normalized["mode"] = PUBLIC_SCOPE_GENERAL
    knowledge = scope.get("knowledge") if isinstance(scope.get("knowledge"), dict) else {}
    normalized["knowledge"] = {
        "entry_ids": _normalize_string_values(knowledge.get("entry_ids")),
        "labels": _normalize_string_values(knowledge.get("labels")),
    }
    if normalized["mode"] == PUBLIC_SCOPE_DOCUMENTS:
        normalized["record"] = None
        if not normalized["documents"]["ids"]:
            normalized["mode"] = PUBLIC_SCOPE_GENERAL
            normalized["documents"] = {"ids": [], "labels": []}
    elif normalized["mode"] == PUBLIC_SCOPE_RECORD:
        if normalized["record"] is None:
            normalized["mode"] = PUBLIC_SCOPE_GENERAL
    else:
        normalized["record"] = None
        normalized["documents"] = {"ids": [], "labels": []}
    normalized["origin"] = str(scope.get("origin") or "").strip() or None
    return normalized


def apply_selected_context_mutation(
    *,
    current_scope: dict[str, Any] | None,
    mutation: SelectedContextMutation | None,
    dependencies: Any,
    business_id: str,
    user_id: str | None,
) -> dict[str, Any]:
    """Apply a user-visible mutation to the stored session scope."""
    del user_id
    scope = normalize_session_scope(current_scope)
    if not mutation:
        return scope

    expected = mutation.expected_scope_revision
    if expected is not None and expected != int(scope.get("revision") or 0):
        raise AskAiProxyServiceError(
            409,
            {
                "code": "SESSION_SCOPE_CHANGED",
                "message": "This chat context changed in another tab. Review the active context and try again.",
                "active_context": scope,
                "scope_revision": scope.get("revision", 0),
            },
        )

    next_scope = deepcopy(scope)
    origin = mutation.origin or "ask_ai_picker"

    if mutation.action == "clear":
        next_scope = default_session_scope(revision=int(scope.get("revision") or 0))
        next_scope["origin"] = origin
        return _with_incremented_revision_if_changed(scope, next_scope)

    if mutation.mode == PUBLIC_SCOPE_GENERAL:
        next_scope = default_session_scope(revision=int(scope.get("revision") or 0))
        next_scope["origin"] = origin
        _apply_knowledge_change(next_scope, mutation, dependencies, business_id)
        return _with_incremented_revision_if_changed(scope, next_scope)

    if mutation.mode == PUBLIC_SCOPE_WORKSPACE and mutation.action == "remove":
        next_scope["mode"] = PUBLIC_SCOPE_GENERAL
        next_scope["record"] = None
        next_scope["documents"] = {"ids": [], "labels": []}
        next_scope["origin"] = origin
        _apply_knowledge_change(next_scope, mutation, dependencies, business_id)
        return _with_incremented_revision_if_changed(scope, next_scope)

    if mutation.mode == PUBLIC_SCOPE_WORKSPACE:
        next_scope = _scope_with_preserved_knowledge(scope)
        next_scope["mode"] = PUBLIC_SCOPE_WORKSPACE
        next_scope["documents"] = {"ids": [], "labels": []}
        next_scope["record"] = None
        next_scope["origin"] = origin
        _apply_knowledge_change(next_scope, mutation, dependencies, business_id)
        return _with_incremented_revision_if_changed(scope, next_scope)

    if mutation.record and mutation.mode == PUBLIC_SCOPE_RECORD:
        record = mutation.record
        next_scope = _scope_with_preserved_knowledge(scope)
        next_scope["mode"] = PUBLIC_SCOPE_RECORD
        next_scope["record"] = {
            "domain": str(record.domain or "").strip().lower() or None,
            "kind": record.kind.strip().lower(),
            "id": record.id.strip(),
            "label": None,
        }
        next_scope["documents"] = {"ids": [], "labels": []}
        next_scope["origin"] = origin
        _apply_knowledge_change(next_scope, mutation, dependencies, business_id)
        return _with_incremented_revision_if_changed(scope, next_scope)

    if mutation.documents and mutation.documents.ids:
        document_context = _resolve_document_context(dependencies, business_id, mutation.documents.ids)
        existing_ids = next_scope["documents"]["ids"] if mutation.action == "add" else []
        existing_labels = next_scope["documents"]["labels"] if mutation.action == "add" else []
        if mutation.action == "remove":
            remove_ids = set(document_context["ids"])
            kept = [
                (doc_id, label)
                for doc_id, label in zip(next_scope["documents"]["ids"], next_scope["documents"]["labels"])
                if doc_id not in remove_ids
            ]
            next_scope["documents"] = {
                "ids": [doc_id for doc_id, _ in kept],
                "labels": [label for _, label in kept],
            }
        else:
            merged = _merge_id_label_pairs(
                existing_ids,
                existing_labels,
                document_context["ids"],
                document_context["labels"],
            )
            next_scope["documents"] = {"ids": [item[0] for item in merged], "labels": [item[1] for item in merged]}
        if mutation.mode == PUBLIC_SCOPE_DOCUMENTS or mutation.action == "replace":
            next_scope["mode"] = PUBLIC_SCOPE_DOCUMENTS if next_scope["documents"]["ids"] else PUBLIC_SCOPE_GENERAL
            next_scope["record"] = None
        elif next_scope["mode"] != PUBLIC_SCOPE_RECORD:
            next_scope["mode"] = PUBLIC_SCOPE_DOCUMENTS if next_scope["documents"]["ids"] else PUBLIC_SCOPE_GENERAL
            next_scope["record"] = None
        elif mutation.action == "remove" and not next_scope["record"] and next_scope["documents"]["ids"]:
            next_scope["mode"] = PUBLIC_SCOPE_DOCUMENTS
        next_scope["origin"] = origin

    if mutation.record and mutation.action == "remove":
        next_scope["record"] = None
        next_scope["mode"] = PUBLIC_SCOPE_DOCUMENTS if next_scope["documents"]["ids"] else PUBLIC_SCOPE_GENERAL
        next_scope["origin"] = origin

    _apply_knowledge_change(next_scope, mutation, dependencies, business_id)

    return _with_incremented_revision_if_changed(scope, next_scope)


def build_ce_scope_payload(
    *,
    dependencies: Any,
    business_id: str,
    session_scope: dict[str, Any],
    query: str,
    request_id: str,
    session_id: str | None,
    scope_context_builder: Any | None,
) -> ResolvedCeScopePayload:
    """Translate stored BS session scope into trusted CE filters and metadata."""
    scope = normalize_session_scope(session_scope)
    metadata: dict[str, Any] = {"scope_mode": SCOPE_MODE_GENERAL}
    filters: dict[str, Any] = {}
    record_context: dict[str, Any] | None = None
    record_scope_metadata: dict[str, Any] | None = None
    active_context = deepcopy(scope)

    kb_ids = _normalize_string_values(scope.get("knowledge", {}).get("entry_ids"))
    if kb_ids:
        metadata["kb_entry_ids"] = kb_ids

    mode = scope.get("mode")
    if mode == PUBLIC_SCOPE_WORKSPACE:
        metadata["scope_mode"] = SCOPE_MODE_WORKSPACE_SEARCH
        metadata["workspace_search_intent"] = True
        return ResolvedCeScopePayload(filters, metadata, None, active_context, SCOPE_MODE_WORKSPACE_SEARCH)

    if mode == PUBLIC_SCOPE_DOCUMENTS:
        document_context = _resolve_document_context(dependencies, business_id, scope.get("documents", {}).get("ids"))
        active_context["documents"] = document_context
        filters["document_ids"] = document_context["ids"]
        metadata["scope_mode"] = SCOPE_MODE_DOCUMENT
        return ResolvedCeScopePayload(filters, metadata, None, active_context, SCOPE_MODE_DOCUMENT)

    if mode == PUBLIC_SCOPE_RECORD and isinstance(scope.get("record"), dict):
        selector = {
            "domain": str(scope["record"].get("domain") or "").strip().lower(),
            "kind": str(scope["record"].get("kind") or "").strip().lower(),
            "id": str(scope["record"].get("id") or "").strip(),
        }
        explicit_document_context = _resolve_document_context(
            dependencies,
            business_id,
            scope.get("documents", {}).get("ids"),
            allow_empty=True,
        )
        stored_record = scope.get("record") if isinstance(scope.get("record"), dict) else {}
        if _record_context_reuse_allowed(scope=scope, query=query):
            record_document_ids = _normalize_document_ids(stored_record.get("record_document_ids"))
            document_ids = _normalize_document_ids([*record_document_ids, *explicit_document_context["ids"]])
            filters["document_ids"] = document_ids
            scope_mode = (
                SCOPE_MODE_RECORD
                if document_ids or stored_record.get("record_context_hash")
                else SCOPE_MODE_EMPTY_RECORD
            )
            record_scope_metadata = _stored_record_scope_metadata(selector, stored_record, document_ids)
            active_context["record"] = {
                **selector,
                "label": stored_record.get("label"),
                "linked_document_count": record_scope_metadata.get("linked_document_count") or len(document_ids),
            }
            _copy_record_context_memory_fields(stored_record, active_context["record"])
            active_context["documents"] = explicit_document_context
            metadata.update(
                {
                    "scope_mode": scope_mode,
                    "record_scope": {**selector, "domain": selector.get("domain") or None},
                    "record_scope_context": record_scope_metadata,
                    "retrieval_query": query.strip(),
                    "effective_session_id": session_id,
                    "record_context_hash": stored_record.get("record_context_hash"),
                    "record_context_version": stored_record.get("record_context_version"),
                    "record_context_source": "stored_session_scope",
                }
            )
            if explicit_document_context["ids"]:
                metadata["explicit_document_ids"] = explicit_document_context["ids"]
                metadata["additional_document_context"] = True
            return ResolvedCeScopePayload(
                filters,
                metadata,
                None,
                active_context,
                scope_mode,
                record_scope_metadata=record_scope_metadata,
            )

        scope_context = _resolve_record_scope_context(
            business_id=business_id,
            selector=selector,
            dependencies=dependencies,
            scope_context_builder=scope_context_builder,
        )
        record_document_ids = _normalize_document_ids(scope_context.get("document_ids"))
        document_ids = _normalize_document_ids([*record_document_ids, *explicit_document_context["ids"]])
        record_context = build_record_context_payload(selector=selector, scope_context=scope_context)
        has_record_context = record_context_has_sources(record_context)
        context_hash = record_context_hash(record_context, document_ids=document_ids)
        record_scope_metadata = _record_scope_metadata(selector, scope_context, record_context)
        active_context["record"] = {
            **selector,
            "label": record_scope_metadata.get("label"),
            "linked_document_count": record_scope_metadata.get("linked_document_count") or len(document_ids),
            "record_context_hash": context_hash,
            "record_context_version": RECORD_CONTEXT_VERSION,
            "record_context_revision": int(scope.get("revision") or 0),
            "record_context_cached_at": int(time()),
            "record_context_source_types": record_scope_metadata_from_context(record_context).get("source_types", []),
            "record_document_ids": record_document_ids,
        }
        active_context["documents"] = explicit_document_context
        filters["document_ids"] = document_ids
        scope_mode = SCOPE_MODE_RECORD if document_ids else SCOPE_MODE_EMPTY_RECORD
        metadata.update(
            {
                "scope_mode": scope_mode,
                "record_scope": {**selector, "domain": selector.get("domain") or None},
                "record_scope_context": record_scope_metadata,
                "retrieval_query": query.strip(),
                "effective_session_id": session_id,
                "record_context_hash": context_hash,
                "record_context_version": RECORD_CONTEXT_VERSION,
                "record_context_source": "request_payload",
            }
        )
        if explicit_document_context["ids"]:
            metadata["explicit_document_ids"] = explicit_document_context["ids"]
            metadata["additional_document_context"] = True
        if not has_record_context:
            record_context = None
        if not document_ids and not has_record_context:
            empty_payload = _empty_record_payload(
                request_id=request_id,
                record_scope=record_scope_metadata,
                effective_session_id=session_id,
            )
            return ResolvedCeScopePayload(
                filters,
                metadata,
                None,
                active_context,
                scope_mode,
                record_scope_metadata=record_scope_metadata,
                empty_payload=empty_payload,
            )
        return ResolvedCeScopePayload(
            filters,
            metadata,
            record_context,
            active_context,
            scope_mode,
            record_scope_metadata=record_scope_metadata,
        )

    return ResolvedCeScopePayload(filters, metadata, None, active_context, SCOPE_MODE_GENERAL)


def append_active_context_to_payload(
    payload: dict[str, Any],
    *,
    session_id: str | None,
    active_context: dict[str, Any],
) -> None:
    """Attach canonical session/context state to a BS query response."""
    data = payload.get("data")
    if not isinstance(data, dict):
        return
    if session_id:
        data["session_id"] = session_id
    data["active_context"] = active_context
    data["scope_revision"] = active_context.get("revision", 0)


def _resolve_document_context(
    dependencies: Any,
    business_id: str,
    document_ids: Any,
    *,
    allow_empty: bool = False,
) -> dict[str, list[str]]:
    ids = _normalize_document_ids(document_ids)
    if not ids:
        return {"ids": [], "labels": []}
    document_repo = getattr(dependencies, "document_repo", None)
    if document_repo is None:
        raise AskAiProxyServiceError(
            500,
            {"code": "QUERY_PROXY_MISCONFIGURED", "message": "Ask AI document scope is not configured."},
        )
    owned_documents = document_repo.find_by_ids(business_id, ids)
    by_id = {
        str(document.get("document_id") or document.get("_id") or "").strip(): document
        for document in owned_documents or []
        if isinstance(document, dict)
    }
    missing = [document_id for document_id in ids if document_id not in by_id]
    if missing and not allow_empty:
        raise AskAiProxyServiceError(
            400,
            {
                "code": "INVALID_DOCUMENT_SCOPE",
                "message": "One or more selected documents are not available in this workspace.",
                "rejected_document_ids": missing,
            },
        )
    valid_ids = [document_id for document_id in ids if document_id in by_id]
    labels = [str(by_id[document_id].get("filename") or document_id).strip() for document_id in valid_ids]
    return {"ids": valid_ids, "labels": labels}


def _copy_record_context_memory_fields(source: dict[str, Any], target: dict[str, Any]) -> None:
    """Preserve BS-owned selected-record memory metadata across session scope normalization."""

    for key in (
        "record_context_hash",
        "record_context_version",
        "record_context_revision",
        "record_context_cached_at",
        "record_context_source_types",
        "record_document_ids",
        "linked_document_count",
    ):
        value = source.get(key)
        if value in (None, ""):
            continue
        if key in {"record_context_source_types", "record_document_ids"}:
            target[key] = _normalize_string_values(value)
        elif key in {"record_context_revision", "record_context_cached_at", "linked_document_count"}:
            try:
                target[key] = int(value)
            except (TypeError, ValueError):
                continue
        else:
            target[key] = str(value).strip()


def _record_context_reuse_allowed(*, scope: dict[str, Any], query: str) -> bool:
    """Return whether BS may omit the full record packet and let CE hydrate it.

    This is intentionally conservative. Freshness-sensitive questions rebuild
    from Business Service because a stale court/matter answer is worse than the
    small latency saved by reuse. Ordinary follow-ups can reuse the same session
    snapshot to avoid repeated Legal timeline/obligation/document queries.
    """

    record = scope.get("record") if isinstance(scope.get("record"), dict) else {}
    if not record:
        return False
    if _record_context_freshness_required(query):
        return False
    if record.get("record_context_version") != RECORD_CONTEXT_VERSION:
        return False
    if not str(record.get("record_context_hash") or "").strip():
        return False
    try:
        revision = int(scope.get("revision") or 0)
        context_revision = int(record.get("record_context_revision"))
    except (TypeError, ValueError):
        return False
    if context_revision != revision:
        return False
    try:
        cached_at = int(record.get("record_context_cached_at") or 0)
    except (TypeError, ValueError):
        return False
    if cached_at <= 0 or int(time()) - cached_at > RECORD_CONTEXT_REUSE_MAX_AGE_SECONDS:
        return False
    return True


def _record_context_freshness_required(query: str) -> bool:
    text = " ".join(str(query or "").lower().split())
    if not text:
        return False
    return any(marker in text for marker in _RECORD_FRESHNESS_QUERY_MARKERS)


def _stored_record_scope_metadata(
    selector: dict[str, str],
    record: dict[str, Any],
    document_ids: list[str],
) -> dict[str, Any]:
    """Return response metadata when the full record packet is hydrated by CE."""

    source_types = _normalize_string_values(record.get("record_context_source_types"))
    linked_document_count = int(record.get("linked_document_count") or len(document_ids or []))
    return {
        **selector,
        "domain": selector.get("domain") or None,
        "label": record.get("label"),
        "linked_document_count": linked_document_count,
        "record_context_hash": record.get("record_context_hash"),
        "record_context_version": record.get("record_context_version"),
        "source_types": source_types,
        "has_record_context": bool(source_types),
        "hydrated_from_record_context_memory": True,
    }


def _resolve_knowledge_context(dependencies: Any, business_id: str, entry_ids: Any) -> dict[str, list[str]]:
    ids = _normalize_string_values(entry_ids)
    if not ids:
        return {"entry_ids": [], "labels": []}
    repo = getattr(dependencies, "knowledge_base_repo", None)
    if repo is None:
        raise AskAiProxyServiceError(
            500,
            {"code": "QUERY_PROXY_MISCONFIGURED", "message": "Ask AI knowledge scope is not configured."},
        )
    entries = repo.find_active_by_ids(business_id=business_id, entry_ids=ids)
    by_id = {str(entry.get("entry_id") or "").strip(): entry for entry in entries or [] if isinstance(entry, dict)}
    missing = [entry_id for entry_id in ids if entry_id not in by_id]
    if missing:
        raise AskAiProxyServiceError(
            400,
            {
                "code": "INVALID_KB_SCOPE",
                "message": "One or more selected guidance entries are not active in this workspace.",
                "rejected_entry_ids": missing,
            },
        )
    return {
        "entry_ids": ids,
        "labels": [str(by_id[entry_id].get("title") or entry_id).strip() for entry_id in ids],
    }


def _apply_knowledge_change(
    scope: dict[str, Any],
    mutation: SelectedContextMutation,
    dependencies: Any,
    business_id: str,
) -> None:
    if not mutation.knowledge:
        return
    next_knowledge = _resolve_knowledge_context(dependencies, business_id, mutation.knowledge.entry_ids)
    current = scope.get("knowledge") if isinstance(scope.get("knowledge"), dict) else {"entry_ids": [], "labels": []}
    if mutation.action == "remove":
        remove_ids = set(next_knowledge["entry_ids"])
        kept = [
            (entry_id, label)
            for entry_id, label in zip(current.get("entry_ids", []), current.get("labels", []))
            if entry_id not in remove_ids
        ]
        scope["knowledge"] = {"entry_ids": [item[0] for item in kept], "labels": [item[1] for item in kept]}
        return
    if mutation.action == "add":
        merged = _merge_id_label_pairs(
            current.get("entry_ids", []),
            current.get("labels", []),
            next_knowledge["entry_ids"],
            next_knowledge["labels"],
        )
        scope["knowledge"] = {"entry_ids": [item[0] for item in merged], "labels": [item[1] for item in merged]}
        return
    scope["knowledge"] = next_knowledge


def _scope_with_preserved_knowledge(scope: dict[str, Any]) -> dict[str, Any]:
    return {
        **default_session_scope(revision=int(scope.get("revision") or 0)),
        "knowledge": deepcopy(scope.get("knowledge") or {"entry_ids": [], "labels": []}),
    }


def _merge_id_label_pairs(
    current_ids: list[str],
    current_labels: list[str],
    next_ids: list[str],
    next_labels: list[str],
) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for doc_id, label in [*zip(current_ids, current_labels), *zip(next_ids, next_labels)]:
        if doc_id in seen:
            continue
        seen.add(doc_id)
        pairs.append((doc_id, label))
    return pairs


def _with_incremented_revision(scope: dict[str, Any]) -> dict[str, Any]:
    scope["revision"] = int(scope.get("revision") or 0) + 1
    return scope


def _with_incremented_revision_if_changed(previous: dict[str, Any], next_scope: dict[str, Any]) -> dict[str, Any]:
    previous_revision = int(previous.get("revision") or 0)
    if _semantic_scope(previous) == _semantic_scope(next_scope):
        next_scope["revision"] = previous_revision
        return next_scope
    next_scope["revision"] = previous_revision
    return _with_incremented_revision(next_scope)


def _semantic_scope(scope: dict[str, Any]) -> dict[str, Any]:
    semantic = normalize_session_scope(scope)
    record = semantic.get("record") if isinstance(semantic.get("record"), dict) else None
    return {
        "mode": semantic.get("mode"),
        "documents": {"ids": semantic.get("documents", {}).get("ids", [])},
        "record": (
            {
                "domain": record.get("domain"),
                "kind": record.get("kind"),
                "id": record.get("id"),
            }
            if record
            else None
        ),
        "knowledge": {"entry_ids": semantic.get("knowledge", {}).get("entry_ids", [])},
    }
