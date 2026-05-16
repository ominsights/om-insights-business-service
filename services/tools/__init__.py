"""Tool catalog, tool request, and custom-tool control-plane services.

Business Service owns tool visibility, configuration, request feedback, custom
tool drafting, validation, publishing, and MCP catalog handoff. MCP owns runtime
tool execution.

Keep cross-database MCP catalog details behind repositories/services, not route
handlers. Authoring internals live under `tools.authoring`.
"""
