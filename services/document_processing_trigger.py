# services/document_processing_trigger.py
"""
Document Processing Trigger.

Prod:  BS → SQS message → Router Lambda → Worker Lambda
Local: BS → POST http://localhost:8002/process → FP's FastAPI

BS only knows the URL. Zero knowledge of FP internals.
"""
import json
import threading
from typing import Dict, Any

import boto3
import httpx

from config.settings import get_settings
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("document-processing-trigger")

_FP_URL="http://localhost:8002/process"
_sqs_client = None


def _get_sqs_client():
	"""Lazy load SQS client to reuse connection pool."""
	global _sqs_client
	if _sqs_client is None:
		settings = get_settings()
		_sqs_client = boto3.client("sqs", region_name=settings.aws_region)
	return _sqs_client


def _generate_idempotency_key(document_id: str, action: str) -> str:
	"""Generate SQS FIFO dedup identity for this document-processing action.

	Document identity, not filename/size, is the contract. Users may upload the
	same filename and byte size twice; each Mongo document still needs its own
	worker message.
	"""
	return f"{document_id}:{action}"


def trigger_document_processing(document_meta: Dict[str, Any]) -> None:
	"""Trigger document processing via HTTP (local) or SQS (prod)."""
	settings=get_settings()
	
	if settings.is_production:
		queue_url=settings.document_processing_input_queue_url
		if not queue_url:
			raise RuntimeError("DOCUMENT_PROCESSING_INPUT_QUEUE_URL is required in production")
		action=document_meta.get("action", "parse")
		idempotency_key = _generate_idempotency_key(document_meta["document_id"], action)
		payload={"schema_version": "1.0.0",
				 "action": action, "document_id": document_meta["document_id"],
				 "user_id": document_meta["user_id"], "business_id": document_meta["business_id"],
				 "filename": document_meta["filename"], "mime_type": document_meta["mime_type"],
				 "s3_bucket": document_meta.get("s3_bucket", settings.s3_bucket_name),
				 "s3_key": document_meta["storage_key"], "file_size": document_meta["file_size"],
						 "vertical": document_meta.get("vertical", "all"),
				 "metadata": document_meta.get("metadata"), "processing_mode": document_meta.get("processing_mode", "default"),
				 "idempotency_key": idempotency_key, }
		sqs = _get_sqs_client()
		sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(payload))
		logger.info("Document queued for processing", document_id=document_meta["document_id"], queue_url=queue_url)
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
				"vertical": document_meta.get("vertical", "all"),
				"metadata": document_meta.get("metadata"),
				"processing_mode": document_meta.get("processing_mode", "default"),
			}
			
			resp=httpx.post(_FP_URL, json=payload, timeout=300)
			
			if resp.status_code==200:
				logger.info("FP processing complete", component="DocumentProcessingTrigger",
							document_id=document_meta["document_id"], result=resp.json(), )
			else:
				logger.error("FP returned error", component="DocumentProcessingTrigger",
							 document_id=document_meta["document_id"], status=resp.status_code, body=resp.text[:300], )
		
		except httpx.ConnectError:
			logger.error("FP service not running — start it on port 8002", component="DocumentProcessingTrigger",
						 document_id=document_meta["document_id"], )
		except Exception as e:
			logger.error("FP trigger failed", component="DocumentProcessingTrigger",
						 document_id=document_meta["document_id"], error=str(e), )
	
	thread=threading.Thread(target=_call_fp, daemon=True)
	thread.start()
	
	logger.info("Document processing triggered (background)", component="DocumentProcessingTrigger",
				document_id=document_meta["document_id"], )
