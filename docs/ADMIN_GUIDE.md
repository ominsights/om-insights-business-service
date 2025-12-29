# Context Engine - Admin & Operations Guide

## Overview

This guide is for internal teams who onboard businesses, manage tool configurations, and handle support requests.

---

## Architecture Overview

### Tool Layer System

Tools are organized in 4 layers:

```
mcp_server/tools/
├── universal/           # Layer 1: ALL businesses
│   ├── business_info.py    → get_business_info
│   ├── faqs.py             → search_faqs
│   ├── policies.py         → get_policies
│   └── promotions.py       → get_promotions
│
├── domains/             # Layer 2: Domain-specific
│   └── food_beverage/
│       └── menu.py         → search_menu
│
├── subdomains/          # Layer 3: Subdomain-specific
│   └── food_beverage/
│       ├── cafe/
│       │   ├── wifi_info.py    → wifi_info
│       │   └── loyalty.py      → loyalty_points
│       └── restaurant/
│           └── reservations.py → reservations
│
└── custom/              # Layer 4: Business-specific
    └── README.md
```

### Tool Enablement Calculation

```
Enabled Tools = Universal + Domain + Subdomain + custom_tools - disabled_tools
```

Example for a cafe:
```
universal:           [get_business_info, search_faqs, get_policies, get_promotions]
+ food_beverage:     [search_menu]
+ food_beverage/cafe:[wifi_info, loyalty_points]
+ custom_tools:      []
- disabled_tools:    []
= Final:             7 tools
```

---

## Business Onboarding Process

### Step 1: Collect Business Information

```
Required:
- Business Name
- Business Type (domain + subdomain)
- Location (city, area, full address, coordinates)
- Contact (phone, email, website)

Optional:
- Operating hours
- Amenities list
- Payment methods accepted
- Custom tool requirements
- Tools to disable
```

### Step 2: Create Business ID

Format: `{business_name_short}_{city_short}_{sequence}`

Examples:
- `drunken_monkey_hyd_001`
- `starbucks_blr_002`
- `apollo_clinic_mum_001`

### Step 3: Register in Database

```python
from mcp_server.registry.business_registry import BusinessRegistry, create_mongodb_business

config = create_mongodb_business(
    business_id="brew_bites_mum_001",
    business_name="Brew & Bites Cafe",
    domain="food_beverage",
    subdomain="cafe",
    location={
        "city": "Mumbai",
        "area": "Andheri West",
        "address": "123 Link Road, Andheri West, Mumbai 400053",
        "coordinates": {"lat": 19.1234, "lng": 72.8234}
    },
    contact={
        "phone": "+91 22 1234 5678",
        "email": "hello@brewbites.in",
        "website": "https://brewbites.in"
    }
)

BusinessRegistry.register_business(config)
```

### Step 4: Upload Business Data

| Data Type | Collection | Document ID Pattern |
|-----------|------------|---------------------|
| Business Info | `business_data` | `{business_id}` |
| Menu | `business_data` | `{business_id}` (nested) |
| FAQs | `static_resources` | `{short_id}_faqs` |
| Policies | `static_resources` | `{short_id}_policies` |
| Promotions | `static_resources` | `{short_id}_promotions` |

### Step 5: Verify Setup

```bash
# List tools for the business
python3 -c "
import asyncio
from mcp import ClientSession
from mcp.client.sse import sse_client

async def test():
    async with sse_client('http://localhost:8000/sse') as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool('get_available_tools', {
                'business_id': 'brew_bites_mum_001'
            })
            print(result.content[0].text)

asyncio.run(test())
"
```

---

## Tool Layer Management

### Viewing All Tools

```bash
# Tree view
python scripts/list_tools.py

# JSON output
python scripts/list_tools.py --json

# Specific layer
python scripts/list_tools.py --layer food_beverage/cafe

# Summary
python scripts/list_tools.py --summary
```

Output:
```
📦 Tool Registry
==================================================

🌍 Universal (all businesses)
  └── get_business_info
  └── get_policies
  └── get_promotions
  └── search_faqs

🏢 Domains
  └── food_beverage/
      └── search_menu

🏪 Subdomains
  └── food_beverage/cafe/
      └── loyalty_points
      └── wifi_info
  └── food_beverage/restaurant/
      └── reservations

==================================================
Total: 8 tools
```

### Layer Configuration

**Local (development):** `mcp_server/config/tools_fallback.json`

```json
{
  "universal": ["get_business_info", "search_faqs", "get_policies", "get_promotions"],
  "food_beverage": ["search_menu"],
  "food_beverage/cafe": ["wifi_info", "loyalty_points"],
  "food_beverage/restaurant": ["reservations"]
}
```

**Production (SSM):**
```bash
# View layers
python scripts/setup_ssm_tools.py --list

# Update a layer
aws ssm put-parameter \
  --name "/context-engine/tools/food_beverage/cafe" \
  --value '["wifi_info", "loyalty_points", "new_tool"]' \
  --type String \
  --overwrite
```

### Business-Specific Overrides

```python
# Add custom tool for one business
BusinessRegistry.update_business("brew_bites_mum_001", {
    "custom_tools": ["special_brew_finder"]
})

# Disable a tool for one business
BusinessRegistry.update_business("brew_bites_mum_001", {
    "disabled_tools": ["loyalty_points"]
})
```

---

## Adding a New Tool

### 1. Create the Tool File

Location based on layer:
- Universal: `mcp_server/tools/universal/`
- Domain: `mcp_server/tools/domains/{domain}/`
- Subdomain: `mcp_server/tools/subdomains/{domain}/{subdomain}/`
- Custom: `mcp_server/tools/custom/`

