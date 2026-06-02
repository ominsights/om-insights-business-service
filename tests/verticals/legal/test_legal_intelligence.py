from __future__ import annotations

from datetime import datetime, timezone

from models.verticals.legal import LegalIntelligenceEvaluationResult
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.intelligence.classification import LegalCourtPayloadClassifier
from services.verticals.legal.intelligence.judges.ce_response import (
    faithfulness_judge_unavailable,
    parse_faithfulness_judge_response,
)
from services.verticals.legal.intelligence.observations.writer import LegalIntelligenceObservationWriter
from services.verticals.legal.intelligence.reference_clarity import LegalCourtReferenceClarityBuilder
from services.verticals.legal.intelligence.rules.interpreter import LegalIntelligenceRuleInterpreter
from services.verticals.legal.intelligence.rules.registry import LegalIntelligenceRuleRegistry
from services.verticals.legal.intelligence.service import LegalCourtIntelligenceService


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


def _interpreter(repository: _RuleRepository | None = None) -> LegalIntelligenceRuleInterpreter:
    registry = LegalIntelligenceRuleRegistry(repository=repository or _RuleRepository(), cache_ttl_seconds=0)
    return LegalIntelligenceRuleInterpreter(mode="observe", rules=registry.rules_for_status({"observe", "warn"}))


def test_classifier_ignores_demoted_stage_fields_and_uses_examined_order_markers():
    classification = LegalCourtPayloadClassifier().classify(
        matter={"current_purpose": "CALL WITH IAS"},
        normalized_payload={
            "matter": {"current_purpose": "CALL WITH IAS"},
            "orders": [{"title": "Order XXXIX dated 01 Apr 2026", "text_available": False}],
        },
    )

    assert classification.stage_specificity == "clear"
    assert classification.source_coverage.marker_coverage["Order XXXIX"] == "present_in_examined_source"
    assert "Order XXXIX" not in classification.forbidden_inferences


def test_rule_interpreter_allows_marker_when_examined_source_supports_it():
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

    result = _interpreter().evaluate_summary_sections(
        summary_sections={"key_issues": ["Order XXXIX temporary injunction"]},
        classification=classification,
        research_results={},
        matter_intelligence_packet={
            "provider_evidence": {
                "orders": [
                    {
                        "text_excerpt": "Application under Order XXXIX for temporary injunction was listed.",
                    }
                ]
            }
        },
    )

    assert result.valid is True
    assert result.action == "pass"
    assert result.findings == []


def test_rule_interpreter_observes_unsupported_ia_relief_without_rejecting():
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

    result = _interpreter().evaluate_summary_sections(
        summary_sections={"risk_flags": [{"detail": "Order XXXIX temporary injunction risk is central."}]},
        classification=classification,
        research_results={},
        matter_intelligence_packet={
            "provider_evidence": {
                "orders": [{"text_excerpt": "The matter was called with IAs. No relief type is visible."}]
            }
        },
    )

    assert result.valid is True
    assert result.action == "pass"
    assert "legal_intel.generic_ia_no_specific_relief" in {finding.rule_id for finding in result.findings}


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
            ]
        },
    )

    resolved_labels = {item.normalized_label for item in context.resolutions}
    assert "Respondent 2: NANNAPANENI RAMESH BABU" in resolved_labels
    assert any(item.raw_text == "respondent ordinal references" for item in context.ambiguities)


def test_rule_interpreter_observes_party_ordinal_name_mapping_when_serials_missing():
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

    result = _interpreter().evaluate_summary_sections(
        summary_sections={"current_status": "Respondent 2: BETA TWO was directed to file counter."},
        classification=classification,
        research_results={},
    )

    assert result.valid is True
    assert any(finding.marker == "respondent ordinal mapping" for finding in result.findings)


def test_rule_interpreter_warns_on_manual_verification_assurance_without_rejecting():
    result = _interpreter().evaluate_summary_sections(
        summary_sections={"case_overview": "No manual verification is needed because the brief is complete."},
        classification=None,
        research_results={},
    )

    assert result.valid is True
    assert result.action == "warn"
    assert {finding.rule_id for finding in result.findings} == {"legal_intel.no_manual_verification_assurance"}
    assert result.warnings[0]["severity"] == "high"


def test_rule_registry_accepts_partial_mongo_disable_override():
    repository = _RuleRepository(
        overrides=[
            {
                "rule_id": "legal_intel.generic_ia_no_specific_relief",
                "status": "disabled",
                "disabled": True,
            }
        ]
    )
    registry = LegalIntelligenceRuleRegistry(repository=repository, cache_ttl_seconds=0)

    active_ids = {rule.rule_id for rule in registry.active_rules()}

    assert "legal_intel.generic_ia_no_specific_relief" not in active_ids
    assert "legal_intel.no_manual_verification_assurance" in active_ids


