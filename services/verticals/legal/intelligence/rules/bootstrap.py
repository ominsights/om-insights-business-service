"""Bootstrap helpers for Legal intelligence rules.

The registry reads YAML defaults at runtime, but Mongo is the operational
policy source once rules are reviewed. Keep bootstrap tiny and deterministic:
future admin tooling can call this helper to upsert seed rules, but automatic
promotion from observations to Mongo rules is intentionally forbidden.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal import LegalIntelligenceRule


def seed_rule_documents(rules: list[LegalIntelligenceRule]) -> list[dict[str, Any]]:
    """Return Mongo-ready seed rule docs without writing them."""

    return [rule.model_dump(mode="json") for rule in rules]
