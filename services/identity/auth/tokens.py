"""Auth tokens methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.identity.auth.dependencies import *


class AuthTokensMixin:
    """Internal service slice mixed into the public facade."""

    def _generate_user_id(self, name: str) -> str:
        """Generate unique user ID."""
        import re

        clean_name = re.sub(r"[^a-z0-9]", "", name.lower())[:10]
        random_suffix = secrets.token_hex(4)
        return f"user_{clean_name}_{random_suffix}"

    def _hash_password(self, password: str) -> str:
        """Hash password using bcrypt."""
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def _verify_password(self, password: str, password_hash: str) -> bool:
        """Verify password against hash."""
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))

    def _hash_token(self, token: str) -> str:
        """Hash token for storage."""
        return hashlib.sha256(token.encode()).hexdigest()

    def _create_access_token(self, user: User) -> str:
        """Create JWT access token."""
        # Get subscription tier for tool access control
        tier = "free"
        vertical = "general"
        if hasattr(user, "subscription") and user.subscription:
            tier = (
                user.subscription.tier.value
                if hasattr(user.subscription.tier, "value")
                else str(user.subscription.tier)
            )
        if hasattr(user, "vertical"):
            vertical = user.vertical

        payload = {
            "sub": user.user_id,
            "email": user.email,
            "role": user.role.value,
            "business_id": user.business_id,
            "tier": tier,
            "vertical": vertical,
        }
        return self._jwt_provider.encode(
            payload, self._access_token_expire, token_type="access"
        )

    def _create_refresh_token(self, user: User) -> Tuple[str, Session]:
        """Create refresh token and session."""
        now = datetime.now(timezone.utc)
        session_id = f"sess_{secrets.token_hex(16)}"

        payload = {"sub": user.user_id, "session_id": session_id}
        refresh_token = self._jwt_provider.encode(
            payload, self._refresh_token_expire, token_type="refresh"
        )

        # Store session
        session = Session(
            session_id=session_id,
            user_id=user.user_id,
            refresh_token_hash=self._hash_token(refresh_token),
            expires_at=now + self._refresh_token_expire,
        )
        self._session_repo.create(session)

        return refresh_token, session

    def get_jwks(self) -> Dict[str, Any]:
        """Expose JWKS for API Gateway / external validators."""
        return self._jwt_provider.get_jwks()

    def get_openid_configuration(self) -> Dict[str, Any]:
        """Expose OIDC discovery metadata."""
        return self._jwt_provider.get_openid_configuration()
