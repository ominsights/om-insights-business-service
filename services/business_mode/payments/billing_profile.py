"""Business Mode payment billing_profile methods."""

# ruff: noqa: F401,F403,F405
from __future__ import annotations

from services.business_mode.payments.dependencies import *


class PaymentBillingProfileMixin:
    """Internal service slice mixed into the public facade."""

    def get_billing_profile(self, business_id: str) -> BillingProfile | None:
        doc = self._billing_profile_repo.find_by_business(business_id)
        return BillingProfile.model_validate(_strip_id(doc)) if doc else None

    def upsert_billing_profile(
        self, business_id: str, fields: dict[str, Any]
    ) -> BillingProfile:
        profile = BillingProfile(
            business_id=business_id, **fields
        ).with_derived_tax_fields()
        doc = self._billing_profile_repo.upsert(
            business_id, profile.model_dump(mode="python")
        )
        return BillingProfile.model_validate(_strip_id(doc))

    def list_payments(
        self, business_id: str, *, limit: int = 50
    ) -> list[PaymentRecord]:
        return [
            PaymentRecord.model_validate(_strip_id(doc))
            for doc in self._payment_repo.list_by_business(business_id, limit=limit)
        ]

    def list_invoices(
        self, business_id: str, *, limit: int = 50
    ) -> list[InvoiceRecord]:
        return [
            InvoiceRecord.model_validate(_strip_id(doc))
            for doc in self._invoice_repo.list_by_business(business_id, limit=limit)
        ]

    def request_downgrade(
        self,
        *,
        business_id: str,
        user_id: str | None,
        target_plan_code: str | PlanCode,
        current_plan_code: str | PlanCode,
    ) -> PlanChangeRequest:
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        target_plan = self._plan_service.normalize_plan_code(target_plan_code)
        if target_plan == PlanCode.ENTERPRISE:
            raise ValueError("Enterprise changes are handled by contract")
        if target_plan == current_plan:
            raise ValueError("You are already on this plan")
        if self._plan_service.plan_rank(target_plan) >= self._plan_service.plan_rank(
            current_plan
        ):
            raise ValueError("Downgrade requests only support lower plans")

        pending_doc = self._plan_change_request_repo.find_pending_downgrade(business_id)
        if pending_doc and pending_doc.get("target_plan_code") == target_plan.value:
            return PlanChangeRequest.model_validate(_strip_id(pending_doc))

        subscription = self._subscription_service.get_subscription(business_id)
        current = _now()
        effective_at = (
            subscription.period_end
            if subscription.period_end and subscription.period_end > current
            else None
        )
        request = PlanChangeRequest(
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan,
            target_plan_code=target_plan,
            effective_at=effective_at,
            note="Requested from Plan & Usage. Current paid access remains active until renewal.",
        )
        self._plan_change_request_repo.supersede_pending_downgrades(
            business_id,
            superseded_by=request.plan_change_request_id,
        )
        self._plan_change_request_repo.create(request.model_dump(mode="python"))
        logger.info(
            "Plan downgrade requested",
            component="PaymentService",
            operation="request_downgrade",
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan.value,
            target_plan_code=target_plan.value,
            effective_at=request.effective_at,
            plan_change_request_id=request.plan_change_request_id,
        )
        return request

    def get_pending_downgrade(self, business_id: str) -> PlanChangeRequest | None:
        doc = self._plan_change_request_repo.find_pending_downgrade(business_id)
        return PlanChangeRequest.model_validate(_strip_id(doc)) if doc else None

    def create_enterprise_inquiry(
        self,
        *,
        business_id: str,
        user_id: str | None,
        current_plan_code: str | PlanCode,
        request: EnterpriseInquiryRequest,
    ) -> EnterpriseInquiryRecord:
        current_plan = self._plan_service.normalize_plan_code(current_plan_code)
        inquiry = EnterpriseInquiryRecord(
            business_id=business_id,
            user_id=user_id,
            current_plan_code=current_plan,
            **request.model_dump(exclude_unset=True),
        )
        doc = self._enterprise_inquiry_repo.create(inquiry.model_dump(mode="python"))
        record = EnterpriseInquiryRecord.model_validate(_strip_id(doc))
        logger.info(
            "Enterprise inquiry created",
            component="PaymentService",
            operation="create_enterprise_inquiry",
            business_id=business_id,
            user_id=user_id,
            enterprise_inquiry_id=record.enterprise_inquiry_id,
            current_plan_code=current_plan.value,
            work_email_domain=_email_domain(record.work_email),
            expected_seats=record.expected_seats,
        )
        return record
