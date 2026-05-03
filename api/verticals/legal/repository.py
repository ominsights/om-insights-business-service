"""MongoDB repository for legal matters."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument

from shared_layer.adapters.mongodb_adapter import MongoDBAdapter

from .models import CreateLegalMatterRequest, LegalMatterResponse, UpdateLegalMatterRequest


MISSING_NEXT_DATE_SORT = "9999-12-31"


class LegalMatterRepository:
    """Persistence boundary for legal matters."""

    COLLECTION_NAME = "vertical_legal_matters"

    def __init__(self, mongodb: MongoDBAdapter):
        self.mongodb = mongodb
        self._indexes_ready = False

    @property
    def collection(self):
        return self.mongodb.db[self.COLLECTION_NAME]

    def _ensure_indexes(self) -> None:
        if self._indexes_ready:
            return

        indexes = [
            {
                "keys": [
                    ("business_id", 1),
                    ("is_active", 1),
                    ("next_date_sort", 1),
                    ("updated_at", -1),
                ],
                "unique": False,
            },
            {
                "keys": [("business_id", 1), ("is_active", 1), ("status", 1)],
                "unique": False,
            },
            {"keys": [("matter_id", 1)], "unique": True},
        ]
        self.mongodb.ensure_collection_exists(self.COLLECTION_NAME, indexes)
        self._indexes_ready = True

    def create(self, business_id: str, payload: CreateLegalMatterRequest) -> dict[str, Any]:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        matter_id = str(uuid4())
        matter = {
            "_id": matter_id,
            "matter_id": matter_id,
            "business_id": business_id,
            **self._serialize_payload(payload.model_dump(mode="json")),
            "next_date_source": "manual",
            "last_verified_at": None,
            "is_active": True,
            "created_at": now,
            "updated_at": now,
            "deleted_at": None,
        }
        matter["next_date_sort"] = self._next_date_sort_value(matter.get("next_date"))

        self.collection.insert_one(matter)
        return self._to_response_doc(matter)

    def list(
        self,
        business_id: str,
        *,
        status: str | None,
        query_text: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[dict[str, Any]], int]:
        self._ensure_indexes()

        query: dict[str, Any] = {"business_id": business_id, "is_active": True}
        if status:
            query["status"] = status
        if query_text:
            query["$or"] = self._search_clauses(query_text)

        skip = max(page - 1, 0) * page_size
        total = self.collection.count_documents(query)
        cursor = (
            self.collection.find(query)
            .sort([("next_date_sort", 1), ("updated_at", -1)])
            .skip(skip)
            .limit(page_size)
        )
        matters = [self._to_response_doc(matter) for matter in cursor]
        return matters, total

    def find_by_id(self, business_id: str, matter_id: str) -> dict[str, Any] | None:
        self._ensure_indexes()

        matter = self.collection.find_one(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True}
        )
        if not matter:
            return None
        return self._to_response_doc(matter)

    def update(
        self,
        business_id: str,
        matter_id: str,
        payload: UpdateLegalMatterRequest,
    ) -> dict[str, Any] | None:
        self._ensure_indexes()

        updates = self._serialize_payload(payload.model_dump(exclude_unset=True, mode="json"))
        updates["updated_at"] = datetime.now(timezone.utc)
        if "next_date" in updates:
            updates["next_date_sort"] = self._next_date_sort_value(updates.get("next_date"))

        result = self.collection.find_one_and_update(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": updates},
            return_document=ReturnDocument.AFTER,
        )
        if not result:
            return None
        return self._to_response_doc(result)

    def soft_delete(self, business_id: str, matter_id: str) -> bool:
        self._ensure_indexes()

        now = datetime.now(timezone.utc)
        result = self.collection.update_one(
            {"business_id": business_id, "matter_id": matter_id, "is_active": True},
            {"$set": {"is_active": False, "updated_at": now, "deleted_at": now}},
        )
        return result.modified_count == 1

    def _serialize_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        serialized: dict[str, Any] = {}
        for key, value in payload.items():
            if isinstance(value, date):
                serialized[key] = value.isoformat()
            elif isinstance(value, list):
                serialized[key] = list(value)
            else:
                serialized[key] = value
        return serialized

    def _search_clauses(self, query_text: str) -> list[dict[str, Any]]:
        escaped = re.escape(query_text.strip())
        regex = {"$regex": escaped, "$options": "i"}
        return [
            {"title": regex},
            {"client_name": regex},
            {"opponent_name": regex},
            {"case_number": regex},
            {"cnr_number": regex},
            {"case_type": regex},
            {"court_name": regex},
        ]

    def _next_date_sort_value(self, next_date: str | None) -> str:
        return next_date or MISSING_NEXT_DATE_SORT

    def _to_response_doc(self, matter: dict[str, Any]) -> dict[str, Any]:
        response = dict(matter)
        response.pop("_id", None)
        response.pop("next_date_sort", None)
        response.pop("deleted_at", None)
        return LegalMatterResponse.model_validate(response).model_dump(mode="json")
