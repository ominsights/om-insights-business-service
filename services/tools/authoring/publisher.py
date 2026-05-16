"""Publisher for validated custom tools."""

from typing import Any, Dict

from repositories.custom_tool_repository import CustomToolRepository


class CustomToolPublisher:
    """Write compiled tools to the MCP catalog repository."""

    def __init__(self, repo: CustomToolRepository):
        self._repo = repo

    def publish_new(self, doc: Dict[str, Any]) -> None:
        self._repo.insert(doc)

    def publish_update(self, tool_id: str, doc: Dict[str, Any]) -> None:
        update_doc = dict(doc)
        update_doc.pop("_id", None)
        self._repo.update_fields(tool_id, update_doc, business_id=doc.get("business_id"))
