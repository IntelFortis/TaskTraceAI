"""MCP protocol types — JSON-RPC 2.0 message types and MCP-specific models."""

from dataclasses import dataclass, field
from typing import Any


# ── JSON-RPC 2.0 ──


@dataclass
class JSONRPCRequest:
    jsonrpc: str = "2.0"
    method: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    id: str | int = ""


@dataclass
class JSONRPCResponse:
    jsonrpc: str = "2.0"
    result: Any = None
    id: str | int = ""


@dataclass
class JSONRPCError:
    jsonrpc: str = "2.0"
    error: dict[str, Any] = field(default_factory=dict)
    id: str | int = ""


@dataclass
class JSONRPCNotification:
    jsonrpc: str = "2.0"
    method: str = ""
    params: dict[str, Any] = field(default_factory=dict)


# ── MCP Types ──


@dataclass
class Tool:
    """An MCP tool definition."""
    name: str
    description: str = ""
    inputSchema: dict[str, Any] = field(default_factory=dict)


@dataclass
class Resource:
    """An MCP resource (data source)."""
    uri: str
    name: str
    description: str = ""
    mimeType: str = "text/plain"


@dataclass
class Prompt:
    """An MCP prompt template."""
    name: str
    description: str = ""
    arguments: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ServerInfo:
    name: str
    version: str


# ── MCP Protocol Constants ──

MCP_VERSION = "2024-11-05"

# Client → Server
INITIALIZE = "initialize"
INITIALIZED = "notifications/initialized"
TOOLS_LIST = "tools/list"
TOOLS_CALL = "tools/call"
RESOURCES_LIST = "resources/list"
RESOURCES_READ = "resources/read"
PROMPTS_LIST = "prompts/list"
PROMPTS_GET = "prompts/get"

# Server → Client
NOTIFICATION = "notifications/message"


def make_request(method: str, params: dict[str, Any] | None = None, req_id: str = "1") -> dict:
    return {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": req_id}


def parse_response(data: dict) -> tuple[Any, dict | None]:
    """Parse a JSON-RPC response, returning (result, error_or_none)."""
    if "error" in data:
        return None, data["error"]
    return data.get("result"), None
