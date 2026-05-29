"""Local-only thread launcher for Legal matter summary workers."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any


def start_local_summary_worker(
    *,
    message: dict[str, Any],
    action: str,
    target: Callable[[dict[str, Any]], Any],
    on_error: Callable[[Exception], None],
) -> None:
    """Run the real worker off the request path in local/dev only."""

    thread = threading.Thread(
        target=_run_local_summary_worker,
        kwargs={"message": message, "target": target, "on_error": on_error},
        daemon=True,
        name=f"legal-matter-ai-summary-{action}-{message.get('summary_id')}",
    )
    thread.start()


def _run_local_summary_worker(
    *,
    message: dict[str, Any],
    target: Callable[[dict[str, Any]], Any],
    on_error: Callable[[Exception], None],
) -> None:
    try:
        target(message)
    except Exception as exc:  # noqa: BLE001 - local worker failure must be persisted by caller callback.
        on_error(exc)
