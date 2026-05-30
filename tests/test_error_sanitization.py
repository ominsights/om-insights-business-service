"""Tests for Business Service error response sanitization."""

import json

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import app
from app_bootstrap.error_sanitizer import (
    DEFAULT_SAFE_MESSAGE,
    build_error_body,
    sanitize_error_message,
)


def test_sanitize_error_message_blocks_internal_details():
    raw = (
        'Traceback (most recent call last): File "/var/task/app.py", line 10 '
        "mongodb+srv://user:password@example.mongodb.net/business-service"
    )

    assert sanitize_error_message(raw) == DEFAULT_SAFE_MESSAGE


def test_sanitize_error_message_preserves_safe_validation_copy():
    assert sanitize_error_message("Email is required") == "Email is required"


def test_error_body_is_sanitized_and_enveloped():
    body = build_error_body(
        "INTERNAL_ERROR",
        "botocore failed for arn:aws:lambda:ap-south-1:123456789012:function:secret-handler",
        trace_id="req-123",
    )

    assert body["success"] is False
    assert body["data"] is None
    assert body["message"] == DEFAULT_SAFE_MESSAGE
    assert body["error"]["message"] == DEFAULT_SAFE_MESSAGE
    assert "arn:aws" not in json.dumps(body).lower()


def test_fastapi_unhandled_exception_is_sanitized_and_enveloped():
    @app.get("/__test/error-sanitization-crash", include_in_schema=False)
    async def crash_for_error_sanitization_test():
        raise RuntimeError('Traceback (most recent call last): File "/Users/dev/app.py", line 1 redis://localhost:6379')

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/__test/error-sanitization-crash")
    body = response.json()

    assert response.status_code == 500
    assert body["success"] is False
    assert body["data"] is None
    assert body["message"] == DEFAULT_SAFE_MESSAGE
    assert body["error"]["message"] == DEFAULT_SAFE_MESSAGE
    assert "traceback" not in json.dumps(body).lower()
    assert "redis://" not in json.dumps(body).lower()


def test_fastapi_http_exception_is_sanitized_and_enveloped():
    @app.get("/__test/error-sanitization-http", include_in_schema=False)
    async def http_error_for_error_sanitization_test():
        raise HTTPException(
            status_code=502,
            detail={
                "code": "UPSTREAM_FAILED",
                "message": "Context Engine failed at http://localhost:8000 with token=secret",
            },
        )

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/__test/error-sanitization-http")
    body = response.json()

    assert response.status_code == 502
    assert body["success"] is False
    assert body["data"] is None
    assert body["message"] == DEFAULT_SAFE_MESSAGE
    assert body["error"]["code"] == "UPSTREAM_FAILED"
    assert "localhost" not in json.dumps(body).lower()
    assert "secret" not in json.dumps(body).lower()


def test_fastapi_http_exception_preserves_safe_query_recovery_fields():
    @app.get("/__test/error-sanitization-query-recovery", include_in_schema=False)
    async def http_error_with_query_recovery():
        raise HTTPException(
            status_code=409,
            detail={
                "code": "SESSION_SCOPE_CHANGED",
                "message": "This chat context changed in another tab. Review the active context and try again.",
                "session_id": "session_123",
                "scope_revision": 4,
                "active_context": {
                    "mode": "documents",
                    "revision": 4,
                    "documents": {"ids": ["doc_1"], "labels": ["Order.pdf"]},
                    "knowledge": {"entry_ids": [], "labels": []},
                },
            },
        )

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/__test/error-sanitization-query-recovery")
    body = response.json()

    assert response.status_code == 409
    assert body["error"]["code"] == "SESSION_SCOPE_CHANGED"
    assert body["error"]["details"]["session_id"] == "session_123"
    assert body["error"]["details"]["scope_revision"] == 4
    assert body["error"]["details"]["active_context"]["mode"] == "documents"
