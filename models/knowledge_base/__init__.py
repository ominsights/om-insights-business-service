"""Knowledge Base models.

``entities`` holds KB taxonomy and response entities; ``schemas`` holds
browser/CE request DTOs used by the KB API surface.
"""

from models.knowledge_base.entities import KBEntryResponse, KBEntryStatus, KBEntryType, KBScope
from models.knowledge_base.schemas import (
	CreateKBEntryRequest,
	KBEntryListResponse,
	KBResolveRequest,
	KBResolveResponse,
	KBStatsResponse,
	KBTrackUsageRequest,
	StyleExtractionRequest,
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
