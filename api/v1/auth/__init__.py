"""Authentication API package.

This package is the public `/v1/auth/*` doorway. It aggregates small route files
for signup/OTP, login/logout/refresh, and current-user account lifecycle.

Routes here answer "who is this user and can they get a token?" They should call
`services.identity` through dependencies and never reach into repositories or
JWT internals directly. Business-owner profile routes live under
`api.v1.owner_workspace.account`, not here.
"""

from .routes import router

__all__ = ["router"]
