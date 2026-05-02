"""Shared auth dependency for internal service-to-service routes."""

from fastapi import Header, HTTPException, status

from security.internal_service_auth import (INTERNAL_SERVICE_KEY_HEADER, InternalServiceAuthError,
											require_internal_service_request, )


async def verify_internal_service_key(
		x_internal_service_key: str = Header(default="", alias=INTERNAL_SERVICE_KEY_HEADER), ) -> None:
	"""Protect Context Engine -> Business Service internal routes."""
	try:
		require_internal_service_request({INTERNAL_SERVICE_KEY_HEADER: x_internal_service_key})
	except InternalServiceAuthError:
		raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
			detail={"code": "UNAUTHORIZED", "message": "Unauthorized"}, )