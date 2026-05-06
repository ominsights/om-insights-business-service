"""
FastAPI dependency providers.

Thin wrappers over the unified Container.
Each function returns a service instance for use with Depends().
"""

from container import get_container
from shared_layer.adapters.mongodb_adapter import MongoDBAdapter  # Legacy test patch target.


def get_registration_service():
	return get_container().registration_service


def get_profile_service():
	return get_container().profile_service


def get_status_service():
	return get_container().status_service


def get_tool_service():
	return get_container().tool_service


def get_tool_request_service():
	return get_container().tool_request_service


def get_document_service():
	return get_container().document_service


def get_project_service():
	return get_container().project_service


def get_custom_tool_service():
	return get_container().custom_tool_service


def get_knowledge_base_service():
	return get_container().knowledge_base_service


def get_tool_catalog_service():
	return get_container().tool_catalog_service


def get_chat_session_service():
	return get_container().chat_session_service
