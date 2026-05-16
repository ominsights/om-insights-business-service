"""Internal slices for the Business Mode entitlement service.

This package splits entitlement checks into dependency loading, plan/grant
resolution, decision objects, and snapshots. The public service remains the
route-facing contract; internal slices keep plan-gating rules readable.
"""
