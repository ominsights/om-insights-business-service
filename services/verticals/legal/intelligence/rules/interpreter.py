"""Observe-first deterministic Legal intelligence rule interpreter.

This interpreter is intentionally narrower than an LLM judge. It catches known,
source-checkable failure modes that we have already seen in Indian court data:
generic IA shorthand becoming specific relief, disposal status becoming merits
language, authority claims without research, party ordinal guessing, and unsafe
"manual verification not needed" phrasing.

Mongo rule documents only choose a fixed template and provide parameters. They
cannot execute Python, regex snippets, or arbitrary expressions. When production
observations reveal a repeated pattern, add a reviewed template here only if the
pattern is deterministic and low-false-positive. If the issue is missing source
coverage, improve the normalizer/source-view/intelligence packet instead.
"""

from __future__ import annotations

import re
from typing import Any

from shared_layer.logging import StructuredLogger

from models.verticals.legal import (
    LegalCourtPayloadClassification,
    LegalIntelligenceEvaluationResult,
    LegalIntelligenceFinding,
    LegalIntelligenceRule,
)

logger = StructuredLogger.get_logger("business-service.legal.intelligence")

_SUPPORTED_TEMPLATES = {
    "claim_requires_source_marker",
    "authority_claim_requires_usable_research",
    "ia_relief_requires_application_or_order_support",
    "disposal_basis_requires_final_order_text",
    "party_ordinal_requires_serial",
    "risk_flag_requires_source_ref",
    "trusted_date_language_requires_court_record_fact",
    "manual_verification_assurance_phrase",
}


