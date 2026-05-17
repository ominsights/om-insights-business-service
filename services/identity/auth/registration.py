"""Auth registration methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.identity.auth.dependencies import *


class AuthRegistrationMixin:
    """Internal service slice mixed into the public facade."""

    async def register(self, request: RegisterUserRequest) -> Dict[str, Any]:
        """
        Register a new user.

        1. Check if email/phone already exists
        2. Create user with pending_verification status
        3. Send OTP to phone
        4. Return user with temporary tokens

        If OTP sending fails, rollback user creation.
        """
        # Check for existing email
        if self._user_repo.get_by_email(request.email):
            raise ConflictServiceError(
                "EMAIL_EXISTS", "An account with this email already exists"
            )

        # Check for existing phone
        if self._user_repo.get_by_phone(request.phone):
            raise ConflictServiceError(
                "PHONE_EXISTS", "An account with this phone number already exists"
            )

        # Generate user ID
        user_id = self._generate_user_id(request.name)

        # Hash password
        password_hash = self._hash_password(request.password)

        # Create user
        user = User(
            user_id=user_id,
            email=request.email.lower(),
            phone=request.phone,
            password_hash=password_hash,
            name=request.name,
            role=UserRole.BUSINESS_OWNER,
            status=UserStatus.PENDING_VERIFICATION,
            is_verified=False,
        )

        self._user_repo.create(user)

        # Send OTP to email for verification
        otp_sent = False
        try:
            await self._send_otp_email(
                request.email, request.name, "email_verification", user_id
            )
            otp_sent = True
        except Exception as e:
            logger.warning("Email OTP send failed", user_id=user_id, error=str(e))

        # If email OTP failed, rollback
        if not otp_sent:
            logger.error(
                "Both OTP channels failed, rolling back user creation", user_id=user_id
            )
            self._user_repo.delete(user_id)
            raise ServiceDomainError(
                "OTP_SEND_FAILED",
                "Failed to send verification OTP. Please try again.",
            )

        # Generate tokens
        access_token = self._create_access_token(user)
        refresh_token, session = self._create_refresh_token(user)

        logger.info("User registered", user_id=user_id, email=request.email)

        return {
            "success": True,
            "message": "Registration successful. Please verify your email.",
            "data": {
                "user": self._to_user_response(user),
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": int(self._access_token_expire.total_seconds()),
            },
        }

    async def verify_otp(
        self,
        email: str,
        otp: str,
    ) -> Dict[str, Any]:
        """
        Verify email OTP and activate user account.
        """
        identifier = email.lower()
        purpose = "email_verification"
        user = self._user_repo.get_by_email(email)

        otp_record = self._otp_repo.get_latest(identifier, purpose)

        if not otp_record:
            raise ServiceDomainError(
                "OTP_EXPIRED", "OTP has expired. Please request a new one."
            )

        # Check attempts
        if otp_record.attempts >= 3:
            raise RateLimitedServiceError(
                "TOO_MANY_ATTEMPTS",
                "Too many failed attempts. Please request a new OTP.",
            )

        # Verify OTP
        if not self._verify_otp_hash(otp, otp_record.otp_hash):
            attempts = self._otp_repo.increment_attempts(identifier, purpose)
            raise ServiceDomainError(
                "INVALID_OTP", f"Invalid OTP. {3 - attempts} attempts remaining."
            )

        # Mark OTP as used
        self._otp_repo.mark_used(identifier, purpose)

        # Verify user
        if user:
            self._user_repo.verify_user(user.user_id)
            logger.info("User verified", user_id=user.user_id, channel="email")

        return {
            "success": True,
            "message": "Verification successful",
            "data": {
                "user": {
                    "user_id": user.user_id if user else None,
                    "is_verified": True,
                    "status": "verified",
                }
            },
        }

    async def resend_otp(
        self,
        email: str,
    ) -> Dict[str, Any]:
        """
        Resend email OTP with rate limiting.

        Args:
                email: Email address to send OTP to
        """
        identifier = email.lower()
        otp_purpose = "email_verification"

        # Check rate limit (max 3 per hour)
        recent_count = self._otp_repo.count_recent(identifier, otp_purpose, minutes=60)
        if recent_count >= 3:
            raise RateLimitedServiceError(
                "RATE_LIMITED", "Too many OTP requests. Please try again later."
            )

        # Get user for tracking
        user = self._user_repo.get_by_email(email)
        user_id = user.user_id if user else None
        user_name = user.name if user else "User"

        await self._send_otp_email(email, user_name, otp_purpose, user_id)

        return {
            "success": True,
            "message": "OTP sent to email successfully",
            "data": {"channel": "email", "expires_in": 600, "resend_available_in": 60},
        }

    async def _send_otp_email(
        self,
        email: str,
        user_name: str,
        purpose: str,
        user_id: Optional[str] = None,
    ) -> str:
        """Generate and send OTP via email."""
        otp = "".join([str(secrets.randbelow(10)) for _ in range(6)])
        otp_hash = bcrypt.hashpw(otp.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

        otp_record = OTPCode(
            phone=email.lower(),
            otp_hash=otp_hash,
            purpose=purpose,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
            user_id=user_id,
        )
        self._otp_repo.create(otp_record)

        sent = await self._email_adapter.send_otp(email, otp, user_name)
        if not sent:
            raise ServiceDomainError(
                "OTP_SEND_FAILED",
                "Failed to send verification OTP. Please try again.",
            )

        logger.info("Email OTP sent", email=email[:3] + "***", purpose=purpose)

        return otp

    def _verify_otp_hash(self, otp: str, otp_hash: str) -> bool:
        """Verify OTP against hash."""
        return bcrypt.checkpw(otp.encode("utf-8"), otp_hash.encode("utf-8"))
