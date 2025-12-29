# Hierarchical Tool Loading Architecture

## Problem Statement

With 3 verticals × 300 tools = 900 tools:
- Loading all tools for every request is slow and expensive
- LLM can't effectively choose from 900 tools
- Different businesses need different tool sets
- Data isolation between businesses is critical

## Solution: 3-Level Hierarchical Filtering

```
┌─────────────────────────────────────────────────────────────┐
│                    INCOMING REQUEST                          │
│  business_id: drunken_monkey                                 │
│  vertical: food_service                                      │
│  query: "What's on your menu?"                               │
└─────────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│  LEVEL 1: VERTICAL FILTER (Config-based)                     │
│  ─────────────────────────────────────────────────────────  │
│  Input: 900 tools (all verticals)                            │
│  Filter: vertical = "food_service"                           │
│  Output: 300 tools                                           │
│                                                              │
│  Implementation: Static config mapping                       │
│  Latency: ~0ms (in-memory lookup)                            │
└─────────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│  LEVEL 2: INTENT PRE-FILTER (Embedding-based)                │
│  ─────────────────────────────────────────────────────────  │
│  Input: 300 vertical tools                                   │
│  Query: "What's on your menu?"                               │
│  Method: Semantic similarity (embeddings)                    │
│  Output: 20-30 candidate tools                               │
│                                                              │
│  Implementation: Pre-computed tool embeddings + vector search│
│  Latency: ~50ms                                              │
└─────────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────┐
│  LEVEL 3: LLM TOOL SELECTION (Current behavior)              │
│  ─────────────────────────────────────────────────────────  │
│  Input: 20-30 candidate tools                                │
│  Method: LLM with tool descriptions                          │
│  Output: 2-5 tools to execute                                │
│                                                              │
│  Implementation: Existing tool_selector.py                   │
│  Latency: ~500ms                                             │
└─────────────────────────────────────────────────────────────┘
```

## Data Model

### Business Configuration (MongoDB)

```javascript
// Collection: business_config
{
  business_id: "drunken_monkey_hyd_001",
  vertical: "food_service",
  enabled_tools: ["get_menu", "search_menu", "get_prices", ...],  // Optional override
  mcp_server_url: "http://localhost:8000/sse",
  api_key_hash: "sha256:...",
  rate_limit: {
    requests_per_minute: 100,
    requests_per_day: 10000
  },
  created_at: ISODate("2024-01-01"),
  updated_at: ISODate("2024-12-28")
}
```

### Tool Registry (MongoDB)

```javascript
// Collection: tool_registry
{
  tool_name: "get_menu",
  vertical: "food_service",
  category: "menu",  // For Level 2 filtering
  description: "Get menu items for a business",
  embedding: [0.1, 0.2, ...],  // Pre-computed for semantic search
  keywords: ["menu", "food", "items", "dishes", "products"],
  input_schema: {...},
  output_schema: {...},
  avg_latency_ms: 150,
  cache_ttl: 300,
  enabled: true
}
```

### Vertical Configuration (Static YAML)

```yaml
# config/verticals.yaml
verticals:
  food_service:
    description: "Restaurants, cafes, food delivery"
    tool_categories:
      - menu
      - orders
      - reservations
      - promotions
      - reviews
    default_tools:
      - get_menu
      - search_menu
      - get_business_info
      - get_promotions
      
  retail:
    description: "E-commerce, retail stores"
    tool_categories:
      - products
      - inventory
      - orders
      - shipping
      - returns
    default_tools:
      - search_products
      - get_product_details
      - check_inventory
      
  healthcare:
    description: "Clinics, hospitals, pharmacies"
    tool_categories:
      - appointments
      - prescriptions
      - records
      - billing
    default_tools:
      - book_appointment
      - get_availability
      - get_patient_info
```

## Implementation Plan

### Phase 1: Vertical Filtering (Quick Win)

```python
# context_engine/client/mcp/tool_filter.py

class ToolFilter:
    def __init__(self, vertical_config: dict, tool_registry: ToolRegistry):
        self.vertical_config = vertical_config
        self.tool_registry = tool_registry
    
    def filter_by_vertical(self, tools: List[Tool], vertical: str) -> List[Tool]:
        """Level 1: Filter tools by vertical."""
        allowed_categories = self.vertical_config[vertical]["tool_categories"]
        return [t for t in tools if t.category in allowed_categories]
    
    def filter_by_business(self, tools: List[Tool], business_id: str) -> List[Tool]:
        """Filter tools by business-specific overrides."""
        business_config = self.get_business_config(business_id)
        if business_config.get("enabled_tools"):
            return [t for t in tools if t.name in business_config["enabled_tools"]]
        return tools
```

### Phase 2: Intent-Based Pre-Filter (Semantic)

