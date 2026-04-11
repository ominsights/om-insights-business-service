"""
Lambda handler for Auth endpoints.

Handles: register, login, logout, refresh, verify-otp, resend-otp, me, profile, change-password.
"""

import asyncio

from src.api._shared import (
    handle_errors, require_auth, parse_body,
    ok, created, from_service_result, error_response,
)


@handle_errors
def handler(event, context, request_id=""):
    from container import get_container
    from exceptions import register_business_exceptions
    register_business_exceptions()

    auth = get_container().auth_service
    method = event.get("httpMethod", "GET")
    path = event.get("path", "")
    body = parse_body(event)

    # POST /v1/auth/register
    if method == "POST" and path.endswith("/auth/register"):
        from models.auth import RegisterUserRequest
        result = asyncio.get_event_loop().run_until_complete(auth.register(RegisterUserRequest(**body)))
        return from_service_result(result, 201, request_id)

    # POST /v1/auth/login
    if method == "POST" and path.endswith("/auth/login"):
        from models.auth import LoginRequest
        result = asyncio.get_event_loop().run_until_complete(auth.login(LoginRequest(**body)))
        return from_service_result(result, request_id=request_id)

    # POST /v1/auth/refresh
    if method == "POST" and path.endswith("/auth/refresh"):
        result = asyncio.get_event_loop().run_until_complete(auth.refresh_token(body.get("refresh_token", "")))
        return from_service_result(result, request_id=request_id)

    # POST /v1/auth/logout
    if method == "POST" and path.endswith("/auth/logout"):
        result = asyncio.get_event_loop().run_until_complete(auth.logout(body.get("refresh_token", "")))
        return ok(result, request_id)

    # POST /v1/auth/verify-otp
    if method == "POST" and path.endswith("/auth/verify-otp"):
        result = asyncio.get_event_loop().run_until_complete(
            auth.verify_otp(email=body.get("email", ""), otp=body.get("otp", ""))
        )
        return from_service_result(result, request_id=request_id)

    # POST /v1/auth/resend-otp
    if method == "POST" and path.endswith("/auth/resend-otp"):
        result = asyncio.get_event_loop().run_until_complete(auth.resend_otp(email=body.get("email", "")))
        return from_service_result(result, request_id=request_id)

    # GET /v1/auth/me
    if method == "GET" and path.endswith("/auth/me"):
        user = require_auth(event, auth)
        result = auth.get_current_user(user["sub"])
        if not result:
            return error_response(404, "USER_NOT_FOUND", "User not found", request_id)
        return ok({"success": True, "data": result}, request_id)

    # PUT /v1/auth/profile
    if method == "PUT" and path.endswith("/auth/profile"):
        user = require_auth(event, auth)
        from models.auth import UpdateProfileRequest
        result = asyncio.get_event_loop().run_until_complete(auth.update_profile(user["sub"], UpdateProfileRequest(**body)))
        return from_service_result(result, request_id=request_id)

    # POST /v1/auth/change-password
    if method == "POST" and path.endswith("/auth/change-password"):
        user = require_auth(event, auth)
        from models.auth import ChangePasswordRequest
        result = asyncio.get_event_loop().run_until_complete(auth.change_password(user["sub"], ChangePasswordRequest(**body)))
        return from_service_result(result, request_id=request_id)

    return error_response(404, "NOT_FOUND", "Route not found", request_id)
