from __future__ import annotations

from datetime import datetime, timezone

from models.verticals.legal import LegalSpecificityValidationResult
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.intelligence.classifier import LegalCourtPayloadClassifier
from services.verticals.legal.intelligence.observation_writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.reference_clarity import LegalCourtReferenceClarityBuilder
from services.verticals.legal.intelligence.rule_registry import LegalIntelligenceRuleRegistry
from services.verticals.legal.intelligence.service import LegalCourtIntelligenceService
from services.verticals.legal.intelligence.specificity_guard import LegalSpecificityGuard


class _RuleRepository:
    def __init__(self, overrides: list[dict] | None = None):
        self.overrides = overrides or []
        self.observations: list[dict] = []

    def list_rule_overrides(self):
        return list(self.overrides)

    def record_observation(self, **kwargs):
        observation = {
            "observation_id": "obs-1",
            **kwargs,
            "created_at": datetime.now(timezone.utc),
        }
        self.observations.append(observation)
        return observation


def test_classifier_marks_missing_order_text_as_unknown_not_absent():
    classification = LegalCourtPayloadClassifier().classify(
        matter={"current_purpose": "CALL WITH IAS"},
        normalized_payload={
            "matter": {"current_purpose": "CALL WITH IAS"},
            "orders": [{"title": "Order dated 01 Apr 2026", "text_available": False}],
        },
    )

    assert classification.stage_specificity == "vague"
    assert classification.source_coverage.marker_coverage["Order XXXIX"] == "unknown_because_order_text_missing"
    assert "Order XXXIX" in classification.forbidden_inferences


def test_specificity_guard_allows_marker_when_examined_source_supports_it():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={
            "orders": [
                {
                    "title": "Order on IA",
                    "text_available": True,
                    "text_excerpt": "Application under Order XXXIX for temporary injunction was listed.",
                }
            ]
        },
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"key_issues": ["Order XXXIX temporary injunction"]},
        classification=classification,
        research_results={},
    )

    assert result.valid is True
    assert result.action == "pass"


def test_specificity_guard_rejects_unsupported_order_39_claim():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={
            "orders": [
                {
                    "title": "Order on IA",
                    "text_available": True,
                    "text_excerpt": "The matter was called with IAs. No relief type is visible.",
                }
            ]
        },
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"risk_flags": [{"detail": "Order XXXIX temporary injunction risk is central."}]},
        classification=classification,
        research_results={},
    )

    assert result.valid is False
    assert result.action == "reject"
    assert {violation.rule_id for violation in result.violations} == {"legal_intel.vague_ia_no_order_39"}


def test_reference_clarity_resolves_serial_party_without_guessing_missing_ordinals():
    context = LegalCourtReferenceClarityBuilder().build(
        matter={},
        normalized_payload={
            "parties": [
                {
                    "side": "respondent",
                    "display_role": "respondent",
                    "name": "NANNAPANENI RAMESH BABU",
                    "serial": "2",
                    "source_ref": "party-r2",
                },
                {
                    "side": "respondent",
                    "display_role": "respondent",
                    "name": "SECOND RESPONDENT WITHOUT SERIAL",
                    "source_ref": "party-rx",
                },
                {
                    "side": "respondent",
                    "display_role": "respondent",
                    "name": "THIRD RESPONDENT WITHOUT SERIAL",
                    "source_ref": "party-ry",
                },
            ]
        },
    )

    resolved_labels = {item.normalized_label for item in context.resolutions}
    assert "Respondent 2: NANNAPANENI RAMESH BABU" in resolved_labels
    assert any(item.raw_text == "respondent ordinal references" for item in context.ambiguities)


def test_reference_clarity_preserves_criminal_accused_role_from_source_key():
    context = LegalCourtReferenceClarityBuilder().build(
        matter={},
        normalized_payload={
            "parties": [
                {
                    "side": "respondent",
                    "source_party_key": "accused",
                    "name": "A. KUMAR",
                    "serial": "1",
                    "source_ref": "party-a1",
                }
            ]
        },
    )

    resolution = context.resolutions[0]
    assert resolution.metadata["role"] == "accused"
    assert resolution.normalized_label == "Accused 1: A. KUMAR"


def test_reference_clarity_marks_ia_purpose_ambiguous_and_call_with_ias_safe():
    context = LegalCourtReferenceClarityBuilder().build(
        matter={"current_purpose": "CALL WITH IAS"},
        normalized_payload={
            "matter": {"current_purpose": "CALL WITH IAS"},
            "applications": [{"ia_number": "IA 12/25", "status": "pending", "source_ref": "ia-12"}],
        },
    )

    assert any(item.raw_text == "IA 12/25" and item.resolution_status == "ambiguous" for item in context.resolutions)
    assert any(item.raw_text == "IA 12/25" for item in context.ambiguities)
    assert any(item.raw_text == "call with IAs" for item in context.ambiguities)


