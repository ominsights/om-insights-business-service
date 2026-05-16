"""Ask AI query proxy services.

This package is the Business Service side of Ask AI. It resolves tenant/document
scope, validates ownership, enforces entitlement/usage, calls Context Engine via
an adapter, observes the result, and persists session turns.

Prompt assembly, tool selection, and retrieval intelligence stay in Context
Engine. Routes should call the facade service instead of importing helpers.
"""
