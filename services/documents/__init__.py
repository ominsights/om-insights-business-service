"""Document, project, and File Processing handoff services.

Business Service owns document/project metadata, upload idempotency, storage
location, and the handoff trigger. File Processing owns parsing, chunking,
embeddings, and corpus publish state.

Keep S3/local object storage and FP transport behind adapters/trigger helpers;
service methods should read like document business operations.
"""
