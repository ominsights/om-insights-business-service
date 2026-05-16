"""Shared service-layer primitives.

Keep this package small and domain-neutral. It is for contracts that many
services need, such as safe domain exceptions, tier normalization, and reusable
validation helpers. Product workflows still belong in their owning service
packages.

If a helper needs FastAPI, Mongo, an adapter, settings lifecycle, or a vertical
name, it is not common. Put it in the owning package instead.
"""
