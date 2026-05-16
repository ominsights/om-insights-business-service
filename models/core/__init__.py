"""Core model helpers shared across product surfaces.

This package holds tiny contracts that many product surfaces can share, such as
standard error/health responses and content provenance. If a model names a
specific feature, tenant workflow, or vertical, put it in that feature package
instead of `core`.
"""

from models.core.provenance import ContentProvenance
from models.core.responses import ErrorResponse, HealthResponse

__all__ = ["ContentProvenance", "ErrorResponse", "HealthResponse"]
