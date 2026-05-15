# Claude Desktop Integration

Use TaskTraceAI as an MCP server for Claude Desktop.

## 1. Install

```bash
pip install TaskTraceAI
```

## 2. Configure Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "TaskTraceAI": {
      "command": "python",
      "args": ["-m", "tasktraceai.cli", "mcp", "serve"]
    }
  }
}
```

## 3. Restart Claude Desktop

After restart, Claude can discover and call TaskTraceAI tools.

## Optional HTTP Transport

Start tasktraceai server:

```bash
tasktraceai serve
```

Then configure SSE transport:

```json
{
  "mcpServers": {
    "TaskTraceAI-http": {
      "transport": "sse",
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

## Security Notes

- keep local-only exposure unless explicitly needed
- review shell/file tool permissions before enabling on sensitive systems
