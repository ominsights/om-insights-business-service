"""
Lambda handler for AI Query proxy.

Proxies query requests to Context Engine via internal ALB.
This bypasses the 30s API Gateway HTTP API timeout by routing
through the Business Service REST API Gateway (Lambda timeout: 60s).

Handles: POST /v1/query
"""

from src.api._shared import (
	handle_errors,
	require_auth,
	require_business,
	parse_body,
	ok,
	error_response,
	response,
)


def _ce_tier_from_plan(plan: str | None) -> str:
	"""Normalize Business.plan values into CE tier labels."""
	normalized=(plan or "").strip().lower()
	if normalized=="enterprise":
		return "enterprise"
	if normalized in {"professional", "pro"}:
		return "pro"
	return "free"


def _resolve_single_document_scope(container, business_id: str, body: dict) -> None:
	"""Mirror the FastAPI proxy's filename → document_id enrichment."""
	if (body.get("filters") or {}).get("document_id"):
		return
	document_filenames=body.get("document_filenames") or []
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
	filters=dict(body.get("filters") or {})
	filters["document_id"]=str(document_id)
	body["filters"]=filters


@handle_errors
def handler(event, context, request_id=""):
	from container import get_container
	from exceptions import register_business_exceptions
	register_business_exceptions()
	
	c=get_container()
	method=event.get("httpMethod", "GET")
	path=event.get("path", "")
	
	if method=="OPTIONS":
		return ok({}, request_id)
	
	user=require_auth(event, c.auth_service)
	bid=require_business(user)
	settings=c.settings
	
	if method=="GET" and "/session/" in path and path.endswith("/summary"):
		session_id=_extract_session_id(path, event.get("pathParameters") or {})
		if not session_id:
			return error_response(400, "MISSING_SESSION_ID", "session_id is required", request_id)
		
		import httpx
		ce_url=f"{settings.context_engine_url}/v1/context-engine/session/{session_id}/summary"
		try:
			with httpx.Client(timeout=settings.context_engine_session_summary_timeout_seconds) as client:
				resp=client.get(ce_url, params={"business_id": bid}, headers=settings.context_engine_auth_headers)
				return _forward_ce_response(resp, request_id=request_id, fallback_message="Could not load session summary")
		except httpx.TimeoutException:
			return error_response(504, "CE_TIMEOUT", "Session summary timed out. Please try again.", request_id)
		except Exception:
			return error_response(502, "CE_UNAVAILABLE", "AI service temporarily unavailable", request_id)
	
	if method!="POST":
		return error_response(405, "METHOD_NOT_ALLOWED", "Only POST and summary GET are allowed", request_id)
	
	body=parse_body(event)
	if not body or not body.get("query"):
		return error_response(400, "MISSING_QUERY", "query field is required", request_id)

	idempotency_key=body.get("idempotency_key")
	if idempotency_key:
		metadata=dict(body.get("metadata") or {})
		metadata["idempotency_key"]=idempotency_key
		metadata["idempotency_key_present"]=True
		body["metadata"]=metadata
	
	# Inject business_id and user_id from auth token (don't trust client)
	body["business_id"]=bid
	body["user_id"]=user.get("id") or user.get("sub")
	business=c.business_repo.get_by_id(bid)
	if business and getattr(business, "domain", None):
		body["domain"]=business.domain
	if business:
		body["tier"]=_ce_tier_from_plan(getattr(business, "plan", None))
	_resolve_single_document_scope(c, bid, body)
	
	import httpx
	ce_url=f"{settings.context_engine_url}/v1/context-engine"
	
	try:
		with httpx.Client(timeout=settings.context_engine_query_timeout_seconds) as client:
			resp=client.post(ce_url, json=body, headers=settings.context_engine_auth_headers)
			return _forward_ce_response(resp, request_id=request_id, fallback_message="AI processing failed")
	except httpx.TimeoutException:
		return error_response(504, "CE_TIMEOUT", "AI processing timed out. Please try again.", request_id)
	except Exception as e:
		return error_response(502, "CE_UNAVAILABLE", "AI service temporarily unavailable", request_id)


def _extract_session_id(path: str, path_parameters: dict) -> str:
	"""Extract session_id from API Gateway pathParameters or /session/{id}/summary path."""
	for key in ("session_id", "proxy"):
		value=path_parameters.get(key)
		if key=="session_id" and value:
			return str(value)
		if key=="proxy" and value:
			parts=str(value).strip("/").split("/")
			if "session" in parts:
				index=parts.index("session")
				if len(parts) > index + 1:
					return parts[index + 1]
	parts=path.strip("/").split("/")
	if "session" in parts:
		index=parts.index("session")
		if len(parts) > index + 1:
			return parts[index + 1]
	return ""


def _forward_ce_response(resp, *, request_id: str, fallback_message: str) -> dict:
	"""Preserve CE JSON payloads and trace headers across the Lambda proxy path."""
	try:
		payload=resp.json()
	except ValueError:
		payload=None
	if payload is None:
		return error_response(resp.status_code, "CE_ERROR", fallback_message, request_id)

	proxy_response=response(resp.status_code, payload, request_id)
	trace_id=resp.headers.get("X-Trace-ID") or resp.headers.get("X-Trace-Id")
	if trace_id:
		proxy_response["headers"]["X-Trace-ID"]=trace_id
	return proxy_response
