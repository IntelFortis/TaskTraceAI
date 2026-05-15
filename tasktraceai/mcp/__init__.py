"""MCP (Model Context Protocol) — connect TaskTraceAI to the MCP ecosystem.

MCP is an open protocol by Anthropic that standardizes how AI models
interact with external tools, resources, and data sources.

With this module, TaskTraceAI can:
- Connect to any MCP server (stdio or HTTP/SSE)
- Auto-discover and use MCP tools as native agent tools
- Expose itself as an MCP server for other agents to use
"""

from .client import MCPClient, MCPTool
from .bridge import MCPBridge
from .server import MCPServer, MCPServerSession
from .types import Tool, Resource, Prompt

__all__ = ["MCPClient", "MCPTool", "MCPBridge", "MCPServer", "MCPServerSession", "Tool", "Resource", "Prompt"]
