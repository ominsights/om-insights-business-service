"""
Seed Tools for Professional Verticals
======================================

Seeds the MongoDB `tools` collection with tools for professional verticals.
Primary focus: Legal (Lawyers) and CA (Chartered Accountants)

This is the foundation of our business - Tools as Data pattern.
Tools are our product, and this seed data represents our MVP offering.

Implementation Types:
- NATIVE: Complex logic requiring Python code (vector search, multi-step)
- TEMPLATE: LLM prompt-based tools (can add without deploy!)
- COMPOSITE: Chain of other tools (workflows)
- EXTERNAL: Third-party API integrations

Tiers:
- FREE: 3 basic tools to experience value
- PRO: Full productivity unlock (all tools)
- ENTERPRISE: Custom tools + API access

Run: python -m scripts.seed_tools
"""

import asyncio
from datetime import datetime
from motor.motor_asyncio import AsyncIOMotorClient
import os


def create_tool(
    tool_id: str,
    name: str,
    slug: str,
    description: str,
    short_description: str,
    vertical: str,
    category: str,
    tier: str,
    tags: list,
    icon: str,
    display_order: int,
    is_featured: bool,
    input_schema: dict,
    implementation: dict,
    output_schema: dict = None
) -> dict:
    """Create a tool document with all required fields."""
    now = datetime.utcnow()
    return {
        "_id": tool_id,
        "name": name,
        "slug": slug,
        "description": description,
        "short_description": short_description,
        "version": "1.0.0",
        "vertical": vertical,
        "category": category,
        "tier": tier,
        "tags": tags,
        "icon": icon,
        "display_order": display_order,
        "is_featured": is_featured,
        "input_schema": input_schema,
        "output_schema": output_schema or {"type": "object"},
        "implementation": implementation,
        "enabled": True,
        "deprecated": False,
        "analytics": {
            "total_executions": 0,
            "executions_this_month": 0,
            "success_rate": 1.0,
            "avg_latency_ms": 0,
            "last_executed_at": None
        },
        "created_at": now,
        "updated_at": now,
        "created_by": "system"
    }


def get_universal_tools() -> list:
    """
    Universal tools available to ALL verticals.
    These are the core RAG tools that work with user's uploaded documents.
    """
    return [
        # =====================================================================
        # FREE TIER - Core document tools (available to all users)
        # =====================================================================
        create_tool(
            tool_id="tool_document_search",
            name="Document Search",
            slug="document_search",
            description="Search across all your uploaded documents using natural language. Find relevant information from your case files, contracts, and other documents instantly.",
            short_description="Search your documents",
            vertical="all",
            category="search",
            tier="free",
            tags=["search", "documents", "semantic", "rag"],
            icon="search",
            display_order=1,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "What to search for in your documents"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 5,
                        "description": "Maximum results to return"
                    }
                },
                "required": ["query"]
            },
            implementation={
                "type": "native",
                "handler": "tools.core.document_search.DocumentSearchTool"
            }
        ),
        create_tool(
            tool_id="tool_document_summary",
            name="Document Summary",
            slug="document_summary",
            description="Get a concise summary of any document. Quickly understand the key points without reading the entire document.",
            short_description="Summarize documents",
            vertical="all",
            category="analysis",
            tier="free",
            tags=["summary", "documents", "analysis"],
            icon="file-text",
            display_order=2,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "document_id": {
                        "type": "string",
                        "description": "ID of the document to summarize"
                    },
                    "focus_areas": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Specific areas to focus on (optional)"
                    }
                },
                "required": ["document_id"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Summarize the following document, focusing on key points and important details.\n\n{focus_instruction}\n\nDocument:\n{document_text}\n\nProvide a clear, structured summary:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 1500,
                "temperature": 0.3
            }
        ),
        create_tool(
            tool_id="tool_client_lookup",
            name="Client Lookup",
            slug="client_lookup",
            description="Find information about a specific client from your documents. Search for client details, case history, and related matters.",
            short_description="Find client info",
            vertical="all",
            category="lookup",
            tier="free",
            tags=["client", "lookup", "search"],
            icon="user-search",
            display_order=3,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "client_name": {
                        "type": "string",
                        "description": "Name of the client to search for"
                    },
                    "include_history": {
                        "type": "boolean",
                        "default": True,
                        "description": "Include case/matter history"
                    }
                },
                "required": ["client_name"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Search for information about client: {client_name}\n\nFrom the following documents, extract:\n1. Contact information\n2. Related cases/matters\n3. Key dates and deadlines\n4. Important notes\n\nDocuments:\n{relevant_documents}\n\nClient Information:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 1000,
                "temperature": 0.2
            }
        ),
    ]


