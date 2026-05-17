"""
JWT provider for access and refresh tokens.

Supports:
- HS256 for local development
- RS256 for production with OIDC discovery / JWKS publishing
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import jwt
from cryptography.hazmat.primitives import serialization

from config.settings import Settings


class JWTProvider:
    """Encapsulates JWT signing, validation, and discovery metadata."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self.algorithm = settings.jwt_algorithm.upper()
        self.issuer = settings.jwt_issuer.rstrip("/")
        self.audience = settings.jwt_audience
        self.key_id = settings.jwt_key_id
        self._secret = settings.jwt_secret_key or ""
        self._private_key_pem = self._normalize_pem(settings.jwt_private_key)
        self._public_key_pem = self._normalize_pem(settings.jwt_public_key)
        self._private_key = None
        self._public_key = None

    def encode(self, claims: Dict[str, Any], expires_delta: timedelta, token_type: str) -> str:
        """Sign a JWT with shared claims required by the platform."""
        now = datetime.now(timezone.utc)
        payload = dict(claims)
        payload.update(
            {
                "type": token_type,
                "iss": self.issuer,
                "aud": self.audience,
                "iat": now,
                "exp": now + expires_delta,
            }
        )
        headers = {}
        if self.key_id:
            headers["kid"] = self.key_id
        return jwt.encode(payload, self._signing_key(), algorithm=self.algorithm, headers=headers)

    def decode(self, token: str, expected_type: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Decode and validate a JWT."""
        payload = jwt.decode(
            token,
            self._verification_key(),
            algorithms=[self.algorithm],
            audience=self.audience,
            issuer=self.issuer,
        )
        if expected_type and payload.get("type") != expected_type:
            return None
        return payload

    def get_jwks(self) -> Dict[str, Any]:
        """Return the public JWKS payload for RS* algorithms."""
        if not self.algorithm.startswith("RS"):
            return {"keys": []}
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self._load_public_key()))
        jwk["alg"] = self.algorithm
        jwk["use"] = "sig"
        if self.key_id:
            jwk["kid"] = self.key_id
        return {"keys": [jwk]}

    def get_openid_configuration(self) -> Dict[str, Any]:
        """Return minimal OIDC discovery metadata."""
        return {
            "issuer": self.issuer,
            "jwks_uri": f"{self.issuer}/.well-known/jwks.json",
            "response_types_supported": ["token"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": [self.algorithm],
            "token_endpoint": f"{self.issuer}/v1/auth/login",
        }

    def _signing_key(self):
        if self.algorithm.startswith("RS"):
            return self._load_private_key()
        if not self._secret:
            raise ValueError("JWT_SECRET_KEY is required for HS* algorithms")
        return self._secret

    def _verification_key(self):
        if self.algorithm.startswith("RS"):
            return self._load_public_key()
        if not self._secret:
            raise ValueError("JWT_SECRET_KEY is required for HS* algorithms")
        return self._secret

    def _load_private_key(self):
        if self._private_key is None:
            if not self._private_key_pem:
                raise ValueError("JWT_PRIVATE_KEY is required for RS* algorithms")
            self._private_key = serialization.load_pem_private_key(self._private_key_pem.encode("utf-8"), password=None)
        return self._private_key

    def _load_public_key(self):
        if self._public_key is None:
            if self._public_key_pem:
                self._public_key = serialization.load_pem_public_key(self._public_key_pem.encode("utf-8"))
            else:
                self._public_key = self._load_private_key().public_key()
        return self._public_key

    @staticmethod
    def _normalize_pem(value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        return value.replace("\\n", "\n").strip()
