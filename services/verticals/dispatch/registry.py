"""Installed vertical dispatch registry.

This is still an in-process registry because Business Service is a modular
monolith today. The point of centralizing it now is to keep core code from
growing `if domain == "legal"` branches. A future extracted vertical replaces
these factories with HTTP/event clients registered here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from services.billing_entitlements.ports import CapacityResourceHandlerPort
from services.verticals.contracts import RecordScopeResolverPort, VerticalAttentionCollectorPort


@dataclass(frozen=True, slots=True)
class VerticalDispatchRegistration:
    """The small generic surface one vertical contributes to core workflows."""

    domain: str
    attention_collector_factory: Callable[[], VerticalAttentionCollectorPort] | None = None
    record_scope_resolver_factories: tuple[Callable[[], RecordScopeResolverPort], ...] = ()
    capacity_handlers_factory: Callable[[Any], list[CapacityResourceHandlerPort]] | None = None


def installed_verticals() -> tuple[VerticalDispatchRegistration, ...]:
    """Return installed in-process vertical registrations."""

    from services.verticals.legal.adapters import build_legal_dispatch_registration

    return (build_legal_dispatch_registration(),)


def attention_collectors() -> dict[str, VerticalAttentionCollectorPort]:
    """Build attention collectors keyed by business domain."""

    collectors: dict[str, VerticalAttentionCollectorPort] = {}
    for registration in installed_verticals():
        if registration.attention_collector_factory:
            collector = registration.attention_collector_factory()
            if collector.domain in collectors:
                raise RuntimeError(f"Duplicate vertical attention collector domain: {collector.domain}")
            collectors[collector.domain] = collector
    return collectors


def record_scope_resolvers() -> dict[str, RecordScopeResolverPort]:
    """Build record-scope resolvers keyed by generic scope type."""

    resolvers: dict[str, RecordScopeResolverPort] = {}
    for registration in installed_verticals():
        for factory in registration.record_scope_resolver_factories:
            resolver = factory()
            if resolver.scope_type in resolvers:
                raise RuntimeError(f"Duplicate record scope resolver type: {resolver.scope_type}")
            resolvers[resolver.scope_type] = resolver
    return resolvers


def capacity_handlers(core_container: Any) -> list[CapacityResourceHandlerPort]:
    """Build all vertical capacity handlers for Billing Entitlements."""

    handlers: list[CapacityResourceHandlerPort] = []
    for registration in installed_verticals():
        if registration.capacity_handlers_factory:
            handlers.extend(registration.capacity_handlers_factory(core_container))
    return handlers
