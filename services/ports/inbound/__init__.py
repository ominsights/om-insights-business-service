"""Inbound service ports.

Inbound ports describe use cases a domain exposes to callers outside that
domain. Example: Business Mode can ask resource-owning domains to enforce plan
capacity without knowing whether the resource is Legal matters, KB entries, or
custom tools.
"""

from services.ports.inbound.capacity import CapacityResourceHandlerPort
from services.ports.inbound.verticals import (
    RecordScopeResolutionError,
    RecordScopeResolverPort,
    VerticalAttentionCollectorPort,
)

__all__ = [
    "CapacityResourceHandlerPort",
    "RecordScopeResolutionError",
    "RecordScopeResolverPort",
    "VerticalAttentionCollectorPort",
]
