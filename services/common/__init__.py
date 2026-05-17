"""Shared service-layer primitives.

Keep this package small and domain-neutral. It is for contracts that many
services need, such as safe domain exceptions, tier normalization, and reusable
validation helpers. Product workflows still belong in their owning service
packages.

The outbox service is intentionally here: it is the bridge from today's modular
monolith to tomorrow's evented services. Services record facts here after their
own transaction succeeds; event payload vocabulary lives in `contracts/events/`;
later an AWS/EventBridge/SQS relay can publish those facts without changing the
business workflow again.

If a helper needs FastAPI, Mongo, an adapter, settings lifecycle, or a vertical
name, it is not common. Put it in the owning package instead.
"""
