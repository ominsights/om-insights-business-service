"""
Pytest configuration and shared fixtures for business_service tests.
"""

import os
import socket
import sys

import httpx
import pytest

try:
    import boto3
except ImportError:  # pragma: no cover - boto3 is a runtime dependency here.
    boto3 = None

os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "unit-tests-disabled")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "unit-tests-disabled")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _raise_if_network_call(*_args, method="httpx", **_kwargs):
    """Guard against unmocked provider traffic in unit suite."""
    raise AssertionError(
        f"Disallowed real network call in unit tests: {method}. "
        "Patch httpx client methods in the test with local stubs/mocks."
    )


def _raise_if_aws_call(*_args, method="boto3", **_kwargs):
    """Guard against unmocked AWS SDK traffic in unit suite."""
    raise AssertionError(
        f"Disallowed AWS SDK call in unit tests: {method}. "
        "Patch the AWS boundary with a local fake before exercising this path."
    )


def _raise_if_socket_call(*_args, method="socket", **_kwargs):
    """Guard against raw socket traffic in unit suite."""
    raise AssertionError(
        f"Disallowed raw socket call in unit tests: {method}. "
        "Patch the transport boundary with a local fake before exercising this path."
    )


class _DisallowedHTTPClient:
    """Strict stand-in for httpx clients in unit tests."""

    def __init__(self, *_, **__):
        _raise_if_network_call(method="httpx.Client")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    def request(self, *_, **__):
        _raise_if_network_call(method="httpx.Client.request")

    async def post(self, *_, **__):
        _raise_if_network_call(method="httpx.AsyncClient.post")

    async def get(self, *_, **__):
        _raise_if_network_call(method="httpx.AsyncClient.get")


def pytest_configure(config):
    """Configure pytest."""
    # Add custom markers
    config.addinivalue_line("markers", "integration: mark test as integration test (requires MongoDB)")
    config.addinivalue_line("markers", "unit: mark test as unit test (no external dependencies)")


def pytest_collection_modifyitems(config, items):
    """Modify test collection."""
    for item in items:
        if "integration" not in item.keywords:
            item.add_marker(pytest.mark.unit)


@pytest.fixture(autouse=True)
def _prevent_external_calls(request, monkeypatch):
    """Fail fast on accidental outbound traffic during unit tests."""
    if "integration" in request.keywords:
        return

    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "unit-tests-disabled")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "unit-tests-disabled")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")

    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: _raise_if_network_call(method="httpx.post"))
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: _raise_if_network_call(method="httpx.get"))
    monkeypatch.setattr(
        httpx,
        "request",
        lambda *args, **kwargs: _raise_if_network_call(method="httpx.request"),
    )
    monkeypatch.setattr(httpx, "Client", _DisallowedHTTPClient)
    monkeypatch.setattr(httpx, "AsyncClient", _DisallowedHTTPClient)

    if boto3 is not None:
        monkeypatch.setattr(
            boto3,
            "client",
            lambda *args, **kwargs: _raise_if_aws_call(method="boto3.client"),
        )
        monkeypatch.setattr(
            boto3,
            "resource",
            lambda *args, **kwargs: _raise_if_aws_call(method="boto3.resource"),
        )

    monkeypatch.setattr(
        socket,
        "create_connection",
        lambda *args, **kwargs: _raise_if_socket_call(method="socket.create_connection"),
    )
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda *args, **kwargs: _raise_if_socket_call(method="socket.socket.connect"),
    )
