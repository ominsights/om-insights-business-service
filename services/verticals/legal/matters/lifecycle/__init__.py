"""Matter lifecycle, detail scope, and dashboard workflow slices.

This is the manual matter workspace: create/read/update/archive/delete,
document links, record scope, detail loading, capacity checks, and dashboard
summary. It should not call external court providers or Context Engine.

Provider import belongs in `court_records`; obligation extraction belongs in
`ai_extraction`; readiness packet assembly belongs in `readiness`.
"""