def get_legal_tools() -> list:
    """
    Legal vertical tools for lawyers and law firms.
    These tools address specific pain points of legal professionals.
    """
    return [
        # =====================================================================
        # PRO TIER - Legal-specific tools
        # =====================================================================
        create_tool(
            tool_id="tool_precedent_finder",
            name="Precedent Finder",
            slug="precedent_finder",
            description="Find relevant case precedents and judgments. Search through legal databases to find cases that support your arguments.",
            short_description="Find case precedents",
            vertical="legal",
            category="search",
            tier="pro",
            tags=["precedent", "cases", "judgments", "legal", "research"],
            icon="scale",
            display_order=10,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Legal issue or topic to find precedents for"
                    },
                    "jurisdiction": {
                        "type": "string",
                        "enum": ["supreme_court", "high_court", "all"],
                        "default": "all",
                        "description": "Court jurisdiction to search"
                    },
                    "year_from": {
                        "type": "integer",
                        "description": "Filter cases from this year onwards"
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10,
                        "description": "Maximum precedents to return"
                    }
                },
                "required": ["query"]
            },
            implementation={
                "type": "native",
                "handler": "tools.legal.precedent_finder.PrecedentFinderTool"
            }
        ),
        create_tool(
            tool_id="tool_statute_lookup",
            name="Statute Lookup",
            slug="statute_lookup",
            description="Find relevant sections of law, acts, and statutes. Get the exact legal provisions applicable to your case.",
            short_description="Find legal provisions",
            vertical="legal",
            category="lookup",
            tier="pro",
            tags=["statute", "law", "acts", "sections", "legal"],
            icon="book-open",
            display_order=11,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Legal topic or section to look up"
                    },
                    "act_name": {
                        "type": "string",
                        "description": "Specific act to search within (optional)"
                    }
                },
                "required": ["query"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Find relevant legal provisions for: {query}\n\n{act_filter}\n\nProvide:\n1. Relevant sections with exact text\n2. Key interpretations\n3. Related provisions\n\nLegal Provisions:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 2000,
                "temperature": 0.1
            }
        ),
        create_tool(
            tool_id="tool_limitation_lookup",
            name="Limitation Period Lookup",
            slug="limitation_lookup",
            description="Find limitation periods for different types of cases and legal actions. Never miss a filing deadline.",
            short_description="Check limitation periods",
            vertical="legal",
            category="lookup",
            tier="pro",
            tags=["limitation", "deadline", "filing", "legal"],
            icon="clock",
            display_order=12,
            is_featured=False,
            input_schema={
                "type": "object",
                "properties": {
                    "case_type": {
                        "type": "string",
                        "description": "Type of case or legal action"
                    },
                    "cause_of_action": {
                        "type": "string",
                        "description": "Specific cause of action (optional)"
                    }
                },
                "required": ["case_type"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Find the limitation period for:\nCase Type: {case_type}\nCause of Action: {cause_of_action}\n\nProvide:\n1. Applicable limitation period\n2. Relevant article/section of Limitation Act\n3. When limitation starts running\n4. Any exceptions or extensions\n\nLimitation Period Analysis:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 1000,
                "temperature": 0.1
            }
        ),
        create_tool(
            tool_id="tool_contract_analyzer",
            name="Contract Analyzer",
            slug="contract_analyzer",
            description="Analyze contracts to identify key clauses, risks, and obligations. Get a comprehensive breakdown of any contract.",
            short_description="Analyze contracts",
            vertical="legal",
            category="analysis",
            tier="pro",
            tags=["contract", "analysis", "clauses", "risk", "legal"],
            icon="file-contract",
            display_order=13,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "document_id": {
                        "type": "string",
                        "description": "ID of the contract document"
                    },
                    "focus_areas": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Specific areas to analyze (e.g., termination, liability)"
                    }
                },
                "required": ["document_id"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Analyze the following contract:\n\n{document_text}\n\nFocus Areas: {focus_areas}\n\nProvide a comprehensive analysis including:\n1. Key Terms and Definitions\n2. Obligations of Each Party\n3. Payment Terms\n4. Termination Clauses\n5. Liability and Indemnification\n6. Risk Assessment\n7. Recommendations\n\nContract Analysis:",
                "model": "anthropic.claude-3-sonnet-20240229-v1:0",
                "max_tokens": 3000,
                "temperature": 0.2
            }
        ),
        create_tool(
            tool_id="tool_draft_generator",
            name="Draft Generator",
            slug="draft_generator",
            description="Generate legal document drafts including notices, petitions, and agreements. Get a professional starting point for your documents.",
            short_description="Generate legal drafts",
            vertical="legal",
            category="generation",
            tier="pro",
            tags=["draft", "generation", "documents", "legal"],
            icon="edit",
            display_order=14,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "document_type": {
                        "type": "string",
                        "enum": ["legal_notice", "petition", "agreement", "affidavit", "reply", "application"],
                        "description": "Type of document to generate"
                    },
                    "context": {
                        "type": "string",
                        "description": "Brief description of the matter and key facts"
                    },
                    "parties": {
                        "type": "object",
                        "description": "Details of parties involved"
                    }
                },
                "required": ["document_type", "context"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Generate a professional {document_type} based on the following:\n\nContext: {context}\n\nParties: {parties}\n\nGenerate a complete, professionally formatted {document_type} with all necessary sections and legal language. Include placeholders [PLACEHOLDER] for specific details that need to be filled in.\n\nDraft:",
                "model": "anthropic.claude-3-sonnet-20240229-v1:0",
                "max_tokens": 4000,
                "temperature": 0.3
            }
        ),
        create_tool(
            tool_id="tool_case_timeline",
            name="Case Timeline Builder",
            slug="case_timeline",
            description="Build a chronological timeline of events from case documents. Organize facts and events in order.",
            short_description="Build case timeline",
            vertical="legal",
            category="analysis",
            tier="pro",
            tags=["timeline", "chronology", "case", "events", "legal"],
            icon="calendar-range",
            display_order=15,
            is_featured=False,
            input_schema={
                "type": "object",
                "properties": {
                    "document_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "IDs of documents to extract timeline from"
                    },
                    "focus_period": {
                        "type": "string",
                        "description": "Specific time period to focus on (optional)"
                    }
                },
                "required": ["document_ids"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Extract a chronological timeline from the following documents:\n\n{documents_text}\n\nFocus Period: {focus_period}\n\nCreate a detailed timeline with:\n1. Date (exact or approximate)\n2. Event description\n3. Source document\n4. Significance\n\nTimeline:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 2000,
                "temperature": 0.2
            }
        ),
    ]


