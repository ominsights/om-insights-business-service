"""Legal vertical query assembly for CE extraction.

This module builds the `query` field that BS passes to CE. The query contains
matter-specific context and the expected output schema. Extraction RULES and
INSTRUCTIONS live in the MCP tool definition's system_prompt (seed_tools.py),
NOT here. This avoids duplication and ensures a single source of truth for
extraction behavior.

CE is vertical-agnostic — it receives this query and routes it through the
tool pipeline. MCP's template executor fills the tool's prompt_template with
resolved document chunks and this query text.
"""

from __future__ import annotations

import json
from typing import Any


def build_legal_order_extraction_query(
    *,
    matter_context: dict[str, Any],
    order_metadata: list[dict[str, Any]],
    document_ids: list[str],
) -> str:
    """Build the extraction query that CE passes to the template tool.

    This provides matter-specific context and the output schema.
    The extraction rules (what to extract, what to ignore, how to handle
    conditionals, etc.) live in the tool's system_prompt in MongoDB.

    Args:
        matter_context: Slim matter context (matter fields, timeline, obligations, notes).
        order_metadata: Metadata about the order documents being analyzed.
        document_ids: Document IDs that should be searched.

    Returns:
        Query string to pass as the `query` field to CE.
    """
    context_json = json.dumps(
        _slim_context(matter_context, order_metadata, document_ids),
        default=str,
        ensure_ascii=False,
    )
    return f"""Extract obligation candidates from the court order documents scoped to these document_ids: {json.dumps(document_ids)}.

If no document content is available from the search results, return status "failed" with reason "No document content available for extraction."

Return JSON only:
{{
  "status": "completed" | "partial",
  "degradation_level": "none" | "partial",
  "degraded_reason": null | "string",
  "pages_analyzed": 0,
  "pages_total": null,
  "pages_unreadable": [],
  "language_confidence": null,
  "coverage_estimate": null,
  "candidates": [
    {{
      "description": "complete court direction text",
      "responsible_party": "Petitioner | Respondent | Both parties | text from order | null",
      "due_date": "YYYY-MM-DD or null",
      "priority": "normal | high",
      "source_document_ids": ["document id"],
      "source_refs": ["page/paragraph reference"],
      "confidence": 0.0,
      "reasoning_summary": "one sentence why this is a direction",
      "condition": "condition text or null",
      "proof_required": "short proof suggestion or null"
    }}
  ]
}}

Matter context:
{context_json}"""


def build_legal_readiness_augmentation_query(
    *,
    matter_context: dict[str, Any],
    document_ids: list[str],
) -> str:
    """Build the query payload for sourced readiness augmentation.

    Business Service owns the bounded matter context and packet structure.
    MCP owns the tool prompt and output schema. CE stays an opaque orchestrator.
    """
    context_json = json.dumps(
        matter_context,
        default=str,
        ensure_ascii=False,
    )
    return f"""Generate Readiness Augmentation V1 sections for this legal matter using only the bounded matter context and the scoped document_ids: {json.dumps(document_ids)}.

Return JSON only:
{{
  "status": "completed" | "partial" | "failed",
  "degradation_level": "none" | "partial" | "full",
  "degraded_reason": null | "string",
  "degraded_sections": [],
  "coverage_estimate": null,
  "sections": [
    {{
      "section_key": "last_order_summary" | "next_hearing_preparation" | "missing_untrusted_inputs",
      "title": "short title",
      "content": "source-cited, conservative text",
      "items": [
        {{
          "label": "short label",
          "value": "short value",
          "source_refs": ["document/page/paragraph or matter/timeline/obligation ref"],
          "trust_state": "ai_extracted_needs_review" | "cannot_determine"
        }}
      ],
      "source_document_ids": ["document id"],
      "source_refs": ["document/page/paragraph or matter/timeline/obligation ref"],
      "trust_state": "ai_extracted_needs_review" | "cannot_determine",
      "confidence": "high" | "medium" | "low" | "cannot_determine",
      "assumptions": [],
      "cannot_determine": [],
      "warnings": []
    }}
  ]
}}

Matter readiness context:
{context_json}"""


def _slim_context(
    matter_context: dict[str, Any],
    order_metadata: list[dict[str, Any]],
    document_ids: list[str],
) -> dict[str, Any]:
    """Return only the fields needed for extraction — avoid prompt bloat."""
    matter = matter_context.get("matter") or {}
    timeline = matter_context.get("timeline_events") or []
    existing = matter_context.get("existing_obligations") or []
    notes = matter_context.get("hearing_notes") or []

    recent_timeline = timeline[-5:] if len(timeline) > 5 else timeline
    slim_timeline = [
        {
            "date": e.get("event_date"),
            "title": e.get("title"),
            "has_order": bool(e.get("linked_document_id") or e.get("source_order_id")),
            "importance": e.get("importance"),
            "context_reasons": e.get("context_reasons") or [],
            "has_lawyer_note": bool(e.get("hearing_note")),
            "linked_document_ids": e.get("linked_document_ids") or [],
        }
        for e in recent_timeline
    ]

    existing_summary = [
        {"description": o.get("description", "")[:120], "due_date": o.get("due_date"), "status": o.get("review_status")}
        for o in existing[-15:]
    ]

    slim_notes = [
        {
            "date": n.get("event_date"),
            "title": n.get("title"),
            "note": (n.get("hearing_note") or n.get("description") or "")[:300],
            "directions": n.get("note_directions") or [],
            "document_ids": n.get("note_document_ids") or n.get("linked_document_ids") or [],
        }
        for n in notes[-3:]
    ]

    return {
        "matter": {
            "title": matter.get("title"),
            "court_name": matter.get("court_name"),
            "case_type": matter.get("case_type"),
            "client_role": matter.get("client_role"),
            "client_name": matter.get("client_name"),
            "opponent_name": matter.get("opponent_name"),
            "next_date": matter.get("next_date"),
            "limitation_date": matter.get("limitation_date"),
        },
        "recent_timeline": slim_timeline,
        "existing_obligations_summary": existing_summary,
        "hearing_notes": slim_notes,
        "order_metadata": order_metadata,
        "document_ids": document_ids,
    }
