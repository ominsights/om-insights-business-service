"""Collection ownership map for future service extraction.

One MongoDB database is still the right early-product choice, but every
collection must already have one owner. This module is the versioned, testable
source of truth that prevents "just query that other collection" shortcuts.

Future true microservice behavior:
- Move an owned collection with its service boundary, not by table convenience.
- Replace cross-owner reads/writes with APIs, events, or read models.
- Keep temporary exceptions named here until the replacement boundary ships.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CollectionOwnership:
    """Ownership contract for one MongoDB collection."""

    database: str
    collection: str
    owner: str
    package: str
    allowed_writers: tuple[str, ...]
    allowed_readers: tuple[str, ...]
    future_service: str
    notes: str = ""


BUSINESS_DB = "business-service"
MCP_DB = "mcp-server"


COLLECTION_OWNERSHIP: tuple[CollectionOwnership, ...] = (
    CollectionOwnership(
        BUSINESS_DB,
        "businesses",
        "business_profile",
        "repositories.business_profile",
        ("business_profile", "identity.registration", "platform_admin"),
        ("identity", "ask_ai", "billing_entitlements", "platform_admin"),
        "business-profile-service",
        "Tenant business profile, domain, subdomain, and workspace identity.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "users",
        "identity",
        "repositories.identity",
        ("identity", "platform_admin"),
        ("identity", "platform_admin"),
        "identity-service",
        "User principal and account lifecycle.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "sessions",
        "identity",
        "repositories.identity",
        ("identity",),
        ("identity",),
        "identity-service",
        "Refresh sessions, not chat sessions.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "otp_codes",
        "identity",
        "repositories.identity",
        ("identity",),
        ("identity",),
        "identity-service",
        "Short-lived verification OTPs.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "projects",
        "documents",
        "repositories.documents",
        ("documents", "identity.registration"),
        ("documents", "ask_ai", "legal"),
        "documents-service",
        "Business workspace grouping for documents and vertical artifacts.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "documents",
        "documents",
        "repositories.documents",
        ("documents",),
        ("documents", "ask_ai", "legal", "mcp.document_search"),
        "documents-service",
        "Business-facing document metadata; File Processing owns parse/chunk work.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "document_chunks",
        "file_processing",
        "repositories.documents",
        ("file_processing", "documents.cleanup"),
        ("mcp.document_search", "documents.cleanup"),
        "retrieval-store-or-file-processing-service",
        "Current retrieval data plane. This is an accepted transition collection.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "knowledge_base_entries",
        "knowledge_base",
        "repositories.knowledge_base",
        ("knowledge_base",),
        ("knowledge_base", "ask_ai", "context_engine.kb_loader"),
        "knowledge-base-service",
        "Business-authored reusable context, not vector-document truth.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "learning_observations",
        "learning_observations",
        "repositories.learning_observations",
        ("learning_observations",),
        ("learning_observations",),
        "learning-observation-service",
        "Observe-only CE learning candidates; never approved KB or business policy.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "chat_sessions",
        "chat_sessions",
        "repositories.chat_sessions",
        ("chat_sessions", "ask_ai"),
        ("chat_sessions", "ask_ai"),
        "chat-sessions-service",
        "Ask AI conversation records; user-owned inside a business.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "tool_requests",
        "tools",
        "repositories.tools",
        ("tools",),
        ("tools", "platform_admin"),
        "tools-control-plane-service",
        "User feedback/request workflow for future tools.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "custom_tool_drafts",
        "tools",
        "repositories.tools",
        ("tools",),
        ("tools",),
        "tools-control-plane-service",
        "Draft/validation state before a tool reaches MCP runtime catalog.",
    ),
    CollectionOwnership(
        MCP_DB,
        "tools",
        "mcp_server",
        "repositories.tools",
        ("mcp_server.seed", "tools.approved_exception"),
        ("mcp_server", "tools.catalog"),
        "mcp-server",
        "Approved temporary BS cross-database boundary for custom-tool control plane.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "plan_configs",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Plan definitions and limits.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "subscriptions",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Effective subscription state.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "access_grants",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Temporary/manual entitlement grants.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "usage_events",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements", "ask_ai"),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Idempotent usage event ledger.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "usage_summaries",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Aggregated usage counters.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "rate_limit_windows",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Atomic rate-limit windows.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "billing_resource_counts",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements", "resource_owners"),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Precomputed resource counts pushed by owning domains.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "billing_resource_count_events",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements", "resource_owners"),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Idempotent resource-count delta ledger.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "checkout_intents",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments",),
        "payments-service",
        "Payment checkout attempts and idempotency.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "payment_records",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments",),
        "payments-service",
        "Captured/failed payment provider records.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "billing_profiles",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments",),
        "payments-service",
        "Billing identity and tax profile.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "invoice_records",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments",),
        "payments-service",
        "Invoice metadata generated from payment/subscription state.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "webhook_event_records",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments",),
        "payments-service",
        "Payment webhook idempotency ledger.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "plan_change_requests",
        "billing_entitlements",
        "repositories.billing_entitlements",
        ("billing_entitlements",),
        ("billing_entitlements",),
        "billing-entitlements-service",
        "Requested plan changes that need payment or operator follow-up.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "enterprise_inquiries",
        "billing_entitlements.payments",
        "repositories.billing_entitlements.payments",
        ("billing_entitlements.payments",),
        ("billing_entitlements.payments", "platform_admin"),
        "payments-service",
        "Enterprise sales/contact inquiries.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "outbox_events",
        "common.outbox",
        "repositories.common",
        ("services",),
        ("outbox_relay", "platform_admin"),
        "platform-event-bus",
        "Durable cross-boundary event staging before true service messaging.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_matters",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Legal matter lifecycle records.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_deleted_matters",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Legal tombstones for beta dedupe/provider workflows.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_court_imports",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Provider import snapshots and preview/confirm state.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_matter_timeline",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Matter timeline events.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_action_ledger",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Obligations/actions/proof state.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_change_signals",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Post-baseline court/provider change signals.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_readiness_packets",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "Source-backed readiness packet snapshots.",
    ),
    CollectionOwnership(
        BUSINESS_DB,
        "vertical_legal_ai_extraction_runs",
        "verticals.legal",
        "repositories.verticals.legal",
        ("verticals.legal",),
        ("verticals.legal",),
        "legal-service",
        "AI extraction run ledger and degradation state.",
    ),
)


def ownership_by_collection() -> dict[tuple[str, str], CollectionOwnership]:
    """Return ownership entries keyed by `(database, collection)`."""

    return {(entry.database, entry.collection): entry for entry in COLLECTION_OWNERSHIP}


__all__ = [
    "BUSINESS_DB",
    "COLLECTION_OWNERSHIP",
    "CollectionOwnership",
    "MCP_DB",
    "ownership_by_collection",
]
