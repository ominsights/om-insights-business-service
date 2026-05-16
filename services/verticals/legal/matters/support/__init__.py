"""Typed dependency helpers for Legal matter workflow slices.

These classes group the many collaborators used by the Legal matter facade so
constructors stay readable. They are wiring aids, not containers: no I/O, no
lazy service lookup, no hidden `get_container()` calls.

Use this package when a workflow slice needs a focused bundle of repositories,
adapters, services, or settings. Do not put matter business logic here.
"""
