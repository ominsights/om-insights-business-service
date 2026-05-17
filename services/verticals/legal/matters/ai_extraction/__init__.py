"""AI extraction prompts, validation, run-state, and candidate workflow slices.

This package is the controlled bridge from Legal matter evidence to Context
Engine-backed obligation suggestions. CE may propose obligations; Business
Service owns the request body, source limits, validation, candidate persistence,
and review lifecycle.

Keep prompts, run-state bookkeeping, candidate normalization, and extraction
validation here. Do not place generic Ask AI proxy behavior here.
"""
