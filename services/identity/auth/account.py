"""Auth account methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.identity.auth.dependencies import *


class AuthAccountMixin:
    """Internal service slice mixed into the public facade."""

    async def change_password(
        self,
        user_id: str,
        request: ChangePasswordRequest,
    ) -> Dict[str, Any]:
        """
        Change user password.
        """
        user = self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise NotFoundServiceError("USER_NOT_FOUND", "User not found")

        # Verify current password
        if not self._verify_password(request.current_password, user.password_hash):
            raise ServiceDomainError(
                "INVALID_PASSWORD", "Current password is incorrect"
            )

        # Update password
        new_hash = self._hash_password(request.new_password)
        self._user_repo.update(user_id, {"password_hash": new_hash})

        # Invalidate all sessions (force re-login)
        self._session_repo.invalidate_all_for_user(user_id)

        logger.info("Password changed", user_id=user_id)

        return {"success": True, "message": "Password changed successfully"}

    def get_current_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        """
        Get current user profile with associated business.
        """
        user = self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            return None

        result = {"user": self._to_user_response(user), "business": None}

        # Get associated business if exists
        if user.business_id:
            # This would be injected or called from business service
            result["business"] = {
                "business_id": user.business_id,  # Additional business info would be fetched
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
                raise ConflictServiceError(
                    "PHONE_EXISTS", "This phone number is already in use"
                )
            updates["phone"] = request.phone
        if request.avatar_url is not None:
            updates["avatar_url"] = request.avatar_url

        if not updates:
            user = self._user_repo.get_by_id(user_id)
            return {
                "success": True,
                "message": "No changes made",
                "data": {"user": self._to_user_response(user)},
            }

        user = self._user_repo.update(user_id, updates)

        if not user:
            raise NotFoundServiceError("USER_NOT_FOUND", "User not found")

        logger.info("Profile updated", user_id=user_id)

        return {
            "success": True,
            "message": "Profile updated successfully",
            "data": {"user": self._to_user_response(user)},
        }

    async def delete_account(self, user_id: str) -> Dict[str, Any]:
        """
        Soft delete the current user account and linked business workspace.
        """
        user = self._user_repo.get_by_id(user_id)
        if not user or not user.is_active:
            raise NotFoundServiceError("USER_NOT_FOUND", "User not found")

        business_id = user.business_id
        if business_id:
            self._business_repo.soft_delete(business_id)

        deleted = self._user_repo.soft_delete(user_id)
        if not deleted:
            raise NotFoundServiceError("USER_NOT_FOUND", "User not found")

        self._session_repo.invalidate_all_for_user(user_id)

        logger.info("Account deleted", user_id=user_id, business_id=business_id)

        return {
            "success": True,
            "data": None,
            "message": "Your account has been deleted",
        }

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
