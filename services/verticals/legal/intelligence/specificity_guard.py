"""POST validation for Legal summary specificity."""

from __future__ import annotations

import re
from typing import Any

from models.verticals.legal import (
    LegalCourtPayloadClassification,
    LegalSpecificityValidationResult,
    LegalSpecificityViolation,
)

_MARKER_ALIASES = {
    "Order XXXIX": ("order xxxix", "order 39 cpc", "order 39 rule", "order 39 rules", "o. xxxix", "o.39"),
    "Order 39": ("order 39 cpc", "order 39 rule", "order 39 rules", "order xxxix", "o.39", "o. xxxix"),
    "temporary injunction": ("temporary injunction", "interim injunction"),
    "interim injunction": ("interim injunction", "temporary injunction"),
    "Section 138": ("section 138", "s. 138"),
    "NI Act": ("ni act", "negotiable instruments act", "negotiable instruments"),
    "Negotiable Instruments Act": ("negotiable instruments act", "negotiable instruments", "ni act"),
    "Section 5": ("section 5", "s. 5"),
    "Limitation Act": ("limitation act",),
    "Section 34": ("section 34", "s. 34"),
    "Arbitration Act": ("arbitration act", "arbitration and conciliation"),
    "Specific Relief Act": ("specific relief act",),
    "Transfer of Property Act": ("transfer of property act", "tpa"),
}
_AUTHORITY_SUPPORT_PHRASES = (
    "binding precedent",
    "binding authority",
    "provider-backed precedent",
    "provider backed precedent",
    "provider-backed authorities",
    "provider backed authorities",
    "strong authority",
    "strong authorities",
    "settled by authority",
    "supported by precedent",
)
_AUTHORITY_ABSENCE_PHRASES = (
    "no provider-backed authorities",
    "no provider backed authorities",
    "no usable authorities",
    "no provider-backed precedents",
    "no provider backed precedents",
    "authorities were not found",
    "precedent research returned no",
)
_FORBIDDEN_VERIFICATION_ASSURANCE_PHRASES = (
    "no manual verification needed",
    "no manual verification is needed",
    "manual verification not needed",
    "no further verification needed",
    "no lawyer verification needed",
    "requires no verification",
    "does not require manual verification",
    "without manual verification",
)
_IA_RELIEF_EXPANSIONS = {
    "temporary injunction": ("temporary injunction", "interim injunction", "order xxxix", "order 39"),
    "stay application": ("stay application", "stay petition", "interim stay", "stay relief"),
    "receiver application": ("receiver application", "appoint receiver", "appointment of receiver"),
    "amendment application": ("amendment application", "amend plaint", "amendment of plaint", "order vi rule 17"),
    "impleadment application": ("impleadment application", "implead party", "order i rule 10"),
    "delay condonation": ("delay condonation", "condonation of delay", "condone delay"),
}
_MERITS_DISPOSAL_PHRASES = (
    "disposed on merits",
    "decided on merits",
    "dismissed on merits",
    "allowed on merits",
    "decreed on merits",
    "final decree",
    "suit decreed",
)


