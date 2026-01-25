"""
Authentication Service.

Handles user registration, login, token management, and password operations.
Uses shared_layer for logging and follows OmInsights patterns.
"""

import sys
sys.path.insert(0, '..')

import secrets
import hashlib
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, Tuple

import bcrypt
import jwt

from models.user import User, Session, OTPCode, UserRole, UserStatus
from models.auth import (
    RegisterUserRequest,
    LoginRequest,
    ChangePasswordRequest,
    UpdateProfileRequest,
)
from repositories.user_repository import UserRepository, SessionRepository, OTPRepository
from adapters.gupshup_adapter import GupshupAdapter
from adapters.email_adapter import EmailAdapter
from config.settings import Settings
from shared_layer.logging import StructuredLogger

logger = StructuredLogger.get_logger("business-service")


class AuthService:
    """
    Service for authentication and user management.
    
    Handles:
    1. User registration with OTP verification
    2. Login with JWT token generation
    3. Token refresh
    4. Password management
    5. Profile updates
    """
    
    def __init__(
        self,
        user_repo: UserRepository,
        session_repo: SessionRepository,
        otp_repo: OTPRepository,
        gupshup: GupshupAdapter,
        email_adapter: EmailAdapter,
        settings: Settings,
    ):
        self._user_repo = user_repo
        self._session_repo = session_repo
        self._otp_repo = otp_repo
        self._gupshup = gupshup
        self._email_adapter = email_adapter
        self._settings = settings
        
        # JWT settings
        self._jwt_secret = settings.jwt_secret_key
        self._jwt_algorithm = "HS256"
        self._access_token_expire = timedelta(hours=24)
        self._refresh_token_expire = timedelta(days=7)

    # ═══════════════════════════════════════════════════════════════════════════
    # REGISTRATION
    # ═══════════════════════════════════════════════════════════════════════════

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
            return {
                "success": False,
                "error": {
                    "code": "EMAIL_EXISTS",
                    "message": "An account with this email already exists"
                }
            }
        
        # Check for existing phone
        if self._user_repo.get_by_phone(request.phone):
            return {
                "success": False,
                "error": {
                    "code": "PHONE_EXISTS",
                    "message": "An account with this phone number already exists"
                }
            }
        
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
        
        # Try to send OTP to both email and phone
        # User can verify with either one
        otp_sent = False
        try:
            # Send OTP to email (primary)
            await self._send_otp_email(request.email, request.name, "email_verification", user_id)
            otp_sent = True
        except Exception as e:
            logger.warning("Email OTP send failed", user_id=user_id, error=str(e))
        
        try:
            # Send OTP to phone (secondary)
            await self._send_otp_phone(request.phone, "phone_verification", user_id)
            otp_sent = True
        except Exception as e:
            logger.warning("Phone OTP send failed", user_id=user_id, error=str(e))
        
        # If both failed, rollback
        if not otp_sent:
            logger.error("Both OTP channels failed, rolling back user creation", user_id=user_id)
            self._user_repo.delete(user_id)
            return {
                "success": False,
                "error": {
                    "code": "OTP_SEND_FAILED",
                    "message": "Failed to send verification OTP. Please try again."
                }
            }
        
        # Generate tokens
        access_token = self._create_access_token(user)
        refresh_token, session = self._create_refresh_token(user)
        
        logger.info("User registered", user_id=user_id, email=request.email)
        
        return {
            "success": True,
            "message": "Registration successful. Please verify your phone.",
            "data": {
                "user": self._to_user_response(user),
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "Bearer",
                "expires_in": int(self._access_token_expire.total_seconds()),
            }
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # LOGIN
    # ═══════════════════════════════════════════════════════════════════════════

    async def login(self, request: LoginRequest) -> Dict[str, Any]:
        """
        Authenticate user and return tokens.
        """
        user = self._user_repo.get_by_email(request.email)
        
        if not user:
            return {
                "success": False,
                "error": {
                    "code": "INVALID_CREDENTIALS",
                    "message": "Invalid email or password"
                }
            }
        
        # Verify password
        if not self._verify_password(request.password, user.password_hash):
            return {
                "success": False,
                "error": {
                    "code": "INVALID_CREDENTIALS",
                    "message": "Invalid email or password"
                }
            }
        
        # Check account status
        if user.status == UserStatus.SUSPENDED:
            return {
                "success": False,
                "error": {
                    "code": "ACCOUNT_SUSPENDED",
                    "message": "Your account has been suspended. Contact support."
                }
            }
        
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
            }
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # TOKEN MANAGEMENT
    # ═══════════════════════════════════════════════════════════════════════════

    async def refresh_token(self, refresh_token: str) -> Dict[str, Any]:
        """
        Refresh access token using refresh token.
        
        Returns new access token with CURRENT user data (including business_id).
        """
        try:
            # Decode refresh token
            payload = jwt.decode(
                refresh_token,
                self._jwt_secret,
                algorithms=[self._jwt_algorithm]
            )
            
            if payload.get("type") != "refresh":
                raise ValueError("Invalid token type")
            
            # Verify session
            token_hash = self._hash_token(refresh_token)
            session = self._session_repo.get_by_token_hash(token_hash)
            
            if not session or not session.is_valid:
                return {
                    "success": False,
                    "error": {
                        "code": "INVALID_REFRESH_TOKEN",
                        "message": "Refresh token is invalid or expired"
                    }
                }
            
            # Get CURRENT user data (includes latest business_id)
            user = self._user_repo.get_by_id(payload["sub"])
            if not user:
                return {
                    "success": False,
                    "error": {
                        "code": "INVALID_REFRESH_TOKEN",
                        "message": "User not found"
                    }
                }
            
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
                }
            }
            
        except jwt.ExpiredSignatureError:
            return {
                "success": False,
                "error": {
                    "code": "INVALID_REFRESH_TOKEN",
                    "message": "Refresh token has expired"
                }
            }
        except (jwt.InvalidTokenError, ValueError):
            return {
                "success": False,
                "error": {
                    "code": "INVALID_REFRESH_TOKEN",
                    "message": "Invalid refresh token"
                }
            }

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

    # ═══════════════════════════════════════════════════════════════════════════
    # OTP VERIFICATION
    # ═══════════════════════════════════════════════════════════════════════════

    async def verify_otp(
        self,
        phone: str,
        otp: str,
        email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Verify OTP and activate user account.
        
        Can verify via phone OR email - whichever the user provides.
        """
        # Determine which channel to verify
        if email:
            identifier = email.lower()
            purpose = "email_verification"
            user = self._user_repo.get_by_email(email)
        else:
            identifier = phone
            purpose = "phone_verification"
            user = self._user_repo.get_by_phone(phone)
        
        otp_record = self._otp_repo.get_latest(identifier, purpose)
        
        if not otp_record:
            return {
                "success": False,
                "error": {
                    "code": "OTP_EXPIRED",
                    "message": "OTP has expired. Please request a new one."
                }
            }
        
        # Check attempts
        if otp_record.attempts >= 3:
            return {
                "success": False,
                "error": {
                    "code": "TOO_MANY_ATTEMPTS",
                    "message": "Too many failed attempts. Please request a new OTP."
                }
            }
        
        # Verify OTP
        if not self._verify_otp_hash(otp, otp_record.otp_hash):
            attempts = self._otp_repo.increment_attempts(identifier, purpose)
            return {
                "success": False,
                "error": {
                    "code": "INVALID_OTP",
                    "message": f"Invalid OTP. {3 - attempts} attempts remaining."
                }
            }
        
        # Mark OTP as used
        self._otp_repo.mark_used(identifier, purpose)
        
        # Verify user
        if user:
            self._user_repo.verify_user(user.user_id)
            logger.info("User verified", user_id=user.user_id, channel="email" if email else "phone")
        
        return {
            "success": True,
            "message": "Verification successful",
            "data": {
                "user": {
                    "user_id": user.user_id if user else None,
                    "is_verified": True,
                    "status": "verified"
                }
            }
        }

    async def resend_otp(
        self,
        phone: str,
        purpose: str = "phone_verification",
        email: Optional[str] = None,
        channel: str = "phone",  # "phone" or "email"
    ) -> Dict[str, Any]:
        """
        Resend OTP with rate limiting.
        
        Args:
            phone: Phone number (required for phone channel)
            purpose: OTP purpose
            email: Email address (required for email channel)
            channel: "phone" or "email"
        """
        # Determine identifier based on channel
        if channel == "email" and email:
            identifier = email.lower()
            otp_purpose = "email_verification"
        else:
            identifier = phone
            otp_purpose = "phone_verification"
        
        # Check rate limit (max 3 per hour)
        recent_count = self._otp_repo.count_recent(identifier, otp_purpose, minutes=60)
        if recent_count >= 3:
            return {
                "success": False,
                "error": {
                    "code": "RATE_LIMITED",
                    "message": "Too many OTP requests. Please try again later."
                }
            }
        
        # Get user for tracking
        if channel == "email" and email:
            user = self._user_repo.get_by_email(email)
        else:
            user = self._user_repo.get_by_phone(phone)
        
        user_id = user.user_id if user else None
        user_name = user.name if user else "User"
        
        # Send new OTP based on channel
        if channel == "email" and email:
            await self._send_otp_email(email, user_name, otp_purpose, user_id)
        else:
            await self._send_otp_phone(phone, otp_purpose, user_id)
        
        return {
            "success": True,
            "message": f"OTP sent to {channel} successfully",
            "data": {
                "channel": channel,
                "expires_in": 600,
                "resend_available_in": 60
            }
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # PASSWORD MANAGEMENT
    # ═══════════════════════════════════════════════════════════════════════════

    async def change_password(
        self,
        user_id: str,
        request: ChangePasswordRequest,
    ) -> Dict[str, Any]:
        """
        Change user password.
        """
        user = self._user_repo.get_by_id(user_id)
        if not user:
            return {
                "success": False,
                "error": {
                    "code": "USER_NOT_FOUND",
                    "message": "User not found"
                }
            }
        
        # Verify current password
        if not self._verify_password(request.current_password, user.password_hash):
            return {
                "success": False,
                "error": {
                    "code": "INVALID_PASSWORD",
                    "message": "Current password is incorrect"
                }
            }
        
        # Update password
        new_hash = self._hash_password(request.new_password)
        self._user_repo.update(user_id, {"password_hash": new_hash})
        
        # Invalidate all sessions (force re-login)
        self._session_repo.invalidate_all_for_user(user_id)
        
        logger.info("Password changed", user_id=user_id)
        
        return {"success": True, "message": "Password changed successfully"}

    # ═══════════════════════════════════════════════════════════════════════════
    # PROFILE MANAGEMENT
    # ═══════════════════════════════════════════════════════════════════════════

    def get_current_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        Get current user profile with associated business.
        """
        user = self._user_repo.get_by_id(user_id)
        if not user:
            return None
        
        result = {
            "user": self._to_user_response(user),
            "business": None
        }
        
        # Get associated business if exists
        if user.business_id:
            # This would be injected or called from business service
            result["business"] = {
                "business_id": user.business_id,
                # Additional business info would be fetched
            }
        
        return result

    async def update_profile(
        self,
        user_id: str,
        request: UpdateProfileRequest,
    ) -> Dict[str, Any]:
        """
        Update user profile.
        """
        updates = {}
        
        if request.name is not None:
            updates["name"] = request.name
        if request.phone is not None:
            # Check if phone is already taken
            existing = self._user_repo.get_by_phone(request.phone)
            if existing and existing.user_id != user_id:
                return {
                    "success": False,
                    "error": {
                        "code": "PHONE_EXISTS",
                        "message": "This phone number is already in use"
                    }
                }
            updates["phone"] = request.phone
        if request.avatar_url is not None:
            updates["avatar_url"] = request.avatar_url
        
        if not updates:
            user = self._user_repo.get_by_id(user_id)
            return {
                "success": True,
                "message": "No changes made",
                "data": {"user": self._to_user_response(user)}
            }
        
        user = self._user_repo.update(user_id, updates)
        
        if not user:
            return {
                "success": False,
                "error": {
                    "code": "USER_NOT_FOUND",
                    "message": "User not found"
                }
            }
        
        logger.info("Profile updated", user_id=user_id)
        
        return {
            "success": True,
            "message": "Profile updated successfully",
            "data": {"user": self._to_user_response(user)}
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # TOKEN VALIDATION (for middleware)
    # ═══════════════════════════════════════════════════════════════════════════

    def validate_access_token(self, token: str) -> Optional[Dict[str, Any]]:
        """
        Validate access token and return payload.
        """
        try:
            payload = jwt.decode(
                token,
                self._jwt_secret,
                algorithms=[self._jwt_algorithm]
            )
            
            if payload.get("type") != "access":
                return None
            
            return payload
            
        except jwt.ExpiredSignatureError:
            return None
        except jwt.InvalidTokenError:
            return None

    # ═══════════════════════════════════════════════════════════════════════════
    # PRIVATE HELPERS
    # ═══════════════════════════════════════════════════════════════════════════

    def _generate_user_id(self, name: str) -> str:
        """Generate unique user ID."""
        import re
        clean_name = re.sub(r'[^a-z0-9]', '', name.lower())[:10]
        random_suffix = secrets.token_hex(4)
        return f"user_{clean_name}_{random_suffix}"

    def _hash_password(self, password: str) -> str:
        """Hash password using bcrypt."""
        return bcrypt.hashpw(
            password.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')

    def _verify_password(self, password: str, password_hash: str) -> bool:
        """Verify password against hash."""
        return bcrypt.checkpw(
            password.encode('utf-8'),
            password_hash.encode('utf-8')
        )

    def _hash_token(self, token: str) -> str:
        """Hash token for storage."""
        return hashlib.sha256(token.encode()).hexdigest()

    def _create_access_token(self, user: User) -> str:
        """Create JWT access token."""
        now = datetime.utcnow()
        
        # Get subscription tier for tool access control
        tier = "free"
        vertical = "general"
        if hasattr(user, 'subscription') and user.subscription:
            tier = user.subscription.tier.value if hasattr(user.subscription.tier, 'value') else str(user.subscription.tier)
        if hasattr(user, 'vertical'):
            vertical = user.vertical
        
        payload = {
            "sub": user.user_id,
            "email": user.email,
            "role": user.role.value,
            "business_id": user.business_id,
            # Tool access fields
            "tier": tier,
            "vertical": vertical,
            "type": "access",
            "iat": now,
            "exp": now + self._access_token_expire,
        }
        return jwt.encode(payload, self._jwt_secret, algorithm=self._jwt_algorithm)

    def _create_refresh_token(self, user: User) -> Tuple[str, Session]:
        """Create refresh token and session."""
        now = datetime.utcnow()
        session_id = f"sess_{secrets.token_hex(16)}"
        
        payload = {
            "sub": user.user_id,
            "session_id": session_id,
            "type": "refresh",
            "iat": now,
            "exp": now + self._refresh_token_expire,
        }
        
        refresh_token = jwt.encode(
            payload,
            self._jwt_secret,
            algorithm=self._jwt_algorithm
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

    async def _send_otp_email(
        self,
        email: str,
        user_name: str,
        purpose: str,
        user_id: Optional[str] = None,
    ) -> str:
        """Generate and send OTP via email."""
        # Generate 6-digit OTP
        otp = ''.join([str(secrets.randbelow(10)) for _ in range(6)])
        
        # Hash for storage
        otp_hash = bcrypt.hashpw(
            otp.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')
        
        # Store OTP (use email as identifier)
        otp_record = OTPCode(
            phone=email.lower(),  # Using phone field for email too
            otp_hash=otp_hash,
            purpose=purpose,
            expires_at=datetime.utcnow() + timedelta(minutes=10),
            user_id=user_id,
        )
        self._otp_repo.create(otp_record)
        
        # Send via email
        await self._email_adapter.send_otp(email, otp, user_name)
        
        logger.info("Email OTP sent", email=email[:3] + "***", purpose=purpose)
        
        return otp

    async def _send_otp_phone(
        self,
        phone: str,
        purpose: str,
        user_id: Optional[str] = None,
    ) -> str:
        """Generate and send OTP via WhatsApp."""
        # Generate 6-digit OTP
        otp = ''.join([str(secrets.randbelow(10)) for _ in range(6)])
        
        # Hash for storage
        otp_hash = bcrypt.hashpw(
            otp.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')
        
        # Store OTP
        otp_record = OTPCode(
            phone=phone,
            otp_hash=otp_hash,
            purpose=purpose,
            expires_at=datetime.utcnow() + timedelta(minutes=10),
            user_id=user_id,
        )
        self._otp_repo.create(otp_record)
        
        # Send via WhatsApp
        await self._gupshup.send_otp(phone, otp, "OmInsights")
        
        logger.info("Phone OTP sent", phone=phone[-4:], purpose=purpose)
        
        return otp

    def _verify_otp_hash(self, otp: str, otp_hash: str) -> bool:
        """Verify OTP against hash."""
        return bcrypt.checkpw(
            otp.encode('utf-8'),
            otp_hash.encode('utf-8')
        )

    def _to_user_response(self, user: User) -> Dict[str, Any]:
        """Convert User to response dict."""
        return {
            "user_id": user.user_id,
            "email": user.email,
            "name": user.name,
            "phone": user.phone,
            "role": user.role.value,
            "business_id": user.business_id,
            "avatar_url": user.avatar_url,
            "is_verified": user.is_verified,
            "status": user.status.value,
            "created_at": user.created_at.isoformat(),
            "last_login": user.last_login.isoformat() if user.last_login else None,
        }
