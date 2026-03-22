"""
Tool Service.

Handles tool configuration for businesses.
Uses shared_layer for logging.
"""

import sys

sys.path.insert(0, '..')

from typing import Optional, List

from models.business import Business
from models.requests import ToolConfigRequest, ToolsResponse, ToolInfo
from repositories.business_repository import BusinessRepository
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")

# Tool definitions by layer
# NOTE: These are FALLBACK tools when MongoDB tools collection is empty.
# In production, tools are loaded from MongoDB (Tools as Data pattern).
# See: scripts/seed_tools.py for the actual tool definitions.

UNIVERSAL_TOOLS=[
	ToolInfo(name="document_search", description="Search across all your uploaded documents", layer="universal",
			 enabled=True, ),
	ToolInfo(name="document_summary", description="Get a concise summary of any document", layer="universal",
			 enabled=True, ),
	ToolInfo(name="client_lookup", description="Find information about a specific client", layer="universal",
			 enabled=True, ), ]

# Domain-specific tools (Legal and CA verticals)
DOMAIN_TOOLS={"legal": [
	ToolInfo(name="precedent_finder", description="Find relevant case precedents and judgments", layer="domain",
			 enabled=True, ),
	ToolInfo(name="statute_lookup", description="Find relevant sections of law and statutes", layer="domain",
			 enabled=True, ),
	ToolInfo(name="contract_analyzer", description="Analyze contracts for key clauses and risks", layer="domain",
			 enabled=True, ),
	ToolInfo(name="draft_generator", description="Generate legal document drafts", layer="domain", enabled=True, ), ],
	"ca": [ToolInfo(name="gst_lookup", description="Find GST rules, rates, and compliance requirements", layer="domain",
					enabled=True, ),
		ToolInfo(name="income_tax_lookup", description="Find income tax provisions and deductions", layer="domain",
				 enabled=True, ),
		ToolInfo(name="compliance_tracker", description="Track compliance deadlines for filings", layer="domain",
				 enabled=True, ),
		ToolInfo(name="financial_analyzer", description="Analyze financial statements", layer="domain",
				 enabled=True, ), ], }

# Subdomain/specialty-specific tools
SUBDOMAIN_TOOLS={"legal/litigation": [
	ToolInfo(name="limitation_lookup", description="Find limitation periods for legal actions", layer="subdomain",
			 enabled=True, ),
	ToolInfo(name="case_timeline", description="Build chronological timeline from case documents", layer="subdomain",
			 enabled=True, ), ], "legal/corporate": [
	ToolInfo(name="compliance_checker", description="Check corporate compliance requirements", layer="subdomain",
			 enabled=True, ), ], "legal/tax_advisory": [], "ca/audit": [
	ToolInfo(name="audit_checklist", description="Generate comprehensive audit checklists", layer="subdomain",
			 enabled=True, ), ], "ca/tax": [], "ca/advisory": [], }

# Migration map: old subdomain IDs → new consolidated IDs
# Existing MongoDB documents may have these old values
SUBDOMAIN_MIGRATION={"legal": {
	"criminal": "litigation", "civil": "litigation", "family": "litigation",
	"property": "corporate", "ip": "corporate",
	"tax": "tax_advisory", },
	"ca": {"compliance": "audit", "gst": "tax", "accounting": "advisory", },
	"consulting": {"business": "management", "it": "technology", "hr": "technology", }, }


