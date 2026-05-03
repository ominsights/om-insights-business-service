"""
Lambda handler for Health Check.

Lightweight — only connects to MongoDB when deep check is requested.
"""

import json
import os

from src.api._error_sanitizer import sanitize_error_message


def handler(event, context):
	"""
	GET /      → shallow (just alive)
	GET /health → deep (MongoDB ping)
	"""
	path=event.get("path", "/health")
	
	if path=="/":
		return _ok({"service": "business-service", "version": "2.2.0", "status": "running"})
	
	try:
		from container import get_container
		get_container().mongodb.client.admin.command("ping")
		return _ok({"status": "healthy", "service": "business-service"})
	except Exception as e:
		return _resp(503, {"status": "unhealthy", "error": sanitize_error_message(str(e))})


def _ok(body):
	return _resp(200, body)


def _resp(code, body):
	return {"statusCode": code, "headers": {"Content-Type": "application/json",
		"Access-Control-Allow-Origin": os.environ.get("FRONTEND_URL") or "*"},
		"body": json.dumps(body, default=str), }
