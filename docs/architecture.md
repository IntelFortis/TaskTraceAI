# Architecture

## System Overview

```mermaid
graph TD
    CLI[CLI / Typer] --> Agent
    Dashboard[Web Dashboard / FastAPI] --> Agent
    Agent[Agent Orchestrator] --> Planner
    Agent --> LLM[LLM Layer]
    Agent --> Tools[Tool Registry]
    Agent --> Memory[Memory Store]
    Agent --> Computer[Computer Controller]

    LLM --> OpenAI
    LLM --> Anthropic
    LLM --> DeepSeek
    LLM --> Groq
    LLM --> Ollama

    Tools --> Shell[Shell / Sandbox]
    Tools --> File[File I/O]
    Tools --> Web[Web Search / Fetch]
    Tools --> Python[Python Sandbox]
    Tools --> Browser[Browser / Playwright]
    Tools --> Computer[Computer Control]

    MCP_C[MCP Client] --> Tools
    MCP_S[MCP Server] --> Tools
    MCP_B[MCP Bridge] --> MCP_C
```

## Core Loop (ReAct Pattern)

```
1. Receive task from user
2. Planner decomposes task into steps
3. For each step (up to max_steps):
   a. Build message history
   b. Call LLM with system prompt + history
   c. Parse JSON response: {thought, action, action_input}
   d. Execute action via ToolRegistry
   e. Record observation
   f. Append to history
   g. If action == "finish", return result
4. Return result with trace and metrics
```

## Key Components

### Agent (`tasktraceai/agent.py`)
Central orchestrator. Manages the ReAct loop, message history, step recording, and tool registration. Each agent run creates a new `Agent` instance with its own `ToolRegistry` and `MemoryStore`.

### Tool Registry (`tasktraceai/tools/registry.py`)
Dynamic tool registration with automatic JSON Schema generation from Python function signatures. Supports both sync and async tools. Tools are the only way the agent interacts with the world.

### LLM Layer (`tasktraceai/llm/`)
Abstract `LLMProvider` interface with 5 backends. Factory function `create_llm(provider)` creates the right provider. All providers support `chat()` — some add vision, streaming, prompt caching.

### Memory Store (`tasktraceai/memory/store.py`)
ChromaDB vector database for semantic search + JSON file fallback. Agent steps and observations are stored as episodic memories.

### MCP Layer (`tasktraceai/mcp/`)
Bidirectional Model Context Protocol:
- **Client**: Connects to external MCP servers, discovers their tools
- **Bridge**: Auto-registers MCP tools into TaskTraceAI's ToolRegistry
- **Server**: Exposes TaskTraceAI as an MCP server for Claude Desktop etc.

### Sandbox (`tasktraceai/tools/sandbox.py`)
Three-level sandbox for safe execution:
- **ProcessSandbox**: Command whitelist + pattern blocking
- **PythonSandbox**: Restricted `exec()` with banned builtins
- **DockerSandbox**: Full container isolation

### Configuration (`tasktraceai/config.py`)
Priority: env vars > YAML file > defaults. Deep merge, type coercion, global cache.

## Data Flow

```
User Input
  → CLI / API / WebSocket
    → Agent.run(task)
      → Planner.create_plan(task)
      → Loop:
          LLM.chat(history)  →  response
          _parse_response()  →  {thought, action, action_input}
          ToolRegistry.execute(action, action_input)  →  observation
          MemoryStore.add(step)
          step_callback(step)  →  WebSocket / Recorder
      → finish(result)
    → Return to user
```
