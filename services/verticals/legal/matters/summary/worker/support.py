"""Small durable-state helpers for Legal intelligence worker runs."""

from __future__ import annotations

from typing import Any

from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract
from services.verticals.legal.matters.summary.source_hash import matter_summary_source_hash


class LegalMatterAISummaryWorkerSupportMixin(LegalMatterAISummaryHostContract):
    """Keep worker orchestration focused by housing source/status helper methods."""

    def _matter_ai_summary_record(self, *, business_id: str, summary_id: str) -> dict[str, Any] | None:
        if not self.matter_ai_summary_repository:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=summary_id,
        )

    def _required_message_string(self, message: dict[str, Any], key: str) -> str:
        value = str(message.get(key) or "").strip()
        if not value:
            raise ValueError(f"Legal matter AI summary worker message missing {key}")
        return value

    @staticmethod
    def _first_dict(*values: Any) -> dict[str, Any]:
        for value in values:
            if isinstance(value, dict) and value:
                return value
        return {}

    @staticmethod
    def _nested_dict(value: dict[str, Any], *path: str) -> dict[str, Any]:
        current: Any = value
        for key in path:
            if not isinstance(current, dict):
                return {}
            current = current.get(key)
        return current if isinstance(current, dict) else {}

    def _base_summary_for_run(self, *, business_id: str, summary: dict[str, Any]) -> dict[str, Any] | None:
        base_summary_id = summary.get("base_summary_id")
        if not base_summary_id:
            return None
        return self.matter_ai_summary_repository.find_by_id(
            business_id=business_id,
            summary_id=str(base_summary_id),
        )

    def _summary_source_hash_matches(
        self,
        *,
        summary: dict[str, Any],
        normalized_payload: dict[str, Any],
        full_manifest: dict[str, Any],
        source_context: dict[str, Any] | None = None,
    ) -> bool:
        if summary.get("generation_mode") == "delta_aware_refresh":
            if not full_manifest:
                return True
            source_delta = (source_context or {}).get("source_delta") if isinstance(source_context, dict) else {}
            expected = self._delta_refresh_summary_source_hash(
                full_manifest=full_manifest,
                source_delta_fingerprint=(source_delta or {}).get("delta_hash"),
                base_summary_id=summary.get("base_summary_id"),
            )
            return expected == summary.get("summary_source_hash")
        matter = self.repository.find_by_id(
            business_id=str(summary.get("business_id") or ""),
            matter_id=str(summary.get("matter_id") or ""),
        )
        source_hash = matter_summary_source_hash(
            summary_repository=self.matter_ai_summary_repository,
            normalized_payload=normalized_payload,
            matter=matter,
        )
        return source_hash == summary.get("summary_source_hash")

    def _research_output_for_policy(
        self,
        *,
        parsed: dict[str, Any],
        base_summary: dict[str, Any] | None,
        research_policy: str,
        current_research: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        research_results = parsed.get("research_results") if isinstance(parsed.get("research_results"), dict) else {}
        research_manifest = parsed.get("research_manifest") if isinstance(parsed.get("research_manifest"), dict) else {}
        current_research = current_research if isinstance(current_research, dict) else {}
        if research_policy in {"bounded_research", "refresh_research"}:
            if not research_results:
                research_results = current_research.get("research_results") or {}
            if not research_manifest:
                research_manifest = current_research.get("research_manifest") or {}
        if research_policy == "reuse_existing" and base_summary:
            if not research_results:
                research_results = base_summary.get("research_results") or {}
            if not research_manifest:
                research_manifest = base_summary.get("research_manifest") or {}
        return research_results or {}, research_manifest or {}

    def _brief_change_summary(
        self,
        *,
        parsed: dict[str, Any],
        base_summary: dict[str, Any] | None,
        summary_sections: dict[str, Any],
        source_delta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        fallback = self._fallback_brief_change_summary(
            base_summary=base_summary,
            summary_sections=summary_sections,
        )
        value = parsed.get("brief_change_summary")
        if not base_summary:
            # Initial generation creates the baseline; it is not a change story.
            if isinstance(value, dict):
                headline = str(value.get("headline") or "").strip()
                if headline:
                    fallback["headline"] = headline[:240]
            return fallback
        if isinstance(value, dict) and value:
            normalized = self._normalized_brief_change_summary(value, fallback=fallback)
            return self._with_hearing_outcome_source_change(normalized, source_delta=source_delta)
        return fallback

    def _fallback_brief_change_summary(
        self,
        *,
        base_summary: dict[str, Any] | None,
        summary_sections: dict[str, Any],
    ) -> dict[str, Any]:
        if not base_summary:
            return {
                "update_scope": "initial",
                "headline": "Initial matter intelligence brief generated.",
                "changed_sections": [],
                "preserved_sections": [],
                "change_log": [],
            }
        previous = (
            base_summary.get("summary_sections") if isinstance(base_summary.get("summary_sections"), dict) else {}
        )
        changed = [key for key, value in summary_sections.items() if value != previous.get(key)]
        preserved = [key for key, value in summary_sections.items() if value == previous.get(key)]
        return {
            "update_scope": "material" if changed else "none",
            "headline": f"{len(changed)} section(s) updated." if changed else "No material changes.",
            "changed_sections": sorted(changed),
            "preserved_sections": sorted(preserved),
            "change_log": [
                {"section": section, "operation": "updated", "reason": "Section changed after source refresh."}
                for section in sorted(changed)
            ],
        }

    @staticmethod
    def _normalized_brief_change_summary(value: dict[str, Any], *, fallback: dict[str, Any]) -> dict[str, Any]:
        """Fill optional CE change metadata without trusting partial shapes."""

        normalized = dict(fallback)
        update_scope = str(value.get("update_scope") or "").strip()
        if update_scope in {"initial", "none", "minor", "material", "major"}:
            normalized["update_scope"] = update_scope
        headline = str(value.get("headline") or "").strip()
        if headline:
            normalized["headline"] = headline[:240]
        if normalized.get("update_scope") == "initial":
            normalized["changed_sections"] = []
            normalized["preserved_sections"] = []
            normalized["change_log"] = []
            return normalized
        for key in ("changed_sections", "preserved_sections"):
            if isinstance(value.get(key), list):
                normalized[key] = [str(item) for item in value[key] if str(item).strip()][:12]
        if isinstance(value.get("change_log"), list):
            normalized["change_log"] = [item for item in value["change_log"] if isinstance(item, dict)][:12]
        return normalized

    @staticmethod
    def _with_hearing_outcome_source_change(
        summary: dict[str, Any],
        *,
        source_delta: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if summary.get("update_scope") != "none" or not isinstance(source_delta, dict):
            return summary
        if not any(isinstance(item, dict) for item in source_delta.get("hearing_outcomes") or []):
            return summary
        changed_sections = [
            str(item)
            for item in summary.get("changed_sections") or []
            if str(item).strip() and str(item).strip() != "source_refs"
        ]
        preserved_sections = [
            str(item)
            for item in summary.get("preserved_sections") or []
            if str(item).strip() and str(item).strip() != "source_refs"
        ]
        change_log = [item for item in summary.get("change_log") or [] if isinstance(item, dict)]
        return {
            **summary,
            "update_scope": "minor",
            "headline": "Hearing outcome source included in refreshed brief.",
            "changed_sections": [*changed_sections, "source_refs"],
            "preserved_sections": preserved_sections,
            "change_log": [
                *change_log,
                {
                    "section": "source_refs",
                    "operation": "updated",
                    "reason": "New hearing outcome source was included in the refresh.",
                },
            ][:12],
        }
