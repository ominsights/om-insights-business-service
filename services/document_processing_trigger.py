# services/document_processing_trigger.py
"""
Document Processing Trigger.

Prod:  BS → SQS message → Router Lambda → Worker Lambda
Local: BS → POST http://localhost:8002/process → FP's FastAPI

BS only knows the URL. Zero knowledge of FP internals.
"""
import threading
from typing import Dict, Any

import httpx

from shared_layer.logging import StructuredLogger
from config.settings import get_settings

logger = StructuredLogger.get_logger("document-processing-trigger")

_FP_URL = "http://localhost:8002/process"


def trigger_document_processing(document_meta: Dict[str, Any]) -> None:
    """Trigger document processing via HTTP (local) or SQS (prod)."""
    settings = get_settings()

    if settings.is_production:
        # TODO: send SQS message
        logger.info("SQS trigger not implemented yet", document_id=document_meta["document_id"])
        return

    def _call_fp():
        try:
            payload = {
                "document_id": document_meta["document_id"],
                "user_id": document_meta["user_id"],
                "business_id": document_meta["business_id"],
                "filename": document_meta["filename"],
                "mime_type": document_meta["mime_type"],
                "s3_bucket": document_meta.get("s3_bucket", "local"),
                "s3_key": document_meta["storage_key"],
                "file_size": document_meta["file_size"],
                "vertical": document_meta.get("vertical", "legal"),
            }

            resp = httpx.post(_FP_URL, json=payload, timeout=300)

            if resp.status_code == 200:
                logger.info(
                    "FP processing complete",
                    component="DocumentProcessingTrigger",
                    document_id=document_meta["document_id"],
                    result=resp.json(),
                )
            else:
                logger.error(
                    "FP returned error",
                    component="DocumentProcessingTrigger",
                    document_id=document_meta["document_id"],
                    status=resp.status_code,
                    body=resp.text[:300],
                )

        except httpx.ConnectError:
            logger.error(
                "FP service not running — start it on port 8002",
                component="DocumentProcessingTrigger",
                document_id=document_meta["document_id"],
            )
        except Exception as e:
            logger.error(
                "FP trigger failed",
                component="DocumentProcessingTrigger",
                document_id=document_meta["document_id"],
                error=str(e),
            )

    thread = threading.Thread(target=_call_fp, daemon=True)
    thread.start()

    logger.info(
        "Document processing triggered (background)",
        component="DocumentProcessingTrigger",
        document_id=document_meta["document_id"],
    )
