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
    slim_context = _slim_context(matter_context, order_metadata, document_ids)
    context_json = json.dumps(
        slim_context,
        default=str,
        ensure_ascii=False,
    )
    party_guidance = (
        slim_context.get("party_role_guidance")
        or "Client side is not set; mark relevance as unclear unless the order is explicit."
    )
    document_scope_json = json.dumps(document_ids)
    return f"""Extract obligation candidates from court order documents scoped to these document_ids:
{document_scope_json}.

If no document content is available from the search results, return status "failed" with reason:
"No document content available for extraction."

Party role guidance:
{party_guidance}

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
      "lawyer_action": "short task phrasing, max 80 chars, or null",
      "obligation_kind": "filing | payment | appearance | production | compliance | deposit | costs_payment | other",
      "responsible_party": "Petitioner | Respondent | Both parties | text from order | null",
      "relevance": "our_side | opponent_side | both | unclear",
      "due_date": "YYYY-MM-DD or null",
      "priority": "normal | high",
      "urgency_reason": "why timing makes this urgent, or null",
      "non_compliance_risk": "source-supported practical consequence, or null",
      "appears_repeated": false,
      "likely_already_addressed": false,
      "is_obligation": true,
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
    document_scope_json = json.dumps(document_ids)
    return f"""Generate Readiness Augmentation V1 sections for this legal matter using only the bounded matter context.
Use only the scoped document_ids: {document_scope_json}.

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
            "description": _clip(e.get("description") or e.get("hearing_note"), 200),
            "has_order": bool(e.get("linked_document_id") or e.get("source_order_id")),
            "importance": e.get("importance"),
            "context_reasons": e.get("context_reasons") or [],
            "has_lawyer_note": bool(e.get("hearing_note")),
            "linked_document_ids": e.get("linked_document_ids") or [],
        }
        for e in recent_timeline
    ]

    existing_summary = [
        {
            "description": _clip(o.get("description"), 120),
            "lawyer_action": _clip(o.get("lawyer_action"), 80),
            "due_date": o.get("due_date"),
            "status": o.get("review_status"),
            "relevance": o.get("relevance"),
        }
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
            "representation_context": matter.get("representation_context"),
            "petitioners": matter.get("petitioners") or [],
            "respondents": matter.get("respondents") or [],
            "next_date": matter.get("next_date"),
            "limitation_date": matter.get("limitation_date"),
        },
        "party_role_guidance": _party_role_guidance(matter),
        "recent_timeline": slim_timeline,
        "existing_obligations_summary": existing_summary,
        "hearing_notes": slim_notes,
        "order_metadata": [
            {
                **metadata,
                "sequence_position": index + 1,
                "sequence_total": len(order_metadata),
            }
            for index, metadata in enumerate(order_metadata)
        ],
        "document_ids": document_ids,
    }


def _clip(value: Any, limit: int) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return text[:limit]


def _party_role_guidance(matter: dict[str, Any]) -> str:
    representation = matter.get("representation_context") or {}
    if isinstance(representation, dict) and representation.get("represented_parties"):
        represented = []
        for item in representation.get("represented_parties") or []:
            if not isinstance(item, dict):
                continue
            prefix = "P" if item.get("side") == "petitioner" else "R"
            represented.append(f"{prefix}{item.get('ordinal')}: {item.get('name')}")
        if represented:
            side = representation.get("represented_side") or matter.get("client_role")
            mode = representation.get("selection_mode") or "selected"
            return (
                f"Represented parties are {', '.join(represented)} on the {side} side "
                f"({mode}). Mark directions to these exact parties as our_side. "
                "Directions to all parties are both. If an order says only a generic side "
                "such as respondent while only some parties on that side are represented, "
                "use unclear unless the exact represented party is identifiable."
            )
    role = str(matter.get("client_role") or "").strip()
    if not role:
        return "Client side is not set. Mark relevance as unclear unless the order clearly applies to all parties."
    aliases = {
        "petitioner": (
            "Petitioner, applicant, complainant, or appellant where the matter context indicates "
            "the client is that side"
        ),
        "respondent": "Respondent, defendant, or accused where the matter context indicates the client is that side",
        "appellant": "Appellant, petitioner, or applicant where the matter context indicates the client is that side",
        "applicant": "Applicant or petitioner where the matter context indicates the client is that side",
        "complainant": "Complainant or petitioner where the matter context indicates the client is that side",
        "defendant": "Defendant or respondent where the matter context indicates the client is that side",
        "accused": "Accused or respondent where the matter context indicates the client is that side",
    }
    our_side = aliases.get(role.lower(), role)
    return (
        f"Your client role is {role}. Directions to {our_side} are your side's obligations. "
        "Directions to the opposing side are opponent_side. Directions to all parties are both. "
        "If the party cannot be mapped from the order and context, use unclear."
    )