class ToolService:
	"""
	Service for tool configuration.
	
	Manages which tools are enabled for each business based on:
	1. Universal tools (all businesses)
	2. Domain tools (based on business domain)
	3. Subdomain tools (based on business subdomain)
	4. Custom tools (business-specific additions)
	5. Disabled tools (business-specific exclusions)
	"""
	
	def __init__(self, business_repo: BusinessRepository):
		"""Initialize with dependencies."""
		self._business_repo=business_repo
	
	def get_tools(self, business_id: str) -> Optional[ToolsResponse]:
		"""
		Get tool configuration for a business.
		
		Args:
			business_id: Business identifier
			
		Returns:
			Tool configuration if business found, None otherwise
		"""
		business=self._business_repo.get_by_id(business_id)
		
		if not business:
			return None
		
		# Calculate available tools
		available_tools=self._calculate_available_tools(business)
		
		# Apply custom tools and disabled tools
		custom_tools=business.tool_config.custom_tools
		disabled_tools=business.tool_config.disabled_tools
		
		# Add custom tools
		for tool_name in custom_tools:
			if not any(t.name==tool_name for t in available_tools):
				available_tools.append(
					ToolInfo(name=tool_name, description=f"Custom tool: {tool_name}", layer="custom", enabled=True, ))
		
		# Mark disabled tools
		for tool in available_tools:
			if tool.name in disabled_tools:
				tool.enabled=False
		
		# Count enabled tools
		total_enabled=sum(1 for t in available_tools if t.enabled)
		
		return ToolsResponse(business_id=business_id, domain=business.domain, subdomain=business.subdomain,
							 available_tools=available_tools, custom_tools=custom_tools, disabled_tools=disabled_tools,
							 total_enabled=total_enabled, )
	
	def update_tools(self, business_id: str, request: ToolConfigRequest, ) -> Optional[ToolsResponse]:
		"""
		Update tool configuration for a business.
		
		Args:
			business_id: Business to update
			request: Tool configuration changes
			
		Returns:
			Updated tool configuration if successful, None if business not found
		"""
		business=self._business_repo.get_by_id(business_id)
		
		if not business:
			return None
		
		# Get current config
		custom_tools=list(business.tool_config.custom_tools)
		disabled_tools=list(business.tool_config.disabled_tools)
		
		# Apply changes
		for tool_name in request.enable_tools:
			# Remove from disabled if present
			if tool_name in disabled_tools:
				disabled_tools.remove(tool_name)
			# Add to custom if not a standard tool
			if not self._is_standard_tool(tool_name, business):
				if tool_name not in custom_tools:
					custom_tools.append(tool_name)
		
		for tool_name in request.disable_tools:
			if tool_name not in disabled_tools:
				disabled_tools.append(tool_name)
		
		# Update in database
		self._business_repo.update(business_id, {"tool_config.custom_tools": custom_tools,
												 "tool_config.disabled_tools": disabled_tools, })
		
		logger.info("Updated tool config", business_id=business_id)
		
		# Return updated configuration
		return self.get_tools(business_id)
	
	def _calculate_available_tools(self, business: Business) -> List[ToolInfo]:
		"""Calculate available tools based on business domain/subdomain."""
		tools=[]
		
		# Add universal tools
		tools.extend([ToolInfo(**t.model_dump()) for t in UNIVERSAL_TOOLS])
		
		# Add domain tools
		domain_tools=DOMAIN_TOOLS.get(business.domain, [])
		tools.extend([ToolInfo(**t.model_dump()) for t in domain_tools])
		
		# Migrate old subdomain IDs to new consolidated IDs
		subdomain=business.subdomain
		migration=SUBDOMAIN_MIGRATION.get(business.domain, {})
		if subdomain in migration:
			subdomain=migration[subdomain]
		
		# "general" gets ALL subdomain tools for this domain
		if subdomain=="general":
			seen_names=set()
			for key, sub_tools in SUBDOMAIN_TOOLS.items():
				if key.startswith(f"{business.domain}/") and not key.endswith("/general"):
					for t in sub_tools:
						if t.name not in seen_names:
							tools.append(ToolInfo(**t.model_dump()))
							seen_names.add(t.name)
		else:
			subdomain_key=f"{business.domain}/{subdomain}"
			subdomain_tools=SUBDOMAIN_TOOLS.get(subdomain_key, [])
			tools.extend([ToolInfo(**t.model_dump()) for t in subdomain_tools])
		
		return tools
	
	def _is_standard_tool(self, tool_name: str, business: Business) -> bool:
		"""Check if a tool is a standard tool for this business."""
		available=self._calculate_available_tools(business)
		return any(t.name==tool_name for t in available)