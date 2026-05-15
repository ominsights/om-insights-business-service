"""Provider-authenticated payment webhook routes.

This route has no JWT dependency because Razorpay signature verification is the
authentication boundary. Keep provider parsing inside the payment service.
"""

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from shared_layer.exceptions import api_handler

from api.v1.billing.dependencies import get_payment_service
from services.business_mode.payment_service import PaymentService

router = APIRouter(prefix="/webhooks", tags=["business-mode-webhooks"])
MAX_WEBHOOK_BODY_BYTES = 64 * 1024


@router.post("/razorpay", summary="Razorpay webhook")
@api_handler()
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(
        default=None, alias="X-Razorpay-Signature"
    ),
    x_razorpay_event_id: str | None = Header(default=None, alias="X-Razorpay-Event-Id"),
    payment_service: PaymentService = Depends(get_payment_service),
):
    # After Razorpay KYC, configure the live Dashboard webhook to this route
    # and the live webhook secret in settings. This route intentionally has no
    # JWT dependency; Razorpay signature verification is the authentication.
    raw_body = await request.body()
    if len(raw_body) > MAX_WEBHOOK_BODY_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": "PAYLOAD_TOO_LARGE",
                "message": "Webhook payload is too large",
            },
        )
    try:
        result = payment_service.process_webhook(
            raw_body=raw_body,
            signature=x_razorpay_signature,
            provider_event_id=x_razorpay_event_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_WEBHOOK", "message": str(exc)},
        ) from exc
    return {"success": True, "data": result}
