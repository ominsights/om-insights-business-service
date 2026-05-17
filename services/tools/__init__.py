"""Tool catalog, tool request, and custom-tool control-plane services.

Business Service owns tool visibility, configuration, request feedback, custom
tool drafting, validation, publishing, and MCP catalog handoff. MCP owns runtime
tool execution.

Current reality: custom-tool publish still reaches the MCP-owned
`mcp-server.tools` collection through the approved repository boundary. New
service code should depend on `services.tools.ports` so a future MCP HTTP/event
registry client can replace that shortcut without changing product logic.

Authoring internals live under `tools.authoring`.
"""