def test_specificity_guard_rejects_ia_relief_expansion_from_reference_context():
    classification = LegalCourtPayloadClassifier().classify(
        matter={"current_purpose": "CALL WITH IAS"},
        normalized_payload={
            "matter": {"current_purpose": "CALL WITH IAS"},
            "applications": [{"ia_number": "IA 12/25", "status": "pending"}],
        },
    )
    context = LegalCourtReferenceClarityBuilder().build(
        matter={"current_purpose": "CALL WITH IAS"},
        normalized_payload={
            "matter": {"current_purpose": "CALL WITH IAS"},
            "applications": [{"ia_number": "IA 12/25", "status": "pending"}],
        },
    )
    classification.reference_context = context.model_dump(mode="json")

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"key_issues": ["IA 12/25 is a stay application requiring urgent stay relief."]},
        classification=classification,
        research_results={},
    )

    assert result.valid is False
    assert any(violation.rule_id == "legal_intel.reference_clarity_guard" for violation in result.violations)


def test_specificity_guard_rejects_party_ordinal_name_mapping_when_serials_missing():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={"matter": {"case_type": "OS"}},
    )
    context = LegalCourtReferenceClarityBuilder().build(
        matter={},
        normalized_payload={
            "parties": [
                {"side": "respondent", "name": "BETA ONE", "source_ref": "party-1"},
                {"side": "respondent", "name": "BETA TWO", "source_ref": "party-2"},
            ]
        },
    )
    classification.reference_context = context.model_dump(mode="json")

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"current_status": "Respondent 2: BETA TWO was directed to file counter."},
        classification=classification,
        research_results={},
    )

    assert result.valid is False
    assert any(violation.marker == "respondent ordinal mapping" for violation in result.violations)


def test_specificity_guard_rejects_party_shorthand_name_mapping_when_serials_missing():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={"matter": {"case_type": "OS"}},
    )
    context = LegalCourtReferenceClarityBuilder().build(
        matter={},
        normalized_payload={
            "parties": [
                {"side": "respondent", "name": "BETA ONE", "source_ref": "party-1"},
                {"side": "respondent", "name": "BETA TWO", "source_ref": "party-2"},
            ]
        },
    )
    classification.reference_context = context.model_dump(mode="json")

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"current_status": "R2: BETA TWO was directed to file counter."},
        classification=classification,
        research_results={},
    )

    assert result.valid is False
    assert any(violation.marker == "respondent ordinal mapping" for violation in result.violations)


def test_serial_order_number_does_not_support_cpc_order_39():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={
            "orders": [
                {
                    "title": "Order 39",
                    "text_available": True,
                    "text_excerpt": "The matter was listed and adjourned.",
                }
            ]
        },
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"key_issues": ["Order 39 CPC temporary injunction"]},
        classification=classification,
        research_results={},
    )

    assert classification.source_coverage.marker_coverage["Order 39"] == "absent_in_examined_source"
    assert result.valid is False


def test_specificity_guard_filters_only_offending_enrichment_patch():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={
            "orders": [
                {
                    "title": "Order on IA",
                    "text_available": True,
                    "text_excerpt": "The matter was called with IAs. No injunction relief is visible.",
                }
            ]
        },
    )
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "risk_flags",
                "stable_key": "test-risk",
                "value": {"detail": "Order XXXIX temporary injunction risk exists."},
                "reason": "The new source mentions an IA.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1", "locator": "order-1"}],
            },
            {
                "operation": "upsert",
                "section": "lawyer_attention_points",
                "stable_key": "test-attention",
                "value": "Verify the latest IA papers before the next date.",
                "reason": "The new source shows IA listing but not relief details.",
                "source_refs": [{"type": "court_snapshot", "source_id": "snap-1", "locator": "order-1"}],
            },
        ],
    }

    filtered, result = LegalSpecificityGuard(mode="enforce").filter_patch_operations(
        patch=patch,
        classification=classification,
        matter_source_packet={"source_delta": {"court_snapshot_changes": [{"source_id": "snap-1"}]}},
    )

    assert [op["section"] for op in filtered["patch_operations"]] == ["lawyer_attention_points"]
    assert result.rejected_patch_indices == [0]
    assert result.accepted_patch_indices == [1]


