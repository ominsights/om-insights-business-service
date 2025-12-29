# Context Engine MCP Server

Multi-tenant MCP server with layered tool enablement for business data integration.

## Overview

This MCP server provides AI assistants with tools to access business data (menus, FAQs, policies, etc.) for multiple businesses across different domains (food & beverage, retail, healthcare). Tools are automatically enabled based on business type using a 4-layer system.

**Key Features:**
- Multi-tenant: Single server serves 1000s of businesses
- Layered tools: Universal → Domain → Subdomain → Custom
- Zero-code onboarding: Add business via config, not code
- Access control: Tools filtered per business automatically
- Production-ready: SSM config, Redis caching, ECS-deployable

---

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Start server
python -m mcp_server.app --transport sse

# Test connection
python scripts/test_mcp_protocol.py
```

**MCP Endpoint:** `http://localhost:8000/sse`

---

## Architecture

```
mcp_server/
├── app.py                      # Entry point (thin)
├── server/
│   └── mcp_server.py           # Server factory + lifespan
│
├── tools/                      # 🔧 TOOL DEFINITIONS
│   ├── base.py                 # BaseTool class
│   ├── registry.py             # Tool metadata registry
│   ├── mcp_wrappers.py         # Dynamic MCP registration
│   │
│   ├── universal/              # Layer 1: ALL businesses
│   │   ├── business_info.py    # get_business_info
│   │   ├── faqs.py             # search_faqs
│   │   ├── policies.py         # get_policies
│   │   └── promotions.py       # get_promotions
│   │
│   ├── domains/                # Layer 2: Domain-specific
│   │   └── food_beverage/
│   │       └── menu.py         # search_menu
│   │
│   ├── subdomains/             # Layer 3: Subdomain-specific
│   │   └── food_beverage/
│   │       ├── cafe/
│   │       │   ├── wifi_info.py    # wifi_info
│   │       │   └── loyalty.py      # loyalty_points
│   │       └── restaurant/
│   │           └── reservations.py # reservations
│   │
│   └── custom/                 # Layer 4: Business-specific
│
├── registry/                   # 📋 CONFIGURATION
│   ├── business_registry.py    # Business configs (MongoDB)
│   ├── tool_registry.py        # Tool enablement logic
│   └── feature/                # Layered feature system
│
├── middleware/
│   └── access_control.py       # Tool access validation
│
├── adapters/                   # 💾 DATA ACCESS
│   ├── data_adapter.py         # Main interface
│   ├── mongodb_adapter.py      # MongoDB
│   ├── api_adapter.py          # External APIs
│   └── file_adapter.py         # File uploads
│
├── config/
│   └── tools_fallback.json     # Local layer config
│
└── docs/
    ├── BUSINESS_GUIDE.md       # For business owners
    └── ADMIN_GUIDE.md          # For internal teams
```

---

## Tool Layer System

Tools are organized in 4 layers. A business gets tools based on their domain/subdomain:

```
Layer 1: Universal     → All businesses
Layer 2: Domain        → food_beverage, retail, healthcare
Layer 3: Subdomain     → cafe, restaurant, fashion
Layer 4: Custom        → Business-specific additions
```

### Tool Calculation

```
Enabled Tools = Universal + Domain + Subdomain + custom_tools - disabled_tools
```

### Example: Cafe Business

```
Domain: food_beverage
Subdomain: cafe

Enabled Tools:
├── Universal (4):     get_business_info, search_faqs, get_policies, get_promotions
├── Domain (1):        search_menu
├── Subdomain (2):     wifi_info, loyalty_points
└── Total: 7 tools
```

### Current Tools

| Layer | Tool | Description |
|-------|------|-------------|
| Universal | `get_business_info` | Location, hours, contact, amenities |
| Universal | `search_faqs` | Search frequently asked questions |
| Universal | `get_policies` | Refund, cancellation, delivery policies |
| Universal | `get_promotions` | Current offers and discounts |
| food_beverage | `search_menu` | Search menu items with filters |
| food_beverage/cafe | `wifi_info` | WiFi network and password |
| food_beverage/cafe | `loyalty_points` | Loyalty program details |
| food_beverage/restaurant | `reservations` | Reservation availability |
| Meta | `get_available_tools` | Discover enabled tools for a business |

