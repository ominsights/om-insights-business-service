"""Raw document storage adapter for local files and S3.

Business Service owns document metadata and deletion semantics. This adapter
owns storage transport details: filesystem paths, S3 clients, object version
pagination, and API-sized delete batches.
"""

from __future__ import annotations

import os
import shutil
from typing import Any

import boto3
from botocore.exceptions import ClientError
from shared_layer.logging import StructuredLogger

from services.common.observability import safe_storage_key_fields

logger = StructuredLogger.get_logger("business-service.document-storage")


class DocumentStorageAdapterError(RuntimeError):
    """Raised when storage transport cannot honor the adapter contract."""


class DocumentStorageAdapter:
    """Store, read, and delete raw/processed document artifacts."""

    def __init__(self, settings: Any):
        self._settings = settings
        self._s3_client = None
        if settings.file_storage_type == "local":
            os.makedirs(settings.local_upload_dir, exist_ok=True)

    def upload_raw(self, key: str, content: bytes, mime_type: str) -> str:
        """Upload a raw document object and return its user-facing URL."""
        if self._settings.file_storage_type == "s3":
            return self._upload_to_s3(key, content, mime_type)
        return self._upload_to_local(key, content)

    def read_text(self, key: str) -> str | None:
        """Read a UTF-8 text artifact, returning None when it is absent."""
        if self._settings.file_storage_type == "s3":
            try:
                response = self._s3.get_object(
                    Bucket=self._settings.s3_bucket_name,
                    Key=key,
                )
            except ClientError as exc:
                if self._is_missing_s3_object(exc):
                    return None
                logger.error(
                    "S3 text read failed",
                    component="DocumentStorageAdapter",
                    operation="read_text",
                    storage_type="s3",
                    error_type=exc.__class__.__name__,
                    **safe_storage_key_fields(key),
                )
                raise DocumentStorageAdapterError("Failed to read from S3") from exc
            return response["Body"].read().decode("utf-8")

        file_path = self._local_path(key)
        if not os.path.exists(file_path):
            return None
        with open(file_path, "r", encoding="utf-8") as handle:
            return handle.read()

    def delete_raw(self, key: str) -> None:
        """Delete one raw storage object."""
        if self._settings.file_storage_type == "s3":
            self._delete_from_s3(key)
        else:
            self._delete_from_local(key)

    def delete_processed_artifacts(self, business_id: str, document_id: str) -> None:
        """Delete processed artifacts for one document."""
        prefix = f"processed/{business_id}/{document_id}/"
        if self._settings.file_storage_type == "s3":
            self._delete_s3_prefix(prefix)
        else:
            self._delete_local_prefix(prefix)

    def _upload_to_s3(self, key: str, content: bytes, mime_type: str) -> str:
        try:
            self._s3.put_object(
                Bucket=self._settings.s3_bucket_name,
                Key=key,
                Body=content,
                ContentType=mime_type,
            )
            bucket = self._settings.s3_bucket_name
            region = self._settings.aws_region
            return f"https://{bucket}.s3.{region}.amazonaws.com/{key}"
        except ClientError as exc:
            logger.error(
                "S3 upload failed",
                component="DocumentStorageAdapter",
                operation="upload_raw",
                storage_type="s3",
                mime_type=mime_type,
                size_bytes=len(content),
                error_type=exc.__class__.__name__,
                **safe_storage_key_fields(key),
            )
            raise DocumentStorageAdapterError("Failed to upload to S3") from exc

    def _upload_to_local(self, key: str, content: bytes) -> str:
        file_path = self._local_path(key)
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, "wb") as handle:
            handle.write(content)
        return f"/uploads/{key}"

    def _delete_from_s3(self, key: str) -> None:
        deleted_versions = self._delete_s3_versions(prefix=key, exact_key=True)
        if deleted_versions == 0:
            self._s3.delete_object(Bucket=self._settings.s3_bucket_name, Key=key)

    def _delete_from_local(self, key: str) -> None:
        file_path = self._local_path(key)
        if os.path.exists(file_path):
            os.remove(file_path)

    def _delete_s3_prefix(self, prefix: str) -> None:
        deleted_versions = self._delete_s3_versions(prefix=prefix, exact_key=False)
        if deleted_versions == 0:
            self._delete_s3_current_objects(prefix)

    def _delete_s3_versions(self, prefix: str, *, exact_key: bool) -> int:
        objects = []
        paginator = self._s3.get_paginator("list_object_versions")
        for page in paginator.paginate(Bucket=self._settings.s3_bucket_name, Prefix=prefix):
            for field in ("Versions", "DeleteMarkers"):
                for item in page.get(field, []):
                    key = item.get("Key")
                    if not key or (exact_key and key != prefix):
                        continue
                    entry = {"Key": key}
                    version_id = item.get("VersionId")
                    if version_id:
                        entry["VersionId"] = version_id
                    objects.append(entry)
        self._delete_s3_object_batches(objects)
        return len(objects)

    def _delete_s3_current_objects(self, prefix: str) -> None:
        paginator = self._s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._settings.s3_bucket_name, Prefix=prefix):
            objects = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            self._delete_s3_object_batches(objects)

    def _delete_s3_object_batches(self, objects: list[dict[str, str]]) -> None:
        for start in range(0, len(objects), 1000):
            batch = objects[start : start + 1000]
            if batch:
                self._s3.delete_objects(
                    Bucket=self._settings.s3_bucket_name,
                    Delete={"Objects": batch, "Quiet": True},
                )

    def _delete_local_prefix(self, prefix: str) -> None:
        path = self._local_path(prefix)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)

    def _local_path(self, key: str) -> str:
        """Resolve a storage key under local_upload_dir and reject traversal."""
        base = os.path.abspath(self._settings.local_upload_dir)
        path = os.path.abspath(os.path.join(base, key))
        if path != base and not path.startswith(f"{base}{os.sep}"):
            raise DocumentStorageAdapterError("Storage key escapes the local upload directory")
        return path

    @staticmethod
    def _is_missing_s3_object(exc: ClientError) -> bool:
        code = str(exc.response.get("Error", {}).get("Code") or "")
        return code in {"NoSuchKey", "404", "NotFound"}

    @property
    def _s3(self):
        if self._s3_client is None:
            self._s3_client = boto3.client("s3", region_name=self._settings.aws_region)
        return self._s3_client
