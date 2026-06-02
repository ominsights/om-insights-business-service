"""Provider-backed research step for Legal intelligence worker runs.

Research is a separate CE call only when the run policy asks for bounded or
refresh research. Normal delta-aware refreshes reuse the previous research
manifest and never spend provider research tokens automatically.
"""

from __future__ import annotations

from typing import Any

from models.verticals.legal.fingerprints import stable_hash
from services.context_engine.errors import (
    ContextEngineAdapterError,
    ContextEngineTimeoutError,
    ContextEngineUnavailableError,
)
from services.verticals.legal.matters.summary.host_contract import LegalMatterAISummaryHostContract


class LegalMatterAISummaryWorkerResearchMixin(LegalMatterAISummaryHostContract):
    """Fetch and normalize optional provider-backed research artifacts."""

    def _research_for_current_run(
        self,
        *,
        business_id: str,
        matter: dict[str, Any],
        summary: dict[str, Any],
        run_id: str,
        research_policy: str,
        matter_intelligence_packet: dict[str, Any],
    ) -> dict[str, Any]:
        """Fetch provider-backed research only for paths that explicitly ask for it.

        The summary tool is intentionally not asked to "perform research" inside
        a template prompt. When research is desired, the worker makes a separate
        CE call to the existing MCP research chain and then gives the resulting
        bounded artifact to the complete-brief tool.
        """

        if research_policy not in {"bounded_research", "refresh_research"}:
            return {}
        research_run_id = self._bounded_ce_request_id(f"{run_id}:research")
        payload = self._matter_ai_summary_research_ce_payload(
            business_id=business_id,
            matter=matter,
            summary=summary,
            run_id=research_run_id,
            matter_intelligence_packet=matter_intelligence_packet,
        )
        try:
            ce_response = self.context_engine_adapter.extract_structured(payload, request_id=research_run_id)
        except (
            ContextEngineTimeoutError,
            ContextEngineUnavailableError,
            ContextEngineAdapterError,
        ) as exc:
            warning = {
                "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_UNAVAILABLE",
                "message": "Legal authority research was unavailable for this brief run.",
            }
            if research_policy == "refresh_research":
                return {
                    "blocked": True,
                    "failure_reason": str(exc),
                    "warnings": [warning],
                }
            return {
                "research_policy_hint": research_policy,
                "research_results": {},
                "research_manifest": {},
                "warnings": [warning],
            }
        research = self._research_from_ce_response(ce_response)
        if research_policy == "refresh_research" and research.get("research_status") in {"failed", "error"}:
            return {
                "blocked": True,
                "failure_reason": self._research_failure_reason(research),
                "warnings": research.get("warnings") or [],
            }
        if (
            research_policy == "refresh_research"
            and not research.get("research_results")
            and not research.get("research_manifest")
        ):
            return {
                "blocked": True,
                "failure_reason": self._research_failure_reason(
                    research,
                    default="Legal authority research returned no usable artifacts",
                ),
                "warnings": research.get("warnings")
                or [
                    {
                        "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_EMPTY",
                        "message": "Legal authority research returned no usable artifacts for this brief run.",
                    }
                ],
            }
        return {
            "research_policy_hint": research_policy,
            **research,
        }

    def _partial_research_failure_metadata(self, current_research: dict[str, Any] | None) -> dict[str, Any]:
        """Record research-stage facts when the later brief write fails.

        We do not persist partial research as a completed source of truth. The
        metadata is only for support/debugging, so a failed brief cannot be
        mistaken for a usable researched brief.
        """

        if not isinstance(current_research, dict) or not current_research:
            return {}
        research_results = current_research.get("research_results")
        research_manifest = current_research.get("research_manifest")
        metadata: dict[str, Any] = {
            "research_stage": "completed",
            "research_policy_hint": current_research.get("research_policy_hint"),
            "research_status": current_research.get("research_status"),
            "research_warning_count": len(current_research.get("warnings") or []),
        }
        if isinstance(research_results, dict) and research_results:
            metadata["research_results_hash"] = stable_hash(research_results)
        if isinstance(research_manifest, dict) and research_manifest:
            metadata["research_manifest"] = research_manifest
        return {key: value for key, value in metadata.items() if value not in (None, "", [], {})}

    def _research_from_ce_response(self, ce_response: dict[str, Any]) -> dict[str, Any]:
        """Extract research artifacts from a CE response without assuming one exact envelope."""

        structured = ce_response.get("structured_data")
        structured = structured if isinstance(structured, dict) else {}
        artifact_outputs = self._first_dict(
            ce_response.get("artifact_outputs"),
            structured.get("artifact_outputs"),
            self._nested_dict(structured, "data", "artifact_outputs"),
        )
        status = str(structured.get("status") or ce_response.get("status") or "").strip().lower()

        research_results = self._first_dict(
            artifact_outputs.get("research_results"),
            structured.get("research_results"),
            self._nested_dict(structured, "data", "research_results"),
            self._nested_dict(structured, "research_results", "research_results"),
        )
        research_manifest = self._first_dict(
            artifact_outputs.get("research_manifest"),
            structured.get("research_manifest"),
            self._nested_dict(structured, "data", "research_manifest"),
        )
        authority_results = self._first_dict(
            artifact_outputs.get("authority_results"),
            structured.get("authority_results"),
            self._nested_dict(structured, "data", "authority_results"),
        )
        warnings = structured.get("warnings") if isinstance(structured.get("warnings"), list) else []
        if not warnings and isinstance(research_results.get("warnings"), list):
            warnings = research_results.get("warnings") or []
        if not warnings and self._authority_results_have_no_results(authority_results):
            warnings = [
                {
                    "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES",
                    "message": "Legal authority research returned no usable authorities for this brief run.",
                }
            ]
        if status in {"failed", "error"} and not warnings:
            warnings = [
                {
                    "code": "LEGAL_MATTER_INTELLIGENCE_RESEARCH_FAILED",
                    "message": "Legal authority research failed for this brief run.",
                }
            ]
        if not research_manifest and authority_results:
            research_manifest = self._research_manifest_from_authority_results(
                authority_results,
                warnings=warnings,
            )
        return {
            "research_status": status or "unknown",
            "research_results": research_results,
            "research_manifest": research_manifest,
            "warnings": warnings,
        }

    @classmethod
    def _research_manifest_from_authority_results(
        cls,
        authority_results: dict[str, Any],
        *,
        warnings: list[Any] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(authority_results, dict) or not authority_results:
            return {}
        provider_metadata = (
            authority_results.get("provider_metadata")
            if isinstance(authority_results.get("provider_metadata"), dict)
            else {}
        )
        query = authority_results.get("query") if isinstance(authority_results.get("query"), dict) else {}
        if not query and isinstance(authority_results.get("legal_research_query"), dict):
            query = authority_results.get("legal_research_query") or {}
        results = authority_results.get("results") if isinstance(authority_results.get("results"), list) else []
        authority_warnings = (
            authority_results.get("warnings")
            if isinstance(authority_results.get("warnings"), list)
            else []
        )
        warning_codes = cls._research_warning_codes(*authority_warnings, *(warnings or []))
        status = str(authority_results.get("status") or "").strip().lower() or "unknown"
        manifest: dict[str, Any] = {
            "provider": provider_metadata.get("provider") or authority_results.get("provider"),
            "status": status,
            "result_count": len(results),
            "reason": "no_authorities" if cls._authority_results_have_no_results(authority_results) else None,
            "query": cls._research_manifest_query(query),
            "queries_attempted": provider_metadata.get("queries_attempted"),
            "warning_codes": warning_codes,
        }
        return {key: value for key, value in manifest.items() if value not in (None, "", [], {})}

    @staticmethod
    def _research_manifest_query(query: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(query, dict):
            return {}
        allowed_fields = (
            "primary_query",
            "alternative_queries",
            "legal_issues",
            "acts_sections",
            "court_level",
            "result_limit",
        )
        return {
            field: query.get(field)
            for field in allowed_fields
            if query.get(field) not in (None, "", [], {})
        }

    @staticmethod
    def _research_warning_codes(*warnings: Any) -> list[str]:
        codes: list[str] = []
        seen: set[str] = set()
        for warning in warnings:
            if not isinstance(warning, dict):
                continue
            code = str(warning.get("code") or "").strip()
            if not code or code in seen:
                continue
            seen.add(code)
            codes.append(code)
        return codes

    @staticmethod
    def _authority_results_have_no_results(authority_results: dict[str, Any]) -> bool:
        status = str(authority_results.get("status") or "").strip().lower()
        if status in {"no_results", "empty"}:
            return True
        results = authority_results.get("results")
        warnings = authority_results.get("warnings")
        return (
            isinstance(results, list)
            and not results
            and isinstance(warnings, list)
            and any(
                str(item.get("code") or "").upper() == "NO_RESULTS"
                for item in warnings
                if isinstance(item, dict)
            )
        )

    @staticmethod
    def _research_failure_reason(
        research: dict[str, Any],
        *,
        default: str = "Legal authority research failed",
    ) -> str:
        warning_codes = {
            str(item.get("code") or "").upper()
            for item in research.get("warnings") or []
            if isinstance(item, dict)
        }
        if "LEGAL_MATTER_INTELLIGENCE_RESEARCH_NO_AUTHORITIES" in warning_codes:
            return "Legal authority research returned no usable authorities"
        return default
