"""
Custom Tool Service.

Business logic for user-created AI tools.

Custom tools use the EXACT same schema as system tools — the only
differences:
  • `created_by` = user_id  (system tools have "system")
  • `business_id` = scoping field for visibility

Custom tools start with `enabled: False` — user must explicitly
enable them from the AI Tools panel before they appear in Ask AI.

Architecture:
  Route → Service (this) → CustomToolRepository → MongoDB (mcp-server.tools)
"""

import re
from datetime import datetime, timezone
from typing import Optional

from config.settings import Settings
from exceptions import CustomToolLimitExceededException, CustomToolNameConflictException
from repositories.custom_tool_repository import CustomToolRepository
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")

# Default icon mapping by category
CATEGORY_ICONS={"search": "search", "analysis": "bar-chart", "generation": "edit", "lookup": "book-open",
	"info": "info", }


class CustomToolService:
	"""Business logic for custom tool CRUD."""
	
	def __init__(self, repo: CustomToolRepository, settings: Settings,
				 mcp_server_url: str = "http://localhost:8001"):
		self._repo=repo
		self._settings=settings
		self._mcp_server_url=mcp_server_url
	
	# ── Helpers ────────────────────────────────────────────────────────
	
	@staticmethod
	def _slugify(name: str) -> str:
		"""Convert a tool name to a URL-safe slug."""
		slug=name.lower().strip()
		slug=re.sub(r"[^a-z0-9\s_-]", "", slug)
		slug=re.sub(r"[\s_-]+", "_", slug)
		return slug[:60]
	
	@staticmethod
	def _assemble_prompt_template(user_instruction: str, system_prompt: str = "",
								  use_document_context: bool = True) -> str:
		"""Assemble full prompt template from user's plain-language instruction."""
		parts=[]
		if system_prompt:
			parts.append(system_prompt)
		parts.append(user_instruction)
		if use_document_context:
			parts.append(
				"\nUser query: {query}\n\n"
				"Query-ranked excerpts, if available:\n{evidence_chunks:}\n\n"
				"Document content, if available:\n{document_text:}"
			)
		else:
			parts.append("\nUser query: {query}")
		return "\n\n".join(parts)

	@staticmethod
	def _artifact_context_fields(use_document_context: bool) -> dict:
		"""Return MCP artifact-contract fields for document-aware custom tools."""
		if not use_document_context:
			return {"requires": [], "input_contract": {}, "timeout_class": "standard", "side_effect": "read"}
		return {
			"requires": ["evidence_chunks"],
			"input_contract": {
				"accepted_context": {
					"evidence_chunks": {
						"target_arg": "evidence_chunks",
						"max_tokens": 4000,
						"max_items": 8,
						"prefer": "top_ranked",
						"required": False,
					}
				}
			},
			"timeout_class": "slow",
			"side_effect": "read",
		}
	
	@staticmethod
	def _build_tool_doc(business_id: str, user_id: str, vertical: str, slug: str, data: dict, ) -> dict:
		"""Build a full tool document matching the system tool schema."""
		now=datetime.now(timezone.utc)
		icon=data.get("icon") or CATEGORY_ICONS.get(data["category"], "tool")
		
		# Determine prompt_template: use provided one, or assemble from user_instruction
		prompt_template=data.get("prompt_template")
		use_document_context=bool(data.get("use_document_context", True))
		if not prompt_template and data.get("user_instruction"):
			prompt_template=CustomToolService._assemble_prompt_template(
				data["user_instruction"], data.get("system_prompt", ""), use_document_context)
		
		context_fields=CustomToolService._artifact_context_fields(use_document_context)
		tool_id=f"custom_{business_id}_{slug}"
		return {"_id": tool_id, "name": data["name"], "slug": tool_id,
			"description": data["description"], "short_description": data["short_description"], "version": "1.0.0",
			"vertical": vertical, "category": data["category"], "tier": "free", "tags": data.get("tags", [])[:10],
			"usage_examples": data.get("usage_examples", [])[:5], "selection_hint": data.get("selection_hint", ""),
			"similar_tools_note": data.get("similar_tools_note", ""),
			"output_format_hint": data.get("output_format_hint", "auto"),
			"success_criteria": data.get("success_criteria", ""),
			"user_instruction": data.get("user_instruction", ""), "use_document_context": use_document_context,
			"icon": icon, "display_order": 100, "is_featured": False,
			"input_schema": {"type": "object",
				"properties": {"query": {"type": "string", "description": "Your question or request", },
					"document_id": {"type": "string",
						"description": "Optional document ID to scope analysis to a specific document", }, },
				"required": ["query"], },
			**context_fields,
			"implementation": {"type": "template", "handler": None, "prompt_template": prompt_template,
				"model": data.get("model", "gpt-4.1-mini"),
				"max_tokens": max(500, min(data.get("max_tokens", 4000), 8000)),
				"temperature": max(0.0, min(data.get("temperature", 0.3), 1.0)),
				"system_prompt": data.get("system_prompt", ""), }, "enabled": False, "deprecated": False,
			"analytics": {"total_executions": 0, "executions_this_month": 0, "success_rate": 1.0, "avg_latency_ms": 0,
				"last_executed_at": None, }, "created_at": now, "updated_at": now, "created_by": user_id,
			"business_id": business_id, }
	
	@staticmethod
	def _doc_to_response(doc: dict) -> dict:
		"""Convert a MongoDB tool document to an API response dict."""
		impl=doc.get("implementation", {})
		return {"tool_id": doc.get("_id", ""), "name": doc.get("name", ""), "slug": doc.get("slug", ""),
			"description": doc.get("description", ""), "short_description": doc.get("short_description", ""),
			"version": doc.get("version", "1.0.0"), "vertical": doc.get("vertical", "all"),
			"category": doc.get("category", ""), "tier": doc.get("tier", "free"), "tags": doc.get("tags", []),
			"usage_examples": doc.get("usage_examples", []), "selection_hint": doc.get("selection_hint", ""),
			"similar_tools_note": doc.get("similar_tools_note", ""),
			"user_instruction": doc.get("user_instruction", ""),
			"use_document_context": doc.get("use_document_context", bool(doc.get("requires"))),
			"output_format_hint": doc.get("output_format_hint", "auto"),
			"success_criteria": doc.get("success_criteria", ""),
			"icon": doc.get("icon", "tool"), "display_order": doc.get("display_order", 100),
			"is_featured": doc.get("is_featured", False), "input_schema": doc.get("input_schema", {}),
			"implementation": {"type": impl.get("type", "template"), "prompt_template": impl.get("prompt_template", ""),
				"model": impl.get("model", "gpt-4.1-mini"), "max_tokens": impl.get("max_tokens", 4000),
				"temperature": impl.get("temperature", 0.3), "system_prompt": impl.get("system_prompt", ""), },
			"enabled": doc.get("enabled", False), "analytics": doc.get("analytics", {}),
			"created_at": doc.get("created_at"), "updated_at": doc.get("updated_at"),
			"created_by": doc.get("created_by", ""), "business_id": doc.get("business_id", ""),
			"source": "custom" if doc.get("created_by")!="system" else "system", }
	
	# ── Cache Invalidation ────────────────────────────────────────────
	
	def _invalidate_mcp_cache(self, business_id: str) -> None:
		"""Fire-and-forget cache invalidation to MCP Server."""
		try:
			import httpx
			httpx.post(
				f"{self._mcp_server_url}/internal/cache/invalidate-tools",
				params={"business_id": business_id},
				timeout=2.0
			)
		except Exception as e:
			logger.warning("MCP cache invalidation failed", business_id=business_id, error=str(e))
	
	# ── CRUD ───────────────────────────────────────────────────────────

	def get_tool_limit(self, business_plan: Optional[str]) -> Optional[int]:
		"""Return the configured custom-tool limit for a business plan."""
		return self._settings.custom_tool_limit_for_plan(business_plan)
	
	def create_tool(self, business_id: str, user_id: str, vertical: str, data: dict,
					business_plan: Optional[str] = None) -> dict:
		"""Create a custom tool. Returns the new tool dict."""
		# Enforce limit
		count=self._repo.count_by_business(business_id)
		max_tools=self.get_tool_limit(business_plan)
		if max_tools is not None and count >= max_tools:
			raise CustomToolLimitExceededException(business_id=business_id, max_tools=max_tools, )
		
		# Validate slug
		slug=self._slugify(data["name"])
		if not slug:
			raise CustomToolNameConflictException(business_id=business_id, tool_name=data["name"], )
		
		# Check uniqueness
		tool_id=f"custom_{business_id}_{slug}"
		if self._repo.exists(tool_id):
			raise CustomToolNameConflictException(business_id=business_id, tool_name=data["name"], )
		
		doc=self._build_tool_doc(business_id, user_id, vertical, slug, data)
		self._repo.insert(doc)
		
		logger.info("Custom tool created", business_id=business_id, user_id=user_id, tool_id=doc["_id"],
			tool_name=doc["name"], )
		
		self._invalidate_mcp_cache(business_id)
		
		return self._doc_to_response(doc)
	
	def list_tools(self, business_id: str) -> list[dict]:
		"""List all custom tools for a business."""
		docs=self._repo.find_by_business(business_id)
		return [self._doc_to_response(doc) for doc in docs]
	
	def get_tool(self, tool_id: str, business_id: str) -> Optional[dict]:
		"""Get a single custom tool with ownership check."""
		doc=self._repo.find_by_id_and_business(tool_id, business_id)
		return self._doc_to_response(doc) if doc else None
	
	def update_tool(self, tool_id: str, business_id: str, data: dict) -> Optional[dict]:
		"""Update a custom tool. Returns updated tool or None if not found."""
		existing=self._repo.find_custom_by_id_and_business(tool_id, business_id)
		if not existing:
			return None
		
		# Build update fields — only update what was provided
		update_fields: dict={"updated_at": datetime.now(timezone.utc)}
		
		for field in ["name", "description", "short_description", "category", "tags", "icon", "usage_examples",
					  "selection_hint", "similar_tools_note", "output_format_hint", "success_criteria",
					  "user_instruction", "use_document_context"]:
			if field in data and data[field] is not None:
				update_fields[field]=data[field]
		
		if "tags" in update_fields:
			update_fields["tags"]=update_fields["tags"][:10]
		if "usage_examples" in update_fields:
			update_fields["usage_examples"]=update_fields["usage_examples"][:5]
		
		# AI Configuration fields (dot-notation for nested update)
		use_document_context=bool(data.get("use_document_context", existing.get("use_document_context",
																				 bool(existing.get("requires")))))
		if "use_document_context" in data:
			update_fields.update(self._artifact_context_fields(use_document_context))

		if "prompt_template" in data and data["prompt_template"]:
			update_fields["implementation.prompt_template"]=data["prompt_template"]
		elif ("user_instruction" in data and data["user_instruction"]) or "use_document_context" in data or "system_prompt" in data:
			# Re-assemble prompt_template from updated user_instruction
			user_instruction=data.get("user_instruction") or existing.get("user_instruction", "")
			system_prompt=data.get("system_prompt") or existing.get("implementation", {}).get("system_prompt", "")
			update_fields["implementation.prompt_template"]=self._assemble_prompt_template(
				user_instruction, system_prompt, use_document_context)
		if "system_prompt" in data and data["system_prompt"] is not None:
			update_fields["implementation.system_prompt"]=data["system_prompt"]
		if "model" in data and data["model"]:
			update_fields["implementation.model"]=data["model"]
		if "temperature" in data and data["temperature"] is not None:
			update_fields["implementation.temperature"]=max(0.0, min(data["temperature"], 1.0))
		if "max_tokens" in data and data["max_tokens"] is not None:
			update_fields["implementation.max_tokens"]=max(500, min(data["max_tokens"], 8000))
		
		# Auto-update icon when category changes and no explicit icon provided
		if "category" in update_fields and "icon" not in update_fields:
			update_fields["icon"]=CATEGORY_ICONS.get(update_fields["category"], existing.get("icon", "tool"))
		
		self._repo.update_fields(tool_id, update_fields)
		
		self._invalidate_mcp_cache(business_id)
		
		return self.get_tool(tool_id, business_id)
	
	def delete_tool(self, tool_id: str, business_id: str) -> bool:
		"""Delete a custom tool. Returns True if deleted."""
		deleted=self._repo.delete_custom(tool_id, business_id)
		if deleted:
			logger.info("Custom tool deleted", business_id=business_id, tool_id=tool_id)
			self._invalidate_mcp_cache(business_id)
		return deleted
	
	def toggle_tool(self, tool_id: str, business_id: str) -> Optional[dict]:
		"""Toggle a custom tool's enabled state. Returns updated tool."""
		doc=self._repo.find_custom_by_id_and_business(tool_id, business_id)
		if not doc:
			return None
		
		new_enabled=not doc.get("enabled", False)
		self._repo.update_fields(tool_id, {"enabled": new_enabled, "updated_at": datetime.now(timezone.utc), })
		
		logger.info("Custom tool toggled", business_id=business_id, tool_id=tool_id, enabled=new_enabled, )
		
		self._invalidate_mcp_cache(business_id)
		
		updated=self._repo.find_by_id(tool_id)
		return self._doc_to_response(updated) if updated else None
