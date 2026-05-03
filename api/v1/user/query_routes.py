"""
AI Query Proxy Routes.

Proxies query requests to Context Engine. This route exists so the frontend
can call through the Business Service instead of reaching Context Engine
directly. Production timeout behavior is controlled by the deployed front door:
HTTP API stacks must keep this proxy timeout below the edge deadline, while
REST API stacks may opt into a longer explicit integration timeout.

POST /v1/query → Context Engine /v1/context-engine
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.v1.auth.dependencies import get_current_user
from container import get_container
from config.settings import get_settings
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service.query-proxy")

router=APIRouter(prefix="/query", tags=["ai-query"])


def _ce_tier_from_plan(plan: Optional[str]) -> str:
	"""Normalize Business.plan values into CE tier labels."""
	normalized=(plan or "").strip().lower()
	if normalized=="enterprise":
		return "enterprise"
	if normalized in {"professional", "pro"}:
		return "pro"
	return "free"


def _proxy_trace_headers(source_headers: Any) -> Dict[str, str]:
	trace_id=source_headers.get("X-Trace-ID") or source_headers.get("X-Trace-Id")
	return {"X-Trace-ID": trace_id} if trace_id else {}


def _resolve_single_document_scope(container, business_id: str, ce_body: Dict[str, Any]) -> None:
	"""
	Translate a single UI-selected filename into a strict document_id filter.

	The frontend often knows the filename but not the canonical document_id. We
	resolve that once at the Business Service boundary so CE/MCP retrieval stays
	document-scoped without guessing.
	"""
	if (ce_body.get("filters") or {}).get("document_id"):
		return
	document_filenames=ce_body.get("document_filenames") or []
	unique_filenames=[
		name for name in dict.fromkeys(
			str(filename).strip() for filename in document_filenames if str(filename).strip()
		)
	]
	if len(unique_filenames) != 1:
		return
	filename=unique_filenames[0]
	matches=container.document_repo.search_by_filename(business_id, filename, limit=5)
	exact_matches=[
		doc for doc in matches
		if str(doc.get("filename", "")).strip().lower() == filename.lower()
	]
	if len(exact_matches) != 1:
		return
	document_id=exact_matches[0].get("document_id") or exact_matches[0].get("_id")
	if not document_id:
		return
	filters=dict(ce_body.get("filters") or {})
	filters["document_id"]=str(document_id)
	ce_body["filters"]=filters


def _safe_ce_error_code(payload: Any) -> str:
	"""Extract a non-sensitive CE error code without assuming one error shape."""
	if not isinstance(payload, dict):
		return "UNKNOWN"
	error = payload.get("error")
	if isinstance(error, dict):
		return str(error.get("code") or payload.get("error_code") or "UNKNOWN")[:80]
	if payload.get("error_code"):
		return str(payload.get("error_code"))[:80]
	if isinstance(error, str) and error:
		return "CE_ERROR"
	return "UNKNOWN"


class QueryProxyRequest(BaseModel):
	"""Proxy request — most fields forwarded as-is to Context Engine."""
	request_id: Optional[str]=None
	query: str=Field(..., min_length=1, description="User query")
	session_id: Optional[str]=None
	domain: Optional[str]=None
	tier: Optional[str]=None
	active_tools: Optional[list]=None
	document_filenames: Optional[list]=None
	response_mode: Optional[str]="auto"
	data_type: Optional[str]=None
	idempotency_key: Optional[str]=Field(None, max_length=100, description="Client-generated retry correlation key")
	filters: Optional[Dict[str, Any]]=None
	metadata: Optional[Dict[str, Any]]=None
	debug: bool=False


@router.post("", summary="Execute AI query",
			 description="Proxies query to Context Engine with authenticated business context.")
@api_handler()
async def execute_query(request: QueryProxyRequest, current_user: dict = Depends(get_current_user), ):
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404, detail={"code": "NO_BUSINESS", "message": "Register a business first"})

	import httpx
	settings=get_settings()
	container=get_container()
	ce_url=f"{settings.context_engine_url}/v1/context-engine"

	# Build CE request — inject auth context, don't trust client
	ce_body=request.model_dump(exclude_none=True)
	if request.idempotency_key:
		metadata=dict(ce_body.get("metadata") or {})
		metadata["idempotency_key"]=request.idempotency_key
		metadata["idempotency_key_present"]=True
		ce_body["metadata"]=metadata
	ce_body["business_id"]=business_id
	ce_body["user_id"]=current_user.get("id") or current_user.get("sub")
	ce_body["request_id"]=request.request_id or f"proxy_{business_id}_{request.session_id or 'nosess'}"
	business=container.business_repo.get_by_id(business_id)
	if business and getattr(business, "domain", None):
		ce_body["domain"]=business.domain
	if business:
		ce_body["tier"]=_ce_tier_from_plan(getattr(business, "plan", None))
	_resolve_single_document_scope(container, business_id, ce_body)
	
	try:
		async with httpx.AsyncClient(timeout=settings.context_engine_query_timeout_seconds) as client:
			resp=await client.post(ce_url, json=ce_body, headers=settings.context_engine_auth_headers)
			headers=_proxy_trace_headers(resp.headers)
			try:
				payload=resp.json()
			except ValueError:
				payload=None
			if payload is not None:
				if resp.status_code != 200:
					logger.warning("Context Engine error", status=resp.status_code,
								   ce_error_code=_safe_ce_error_code(payload), payload_length=len(resp.text or ""),
								   business_id=business_id)
				return JSONResponse(status_code=resp.status_code, content=payload, headers=headers)
			logger.warning("Context Engine returned non-JSON payload", status=resp.status_code,
						   payload_length=len(resp.text or ""), business_id=business_id)
			raise HTTPException(status_code=resp.status_code,
								detail={"code": "CE_ERROR", "message": "AI processing failed"})
	except httpx.TimeoutException:
		raise HTTPException(status_code=504,
							detail={"code": "CE_TIMEOUT", "message": "AI processing timed out. Please try again."})
	except HTTPException:
		raise
	except Exception as e:
		logger.error("Context Engine proxy failed", error=str(e), business_id=business_id)
		raise HTTPException(status_code=502,
							detail={"code": "CE_UNAVAILABLE", "message": "AI service temporarily unavailable"})


@router.get("/session/{session_id}/summary", summary="Get AI session summary",
			description="Proxies session summary lookup to Context Engine without exposing CE credentials to the browser.")
@api_handler()
async def get_session_summary(session_id: str, current_user: dict = Depends(get_current_user), ):
	business_id=current_user.get("business_id")
	if not business_id:
		raise HTTPException(status_code=404, detail={"code": "NO_BUSINESS", "message": "Register a business first"})
	
	import httpx
	settings=get_settings()
	ce_url=f"{settings.context_engine_url}/v1/context-engine/session/{session_id}/summary"
	
	try:
		async with httpx.AsyncClient(timeout=settings.context_engine_session_summary_timeout_seconds) as client:
			resp=await client.get(ce_url, params={"business_id": business_id},
				headers=settings.context_engine_auth_headers, )
			headers=_proxy_trace_headers(resp.headers)
			if resp.status_code==200:
				return JSONResponse(status_code=200, content=resp.json(), headers=headers)
			logger.warning("Context Engine session summary error", status=resp.status_code,
						   payload_length=len(resp.text or ""), business_id=business_id, session_id=session_id)
			raise HTTPException(status_code=resp.status_code,
								detail={"code": "CE_ERROR", "message": "Could not load session summary"})
	except httpx.TimeoutException:
		raise HTTPException(status_code=504,
							detail={"code": "CE_TIMEOUT", "message": "Session summary timed out. Please try again."})
	except HTTPException:
		raise
	except Exception as e:
		logger.error("Context Engine session summary proxy failed", error=str(e), business_id=business_id,
					 session_id=session_id)
		raise HTTPException(status_code=502,
							detail={"code": "CE_UNAVAILABLE", "message": "AI service temporarily unavailable"})
