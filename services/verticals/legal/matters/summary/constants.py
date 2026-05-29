"""Stable identifiers for the Legal matter AI summary workflow.

Keep these names in one file because they cross boundaries: queue messages,
worker dispatch, CE tool selection, and persisted model metadata all need the
same values.
"""

# Bump this only when the SQS worker message shape changes.
MATTER_AI_SUMMARY_MESSAGE_SCHEMA_VERSION = "1.0.0"

# Worker action used to reject messages meant for another Legal workflow.
MATTER_AI_SUMMARY_ACTION = "generate_legal_matter_ai_summary"

# MCP/CE tool slug used by the structured-extraction request.
MATTER_AI_SUMMARY_TOOL = "legal_case_intelligence_brief"

# Observe-only MCP/CE tool used after summary generation. It reviews the
# completed brief against the same packet and returns structured findings only.
LEGAL_INTELLIGENCE_FAITHFULNESS_JUDGE_TOOL = "legal_case_intelligence_faithfulness_judge"

# Existing MCP research artifact tools. The summary worker only allows these
# when the lawyer/product path explicitly requested legal research, so routine
# court refreshes do not spend provider or LLM budget behind the lawyer's back.
LEGAL_RESEARCH_QUERY_TOOL = "legal_research_query_builder"
LEGAL_AUTHORITY_SEARCH_TOOL = "legal_authority_search"
LEGAL_PRECEDENT_RESEARCH_TOOL = "precedent_research"
LEGAL_RESEARCH_TOOL_CHAIN = [
    LEGAL_RESEARCH_QUERY_TOOL,
    LEGAL_AUTHORITY_SEARCH_TOOL,
    LEGAL_PRECEDENT_RESEARCH_TOOL,
]
