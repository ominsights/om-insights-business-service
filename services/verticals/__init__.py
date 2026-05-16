"""Vertical service dispatchers and domain-specific service packages.

Root-level vertical code should stay thin: generic workflows import
`dispatch/`, while each domain owns its public container and service facades
inside `services.verticals.{domain}`.

Core services may ask dispatchers for "the active vertical's attention cards" or
"the active vertical's record scope." They should not import Legal matter
internals directly. A new domain should add a sibling package and register only
the small dispatch behavior needed by generic core workflows.
"""
