"""
Auth API Package.

Exports the stable `/v1/auth/*` router. Concrete auth endpoints live in
purpose-named route modules so identity, token-session, and registration
concerns can grow independently without changing the public mount.
"""

from .routes import router

__all__ = ["router"]
