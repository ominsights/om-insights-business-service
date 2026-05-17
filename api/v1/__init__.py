"""Versioned agnostic API package.

This is the map for `/v1/*` platform routes. A future agent should be able to
open this folder and answer, "Which product surface owns this endpoint?"

Mental model:
- `auth`: login, signup, refresh tokens, and current-user account identity.
- `owner_workspace`: tenant-owner workspace APIs such as business profile,
  documents, KB, tools, chat sessions, and Ask AI.
- `billing`: Billing Entitlements subscription, checkout, usage, and entitlement HTTP
  routes.
- `platform_admin`: OmInsights operator workflows, mounted at `/v1/admin/*`.
- `internal`: service-to-service callbacks protected by internal auth.

Keep vertical workflows out of this package. They mount through `api.verticals`
so adding CA, Medical, or another domain does not mutate the agnostic core.
"""

__all__ = ["api_router"]


def __getattr__(name: str):
    if name == "api_router":
        from .router import api_router

        return api_router
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