### View All Tools

```bash
python scripts/list_tools.py           # Tree view
python scripts/list_tools.py --json    # JSON output
python scripts/list_tools.py --summary # Layer summary
```

---

## Building the MCP Client (Context Engine)

### Key Principle: Don't Duplicate Tool Logic

The MCP server handles ALL tool logic. Your client should:
1. Call `get_available_tools` to discover what's enabled
2. Let the LLM select tools based on user query
3. Call tools via MCP protocol
4. Return results to user

**DO NOT** duplicate tool filtering logic in the client.

### Client Architecture

```
Context Engine Client
├── MCP Connection (SSE)
├── Tool Discovery (get_available_tools)
├── LLM Integration (tool selection)
└── Response Formatting
```

### Recommended Flow

```python
# 1. Connect once, reuse connection
async with sse_client(MCP_URL) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        
        # 2. Discover tools for this business (cache this!)
        tools_result = await session.call_tool(
            "get_available_tools",
            {"business_id": business_id}
        )
        available_tools = parse_tools(tools_result)
        
        # 3. Send to LLM with available tools only
        response = await llm.chat(
            messages=[{"role": "user", "content": user_query}],
            tools=available_tools  # Only enabled tools!
        )
        
        # 4. Execute tool calls
        for tool_call in response.tool_calls:
            result = await session.call_tool(
                tool_call.name,
                {"business_id": business_id, **tool_call.args}
            )
```

### Performance Optimizations

#### 1. Cache Tool Discovery

```python
# Cache get_available_tools response per business
# TTL: 5 minutes (matches SSM cache)
TOOL_CACHE = {}

async def get_tools_for_business(session, business_id):
    if business_id in TOOL_CACHE:
        return TOOL_CACHE[business_id]
    
    result = await session.call_tool("get_available_tools", {"business_id": business_id})
    tools = parse_tools(result)
    TOOL_CACHE[business_id] = tools
    return tools
```

#### 2. Connection Pooling

```python
# Reuse MCP connections - don't create per request
class MCPConnectionPool:
    def __init__(self, url, pool_size=10):
        self.url = url
        self.pool = asyncio.Queue(maxsize=pool_size)
    
    async def get_session(self):
        # Return existing or create new
        ...
```

#### 3. Parallel Tool Calls

```python
# If LLM requests multiple tools, call in parallel
async def execute_tools(session, tool_calls, business_id):
    tasks = [
        session.call_tool(tc.name, {"business_id": business_id, **tc.args})
        for tc in tool_calls
    ]
    return await asyncio.gather(*tasks)
```

#### 4. Reduce LLM Token Usage

```python
# Only send enabled tools to LLM, not all 900
# This reduces prompt size and improves accuracy

# BAD: Send all tools
tools = get_all_mcp_tools()  # 900 tools!

# GOOD: Send only enabled tools
tools = await get_tools_for_business(session, business_id)  # 7 tools
```

### Example Client Implementation

```python
"""
Minimal Context Engine MCP Client
"""
import asyncio
import json
from mcp import ClientSession
from mcp.client.sse import sse_client

MCP_URL = "http://localhost:8000/sse"

class ContextEngineClient:
    def __init__(self):
        self.tool_cache = {}
    
    async def query(self, business_id: str, user_message: str) -> str:
        async with sse_client(MCP_URL) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                
                # Get available tools (cached)
                tools = await self._get_tools(session, business_id)
                
                # Select tool based on query (simplified - use LLM in production)
                tool_name, args = self._select_tool(user_message, tools)
                
                # Call tool
                result = await session.call_tool(
                    tool_name,
                    {"business_id": business_id, **args}
                )
                
                return json.loads(result.content[0].text)
    
    async def _get_tools(self, session, business_id):
        if business_id not in self.tool_cache:
            result = await session.call_tool(
                "get_available_tools",
                {"business_id": business_id}
            )
            data = json.loads(result.content[0].text)
            self.tool_cache[business_id] = data["available_tools"]
        return self.tool_cache[business_id]
    
    def _select_tool(self, query, tools):
        # Simplified tool selection - use LLM in production
        query_lower = query.lower()
        if "menu" in query_lower or "coffee" in query_lower:
            return "search_menu", {"category": "coffee" if "coffee" in query_lower else None}
        elif "wifi" in query_lower:
            return "wifi_info", {}
        elif "hour" in query_lower or "location" in query_lower:
            return "get_business_info", {}
        return "get_business_info", {}


# Usage
async def main():
    client = ContextEngineClient()
    result = await client.query(
        "drunken_monkey_hyd_001",
        "What coffee drinks do you have?"
    )
    print(result)

asyncio.run(main())
```

