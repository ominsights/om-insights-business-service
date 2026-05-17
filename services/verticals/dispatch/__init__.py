"""Cross-vertical dispatchers used by generic Business Service workflows.

Dispatchers are the small switchboard between agnostic core workflows and
domain-specific implementations. They translate generic requests such as
"collect dashboard attention", "build record scope", or "contribute plan
capacity handlers" into the right vertical.

Keep this package tiny and explicit. Dispatchers call vertical-owned adapters
from `services.verticals.{domain}.adapters`; generic core services should not
import concrete vertical facades, repositories, or models.

If the second or third vertical makes a dispatcher branchy, promote it to a
registry instead of spreading `if legal` logic through core services.

That registry now lives in `registry.py`. It is intentionally in-process today;
later extraction should swap each registered factory for an HTTP/event client
without changing query, dashboard, or Billing Entitlements workflows.
"""