class LegalSpecificityGuard:
    """Reject source-unsupported legal specificity before persistence."""

    def __init__(self, *, mode: str = "enforce", enabled_rule_ids: set[str] | None = None):
        self.mode = mode if mode in {"observe", "warn", "enforce"} else "observe"
        self.enabled_rule_ids = enabled_rule_ids

    def validate_summary_sections(
        self,
        *,
        summary_sections: dict[str, Any],
        classification: LegalCourtPayloadClassification | dict[str, Any] | None,
        research_results: dict[str, Any] | None = None,
        workflow: str = "initial",
    ) -> LegalSpecificityValidationResult:
        classification_model = self._classification(classification)
        reference_context = self._reference_context(classification_model, None)
        violations: list[LegalSpecificityViolation] = []
        support_text = self._flatten_text(research_results or {})
        for section, value in (summary_sections or {}).items():
            violations.extend(
                self._authority_absence_violations(
                    text=self._flatten_text(value),
                    section=str(section),
                    research_results=research_results or {},
                )
            )
            violations.extend(
                self._violations_for_text(
                    text=self._flatten_text(value),
                    section=str(section),
                    classification=classification_model,
                    reference_context=reference_context,
                    support_text=support_text,
                    patch_index=None,
                )
            )
        return self._result(violations=violations, workflow=workflow)

    def filter_patch_operations(
        self,
        *,
        patch: dict[str, Any],
        classification: LegalCourtPayloadClassification | dict[str, Any] | None,
        matter_source_packet: dict[str, Any] | None = None,
        support_payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], LegalSpecificityValidationResult]:
        classification_model = self._classification(classification)
        source_delta = (
            matter_source_packet.get("source_delta")
            if isinstance(matter_source_packet, dict) and isinstance(matter_source_packet.get("source_delta"), dict)
            else {}
        )
        support_text = self._flatten_text({"source_delta": source_delta, "support": support_payload or {}})
        reference_context = self._reference_context(classification_model, matter_source_packet)
        filtered = dict(patch)
        accepted: list[dict[str, Any]] = []
        rejected_indices: list[int] = []
        accepted_indices: list[int] = []
        violations: list[LegalSpecificityViolation] = []
        for index, operation in enumerate(patch.get("patch_operations") or []):
            if not isinstance(operation, dict):
                accepted.append(operation)
                accepted_indices.append(index)
                continue
            section = str(operation.get("section") or "")
            text = self._flatten_text({"value": operation.get("value"), "reason": operation.get("reason")})
            operation_violations = self._violations_for_text(
                text=text,
                section=section,
                classification=classification_model,
                reference_context=reference_context,
                support_text=support_text,
                patch_index=index,
            )
            if operation_violations and self.mode == "enforce":
                rejected_indices.append(index)
                violations.extend(operation_violations)
                continue
            if operation_violations:
                violations.extend(operation_violations)
            accepted.append(operation)
            accepted_indices.append(index)
        filtered["patch_operations"] = accepted
        result = self._result(violations=violations, workflow="enrichment")
        result.rejected_patch_indices = rejected_indices
        result.accepted_patch_indices = accepted_indices
        return filtered, result

    def _violations_for_text(
        self,
        *,
        text: str,
        section: str,
        classification: LegalCourtPayloadClassification | None,
        reference_context: dict[str, Any],
        support_text: str,
        patch_index: int | None,
    ) -> list[LegalSpecificityViolation]:
        if not text or not classification:
            return self._verification_assurance_violations(
                text=text,
                section=section,
                patch_index=patch_index,
            )
        violations: list[LegalSpecificityViolation] = []
        violations.extend(
            self._verification_assurance_violations(
                text=text,
                section=section,
                patch_index=patch_index,
            )
        )
        violations.extend(
            self._reference_clarity_violations(
                text=text,
                section=section,
                reference_context=reference_context,
                support_text=support_text,
                patch_index=patch_index,
            )
        )
        marker_coverage = classification.source_coverage.marker_coverage
        for marker, aliases in _MARKER_ALIASES.items():
            if not self._contains_any(text, aliases):
                continue
            if self._contains_any(support_text, aliases):
                continue
            coverage_state = marker_coverage.get(marker)
            if marker in classification.forbidden_inferences or coverage_state == "absent_in_examined_source":
                rule_id = self._rule_id_for_marker(marker)
                if self.enabled_rule_ids is not None and rule_id not in self.enabled_rule_ids:
                    continue
                violations.append(
                    LegalSpecificityViolation(
                        rule_id=rule_id,
                        marker=marker,
                        section=section,
                        reason=(f"{marker} was asserted, but examined CNR-native source fields did not support it."),
                        source_backed=False,
                        patch_index=patch_index,
                    )
                )
        return violations

    def _reference_clarity_violations(
        self,
        *,
        text: str,
        section: str,
        reference_context: dict[str, Any],
        support_text: str,
        patch_index: int | None,
    ) -> list[LegalSpecificityViolation]:
        if not isinstance(reference_context, dict) or not reference_context:
            return []
        violations: list[LegalSpecificityViolation] = []
        ambiguities = [item for item in reference_context.get("ambiguities") or [] if isinstance(item, dict)]
        if self._has_ambiguity(ambiguities, reference_type="application") or self._has_ambiguity(
            ambiguities,
            raw_text="call with IAs",
        ):
            for marker, aliases in _IA_RELIEF_EXPANSIONS.items():
                if self._contains_any(text, aliases) and not self._contains_any(support_text, aliases):
                    violations.append(
                        LegalSpecificityViolation(
                            rule_id="legal_intel.reference_clarity_guard",
                            marker=marker,
                            section=section,
                            reason=(
                                f"{marker} was asserted, but the reference context marks IA relief/purpose as "
                                "unresolved or ambiguous."
                            ),
                            source_backed=False,
                            patch_index=patch_index,
                        )
                    )
        if self._has_ambiguity(ambiguities, raw_text="disposed") and self._contains_any(
            text,
            _MERITS_DISPOSAL_PHRASES,
        ):
            if not self._contains_any(support_text, _MERITS_DISPOSAL_PHRASES):
                violations.append(
                    LegalSpecificityViolation(
                        rule_id="legal_intel.reference_clarity_guard",
                        marker="disposal on merits",
                        section=section,
                        reason=(
                            "The output stated a merits disposal, but the reference context only supports "
                            "disposed/disposal language without final-order basis."
                        ),
                        source_backed=False,
                        patch_index=patch_index,
                    )
                )
        for ambiguity in ambiguities:
            if ambiguity.get("reference_type") != "party":
                continue
            role = str((ambiguity.get("metadata") or {}).get("role") or "").lower()
            names = [str(item).lower() for item in (ambiguity.get("metadata") or {}).get("names") or [] if item]
            if not role or not names:
                continue
            ordinal_match = self._contains_role_ordinal(text, role=role)
            if not ordinal_match:
                continue
            if any(self._contains_name_mapping(text, role=role, name=name) for name in names):
                violations.append(
                    LegalSpecificityViolation(
                        rule_id="legal_intel.reference_clarity_guard",
                        marker=f"{role} ordinal mapping",
                        section=section,
                        reason=(
                            f"The output mapped a {role} ordinal to a name, but provider data did not supply "
                            "party serials."
                        ),
                        source_backed=False,
                        patch_index=patch_index,
                    )
                )
        return violations

    def _verification_assurance_violations(
        self,
        *,
        text: str,
        section: str,
        patch_index: int | None,
    ) -> list[LegalSpecificityViolation]:
        rule_id = "legal_intel.no_final_verification_assurance"
        if self.enabled_rule_ids is not None and rule_id not in self.enabled_rule_ids:
            return []
        if not self._contains_any(text, _FORBIDDEN_VERIFICATION_ASSURANCE_PHRASES):
            return []
        return [
            LegalSpecificityViolation(
                rule_id=rule_id,
                marker="manual verification not needed",
                section=section,
                reason=(
                    "The summary implied lawyer/source verification is unnecessary. Legal AI output must remain "
                    "source-checkable and lawyer-reviewable."
                ),
                source_backed=False,
                patch_index=patch_index,
            )
        ]

    def _authority_absence_violations(
        self,
        *,
        text: str,
        section: str,
        research_results: dict[str, Any],
    ) -> list[LegalSpecificityViolation]:
        rule_id = "legal_intel.authority_absence_guard"
        if self.enabled_rule_ids is not None and rule_id not in self.enabled_rule_ids:
            return []
        if self._has_usable_authorities(research_results):
            return []
        if not self._contains_any(text, _AUTHORITY_SUPPORT_PHRASES):
            return []
        if self._contains_any(text, _AUTHORITY_ABSENCE_PHRASES):
            return []
        return [
            LegalSpecificityViolation(
                rule_id=rule_id,
                marker="provider-backed authority",
                section=section,
                reason=(
                    "The summary presented provider-backed authority support, but research_results "
                    "did not contain usable authorities."
                ),
                source_backed=False,
            )
        ]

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

    def _result(
        self,
        *,
        violations: list[LegalSpecificityViolation],
        workflow: str,
    ) -> LegalSpecificityValidationResult:
        if not violations:
            return LegalSpecificityValidationResult(mode=self.mode, valid=True, action="pass")
        action = "reject" if self.mode == "enforce" else ("warn" if self.mode == "warn" else "pass")
        return LegalSpecificityValidationResult(
            mode=self.mode,
            valid=self.mode != "enforce",
            action=action,
            violations=violations,
            rule_hits=[
                {
                    "rule_id": violation.rule_id,
                    "marker": violation.marker,
                    "section": violation.section,
                    "workflow": workflow,
                    "action": action,
                }
                for violation in violations
            ],
            warnings=[
                {
                    "code": "LEGAL_INTELLIGENCE_SPECIFICITY_GUARD",
                    "message": violation.reason,
                    "marker": violation.marker,
                    "section": violation.section,
                }
                for violation in violations
            ],
        )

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
        matter_source_packet: dict[str, Any] | None,
    ) -> dict[str, Any]:
        packet_context = (
            matter_source_packet.get("reference_context") if isinstance(matter_source_packet, dict) else None
        )
        if isinstance(packet_context, dict) and packet_context:
            return packet_context
        if classification and isinstance(classification.reference_context, dict):
            return classification.reference_context
        return {}

    def _rule_id_for_marker(self, marker: str) -> str:
        if marker in {"Order XXXIX", "Order 39", "temporary injunction", "interim injunction"}:
            return "legal_intel.vague_ia_no_order_39"
        return "legal_intel.statute_source_guard"

    def _contains_any(self, text: str, aliases: tuple[str, ...]) -> bool:
        normalized = text.lower()
        return any(re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", normalized) for alias in aliases)

    def _has_ambiguity(
        self,
        ambiguities: list[dict[str, Any]],
        *,
        reference_type: str | None = None,
        raw_text: str | None = None,
    ) -> bool:
        for ambiguity in ambiguities:
            if reference_type and ambiguity.get("reference_type") != reference_type:
                continue
            if raw_text and str(ambiguity.get("raw_text") or "").lower() != raw_text.lower():
                continue
            return True
        return False

    def _contains_name_mapping(self, text: str, *, role: str, name: str) -> bool:
        escaped_name = re.escape(name)
        role_patterns = self._role_ordinal_patterns(role)
        mapping_patterns = []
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

    def _flatten_text(self, value: Any) -> str:
        if isinstance(value, dict):
            return " ".join(self._flatten_text(item) for item in value.values()).lower()
        if isinstance(value, list):
            return " ".join(self._flatten_text(item) for item in value).lower()
        return str(value or "").lower()
