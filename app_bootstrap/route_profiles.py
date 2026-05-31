"""Route profiles for future same-repo HTTP runtime splits.

Profiles are test-time and future-entrypoint primitives only. The production
default remains the full FastAPI app until infra routing is explicitly split.
"""

from __future__ import annotations

from enum import Enum


class RouteProfile(str, Enum):
    """Supported FastAPI route surfaces."""

    FULL = "full"
    CORE = "core"
    QUERY = "query"
    LEGAL = "legal"

    @classmethod
    def normalize(cls, value: "RouteProfile | str | None") -> "RouteProfile":
        """Return a route profile, defaulting to today's full app."""

        if value is None:
            return cls.FULL
        if isinstance(value, cls):
            return value
        return cls(value)


__all__ = ["RouteProfile"]
