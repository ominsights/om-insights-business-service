"""Custom-tool service errors.

Routes import these from the stable `custom_tool_service` facade today. Keeping
the actual error type here lets draft/published lifecycle slices share it
without reaching back into the facade module.
"""

from __future__ import annotations

from models.tools.custom_tools import CustomToolValidationResult


class CustomToolValidationError(ValueError):
    """Raised when a draft or published tool fails the quality gate."""

    def __init__(self, message: str, validation: CustomToolValidationResult):
        super().__init__(message)
        self.validation = validation
