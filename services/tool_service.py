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

logger = StructuredLogger.get_logger("business-service")

# Tool definitions by layer
UNIVERSAL_TOOLS = [
    ToolInfo(name="get_business_info", description="Get business location, hours, contact, and amenities",
             layer="universal", enabled=True, ),
    ToolInfo(name="search_faqs", description="Search frequently asked questions", layer="universal", enabled=True, ),
    ToolInfo(name="get_policies", description="Get business policies (refund, delivery, etc.)", layer="universal",
             enabled=True, ),
    ToolInfo(name="get_promotions", description="Get current offers and discounts", layer="universal",
             enabled=True, ), ]

DOMAIN_TOOLS = {"food_beverage": [
    ToolInfo(name="search_menu", description="Search menu items by category, price, dietary requirements",
             layer="domain", enabled=True, ), ], "retail": [
    ToolInfo(name="search_products", description="Search products by category, price, availability", layer="domain",
             enabled=True, ), ], "healthcare": [
    ToolInfo(name="search_services", description="Search medical services and treatments", layer="domain",
             enabled=True, ), ], }

SUBDOMAIN_TOOLS = {"food_beverage/cafe": [
    ToolInfo(name="wifi_info", description="Get WiFi network name and password", layer="subdomain", enabled=True, ),
    ToolInfo(name="loyalty_points", description="Get loyalty program details", layer="subdomain", enabled=True, ), ],
    "food_beverage/restaurant": [
        ToolInfo(name="reservations", description="Check reservation availability", layer="subdomain",
                 enabled=True, ), ], "healthcare/clinic": [
        ToolInfo(name="appointment_booking", description="Check appointment availability", layer="subdomain",
                 enabled=True, ), ], }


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
        self._business_repo = business_repo

    def get_tools(self, business_id: str) -> Optional[ToolsResponse]:
        """
        Get tool configuration for a business.
        
        Args:
            business_id: Business identifier
            
        Returns:
            Tool configuration if business found, None otherwise
        """
        business = self._business_repo.get_by_id(business_id)

        if not business:
            return None

        # Calculate available tools
        available_tools = self._calculate_available_tools(business)

        # Apply custom tools and disabled tools
        custom_tools = business.tool_config.custom_tools
        disabled_tools = business.tool_config.disabled_tools

        # Add custom tools
        for tool_name in custom_tools:
            if not any(t.name == tool_name for t in available_tools):
                available_tools.append(
                    ToolInfo(name=tool_name, description=f"Custom tool: {tool_name}", layer="custom", enabled=True, ))

        # Mark disabled tools
        for tool in available_tools:
            if tool.name in disabled_tools:
                tool.enabled = False

        # Count enabled tools
        total_enabled = sum(1 for t in available_tools if t.enabled)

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
        business = self._business_repo.get_by_id(business_id)

        if not business:
            return None

        # Get current config
        custom_tools = list(business.tool_config.custom_tools)
        disabled_tools = list(business.tool_config.disabled_tools)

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
        tools = []

        # Add universal tools
        tools.extend([ToolInfo(**t.model_dump()) for t in UNIVERSAL_TOOLS])

        # Add domain tools
        domain_tools = DOMAIN_TOOLS.get(business.domain, [])
        tools.extend([ToolInfo(**t.model_dump()) for t in domain_tools])

        # Add subdomain tools
        subdomain_key = f"{business.domain}/{business.subdomain}"
        subdomain_tools = SUBDOMAIN_TOOLS.get(subdomain_key, [])
        tools.extend([ToolInfo(**t.model_dump()) for t in subdomain_tools])

        return tools

    def _is_standard_tool(self, tool_name: str, business: Business) -> bool:
        """Check if a tool is a standard tool for this business."""
        available = self._calculate_available_tools(business)
        return any(t.name == tool_name for t in available)
