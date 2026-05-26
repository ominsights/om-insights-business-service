"""Legal court intelligence contracts.

These models describe deterministic Legal-owned observations and guards around
AI summary workflows. They are product governance state, not prompt memory and
not Context Engine telemetry.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LegalIntelligenceRuleType = Literal["hard_guard", "classifier", "advisory_hint"]
LegalIntelligenceRuleStatus = Literal["candidate", "observe", "warn", "enforce", "disabled"]
LegalIntelligenceValidationMode = Literal["observe", "warn", "enforce"]
LegalIntelligenceWorkflow = Literal["initial", "enrichment", "court_refresh"]
LegalReferenceType = Literal["party", "application", "procedural_term", "statute", "case_type"]
LegalReferenceResolutionStatus = Literal["resolved", "ambiguous", "unresolved"]
LegalReferenceConfidence = Literal["high", "medium", "low"]


class LegalSourceCoverageSnapshot(BaseModel):
    """What source fields were examined before treating absence as meaningful."""

    model_config = ConfigDict(str_strip_whitespace=True)

    schema_version: str = "legal_source_coverage.v1"
    coverage_level: Literal["thin", "standard", "rich"] = "thin"
    examined_fields: list[str] = Field(default_factory=list)
    unexamined_sources: list[str] = Field(default_factory=list)
    source_states: dict[str, str] = Field(default_factory=dict)
    marker_coverage: dict[str, str] = Field(default_factory=dict)
    absence_proof_available: bool = False


class LegalCourtPayloadClassification(BaseModel):
    """PRE-classification over CNR-native matter data."""

    model_config = ConfigDict(str_strip_whitespace=True)

    schema_version: str = "legal_court_payload_classification.v1"
    classification_id: str
    data_quality: Literal["thin", "standard", "rich"] = "thin"
    matter_category: Literal["civil_os", "ni_138", "criminal", "execution", "family", "unknown"] = "unknown"
    stage_specificity: Literal["vague", "clear"] = "vague"
    order_text_available: bool = False
    authority_search_useful: bool = True
    allowed_legal_markers: list[str] = Field(default_factory=list)
    forbidden_inferences: list[str] = Field(default_factory=list)
    summary_mode: Literal["standard", "cautious", "minimal"] = "cautious"
    source_coverage: LegalSourceCoverageSnapshot = Field(default_factory=LegalSourceCoverageSnapshot)
    reference_context: dict[str, Any] = Field(default_factory=dict)
    rule_hits: list[dict[str, Any]] = Field(default_factory=list)


class LegalReferenceResolution(BaseModel):
    """Source-backed explanation for one court shorthand or reference."""

    model_config = ConfigDict(str_strip_whitespace=True)

    raw_text: str
    normalized_label: str
    reference_type: LegalReferenceType
    resolution_status: LegalReferenceResolutionStatus
    confidence: LegalReferenceConfidence = "low"
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)
    examined_fields: list[str] = Field(default_factory=list)
    lawyer_safe_explanation: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalReferenceAmbiguity(BaseModel):
    """A reference that must remain raw or cautious because source support is incomplete."""

    model_config = ConfigDict(str_strip_whitespace=True)

    raw_text: str
    reference_type: LegalReferenceType
    reason: str
    source_refs: list[dict[str, Any] | str] = Field(default_factory=list)
    examined_fields: list[str] = Field(default_factory=list)
    safe_handling: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalReferenceContext(BaseModel):
    """Prompt-safe map of Indian court shorthand to source-backed meaning."""

    model_config = ConfigDict(str_strip_whitespace=True)

    context_id: str
    resolutions: list[LegalReferenceResolution] = Field(default_factory=list)
    ambiguities: list[LegalReferenceAmbiguity] = Field(default_factory=list)
    guidance: list[str] = Field(default_factory=list)
    source_coverage: dict[str, Any] = Field(default_factory=dict)


class LegalSpecificityViolation(BaseModel):
    """One unsupported legal-specific claim found by the POST guard."""

    model_config = ConfigDict(str_strip_whitespace=True)

    rule_id: str
    marker: str
    section: str | None = None
    reason: str
    source_backed: bool = False
    patch_index: int | None = None


class LegalSpecificityValidationResult(BaseModel):
    """POST-validation result for summary sections or enrichment patches."""

    model_config = ConfigDict(str_strip_whitespace=True)

    schema_version: str = "legal_specificity_validation.v1"
    mode: LegalIntelligenceValidationMode = "observe"
    valid: bool = True
    action: Literal["pass", "warn", "reject"] = "pass"
    violations: list[LegalSpecificityViolation] = Field(default_factory=list)
    rule_hits: list[dict[str, Any]] = Field(default_factory=list)
    rejected_patch_indices: list[int] = Field(default_factory=list)
    accepted_patch_indices: list[int] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class LegalIntelligenceRule(BaseModel):
    """Data-defined rule with YAML seed and optional Mongo override support."""

    model_config = ConfigDict(str_strip_whitespace=True)

    rule_id: str
    rule_type: LegalIntelligenceRuleType
    status: LegalIntelligenceRuleStatus
    description: str = ""
    markers: list[str] = Field(default_factory=list)
    trigger: dict[str, Any] = Field(default_factory=dict)
    disabled: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalIntelligenceObservation(BaseModel):
    """Durable observation for learning-loop review and future promotion."""

    model_config = ConfigDict(str_strip_whitespace=True)

    observation_id: str
    business_id: str
    matter_id: str
    summary_id: str | None = None
    workflow: LegalIntelligenceWorkflow
    classification: dict[str, Any] = Field(default_factory=dict)
    validation_result: dict[str, Any] = Field(default_factory=dict)
    rule_hits: list[dict[str, Any]] = Field(default_factory=list)
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    candidate_rules: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
