"""Rule loading for the Legal court intelligence layer.

Mongo is the runtime policy registry. YAML is only a conservative bootstrap
source so local/dev/test runs have the same narrow observe-first rules before a
reviewed Mongo override exists. Rule documents never execute code. They select
one of the fixed interpreter templates in this package and supply markers,
scope, severity, and source requirements.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import yaml
from shared_layer.logging import StructuredLogger

from models.verticals.legal import LegalIntelligenceRule

logger = StructuredLogger.get_logger("business-service.legal.intelligence")


class LegalIntelligenceRuleRegistry:
    """Load YAML seed rules and apply Mongo-backed operational overrides."""

    def __init__(
        self,
        *,
        repository: Any | None = None,
        rules_root: Path | None = None,
        cache_ttl_seconds: int = 300,
    ):
        self.repository = repository
        self.rules_root = rules_root or Path(__file__).parent
        self.cache_ttl_seconds = max(int(cache_ttl_seconds or 300), 0)
        self._cached_at: float = 0.0
        self._cache: list[LegalIntelligenceRule] | None = None

    def active_rules(self, *, bypass_cache: bool = False) -> list[LegalIntelligenceRule]:
        if not bypass_cache and self._cache is not None and self._cache_is_fresh():
            return list(self._cache)
        rules = self._seed_rules()
        overrides = self._rule_overrides()
        if overrides:
            rules_by_id = {rule.rule_id: rule for rule in rules}
            for override in overrides:
                if not isinstance(override, dict) or not str(override.get("rule_id") or "").strip():
                    logger.warning(
                        "Skipping invalid Legal intelligence rule override",
                        component="LegalIntelligenceRuleRegistry",
                        operation="active_rules",
                    )
                    continue
                rule_id = str(override["rule_id"]).strip()
                existing = rules_by_id.get(rule_id)
                try:
                    if existing:
                        merged = existing.model_dump(mode="json")
                        merged.update({key: value for key, value in override.items() if key != "_id"})
                        rules_by_id[rule_id] = LegalIntelligenceRule.model_validate(merged)
                    else:
                        rules_by_id[rule_id] = LegalIntelligenceRule.model_validate(override)
                except Exception:
                    logger.warning(
                        "Skipping invalid Legal intelligence rule override",
                        component="LegalIntelligenceRuleRegistry",
                        operation="active_rules",
                        rule_id=rule_id,
                    )
                    continue
            rules = list(rules_by_id.values())

        active = [rule for rule in rules if not rule.disabled and rule.status != "disabled"]
        self._cache = active
        self._cached_at = time.monotonic()
        return list(active)

    def rules_for_status(self, statuses: set[str], *, bypass_cache: bool = False) -> list[LegalIntelligenceRule]:
        return [rule for rule in self.active_rules(bypass_cache=bypass_cache) if rule.status in statuses]

    def _cache_is_fresh(self) -> bool:
        return self.cache_ttl_seconds > 0 and (time.monotonic() - self._cached_at) < self.cache_ttl_seconds

    def _seed_rules(self) -> list[LegalIntelligenceRule]:
        rules: list[LegalIntelligenceRule] = []
        for path in sorted(self.rules_root.rglob("*.yaml")):
            try:
                payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except Exception as exc:
                logger.warning(
                    "Could not load Legal intelligence seed rule file",
                    component="LegalIntelligenceRuleRegistry",
                    operation="seed_rules",
                    path=str(path),
                    error_type=type(exc).__name__,
                )
                continue
            raw_rules = payload.get("rules") if isinstance(payload, dict) else None
            for item in raw_rules or []:
                try:
                    rules.append(LegalIntelligenceRule.model_validate(item))
                except Exception:
                    logger.warning(
                        "Skipping invalid Legal intelligence seed rule",
                        component="LegalIntelligenceRuleRegistry",
                        operation="seed_rules",
                        path=str(path),
                        rule_id=item.get("rule_id") if isinstance(item, dict) else None,
                    )
        return rules

    def _rule_overrides(self) -> list[dict[str, Any]]:
        if not self.repository:
            return []
        try:
            return self.repository.list_rule_overrides()
        except Exception as exc:
            logger.warning(
                "Could not load Legal intelligence rule overrides",
                component="LegalIntelligenceRuleRegistry",
                operation="rule_overrides",
                error_type=type(exc).__name__,
            )
            return []
