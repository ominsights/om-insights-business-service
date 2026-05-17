"""Owner-workspace FastAPI dependencies.

Service providers used by `/v1/businesses/*`, `/v1/sessions*`, and `/v1/query*`
live here beside the owner-workspace route modules. Construction still belongs to the
singleton container; these functions are only FastAPI dependency hooks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import Depends, HTTPException, status

from api.v1.auth.dependencies import get_current_user
from container import get_container

if TYPE_CHECKING:
    from services.ask_ai.ask_ai_proxy_service import AskAiProxyService
    from services.business_profile.profile_service import ProfileService
    from services.chat_sessions.chat_session_service import ChatSessionService
    from services.documents.document_service import DocumentService
    from services.documents.processing_trigger import DocumentProcessingTriggerService
    from services.documents.project_service import ProjectService
    from services.identity.registration_service import RegistrationService
    from services.knowledge_base.knowledge_base_service import KnowledgeBaseService
    from services.tools.custom_tool_service import CustomToolService
    from services.tools.tool_catalog_service import ToolCatalogService
    from services.tools.tool_config_service import ToolConfigService
    from services.tools.tool_request_service import ToolRequestService


@dataclass(frozen=True)
class BusinessOwnerContext:
    """Trusted auth context for routes under `/v1/businesses/me/*`."""

    business_id: str
    user_id: str | None
    user_role: str
    user: dict[str, Any]


def get_business_owner(
    current_user: dict[str, Any] = Depends(get_current_user),
) -> BusinessOwnerContext:
    """Return the current business owner context or raise the shared 404 shape."""
    business_id = str(current_user.get("business_id") or "").strip()
    if not business_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NO_BUSINESS", "message": "Register a business first"},
        )
    return BusinessOwnerContext(
        business_id=business_id,
        user_id=current_user.get("sub") or current_user.get("user_id") or current_user.get("id"),
        user_role=current_user.get("role") or "owner",
        user=current_user,
    )


def get_registration_service() -> "RegistrationService":
    return get_container().registration_service


def get_profile_service() -> "ProfileService":
    return get_container().profile_service


def get_tool_config_service() -> "ToolConfigService":
    return get_container().tool_config_service


def get_tool_request_service() -> "ToolRequestService":
    return get_container().tool_request_service


def get_document_service() -> "DocumentService":
    return get_container().document_service


def get_document_processing_trigger_service() -> "DocumentProcessingTriggerService":
    return get_container().document_processing_trigger_service


def get_project_service() -> "ProjectService":
    return get_container().project_service


def get_custom_tool_service() -> "CustomToolService":
    return get_container().custom_tool_service


def get_knowledge_base_service() -> "KnowledgeBaseService":
    return get_container().knowledge_base_service


def get_tool_catalog_service() -> "ToolCatalogService":
    return get_container().tool_catalog_service


def get_chat_session_service() -> "ChatSessionService":
    return get_container().chat_session_service


def get_ask_ai_proxy_service() -> "AskAiProxyService":
    return get_container().ask_ai_proxy_service