```python
# context_engine/client/mcp/intent_filter.py

class IntentBasedToolFilter:
    def __init__(self, embedding_model, tool_embeddings: dict):
        self.embedding_model = embedding_model
        self.tool_embeddings = tool_embeddings  # Pre-computed
    
    async def filter_by_intent(
        self, 
        tools: List[Tool], 
        query: str, 
        top_k: int = 30
    ) -> List[Tool]:
        """Level 2: Filter tools by semantic similarity to query."""
        # Embed the query
        query_embedding = await self.embedding_model.embed(query)
        
        # Compute similarity scores
        scores = []
        for tool in tools:
            tool_emb = self.tool_embeddings.get(tool.name)
            if tool_emb:
                similarity = cosine_similarity(query_embedding, tool_emb)
                scores.append((tool, similarity))
        
        # Return top-k most relevant tools
        scores.sort(key=lambda x: x[1], reverse=True)
        return [t for t, _ in scores[:top_k]]
```

### Phase 3: Caching Tool Embeddings

```python
# Pre-compute and cache tool embeddings at startup
class ToolEmbeddingCache:
    def __init__(self, redis_client, embedding_model):
        self.redis = redis_client
        self.model = embedding_model
    
    async def warm_cache(self, tools: List[Tool]):
        """Pre-compute embeddings for all tools at startup."""
        for tool in tools:
            cache_key = f"tool_embedding:{tool.name}"
            
            # Check if already cached
            cached = await self.redis.get(cache_key)
            if cached:
                continue
            
            # Compute embedding from tool description + keywords
            text = f"{tool.name}: {tool.description}. Keywords: {', '.join(tool.keywords)}"
            embedding = await self.model.embed(text)
            
            # Cache for 24 hours
            await self.redis.setex(cache_key, 86400, json.dumps(embedding))
```

## Request Flow with Hierarchical Filtering

```python
# Updated MCPClient.run_tools_async()

async def run_tools_async(self, mcp_context: MCPContext) -> ToolCallResult:
    business_id = mcp_context.request.business_id
    query = mcp_context.request.query
    
    # Get business config
    business_config = await self.get_business_config(business_id)
    vertical = business_config["vertical"]
    
    # Level 1: Vertical filter (fast, config-based)
    all_tools = await self.tool_loader.load_tools()
    vertical_tools = self.tool_filter.filter_by_vertical(all_tools, vertical)
    # 900 → 300 tools
    
    # Level 1b: Business-specific filter (optional)
    business_tools = self.tool_filter.filter_by_business(vertical_tools, business_id)
    # 300 → 300 tools (or fewer if business has overrides)
    
    # Level 2: Intent-based pre-filter (semantic)
    candidate_tools = await self.intent_filter.filter_by_intent(
        business_tools, query, top_k=30
    )
    # 300 → 30 tools
    
    # Level 3: LLM tool selection (existing behavior)
    selected_tools = await self.tool_selector.select_tools(
        candidate_tools, mcp_context
    )
    # 30 → 2-5 tools
    
    # Execute selected tools
    return await self.tool_executor.execute(selected_tools, ...)
```

## Performance Comparison

| Approach | Tools to LLM | LLM Latency | Accuracy |
|----------|--------------|-------------|----------|
| Current (no filter) | 900 | ~2000ms | Low (too many options) |
| Vertical only | 300 | ~800ms | Medium |
| Vertical + Intent | 30 | ~500ms | High |
| Vertical + Intent + Business | 20 | ~400ms | Very High |

## Security Considerations

### Data Isolation Checklist

| Component | Business Isolated? | Implementation |
|-----------|-------------------|----------------|
| Tool Cache | ✅ Yes (fixed) | `tool_cache:{business_id}:{tool}:{hash}` |
| Session Memory | ✅ Yes | `ctxeng:sess:{business_id}:{session_id}:*` |
| Business Summaries | ✅ Yes | MongoDB: `{business_id, session_id}` |
| Tool Results | ✅ Yes | `business_id` in tool args filter |
| Tool Loading | ⚠️ Needs work | Add vertical/business filtering |

### API Key Authentication

```python
# middleware/auth.py

async def verify_api_key(request: Request) -> BusinessConfig:
    api_key = request.headers.get("X-API-Key")
    if not api_key:
        raise HTTPException(401, "API key required")
    
    # Hash and lookup
    key_hash = hashlib.sha256(api_key.encode()).hexdigest()
    business = await db.business_config.find_one({"api_key_hash": key_hash})
    
    if not business:
        raise HTTPException(401, "Invalid API key")
    
    # Verify business_id in request matches API key
    body = await request.json()
    if body.get("business_id") != business["business_id"]:
        raise HTTPException(403, "API key does not match business_id")
    
    return business
```

## Migration Path

### Step 1: Add Vertical to Business Config (Day 1)
- Add `vertical` field to business documents
- Default existing businesses to appropriate vertical

### Step 2: Implement Vertical Filter (Day 2-3)
- Create `ToolFilter` class
- Add vertical config YAML
- Wire into `MCPClient`

### Step 3: Add Intent Pre-Filter (Day 4-7)
- Pre-compute tool embeddings
- Implement semantic similarity search
- Add caching layer

### Step 4: Add API Key Auth (Day 8-10)
- Generate API keys for businesses
- Add auth middleware
- Update client SDKs

## Conclusion

This hierarchical approach:
1. **Reduces LLM load**: 900 → 30 tools
2. **Improves accuracy**: Fewer irrelevant tools
3. **Maintains isolation**: Business-specific filtering
4. **Scales horizontally**: Add verticals without impacting others
5. **Enables customization**: Per-business tool overrides
