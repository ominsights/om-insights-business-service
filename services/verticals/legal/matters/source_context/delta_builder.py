"""Compatibility import for source delta building.

`MatterSourcePacketBuilder` owns delta construction so summary, obligations, and
readiness can share one packet contract instead of creating separate delta
builders per workflow.
"""

from services.verticals.legal.matters.source_context.packet_builder import MatterSourcePacketBuilder

__all__ = ["MatterSourcePacketBuilder"]
