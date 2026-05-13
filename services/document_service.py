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
import shutil
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any

import boto3
from botocore.exceptions import ClientError

from config.settings import Settings
from shared_layer.logging import StructuredLogger

logger=StructuredLogger.get_logger("business-service")


class DocumentDeletionCleanupError(RuntimeError):
	"""Raised when a delete cannot prove retrievable document artifacts are gone."""


class DocumentService:
	"""
	Service for document management.
	
	Handles:
	1. Document upload to S3 or local storage
	2. Document metadata in MongoDB
	3. Document listing and deletion
	"""
	
	def __init__(self, document_repo, settings: Settings, context_engine_adapter=None, ):
		"""
		Initialize document service.
		
		Args:
			document_repo: DocumentRepository instance
			settings: Application settings
		"""
		self._repo=document_repo
		self._settings=settings
		self._context_engine_adapter=context_engine_adapter
		
		# Initialize S3 client if using S3 storage
		self._s3_client=None
		if settings.file_storage_type=="s3":
			self._s3_client=boto3.client('s3', region_name=settings.aws_region)
		
		# Ensure local upload directory exists
		if settings.file_storage_type=="local":
			os.makedirs(settings.local_upload_dir, exist_ok=True)
	
	def upload_document(self, business_id: str, filename: str, content: bytes, mime_type: str,
						project_id: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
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
		
		now=datetime.now(timezone.utc)
		document={"_id": document_id, "document_id": document_id, "business_id": business_id, "filename": filename,
				  "storage_key": storage_key, "mime_type": mime_type, "size_bytes": len(content), "url": url,
				  "status": "uploaded", "created_at": now, "updated_at": now}
		if metadata:
			document["metadata"] = dict(metadata)
		
		# Only include project_id if provided (no null pollution)
		if project_id:
			document["project_id"]=project_id
		
		# Save to MongoDB
		self._repo.insert(document)
		
		# Refresh the project's updated_at timestamp
		if project_id:
			self._repo.update_project_timestamp(project_id, business_id)
		
		logger.info("Document uploaded", component="DocumentService", operation="upload_document",
					business_id=business_id, document_id=document_id, filename=filename, size_bytes=len(content))
		
		# Invalidate context engine cache — new document means old cached answers may be stale
		self._invalidate_context_cache(business_id)
		
		return {"document_id": document_id, "filename": filename, "url": url, "size_bytes": len(content), }

	def list_project_documents(self, business_id: str, project_id: str) -> list[Dict[str, Any]]:
		"""List documents attached to a project for service-level orchestration."""
		return self._repo.find_by_project(project_id, business_id)
	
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
		# Query documents using repository
		docs, total=self._repo.find_by_business(business_id, page=page, page_size=page_size)
		
		documents=[]
		for doc in docs:
			documents.append({"document_id": doc.get("document_id"), "filename": doc.get("filename"),
							  "mime_type": doc.get("mime_type"), "size_bytes": doc.get("size_bytes"),
							  "url": doc.get("url"), "status": doc.get("status"),
							  "created_at": doc.get("created_at"), })
		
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
		doc=self._repo.find_by_id(document_id, business_id)
		
		if not doc:
			return None
		
		return {"document_id": doc.get("document_id"), "filename": doc.get("filename"),
				"mime_type": doc.get("mime_type"), "size_bytes": doc.get("size_bytes"), "url": doc.get("url"),
				"status": doc.get("status"), "created_at": doc.get("created_at"),
				"updated_at": doc.get("updated_at"), "processed_at": doc.get("processed_at"),
				"chunks_count": doc.get("chunks_count"), "processing_error": doc.get("processing_error"), }
	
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
		doc=self._repo.find_by_id(document_id, business_id)
		if not doc:
			return None
		
		# Fetch from storage
		storage_key=f"processed/{business_id}/{document_id}/extracted.md"
		
		try:
			if self._settings.file_storage_type=="s3":
				response=self._s3_client.get_object(Bucket=self._settings.s3_bucket_name, Key=storage_key)
				return response['Body'].read().decode('utf-8')
			else:
				file_path=os.path.join(self._settings.local_upload_dir, storage_key)
				if os.path.exists(file_path):
					with open(file_path, 'r', encoding='utf-8') as f:
						return f.read()
				return self._parsed_content_from_chunks(document_id, business_id)
		except Exception as e:
			logger.warning("Parsed content not found or error reading", component="DocumentService",
						   operation="get_parsed_content", document_id=document_id, error=str(e))
			return self._parsed_content_from_chunks(document_id, business_id)
	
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
		doc=self._repo.find_by_id(document_id, business_id)
		
		if not doc:
			return False
		
		# Delete from storage
		storage_key=doc.get("storage_key")
		if storage_key:
			self._delete_from_storage(storage_key)
		self._delete_processed_artifacts(business_id, document_id)
		try:
			deleted_chunks=self._repo.delete_chunks(document_id, business_id)
			logger.info("Document chunks deleted", component="DocumentService", operation="delete_document",
						business_id=business_id, document_id=document_id, deleted_chunks=deleted_chunks)
		except Exception as e:
			# Legal data delete must fail closed: MCP reads document_chunks as the
			# retrieval corpus, so metadata deletion cannot continue if searchable
			# chunks might still exist.
			logger.error("Document chunk cleanup failed", component="DocumentService", operation="delete_document",
						 business_id=business_id, document_id=document_id, error=str(e))
			raise DocumentDeletionCleanupError(
				f"Document chunks could not be deleted for {document_id}; document metadata was preserved for retry"
			) from e
		
		# Delete from MongoDB
		self._repo.delete(document_id, business_id)
		project_id=doc.get("project_id")
		if project_id:
			try:
				self._repo.update_project_timestamp(project_id, business_id)
			except Exception as e:
				logger.warning("Project timestamp update after document delete failed",
							   component="DocumentService", operation="delete_document",
							   business_id=business_id, project_id=project_id, error=str(e))
		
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
		docs=self._repo.search_by_filename(business_id, query, limit)
		
		documents=[]
		for doc in docs:
			# Resolve project name if project_id exists
			project_name=None
			if doc.get("project_id"):
				project=self._repo.find_project_name(doc["project_id"], business_id)
				if project:
					project_name=project.get("name")
			
			documents.append(
				{"document_id": doc.get("document_id", str(doc.get("_id", ""))), "filename": doc.get("filename", ""),
					"project_name": project_name, "uploaded_at": str(doc.get("created_at", "")),
					"file_size": doc.get("size_bytes", doc.get("file_size", 0)),
					"status": doc.get("status", "unknown"), })
		
		return {"documents": documents, "total": len(documents), "query": query, }
	
	def get_storage_usage(self, business_id: str) -> Dict[str, Any]:
		"""
		Get storage usage for a business.
		
		Returns:
			Dict with storage_used_bytes, documents_count
		"""
		return self._repo.get_storage_usage(business_id)

	def _parsed_content_from_chunks(self, document_id: str, business_id: str) -> Optional[str]:
		"""Fallback for older processed documents that have chunks but no extracted.md copy."""
		chunk_reader = getattr(self._repo, "find_chunks_by_document", None)
		if not callable(chunk_reader):
			return None
		chunks = chunk_reader(document_id, business_id)
		parts = []
		for chunk in chunks:
			metadata = chunk.get("metadata") if isinstance(chunk.get("metadata"), dict) else {}
			content = chunk.get("content") or metadata.get("content")
			if isinstance(content, str) and content.strip():
				parts.append(content.strip())
		if not parts:
			return None
		return "\n\n".join(parts)
	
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
		"""Permanently delete a raw S3 object, including noncurrent versions."""
		try:
			deleted_versions=self._delete_s3_versions(prefix=key, exact_key=True)
			if deleted_versions == 0:
				self._s3_client.delete_object(Bucket=self._settings.s3_bucket_name, Key=key)
		except Exception as e:
			logger.error("S3 raw delete failed", component="DocumentService", operation="delete_from_s3", key=key,
						 error=str(e))
			raise DocumentDeletionCleanupError(
				f"Raw storage object could not be deleted for key {key}; document metadata was preserved for retry"
			) from e
	
	def _delete_from_local(self, key: str):
		"""Delete file from local storage."""
		file_path=os.path.join(self._settings.local_upload_dir, key)
		if os.path.exists(file_path):
			os.remove(file_path)

	def _delete_processed_artifacts(self, business_id: str, document_id: str) -> None:
		"""Best-effort cleanup for processed extracted.md and metadata.json."""
		prefix=f"processed/{business_id}/{document_id}/"
		if self._settings.file_storage_type=="s3":
			self._delete_s3_prefix(prefix)
		else:
			self._delete_local_prefix(prefix)

	def _delete_s3_prefix(self, prefix: str) -> None:
		"""Delete all S3 objects and object versions under a prefix."""
		try:
			deleted_versions=self._delete_s3_versions(prefix=prefix, exact_key=False)
			if deleted_versions == 0:
				self._delete_s3_current_objects(prefix)
		except Exception as e:
			logger.error("S3 processed artifact cleanup failed", component="DocumentService",
						 operation="delete_processed_artifacts", prefix=prefix, error=str(e))
			raise DocumentDeletionCleanupError(
				f"Processed artifacts could not be deleted for prefix {prefix}; document metadata was preserved for retry"
			) from e

	def _delete_s3_versions(self, prefix: str, *, exact_key: bool) -> int:
		"""Delete all object versions and delete markers for a key or prefix.

		Prod legal buckets may enable versioning for recovery, but user-facing
		delete must still be a permanent purge. This helper is intentionally
		best-effort and scoped to the exact document key or processed prefix.
		"""
		objects=[]
		paginator=self._s3_client.get_paginator("list_object_versions")
		for page in paginator.paginate(Bucket=self._settings.s3_bucket_name, Prefix=prefix):
			for field in ("Versions", "DeleteMarkers"):
				for item in page.get(field, []):
					key=item.get("Key")
					if not key or (exact_key and key != prefix):
						continue
					entry={"Key": key}
					version_id=item.get("VersionId")
					if version_id:
						entry["VersionId"]=version_id
					objects.append(entry)
		self._delete_s3_object_batches(objects)
		return len(objects)

	def _delete_s3_current_objects(self, prefix: str) -> None:
		"""Fallback delete for non-versioned buckets."""
		paginator=self._s3_client.get_paginator("list_objects_v2")
		for page in paginator.paginate(Bucket=self._settings.s3_bucket_name, Prefix=prefix):
			objects=[{"Key": item["Key"]} for item in page.get("Contents", [])]
			self._delete_s3_object_batches(objects)

	def _delete_s3_object_batches(self, objects: list[dict[str, str]]) -> None:
		"""Delete S3 objects in API-sized batches."""
		for start in range(0, len(objects), 1000):
			batch=objects[start:start + 1000]
			if batch:
				self._s3_client.delete_objects(
					Bucket=self._settings.s3_bucket_name,
					Delete={"Objects": batch, "Quiet": True},
				)

	def _delete_local_prefix(self, prefix: str) -> None:
		"""Delete local processed artifacts under a prefix."""
		path=os.path.join(self._settings.local_upload_dir, prefix)
		if os.path.isdir(path):
			shutil.rmtree(path, ignore_errors=True)
		elif os.path.exists(path):
			os.remove(path)
	
	def _invalidate_context_cache(self, business_id: str) -> None:
		"""
		Notify Context Engine to clear cached answers for this business.
		
		Best-effort: failures are logged but never block the document operation.
		Runs synchronously but with a short timeout (2s) to avoid blocking
		the caller for long. Safe for Lambda (no background threads).
		"""
		if not self._context_engine_adapter:
			logger.warning("Skipping cache invalidation — ContextEngineAdapter missing.",
						   component="DocumentService", operation="invalidate_context_cache",
						   business_id=business_id)
			return
		self._context_engine_adapter.invalidate_cache(business_id, source="DocumentService")
