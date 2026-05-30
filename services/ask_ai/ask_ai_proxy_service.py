"""Business Service orchestration for the Ask AI proxy.

The HTTP route should only authenticate, call this service, and serialize the
result. This service owns the trusted CE request body, entitlement usage, and
CE timeout/error translation while helper modules own record scope,
observability, and persistence details.
"""

from __future__ import annotations

import time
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
from services.common.plan_tiers import ce_tier_for_plan
from services.context_engine.errors import (
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.dispatch.record_scope import build_record_scope_context

logger = StructuredLogger.get_logger("business-service.ask-ai-proxy")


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
        if chat_session_service and identity.ce_user_id:
            session = chat_session_service.ensure_query_session(
                business_id=business_id,
                user_id=identity.ce_user_id,
                session_id=request.session_id,
                client_session_id=request.client_session_id,
                first_query=request.query,
            )
            session_id = session.get("id") or request.session_id
            session_scope = normalize_session_scope(session.get("active_context") or session.get("session_scope"))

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

        resolved_scope = build_ce_scope_payload(
            container=self.container,
            business_id=business_id,
            session_scope=session_scope,
            query=request.query,
            request_id=ce_body["request_id"],
            session_id=session_id,
            scope_context_builder=self.scope_context_builder,
        )
        if resolved_scope.filters:
            ce_body["filters"] = resolved_scope.filters
        ce_body["metadata"] = {**dict(ce_body.get("metadata") or {}), **resolved_scope.metadata}
        if resolved_scope.record_context:
            ce_body["record_context"] = resolved_scope.record_context
        active_context = resolved_scope.active_context
        scope_mode = resolved_scope.scope_mode
        if chat_session_service and identity.ce_user_id and session_id:
            active_context = chat_session_service.update_session_scope(
                session_id=session_id,
                business_id=business_id,
                user_id=identity.ce_user_id,
                session_scope=active_context,
            )

        if resolved_scope.empty_payload:
            empty_payload = resolved_scope.empty_payload
            empty_payload["data"]["request_id"] = ce_body["request_id"]
            append_active_context_to_payload(empty_payload, session_id=session_id, active_context=active_context)
            _persist_successful_query_turn(
                container=self.container,
                request=request,
                ce_body=ce_body,
                payload=empty_payload,
                business_id=business_id,
                user_id=identity.ce_user_id,
            )
            self._record_query_usage(
                identity,
                metadata={
                    **({"idempotency_key": request.idempotency_key} if request.idempotency_key else {}),
                    "request_id": ce_body.get("request_id"),
                    "session_id": ce_body.get("session_id") or request.session_id,
                    "record_scoped": scope_mode in {"record", "empty_record"},
                    "scope_mode": scope_mode,
                    "document_scoped": True,
                    "linked_document_count": 0,
                },
            )
            return AskAiProxyResult(status_code=200, content=empty_payload)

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
                else:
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
                    _persist_successful_query_turn(
                        container=self.container,
                        request=request,
                        ce_body=ce_body,
                        payload=payload,
                        business_id=business_id,
                        user_id=identity.ce_user_id,
                    )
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
                ),
            ) from exc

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
