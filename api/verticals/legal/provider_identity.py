"""Provider identity helpers for Legal vertical imports."""

from __future__ import annotations

import re

CNR_FILENAME_PREFIX_RE = re.compile(r"^[A-Za-z0-9]{16}-")


def strip_cnr_filename_prefix(filename: str | None) -> str:
    """Return a provider filename without a leading CNR prefix."""
    raw = str(filename or "").strip()
    if not raw:
        return ""
    stripped = CNR_FILENAME_PREFIX_RE.sub("", raw, count=1)
    return stripped or raw


def provider_filename_key(filename: str | None) -> str:
    """Return the stable lower-case key used for provider filename dedup."""
    return strip_cnr_filename_prefix(filename).lower()
