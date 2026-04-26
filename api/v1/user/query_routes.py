"""
AI Query Proxy Routes.

Proxies query requests to Context Engine. This route exists so the frontend
can call through the Business Service REST API Gateway (Lambda: 60s timeout)
instead of the HTTP API Gateway (hard 30s limit).

POST /v1/query → Context Engine /v1/context-engine
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.v1.auth.dependencies import get_current_user
from config.settings import get_settings
from shared_layer.exceptions import api_handler
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service.query-proxy")

router=APIRouter(prefix="/query", tags=["ai-query"])


def _proxy_trace_headers(source_headers: Any) -> Dict[str, str]:
	trace_id=source_headers.get("X-Trace-ID") or source_headers.get("X-Trace-Id")
	return {"X-Trace-ID": trace_id} if trace_id else {}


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
	ce_url=f"{settings.context_engine_url}/v1/context-engine"
	
	# Build CE request — inject auth context, don't trust client
	ce_body=request.model_dump(exclude_none=True)
	ce_body["business_id"]=business_id
	ce_body["user_id"]=current_user.get("id") or current_user.get("sub")
	ce_body["request_id"]=request.request_id or f"proxy_{business_id}_{request.session_id or 'nosess'}"
	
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
					logger.warning("Context Engine error", status=resp.status_code, body=resp.text[:200],
								   business_id=business_id)
				return JSONResponse(status_code=resp.status_code, content=payload, headers=headers)
			logger.warning("Context Engine returned non-JSON payload", status=resp.status_code, body=resp.text[:200],
						   business_id=business_id)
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
			logger.warning("Context Engine session summary error", status=resp.status_code, body=resp.text[:200],
						   business_id=business_id, session_id=session_id)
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
