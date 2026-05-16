"""Deterministic compiler from Business Service custom-tool payloads to MCP tools."""

import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

CATEGORY_ICONS = {
    "search": "search",
    "analysis": "bar-chart",
    "generation": "edit",
    "lookup": "book-open",
    "info": "info",
}


class CustomToolCompiler:
    """Compile business-facing authoring fields into a runtime MCP tool document."""

    compiler_version = "custom_tool_compiler.v1"

    def slugify(self, name: str) -> str:
        slug = name.lower().strip()
        slug = re.sub(r"[^a-z0-9\s_-]", "", slug)
        slug = re.sub(r"[\s_-]+", "_", slug)
        return slug[:60]

    def compile_new(
        self,
        *,
        business_id: str,
        user_id: str,
        vertical: str,
        slug: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        tool_id = f"custom_{business_id}_{slug}"
        return self._compile(
            tool_id=tool_id,
            slug=tool_id,
            business_id=business_id,
            user_id=user_id,
            vertical=vertical,
            payload=payload,
            enabled=False,
            version="1.0.0",
            created_at=datetime.now(timezone.utc),
            analytics=None,
        )

    def compile_update(
        self,
        *,
        existing_doc: Dict[str, Any],
        payload: Dict[str, Any],
        vertical: Optional[str] = None,
    ) -> Dict[str, Any]:
        created_at = existing_doc.get("created_at") or datetime.now(timezone.utc)
        return self._compile(
            tool_id=existing_doc["_id"],
            slug=existing_doc.get("slug") or existing_doc["_id"],
            business_id=existing_doc["business_id"],
            user_id=existing_doc.get("created_by", ""),
            vertical=vertical or existing_doc.get("vertical", "all"),
            payload=payload,
            enabled=bool(existing_doc.get("enabled", False)),
            version=self._next_patch_version(existing_doc.get("version", "1.0.0")),
            created_at=created_at,
            analytics=existing_doc.get("analytics"),
        )

    def _compile(
        self,
        *,
        tool_id: str,
        slug: str,
        business_id: str,
        user_id: str,
        vertical: str,
        payload: Dict[str, Any],
        enabled: bool,
        version: str,
        created_at: Any,
        analytics: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        use_document_context = bool(payload.get("use_document_context", False))
        category = (payload.get("category") or "analysis").strip().lower()
        prompt_template = self._assemble_prompt_template(payload, use_document_context)
        context_fields = self._context_contract(use_document_context)
        icon = payload.get("icon") or CATEGORY_ICONS.get(category, "tool")

        return {
            "_id": tool_id,
            "name": payload["name"],
            "slug": slug,
            "description": payload["description"],
            "short_description": payload["short_description"],
            "version": version,
            "vertical": vertical or "all",
            "category": category,
            "tier": "free",
            "tags": [str(tag).strip().lower() for tag in payload.get("tags", []) if str(tag).strip()][:10],
            "usage_examples": [str(item).strip() for item in payload.get("usage_examples", []) if str(item).strip()][
                :5
            ],
            "selection_hint": payload.get("selection_hint", ""),
            "similar_tools_note": payload.get("similar_tools_note", ""),
            "output_format_hint": payload.get("output_format_hint", "auto"),
            "success_criteria": payload.get("success_criteria", ""),
            "contract_role": "consumer",
            "user_instruction": payload.get("user_instruction", ""),
            "use_document_context": use_document_context,
            "icon": icon,
            "display_order": 100,
            "is_featured": False,
            "input_schema": self._input_schema(use_document_context),
            "provides": [],
            "output_artifacts": {},
            **context_fields,
            "implementation_type": "template",
            "implementation": {
                "type": "template",
                "handler": None,
                "prompt_template": prompt_template,
                "model": payload.get("model", "gpt-4.1-mini"),
                "max_tokens": max(500, min(int(payload.get("max_tokens", 4000)), 8000)),
                "temperature": max(0.0, min(float(payload.get("temperature", 0.3)), 1.0)),
                "system_prompt": payload.get("system_prompt") or "",
            },
            "selection_visibility": "explicit_only",
            "enabled": enabled,
            "deprecated": False,
            "analytics": analytics
            or {
                "total_executions": 0,
                "executions_this_month": 0,
                "success_rate": 1.0,
                "avg_latency_ms": 0,
                "last_executed_at": None,
            },
            "created_at": created_at,
            "updated_at": now,
            "created_by": user_id,
            "business_id": business_id,
            "authoring": {
                "mode": "guided",
                "source": "custom_tool_wizard",
                "starter_id": None,
                "starter_version": None,
                "compiler_version": self.compiler_version,
                "execution_target": "tool",
                "bindings": [{"kind": "documents"}] if use_document_context else [],
                "config": {
                    "use_document_context": use_document_context,
                    "output_style": payload.get("output_format_hint", "auto"),
                    "business_instructions": payload.get("user_instruction", ""),
                },
                "compiled_at": now.isoformat(),
            },
        }

    @staticmethod
    def _next_patch_version(version: str) -> str:
        parts = str(version or "1.0.0").split(".")
        try:
            major = int(parts[0]) if len(parts) > 0 else 1
            minor = int(parts[1]) if len(parts) > 1 else 0
            patch = int(parts[2]) if len(parts) > 2 else 0
        except ValueError:
            return "1.0.1"
        return f"{major}.{minor}.{patch + 1}"

    def _assemble_prompt_template(self, payload: Dict[str, Any], use_document_context: bool) -> str:
        parts = []
        system_prompt = (payload.get("system_prompt") or "").strip()
        if system_prompt:
            parts.append(system_prompt)
        parts.append(str(payload.get("user_instruction") or "").strip())
        parts.append(f"Success criteria: {payload.get('success_criteria')}")
        if use_document_context:
            parts.append(
                "User query: {query}\n\n"
                "Query-ranked evidence from uploaded documents:\n{evidence_chunks:}\n\n"
                "Document content, if available:\n{document_text:}"
            )
        else:
            parts.append("User query: {query}")
        parts.append(
            "If evidence is missing or insufficient, say what is missing. "
            "Separate facts from assumptions and do not invent document-backed claims."
        )
        return "\n\n".join(part for part in parts if part)

    def _input_schema(self, use_document_context: bool) -> Dict[str, Any]:
        properties: Dict[str, Any] = {
            "query": {"type": "string", "description": "The user's question or request"},
        }
        if use_document_context:
            properties["document_id"] = {
                "type": "string",
                "description": "Optional document ID to scope analysis to a specific document",
            }
            properties["evidence_chunks"] = {
                "type": ["string", "array"],
                "description": "Query-ranked evidence supplied by Context Engine",
            }
            properties["document_text"] = {
                "type": "string",
                "description": "Resolved document text when available",
            }
        return {"type": "object", "properties": properties, "required": ["query"]}

    def _context_contract(self, use_document_context: bool) -> Dict[str, Any]:
        if not use_document_context:
            return {
                "requires": ["request_context"],
                "input_contract": {
                    "accepted_context": {
                        "request_context": {
                            "target_arg": "query",
                            "source": "request.query",
                            "required": True,
                        }
                    }
                },
                "timeout_class": "standard",
                "side_effect": "read",
            }
        return {
            "requires": ["evidence_chunks"],
            "input_contract": {
                "accepted_context": {
                    "evidence_chunks": {
                        "target_arg": "evidence_chunks",
                        "mode": "required",
                        "scope_required": True,
                        "accepted_scopes": ["document", "project"],
                        "max_tokens": 6000,
                        "max_items": 8,
                        "prefer": "query_ranked",
                        "required": True,
                    }
                }
            },
            "timeout_class": "slow",
            "side_effect": "read",
        }
