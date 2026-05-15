"""Bridge MCP tools into TaskTraceAI's ToolRegistry — zero-config integration."""

import asyncio
from typing import Any

from .client import MCPClient, MCPTool
from .transport import StdioTransport, SSETransport


class MCPBridge:
    """Connects MCP servers to TaskTraceAI's tool system.

    Usage:
        bridge = MCPBridge()
        await bridge.connect_stdio("python", ["my_server.py"])
        bridge.register_all(agent.tools)

        # Or from config:
        await bridge.connect_from_config({
            "servers": [
                {"transport": "stdio", "command": "python", "args": ["server.py"]},
                {"transport": "sse", "url": "https://mcp.example.com"},
            ]
        })
    """

    def __init__(self):
        self._clients: list[MCPClient] = []
        self._tools: dict[str, MCPTool] = {}

    async def connect_stdio(self, command: str, args: list[str] | None = None,
                            env: dict | None = None) -> MCPClient:
        client = MCPClient(StdioTransport(command, args, env))
        await client.connect()
        await client.list_tools()
        self._clients.append(client)
        return client

    async def connect_sse(self, url: str, api_key: str | None = None) -> MCPClient:
        client = MCPClient(SSETransport(url, api_key))
        await client.connect()
        await client.list_tools()
        self._clients.append(client)
        return client

    async def connect_from_config(self, config: dict) -> list[MCPClient]:
        """Connect to multiple MCP servers from a config dict.

        Config format:
        {
            "servers": [
                {"transport": "stdio", "command": "python", "args": ["server.py"]},
                {"transport": "sse", "url": "https://..."},
            ]
        }
        """
        clients = []
        for server_cfg in config.get("servers", []):
            transport = server_cfg.get("transport", "stdio")
            if transport == "stdio":
                client = await self.connect_stdio(
                    server_cfg["command"],
                    server_cfg.get("args", []),
                )
            elif transport == "sse":
                client = await self.connect_sse(
                    server_cfg["url"],
                    server_cfg.get("api_key"),
                )
            else:
                raise ValueError(f"Unknown transport: {transport}")
            clients.append(client)
        return clients

    def register_all(self, tool_registry) -> int:
        """Register all discovered MCP tools into an TaskTraceAI ToolRegistry.

        Converts MCP inputSchema to the ToolRegistry's schema format and passes
        it explicitly so MCPTool **kwargs signatures produce correct schemas.

        Returns the number of tools registered.
        """
        count = 0
        for client in self._clients:
            for name, tool in client.wrap_tools().items():
                prefix = client.server_info.name if client.server_info else "mcp"
                full_name = f"{prefix}_{name}" if prefix != "mcp" else f"mcp_{name}"

                schema = self._build_schema(full_name, tool)
                tool_registry.register(full_name, tool, tool.description, schema)
                self._tools[full_name] = tool
                count += 1
        return count

    def _build_schema(self, name: str, tool: MCPTool) -> dict[str, Any]:
        """Convert an MCP inputSchema to the ToolRegistry's output schema format."""
        input_schema = tool.input_schema or {}
        properties = input_schema.get("properties", {})
        required = input_schema.get("required", [])

        normalized_props = {}
        for prop_name, prop in properties.items():
            prop_type = prop.get("type", "string")
            entry = {"type": prop_type}
            if "description" in prop:
                entry["description"] = prop["description"]
            if "enum" in prop:
                entry["enum"] = prop["enum"]
            normalized_props[prop_name] = entry

        return {
            "name": name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": normalized_props,
                "required": required,
            },
        }

    async def close_all(self):
        for client in self._clients:
            await client.close()
        self._clients.clear()
        self._tools.clear()

    @property
    def tool_count(self) -> int:
        return len(self._tools)


async def load_mcp_servers_async(agent, config: dict | None = None) -> MCPBridge | None:
    """Async helper: connect MCP servers from config and register tools.

    Usage:
        bridge = await load_mcp_servers_async(agent, config.get("mcp"))
    """
    mcp_config = config or {}
    servers = mcp_config.get("servers", [])
    if not mcp_config.get("enabled") or not servers:
        return None

    bridge = MCPBridge()
    await bridge.connect_from_config({"servers": servers})
    bridge.register_all(agent.tools)
    return bridge


def load_mcp_servers(agent, config: dict | None = None) -> MCPBridge | None:
    """Synchronous wrapper: connect MCP servers and register tools.

    For use in non-async contexts (CLI). In async contexts prefer
    load_mcp_servers_async().

    Usage:
        bridge = load_mcp_servers(agent, {"servers": [...]})
    """
    mcp_config = config or {}
    servers = mcp_config.get("servers", [])
    if not mcp_config.get("enabled") or not servers:
        return None

    bridge = MCPBridge()

    async def _connect():
        await bridge.connect_from_config({"servers": servers})
        bridge.register_all(agent.tools)

    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import nest_asyncio
            nest_asyncio.apply()
    except RuntimeError:
        pass

    asyncio.run(_connect())
    return bridge
