"""Settings contract tests for runtime-safe configuration aliases and clamps."""

from config.settings import Settings


def test_effective_query_timeout_clamps_in_strict_environments():
    settings = Settings(
        environment="prod",
        context_engine_query_timeout_seconds=55,
        context_engine_query_edge_timeout_seconds=30,
        context_engine_query_timeout_safety_margin_seconds=5,
    )

    assert settings.effective_context_engine_query_timeout_seconds == 25


def test_effective_query_timeout_uses_configured_value_locally():
    settings = Settings(environment="dev", context_engine_query_timeout_seconds=55)

    assert settings.effective_context_engine_query_timeout_seconds == 55
