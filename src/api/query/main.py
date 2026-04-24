"""
Lambda handler for AI Query proxy.

Proxies query requests to Context Engine via internal ALB.
This bypasses the 30s API Gateway HTTP API timeout by routing
through the Business Service REST API Gateway (Lambda timeout: 60s).

Handles: POST /v1/query
"""

from src.api._shared import (
	handle_errors, require_auth, require_business,
	parse_body, ok, error_response,
)


@handle_errors
def handler(event, context, request_id=""):
	from container import get_container
	from exceptions import register_business_exceptions
	register_business_exceptions()

	c = get_container()
	method = event.get("httpMethod", "GET")
	path = event.get("path", "")

	if method == "OPTIONS":
		return ok({}, request_id)

	user = require_auth(event, c.auth_service)
	bid = require_business(user)
	settings = c.settings

	if method == "GET" and "/session/" in path and path.endswith("/summary"):
		session_id = _extract_session_id(path, event.get("pathParameters") or {})
		if not session_id:
			return error_response(400, "MISSING_SESSION_ID", "session_id is required", request_id)

		import httpx
		ce_url = f"{settings.context_engine_url}/v1/context-engine/session/{session_id}/summary"
		try:
			with httpx.Client(timeout=settings.context_engine_session_summary_timeout_seconds) as client:
				resp = client.get(ce_url, params={"business_id": bid}, headers=settings.context_engine_auth_headers)
				return ok(resp.json(), request_id) if resp.status_code == 200 else error_response(
					resp.status_code, "CE_ERROR", resp.text[:500], request_id)
		except httpx.TimeoutException:
			return error_response(504, "CE_TIMEOUT", "Session summary timed out. Please try again.", request_id)
		except Exception:
			return error_response(502, "CE_UNAVAILABLE", "AI service temporarily unavailable", request_id)

	if method != "POST":
		return error_response(405, "METHOD_NOT_ALLOWED", "Only POST and summary GET are allowed", request_id)

	body = parse_body(event)
	if not body or not body.get("query"):
		return error_response(400, "MISSING_QUERY", "query field is required", request_id)

	# Inject business_id and user_id from auth token (don't trust client)
	body["business_id"] = bid
	body["user_id"] = user.get("id") or user.get("sub")

	import httpx
	ce_url = f"{settings.context_engine_url}/v1/context-engine"

	try:
		with httpx.Client(timeout=settings.context_engine_query_timeout_seconds) as client:
			resp = client.post(ce_url, json=body, headers=settings.context_engine_auth_headers)
			return ok(resp.json(), request_id) if resp.status_code == 200 else error_response(
				resp.status_code, "CE_ERROR", resp.text[:500], request_id)
	except httpx.TimeoutException:
		return error_response(504, "CE_TIMEOUT", "AI processing timed out. Please try again.", request_id)
	except Exception as e:
		return error_response(502, "CE_UNAVAILABLE", "AI service temporarily unavailable", request_id)


def _extract_session_id(path: str, path_parameters: dict) -> str:
	"""Extract session_id from API Gateway pathParameters or /session/{id}/summary path."""
	for key in ("session_id", "proxy"):
		value = path_parameters.get(key)
		if key == "session_id" and value:
			return str(value)
		if key == "proxy" and value:
			parts = str(value).strip("/").split("/")
			if "session" in parts:
				index = parts.index("session")
				if len(parts) > index + 1:
					return parts[index + 1]
	parts = path.strip("/").split("/")
	if "session" in parts:
		index = parts.index("session")
		if len(parts) > index + 1:
			return parts[index + 1]
	return ""