---

## Adding a New Tool

### 1. Create Tool File

```python
# mcp_server/tools/domains/food_beverage/dietary.py
"""
Dietary Filter Tool
Layer: domain (food_beverage)
"""
from pydantic import BaseModel, Field
from mcp_server.tools.base import BaseTool, register_tool
from mcp_server.tools.registry import register_tool_metadata, ToolLayer

class DietaryInput(BaseModel):
    business_id: str = Field(description="Business identifier")
    dietary_type: str = Field(description="vegan, vegetarian, gluten-free")

class DietaryOutput(BaseModel):
    items: list
    count: int

@register_tool
class DietaryFilterTool(BaseTool):
    name = "dietary_filter"
    description = "Find menu items matching dietary requirements"

    @property
    def input_model(self):
        return DietaryInput

    @property
    def output_model(self):
        return DietaryOutput

    async def execute(self, business_id: str, dietary_type: str) -> DietaryOutput:
        # Implementation
        return DietaryOutput(items=[], count=0)

# Register metadata
register_tool_metadata(
    name="dietary_filter",
    description="Find menu items matching dietary requirements",
    layer=ToolLayer.DOMAIN,
    layer_path="food_beverage",
    module_path="mcp_server.tools.domains.food_beverage.dietary",
    domain="food_beverage",
    tags=["dietary", "vegan", "vegetarian"]
)
```

### 2. Add Import

```python
# mcp_server/tools/domains/food_beverage/__init__.py
from mcp_server.tools.domains.food_beverage import dietary  # noqa: F401
```

### 3. Add to Layer Config

```json
// mcp_server/config/tools_fallback.json
{
  "food_beverage": ["search_menu", "dietary_filter"]
}
```

### 4. Restart Server

Tool is automatically registered - no changes to `mcp_wrappers.py` needed.

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_TRANSPORT` | `sse` | Transport type (sse, stdio, streamable-http) |
| `MCP_PORT` | `8000` | Server port |
| `MONGODB_URI` | - | MongoDB connection string |
| `MONGODB_DB` | `summarization` | Database name |
| `REDIS_URL` | - | Redis URL for caching |

### Layer Configuration

**Development:** `mcp_server/config/tools_fallback.json`

**Production:** AWS SSM Parameter Store
```
/context-engine/tools/universal
/context-engine/tools/food_beverage
/context-engine/tools/food_beverage/cafe
```

---

## Testing

```bash
# Basic connection test
python scripts/test_mcp_protocol.py

# Full flow test (simulates Context Engine)
python scripts/test_full_mcp_flow.py

# List all tools
python scripts/list_tools.py
```

---

## Deployment (ECS)

```bash
# Build
docker build -t context-engine-mcp .

# Run
docker run -p 8000:8000 \
  -e MONGODB_URI="mongodb+srv://..." \
  -e REDIS_URL="redis://..." \
  context-engine-mcp
```

---

## Documentation

- [Business Owner Guide](docs/BUSINESS_GUIDE.md) - For business owners
- [Admin Guide](docs/ADMIN_GUIDE.md) - For internal teams

---

## Key Design Decisions

### Why Layered Tools?

**Problem:** 3 domains × 300 tools = 900 tools. Sending all to LLM is slow, expensive, inaccurate.

**Solution:** Filter tools per business. A cafe only sees 7 tools, not 900.

### Why Dynamic MCP Registration?

**Problem:** Manual wrapper code duplicates tool definitions.

**Solution:** `mcp_wrappers.py` auto-generates wrappers from `BaseTool.input_model`.

### Why SSM + File Fallback?

**Problem:** Need production config management but also local development.

**Solution:** SSM for production, JSON file for local. Automatic fallback.

### Why business_id in Every Call?

**Problem:** Session-based filtering requires state management.

**Solution:** Stateless - pass business_id in each tool call. Simpler, scales better.
