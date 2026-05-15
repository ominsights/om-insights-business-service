"""
Tool Catalog Service
====================

Service for reading tool catalog from MongoDB.

This is a READ-ONLY service - tools are managed by MCP Server.
Business Service only reads the catalog to display to users.

Design Decision:
- Tools are stored in MongoDB by MCP Server
- Business Service reads from same collection
- No caching here (MCP Server handles caching)
- Tier-based filtering for user access
"""

from typing import Optional, Dict, Any, List

from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")


class ToolCatalogService:
	"""
	Service for reading tool catalog.
	
	Reads from MongoDB `tools` collection (owned by MCP Server).
	Provides tier-based filtering for user access.
	"""
	
	def __init__(self, mongodb_client):
		"""
		Initialize tool catalog service.
		
		Args:
			mongodb_client: MongoDB database handle (pymongo Database)
		"""
		self._db=mongodb_client
		self._tools=self._db["tools"]
	
	def get_catalog(self, user_tier: str = "free", user_vertical: str = "all", category: Optional[str] = None,
					include_disabled: bool = False, ) -> Dict[str, Any]:
		"""
		Get tool catalog for a user.
		
		Args:
			user_tier: User's subscription tier (free, pro, enterprise)
			user_vertical: User's vertical (legal, ca, all)
			category: Filter by category
			include_disabled: Include disabled tools
		
		Returns:
			Dict with tools list and counts
		"""
		# Build query
		query={"created_by": "system"}
		
		if not include_disabled:
			query["enabled"]=True
		
		if category:
			query["category"]=category
		
		# Vertical filter: show tools for user's vertical OR "all"
		query["$or"]=[{"vertical": user_vertical}, {"vertical": "all"}]
		
		# Get tools (pymongo — synchronous cursor)
		cursor=self._tools.find(query).sort("display_order", 1)
		
		tools=[]
		available_count=0
		locked_count=0
		
		for tool in cursor:
			tool_tier=tool.get("tier", "free")
			is_available=self._is_tier_available(tool_tier, user_tier)
			
			tools.append({"tool_id": tool["_id"], "name": tool.get("name", ""), "slug": tool.get("slug", ""),
						  "description": tool.get("description", ""),
						  "short_description": tool.get("short_description", ""), "category": tool.get("category", ""),
						  "tier": tool_tier, "icon": tool.get("icon", "tool"),
						  "is_featured": tool.get("is_featured", False), "available": is_available,
						  "enabled": tool.get("enabled", True), "tags": tool.get("tags", []),
						  "source": "custom" if tool.get("created_by")!="system" else "system",
						  "contract_role": tool.get("contract_role", "producer"),
						  "selection_visibility": tool.get("selection_visibility", "auto_selectable"),
						  "side_effect": tool.get("side_effect"),
						  "implementation_type": tool.get("implementation_type", tool.get("implementation", {}).get("type")),
						  })
			
			if is_available:
				available_count+=1
			else:
				locked_count+=1
		
		return {"tools": tools, "user_tier": user_tier, "total_available": available_count,
				"total_locked": locked_count}

	def get_business_catalog(
		self,
		*,
		business_id: str,
		user_tier: str = "free",
		business_domain: str = "all",
		category: Optional[str] = None,
	) -> Dict[str, Any]:
		"""Return system tools plus this business's custom tools."""
		query={"enabled": True}
		if category:
			query["category"]=category
		query["$or"]=[
			{"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
			{"business_id": business_id, "created_by": {"$ne": "system"}},
		]
		cursor=self._tools.find(query).sort("display_order", 1)
		tools=[]
		available_count=0
		locked_count=0
		for tool in cursor:
			formatted=self._format_catalog_tool(tool, user_tier)
			tools.append(formatted)
			if formatted["available"]:
				available_count+=1
			else:
				locked_count+=1
		return {
			"tools": tools,
			"business_tier": user_tier,
			"business_domain": business_domain,
			"total_available": available_count,
			"total_locked": locked_count,
		}
	
	def get_tool(self, tool_slug: str, user_tier: str = "free", ) -> Optional[Dict[str, Any]]:
		"""
		Get a single tool by slug.
		
		Args:
			tool_slug: Tool slug
			user_tier: User's subscription tier
		
		Returns:
			Tool dict with availability, or None if not found
		"""
		tool=self._tools.find_one({"slug": tool_slug, "enabled": True, "created_by": "system"})
		
		if not tool:
			return None
		
		tool_tier=tool.get("tier", "free")
		is_available=self._is_tier_available(tool_tier, user_tier)
		
		return {"tool_id": tool["_id"], "name": tool.get("name", ""), "slug": tool.get("slug", ""),
				"description": tool.get("description", ""), "short_description": tool.get("short_description", ""),
				"category": tool.get("category", ""), "tier": tool_tier, "icon": tool.get("icon", "tool"),
				"is_featured": tool.get("is_featured", False), "available": is_available,
				"enabled": tool.get("enabled", True), "tags": tool.get("tags", []),
				"source": "custom" if tool.get("created_by")!="system" else "system",
				"contract_role": tool.get("contract_role", "producer"),
				"selection_visibility": tool.get("selection_visibility", "auto_selectable"),
				"input_schema": tool.get("input_schema", {}), "output_schema": tool.get("output_schema", {}),
				"input_contract": tool.get("input_contract", {}), "requires": tool.get("requires", []),
				"provides": tool.get("provides", []), "output_artifacts": tool.get("output_artifacts", {}),
				"timeout_class": tool.get("timeout_class", "standard"), "side_effect": tool.get("side_effect", "read"),
				"implementation_type": tool.get("implementation_type", tool.get("implementation", {}).get("type", "native")),
				"analytics": {"total_executions": tool.get("analytics", {}).get("total_executions", 0),
							  "success_rate": tool.get("analytics", {}).get("success_rate", 0),
							  "avg_latency_ms": tool.get("analytics", {}).get("avg_latency_ms", 0), }}

	def get_business_tool(
		self,
		*,
		tool_slug: str,
		business_id: str,
		user_tier: str = "free",
		business_domain: str = "all",
	) -> Optional[Dict[str, Any]]:
		"""Return one visible system or business-owned custom tool."""
		tool=self._tools.find_one({"slug": tool_slug, "enabled": True,
			"$or": [
				{"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
				{"business_id": business_id, "created_by": {"$ne": "system"}},
			], })
		if not tool:
			return None
		return self._format_tool_details(tool, user_tier)
	
	def get_categories(self) -> List[str]:
		"""Get distinct tool categories."""
		return self._tools.distinct("category", {"enabled": True})
	
	def _is_tier_available(self, tool_tier: str, user_tier: str) -> bool:
		"""
		Check if a tool tier is available for a user tier.
		
		Tier hierarchy:
		- free: Can use free tools
		- pro: Can use free + pro tools
		- enterprise: Can use all tools
		"""
		tier_hierarchy={"free": ["free"], "pro": ["free", "pro"], "enterprise": ["free", "pro", "enterprise"]}
		
		allowed_tiers=tier_hierarchy.get(user_tier, ["free"])
		return tool_tier in allowed_tiers

	def _format_catalog_tool(self, tool: dict, user_tier: str) -> Dict[str, Any]:
		is_custom=tool.get("created_by")!="system"
		tool_tier=tool.get("tier", "free")
		is_available=is_custom or self._is_tier_available(tool_tier, user_tier)
		return {"tool_id": tool.get("_id", ""), "name": tool.get("name", ""), "slug": tool.get("slug", ""),
				"description": tool.get("description", ""), "short_description": tool.get("short_description", ""),
				"category": tool.get("category", ""), "tier": tool_tier,
				"icon": tool.get("icon", "tool"), "is_featured": tool.get("is_featured", False),
				"available": is_available, "enabled": tool.get("enabled", True), "tags": tool.get("tags", []),
				"source": "custom" if is_custom else "system",
				"requires_document": self._requires_document(tool),
				"contract_role": tool.get("contract_role", "producer"),
				"selection_visibility": tool.get("selection_visibility", "auto_selectable"),
				"side_effect": tool.get("side_effect"),
				"implementation_type": tool.get("implementation_type", tool.get("implementation", {}).get("type")), }

	def _format_tool_details(self, tool: dict, user_tier: str) -> Dict[str, Any]:
		payload=self._format_catalog_tool(tool, user_tier)
		payload.update({
			"input_schema": tool.get("input_schema", {}),
			"output_schema": tool.get("output_schema", {}),
			"use_document_context": tool.get("use_document_context", self._requires_document(tool)),
			"input_contract": tool.get("input_contract", {}),
			"requires": tool.get("requires", []),
			"provides": tool.get("provides", []),
			"output_artifacts": tool.get("output_artifacts", {}),
			"timeout_class": tool.get("timeout_class", "standard"),
			"side_effect": tool.get("side_effect", "read"),
			"implementation_type": tool.get("implementation_type", tool.get("implementation", {}).get("type", "native")),
			"analytics": {"total_executions": tool.get("analytics", {}).get("total_executions", 0),
						  "success_rate": tool.get("analytics", {}).get("success_rate", 0),
						  "avg_latency_ms": tool.get("analytics", {}).get("avg_latency_ms", 0), },
		})
		return payload

	def _requires_document(self, tool: dict) -> bool:
		if "requires_document" in tool:
			return bool(tool.get("requires_document"))
		requires=tool.get("requires") or []
		provides=tool.get("provides") or []
		if bool(tool.get("use_document_context")) or "evidence_chunks" in requires:
			return True
		if "evidence_chunks" in provides:
			return True
		accepted_context=((tool.get("input_contract") or {}).get("accepted_context") or {})
		evidence_contract=accepted_context.get("evidence_chunks") if isinstance(accepted_context, dict) else None
		if isinstance(evidence_contract, dict):
			mode=str(evidence_contract.get("mode") or evidence_contract.get("requirement") or "").lower()
			return mode in {"required", "always_required"}
		return False
