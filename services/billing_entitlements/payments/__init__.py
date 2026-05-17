"""Internal slices for the Billing Entitlements payment service.

Checkout creation, webhook handling, subscription activation, and billing
profile updates each have separate files here so payment behavior can change
without bloating the public `PaymentService` facade.
"""
