"""Repository for Business Service-owned custom tool drafts."""

from typing import Any, Dict, List, Optional

from pymongo.collection import Collection
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter
from shared_layer.logging import StructuredLogger
from shared_layer.repositories import safe_create_index

logger = StructuredLogger.get_logger("business-service")

_DRAFTS_COLLECTION = "custom_tool_drafts"


class CustomToolDraftRepository:
    """CRUD for incomplete custom tool drafts scoped by business."""

    def __init__(self, mongodb: MongoDBAdapter):
        self._mongodb = mongodb
        self._collection: Collection = mongodb.db[_DRAFTS_COLLECTION]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        if not getattr(self._mongodb, "auto_create_indexes", True):
            return
        try:
            safe_create_index(self._collection, [("business_id", 1), ("updated_at", -1)])
            safe_create_index(self._collection, [("business_id", 1), ("source_tool_id", 1)], sparse=True)
            logger.info("Custom tool draft indexes ensured")
        except Exception as exc:
            logger.warning(f"Could not create custom tool draft indexes: {exc}")

    def insert(self, doc: Dict[str, Any]) -> None:
        self._collection.insert_one(doc)

    def find_by_business(self, business_id: str) -> List[Dict[str, Any]]:
        return list(self._collection.find({"business_id": business_id}).sort("updated_at", -1))

    def find_by_id_and_business(self, draft_id: str, business_id: str) -> Optional[Dict[str, Any]]:
        return self._collection.find_one({"_id": draft_id, "business_id": business_id})

    def update_fields(self, draft_id: str, business_id: str, fields: Dict[str, Any]) -> bool:
        result = self._collection.update_one(
            {"_id": draft_id, "business_id": business_id},
            {"$set": fields},
        )
        return result.matched_count > 0

    def delete(self, draft_id: str, business_id: str) -> bool:
        result = self._collection.delete_one({"_id": draft_id, "business_id": business_id})
        return result.deleted_count > 0
