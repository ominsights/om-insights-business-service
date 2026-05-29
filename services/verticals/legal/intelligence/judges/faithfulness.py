"""Faithfulness judge orchestration notes.

The summary worker owns the actual CE call because it already has the adapter,
timeouts, and run lifecycle. This module exists so future agents have an obvious
home for judge-specific orchestration if the path grows beyond request/response
helpers.
"""
