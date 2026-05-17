"""Knowledge Base models.

``entities`` holds KB taxonomy and response entities; ``schemas`` holds
browser/CE request DTOs used by the KB API surface.

KB models describe owner-written context entries and internal CE resolve/usage
contracts. They are not document chunks, vector-store rows, or vertical matter
records.
"""

from shared_layer.model.kb_contracts import StyleExtractionRequest

from models.knowledge_base.entities import KBEntryResponse, KBEntryStatus, KBEntryType, KBScope
from models.knowledge_base.schemas import (
    CreateKBEntryRequest,
    KBEntryListResponse,
    KBResolveRequest,
    KBResolveResponse,
    KBStatsResponse,
    KBTrackUsageRequest,
    UpdateKBEntryRequest,
)

__all__ = [
    "KBEntryType",
    "KBEntryStatus",
    "KBScope",
    "KBEntryResponse",
    "CreateKBEntryRequest",
    "UpdateKBEntryRequest",
    "KBResolveRequest",
    "KBResolveResponse",
    "KBTrackUsageRequest",
    "KBEntryListResponse",
    "KBStatsResponse",
    "StyleExtractionRequest",
]
