"""Runtime settings validation.

This module owns fail-fast checks for strict deployments. Keep the checks here
instead of inline in `settings.py` so the Settings class remains a readable map
of accepted environment variables and computed config properties.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from config.settings import Settings


def validate_runtime_settings(settings: "Settings") -> None:
    """Fail startup on missing strict-environment credentials without logging values."""
    if not settings.is_strict_environment:
        return

    missing: list[str] = []

    if not settings.mongodb_uri:
        missing.append("MONGODB_URI or MONGODB_SECRET_NAME")

    jwt_algorithm = (settings.jwt_algorithm or "").upper()
    if jwt_algorithm.startswith("HS") and not settings.jwt_secret_key:
        missing.append("JWT_SECRET_KEY or JWT_SECRET_NAME")
    if jwt_algorithm.startswith("RS"):
        if not settings.jwt_private_key:
            missing.append("JWT_PRIVATE_KEY")
        if not settings.jwt_public_key:
            missing.append("JWT_PUBLIC_KEY")

    if not settings.frontend_url:
        missing.append("FRONTEND_URL")
    if not settings.context_engine_url:
        missing.append("CONTEXT_ENGINE_URL")
    if not settings.context_engine_api_key:
        missing.append("CONTEXT_ENGINE_API_KEY or CONTEXT_ENGINE_API_KEY_SECRET_NAME")
    if not settings.internal_service_api_key:
        missing.append(
            "INTERNAL_SERVICE_API_KEY or INTERNAL_SERVICE_API_KEY_SECRET_NAME"
        )

    if settings.file_storage_type.lower() == "s3" and not settings.s3_bucket_name:
        missing.append("S3_BUCKET_NAME")

    if not settings.razorpay_test_mode:
        if not settings.razorpay_key_id:
            missing.append("RAZORPAY_KEY_ID")
        if not settings.razorpay_key_secret:
            missing.append("RAZORPAY_KEY_SECRET or RAZORPAY_KEY_SECRET_NAME")
        if not settings.razorpay_webhook_secret:
            missing.append("RAZORPAY_WEBHOOK_SECRET or RAZORPAY_WEBHOOK_SECRET_NAME")

    if missing:
        keys = ", ".join(dict.fromkeys(missing))
        raise ValueError(f"Missing required strict-environment settings: {keys}")
