"""Ports owned by identity services."""

from __future__ import annotations

from typing import Protocol


class EmailPort(Protocol):
    """Email delivery capability used by identity workflows."""

    async def send_otp(
        self,
        email: str,
        otp: str,
        user_name: str = "User",
    ) -> bool:
        """Send an email verification OTP."""

    async def send_welcome_email(self, email: str, user_name: str) -> bool:
        """Send a post-verification welcome email."""
