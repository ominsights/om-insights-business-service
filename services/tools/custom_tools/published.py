"""Published custom-tool lifecycle.

Published custom tools are still represented in MCP's runtime catalog today,
but Business Service owns the approval, validation, enable/disable, and plan
capacity workflow around those tools.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from shared_layer.logging import StructuredLogger

from exceptions import CustomToolNameConflictException
from services.tools.custom_tools.errors import CustomToolValidationError
from services.tools.custom_tools.serializers import clean_payload, doc_to_payload, doc_to_response

logger = StructuredLogger.get_logger("business-service")


class PublishedCustomToolsMixin:
    """Create, read, update, delete, and toggle published custom tools."""

    def create_tool(
        self, business_id: str, user_id: str, vertical: str, data: dict[str, Any], business_plan: str | None = None
    ) -> dict[str, Any]:
        """Compatibility create path: validate and publish directly."""
        payload = clean_payload(data)
        validation = self._validator.validate(payload)
        if not validation.ready_to_publish:
            raise CustomToolValidationError("Custom tool is not ready to publish", validation)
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
        self._record_custom_tool_delta(
            business_id=business_id,
            tool_id=doc["_id"],
            delta=1,
            source="custom_tool_create",
        )
        self._record_custom_tool_event(
            event_type="custom_tool.published",
            business_id=business_id,
            tool_id=doc["_id"],
            source="custom_tool_create",
            payload={"vertical": vertical},
        )
        self._invalidate_mcp_cache(business_id, tool_id=doc["_id"], action="create_tool")
        logger.info("Custom tool created", business_id=business_id, user_id=user_id, tool_id=doc["_id"])
        return doc_to_response(doc)

    def list_tools(self, business_id: str) -> list[dict[str, Any]]:
        return [doc_to_response(doc) for doc in self._repo.find_by_business(business_id)]

    def get_tool(self, tool_id: str, business_id: str) -> dict[str, Any] | None:
        doc = self._repo.find_by_id_and_business(tool_id, business_id)
        return doc_to_response(doc) if doc else None

    def update_tool(
        self, tool_id: str, business_id: str, data: dict[str, Any], vertical: str | None = None
    ) -> dict[str, Any] | None:
        existing = self._repo.find_custom_by_id_and_business(tool_id, business_id)
        if not existing:
            return None
        payload = doc_to_payload(existing)
        payload.update(clean_payload(data, apply_defaults=False))
        validation = self._validator.validate(payload)
        if not validation.ready_to_publish:
            raise CustomToolValidationError("Custom tool update does not pass the quality gate", validation)
        doc = self._compiler.compile_update(existing_doc=existing, payload=payload, vertical=vertical)
        self._publisher.publish_update(tool_id, doc)
        self._record_custom_tool_event(
            event_type="custom_tool.updated",
            business_id=business_id,
            tool_id=tool_id,
            source="custom_tool_update",
            idempotency_key=f"custom_tool_update:{tool_id}:{datetime.now(timezone.utc).isoformat()}",
            payload={"vertical": vertical},
        )
        self._invalidate_mcp_cache(business_id, tool_id=tool_id, action="update_tool")
        return self.get_tool(tool_id, business_id)

    def delete_tool(self, tool_id: str, business_id: str) -> bool:
        deleted = self._repo.delete_custom(tool_id, business_id)
        if deleted:
            self._record_custom_tool_delta(
                business_id=business_id,
                tool_id=tool_id,
                delta=-1,
                source="custom_tool_delete",
            )
            self._record_custom_tool_event(
                event_type="custom_tool.deleted",
                business_id=business_id,
                tool_id=tool_id,
                source="custom_tool_delete",
            )
            logger.info("Custom tool deleted", business_id=business_id, tool_id=tool_id)
            self._invalidate_mcp_cache(business_id, tool_id=tool_id, action="delete_tool")
        return deleted

    def toggle_tool(
        self, tool_id: str, business_id: str, *, allow_plan_disabled_enable: bool = False
    ) -> dict[str, Any] | None:
        doc = self._repo.find_custom_by_id_and_business(tool_id, business_id)
        if not doc:
            return None

        new_enabled = not doc.get("enabled", False)
        if new_enabled:
            if doc.get("disabled_by_plan") and not allow_plan_disabled_enable:
                raise PermissionError("This custom tool is disabled by your current plan.")
            payload = doc_to_payload(doc)
            validation = self._validator.validate(payload)
            if not validation.ready_to_publish:
                raise CustomToolValidationError(
                    "Custom tool cannot be enabled until quality issues are fixed", validation
                )

        update_fields = {"enabled": new_enabled, "updated_at": datetime.now(timezone.utc)}
        if new_enabled:
            update_fields["disabled_by_plan"] = False
        self._repo.update_fields(
            tool_id,
            update_fields,
            business_id=business_id,
        )
        self._record_custom_tool_event(
            event_type="custom_tool.toggled",
            business_id=business_id,
            tool_id=tool_id,
            source="custom_tool_toggle",
            idempotency_key=f"custom_tool_toggle:{tool_id}:{datetime.now(timezone.utc).isoformat()}",
            payload={"enabled": new_enabled},
        )
        self._invalidate_mcp_cache(business_id, tool_id=tool_id, action="toggle_tool")
        updated = self._repo.find_by_id_and_business(tool_id, business_id)
        return doc_to_response(updated) if updated else None
