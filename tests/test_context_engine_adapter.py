import httpx

from adapters.context_engine_adapter import (
    ContextEngineAdapter,
    ContextEngineTimeoutError,
)


class FakeSettings:
    context_engine_url = "http://context-engine.local"
    context_engine_query_timeout_seconds = 30.0

    @property
    def effective_context_engine_query_timeout_seconds(self):
        return self.context_engine_query_timeout_seconds

    @property
    def context_engine_auth_headers(self):
        return {"X-API-Key": "test-key"}


def test_extract_style_returns_data_payload(monkeypatch):
    class OkResponse:
        status_code = 200

        def json(self):
            return {"data": {"entries": [{"title": "Tone"}]}}

    def fake_post(*args, **kwargs):
        assert args[0] == "http://context-engine.local/v1/context-engine/extract-style"
        assert kwargs["headers"]["X-API-Key"] == "test-key"
        assert kwargs["timeout"] == 30.0
        return OkResponse()

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = ContextEngineAdapter(FakeSettings())

    assert adapter.extract_style("text", "Doc") == {"entries": [{"title": "Tone"}]}


def test_extract_style_timeout_raises_typed_error(monkeypatch):
    def fake_post(*_args, **_kwargs):
        raise httpx.TimeoutException("slow")

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = ContextEngineAdapter(FakeSettings())

    try:
        adapter.extract_style("text", "Doc")
    except ContextEngineTimeoutError:
        return
    raise AssertionError("expected ContextEngineTimeoutError")


def test_invalidate_cache_logs_and_returns_false_on_transport_failure(monkeypatch):
    warnings = []

    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def delete(self, *_args, **_kwargs):
            raise httpx.ConnectError("unavailable")

    monkeypatch.setattr(httpx, "Client", FailingClient)
    monkeypatch.setattr(
        "adapters.context_engine_adapter.logger.warning",
        lambda message, **kwargs: warnings.append((message, kwargs)),
    )

    adapter = ContextEngineAdapter(FakeSettings())

    assert adapter.invalidate_cache("biz_1", source="TestService") is False
    assert warnings[0][0] == "Context cache invalidation failed (non-fatal)"
    assert warnings[0][1]["component"] == "TestService"
    assert warnings[0][1]["business_id"] == "biz_1"
    assert warnings[0][1]["error_type"] == "ConnectError"


def test_extract_structured_returns_failed_status_for_vertical_degradation(monkeypatch):
    class FailedResponse:
        status_code = 200

        def json(self):
            return {
                "success": True,
                "data": {
                    "status": "failed",
                    "degradation_level": "full",
                    "degraded_reason": "Invalid JSON in tool output",
                    "candidates": [],
                },
            }

    def fake_post(*args, **kwargs):
        assert args[0] == "http://context-engine.local/v1/context-engine/extract"
        assert kwargs["timeout"] == 30.0
        return FailedResponse()

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = ContextEngineAdapter(FakeSettings())

    result = adapter.extract_structured({"query": "extract"})

    assert result["status"] == "failed"
    assert result["candidates"] == []


def test_extract_structured_extends_http_timeout_for_execution_policy(monkeypatch):
    class OkResponse:
        status_code = 200

        def json(self):
            return {"success": True, "data": {"status": "completed"}}

    def fake_post(*args, **kwargs):
        assert args[0] == "http://context-engine.local/v1/context-engine/extract"
        assert kwargs["timeout"] == 90.0
        return OkResponse()

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = ContextEngineAdapter(FakeSettings())
    result = adapter.extract_structured(
        {
            "query": "extract",
            "metadata": {
                "execution_policy": {
                    "tool_stage_deadline_seconds": 75,
                    "tool_execution_timeout_seconds": 75,
                }
            },
        }
    )

    assert result["status"] == "completed"


def test_extract_structured_bounds_request_id_in_payload_and_header(monkeypatch):
    class OkResponse:
        status_code = 200

        def json(self):
            return {"success": True, "data": {"status": "completed"}}

    captured = {}

    def fake_post(*args, **kwargs):
        captured["json"] = kwargs["json"]
        captured["headers"] = kwargs["headers"]
        return OkResponse()

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = ContextEngineAdapter(FakeSettings())
    raw_request_id = f"legal-matter-intelligence-brief-business-{'x' * 120}:schema-repair-1"
    result = adapter.extract_structured(
        {"query": "extract", "request_id": raw_request_id},
        request_id=raw_request_id,
    )

    assert result["status"] == "completed"
    assert captured["json"]["request_id"] == captured["headers"]["X-Correlation-Id"]
    assert len(captured["json"]["request_id"]) <= 100
    assert captured["json"]["request_id"].endswith(":schema-repair-1")


def test_extract_structured_returns_success_false_data_for_vertical_handling(monkeypatch):
    class FailedEnvelopeResponse:
        status_code = 200

        def json(self):
            return {
                "success": False,
                "data": {
                    "status": "failed",
                    "degradation_level": "full",
                    "degraded_reason": "CE timeout",
                    "candidates": [],
                },
            }

    monkeypatch.setattr(httpx, "post", lambda *_args, **_kwargs: FailedEnvelopeResponse())

    adapter = ContextEngineAdapter(FakeSettings())

    result = adapter.extract_structured({"query": "extract"})

    assert result["status"] == "failed"
    assert result["degraded_reason"] == "CE timeout"
