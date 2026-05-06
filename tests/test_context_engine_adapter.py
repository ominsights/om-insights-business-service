import httpx

from adapters.context_engine_adapter import (
	ContextEngineAdapter,
	ContextEngineTimeoutError,
)


class FakeSettings:
	context_engine_url = "http://context-engine.local"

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