def get_ca_tools() -> list:
    """
    CA (Chartered Accountant) vertical tools.
    These tools address specific pain points of CAs and accounting professionals.
    """
    return [
        # =====================================================================
        # PRO TIER - CA-specific tools
        # =====================================================================
        create_tool(
            tool_id="tool_gst_lookup",
            name="GST Rules Lookup",
            slug="gst_lookup",
            description="Find GST rules, rates, and compliance requirements. Get accurate GST information for any transaction type.",
            short_description="GST rules & rates",
            vertical="ca",
            category="lookup",
            tier="pro",
            tags=["gst", "tax", "compliance", "rates", "ca"],
            icon="receipt-tax",
            display_order=20,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "GST-related query or transaction type"
                    },
                    "hsn_code": {
                        "type": "string",
                        "description": "HSN/SAC code (optional)"
                    }
                },
                "required": ["query"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Find GST information for: {query}\n\nHSN/SAC Code: {hsn_code}\n\nProvide:\n1. Applicable GST rate\n2. Relevant rules and sections\n3. Input tax credit eligibility\n4. Compliance requirements\n5. Recent amendments if any\n\nGST Analysis:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 1500,
                "temperature": 0.1
            }
        ),
        create_tool(
            tool_id="tool_income_tax_lookup",
            name="Income Tax Lookup",
            slug="income_tax_lookup",
            description="Find income tax provisions, deductions, and exemptions. Get accurate tax information for individuals and businesses.",
            short_description="Income tax provisions",
            vertical="ca",
            category="lookup",
            tier="pro",
            tags=["income_tax", "tax", "deductions", "exemptions", "ca"],
            icon="calculator",
            display_order=21,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Income tax query or topic"
                    },
                    "assessment_year": {
                        "type": "string",
                        "description": "Assessment year (e.g., 2024-25)"
                    },
                    "taxpayer_type": {
                        "type": "string",
                        "enum": ["individual", "huf", "company", "firm", "trust"],
                        "default": "individual"
                    }
                },
                "required": ["query"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Find income tax information for: {query}\n\nAssessment Year: {assessment_year}\nTaxpayer Type: {taxpayer_type}\n\nProvide:\n1. Relevant sections and provisions\n2. Tax rates if applicable\n3. Deductions/exemptions available\n4. Compliance requirements\n5. Due dates if relevant\n\nIncome Tax Analysis:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 1500,
                "temperature": 0.1
            }
        ),
        create_tool(
            tool_id="tool_compliance_tracker",
            name="Compliance Tracker",
            slug="compliance_tracker",
            description="Track compliance deadlines for GST, Income Tax, ROC, and other filings. Never miss a due date.",
            short_description="Track filing deadlines",
            vertical="ca",
            category="lookup",
            tier="pro",
            tags=["compliance", "deadlines", "filing", "due_dates", "ca"],
            icon="calendar-check",
            display_order=22,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "compliance_type": {
                        "type": "string",
                        "enum": ["gst", "income_tax", "tds", "roc", "all"],
                        "default": "all",
                        "description": "Type of compliance to check"
                    },
                    "entity_type": {
                        "type": "string",
                        "enum": ["individual", "company", "llp", "firm"],
                        "default": "company"
                    },
                    "month": {
                        "type": "string",
                        "description": "Month to check (e.g., January 2026)"
                    }
                },
                "required": ["compliance_type"]
            },
            implementation={
                "type": "template",
                "prompt_template": "List compliance deadlines for:\nCompliance Type: {compliance_type}\nEntity Type: {entity_type}\nPeriod: {month}\n\nProvide a comprehensive list of:\n1. Filing/compliance requirement\n2. Due date\n3. Applicable form/return\n4. Penalty for late filing\n5. Any extensions if applicable\n\nCompliance Calendar:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 2000,
                "temperature": 0.1
            }
        ),
        create_tool(
            tool_id="tool_financial_analyzer",
            name="Financial Statement Analyzer",
            slug="financial_analyzer",
            description="Analyze financial statements to identify key ratios, trends, and insights. Get a comprehensive financial health assessment.",
            short_description="Analyze financials",
            vertical="ca",
            category="analysis",
            tier="pro",
            tags=["financial", "analysis", "ratios", "statements", "ca"],
            icon="chart-line",
            display_order=23,
            is_featured=True,
            input_schema={
                "type": "object",
                "properties": {
                    "document_id": {
                        "type": "string",
                        "description": "ID of the financial statement document"
                    },
                    "analysis_type": {
                        "type": "string",
                        "enum": ["ratio_analysis", "trend_analysis", "comprehensive"],
                        "default": "comprehensive"
                    }
                },
                "required": ["document_id"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Analyze the following financial statements:\n\n{document_text}\n\nAnalysis Type: {analysis_type}\n\nProvide:\n1. Key Financial Ratios (Liquidity, Profitability, Solvency)\n2. Trend Analysis (if comparative data available)\n3. Strengths and Concerns\n4. Industry Comparison (if possible)\n5. Recommendations\n\nFinancial Analysis:",
                "model": "anthropic.claude-3-sonnet-20240229-v1:0",
                "max_tokens": 3000,
                "temperature": 0.2
            }
        ),
        create_tool(
            tool_id="tool_audit_checklist",
            name="Audit Checklist Generator",
            slug="audit_checklist",
            description="Generate comprehensive audit checklists based on entity type and audit requirements. Ensure nothing is missed.",
            short_description="Generate audit checklists",
            vertical="ca",
            category="generation",
            tier="pro",
            tags=["audit", "checklist", "compliance", "ca"],
            icon="clipboard-check",
            display_order=24,
            is_featured=False,
            input_schema={
                "type": "object",
                "properties": {
                    "audit_type": {
                        "type": "string",
                        "enum": ["statutory", "tax", "internal", "gst"],
                        "description": "Type of audit"
                    },
                    "entity_type": {
                        "type": "string",
                        "enum": ["company", "llp", "firm", "trust"],
                        "default": "company"
                    },
                    "industry": {
                        "type": "string",
                        "description": "Industry sector (optional)"
                    }
                },
                "required": ["audit_type"]
            },
            implementation={
                "type": "template",
                "prompt_template": "Generate a comprehensive audit checklist for:\nAudit Type: {audit_type}\nEntity Type: {entity_type}\nIndustry: {industry}\n\nProvide a detailed checklist covering:\n1. Pre-audit requirements\n2. Documentation to obtain\n3. Key areas to verify\n4. Compliance checks\n5. Reporting requirements\n\nAudit Checklist:",
                "model": "anthropic.claude-3-haiku-20240307-v1:0",
                "max_tokens": 2500,
                "temperature": 0.2
            }
        ),
    ]


