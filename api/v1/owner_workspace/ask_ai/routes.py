"""Thin FastAPI routes for the Business Service Ask AI proxy.

The service layer owns CE request construction, record scoping, entitlement
usage, and persistence. Keep this file focused on HTTP dependency injection and
response serialization.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from shared_layer.exceptions import api_handler

from api.v1.owner_workspace.dependencies import (
    BusinessOwnerContext,
    get_ask_ai_proxy_service,
    get_business_owner,
)
from models.ask_ai.schemas import AskAiRequest
from services.ask_ai.ask_ai_proxy_service import (
    AskAiIdentity,
    AskAiProxyService,
    AskAiProxyServiceError,
)

router = APIRouter(prefix="/query", tags=["ask-ai"])


def _to_http_exception(exc: AskAiProxyServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail, headers=exc.headers)


@router.post(
    "",
    summary="Execute Ask AI query",
    description="Proxies query to Context Engine with authenticated business context.",
)
@api_handler()
async def execute_query(
    request: AskAiRequest,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: AskAiProxyService = Depends(get_ask_ai_proxy_service),
):
    """Execute one Ask AI request for the authenticated business owner."""
    identity = AskAiIdentity.from_user(owner.user, business_id=owner.business_id)
    try:
        result = await service.execute_query(request=request, identity=identity)
    except AskAiProxyServiceError as exc:
        raise _to_http_exception(exc) from exc
    return JSONResponse(status_code=result.status_code, content=result.content, headers=result.headers)


@router.get(
    "/session/{session_id}/summary",
    summary="Get Ask AI session summary",
    description="Proxies session summary lookup to Context Engine without exposing CE credentials to the browser.",
)
@api_handler()
async def get_session_summary(
    session_id: str,
    owner: BusinessOwnerContext = Depends(get_business_owner),
    service: AskAiProxyService = Depends(get_ask_ai_proxy_service),
):
    """Load a CE-generated session summary for one authenticated workspace."""
    identity = AskAiIdentity.from_user(owner.user, business_id=owner.business_id)
    try:
        result = await service.get_session_summary(session_id=session_id, identity=identity)
    except AskAiProxyServiceError as exc:
        raise _to_http_exception(exc) from exc
    return JSONResponse(status_code=result.status_code, content=result.content, headers=result.headers)
