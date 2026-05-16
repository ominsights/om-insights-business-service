"""Core configuration package.

`settings.py` owns platform-wide environment, secrets, URLs, and timeouts.
Vertical-only provider settings belong beside that vertical's container, for
example `services.verticals.legal.config`.

If a value is needed by many core surfaces, expose it here. If a value only
helps one provider or one vertical workflow, keep it vertical-local so adding a
new domain does not bloat the core settings class.
"""

from .settings import Settings, get_settings

__all__ = ["Settings", "get_settings"]
