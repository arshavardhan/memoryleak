"""MCP adapter over app_core (stdio). Imports only app_core and shared (plus the MCP SDK)."""

from mcp_server.server import build_server
from mcp_server.tools import RECORDED_CLOSE, RECORDED_OPEN, McpTools, ToolOutput

__all__ = ["RECORDED_CLOSE", "RECORDED_OPEN", "McpTools", "ToolOutput", "build_server"]