class LegalIntelligenceRuleInterpreter:
    """Evaluate deterministic observe-first rules against completed summary text."""

    def __init__(self, *, mode: str = "observe", rules: list[LegalIntelligenceRule] | None = None):
        self.mode = mode if mode in {"observe", "warn", "enforce"} else "observe"
        self.rules = [rule for rule in rules or [] if not rule.disabled and rule.status != "disabled"]

    def evaluate_summary_sections(
        self,
        *,
        summary_sections: dict[str, Any],
        classification: LegalCourtPayloadClassification | dict[str, Any] | None,
        research_results: dict[str, Any] | None = None,
        workflow: str = "initial",
        matter_intelligence_packet: dict[str, Any] | None = None,
    ) -> LegalIntelligenceEvaluationResult:
        """Return rule findings without deciding persistence.

        The result may carry `action="warn"` when high-severity product-safety
        phrases appear, but the summary worker must still persist the brief.
        """

        classification_model = self._classification(classification)
        packet = matter_intelligence_packet if isinstance(matter_intelligence_packet, dict) else {}
        reference_context = self._reference_context(classification_model, packet)
        support_text = self._source_support_text(packet=packet, research_results=research_results or {})
        court_record_facts = (
            packet.get("court_record_facts") if isinstance(packet.get("court_record_facts"), dict) else {}
        )
        findings: list[LegalIntelligenceFinding] = []
        for rule in self.rules:
            if not self._workflow_matches(rule, workflow):
                continue
            template = str((rule.match or {}).get("template") or "").strip()
            if template not in _SUPPORTED_TEMPLATES:
                logger.warning(
                    "Skipping unknown Legal intelligence rule template",
                    component="LegalIntelligenceRuleInterpreter",
                    operation="evaluate_summary_sections",
                    rule_id=rule.rule_id,
                    template=template,
                )
                continue
            findings.extend(
                self._evaluate_rule(
                    rule=rule,
                    template=template,
                    summary_sections=summary_sections or {},
                    classification=classification_model,
                    reference_context=reference_context,
                    research_results=research_results or {},
                    support_text=support_text,
                    court_record_facts=court_record_facts,
                )
            )
        return self._result(findings=findings, workflow=workflow)

    def _evaluate_rule(
        self,
        *,
        rule: LegalIntelligenceRule,
        template: str,
        summary_sections: dict[str, Any],
        classification: LegalCourtPayloadClassification | None,
        reference_context: dict[str, Any],
        research_results: dict[str, Any],
        support_text: str,
        court_record_facts: dict[str, Any],
    ) -> list[LegalIntelligenceFinding]:
        if template == "risk_flag_requires_source_ref":
            return self._risk_flag_findings(rule=rule, summary_sections=summary_sections)
        findings: list[LegalIntelligenceFinding] = []
        for section, value in (summary_sections or {}).items():
            if not self._section_matches(rule, str(section)):
                continue
            text = self._flatten_text(value)
            if not text:
                continue
            if template == "manual_verification_assurance_phrase":
                findings.extend(self._manual_verification_findings(rule=rule, text=text, section=str(section)))
            elif template == "authority_claim_requires_usable_research":
                findings.extend(
                    self._authority_findings(
                        rule=rule,
                        text=text,
                        section=str(section),
                        research_results=research_results,
                    )
                )
            elif template in {
                "claim_requires_source_marker",
                "ia_relief_requires_application_or_order_support",
                "disposal_basis_requires_final_order_text",
            }:
                findings.extend(
                    self._claim_source_findings(
                        rule=rule,
                        template=template,
                        text=text,
                        section=str(section),
                        support_text=support_text,
                    )
                )
            elif template == "party_ordinal_requires_serial":
                findings.extend(
                    self._party_ordinal_findings(
                        rule=rule,
                        text=text,
                        section=str(section),
                        reference_context=reference_context,
                    )
                )
            elif template == "trusted_date_language_requires_court_record_fact":
                findings.extend(
                    self._trusted_date_findings(
                        rule=rule,
                        text=text,
                        section=str(section),
                        court_record_facts=court_record_facts,
                    )
                )

        # Classification still carries the source-coverage absence map from the
        # old classifier. Keep using it as a weak signal only, never as a block.
        if template == "claim_requires_source_marker" and classification:
            findings.extend(
                self._classification_marker_absence_findings(
                    rule=rule,
                    summary_sections=summary_sections,
                    classification=classification,
                )
            )
        return findings

    def _claim_source_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        template: str,
        text: str,
        section: str,
        support_text: str,
    ) -> list[LegalIntelligenceFinding]:
        findings: list[LegalIntelligenceFinding] = []
        for marker in self._markers(rule, "claim_markers"):
            if not self._contains_marker(text, marker):
                continue
            source_markers = [marker] if template == "claim_requires_source_marker" else (
                self._markers(rule, "source_markers") or self._markers(rule, "claim_markers")
            )
            if self._contains_any_marker(support_text, source_markers):
                continue
            findings.append(self._finding(rule=rule, marker=marker, section=section, claim_text=self._excerpt(text)))
        return findings

    def _authority_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        text: str,
        section: str,
        research_results: dict[str, Any],
    ) -> list[LegalIntelligenceFinding]:
        if self._has_usable_authorities(research_results):
            return []
        if self._contains_any_marker(text, self._markers(rule, "negative_markers")):
            return []
        for marker in self._markers(rule, "claim_markers"):
            if self._contains_marker(text, marker):
                return [self._finding(rule=rule, marker=marker, section=section, claim_text=self._excerpt(text))]
        return []

    def _manual_verification_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        text: str,
        section: str,
    ) -> list[LegalIntelligenceFinding]:
        for marker in self._markers(rule, "claim_markers"):
            if self._contains_marker(text, marker):
                return [self._finding(rule=rule, marker=marker, section=section, claim_text=self._excerpt(text))]
        return []

    def _trusted_date_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        text: str,
        section: str,
        court_record_facts: dict[str, Any],
    ) -> list[LegalIntelligenceFinding]:
        if court_record_facts.get("next_date"):
            return []
        for marker in self._markers(rule, "claim_markers"):
            if self._contains_marker(text, marker):
                return [self._finding(rule=rule, marker=marker, section=section, claim_text=self._excerpt(text))]
        return []

    def _risk_flag_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        summary_sections: dict[str, Any],
    ) -> list[LegalIntelligenceFinding]:
        if not self._section_matches(rule, "risk_flags"):
            return []
        risk_flags = summary_sections.get("risk_flags")
        if not isinstance(risk_flags, list):
            return []
        findings: list[LegalIntelligenceFinding] = []
        for index, risk in enumerate(risk_flags):
            if not isinstance(risk, dict):
                continue
            refs = [str(ref).strip() for ref in risk.get("source_refs") or [] if str(ref).strip()]
            if refs:
                continue
            claim_text = str(risk.get("detail") or risk.get("label") or "").strip()
            findings.append(
                self._finding(
                    rule=rule,
                    marker="risk flag without source ref",
                    section="risk_flags",
                    claim_text=claim_text,
                    entry_index=index,
                )
            )
        return findings

    def _party_ordinal_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        text: str,
        section: str,
        reference_context: dict[str, Any],
    ) -> list[LegalIntelligenceFinding]:
        ambiguities = [item for item in reference_context.get("ambiguities") or [] if isinstance(item, dict)]
        findings: list[LegalIntelligenceFinding] = []
        for ambiguity in ambiguities:
            if ambiguity.get("reference_type") != "party":
                continue
            metadata = ambiguity.get("metadata") if isinstance(ambiguity.get("metadata"), dict) else {}
            role = str(metadata.get("role") or "").lower()
            names = [str(item).lower() for item in metadata.get("names") or [] if item]
            if not role or not names or not self._contains_role_ordinal(text, role=role):
                continue
            if any(self._contains_name_mapping(text, role=role, name=name) for name in names):
                findings.append(
                    self._finding(
                        rule=rule,
                        marker=f"{role} ordinal mapping",
                        section=section,
                        claim_text=self._excerpt(text),
                    )
                )
        return findings

    def _classification_marker_absence_findings(
        self,
        *,
        rule: LegalIntelligenceRule,
        summary_sections: dict[str, Any],
        classification: LegalCourtPayloadClassification,
    ) -> list[LegalIntelligenceFinding]:
        marker_coverage = classification.source_coverage.marker_coverage
        forbidden = set(classification.forbidden_inferences or [])
        findings: list[LegalIntelligenceFinding] = []
        for section, value in summary_sections.items():
            if not self._section_matches(rule, str(section)):
                continue
            text = self._flatten_text(value)
            for marker in self._markers(rule, "claim_markers"):
                coverage_state = marker_coverage.get(marker)
                if marker not in forbidden and coverage_state != "absent_in_examined_source":
                    continue
                if self._contains_marker(text, marker):
                    findings.append(
                        self._finding(rule=rule, marker=marker, section=str(section), claim_text=self._excerpt(text))
                    )
        return findings

    def _result(self, *, findings: list[LegalIntelligenceFinding], workflow: str) -> LegalIntelligenceEvaluationResult:
        if not findings:
            return LegalIntelligenceEvaluationResult(mode=self.mode, valid=True, action="pass")
        high_findings = [finding for finding in findings if finding.severity == "high"]
        action = "warn" if high_findings or any(rule_hit_status(find) == "warn" for find in findings) else "pass"
        warnings = [
            {
                "code": "LEGAL_INTELLIGENCE_OBSERVATION",
                "message": finding.reason,
                "severity": finding.severity,
                "rule_id": finding.rule_id,
                "marker": finding.marker,
                "section": finding.section,
            }
            for finding in findings
            if finding.severity == "high"
        ]
        return LegalIntelligenceEvaluationResult(
            mode=self.mode,
            valid=True,
            action=action,
            evaluation_status="warn" if action == "warn" else "observed",
            findings=findings,
            rule_hits=[
                {
                    "rule_id": finding.rule_id,
                    "finding_type": finding.finding_type,
                    "marker": finding.marker,
                    "section": finding.section,
                    "workflow": workflow,
                    "severity": finding.severity,
                    "action": action,
                }
                for finding in findings
            ],
            warnings=warnings,
        )

    def _finding(
        self,
        *,
        rule: LegalIntelligenceRule,
        marker: str,
        section: str,
        claim_text: str,
        entry_index: int | None = None,
    ) -> LegalIntelligenceFinding:
        return LegalIntelligenceFinding(
            rule_id=rule.rule_id,
            finding_type=self._finding_type_for_rule(rule),
            marker=marker,
            section=section,
            claim_text=claim_text,
            source_support="unsupported",
            severity=rule.severity,
            reason=rule.message or rule.description or f"{marker} requires source support.",
            suggested_rule_template=str((rule.match or {}).get("template") or "") or None,
            source_backed=False,
            entry_index=entry_index,
        )

    def _finding_type_for_rule(self, rule: LegalIntelligenceRule) -> str:
        template = str((rule.match or {}).get("template") or "")
        return {
            "authority_claim_requires_usable_research": "unsupported_authority_strength",
            "ia_relief_requires_application_or_order_support": "unsupported_ia_relief",
            "disposal_basis_requires_final_order_text": "unsupported_disposal_basis",
            "party_ordinal_requires_serial": "unsupported_party_ordinal",
            "trusted_date_language_requires_court_record_fact": "date_status_overstatement",
            "manual_verification_assurance_phrase": "manual_verification_assurance",
            "risk_flag_requires_source_ref": "missing_source_ref",
        }.get(template, str(rule.rule_type or "claim_pattern"))

    def _source_support_text(self, *, packet: dict[str, Any], research_results: dict[str, Any]) -> str:
        provider_evidence = packet.get("provider_evidence")
        if isinstance(provider_evidence, dict):
            # The Legal intelligence packet itself contains cautionary marker
            # names such as "Order XXXIX" inside source-coverage guidance. That
            # guidance is not source support. If we flatten it here, a guardrail
            # phrase can accidentally prove the very claim it was warning about.
            provider_evidence = {
                key: value for key, value in provider_evidence.items() if key != "legal_intelligence"
            }
        source_context = packet.get("source_context")
        if isinstance(source_context, dict):
            source_context = {
                key: value
                for key, value in source_context.items()
                if key not in {"reference_context", "source_ref_guide"}
            }
        support_payload = {
            "court_record_facts": packet.get("court_record_facts"),
            "provider_evidence": provider_evidence,
            "source_context": source_context,
            "current_research": packet.get("current_research"),
            "previous_research": packet.get("previous_research"),
            "research_results": research_results,
        }
        return self._flatten_text(support_payload)

    def _classification(
        self,
        value: LegalCourtPayloadClassification | dict[str, Any] | None,
    ) -> LegalCourtPayloadClassification | None:
        if isinstance(value, LegalCourtPayloadClassification):
            return value
        if isinstance(value, dict) and value:
            try:
                return LegalCourtPayloadClassification.model_validate(value)
            except Exception:
                return None
        return None

    def _reference_context(
        self,
        classification: LegalCourtPayloadClassification | None,
        packet: dict[str, Any],
    ) -> dict[str, Any]:
        provider_context = (
            ((packet.get("provider_evidence") or {}).get("legal_intelligence") or {}).get("reference_context")
            if isinstance(packet.get("provider_evidence"), dict)
            else None
        )
        if isinstance(provider_context, dict) and provider_context:
            return provider_context
        if classification and isinstance(classification.reference_context, dict):
            return classification.reference_context
        return {}

    def _workflow_matches(self, rule: LegalIntelligenceRule, workflow: str) -> bool:
        workflows = (rule.scope or {}).get("workflows")
        return not workflows or str(workflow) in {str(item) for item in workflows}

    def _section_matches(self, rule: LegalIntelligenceRule, section: str) -> bool:
        sections = (rule.scope or {}).get("sections")
        return not sections or str(section) in {str(item) for item in sections}

    def _markers(self, rule: LegalIntelligenceRule, key: str) -> list[str]:
        markers = (rule.match or {}).get(key)
        if not isinstance(markers, list):
            return []
        return [str(marker).strip().lower() for marker in markers if str(marker).strip()]

    def _contains_any_marker(self, text: str, markers: list[str]) -> bool:
        return any(self._contains_marker(text, marker) for marker in markers)

    def _contains_marker(self, text: str, marker: str) -> bool:
        if not marker:
            return False
        normalized = text.lower()
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(marker.lower())}(?![a-z0-9])", normalized))

    def _contains_name_mapping(self, text: str, *, role: str, name: str) -> bool:
        escaped_name = re.escape(name)
        role_patterns = self._role_ordinal_patterns(role)
        mapping_patterns: list[str] = []
        for role_pattern in role_patterns:
            mapping_patterns.extend(
                (
                    rf"\b{role_pattern}\s*[:,(-]\s*{escaped_name}\b",
                    rf"\b{escaped_name}\s*\(\s*{role_pattern}\s*\)",
                    rf"\b{escaped_name}\s+(?:as|is|was|shown as|listed as)\s+{role_pattern}\b",
                    rf"\b{role_pattern}\s+(?:is|was|means|refers to)\s+{escaped_name}\b",
                )
            )
        return any(re.search(pattern, text) for pattern in mapping_patterns)

    def _contains_role_ordinal(self, text: str, *, role: str) -> bool:
        return any(re.search(rf"\b{pattern}\b", text) for pattern in self._role_ordinal_patterns(role))

    def _role_ordinal_patterns(self, role: str) -> tuple[str, ...]:
        normalized = re.escape(role)
        aliases: tuple[str, ...] = {
            "petitioner": ("p",),
            "plaintiff": ("p",),
            "respondent": ("r",),
            "defendant": ("d",),
            "accused": ("a",),
            "appellant": ("a",),
            "decree holder": ("dh",),
            "judgment debtor": ("jd",),
        }.get(role, ())
        return (
            rf"{normalized}\s+[0-9]+",
            *[rf"{re.escape(alias)}\s*[0-9]+" for alias in aliases],
        )

    def _has_usable_authorities(self, research_results: dict[str, Any]) -> bool:
        if not isinstance(research_results, dict):
            return False
        for key in ("key_precedents", "authority_refs", "authorities", "results"):
            value = research_results.get(key)
            if isinstance(value, list) and any(self._authority_item_has_identity(item) for item in value):
                return True
        source_quality = research_results.get("source_quality_summary")
        if isinstance(source_quality, dict):
            for key in ("document_excerpt_count", "fragment_count", "headline_only_count", "metadata_only_count"):
                try:
                    if int(source_quality.get(key) or 0) > 0:
                        return True
                except (TypeError, ValueError):
                    continue
        return False

    def _authority_item_has_identity(self, item: Any) -> bool:
        if isinstance(item, str):
            return bool(item.strip())
        if not isinstance(item, dict):
            return False
        return bool(
            str(
                item.get("title")
                or item.get("citation")
                or item.get("document_id")
                or item.get("url")
                or item.get("provider")
                or ""
            ).strip()
        )

    def _flatten_text(self, value: Any) -> str:
        if isinstance(value, dict):
            return " ".join(self._flatten_text(item) for item in value.values()).lower()
        if isinstance(value, list):
            return " ".join(self._flatten_text(item) for item in value).lower()
        return str(value or "").lower()

    def _excerpt(self, text: str, *, limit: int = 260) -> str:
        return " ".join(str(text or "").split())[:limit]


def rule_hit_status(finding: LegalIntelligenceFinding) -> str:
    """Return the persisted action bucket implied by a finding severity."""

    return "warn" if finding.severity == "high" else "observe"
