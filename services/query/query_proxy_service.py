"""Business Service orchestration for the AI query proxy.

The HTTP route should only authenticate, call this service, and serialize the
result. This service owns the trusted CE request body, entitlement usage, and
CE timeout/error translation while helper modules own record scope,
observability, and persistence details.
"""

from __future__ import annotations

import time
from typing import Any

from shared_layer.logging import StructuredLogger

from adapters.context_engine_adapter import (
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from exceptions import EntitlementDeniedException
from models.business_mode.enums import ActionKey
from models.query.schemas import QueryProxyRequest
from services.common.plan_tiers import ce_tier_for_plan
from services.query.dependencies import QueryProxyDependencies, RecordScopeBuilder
from services.query.document_scope import _resolve_single_document_scope
from services.query.observability import (
    _ce_response_counts,
    _proxy_trace_headers,
    _safe_ce_error_code,
)
from services.query.persistence import _persist_successful_query_turn
from services.query.record_scope import (
    _append_matter_scope_metadata,
    _append_project_scope_metadata,
    _apply_matter_record_scope,
    _apply_project_record_scope,
    _ensure_supported_record_scope,
)
from services.query.types import (
    QueryProxyIdentity,
    QueryProxyResult,
    QueryProxyServiceError,
)
from services.verticals.dispatch.record_scope import build_record_scope_context

logger = StructuredLogger.get_logger("business-service.query-proxy")


class QueryProxyService:
    """Coordinates authenticated browser query requests with Context Engine."""

    def __init__(
        self,
        *,
        settings: Any,
        dependencies: QueryProxyDependencies | None = None,
        container: Any | None = None,
        scope_context_builder: RecordScopeBuilder | None = None,
    ):
        """Initialize with explicit dependencies from the application container."""
        self.settings = settings
        if dependencies is None:
            if container is None:
                raise ValueError("QueryProxyService requires dependencies")
            dependencies = QueryProxyDependencies.from_container(
                container,
                scope_context_builder=scope_context_builder,
            )
        elif scope_context_builder is not None:
            dependencies.scope_context_builder = scope_context_builder
        self.dependencies = dependencies
        # Helper modules still expect a container-shaped object with only the
        # query ports above; this is intentionally not the root app container.
        self.container = dependencies
        self.context_engine_adapter = dependencies.context_engine_adapter
        self.scope_context_builder = (
            dependencies.scope_context_builder or build_record_scope_context
        )

    def _check_query_entitlement(
        self,
        identity: QueryProxyIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        idempotency_key = (
            str((metadata or {}).get("idempotency_key") or "").strip() or None
        )
        decision = self.container.business_mode_entitlement_service.can_perform(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            user_role=identity.user_role,
            action_key=ActionKey.QUERY.value,
            metadata=metadata,
        )
        if not decision.allowed:
            raise EntitlementDeniedException(decision.denial_detail())
        rate_decision = (
            self.container.business_mode_rate_limit_service.check_and_increment(
                business_id=identity.business_id,
                user_id=identity.entitlement_user_id,
                action_key=ActionKey.QUERY.value,
                plan_code=decision.current_plan,
                idempotency_key=idempotency_key,
            )
        )
        if not rate_decision.allowed:
            raise QueryProxyServiceError(
                429,
                rate_decision.denial_detail(),
                headers={"Retry-After": str(rate_decision.retry_after_seconds)},
            )

    def _record_query_usage(
        self,
        identity: QueryProxyIdentity,
        *,
        metadata: dict[str, Any] | None,
    ) -> None:
        plan_code, _, _, _ = (
            self.container.business_mode_entitlement_service.resolve_effective_plan(
                identity.business_id,
                user_id=identity.entitlement_user_id,
            )
        )
        self.container.business_mode_usage_service.record_usage(
            business_id=identity.business_id,
            user_id=identity.entitlement_user_id,
            action_key=ActionKey.QUERY.value,
            plan_code=plan_code,
            metadata=metadata,
        )

    async def execute_query(
        self,
        *,
        request: QueryProxyRequest,
        identity: QueryProxyIdentity,
    ) -> QueryProxyResult:
        """Execute one CE query with server-owned scoping and accounting."""
        if not identity.business_id:
            raise QueryProxyServiceError(
                404, {"code": "NO_BUSINESS", "message": "Register a business first"}
            )

        business_id = identity.business_id
        query_usage_metadata = (
            {"idempotency_key": request.idempotency_key}
            if request.idempotency_key
            else None
        )
        self._check_query_entitlement(identity, metadata=query_usage_metadata)
        # Build CE request from trusted server context; client-supplied tenant fields are ignored.
        ce_body = request.model_dump(exclude_none=True)
        _ensure_supported_record_scope(request)
        ce_body.pop("record_scope", None)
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
            plan_code, _, _, _ = (
                self.container.business_mode_entitlement_service.resolve_effective_plan(
                    business_id,
                    user_id=identity.entitlement_user_id,
                    legacy_plan=getattr(business, "plan", None),
                )
            )
            ce_body["tier"] = ce_tier_for_plan(plan_code)
        _resolve_single_document_scope(self.container, business_id, ce_body)
        matter_scope_result = _apply_matter_record_scope(
            business_id=business_id,
            request=request,
            ce_body=ce_body,
            container=self.container,
            scope_context_builder=self.scope_context_builder,
        )
        project_scope_result = (
            _apply_project_record_scope(
                business_id=business_id,
                request=request,
                ce_body=ce_body,
                container=self.container,
            )
            if not matter_scope_result
            else None
        )
        scoped_record_result = matter_scope_result or project_scope_result
        ce_body["request_id"] = request.request_id or (
            f"proxy_{business_id}_{ce_body.get('session_id') or request.session_id or 'nosess'}"
        )
        if scoped_record_result and scoped_record_result.get("empty_payload"):
            empty_payload = scoped_record_result["empty_payload"]
            empty_payload["data"]["request_id"] = ce_body["request_id"]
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
                    **(
                        {"idempotency_key": request.idempotency_key}
                        if request.idempotency_key
                        else {}
                    ),
                    "request_id": ce_body.get("request_id"),
                    "session_id": ce_body.get("session_id") or request.session_id,
                    "matter_scoped": bool(matter_scope_result),
                    "project_scoped": bool(project_scope_result),
                    "document_scoped": True,
                    "linked_document_count": 0,
                },
            )
            return QueryProxyResult(status_code=200, content=empty_payload)

        filters = ce_body.get("filters") or {}
        document_scoped = bool(
            filters.get("document_id")
            or filters.get("document_ids")
            or ce_body.get("document_filenames")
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
                        status=resp.status_code,
                        ce_error_code=_safe_ce_error_code(payload),
                        payload_length=len(resp.text or ""),
                        business_id=business_id,
                        session_id=request.session_id,
                        request_id=ce_body.get("request_id"),
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        **counts,
                    )
                else:
                    if matter_scope_result:
                        _append_matter_scope_metadata(
                            payload, matter_scope_result.get("matter_scope") or {}
                        )
                    if project_scope_result:
                        _append_project_scope_metadata(
                            payload, project_scope_result.get("project_scope") or {}
                        )
                    logger.info(
                        "Context Engine query completed",
                        status=resp.status_code,
                        business_id=business_id,
                        session_id=ce_body.get("session_id") or request.session_id,
                        request_id=ce_body.get("request_id"),
                        duration_ms=duration_ms,
                        document_scoped=document_scoped,
                        **counts,
                    )
                    if (
                        document_scoped
                        and counts["tool_count"] > 0
                        and counts["source_count"] == 0
                    ):
                        logger.warning(
                            "Context Engine document-scoped response missing source refs",
                            business_id=business_id,
                            session_id=ce_body.get("session_id")
                            or request.session_id,
                            request_id=ce_body.get("request_id"),
                            duration_ms=duration_ms,
                            document_scoped=True,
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
                            **(
                                {"idempotency_key": request.idempotency_key}
                                if request.idempotency_key
                                else {}
                            ),
                            "request_id": ce_body.get("request_id"),
                            "session_id": ce_body.get("session_id")
                            or request.session_id,
                            "document_scoped": document_scoped,
                            "matter_scoped": bool(matter_scope_result),
                            "project_scoped": bool(project_scope_result),
                        },
                    )
                return QueryProxyResult(
                    status_code=resp.status_code, content=payload, headers=headers
                )

            logger.warning(
                "Context Engine returned non-JSON payload",
                status=resp.status_code,
                payload_length=len(resp.text or ""),
                business_id=business_id,
                session_id=request.session_id,
                request_id=ce_body.get("request_id"),
                duration_ms=duration_ms,
                document_scoped=document_scoped,
            )
            raise QueryProxyServiceError(
                resp.status_code,
                {"code": "CE_ERROR", "message": "AI processing failed"},
            )
        except ContextEngineTimeoutError:
            duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.warning(
                "Context Engine query timed out",
                business_id=business_id,
                session_id=request.session_id,
                request_id=ce_body.get("request_id"),
                timeout_seconds=self.settings.effective_context_engine_query_timeout_seconds,
                duration_ms=duration_ms,
                document_scoped=document_scoped,
            )
            raise QueryProxyServiceError(
                504,
                {
                    "code": "CE_TIMEOUT",
                    "message": "AI processing timed out. Please try again.",
                },
            ) from None
        except QueryProxyServiceError:
            raise
        except Exception as exc:
            duration_ms = round((time.perf_counter() - request_started) * 1000, 2)
            logger.error(
                "Context Engine proxy failed",
                error=str(exc),
                business_id=business_id,
                session_id=request.session_id,
                request_id=ce_body.get("request_id"),
                duration_ms=duration_ms,
                document_scoped=document_scoped,
            )
            raise QueryProxyServiceError(
                502,
                {
                    "code": "CE_UNAVAILABLE",
                    "message": "AI service temporarily unavailable",
                },
            ) from exc

    async def get_session_summary(
        self,
        *,
        session_id: str,
        identity: QueryProxyIdentity,
    ) -> QueryProxyResult:
        """Proxy a CE session-summary lookup without exposing CE credentials."""
        if not identity.business_id:
            raise QueryProxyServiceError(
                404, {"code": "NO_BUSINESS", "message": "Register a business first"}
            )

        try:
            resp = await self.context_engine_adapter.get_session_summary_proxy(
                session_id,
                business_id=identity.business_id,
                user_id=identity.ce_user_id,
                timeout_seconds=self.settings.context_engine_session_summary_timeout_seconds,
            )
            headers = _proxy_trace_headers(resp.headers)
            if resp.status_code == 200 and resp.payload is not None:
                return QueryProxyResult(
                    status_code=200, content=resp.payload, headers=headers
                )
            logger.warning(
                "Context Engine session summary error",
                status=resp.status_code,
                payload_length=len(resp.text or ""),
                business_id=identity.business_id,
                session_id=session_id,
            )
            raise QueryProxyServiceError(
                resp.status_code,
                {"code": "CE_ERROR", "message": "Could not load session summary"},
            )
        except ContextEngineTimeoutError:
            raise QueryProxyServiceError(
                504,
                {
                    "code": "CE_TIMEOUT",
                    "message": "Session summary timed out. Please try again.",
                },
            ) from None
        except QueryProxyServiceError:
            raise
        except ContextEngineUnavailableError as exc:
            logger.error(
                "Context Engine session summary proxy failed",
                error=str(exc),
                business_id=identity.business_id,
                session_id=session_id,
            )
            raise QueryProxyServiceError(
                502,
                {
                    "code": "CE_UNAVAILABLE",
                    "message": "AI service temporarily unavailable",
                },
            ) from exc
