"""Legal readiness query assembly for CE structured extraction."""

from __future__ import annotations

import json
from typing import Any


def build_legal_readiness_augmentation_query(
    *,
    matter_context: dict[str, Any],
    document_ids: list[str],
) -> str:
    """Build the query payload for sourced readiness augmentation."""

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
