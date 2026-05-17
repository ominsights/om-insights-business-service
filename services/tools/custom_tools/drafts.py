"""Custom-tool draft lifecycle.

Drafts are Business Service-owned authoring state. Publishing is the only step
that crosses into the MCP runtime catalog, and that handoff stays behind the
registry port owned by the facade.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from shared_layer.logging import StructuredLogger

from exceptions import CustomToolNameConflictException
from services.tools.custom_tools.errors import CustomToolValidationError
from services.tools.custom_tools.serializers import clean_payload, draft_to_response

logger = StructuredLogger.get_logger("business-service")


class CustomToolDraftsMixin:
    """Draft CRUD, validation, and publish workflow."""

    def create_draft(
        self, business_id: str, user_id: str, payload: dict[str, Any], source_tool_id: str | None = None
    ) -> dict[str, Any]:
        if source_tool_id:
            existing = self._repo.find_custom_by_id_and_business(source_tool_id, business_id)
            if not existing:
                raise ValueError("Source custom tool not found or not owned by your business")

        clean = clean_payload(payload)
        validation = self._validator.validate(clean)
        now = datetime.now(timezone.utc)
        draft_id = f"ctdraft_{business_id}_{uuid4().hex[:12]}"
        doc = {
            "_id": draft_id,
            "business_id": business_id,
            "user_id": user_id,
            "source_tool_id": source_tool_id,
            "payload": clean,
            "validation": validation.model_dump(),
            "status": "draft",
            "published_tool_id": None,
            "created_at": now,
            "updated_at": now,
            "published_at": None,
        }
        self._draft_repo.insert(doc)
        logger.info("Custom tool draft created", business_id=business_id, user_id=user_id, draft_id=draft_id)
        return draft_to_response(doc)

    def list_drafts(self, business_id: str) -> list[dict[str, Any]]:
        return [draft_to_response(doc) for doc in self._draft_repo.find_by_business(business_id)]

    def get_draft(self, draft_id: str, business_id: str) -> dict[str, Any] | None:
        doc = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        return draft_to_response(doc) if doc else None

    def update_draft(self, draft_id: str, business_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        existing = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        if not existing:
            return None

        clean = clean_payload(payload)
        validation = self._validator.validate(clean)
        fields = {
            "payload": clean,
            "validation": validation.model_dump(),
            "status": "draft",
            "updated_at": datetime.now(timezone.utc),
        }
        self._draft_repo.update_fields(draft_id, business_id, fields)
        updated = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        return draft_to_response(updated) if updated else None

    def validate_draft(self, draft_id: str, business_id: str) -> dict[str, Any] | None:
        existing = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        if not existing:
            return None
        validation = self._validator.validate(existing.get("payload") or {})
        self._draft_repo.update_fields(
            draft_id,
            business_id,
            {"validation": validation.model_dump(), "updated_at": datetime.now(timezone.utc)},
        )
        return validation.model_dump()

    def publish_draft(
        self, draft_id: str, business_id: str, user_id: str, vertical: str, business_plan: str | None = None
    ) -> dict[str, Any]:
        draft = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        if not draft:
            raise ValueError("Custom tool draft not found")

        if draft.get("status") == "published":
            published_tool_id = draft.get("published_tool_id")
            if not published_tool_id:
                raise ValueError("Published custom tool draft is missing published_tool_id")
            existing_tool = self.get_tool(published_tool_id, business_id)
            if not existing_tool:
                raise ValueError("Published custom tool is missing from MCP catalog")
            logger.info(
                "Custom tool draft publish replayed; returning existing tool",
                business_id=business_id,
                draft_id=draft_id,
                tool_id=published_tool_id,
            )
            return existing_tool

        payload = draft.get("payload") or {}
        validation = self._validator.validate(payload)
        if not validation.ready_to_publish:
            self._draft_repo.update_fields(
                draft_id,
                business_id,
                {"validation": validation.model_dump(), "updated_at": datetime.now(timezone.utc)},
            )
            raise CustomToolValidationError("Custom tool is not ready to publish", validation)

        source_tool_id = draft.get("source_tool_id")
        if source_tool_id:
            existing = self._repo.find_custom_by_id_and_business(source_tool_id, business_id)
            if not existing:
                raise ValueError("Source custom tool not found or not owned by your business")
            doc = self._compiler.compile_update(existing_doc=existing, payload=payload, vertical=vertical)
            self._publisher.publish_update(source_tool_id, doc)
            published_tool_id = source_tool_id
            event_type = "custom_tool.updated"
        else:
            self._enforce_limit(business_id, business_plan)
            slug = self._compiler.slugify(payload["name"])
            if not slug:
                raise CustomToolNameConflictException(business_id=business_id, tool_name=payload["name"])
            tool_id = f"custom_{business_id}_{slug}"
            if self._repo.exists(tool_id):
                raise CustomToolNameConflictException(business_id=business_id, tool_name=payload["name"])
            doc = self._compiler.compile_new(
                business_id=business_id,
                user_id=user_id,
                vertical=vertical,
                slug=slug,
                payload=payload,
            )
            self._publisher.publish_new(doc)
            published_tool_id = doc["_id"]
            self._record_custom_tool_delta(
                business_id=business_id,
                tool_id=published_tool_id,
                delta=1,
                source="custom_tool_publish_draft",
            )
            event_type = "custom_tool.published"

        now = datetime.now(timezone.utc)
        self._draft_repo.update_fields(
            draft_id,
            business_id,
            {
                "validation": validation.model_dump(),
                "status": "published",
                "published_tool_id": published_tool_id,
                "published_at": now,
                "updated_at": now,
            },
        )
        self._record_custom_tool_event(
            event_type=event_type,
            business_id=business_id,
            tool_id=published_tool_id,
            source="custom_tool_publish_draft",
            idempotency_key=f"custom_tool_publish_draft:{draft_id}:{published_tool_id}",
            payload={"draft_id": draft_id, "vertical": vertical},
        )
        self._invalidate_mcp_cache(business_id, tool_id=published_tool_id, action="publish_draft")
        logger.info(
            "Custom tool draft published", business_id=business_id, draft_id=draft_id, tool_id=published_tool_id
        )
        return self.get_tool(published_tool_id, business_id) or {}

    def delete_draft(self, draft_id: str, business_id: str) -> bool:
        return self._draft_repo.delete(draft_id, business_id)
