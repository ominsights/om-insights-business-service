#!/usr/bin/env python3
"""
MCP Server for Drunken Monkey Coffee Shop.

This server provides tools to query business data from MongoDB.
"""

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from pymongo import MongoClient
from typing import List, Dict, Any, Optional
import json
import asyncio
from datetime import datetime

app = FastAPI(title="Drunken Monkey MCP Server")

# MongoDB connection
MONGO_URI = "mongodb+srv://ominsights1:xIbYfjmt4lvQebmP@ominsightscluster1.x9cy7ib.mongodb.net/"
DB_NAME = "summarization"

# Global MongoDB client
mongo_client = None
db = None


def get_db():
    """Get MongoDB database connection."""
    global mongo_client, db
    if mongo_client is None:
        mongo_client = MongoClient(MONGO_URI, tlsAllowInvalidCertificates=True)
        db = mongo_client[DB_NAME]
    return db


# Tool definitions
TOOLS = [
    {
        "name": "search_menu",
        "description": "Search menu items by name, category, price range, or dietary restrictions. Returns coffee, food, and smoothie items.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query (e.g., 'coffee', 'vegan', 'cold drinks')"
                },
                "category": {
                    "type": "string",
                    "description": "Filter by category: hot_coffee, cold_coffee, specialty, food, smoothies",
                    "enum": ["hot_coffee", "cold_coffee", "specialty", "food", "smoothies", "pastries", "sandwiches", "wraps", "desserts"]
                },
                "max_price": {
                    "type": "number",
                    "description": "Maximum price in INR"
                },
                "dietary": {
                    "type": "string",
                    "description": "Dietary restriction: vegan, vegetarian",
                    "enum": ["vegan", "vegetarian"]
                }
            }
        }
    },
    {
        "name": "get_business_info",
        "description": "Get business information including location, hours, contact details, and amenities.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "info_type": {
                    "type": "string",
                    "description": "Type of info: location, hours, contact, amenities, payment_methods, all",
                    "enum": ["location", "hours", "contact", "amenities", "payment_methods", "all"]
                }
            }
        }
    },
    {
        "name": "get_faqs",
        "description": "Get frequently asked questions and answers. Can search by keyword.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "search": {
                    "type": "string",
                    "description": "Search keyword (e.g., 'wifi', 'vegan', 'parking')"
                }
            }
        }
    },
    {
        "name": "get_policies",
        "description": "Get business policies including refund, cancellation, delivery, and hygiene policies.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "policy_type": {
                    "type": "string",
                    "description": "Type of policy: refund, cancellation, delivery, hygiene, all",
                    "enum": ["refund", "cancellation", "delivery", "hygiene", "all"]
                }
            }
        }
    },
    {
        "name": "get_promotions",
        "description": "Get current promotions, discounts, and special offers.",
        "inputSchema": {
            "type": "object",
            "properties": {}
        }
    }
]


def search_menu(query: Optional[str] = None, category: Optional[str] = None, 
                max_price: Optional[float] = None, dietary: Optional[str] = None) -> Dict[str, Any]:
    """Search menu items."""
    db = get_db()
    business = db.business_data.find_one({"_id": "drunken_monkey_hyd_001"})
    
    if not business:
        return {"error": "Business data not found"}
    
    results = []
    menu = business.get("menu", {})
    
    # Collect all menu items
    all_items = []
    for category_name, items in menu.items():
        for item in items:
            item["menu_category"] = category_name
            all_items.append(item)
    
    # Filter items
    for item in all_items:
        # Category filter
        if category and item.get("category") != category:
            continue
        
        # Price filter
        if max_price and item.get("price", 0) > max_price:
            continue
        
        # Dietary filter
        if dietary and dietary not in item.get("dietary", []):
            continue
        
        # Query filter (search in name and description)
        if query:
            query_lower = query.lower()
            name_match = query_lower in item.get("name", "").lower()
            desc_match = query_lower in item.get("description", "").lower()
            category_match = query_lower in item.get("category", "").lower()
            
            if not (name_match or desc_match or category_match):
                continue
        
        results.append(item)
    
    return {
        "total_items": len(results),
        "items": results
    }


