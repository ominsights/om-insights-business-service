"""
Document Service
================

Service for document upload, processing, and management.

Responsibilities:
- Upload documents to S3 (or local storage for dev)
- Create document records in MongoDB
- Track document metadata
- List and delete documents
"""

import os
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any

import boto3
from botocore.exceptions import ClientError

from shared_layer.logging import StructuredLogger
from config.settings import Settings

logger=StructuredLogger.get_logger("business-service")


class DocumentService:
	"""
	Service for document management.
	
	Handles:
	1. Document upload to S3 or local storage
	2. Document metadata in MongoDB
	3. Document listing and deletion
	"""
	
	def __init__(self, mongodb_client, settings: Settings, ):
		"""
		Initialize document service.
		
		Args:
			mongodb_client: MongoDB adapter
			settings: Application settings
		"""
		self._db=mongodb_client
		self._settings=settings
		
		# Initialize S3 client if using S3 storage
		self._s3_client=None
		if settings.file_storage_type=="s3":
			self._s3_client=boto3.client('s3', region_name=settings.aws_region)
		
		# Ensure local upload directory exists
		if settings.file_storage_type=="local":
			os.makedirs(settings.local_upload_dir, exist_ok=True)
	
	def upload_document(self, business_id: str, filename: str, content: bytes, mime_type: str, project_id: Optional[str] = None) -> Dict[str, Any]:
		"""
		Upload a document.
		
		Args:
			business_id: Business ID
			filename: Original filename
			content: File content bytes
			mime_type: MIME type
			project_id: Optional project to associate with
		
		Returns:
			Dict with document_id, filename, url
		"""
		document_id=f"doc_{uuid.uuid4().hex[:12]}"
		
		# Generate storage key
		file_ext=filename.split(".")[-1] if "." in filename else "bin"
		storage_key=f"documents/{business_id}/{document_id}.{file_ext}"
		
		# Upload to storage
		url=self._upload_to_storage(storage_key, content, mime_type)
		
		now = datetime.now(timezone.utc)
		document={"_id": document_id, "document_id": document_id, "business_id": business_id, "filename": filename,
			"storage_key": storage_key, "mime_type": mime_type, "size_bytes": len(content), "url": url,
			"status": "uploaded", "created_at": now, "updated_at": now}
		
		# Only include project_id if provided (no null pollution)
		if project_id:
			document["project_id"] = project_id
		
		# Save to MongoDB
		self._db.insert_one("documents", document)
		
		# Refresh the project's updated_at timestamp
		if project_id:
			self._db.db["projects"].update_one(
				{"project_id": project_id, "business_id": business_id},
				{"$set": {"updated_at": now}}
			)
		
		logger.info("Document uploaded", component="DocumentService", operation="upload_document",
			business_id=business_id, document_id=document_id, filename=filename, size_bytes=len(content))
		
		# Invalidate context engine cache — new document means old cached answers may be stale
		self._invalidate_context_cache(business_id)
		
		return {"document_id": document_id, "filename": filename, "url": url, "size_bytes": len(content), }
	
	def list_documents(self, business_id: str, page: int = 1, page_size: int = 20, ) -> Dict[str, Any]:
		"""
		List documents for a business.
		
		Args:
			business_id: Business ID
			page: Page number
			page_size: Items per page
		
		Returns:
			Dict with documents, total, page, page_size
		"""
		# Query documents
		query={"business_id": business_id}
		
		# Get total count
		all_docs=list(self._db.db["documents"].find(query))
		total=len(all_docs)
		
		# Get page
		skip=(page - 1) * page_size
		cursor=self._db.db["documents"].find(query).sort("created_at", -1).skip(skip).limit(page_size)
		
		documents=[]
		for doc in cursor:
			documents.append({"document_id": doc.get("document_id"), "filename": doc.get("filename"),
				"mime_type": doc.get("mime_type"), "size_bytes": doc.get("size_bytes"), "url": doc.get("url"),
				"status": doc.get("status"), "created_at": doc.get("created_at"), })
		
		return {"documents": documents, "total": total, "page": page, "page_size": page_size}
	
	def get_document(self, document_id: str, business_id: str, ) -> Optional[Dict[str, Any]]:
		"""
		Get document by ID.
		
		Args:
			document_id: Document ID
			business_id: Business ID (for ownership verification)
		
		Returns:
			Document dict if found, None otherwise
		"""
		doc=self._db.find_one("documents", {"document_id": document_id, "business_id": business_id})
		
		if not doc:
			return None
		
		return {"document_id": doc.get("document_id"), "filename": doc.get("filename"),
			"mime_type": doc.get("mime_type"), "size_bytes": doc.get("size_bytes"), "url": doc.get("url"),
			"status": doc.get("status"), "created_at": doc.get("created_at"), }

	def get_parsed_content(self, document_id: str, business_id: str) -> Optional[str]:
		"""
		Get the parsed markdown content for a document from S3/Local storage.
		
		Args:
			document_id: Document ID
			business_id: Business ID
			
		Returns:
			Markdown string if found, None otherwise
		"""
		# First verify document ownership
		doc = self._db.find_one("documents", {"document_id": document_id, "business_id": business_id})
		if not doc:
			return None
			
		# Fetch from storage
		storage_key = f"processed/{business_id}/{document_id}/extracted.md"
		
		try:
			if self._settings.file_storage_type == "s3":
				response = self._s3_client.get_object(Bucket=self._settings.s3_bucket_name, Key=storage_key)
				return response['Body'].read().decode('utf-8')
			else:
				file_path = os.path.join(self._settings.local_upload_dir, storage_key)
				if os.path.exists(file_path):
					with open(file_path, 'r', encoding='utf-8') as f:
						return f.read()
				return None
		except Exception as e:
			logger.warning("Parsed content not found or error reading", component="DocumentService", operation="get_parsed_content", document_id=document_id, error=str(e))
			return None
	
	def delete_document(self, document_id: str, business_id: str, ) -> bool:
		"""
		Delete a document.
		
		Args:
			document_id: Document ID
			business_id: Business ID (for ownership verification)
		
		Returns:
			True if deleted, False if not found
		"""
		# Get document first
		doc=self._db.find_one("documents", {"document_id": document_id, "business_id": business_id})
		
		if not doc:
			return False
		
		# Delete from storage
		storage_key=doc.get("storage_key")
		if storage_key:
			self._delete_from_storage(storage_key)
		
		# Delete from MongoDB
		self._db.delete_one("documents", {"document_id": document_id})
		
		logger.info("Document deleted", component="DocumentService", operation="delete_document",
			business_id=business_id, document_id=document_id)
		
		# Invalidate context engine cache — deleted document means cached answers may reference missing data
		self._invalidate_context_cache(business_id)
		
		return True
	
	def search_documents(self, business_id: str, query: str, limit: int = 10) -> Dict[str, Any]:
		"""
		Search documents by filename for a business.
		
		Args:
			business_id: Business ID
			query: Search query string (matched against filename, case-insensitive)
			limit: Maximum number of results (default 10)
		
		Returns:
			Dict with documents list, total count, and query string
		"""
		import re
		
		# Escape regex special chars in user query to prevent injection
		escaped_query = re.escape(query)
		
		cursor = self._db.db["documents"].find({
			"business_id": business_id,
			"status": {"$in": ["processed", "completed"]},
			"filename": {"$regex": escaped_query, "$options": "i"}
		}).sort("created_at", -1).limit(limit)
		
		documents = []
		for doc in cursor:
			# Resolve project name if project_id exists
			project_name = None
			if doc.get("project_id"):
				project = self._db.db["projects"].find_one(
					{"project_id": doc["project_id"], "business_id": business_id},
					{"name": 1}
				)
				if project:
					project_name = project.get("name")
			
			documents.append({
				"document_id": doc.get("document_id", str(doc.get("_id", ""))),
				"filename": doc.get("filename", ""),
				"project_name": project_name,
				"uploaded_at": str(doc.get("created_at", "")),
				"file_size": doc.get("size_bytes", doc.get("file_size", 0)),
				"status": doc.get("status", "unknown"),
			})
		
		return {
			"documents": documents,
			"total": len(documents),
			"query": query,
		}
	
	def get_storage_usage(self, business_id: str) -> Dict[str, Any]:
		"""
		Get storage usage for a business.
		
		Returns:
			Dict with storage_used_bytes, documents_count
		"""
		docs=list(self._db.db["documents"].find({"business_id": business_id}))
		
		total_bytes=sum(doc.get("size_bytes", 0) for doc in docs)
		
		return {"storage_used_bytes": total_bytes, "documents_count": len(docs)}
	
	# ═══════════════════════════════════════════════════════════════════════════
	# PRIVATE HELPERS
	# ═══════════════════════════════════════════════════════════════════════════
	
	def _upload_to_storage(self, key: str, content: bytes, mime_type: str) -> str:
		"""Upload file to storage (S3 or local)."""
		if self._settings.file_storage_type=="s3":
			return self._upload_to_s3(key, content, mime_type)
		else:
			return self._upload_to_local(key, content)
	
	def _upload_to_s3(self, key: str, content: bytes, mime_type: str) -> str:
		"""Upload file to S3."""
		try:
			self._s3_client.put_object(Bucket=self._settings.s3_bucket_name, Key=key, Body=content,
				ContentType=mime_type, )
			
			# Generate URL
			url=f"https://{self._settings.s3_bucket_name}.s3.{self._settings.aws_region}.amazonaws.com/{key}"
			return url
		
		except ClientError as e:
			logger.error("S3 upload failed", component="DocumentService", operation="upload_to_s3", error=str(e))
			raise Exception(f"Failed to upload to S3: {str(e)}")
	
	def _upload_to_local(self, key: str, content: bytes) -> str:
		"""Upload file to local storage."""
		# Create directory structure
		file_path=os.path.join(self._settings.local_upload_dir, key)
		os.makedirs(os.path.dirname(file_path), exist_ok=True)
		
		# Write file
		with open(file_path, 'wb') as f:
			f.write(content)
		
		# Return local URL (for dev)
		return f"/uploads/{key}"
	
	def _delete_from_storage(self, key: str):
		"""Delete file from storage."""
		if self._settings.file_storage_type=="s3":
			self._delete_from_s3(key)
		else:
			self._delete_from_local(key)
	
	def _delete_from_s3(self, key: str):
		"""Delete file from S3."""
		try:
			self._s3_client.delete_object(Bucket=self._settings.s3_bucket_name, Key=key)
		except ClientError as e:
			logger.warning("S3 delete failed", component="DocumentService", operation="delete_from_s3", error=str(e))
	
	def _delete_from_local(self, key: str):
		"""Delete file from local storage."""
		file_path=os.path.join(self._settings.local_upload_dir, key)
		if os.path.exists(file_path):
			os.remove(file_path)
	
	def _invalidate_context_cache(self, business_id: str) -> None:
		"""
		Notify Context Engine to clear cached answers for this business.
		
		Best-effort: failures are logged but never block the document operation.
		Runs synchronously but with a short timeout (2s) to avoid blocking
		the caller for long. Safe for Lambda (no background threads).
		"""
		try:
			import httpx
			url = f"{self._settings.context_engine_url}/v1/context-engine/cache/{business_id}"
			with httpx.Client(timeout=2.0) as client:
				resp = client.delete(url)
				if resp.status_code == 200:
					logger.info("Context cache invalidated", component="DocumentService",
						operation="invalidate_context_cache", business_id=business_id)
				else:
					logger.warning("Context cache invalidation returned non-200",
						component="DocumentService", operation="invalidate_context_cache",
						business_id=business_id, status_code=resp.status_code)
		except Exception as e:
			# Non-fatal — cache will expire via TTL anyway
			logger.warning("Context cache invalidation failed (non-fatal)",
				component="DocumentService", operation="invalidate_context_cache",
				business_id=business_id, error=str(e))