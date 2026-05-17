"""SMTP email adapter for authentication and lightweight notifications.

Auth services decide when an OTP or welcome email is required. This adapter owns
SMTP transport, local-development no-op behavior, and safe observability. It
does not log full recipient addresses or OTP values.
"""

from __future__ import annotations

import asyncio
import hashlib
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from shared_layer.logging import StructuredLogger

from config.settings import Settings

logger = StructuredLogger.get_logger("business-service.email")


class EmailAdapterError(RuntimeError):
    """Raised when strict environments cannot deliver a required email."""


class EmailAdapter:
    """Send product email through SMTP with explicit local-dev fallback."""

    def __init__(self, settings: Settings):
        self.smtp_host = getattr(settings, "smtp_host", "smtp.gmail.com")
        self.smtp_port = int(getattr(settings, "smtp_port", 587))
        self.smtp_user = getattr(settings, "smtp_user", None)
        self.smtp_password = getattr(settings, "smtp_password", None)
        self.from_email = getattr(settings, "from_email", "noreply@ominsights.in")
        self.from_name = getattr(settings, "from_name", "OmInsights")
        self._is_local_development = bool(
            getattr(settings, "is_local_development", False)
        ) or str(getattr(settings, "environment", "dev")).lower() in {
            "local",
            "dev",
            "development",
            "test",
            "testing",
        }
        self._is_strict_environment = bool(
            getattr(settings, "is_strict_environment", False)
        )

    async def send_otp(
        self,
        email: str,
        otp: str,
        user_name: str = "User",
    ) -> bool:
        """Send an email verification OTP."""
        subject = f"Your OmInsights verification code: {otp}"
        html_body = self._otp_html(user_name=user_name, otp=otp)
        text_body = self._otp_text(user_name=user_name, otp=otp)
        return await self._send_email(email, subject, html_body, text_body)

    async def send_welcome_email(self, email: str, user_name: str) -> bool:
        """Send a post-verification welcome email."""
        subject = "Welcome to OmInsights"
        html_body = self._welcome_html(user_name=user_name)
        text_body = self._welcome_text(user_name=user_name)
        return await self._send_email(email, subject, html_body, text_body)

    async def _send_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> bool:
        """Deliver one email, returning False only for non-strict soft failures."""
        if not self.smtp_user or not self.smtp_password:
            if self._is_local_development:
                logger.warning(
                    "SMTP not configured; local email send skipped",
                    to_hash=self._email_fingerprint(to_email),
                    subject=subject,
                )
                return True
            raise EmailAdapterError(
                "SMTP credentials are required outside local development"
            )

        try:
            await asyncio.to_thread(
                self._send_email_sync,
                to_email,
                subject,
                html_body,
                text_body,
            )
        except Exception as exc:
            logger.error(
                "Email send failed",
                to_hash=self._email_fingerprint(to_email),
                error_type=type(exc).__name__,
            )
            if self._is_strict_environment:
                raise EmailAdapterError("SMTP email delivery failed") from exc
            return False

        logger.info(
            "Email sent",
            to_hash=self._email_fingerprint(to_email),
            subject=subject,
        )
        return True

    def _send_email_sync(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
    ) -> None:
        """Blocking SMTP work, isolated so async services can call to_thread."""
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{self.from_name} <{self.from_email}>"
        msg["To"] = to_email
        msg.attach(MIMEText(text_body, "plain"))
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
            server.starttls()
            server.login(self.smtp_user, self.smtp_password)
            server.sendmail(self.from_email, to_email, msg.as_string())

    @staticmethod
    def _email_fingerprint(email: str) -> str:
        """Stable non-reversible recipient fingerprint for logs."""
        normalized = str(email or "").strip().lower()
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]

    @staticmethod
    def _otp_html(*, user_name: str, otp: str) -> str:
        return f"""
        <!DOCTYPE html>
        <html>
        <body style="font-family: Arial, sans-serif; color: #333;">
            <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
                <h1>OmInsights Verification</h1>
                <p>Hi {user_name},</p>
                <p>Your verification code for OmInsights registration is:</p>
                <p style="font-size: 32px; font-weight: bold; letter-spacing: 8px;">{otp}</p>
                <p><strong>This code expires in 10 minutes.</strong></p>
                <p>If you did not request this code, please ignore this email.</p>
            </div>
        </body>
        </html>
        """

    @staticmethod
    def _otp_text(*, user_name: str, otp: str) -> str:
        return f"""OmInsights verification code

Hi {user_name},

Your verification code is: {otp}

This code expires in 10 minutes.

If you did not request this code, please ignore this email.
"""

    @staticmethod
    def _welcome_html(*, user_name: str) -> str:
        return f"""
        <!DOCTYPE html>
        <html>
        <body style="font-family: Arial, sans-serif; color: #333;">
            <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
                <h1>Welcome to OmInsights</h1>
                <p>Hi {user_name},</p>
                <p>Your account has been verified successfully.</p>
                <p>You can now register your business and start using your workspace.</p>
            </div>
        </body>
        </html>
        """

    @staticmethod
    def _welcome_text(*, user_name: str) -> str:
        return f"""Welcome to OmInsights

Hi {user_name},

Your account has been verified successfully.

You can now register your business and start using your workspace.
"""
