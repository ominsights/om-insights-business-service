"""Cross-boundary contracts for future service extraction.

This package is intentionally small. It holds stable vocabulary that another
runtime could consume later, such as outbox event shapes. Product workflows
stay in `services/`; persistence stays in `repositories/`.
"""
