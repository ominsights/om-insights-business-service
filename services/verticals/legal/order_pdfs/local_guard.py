"""Local-process guard for Legal order PDF upload dedupe.

Production uses repository claims and SQS worker idempotency. Local/dev runs can
execute duplicate downloads in the same process, so this tiny lock protects the
second project-document recheck from racing the first upload.
"""

from __future__ import annotations

import threading

local_order_pdf_upload_lock = threading.Lock()
