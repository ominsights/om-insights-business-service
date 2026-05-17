"""Custom Tool Service.

Business Service owns the custom-tool control plane:

Draft -> Validate -> Compile -> Publish -> Enable

Only validated, compiled tools are written into ``mcp-server.tools``. CE and
MCP continue to use the standard runtime path.
"""

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import uuid4

from shared_layer.logging import StructuredLogger

from config.settings import Settings
from exceptions import CustomToolLimitExceededException, CustomToolNameConflictException
from models.tools.custom_tools import CustomToolValidationResult
from repositories.tools import CustomToolDraftRepository
from services.business_mode.ports import ResourceCounterPort
from services.common.outbox_service import OutboxService
from services.tools.authoring import (
    CustomToolCompiler,
    CustomToolPublisher,
    ToolQualityValidator,
)
from services.tools.ports import CustomToolRegistryPort

logger = StructuredLogger.get_logger("business-service")


class CustomToolValidationError(ValueError):
    """Raised when a draft or published tool fails the quality gate."""

    def __init__(self, message: str, validation: CustomToolValidationResult):
        super().__init__(message)
        self.validation = validation


class CustomToolService:
    """Facade for custom tool drafts and published tool lifecycle."""

    def __init__(
        self,
        repo: CustomToolRegistryPort,
        draft_repo: CustomToolDraftRepository,
        settings: Settings,
        mcp_server_url: str = "http://localhost:8001",
        mcp_server_adapter=None,
        resource_counter_service: ResourceCounterPort | None = None,
        outbox_service: OutboxService | None = None,
    ):
        self._repo = repo
        self._draft_repo = draft_repo
        self._settings = settings
        self._mcp_server_url = mcp_server_url
        self._mcp_server_adapter = mcp_server_adapter
        self._resource_counter_service = resource_counter_service
        self._outbox_service = outbox_service
        self._validator = ToolQualityValidator()
        self._compiler = CustomToolCompiler()
        self._publisher = CustomToolPublisher(repo)

    # ── Public helpers ────────────────────────────────────────────────

    def get_categories(self) -> list[str]:
        return ["search", "analysis", "generation", "lookup", "info"]

    def get_tool_limit(self, business_plan: Optional[str]) -> Optional[int]:
        """Resolve the plan-specific custom-tool limit for this service.

        Settings owns raw configured limits; CustomToolService owns how those
        limits apply to business plans so plan behavior stays out of config.
        """
        normalized = (business_plan or "").strip().lower()
        if normalized == "enterprise":
            return self._settings.custom_tool_limit_enterprise
        if normalized in {"professional", "pro"}:
            return self._settings.custom_tool_limit_pro
        return self._settings.custom_tool_limit_free

    # ── Draft lifecycle ────────────────────────────────────────────────

    def create_draft(
        self, business_id: str, user_id: str, payload: Dict[str, Any], source_tool_id: Optional[str] = None
    ) -> dict:
        if source_tool_id:
            existing = self._repo.find_custom_by_id_and_business(source_tool_id, business_id)
            if not existing:
                raise ValueError("Source custom tool not found or not owned by your business")

        clean_payload = self._clean_payload(payload)
        validation = self._validator.validate(clean_payload)
        now = datetime.now(timezone.utc)
        draft_id = f"ctdraft_{business_id}_{uuid4().hex[:12]}"
        doc = {
            "_id": draft_id,
            "business_id": business_id,
            "user_id": user_id,
            "source_tool_id": source_tool_id,
            "payload": clean_payload,
            "validation": validation.model_dump(),
            "status": "draft",
            "published_tool_id": None,
            "created_at": now,
            "updated_at": now,
            "published_at": None,
        }
        self._draft_repo.insert(doc)
        logger.info("Custom tool draft created", business_id=business_id, user_id=user_id, draft_id=draft_id)
        return self._draft_to_response(doc)

    def list_drafts(self, business_id: str) -> list[dict]:
        return [self._draft_to_response(doc) for doc in self._draft_repo.find_by_business(business_id)]

    def get_draft(self, draft_id: str, business_id: str) -> Optional[dict]:
        doc = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        return self._draft_to_response(doc) if doc else None

    def update_draft(self, draft_id: str, business_id: str, payload: Dict[str, Any]) -> Optional[dict]:
        existing = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        if not existing:
            return None

        clean_payload = self._clean_payload(payload)
        validation = self._validator.validate(clean_payload)
        fields = {
            "payload": clean_payload,
            "validation": validation.model_dump(),
            "status": "draft",
            "updated_at": datetime.now(timezone.utc),
        }
        self._draft_repo.update_fields(draft_id, business_id, fields)
        updated = self._draft_repo.find_by_id_and_business(draft_id, business_id)
        return self._draft_to_response(updated) if updated else None

    def validate_draft(self, draft_id: str, business_id: str) -> Optional[dict]:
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
        self, draft_id: str, business_id: str, user_id: str, vertical: str, business_plan: Optional[str] = None
    ) -> dict:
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

    # ── Published tool lifecycle ───────────────────────────────────────

    def create_tool(
        self, business_id: str, user_id: str, vertical: str, data: Dict[str, Any], business_plan: Optional[str] = None
    ) -> dict:
        """Compatibility create path: validate and publish directly."""
        payload = self._clean_payload(data)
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
        return self._doc_to_response(doc)

    def list_tools(self, business_id: str) -> list[dict]:
        return [self._doc_to_response(doc) for doc in self._repo.find_by_business(business_id)]

    def get_tool(self, tool_id: str, business_id: str) -> Optional[dict]:
        doc = self._repo.find_by_id_and_business(tool_id, business_id)
        return self._doc_to_response(doc) if doc else None

    def update_tool(
        self, tool_id: str, business_id: str, data: Dict[str, Any], vertical: Optional[str] = None
    ) -> Optional[dict]:
        existing = self._repo.find_custom_by_id_and_business(tool_id, business_id)
        if not existing:
            return None
        payload = self._doc_to_payload(existing)
        payload.update(self._clean_payload(data, apply_defaults=False))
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
    ) -> Optional[dict]:
        doc = self._repo.find_custom_by_id_and_business(tool_id, business_id)
        if not doc:
            return None

        new_enabled = not doc.get("enabled", False)
        if new_enabled:
            if doc.get("disabled_by_plan") and not allow_plan_disabled_enable:
                raise PermissionError("This custom tool is disabled by your current plan.")
            payload = self._doc_to_payload(doc)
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
        return self._doc_to_response(updated) if updated else None

    # ── Internal helpers ──────────────────────────────────────────────

    def _enforce_limit(self, business_id: str, business_plan: Optional[str]) -> None:
        count = self._repo.count_by_business(business_id)
        max_tools = self.get_tool_limit(business_plan)
        if max_tools is not None and count >= max_tools:
            raise CustomToolLimitExceededException(business_id=business_id, max_tools=max_tools)

    def _invalidate_mcp_cache(
        self, business_id: str, *, tool_id: Optional[str] = None, action: str = "custom_tool_change"
    ) -> None:
        if not self._mcp_server_adapter:
            logger.warning(
                "Skipping MCP cache invalidation — McpServerAdapter missing",
                business_id=business_id,
                tool_id=tool_id,
                action=action,
            )
            return
        self._mcp_server_adapter.invalidate_tool_cache(business_id, tool_id=tool_id, action=action)

    def _record_custom_tool_delta(
        self,
        *,
        business_id: str,
        tool_id: str,
        delta: int,
        source: str,
    ) -> None:
        if not self._resource_counter_service:
            return
        self._resource_counter_service.record_delta(
            business_id=business_id,
            resource="custom_tools",
            delta=delta,
            source=source,
            idempotency_key=f"{source}:{tool_id}",
            metadata={"tool_id": tool_id},
        )

    def _record_custom_tool_event(
        self,
        *,
        event_type: str,
        business_id: str,
        tool_id: str,
        source: str,
        idempotency_key: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Stage custom-tool facts for the future MCP event/API boundary."""
        if not self._outbox_service:
            return
        try:
            self._outbox_service.record_event(
                event_type=event_type,
                aggregate_type="custom_tool",
                aggregate_id=tool_id,
                business_id=business_id,
                source=source,
                idempotency_key=idempotency_key or f"{source}:{tool_id}",
                payload={"tool_id": tool_id, **(payload or {})},
            )
        except Exception as exc:
            logger.warning(
                "Custom tool outbox event failed open",
                business_id=business_id,
                tool_id=tool_id,
                event_type=event_type,
                error=str(exc),
            )

    @staticmethod
    def _clean_payload(data: Dict[str, Any], *, apply_defaults: bool = True) -> Dict[str, Any]:
        cleaned: Dict[str, Any] = {}
        for key, value in (data or {}).items():
            if value is None:
                continue
            if isinstance(value, str):
                cleaned[key] = value.strip()
            elif isinstance(value, list):
                cleaned[key] = [str(item).strip() for item in value if str(item).strip()]
            else:
                cleaned[key] = value
        if apply_defaults:
            cleaned.setdefault("tags", [])
            cleaned.setdefault("usage_examples", [])
            cleaned.setdefault("output_format_hint", "auto")
            cleaned.setdefault("use_document_context", False)
            cleaned.setdefault("model", "gpt-4.1-mini")
            cleaned.setdefault("temperature", 0.3)
            cleaned.setdefault("max_tokens", 4000)
        return cleaned

    @staticmethod
    def _draft_to_response(doc: Optional[dict]) -> dict:
        if not doc:
            return {}
        return {
            "draft_id": doc.get("_id", ""),
            "business_id": doc.get("business_id", ""),
            "user_id": doc.get("user_id", ""),
            "payload": doc.get("payload", {}),
            "validation": doc.get("validation", {}),
            "status": doc.get("status", "draft"),
            "source_tool_id": doc.get("source_tool_id"),
            "published_tool_id": doc.get("published_tool_id"),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "published_at": doc.get("published_at"),
        }

    @staticmethod
    def _doc_to_payload(doc: dict) -> Dict[str, Any]:
        impl = doc.get("implementation", {})
        return {
            "name": doc.get("name", ""),
            "description": doc.get("description", ""),
            "short_description": doc.get("short_description", ""),
            "category": doc.get("category", "analysis"),
            "tags": doc.get("tags", []),
            "icon": doc.get("icon", ""),
            "usage_examples": doc.get("usage_examples", []),
            "selection_hint": doc.get("selection_hint", ""),
            "user_instruction": doc.get("user_instruction", ""),
            "similar_tools_note": doc.get("similar_tools_note", ""),
            "output_format_hint": doc.get("output_format_hint", "auto"),
            "success_criteria": doc.get("success_criteria", ""),
            "use_document_context": doc.get(
                "use_document_context",
                "evidence_chunks" in (doc.get("requires") or []),
            ),
            "system_prompt": impl.get("system_prompt", ""),
            "model": impl.get("model", "gpt-4.1-mini"),
            "temperature": impl.get("temperature", 0.3),
            "max_tokens": impl.get("max_tokens", 4000),
        }

    @staticmethod
    def _doc_to_response(doc: dict) -> dict:
        impl = doc.get("implementation", {})
        return {
            "tool_id": doc.get("_id", ""),
            "name": doc.get("name", ""),
            "slug": doc.get("slug", ""),
            "description": doc.get("description", ""),
            "short_description": doc.get("short_description", ""),
            "version": doc.get("version", "1.0.0"),
            "vertical": doc.get("vertical", "all"),
            "category": doc.get("category", ""),
            "tier": doc.get("tier", "free"),
            "tags": doc.get("tags", []),
            "usage_examples": doc.get("usage_examples", []),
            "selection_hint": doc.get("selection_hint", ""),
            "similar_tools_note": doc.get("similar_tools_note", ""),
            "user_instruction": doc.get("user_instruction", ""),
            "use_document_context": doc.get(
                "use_document_context",
                "evidence_chunks" in (doc.get("requires") or []),
            ),
            "output_format_hint": doc.get("output_format_hint", "auto"),
            "success_criteria": doc.get("success_criteria", ""),
            "contract_role": doc.get("contract_role", "consumer"),
            "selection_visibility": doc.get("selection_visibility", "explicit_only"),
            "icon": doc.get("icon", "tool"),
            "display_order": doc.get("display_order", 100),
            "is_featured": doc.get("is_featured", False),
            "available": True,
            "input_schema": doc.get("input_schema", {}),
            "input_contract": doc.get("input_contract", {}),
            "requires": doc.get("requires", []),
            "provides": doc.get("provides", []),
            "output_artifacts": doc.get("output_artifacts", {}),
            "timeout_class": doc.get("timeout_class", "standard"),
            "side_effect": doc.get("side_effect", "read"),
            "implementation_type": doc.get("implementation_type", impl.get("type", "template")),
            "implementation": {
                "type": impl.get("type", "template"),
                "prompt_template": impl.get("prompt_template", ""),
                "model": impl.get("model", "gpt-4.1-mini"),
                "max_tokens": impl.get("max_tokens", 4000),
                "temperature": impl.get("temperature", 0.3),
                "system_prompt": impl.get("system_prompt", ""),
            },
            "enabled": doc.get("enabled", False),
            "disabled_by_plan": doc.get("disabled_by_plan", False),
            "analytics": doc.get("analytics", {}),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "created_by": doc.get("created_by", ""),
            "business_id": doc.get("business_id", ""),
            "source": "custom" if doc.get("created_by") != "system" else "system",
            "authoring": doc.get("authoring"),
        }
