"""Legal court intelligence contracts.

These models describe Legal-owned QA observations around AI summary workflows.
They are product governance state, not prompt memory, not Context Engine
telemetry, and not a source of court facts.

Problem 6 deliberately moved this layer from blocking post-validation to an
observe-first loop:
* deterministic rules catch known, narrow patterns;
* the LLM judge discovers semantic drift asynchronously after a brief is completed;
* Mongo stores runtime rule policy and observations;
* human review decides whether a pattern graduates into packet/normalizer/rule
  changes.

Future agents should not promote observation findings directly into trusted
facts, KB entries, prompts, or matter state. If real CNR imports expose a
repeated drift pattern, first decide whether the fix belongs in trusted
normalization, source-view diffing, source-ledger fingerprints, the curated
intelligence packet, or a deterministic rule template.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LegalIntelligenceRuleType = Literal[
    "claim_pattern",
    "source_support",
    "reference_clarity",
    "research_support",
    "safety_phrase",
    "judge_candidate",
]
LegalIntelligenceRuleStatus = Literal["candidate", "observe", "warn", "enforce", "disabled"]
LegalIntelligenceValidationMode = Literal["observe", "warn", "enforce"]
LegalIntelligenceWorkflow = Literal["initial", "delta_aware_refresh"]
LegalIntelligenceSeverity = Literal["info", "warning", "high"]
LegalSourceSupportVerdict = Literal["supported", "unsupported", "unclear"]
LegalFaithfulnessVerdict = Literal[
    "supported",
    "minor_concerns",
    "material_concerns",
    "insufficient_source_context",
    "unavailable",
    "invalid",
]
LegalReferenceType = Literal["party", "application", "procedural_term", "statute", "case_type"]
LegalReferenceResolutionStatus = Literal["resolved", "ambiguous", "unresolved"]
LegalReferenceConfidence = Literal["high", "medium", "low"]


class LegalSourceCoverageSnapshot(BaseModel):
    """What source fields were examined before treating absence as meaningful."""

    model_config = ConfigDict(str_strip_whitespace=True)

    coverage_level: Literal["thin", "standard", "rich"] = "thin"
    examined_fields: list[str] = Field(default_factory=list)
    unexamined_sources: list[str] = Field(default_factory=list)
    source_states: dict[str, str] = Field(default_factory=dict)
    marker_coverage: dict[str, str] = Field(default_factory=dict)
    absence_proof_available: bool = False


class LegalCourtPayloadClassification(BaseModel):
    """PRE-classification over CNR-native matter data."""

    model_config = ConfigDict(str_strip_whitespace=True)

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


class LegalIntelligenceFinding(BaseModel):
    """One observe-first finding from a deterministic rule or LLM judge.

    `source_backed` and `entry_index` remain for older tests/callers, but the
    canonical v1 fields are `source_support`, `severity`, `claim_text`, and
    `source_refs_examined`.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    rule_id: str
    finding_type: str = "claim_pattern"
    marker: str = ""
    section: str | None = None
    claim_text: str = ""
    source_support: LegalSourceSupportVerdict = "unsupported"
    severity: LegalIntelligenceSeverity = "warning"
    reason: str
    source_refs_examined: list[str] = Field(default_factory=list)
    suggested_rule_template: str | None = None
    source_backed: bool = False
    entry_index: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalIntelligenceEvaluationResult(BaseModel):
    """Deterministic POST-summary evaluation result.

    The `action` may be `warn` for high-severity product-safety wording, but it
    must not be used to reject a summary in v1. Summary persistence should fail
    only for CE transport/schema failures, not QA findings.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    mode: LegalIntelligenceValidationMode = "observe"
    valid: bool = True
    action: Literal["pass", "warn"] = "pass"
    evaluation_status: Literal["pass", "warn", "observed"] = "pass"
    findings: list[LegalIntelligenceFinding] = Field(default_factory=list)
    rule_hits: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[dict[str, Any]] = Field(default_factory=list)


class LegalIntelligenceRule(BaseModel):
    """Data-defined rule with YAML seed and optional Mongo override support.

    Mongo config supplies parameters only. The Business Service interpreter owns
    the fixed template implementations, so a rule document can never execute
    arbitrary code.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="allow")

    rule_id: str
    rule_type: LegalIntelligenceRuleType
    status: LegalIntelligenceRuleStatus
    description: str = ""
    scope: dict[str, Any] = Field(default_factory=dict)
    match: dict[str, Any] = Field(default_factory=dict)
    source_requirements: dict[str, bool] = Field(default_factory=dict)
    severity: LegalIntelligenceSeverity = "warning"
    message: str = ""
    disabled: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class LegalFaithfulnessJudgeFinding(BaseModel):
    """One structured finding from the CE/MCP faithfulness judge."""

    model_config = ConfigDict(str_strip_whitespace=True)

    finding_type: Literal[
        "unsupported_ia_relief",
        "unsupported_statute_claim",
        "unsupported_disposal_basis",
        "unsupported_authority_strength",
        "date_status_overstatement",
        "missing_source_ref",
        "manual_verification_assurance",
        "other",
    ] = "other"
    section: str = ""
    claim_text: str = ""
    source_support: LegalSourceSupportVerdict = "unclear"
    severity: LegalIntelligenceSeverity = "warning"
    source_refs_examined: list[str] = Field(default_factory=list)
    reason: str = ""
    suggested_rule_template: str | None = None


class LegalFaithfulnessJudgeResult(BaseModel):
    """Observe-only LLM judge result for summary faithfulness."""

    model_config = ConfigDict(str_strip_whitespace=True)

    faithfulness_verdict: LegalFaithfulnessVerdict = "unavailable"
    findings: list[LegalFaithfulnessJudgeFinding] = Field(default_factory=list)
    judge_metadata: dict[str, Any] = Field(default_factory=dict)
    status: Literal["ok", "unavailable", "invalid"] = "ok"


class LegalIntelligenceObservation(BaseModel):
    """Durable observation for learning-loop review and future promotion."""

    model_config = ConfigDict(str_strip_whitespace=True)

    observation_id: str
    business_id: str
    matter_id: str
    summary_id: str | None = None
    workflow: LegalIntelligenceWorkflow
    source_packet_hash: str | None = None
    generation_mode: str = "initial"
    research_policy: str = "bounded_research"
    classification: dict[str, Any] = Field(default_factory=dict)
    deterministic_findings: list[dict[str, Any]] = Field(default_factory=list)
    judge_findings: list[dict[str, Any]] = Field(default_factory=list)
    judge_verdict: str | None = None
    judge_metadata: dict[str, Any] = Field(default_factory=dict)
    validation_result: dict[str, Any] = Field(default_factory=dict)
    rule_hits: list[dict[str, Any]] = Field(default_factory=list)
    source_coverage: dict[str, Any] = Field(default_factory=dict)
    candidate_rules: list[dict[str, Any]] = Field(default_factory=list)
    review_status: Literal["unreviewed", "reviewed", "promoted", "dismissed"] = "unreviewed"
    created_at: datetime
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