def test_specificity_guard_allows_enrichment_marker_when_evidence_supports_it():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={
            "orders": [
                {
                    "title": "Order on IA",
                    "text_available": True,
                    "text_excerpt": "The matter was called with IAs. No relief type is visible.",
                }
            ]
        },
    )
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "risk_flags",
                "stable_key": "test-risk",
                "value": {"detail": "Order XXXIX temporary injunction risk exists."},
                "reason": "The uploaded document says the IA is under Order XXXIX.",
                "source_refs": [{"type": "uploaded_document", "source_id": "doc-1", "locator": "chunk-1"}],
            }
        ],
    }

    filtered, result = LegalSpecificityGuard(mode="enforce").filter_patch_operations(
        patch=patch,
        classification=classification,
        matter_source_packet={"source_delta": {"documents": [{"document_id": "doc-1"}]}},
        support_payload={"evidence_chunks": [{"text": "IA under Order XXXIX for temporary injunction"}]},
    )

    assert len(filtered["patch_operations"]) == 1
    assert result.rejected_patch_indices == []
    assert result.action == "pass"


def test_authority_absence_guard_rejects_false_precedent_support():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={"matter": {"case_type": "OS"}},
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"precedent_summary": "This issue is supported by strong authority."},
        classification=classification,
        research_results={"key_precedents": [], "authority_refs": []},
    )

    assert result.valid is False
    assert {violation.rule_id for violation in result.violations} == {"legal_intel.authority_absence_guard"}


def test_authority_absence_guard_allows_honest_absence_language():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={"matter": {"case_type": "OS"}},
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={"precedent_summary": "No provider-backed authorities were found for this issue."},
        classification=classification,
        research_results={"key_precedents": [], "authority_refs": []},
    )

    assert result.valid is True


def test_specificity_guard_rejects_no_manual_verification_assurance():
    classification = LegalCourtPayloadClassifier().classify(
        matter={},
        normalized_payload={"matter": {"case_type": "OS"}},
    )

    result = LegalSpecificityGuard(mode="enforce").validate_summary_sections(
        summary_sections={
            "precedent_summary": "The provider-backed authorities are strong and no manual verification needed."
        },
        classification=classification,
        research_results={"key_precedents": [{"title": "A v B", "document_id": "123"}]},
    )

    assert result.valid is False
    assert result.action == "reject"
    assert {violation.rule_id for violation in result.violations} == {"legal_intel.no_final_verification_assurance"}


def test_specificity_guard_filters_patch_with_no_verification_assurance():
    patch = {
        "base_summary_id": "summary-1",
        "patch_operations": [
            {
                "operation": "upsert",
                "section": "lawyer_attention_points",
                "stable_key": "test-attention",
                "value": "This uploaded authority requires no verification before use.",
                "reason": "The source appears complete.",
                "source_refs": [{"type": "uploaded_document", "source_id": "doc-1"}],
            },
            {
                "operation": "upsert",
                "section": "lawyer_attention_points",
                "stable_key": "test-attention",
                "value": "Verify the uploaded authority against the original source before relying on it.",
                "reason": "Provider-backed legal output stays lawyer-reviewable.",
                "source_refs": [{"type": "uploaded_document", "source_id": "doc-1"}],
            },
        ],
    }

    filtered, result = LegalSpecificityGuard(mode="enforce").filter_patch_operations(
        patch=patch,
        classification=None,
        matter_source_packet={"source_delta": {"documents": [{"document_id": "doc-1"}]}},
    )

    assert [op["value"] for op in filtered["patch_operations"]] == [
        "Verify the uploaded authority against the original source before relying on it."
    ]
    assert result.rejected_patch_indices == [0]
    assert result.accepted_patch_indices == [1]


def test_rule_registry_accepts_partial_mongo_disable_override():
    repository = _RuleRepository(overrides=[{"rule_id": "legal_intel.vague_ia_no_order_39", "disabled": True}])
    registry = LegalIntelligenceRuleRegistry(repository=repository, cache_ttl_seconds=0)

    rule_ids = {rule.rule_id for rule in registry.active_rules()}

    assert "legal_intel.vague_ia_no_order_39" not in rule_ids
    assert "legal_intel.statute_source_guard" in rule_ids


def test_global_kill_switch_bypasses_classification_and_validation():
    repository = _RuleRepository()
    service = LegalCourtIntelligenceService(
        settings=LegalVerticalSettings(legal_intelligence_kill_all=True),
        rule_registry=LegalIntelligenceRuleRegistry(repository=repository),
        observation_writer=LegalIntelligenceObservationWriter(repository=repository),
    )

    classification = service.classify_court_payload(matter={}, normalized_payload={"matter": {"case_type": "OS"}})
    result = service.validate_summary_sections(
        summary_sections={"risk_flags": [{"detail": "Order XXXIX risk"}]},
        classification=None,
        research_results={},
        workflow="initial",
    )

    assert classification is None
    assert isinstance(result, LegalSpecificityValidationResult)
    assert result.action == "pass"
    assert result.valid is True