def get_business_info(info_type: str = "all") -> Dict[str, Any]:
    """Get business information."""
    db = get_db()
    business = db.business_data.find_one({"_id": "drunken_monkey_hyd_001"})
    
    if not business:
        return {"error": "Business data not found"}
    
    if info_type == "all":
        return {
            "business_name": business.get("business_name"),
            "location": business.get("location"),
            "hours": business.get("hours"),
            "contact": business.get("contact"),
            "amenities": business.get("amenities"),
            "payment_methods": business.get("payment_methods")
        }
    elif info_type == "location":
        return {"location": business.get("location")}
    elif info_type == "hours":
        return {"hours": business.get("hours")}
    elif info_type == "contact":
        return {"contact": business.get("contact")}
    elif info_type == "amenities":
        return {"amenities": business.get("amenities")}
    elif info_type == "payment_methods":
        return {"payment_methods": business.get("payment_methods")}
    
    return {"error": f"Unknown info_type: {info_type}"}


def get_faqs(search: Optional[str] = None) -> Dict[str, Any]:
    """Get FAQs."""
    db = get_db()
    faqs_doc = db.static_resources.find_one({"_id": "drunken_monkey_faqs"})
    
    if not faqs_doc:
        return {"error": "FAQs not found"}
    
    faqs = faqs_doc.get("content", [])
    
    if search:
        search_lower = search.lower()
        filtered_faqs = [
            faq for faq in faqs
            if search_lower in faq.get("question", "").lower() or 
               search_lower in faq.get("answer", "").lower()
        ]
        return {"total": len(filtered_faqs), "faqs": filtered_faqs}
    
    return {"total": len(faqs), "faqs": faqs}


def get_policies(policy_type: str = "all") -> Dict[str, Any]:
    """Get policies."""
    db = get_db()
    policies_doc = db.static_resources.find_one({"_id": "drunken_monkey_policies"})
    
    if not policies_doc:
        return {"error": "Policies not found"}
    
    policies = policies_doc.get("content", {})
    
    if policy_type == "all":
        return {"policies": policies}
    elif policy_type == "refund":
        return {"refund_policy": policies.get("refund_policy")}
    elif policy_type == "cancellation":
        return {"cancellation_policy": policies.get("cancellation_policy")}
    elif policy_type == "delivery":
        return {"delivery_policy": policies.get("delivery_policy")}
    elif policy_type == "hygiene":
        return {"hygiene_policy": policies.get("hygiene_policy")}
    
    return {"error": f"Unknown policy_type: {policy_type}"}


def get_promotions() -> Dict[str, Any]:
    """Get promotions."""
    db = get_db()
    promotions_doc = db.static_resources.find_one({"_id": "drunken_monkey_promotions"})
    
    if not promotions_doc:
        return {"error": "Promotions not found"}
    
    promotions = promotions_doc.get("content", [])
    
    return {"total": len(promotions), "promotions": promotions}


def execute_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a tool and return results."""
    if tool_name == "search_menu":
        return search_menu(**arguments)
    elif tool_name == "get_business_info":
        return get_business_info(**arguments)
    elif tool_name == "get_faqs":
        return get_faqs(**arguments)
    elif tool_name == "get_policies":
        return get_policies(**arguments)
    elif tool_name == "get_promotions":
        return get_promotions(**arguments)
    else:
        return {"error": f"Unknown tool: {tool_name}"}


@app.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "ok", "service": "Drunken Monkey MCP Server"}


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    """MCP endpoint for tool discovery and execution."""
    body = await request.json()
    method = body.get("method")
    
    if method == "tools/list":
        # Return list of available tools
        response = {
            "tools": TOOLS
        }
        return response
    
    elif method == "tools/call":
        # Execute a tool
        tool_name = body.get("params", {}).get("name")
        arguments = body.get("params", {}).get("arguments", {})
        
        result = execute_tool(tool_name, arguments)
        
        response = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result, indent=2)
                }
            ]
        }
        return response
    
    else:
        return {"error": f"Unknown method: {method}"}


@app.on_event("startup")
async def startup_event():
    """Initialize MongoDB connection on startup."""
    print("=" * 60)
    print("Drunken Monkey MCP Server Starting...")
    print("=" * 60)
    get_db()
    print("✅ Connected to MongoDB")
    print(f"✅ Loaded {len(TOOLS)} tools")
    for tool in TOOLS:
        print(f"   - {tool['name']}: {tool['description']}")
    print("=" * 60)
    print("🚀 Server ready on http://localhost:8000")
    print("=" * 60)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
