"""Stable identifiers for the Legal matter AI summary workflow.

Keep these names in one file because they cross boundaries: queue messages,
worker dispatch, CE tool selection, and persisted model metadata all need the
same values.
"""

# Bump this only when the SQS worker message shape changes.
MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION = "1.0.0"

# Worker action used to reject messages meant for another Legal workflow.
MATTER_AI_SUMMARY_ACTION = "generate_legal_matter_ai_summary"
MATTER_AI_SUMMARY_ENRICHMENT_ACTION = "enrich_legal_matter_ai_summary"

# MCP/CE tool slug used by the structured-extraction request.
MATTER_AI_SUMMARY_TOOL = "legal_case_summary_generation"
MATTER_AI_SUMMARY_ENRICHMENT_TOOL = "legal_case_summary_enrichment"
