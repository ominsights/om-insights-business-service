"""Outbound project workspace ports used by vertical workflows."""

from __future__ import annotations

from typing import Any, Protocol


class ProjectWorkspacePort(Protocol):
    """Project/workspace operations needed by vertical services."""

    def create_project(
        self,
        business_id: str,
        name: str,
        description: str = "",
        tags: list[str] | None = None,
        is_default: bool = False,
    ) -> dict[str, Any]:
        """Create a project and return its metadata."""

    def delete_project(self, project_id: str, business_id: str) -> bool:
        """Delete a project and cascade its documents through the document port."""
