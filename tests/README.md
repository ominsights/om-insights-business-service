# Business Service Tests

## Current Goal

The active Business Service test framework is unit-only by default. It must be safe for local agents and CI to run without spending provider credits, touching AWS, opening sockets, or requiring MongoDB/service dependencies.

## Default: Unit Tests Only

```bash
pytest
pytest -m unit
```

The default `pytest` command is now configured for unit tests only via `pytest.ini`.

## Integration / Legacy API Tests

No legacy integration test files are active in the current suite.

## Rules For Agents

- Do not add integration-style tests to this suite unless requested by the platform team.
- Use unit tests as the canonical reference for service behavior and contracts.
- Real outbound HTTP, raw socket, and AWS SDK calls are blocked in the unit suite.
- Add explicit `monkeypatch` stubs or local fakes for any tested path that would otherwise touch `httpx`, SMTP, Mongo, S3, SQS, Secrets Manager, or any external provider.

Active integration file set:

None
