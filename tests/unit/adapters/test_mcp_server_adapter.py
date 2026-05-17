from types import SimpleNamespace

import httpx

from adapters.mcp_server_adapter import McpServerAdapter


class _Response:
    def __init__(self, status=200):
        self._status = status

    def raise_for_status(self):
        if self._status != 200:
            raise httpx.HTTPStatusError(
                "bad", request=SimpleNamespace(), response=SimpleNamespace(status_code=self._status)
            )


def test_invalidate_tool_cache_success_without_retry(monkeypatch):
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _Response(status=200)

    monkeypatch.setattr(httpx, "post", fake_post)

    adapter = McpServerAdapter(SimpleNamespace(mcp_server_url="http://mcp.local"), attempts=1)
    assert adapter.invalidate_tool_cache("biz_1", action="custom_tool_change", request_id="corr-1") is True
    assert len(calls) == 1


def test_invalidate_tool_cache_returns_false_when_non_200_status(monkeypatch):
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _Response(status=503)

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr("adapters.mcp_server_adapter.time.sleep", lambda _seconds: None)

    adapter = McpServerAdapter(SimpleNamespace(mcp_server_url="http://mcp.local"), attempts=1)
    assert adapter.invalidate_tool_cache("biz_1", tool_id="tool_2", action="publish") is False
    assert len(calls) == 1
