"""MCP server — exposes TaskTraceAI tools via the Model Context Protocol."""

from __future__ import annotations

import asyncio
import json
import sys
import uuid
from typing import Any, Callable, Awaitable

from .types import (
    MCP_VERSION, ServerInfo, INITIALIZE, INITIALIZED, TOOLS_LIST, TOOLS_CALL,
    RESOURCES_LIST, RESOURCES_READ, PROMPTS_LIST, PROMPTS_GET,
)

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[str]]


class MCPServerSession:
    """Per-client MCP session state."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.initialized = False
        self.server_info: ServerInfo | None = None
        self.client_info: dict[str, Any] = {}
        self._event_queue: asyncio.Queue[dict] = asyncio.Queue()

    async def enqueue_event(self, event: dict) -> None:
        await self._event_queue.put(event)

    async def get_events(self) -> list[dict]:
        """Drain the event queue, returning all pending events."""
        events: list[dict] = []
        while not self._event_queue.empty():
            try:
                events.append(self._event_queue.get_nowait())
            except asyncio.QueueEmpty:
                break
        return events


class MCPServer:
    """MCP protocol server — handles JSON-RPC requests from MCP clients.

    Usage (HTTP):
        server = MCPServer(tool_registry)
        result, session_id = await server.handle_request("initialize", {...})
        # session_id is returned for the client to use in Mcp-Session-Id header

    Usage (stdio):
        server = MCPServer(tool_registry)
        await server.run_stdio()
    """

    def __init__(self, tool_executor: ToolExecutor | None = None):
        self._tool_executor = tool_executor
        self._sessions: dict[str, MCPServerSession] = {}
        self._tools_cache: list[dict[str, Any]] | None = None
        self._server_info = ServerInfo(name="TaskTraceAI", version="1.0.0")

    # ── Session management ──

    def create_session(self) -> MCPServerSession:
        sid = str(uuid.uuid4())
        session = MCPServerSession(sid)
        self._sessions[sid] = session
        return session

    def get_session(self, session_id: str) -> MCPServerSession | None:
        return self._sessions.get(session_id)

    def remove_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    # ── Main request handler ──

    async def handle_request(
        self, method: str, params: dict[str, Any] | None,
        session: MCPServerSession | None = None,
    ) -> dict[str, Any]:
        """Route an MCP method to the appropriate handler."""
        params = params or {}

        if method == INITIALIZE:
            return self._handle_initialize(params, session)
        elif method == INITIALIZED:
            return {"result": {}}
        elif method == TOOLS_LIST:
            return await self._handle_tools_list()
        elif method == TOOLS_CALL:
            return await self._handle_tools_call(params)
        elif method == RESOURCES_LIST:
            return self._handle_resources_list()
        elif method == RESOURCES_READ:
            return self._handle_resources_read(params)
        elif method == PROMPTS_LIST:
            return self._handle_prompts_list()
        elif method == PROMPTS_GET:
            return self._handle_prompts_get(params)
        else:
            return {"error": {"code": -32601, "message": f"Method not found: {method}"}}

    # ── MCP Method Handlers ──

    def _handle_initialize(
        self, params: dict, session: MCPServerSession | None
    ) -> dict:
        if session:
            session.client_info = params.get("clientInfo", {})
            session.initialized = True

        return {
            "result": {
                "protocolVersion": MCP_VERSION,
                "capabilities": {
                    "tools": {},
                    "resources": {},
                    "prompts": {},
                },
                "serverInfo": {
                    "name": self._server_info.name,
                    "version": self._server_info.version,
                },
            }
        }

    async def _handle_tools_list(self) -> dict:
        tools = self._build_tool_definitions()
        # Normalize to MCP inputSchema format — accept either "parameters" or "inputSchema"
        normalized = []
        for t in tools:
            entry = {"name": t["name"], "description": t.get("description", "")}
            entry["inputSchema"] = t.get("inputSchema") or t.get("parameters", {})
            normalized.append(entry)
        return {"result": {"tools": normalized}}

    async def _handle_tools_call(self, params: dict) -> dict:
        tool_name = params.get("name", "")
        arguments = params.get("arguments", {})

        if not self._tool_executor:
            return {
                "error": {
                    "code": -32603,
                    "message": "No tool executor configured",
                }
            }

        # Check if tool is known (if we have schemas cached)
        if self._tools_cache:
            known = {t.get("name") for t in self._tools_cache}
            if known and tool_name not in known:
                return {
                    "error": {
                        "code": -32602,
                        "message": f"Unknown tool: {tool_name}",
                    }
                }

        try:
            result = await self._tool_executor(tool_name, arguments)
            text = str(result)
            if text.startswith("Unknown tool:"):
                return {
                    "error": {
                        "code": -32602,
                        "message": text,
                    }
                }
            return {
                "result": {
                    "content": [{"type": "text", "text": text}],
                }
            }
        except Exception as e:
            return {
                "error": {
                    "code": -32603,
                    "message": f"Tool '{tool_name}' failed: {e}",
                }
            }

    def _handle_resources_list(self) -> dict:
        return {"result": {"resources": []}}

    def _handle_resources_read(self, params: dict) -> dict:
        uri = params.get("uri", "")
        return {
            "error": {
                "code": -32602,
                "message": f"Resource not found: {uri}",
            }
        }

    def _handle_prompts_list(self) -> dict:
        return {"result": {"prompts": []}}

    def _handle_prompts_get(self, params: dict) -> dict:
        name = params.get("name", "")
        return {
            "error": {
                "code": -32602,
                "message": f"Prompt not found: {name}",
            }
        }

    # ── Tool schema helpers ──

    def set_tool_executor(self, executor: ToolExecutor) -> None:
        self._tool_executor = executor

    def set_tool_schemas(self, schemas: list[dict[str, Any]]) -> None:
        """Pre-set tool schemas to avoid needing a ToolRegistry reference."""
        self._tools_cache = schemas

    def _build_tool_definitions(self) -> list[dict[str, Any]]:
        if self._tools_cache:
            return self._tools_cache
        return []

    # ── Stdio transport ──

    async def run_stdio(self) -> None:
        """Run the MCP server over stdin/stdout (for local use)."""
        loop = asyncio.get_event_loop()
        session = self.create_session()

        def _read_line() -> str | None:
            try:
                return sys.stdin.readline()
            except Exception:
                return None

        while True:
            try:
                line = await loop.run_in_executor(None, _read_line)
                if not line:
                    break
                line = line.strip()
                if not line:
                    continue

                request = json.loads(line)
                method = request.get("method", "")
                req_id = request.get("id")

                result = await self.handle_request(method, request.get("params"), session)

                # Notifications have no id field — do not send a response
                if "id" not in request:
                    continue

                result["id"] = req_id
                result["jsonrpc"] = "2.0"

                _stdout_write(json.dumps(result, ensure_ascii=False) + "\n")
            except json.JSONDecodeError:
                _stdout_write(json.dumps({
                    "jsonrpc": "2.0",
                    "error": {"code": -32700, "message": "Parse error"},
                    "id": "",
                }, ensure_ascii=False) + "\n")
            except Exception as e:
                _stdout_write(json.dumps({
                    "jsonrpc": "2.0",
                    "error": {"code": -32603, "message": str(e)},
                    "id": "",
                }, ensure_ascii=False) + "\n")


def _stdout_write(data: str) -> None:
    sys.stdout.write(data)
    sys.stdout.flush()