async def seed_tools():
    """Seed the tools collection with professional vertical tools."""
    # Load .env file
    from dotenv import load_dotenv
    import certifi
    load_dotenv()
    
    # Get MongoDB connection
    mongodb_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
    database_name = os.getenv("MONGODB_DATABASE", "ominsights_business")
    
    print(f"Connecting to MongoDB...")
    print(f"Database: {database_name}")
    
    # Use certifi for SSL certificate verification on macOS
    client = AsyncIOMotorClient(mongodb_uri, tlsCAFile=certifi.where())
    db = client[database_name]
    
    # Get tools collection
    tools_collection = db["tools"]
    
    # Gather all tools
    all_tools = []
    all_tools.extend(get_universal_tools())
    all_tools.extend(get_legal_tools())
    all_tools.extend(get_ca_tools())
    
    # Insert tools
    print("\n" + "=" * 60)
    print("SEEDING PROFESSIONAL TOOLS")
    print("=" * 60)
    
    print("\n📦 Universal Tools (All Verticals):")
    for tool in get_universal_tools():
        result = await tools_collection.update_one(
            {"_id": tool["_id"]},
            {"$set": tool},
            upsert=True
        )
        status = "✅ Created" if result.upserted_id else "🔄 Updated"
        print(f"   {status}: {tool['name']} ({tool['tier']})")
    
    print("\n⚖️  Legal Vertical Tools:")
    for tool in get_legal_tools():
        result = await tools_collection.update_one(
            {"_id": tool["_id"]},
            {"$set": tool},
            upsert=True
        )
        status = "✅ Created" if result.upserted_id else "🔄 Updated"
        print(f"   {status}: {tool['name']} ({tool['tier']})")
    
    print("\n📊 CA Vertical Tools:")
    for tool in get_ca_tools():
        result = await tools_collection.update_one(
            {"_id": tool["_id"]},
            {"$set": tool},
            upsert=True
        )
        status = "✅ Created" if result.upserted_id else "🔄 Updated"
        print(f"   {status}: {tool['name']} ({tool['tier']})")
    
    # Create indexes
    print("\n📑 Creating indexes...")
    await tools_collection.create_index("slug", unique=True)
    await tools_collection.create_index([("vertical", 1), ("tier", 1), ("enabled", 1)])
    await tools_collection.create_index("category")
    await tools_collection.create_index("tags")
    print("   ✅ Indexes created")
    
    # Print summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    
    total = await tools_collection.count_documents({})
    free_count = await tools_collection.count_documents({"tier": "free"})
    pro_count = await tools_collection.count_documents({"tier": "pro"})
    
    print(f"\n📊 Total Tools: {total}")
    print(f"   🆓 Free Tier: {free_count}")
    print(f"   ⭐ Pro Tier: {pro_count}")
    
    print("\n📁 By Vertical:")
    async for doc in tools_collection.aggregate([
        {"$group": {"_id": "$vertical", "count": {"$sum": 1}}}
    ]):
        vertical_name = doc["_id"]
        if vertical_name == "all":
            vertical_name = "Universal (all)"
        elif vertical_name == "legal":
            vertical_name = "Legal (lawyers)"
        elif vertical_name == "ca":
            vertical_name = "CA (accountants)"
        print(f"   • {vertical_name}: {doc['count']} tools")
    
    print("\n📂 By Category:")
    async for doc in tools_collection.aggregate([
        {"$group": {"_id": "$category", "count": {"$sum": 1}}}
    ]):
        print(f"   • {doc['_id']}: {doc['count']} tools")
    
    print("\n📋 By Implementation Type:")
    async for doc in tools_collection.aggregate([
        {"$group": {"_id": "$implementation.type", "count": {"$sum": 1}}}
    ]):
        impl_type = doc["_id"]
        desc = {
            "native": "Native (Python code)",
            "template": "Template (LLM prompts - no deploy!)",
            "composite": "Composite (tool chains)",
            "external": "External (API integrations)"
        }.get(impl_type, impl_type)
        print(f"   • {desc}: {doc['count']} tools")
    
    client.close()
    
    print("\n" + "=" * 60)
    print("✅ SEEDING COMPLETE!")
    print("=" * 60)
    print("\nTools are now available in the tool catalog.")
    print("Free tier users get 3 core tools.")
    print("Pro tier users get all tools.")
    print("\nNext steps:")
    print("1. Start the Business Service: python app.py")
    print("2. Register a user and select vertical (legal/ca)")
    print("3. Access tool catalog at /v1/businesses/me/tool-catalog")


if __name__ == "__main__":
    asyncio.run(seed_tools())
