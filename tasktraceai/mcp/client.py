"""MCP client — connects to MCP servers, discovers and calls tools."""

import json
from typing import Any

from .types import (
    Tool, Resource, ServerInfo, make_request,
    INITIALIZE, INITIALIZED, TOOLS_LIST, TOOLS_CALL,
    RESOURCES_LIST, RESOURCES_READ, PROMPTS_LIST,
)
from .transport import MCPTransport


class MCPTool:
    """A tool discovered from an MCP server, callable by the agent."""

    def __init__(self, name: str, description: str, schema: dict,
                 client: "MCPClient"):
        self.name = name
        self.description = description
        self.input_schema = schema
        self._client = client

    async def __call__(self, **kwargs) -> str:
        result = await self._client.call_tool(self.name, kwargs)
        if isinstance(result, dict):
            return json.dumps(result, ensure_ascii=False)
        return str(result)

    def __repr__(self):
        return f"MCPTool({self.name})"


class MCPClient:
    """MCP client that connects to a server and exposes its tools.

    Usage:
        # Connect to a stdio MCP server (e.g., a Python script)
        client = MCPClient(StdioTransport("python", ["my_mcp_server.py"]))
        await client.connect()

        # List tools and use them
        tools = await client.list_tools()
        result = await client.call_tool("search", {"query": "hello"})

        # Connect to an HTTP MCP server
        client = MCPClient(SSETransport("https://mcp.example.com"))
    """

    def __init__(self, transport: MCPTransport):
        self.transport = transport
        self._connected = False
        self._server_info: ServerInfo | None = None
        self._tools: dict[str, Tool] = {}
        self._resources: dict[str, Resource] = {}
        self._request_id = 0

    async def connect(self) -> ServerInfo:
        """Initialize the MCP connection and handshake."""
        await self.transport.start()

        # Send initialize
        self._request_id += 1
        init_msg = make_request(
            INITIALIZE,
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {
                    "tools": {},
                    "resources": {},
                },
                "clientInfo": {
                    "name": "TaskTraceAI",
                    "version": "1.0.0",
                },
            },
            req_id=str(self._request_id),
        )

        await self.transport.send(init_msg)
        response = await self.transport.receive()

        result = response.get("result", {})
        self._server_info = ServerInfo(
            name=result.get("serverInfo", {}).get("name", "unknown"),
            version=result.get("serverInfo", {}).get("version", "0.0.0"),
        )

        # Send initialized notification
        init_done = {"jsonrpc": "2.0", "method": INITIALIZED, "params": {}}
        await self.transport.send(init_done)

        self._connected = True
        return self._server_info

    async def list_tools(self) -> list[Tool]:
        """Discover available tools from the server."""
        self._request_id += 1
        msg = make_request(TOOLS_LIST, req_id=str(self._request_id))
        await self.transport.send(msg)
        response = await self.transport.receive()

        tools = []
        for tool_data in response.get("result", {}).get("tools", []):
            tool = Tool(
                name=tool_data["name"],
                description=tool_data.get("description", ""),
                inputSchema=tool_data.get("inputSchema", {}),
            )
            self._tools[tool.name] = tool
            tools.append(tool)
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool on the MCP server."""
        self._request_id += 1
        msg = make_request(
            TOOLS_CALL,
            {"name": name, "arguments": arguments},
            req_id=str(self._request_id),
        )
        await self.transport.send(msg)
        response = await self.transport.receive()

        if "error" in response:
            raise RuntimeError(f"MCP tool error: {response['error']}")

        result = response.get("result", {})
        content = result.get("content", [])

        # Extract text content
        texts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(item.get("text", ""))
        return "\n".join(texts) if texts else result

    async def list_resources(self) -> list[Resource]:
        """Discover available resources from the server."""
        self._request_id += 1
        msg = make_request(RESOURCES_LIST, req_id=str(self._request_id))
        await self.transport.send(msg)
        response = await self.transport.receive()

        resources = []
        for r in response.get("result", {}).get("resources", []):
            resource = Resource(
                uri=r["uri"], name=r.get("name", ""),
                description=r.get("description", ""),
                mimeType=r.get("mimeType", "text/plain"),
            )
            self._resources[resource.uri] = resource
            resources.append(resource)
        return resources

    async def read_resource(self, uri: str) -> str:
        """Read a resource from the MCP server."""
        self._request_id += 1
        msg = make_request(RESOURCES_READ, {"uri": uri}, req_id=str(self._request_id))
        await self.transport.send(msg)
        response = await self.transport.receive()

        contents = response.get("result", {}).get("contents", [])
        texts = []
        for item in contents:
            if isinstance(item, dict):
                texts.append(item.get("text", str(item)))
        return "\n".join(texts)

    async def list_prompts(self) -> list[dict]:
        """Discover prompt templates."""
        self._request_id += 1
        msg = make_request(PROMPTS_LIST, req_id=str(self._request_id))
        await self.transport.send(msg)
        response = await self.transport.receive()
        return response.get("result", {}).get("prompts", [])

    def wrap_tools(self) -> dict[str, MCPTool]:
        """Return all discovered tools as MCPTool callables."""
        return {
            name: MCPTool(name, t.description, t.inputSchema, self)
            for name, t in self._tools.items()
        }

    async def close(self):
        self._connected = False
        await self.transport.close()

    @property
    def server_info(self) -> ServerInfo | None:
        return self._server_info

    @property
    def tools(self) -> dict[str, Tool]:
        return self._tools

    @property
    def is_connected(self) -> bool:
        return self._connected