def test_rule_registry_ignores_unknown_template_without_executing_mongo_logic():
    repository = _RuleRepository(
        overrides=[
            {
                "rule_id": "custom.unsafe",
                "rule_type": "claim_pattern",
                "status": "observe",
                "match": {"template": "__import__('os').system('echo unsafe')", "claim_markers": ["unsafe"]},
                "severity": "warning",
                "message": "Unsafe template should be ignored.",
            }
        ]
    )
    result = _interpreter(repository).evaluate_summary_sections(
        summary_sections={"case_overview": "unsafe"},
        classification=None,
        research_results={},
    )

    assert all(finding.rule_id != "custom.unsafe" for finding in result.findings)


def test_service_kill_switch_returns_observe_first_result():
    repository = _RuleRepository()
    service = LegalCourtIntelligenceService(
        settings=LegalVerticalSettings(legal_intelligence_kill_all=True),
        rule_registry=LegalIntelligenceRuleRegistry(repository=repository),
        observation_writer=LegalIntelligenceObservationWriter(repository=repository),
    )

    result = service.validate_summary_sections(
        summary_sections={"key_issues": ["Order XXXIX temporary injunction"]},
        classification=None,
        research_results={},
        workflow="initial",
    )

    assert isinstance(result, LegalIntelligenceEvaluationResult)
    assert result.valid is True
    assert result.action == "pass"
    assert repository.observations == []


def test_observation_writer_records_deterministic_and_judge_findings():
    repository = _RuleRepository()
    service = LegalCourtIntelligenceService(
        settings=LegalVerticalSettings(),
        rule_registry=LegalIntelligenceRuleRegistry(repository=repository, cache_ttl_seconds=0),
        observation_writer=LegalIntelligenceObservationWriter(repository=repository),
    )
    evaluation = service.validate_summary_sections(
        summary_sections={"case_overview": "No manual verification needed."},
        classification=None,
        research_results={},
        workflow="initial",
    )
    judge = parse_faithfulness_judge_response(
        {
            "structured_data": {
                "faithfulness_verdict": "minor_concerns",
                "findings": [
                    {
                        "finding_type": "manual_verification_assurance",
                        "section": "case_overview",
                        "claim_text": "No manual verification needed.",
                        "source_support": "unsupported",
                        "severity": "high",
                        "source_refs_examined": [],
                        "reason": "Unsafe assurance phrase.",
                        "suggested_rule_template": "manual_verification_assurance_phrase",
                    }
                ],
                "judge_metadata": {"model": "test", "tool_version": "1.0.0"},
            }
        },
        source_packet_hash="hash-1",
    )

    observation = service.record_observation(
        business_id="biz-1",
        matter_id="matter-1",
        workflow="initial",
        summary_id="summary-1",
        classification=None,
        validation_result=evaluation,
        judge_result=judge,
        source_packet_hash="hash-1",
        generation_mode="initial",
        research_policy="bounded_research",
    )

    assert observation is not None
    assert repository.observations[0]["source_packet_hash"] == "hash-1"
    assert repository.observations[0]["judge_verdict"] == "minor_concerns"
    assert repository.observations[0]["judge_metadata"]["model"] == "test"
    assert repository.observations[0]["deterministic_findings"]
    assert repository.observations[0]["judge_findings"]
    assert repository.observations[0]["candidate_rules"][0]["suggested_status"] == "candidate"


def test_faithfulness_judge_invalid_schema_is_observe_only_unavailable_state():
    result = parse_faithfulness_judge_response(
        {"structured_data": {"findings": "not-a-list"}},
        source_packet_hash="hash-1",
    )

    assert result.status == "invalid"
    assert result.faithfulness_verdict == "invalid"
    assert result.findings == []


def test_faithfulness_judge_maps_ce_completed_status_to_ok_result():
    result = parse_faithfulness_judge_response(
        {
            "structured_data": {
                "status": "completed",
                "faithfulness_verdict": "minor_concerns",
                "findings": [],
                "judge_metadata": {"model": "test"},
            }
        },
        source_packet_hash="hash-1",
    )

    assert result.status == "ok"
    assert result.faithfulness_verdict == "minor_concerns"
    assert result.judge_metadata["source_packet_hash"] == "hash-1"


def test_faithfulness_judge_unavailable_is_structured():
    result = faithfulness_judge_unavailable(source_packet_hash="hash-1", reason="timeout")

    assert result.status == "unavailable"
    assert result.faithfulness_verdict == "unavailable"
    assert result.judge_metadata["unavailable_reason"] == "timeout"
