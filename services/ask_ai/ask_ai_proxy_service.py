"""Business Service orchestration for the Ask AI proxy.

The HTTP route should only authenticate, call this service, and serialize the
result. This service owns the trusted CE request body, entitlement usage, and
CE timeout/error translation while helper modules own record scope,
observability, and persistence details.
"""

from __future__ import annotations

import time
from copy import deepcopy
from typing import Any

from shared_layer.logging import StructuredLogger

from exceptions import EntitlementDeniedException
from models.ask_ai.schemas import AskAiRequest
from models.billing_entitlements.enums import ActionKey
from services.ask_ai.dependencies import AskAiDependencies, RecordScopeBuilder
from services.ask_ai.observability import (
    _ce_response_counts,
    _proxy_trace_headers,
    _safe_ce_error_code,
)
from services.ask_ai.persistence import _persist_successful_query_turn
from services.ask_ai.record_scope import _append_record_scope_metadata
from services.ask_ai.session_scope import (
    append_active_context_to_payload,
    apply_selected_context_mutation,
    build_ce_scope_payload,
    default_session_scope,
    normalize_session_scope,
)
from services.ask_ai.types import (
    AskAiIdentity,
    AskAiProxyResult,
    AskAiProxyServiceError,
)
from services.chat_sessions.ports import (
    ChatSessionClientSessionRequiredError,
    ChatSessionInFlightError,
    ChatSessionNotFoundError,
)
from services.common.plan_tiers import ce_tier_for_plan
from services.context_engine.errors import (
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.dispatch.record_scope import build_record_scope_context

logger = StructuredLogger.get_logger("business-service.ask-ai-proxy")

_RECORD_CONTEXT_MEMORY_AUTHORITATIVE_STATUSES = {"stored", "hydrated"}
_RECORD_CONTEXT_MEMORY_FIELDS = {
    "record_context_hash",
    "record_context_version",
    "record_context_revision",
    "record_context_cached_at",
    "record_context_source_types",
    "record_document_ids",
}


def _safe_ce_proxy_status(status_code: int) -> int:
    """Map CE failures to browser-safe proxy statuses without leaking CE bodies."""
    if status_code == 504:
        return 504
    if status_code >= 500:
        return 502
    return 400


def _query_error_detail(
    *,
    code: str,
    message: str,
    session_id: str | None,
    active_context: dict[str, Any] | None,
) -> dict[str, Any]:
    """Attach safe session recovery data after BS has resolved the query session."""
    detail: dict[str, Any] = {"code": code, "message": message}
    if session_id:
        detail["session_id"] = session_id
    if isinstance(active_context, dict):
        detail["active_context"] = active_context
        detail["scope_revision"] = int(active_context.get("revision") or 0)
    return detail


def _session_not_found_error(
    session_id: str | None,
    active_context: dict[str, Any] | None = None,
) -> AskAiProxyServiceError:
    return AskAiProxyServiceError(
        404,
        _query_error_detail(
            code="SESSION_NOT_FOUND",
            message="This chat no longer exists. Start a new chat to continue.",
            session_id=session_id,
            active_context=active_context,
        ),
    )


def _session_busy_error(
    session_id: str | None,
    active_context: dict[str, Any] | None = None,
) -> AskAiProxyServiceError:
    return AskAiProxyServiceError(
        409,
        _query_error_detail(
            code="SESSION_QUERY_IN_FLIGHT",
            message="This chat is already answering another question. Please wait, then try again.",
            session_id=session_id,
            active_context=active_context,
        ),
    )


def _session_deleted_error(
    session_id: str | None,
    active_context: dict[str, Any] | None = None,
) -> AskAiProxyServiceError:
    return AskAiProxyServiceError(
        410,
        _query_error_detail(
            code="SESSION_DELETED",
            message="This chat was deleted before the answer finished. The answer was discarded.",
            session_id=session_id,
            active_context=active_context,
        ),
    )


def _client_session_required_error() -> AskAiProxyServiceError:
    return AskAiProxyServiceError(
        400,
        {
            "code": "CLIENT_SESSION_ID_REQUIRED",
            "message": "Start the chat again. The browser did not send a client session id.",
        },
    )


def _raise_if_deleted_during_query(
    outcome: dict[str, Any] | None,
    *,
    session_id: str | None,
    active_context: dict[str, Any] | None,
) -> None:
    if isinstance(outcome, dict) and outcome.get("reason") == "session_missing":
        raise _session_deleted_error(session_id, active_context)


def _record_context_memory_status(payload: dict[str, Any] | None) -> str | None:
    """Return CE's selected-record memory status from a query response."""

    data = payload.get("data") if isinstance(payload, dict) else None
    strategy = data.get("context_strategy") if isinstance(data, dict) else None
    actual = strategy.get("actual") if isinstance(strategy, dict) else None
    status = actual.get("record_context_memory_status") if isinstance(actual, dict) else None
    return str(status or "").strip() or None


def _record_context_memory_needs_rebuild(ce_body: dict[str, Any], payload: dict[str, Any] | None) -> bool:
    """Return True when BS should rebuild selected-record context.

    BS may send only a record_context_hash after the first selected-record turn.
    If CE could not store or hydrate the matching hot packet, keeping that hash
    in the session would make later turns repeat the same degraded path. Stored
    follow-ups retry once with a fresh BS packet; first-packet failures clear
    the hot-memory fields so later turns rebuild from Business Service.
    """

    metadata = ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    if metadata.get("record_context_source") not in {"request_payload", "stored_session_scope"}:
        return False
    if not str(metadata.get("record_context_hash") or "").strip():
        return False
    status = _record_context_memory_status(payload)
    return status not in _RECORD_CONTEXT_MEMORY_AUTHORITATIVE_STATUSES


def _record_context_memory_source(ce_body: dict[str, Any]) -> str | None:
    metadata = ce_body.get("metadata") if isinstance(ce_body.get("metadata"), dict) else {}
    source = str(metadata.get("record_context_source") or "").strip()
    return source or None


def _document_scoped_from_ce_body(ce_body: dict[str, Any]) -> bool:
    filters = ce_body.get("filters") if isinstance(ce_body.get("filters"), dict) else {}
    return bool(filters.get("document_id") or filters.get("document_ids"))


def _apply_resolved_scope_to_ce_body(
    ce_body: dict[str, Any],
    *,
    base_metadata: dict[str, Any],
    resolved_scope: Any,
) -> None:
    """Replace scope-derived CE fields while preserving request-owned metadata."""

    ce_body.pop("filters", None)
    ce_body.pop("record_context", None)
    if resolved_scope.filters:
        ce_body["filters"] = resolved_scope.filters
    ce_body["metadata"] = {**base_metadata, **resolved_scope.metadata}
    if resolved_scope.record_context:
        ce_body["record_context"] = resolved_scope.record_context


def _without_record_context_memory(active_context: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Remove stale selected-record memory metadata from active_context."""

    record = active_context.get("record") if isinstance(active_context.get("record"), dict) else None
    if not record:
        return active_context, False
    if not any(key in record for key in _RECORD_CONTEXT_MEMORY_FIELDS):
        return active_context, False
    next_context = deepcopy(active_context)
    next_record = next_context.get("record") if isinstance(next_context.get("record"), dict) else {}
    for key in _RECORD_CONTEXT_MEMORY_FIELDS:
        next_record.pop(key, None)
    return next_context, True


class AskAiProxyService:
    """Coordinates authenticated browser query requests with Context Engine."""

    def __init__(
        self,
        *,
        settings: Any,
        dependencies: AskAiDependencies | None = None,
        container: Any | None = None,
        scope_context_builder: RecordScopeBuilder | None = None,
    ):
        """Initialize with explicit dependencies from the application container."""
        self.settings = settings
        if dependencies is None:
            if container is None:
                raise ValueError("AskAiProxyService requires dependencies")
            dependencies = AskAiDependencies.from_container(
                container,
                scope_context_builder=scope_context_builder,
            )
        elif scope_context_builder is not None:
            dependencies.scope_context_builder = scope_context_builder
        self.dependencies = dependencies
        # Helper modules still expect a container-shaped object with only the
        # Ask AI ports above; this is intentionally not the root app container.
        self.container = dependencies
        self.context_engine_adapter = dependencies.context_engine_adapter
        self.scope_context_builder = dependencies.scope_context_builder or build_record_scope_context

    def _check_query_entitlement(
        self,
        identity: AskAiIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        idempotency_key = str((metadata or {}).get("idempotency_key") or "").strip() or None
        decision = self.container.billing_entitlements_entitlement_service.can_perform(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            user_role=identity.user_role,
            action_key=ActionKey.QUERY.value,
            metadata=metadata,
        )
        if not decision.allowed:
            raise EntitlementDeniedException(decision.denial_detail())
        rate_decision = self.container.billing_entitlements_rate_limit_service.check_and_increment(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            action_key=ActionKey.QUERY.value,
            plan_code=decision.current_plan,
            idempotency_key=idempotency_key,
        )
        if not rate_decision.allowed:
            raise AskAiProxyServiceError(
                429,
                rate_decision.denial_detail(),
                headers={"Retry-After": str(rate_decision.retry_after_seconds)},
            )

    def _record_query_usage(
        self,
        identity: AskAiIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        plan_code, _, _, _ = self.container.billing_entitlements_entitlement_service.resolve_effective_plan(
            identity.business_id,
            user_id=identity.entitlement_user_id,
        )
        self.container.billing_entitlements_usage_service.record_usage(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            action_key=ActionKey.QUERY.value,
            plan_code=plan_code,
            metadata=metadata,
        )

    def _invalidate_record_memory_for_next_turn(
        self,
        *,
        active_context: dict[str, Any],
        chat_session_service: Any | None,
        business_id: str,
        user_id: str | None,
        session_id: str | None,
        request_id: str | None,
        reason: str,
    ) -> dict[str, Any]:
        """Clear hot record-memory metadata so the next turn rebuilds from BS."""

        cleaned_context, invalidated = _without_record_context_memory(active_context)
        if not invalidated:
            return active_context
        if chat_session_service and user_id and session_id:
            try:
                cleaned_context = chat_session_service.update_session_scope(
                    session_id=session_id,
                    business_id=business_id,
                    user_id=user_id,
                    session_scope=cleaned_context,
                )
            except ChatSessionNotFoundError:
                raise _session_not_found_error(session_id, active_context) from None
            except Exception as exc:
                logger.warning(
                    "Failed to persist Ask AI selected-record memory invalidation",
                    component="AskAiProxyService",
                    operation="execute_query",
                    error_type=exc.__class__.__name__,
                    business_id=business_id,
                    session_id=session_id,
                    request_id=request_id,
                    reason=reason,
                )
        logger.info(
            "Invalidated Ask AI selected-record memory",
            component="AskAiProxyService",
            operation="execute_query",
            business_id=business_id,
            session_id=session_id,
            request_id=request_id,
            reason=reason,
        )
        return cleaned_context

    async def execute_query(
        self,
        *,
        request: AskAiRequest,
        identity: AskAiIdentity,
    ) -> AskAiProxyResult:
        """Execute one CE query with server-owned scoping and accounting."""
        if not identity.business_id:
            raise AskAiProxyServiceError(404, {"code": "NO_BUSINESS", "message": "Register a business first"})

        business_id = identity.business_id
        query_usage_metadata = {"idempotency_key": request.idempotency_key} if request.idempotency_key else None
        self._check_query_entitlement(identity, metadata=query_usage_metadata)

        chat_session_service = getattr(self.container, "chat_session_service", None)
        session_id = request.session_id
        session_scope = default_session_scope()
        query_lock: dict[str, Any] | None = None
        try:
            if chat_session_service and identity.ce_user_id:
                try:
                    session = chat_session_service.ensure_query_session(
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        session_id=request.session_id,
                        client_session_id=request.client_session_id,
                        first_query=request.query,
                    )
                except ChatSessionNotFoundError:
                    raise _session_not_found_error(request.session_id, session_scope) from None
                except ChatSessionClientSessionRequiredError:
                    raise _client_session_required_error() from None
                session_id = session.get("id") or request.session_id
                session_scope = normalize_session_scope(session.get("active_context") or session.get("session_scope"))
                try:
                    query_lock = chat_session_service.acquire_query_lock(
                        session_id=session_id,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                    )
                except ChatSessionNotFoundError:
                    raise _session_not_found_error(session_id, session_scope) from None
                except ChatSessionInFlightError:
                    raise _session_busy_error(session_id, session_scope) from None

            session_scope = apply_selected_context_mutation(
                current_scope=session_scope,
                mutation=request.selected_context,
                container=self.container,
                business_id=business_id,
                user_id=identity.ce_user_id,
            )
            active_tools = [str(tool).strip() for tool in (request.selected_tools or []) if str(tool).strip()]

            # Build CE request explicitly from trusted server context.
            ce_body: dict[str, Any] = {
                "query": request.query,
                "session_id": session_id,
                "active_tools": active_tools,
                "response_mode": request.response_mode,
                "data_type": request.data_type,
                "debug": request.debug,
                "metadata": {},
            }
            if request.idempotency_key:
                metadata = dict(ce_body.get("metadata") or {})
                metadata["idempotency_key"] = request.idempotency_key
                metadata["idempotency_key_present"] = True
                ce_body["metadata"] = metadata
            ce_body["business_id"] = business_id
            ce_body["user_id"] = identity.ce_user_id
            business = self.container.business_repo.get_by_id(business_id)
            if business and getattr(business, "domain", None):
                ce_body["domain"] = business.domain
            if business:
                plan_code, _, _, _ = self.container.billing_entitlements_entitlement_service.resolve_effective_plan(
                    business_id,
                    user_id=identity.entitlement_user_id,
                    legacy_plan=getattr(business, "plan", None),
                )
                ce_body["tier"] = ce_tier_for_plan(plan_code)
            ce_body["request_id"] = request.request_id or (
                f"proxy_{business_id}_{ce_body.get('session_id') or request.client_session_id or 'nosess'}"
            )
            base_ce_metadata = dict(ce_body.get("metadata") or {})

            resolved_scope = build_ce_scope_payload(
                container=self.container,
                business_id=business_id,
                session_scope=session_scope,
                query=request.query,
                request_id=ce_body["request_id"],
                session_id=session_id,
                scope_context_builder=self.scope_context_builder,
            )
            _apply_resolved_scope_to_ce_body(
                ce_body,
                base_metadata=base_ce_metadata,
                resolved_scope=resolved_scope,
            )
            active_context = resolved_scope.active_context
            scope_mode = resolved_scope.scope_mode
            if chat_session_service and identity.ce_user_id and session_id:
                try:
                    active_context = chat_session_service.update_session_scope(
                        session_id=session_id,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        session_scope=active_context,
                    )
                except ChatSessionNotFoundError:
                    raise _session_not_found_error(session_id, session_scope) from None

            if resolved_scope.empty_payload:
                empty_payload = resolved_scope.empty_payload
                empty_payload["data"]["request_id"] = ce_body["request_id"]
                append_active_context_to_payload(empty_payload, session_id=session_id, active_context=active_context)
                outcome = _persist_successful_query_turn(
                    container=self.container,
                    request=request,
                    ce_body=ce_body,
                    payload=empty_payload,
                    business_id=business_id,
                    user_id=identity.ce_user_id,
                )
                _raise_if_deleted_during_query(outcome, session_id=session_id, active_context=active_context)
                self._record_query_usage(
                    identity,
                    metadata={
                        **({"idempotency_key": request.idempotency_key} if request.idempotency_key else {}),
                        "request_id": ce_body.get("request_id"),
                        "session_id": ce_body.get("session_id") or request.session_id,
                        "record_scoped": scope_mode in {"record", "empty_record"},
                        "scope_mode": scope_mode,
                        "document_scoped": _document_scoped_from_ce_body(ce_body),
                        "linked_document_count": 0,
                    },
                )
                return AskAiProxyResult(status_code=200, content=empty_payload)

            ce_attempt = 0
            while True:
                filters = ce_body.get("filters") or {}
                document_scoped = bool(
                    filters.get("document_id") or filters.get("document_ids")
                )
                request_started = time.perf_counter()

                try:
                    resp = await self.context_engine_adapter.execute_query_proxy(
                        ce_body,
                        timeout_seconds=self.settings.effective_context_engine_query_timeout_seconds,
                        request_id=ce_body.get("request_id"),
                    )
                    duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
                    headers = _proxy_trace_headers(resp.headers)
                    payload = resp.payload
                    if payload is not None:
                        counts = _ce_response_counts(payload)
                        if resp.status_code != 200:
                            active_context = self._invalidate_record_memory_for_next_turn(
                                active_context=active_context,
                                chat_session_service=chat_session_service,
                                business_id=business_id,
                                user_id=identity.ce_user_id,
                                session_id=session_id,
                                request_id=ce_body.get("request_id"),
                                reason="ce_error",
                            )
                            logger.warning(
                                "Context Engine error",
                                component="AskAiProxyService",
                                operation="execute_query",
                                status=resp.status_code,
                                ce_error_code=_safe_ce_error_code(payload),
                                payload_length=len(resp.text or ""),
                                business_id=business_id,
                                session_id=request.session_id,
                                request_id=ce_body.get("request_id"),
                                duration_ms=duration_ms,
                                document_scoped=document_scoped,
                                scope_mode=scope_mode,
                                **counts,
                            )
                            raise AskAiProxyServiceError(
                                _safe_ce_proxy_status(resp.status_code),
                                _query_error_detail(
                                    code="CE_ERROR",
                                    message="Ask AI is temporarily unavailable. Please try again.",
                                    session_id=session_id,
                                    active_context=active_context,
                                ),
                            )

                        if _record_context_memory_needs_rebuild(ce_body, payload):
                            memory_source = _record_context_memory_source(ce_body)
                            memory_status = _record_context_memory_status(payload) or "unknown"
                            active_context = self._invalidate_record_memory_for_next_turn(
                                active_context=active_context,
                                chat_session_service=chat_session_service,
                                business_id=business_id,
                                user_id=identity.ce_user_id,
                                session_id=session_id,
                                request_id=ce_body.get("request_id"),
                                reason=f"record_memory_{memory_status}",
                            )
                            if memory_source == "stored_session_scope" and ce_attempt == 0:
                                resolved_scope = build_ce_scope_payload(
                                    container=self.container,
                                    business_id=business_id,
                                    session_scope=active_context,
                                    query=request.query,
                                    request_id=ce_body["request_id"],
                                    session_id=session_id,
                                    scope_context_builder=self.scope_context_builder,
                                )
                                _apply_resolved_scope_to_ce_body(
                                    ce_body,
                                    base_metadata=base_ce_metadata,
                                    resolved_scope=resolved_scope,
                                )
                                active_context = resolved_scope.active_context
                                scope_mode = resolved_scope.scope_mode
                                if chat_session_service and identity.ce_user_id and session_id:
                                    try:
                                        active_context = chat_session_service.update_session_scope(
                                            session_id=session_id,
                                            business_id=business_id,
                                            user_id=identity.ce_user_id,
                                            session_scope=active_context,
                                        )
                                    except ChatSessionNotFoundError:
                                        raise _session_not_found_error(session_id, session_scope) from None
                                if resolved_scope.empty_payload:
                                    empty_payload = resolved_scope.empty_payload
                                    empty_payload["data"]["request_id"] = ce_body["request_id"]
                                    append_active_context_to_payload(
                                        empty_payload,
                                        session_id=session_id,
                                        active_context=active_context,
                                    )
                                    outcome = _persist_successful_query_turn(
                                        container=self.container,
                                        request=request,
                                        ce_body=ce_body,
                                        payload=empty_payload,
                                        business_id=business_id,
                                        user_id=identity.ce_user_id,
                                    )
                                    _raise_if_deleted_during_query(
                                        outcome,
                                        session_id=session_id,
                                        active_context=active_context,
                                    )
                                    self._record_query_usage(
                                        identity,
                                        metadata={
                                            **(
                                                {"idempotency_key": request.idempotency_key}
                                                if request.idempotency_key
                                                else {}
                                            ),
                                            "request_id": ce_body.get("request_id"),
                                            "session_id": ce_body.get("session_id") or request.session_id,
                                            "record_scoped": scope_mode in {"record", "empty_record"},
                                            "scope_mode": scope_mode,
                                            "document_scoped": _document_scoped_from_ce_body(ce_body),
                                            "linked_document_count": 0,
                                        },
                                    )
                                    return AskAiProxyResult(status_code=200, content=empty_payload)
                                ce_attempt += 1
                                logger.info(
                                    "Retrying Ask AI query with rebuilt selected-record context",
                                    component="AskAiProxyService",
                                    operation="execute_query",
                                    business_id=business_id,
                                    session_id=session_id,
                                    request_id=ce_body.get("request_id"),
                                    record_context_memory_status=memory_status,
                                )
                                continue

                        if resolved_scope.record_scope_metadata:
                            _append_record_scope_metadata(
                                payload,
                                resolved_scope.record_scope_metadata,
                                effective_session_id=session_id,
                            )
                        append_active_context_to_payload(payload, session_id=session_id, active_context=active_context)
                        logger.info(
                            "Context Engine query completed",
                            component="AskAiProxyService",
                            operation="execute_query",
                            status=resp.status_code,
                            business_id=business_id,
                            session_id=ce_body.get("session_id") or request.session_id,
                            request_id=ce_body.get("request_id"),
                            duration_ms=duration_ms,
                            document_scoped=document_scoped,
                            scope_mode=scope_mode,
                            **counts,
                        )
                        if document_scoped and counts["tool_count"] > 0 and counts["source_count"] == 0:
                            logger.warning(
                                "Context Engine document-scoped response missing source refs",
                                component="AskAiProxyService",
                                operation="execute_query",
                                business_id=business_id,
                                session_id=ce_body.get("session_id") or request.session_id,
                                request_id=ce_body.get("request_id"),
                                duration_ms=duration_ms,
                                document_scoped=True,
                                scope_mode=scope_mode,
                                **counts,
                            )
                        outcome = _persist_successful_query_turn(
                            container=self.container,
                            request=request,
                            ce_body=ce_body,
                            payload=payload,
                            business_id=business_id,
                            user_id=identity.ce_user_id,
                        )
                        _raise_if_deleted_during_query(outcome, session_id=session_id, active_context=active_context)
                        self._record_query_usage(
                            identity,
                            metadata={
                                **({"idempotency_key": request.idempotency_key} if request.idempotency_key else {}),
                                "request_id": ce_body.get("request_id"),
                                "session_id": ce_body.get("session_id") or request.session_id,
                                "document_scoped": document_scoped,
                                "record_scoped": scope_mode in {"record", "empty_record"},
                                "scope_mode": scope_mode,
                            },
                        )
                        return AskAiProxyResult(status_code=resp.status_code, content=payload, headers=headers)

                    active_context = self._invalidate_record_memory_for_next_turn(
                        active_context=active_context,
                        chat_session_service=chat_session_service,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        session_id=session_id,
                        request_id=ce_body.get("request_id"),
                        reason="ce_non_json",
                    )
                    logger.warning(
                        "Context Engine returned non-JSON payload",
                        component="AskAiProxyService",
                        operation="execute_query",
                        status=resp.status_code,
                        payload_length=len(resp.text or ""),
                        business_id=business_id,
                        session_id=request.session_id,
                        request_id=ce_body.get("request_id"),
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        scope_mode=scope_mode,
                    )
                    raise AskAiProxyServiceError(
                        resp.status_code,
                        _query_error_detail(
                            code="CE_ERROR",
                            message="Ask AI is temporarily unavailable. Please try again.",
                            session_id=session_id,
                            active_context=active_context,
                        ),
                    )
                except ContextEngineTimeoutError:
                    duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
                    active_context = self._invalidate_record_memory_for_next_turn(
                        active_context=active_context,
                        chat_session_service=chat_session_service,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        session_id=session_id,
                        request_id=ce_body.get("request_id"),
                        reason="ce_timeout",
                    )
                    logger.warning(
                        "Context Engine query timed out",
                        component="AskAiProxyService",
                        operation="execute_query",
                        business_id=business_id,
                        session_id=request.session_id,
                        request_id=ce_body.get("request_id"),
                        timeout_seconds=self.settings.effective_context_engine_query_timeout_seconds,
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        scope_mode=scope_mode,
                    )
                    raise AskAiProxyServiceError(
                        504,
                        _query_error_detail(
                            code="CE_TIMEOUT",
                            message="AI processing timed out. Please try again.",
                            session_id=session_id,
                            active_context=active_context,
                        ),
                    ) from None
                except AskAiProxyServiceError:
                    raise
                except Exception as exc:
                    duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
                    active_context = self._invalidate_record_memory_for_next_turn(
                        active_context=active_context,
                        chat_session_service=chat_session_service,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        session_id=session_id,
                        request_id=ce_body.get("request_id"),
                        reason="ce_unavailable",
                    )
                    logger.error(
                        "Context Engine proxy failed",
                        component="AskAiProxyService",
                        operation="execute_query",
                        error_type=exc.__class__.__name__,
                        business_id=business_id,
                        session_id=request.session_id,
                        request_id=ce_body.get("request_id"),
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        scope_mode=scope_mode,
                    )
                    raise AskAiProxyServiceError(
                        502,
                        _query_error_detail(
                            code="CE_UNAVAILABLE",
                            message="AI service temporarily unavailable",
                            session_id=session_id,
                            active_context=active_context,
                        )
                    ) from exc
        finally:
            if query_lock and chat_session_service and identity.ce_user_id:
                try:
                    chat_session_service.release_query_lock(
                        session_id=str(query_lock.get("session_id") or session_id or ""),
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                        lock_id=str(query_lock.get("lock_id") or ""),
                    )
                except Exception as exc:
                    logger.error(
                        "Failed to release Ask AI query lock",
                        component="AskAiProxyService",
                        operation="execute_query",
                        error_type=exc.__class__.__name__,
                        business_id=business_id,
                        session_id=str(query_lock.get("session_id") or session_id or ""),
                        request_id=request.request_id,
                    )

    async def get_session_summary(
        self,
        *,
        session_id: str,
        identity: AskAiIdentity,
    ) -> AskAiProxyResult:
        """Proxy a CE session-summary lookup without exposing CE credentials."""
        if not identity.business_id:
            raise AskAiProxyServiceError(404, {"code": "NO_BUSINESS", "message": "Register a business first"})

        request_started = time.perf_counter()
        try:
            resp = await self.context_engine_adapter.get_session_summary_proxy(
                session_id,
                business_id=identity.business_id,
                user_id=identity.ce_user_id,
                timeout_seconds=self.settings.context_engine_session_summary_timeout_seconds,
            )
            elapsed_ms = round((time.perf_counter() - request_started) * 1000, 2)
            headers = _proxy_trace_headers(resp.headers)
            if resp.status_code == 200 and resp.payload is not None:
                logger.info(
                    "Context Engine session summary completed",
                    component="AskAiProxyService",
                    operation="get_session_summary",
                    status=resp.status_code,
                    business_id=identity.business_id,
                    session_id=session_id,
                    duration_ms=elapsed_ms,
                )
                return AskAiProxyResult(status_code=200, content=resp.payload, headers=headers)
            logger.warning(
                "Context Engine session summary error",
                component="AskAiProxyService",
                operation="get_session_summary",
                status=resp.status_code,
                payload_length=len(resp.text or ""),
                business_id=identity.business_id,
                session_id=session_id,
                duration_ms=elapsed_ms,
            )
            raise AskAiProxyServiceError(
                resp.status_code,
                {"code": "CE_ERROR", "message": "Could not load session summary"},
            )
        except ContextEngineTimeoutError:
            elapsed_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.warning(
                "Context Engine session summary timed out",
                component="AskAiProxyService",
                operation="get_session_summary",
                business_id=identity.business_id,
                session_id=session_id,
                timeout_seconds=self.settings.context_engine_session_summary_timeout_seconds,
                duration_ms=elapsed_ms,
            )
            raise AskAiProxyServiceError(
                504,
                {
                    "code": "CE_TIMEOUT",
                    "message": "Session summary timed out. Please try again.",
                },
            ) from None
        except AskAiProxyServiceError:
            raise
        except ContextEngineUnavailableError as exc:
            elapsed_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.error(
                "Context Engine session summary proxy failed",
                component="AskAiProxyService",
                operation="get_session_summary",
                error_type=exc.__class__.__name__,
                business_id=identity.business_id,
                session_id=session_id,
                duration_ms=elapsed_ms,
            )
            raise AskAiProxyServiceError(
                502,
                {
                    "code": "CE_UNAVAILABLE",
                    "message": "AI service temporarily unavailable",
                },
            ) from exc
