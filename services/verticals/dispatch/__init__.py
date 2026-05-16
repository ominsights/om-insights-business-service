"""Cross-vertical dispatchers used by generic Business Service workflows.

Dispatchers are the small switchboard between agnostic core workflows and
domain-specific implementations. They translate generic requests such as
"collect dashboard attention" or "build record scope" into the right vertical.

Keep this package tiny and explicit. If the second or third vertical makes a
dispatcher branchy, promote it to a registry instead of spreading `if legal`
logic through core services.
"""
