"""Tool configuration API models.

These models describe the business-owned tool enablement surface, not MCP tool
execution. Runtime tool schemas remain owned by MCP.
"""

from typing import List

from pydantic import BaseModel, ConfigDict, Field


class ToolConfigRequest(BaseModel):
    """
    Request to update tool configuration.

    Tools are organized in layers:
    - Universal: Available to all businesses
    - Domain: Based on business domain (legal, ca, consulting)
    - Subdomain: Based on subdomain (litigation, corporate, audit, etc.)
    - Custom: Business-specific additions
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"enable_tools": ["custom_client_intake_checker"], "disable_tools": ["legacy_lookup"]}
        }
    )

    enable_tools: List[str] = Field(
        default_factory=list,
        description="Tools to enable. Non-standard tools require custom-tool authoring to be enabled.",
    )
    disable_tools: List[str] = Field(default_factory=list, description="Tools to disable (adds to disabled_tools)")


class ToolInfo(BaseModel):
    """Information about a single tool."""

    name: str = Field(..., description="Tool identifier")
    description: str = Field(..., description="What the tool does")
    layer: str = Field(..., description="Tool layer: universal, domain, subdomain, or custom")
    enabled: bool = Field(..., description="Whether tool is currently enabled")


class ToolsResponse(BaseModel):
    """Response containing tool configuration."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "business_id": "sharma_advisory_hyd_001",
                "domain": "consulting",
                "subdomain": "management",
                "available_tools": [
                    {
                        "name": "get_business_info",
                        "description": "Get business location, hours, contact",
                        "layer": "universal",
                        "enabled": True,
                    },
                    {
                        "name": "document_search",
                        "description": "Search uploaded documents",
                        "layer": "domain",
                        "enabled": True,
                    },
                    {
                        "name": "draft_generator",
                        "description": "Generate professional document drafts",
                        "layer": "subdomain",
                        "enabled": True,
                    },
                ],
                "custom_tools": [],
                "disabled_tools": [],
                "total_enabled": 3,
            }
        }
    )

    business_id: str
    domain: str
    subdomain: str

    available_tools: List[ToolInfo]
    custom_tools: List[str]
    disabled_tools: List[str]

    total_enabled: int
