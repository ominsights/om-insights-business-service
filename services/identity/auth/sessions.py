"""Auth sessions methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.identity.auth.dependencies import *


class AuthSessionsMixin:
    """Internal service slice mixed into the public facade."""

    async def login(self, request: LoginRequest) -> Dict[str, Any]:
        """
        Authenticate user and return tokens.
        """
        user = self._user_repo.get_by_email(request.email)

        if not user or not user.is_active:
            raise UnauthorizedServiceError(
                "INVALID_CREDENTIALS", "Invalid email or password"
            )

        # Verify password
        if not self._verify_password(request.password, user.password_hash):
            raise UnauthorizedServiceError(
                "INVALID_CREDENTIALS", "Invalid email or password"
            )

        # Check account status
        if user.status == UserStatus.SUSPENDED:
            raise ForbiddenServiceError(
                "ACCOUNT_SUSPENDED",
                "Your account has been suspended. Contact support.",
            )

        # Update last login
        self._user_repo.update_last_login(user.user_id)

        # Generate tokens
        access_token = self._create_access_token(user)
        refresh_token, session = self._create_refresh_token(user)

        logger.info("User logged in", user_id=user.user_id)

        return {
            "success": True,
            "message": "Login successful",
            "data": {
                "user": self._to_user_response(user),
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": int(self._access_token_expire.total_seconds()),
            },
        }

    async def refresh_token(self, refresh_token: str) -> Dict[str, Any]:
        """
        Refresh access token using refresh token.

        Returns new access token with CURRENT user data (including business_id).
        """
        try:
            # Decode refresh token
            payload = self._jwt_provider.decode(refresh_token, expected_type="refresh")

            if not payload:
                raise ValueError("Invalid token type")

            # Verify session
            token_hash = self._hash_token(refresh_token)
            session = self._session_repo.get_by_token_hash(token_hash)

            if not session or not session.is_valid:
                raise UnauthorizedServiceError(
                    "INVALID_REFRESH_TOKEN",
                    "Refresh token is invalid or expired",
                )

            # Get CURRENT user data (includes latest business_id)
            user = self._user_repo.get_by_id(payload["sub"])
            if not user:
                raise UnauthorizedServiceError("INVALID_REFRESH_TOKEN", "User not found")

            # Update session last used
            self._session_repo.update_last_used(session.session_id)

            # Generate new access token with CURRENT user data
            access_token = self._create_access_token(user)

            return {
                "success": True,
                "data": {
                    "user": self._to_user_response(user),
                    "access_token": access_token,
                    "token_type": "Bearer",
                    "expires_in": int(self._access_token_expire.total_seconds()),
                },
            }

        except jwt.ExpiredSignatureError:
            raise UnauthorizedServiceError(
                "INVALID_REFRESH_TOKEN", "Refresh token has expired"
            ) from None
        except (jwt.InvalidTokenError, ValueError):
            raise UnauthorizedServiceError(
                "INVALID_REFRESH_TOKEN", "Invalid refresh token"
            ) from None

    async def logout(self, refresh_token: str) -> Dict[str, Any]:
        """
        Invalidate refresh token and end session.
        """
        try:
            token_hash = self._hash_token(refresh_token)
            session = self._session_repo.get_by_token_hash(token_hash)

            if session:
                self._session_repo.invalidate(session.session_id)
                logger.info("User logged out", user_id=session.user_id)

            return {"success": True, "message": "Logged out successfully"}

        except Exception:
            return {"success": True, "message": "Logged out successfully"}

    def issue_tokens_for_user(self, user: User) -> Dict[str, Any]:
        """Issue a fresh browser token pair for a trusted, already-loaded user."""
        access_token = self._create_access_token(user)
        refresh_token, _ = self._create_refresh_token(user)
        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "Bearer",
            "expires_in": int(self._access_token_expire.total_seconds()),
        }

    def validate_access_token(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Validate access token and return payload.
        """
        try:
            return self._jwt_provider.decode(token, expected_type="access")

        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None
        except ValueError:
            return None

    def refresh_principal_claims(self, claims: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Return claims hydrated from current user/business state.

        API Gateway validates the token signature in production, but token claims
        can still be stale after profile deletion, business registration, role
        change, or business soft-delete. This keeps every route scoped to current
        Business Service truth while preserving the existing claim keys.
        """
        user_id = claims.get("sub") or claims.get("user_id") or claims.get("id")
        if not user_id:
            return None
        user = self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            return None

        business_id = user.business_id
        if business_id and not self._business_repo.get_by_id(business_id):
            business_id = None

        fresh_claims = dict(claims)
        fresh_claims.update(
            {
                "sub": user.user_id,
                "id": user.user_id,
                "email": user.email,
                "role": user.role.value,
                "business_id": business_id,
            }
        )
        if hasattr(user, "vertical"):
            fresh_claims["vertical"] = user.vertical
        return fresh_claims