```python
"""
My New Tool
===========

Layer: subdomain (food_beverage/cafe)
"""

from pydantic import BaseModel, Field
from mcp_server.tools.base import BaseTool, register_tool
from mcp_server.tools.registry import register_tool_metadata, ToolLayer


class MyToolInput(BaseModel):
    business_id: str = Field(description="Business identifier")
    param1: str = Field(description="Some parameter")


class MyToolOutput(BaseModel):
    result: str


@register_tool
class MyTool(BaseTool):
    name = "my_tool"
    description = "Does something useful"

    @property
    def input_model(self):
        return MyToolInput

    @property
    def output_model(self):
        return MyToolOutput

    async def execute(self, business_id: str, param1: str) -> MyToolOutput:
        # Tool logic here
        return MyToolOutput(result="done")


# Register metadata for layer tracking
register_tool_metadata(
    name="my_tool",
    description="Does something useful",
    layer=ToolLayer.SUBDOMAIN,
    layer_path="food_beverage/cafe",
    module_path="mcp_server.tools.subdomains.food_beverage.cafe.my_tool",
    domain="food_beverage",
    subdomain="cafe",
    tags=["cafe", "custom"]
)
```

### 2. Import in `__init__.py`

Add import to the appropriate `__init__.py`:

```python
from mcp_server.tools.subdomains.food_beverage.cafe import my_tool  # noqa: F401
```

### 3. Add to Layer Config

**Local:** Edit `mcp_server/config/tools_fallback.json`
```json
{
  "food_beverage/cafe": ["wifi_info", "loyalty_points", "my_tool"]
}
```

**Production:** Update SSM parameter

### 4. Restart Server

The tool is automatically registered with MCP - no changes needed to `mcp_wrappers.py`.

---

## Common Admin Tasks

### View Business Tools

```python
from mcp_server.registry.business_registry import BusinessRegistry
from mcp_server.registry.tool_registry import ToolRegistry
import asyncio

business = BusinessRegistry.get_business("drunken_monkey_hyd_001")
tools = asyncio.run(ToolRegistry.get_enabled_tools(
    business_id=business.business_id,
    domain=business.domain,
    subdomain=business.subdomain,
    custom_tools=business.custom_tools,
    disabled_tools=business.disabled_tools
))
print(f"Enabled tools: {tools}")
```

### Change Business Domain/Subdomain

```python
BusinessRegistry.update_business("business_id", {
    "domain": "retail",
    "subdomain": "fashion"
})
# Tools automatically recalculated on next request
```

### Deactivate a Business

```python
BusinessRegistry.delete_business("business_id")  # Soft delete
```

### Check Tool Access

```python
from mcp_server.middleware.access_control import check_tool_access
import asyncio

is_allowed, error = asyncio.run(check_tool_access("business_id", "search_menu"))
print(f"Allowed: {is_allowed}, Error: {error}")
```

---

## Troubleshooting

### Issue: "Business not found"

1. Check business_id spelling
2. Verify registration: `BusinessRegistry.get_business("id")`
3. Check `is_active` flag

### Issue: "Tool not enabled for this business"

1. Check business domain/subdomain
2. Verify tool is in correct layer config
3. Check `disabled_tools` list
4. Add to `custom_tools` if needed

### Issue: New tool not appearing

1. Verify `@register_tool` decorator
2. Check import in `__init__.py`
3. Verify tool added to layer config
4. Restart server

### Issue: Tools not updating after config change

1. SSM cache TTL is 5 minutes
2. Restart server for immediate effect
3. Or clear Redis cache

---

## Database Collections

### business_registry
```json
{
  "_id": "business_id",
  "business_name": "Name",
  "domain": "food_beverage",
  "subdomain": "cafe",
  "custom_tools": [],
  "disabled_tools": [],
  "data_sources": {...},
  "location": {...},
  "contact": {...},
  "is_active": true
}
```

### business_data
```json
{
  "_id": "business_id",
  "menu": [...],
  "operating_hours": {...},
  "amenities": [...]
}
```

### static_resources
```json
{
  "_id": "business_short_id_faqs",
  "items": [
    {"question": "...", "answer": "...", "category": "..."}
  ]
}
```

---

## Quick Commands

```bash
# Start server
python -m mcp_server.app --transport sse

# List all tools
python scripts/list_tools.py

# Test connection
python scripts/test_mcp_protocol.py

# Full flow test
python scripts/test_full_mcp_flow.py

# Setup SSM (production)
python scripts/setup_ssm_tools.py --profile prod

# View business
python -c "from mcp_server.registry.business_registry import BusinessRegistry; print(BusinessRegistry.get_business('id'))"
```

---

## File Structure Reference

```
mcp_server/
├── app.py                      # Entry point
├── server/
│   └── mcp_server.py           # Server factory
├── tools/
│   ├── base.py                 # BaseTool class
│   ├── registry.py             # Tool metadata
│   ├── mcp_wrappers.py         # Dynamic MCP registration
│   ├── universal/              # Layer 1
│   ├── domains/                # Layer 2
│   ├── subdomains/             # Layer 3
│   └── custom/                 # Layer 4
├── registry/
│   ├── business_registry.py    # Business config
│   └── tool_registry.py        # Tool enablement
├── middleware/
│   └── access_control.py       # Tool access validation
└── config/
    └── tools_fallback.json     # Local layer config
```

---

## Support Escalation

| Issue Type | First Response | Escalate To |
|------------|----------------|-------------|
| Business can't connect | Check business_id | Backend Team |
| Wrong data showing | Check MongoDB | Data Team |
| Tool not working | Check tool layer | Backend Team |
| Performance issues | Check logs/metrics | DevOps Team |
| New tool request | Create tool file | Backend Team |
