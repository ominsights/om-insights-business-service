"""Internal workflow slices for Legal order PDF downloads.

This package owns the background order PDF workflow after a Legal provider
import discovers downloadable court orders.

Folder map:
- `queue`: parse and validate SQS payloads.
- `dispatch`: enqueue or hand off order downloads.
- `download`: fetch binary PDFs through the adapter boundary and store documents.
- `dedupe`: prevent duplicate order document creation.
- `filenames`: stable, human-readable document names.
- `local_guard`: local-dev concurrency protection for filesystem writes.

Routes should not call these internals directly; use `LegalOrderPdfService`.
"""
