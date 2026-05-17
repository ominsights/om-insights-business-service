"""Billing Entitlements enums."""

from enum import Enum


class PlanCode(str, Enum):
    FREE = "free"
    STARTER = "starter"
    PROFESSIONAL = "professional"
    CHAMBERS = "chambers"
    ENTERPRISE = "enterprise"


class SubscriptionStatus(str, Enum):
    FREE = "free"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ActionKey(str, Enum):
    QUERY = "query"
    CREATE_LEGAL_MATTER = "create_legal_matter"
    GENERATE_HEARING_PACKET = "generate_hearing_packet"
    EXTRACT_LEGAL_OBLIGATIONS = "extract_legal_obligations"
    EXPORT_MATTER_PACKET = "export_matter_packet"
    UPLOAD_DOCUMENT = "upload_document"
    PUBLISH_CUSTOM_TOOL = "publish_custom_tool"
    CREATE_KB_ENTRY = "create_kb_entry"
    LINK_MATTER_DOCUMENT = "link_matter_document"


class GrantType(str, Enum):
    TRIAL = "trial"
    BETA = "beta"
    FOUNDING = "founding"
    COUPON = "coupon"
    SUPPORT = "support"
