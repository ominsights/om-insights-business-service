import os
import socket

import httpx
import pytest


def test_unit_tests_fail_fast_on_unmocked_http_post():
    with pytest.raises(AssertionError, match="Disallowed real network call"):
        httpx.post("https://example.invalid", json={"ping": True})


@pytest.mark.asyncio
async def test_unit_tests_fail_fast_on_unmocked_async_client():
    with pytest.raises(AssertionError, match="Disallowed real network call"):
        async with httpx.AsyncClient(timeout=0.5):  # type: ignore[call-arg]
            pass


def test_unit_tests_fail_fast_on_unmocked_boto3_client():
    boto3 = pytest.importorskip("boto3")

    with pytest.raises(AssertionError, match="Disallowed AWS SDK call"):
        boto3.client("s3")


def test_unit_tests_disable_aws_metadata_lookup():
    assert os.environ["AWS_EC2_METADATA_DISABLED"] == "true"


def test_unit_tests_fail_fast_on_raw_socket_connect():
    sock = socket.socket()
    try:
        with pytest.raises(AssertionError, match="Disallowed raw socket call"):
            sock.connect(("127.0.0.1", 9))
    finally:
        sock.close()
