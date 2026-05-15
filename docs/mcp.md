# MCP Integration

TaskTraceAI supports MCP in two directions:

1. use external MCP tools as a client
2. expose TaskTraceAI tools as an MCP server

## Client Mode

Enable MCP servers in `tasktraceai.yaml`:

```yaml
mcp:
  enabled: true
  servers:
    - transport: stdio
      command: your-mcp-server
      args: []
```

Run:

```bash
tasktraceai run --mcp "Research a topic and save notes.md"
```

## Server Mode

Run stdio MCP server:

```bash
tasktraceai mcp serve
```

Run HTTP server endpoints:

```bash
tasktraceai serve
```

Endpoints:

- `POST /mcp` JSON-RPC
- `GET /mcp` SSE stream
- `DELETE /mcp` session cleanup

## Tool Discovery

List local MCP-exposed tools:

```bash
tasktraceai mcp list
```

Call a tool directly:

```bash
tasktraceai mcp call tool_name --args "{\"key\":\"value\"}"
```
