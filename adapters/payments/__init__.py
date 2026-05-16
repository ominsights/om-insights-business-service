"""Payment provider adapters.

Provider-specific transport lives here so Business Mode services depend on a
small adapter contract instead of Razorpay SDK or HTTP details.

Keep payment-provider code out of billing routes and services. A new provider
should add an adapter here and preserve the Business Mode service contract.
"""
