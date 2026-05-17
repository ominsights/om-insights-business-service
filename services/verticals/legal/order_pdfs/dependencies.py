"""Provider court-order PDF download orchestration for legal matters."""
# ruff: noqa: F401

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from shared_layer.logging import StructuredLogger

from models.verticals.legal import (
    LegalMatterDocumentLink,
    LegalMatterDocumentRole,
    LegalOrderPdfStatus,
)
from repositories.verticals.legal import (
    LegalActionLedgerRepository,
    LegalMatterRepository,
    LegalTimelineRepository,
)
from services.common.observability import log_fingerprint, safe_filename_fields
from services.verticals.legal.config import LegalVerticalSettings
from services.verticals.legal.policies.provider_identity import (
    provider_filename_key,
    strip_cnr_filename_prefix,
)

logger = StructuredLogger.get_logger("business-service")

ORDER_PDF_SQS_MESSAGE_SCHEMA_VERSION = "1.0.0"
ORDER_PDF_SQS_MESSAGE_SHAPE: dict[str, Any] = {
    "schema_version": "1.0.0",
    "action": "download_legal_order_pdf",
    "business_id": "<business_id>",
    "matter_id": "<matter_id>",
    "project_id": "<project_id>",
    "order_id": "<provider_order_id>",
    "order_date": "<YYYY-MM-DD>",
    "filename": "<provider_order_filename.pdf>",
    "order_url": "<provider_presigned_pdf_url_or_null>",
    "user_id": "<requesting_user_id_or_null>",
    "order_md_endpoint": "/api/partner/case/<cnr>/order-md/<filename>",
    "metadata": {
        "document_type": "court_order",
        "matter_id": "<matter_id>",
        "project_id": "<project_id>",
        "source": "provider_auto_download",
    },
    "idempotency_key": "legal-order-pdf:<business_id>:<project_id>:<order_id>",
}

# Internal workflow slices intentionally import private helpers from here.
__all__ = [name for name in globals() if not name.startswith("__")]
