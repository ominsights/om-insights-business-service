# Business Service Tests

## Default: Unit Tests Only

```bash
pytest
pytest -m unit
```

The default `pytest` command excludes integration and quarantined legacy API tests through `pytest.ini`.

## Integration Tests

Integration tests require live MongoDB and, for some cases, running services. Do not run these in CI or agent context without confirming infrastructure first.

```bash
pytest -m integration
RUN_LEGACY_BUSINESS_API_TESTS=1 pytest -m legacy_api
```

## Rules For Agents

- Do not run integration tests unless live services and credentials are intentionally available.
- Do not use integration tests as reference patterns for business logic; they test wiring and legacy compatibility.
- Use unit tests as the canonical reference for service behavior and contracts.

Integration test files:

- `test_api_integration.py`
- `test_live_api.py`
- `test_real_integration.py`
- `test_api_simple.py`
