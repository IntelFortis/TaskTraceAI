<p align="center">
  <img src="assets/logo.png" width="120" alt="TaskTraceAI Logo" />
</p>

<h1 align="center">TaskTraceAI</h1>

<p align="center">
  <b>Local-first AI operator for desktop and browser workflows with auditable traces.</b><br>
  Runs on your machine. Shows every step. Requires approval for risky actions by default.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/pip_install-tasktraceai-6366f1?style=for-the-badge" alt="Install">
  <img src="https://img.shields.io/badge/license-MIT-blue?style=for-the-badge" alt="License">
  <img src="https://img.shields.io/badge/status-prelaunch-30363d?style=for-the-badge" alt="Prelaunch">
</p>

<p align="center">
  <img src="assets/demo.gif" width="90%" alt="TaskTraceAI Demo" />
</p>

## What It Is

TaskTraceAI is a local-first AI operator for desktop and browser workflows with
auditable traces. It is an early-beta agent runtime for local desktop and browser
automation. It is built for workflows where you want an AI agent to operate
tools, browse pages, write files, run code, and leave an inspectable trace.

The project is intentionally local-first:

- You run the agent on your own machine.
- Browser, shell, file, and desktop actions are visible in the trace.
- Risky actions are denied or require confirmation by default.
- You can use hosted models or local models through Ollama.

## Maturity

| Capability | Status |
|---|---|
| Desktop actions | Early beta |
| Browser actions | Early beta |
| Local model support | Available |
| Auditable trace | Available |
| Permission gates | Available |
| Multi-agent workflows | Experimental |
| Production readiness | Not yet |

TaskTraceAI is useful for experiments and local automation research. It
is not yet a hardened production multi-user service.

## Quick Start

Install, then run the guided first-run flow:

```bash
pip install TaskTraceAI

# Shows setup status and the next command if anything is missing.
tasktraceai

# Choose provider, paste key, write config, and validate credentials.
tasktraceai init

# Confirm the machine is ready.
tasktraceai doctor

# Run a basic task. Risky actions ask for approval by default.
tasktraceai run "Write hello.txt with one line of text"
```

`init` stores secrets in a local `.env` file, masks pasted keys for confirmation,
and adds `.env` to `.gitignore` when needed.

If you already know the provider:

```bash
tasktraceai init --provider deepseek
tasktraceai init --provider openai --model gpt-4o
tasktraceai init --provider ollama
```

Common tasks:

```bash
tasktraceai run "Create a Python script that scrapes Hacker News and saves top stories to CSV"

tasktraceai run --browser "Open GitHub Trending for Python and summarize the top 5 repositories"

tasktraceai run --provider ollama --model llama3.2 "Summarize the files in this project"

tasktraceai serve
```

Then open `http://127.0.0.1:8000`.

Run an environment check before your first serious task:

```bash
tasktraceai doctor
tasktraceai doctor-json
```

`doctor` now performs a live provider credential probe by default, so invalid API
keys are caught before the first run. Use `--skip-probe-credentials` only when
your network blocks provider APIs.

`run` performs a provider preflight check before starting the agent. Successful
checks are cached for 12 hours, so repeated runs do not keep hitting the
provider. If your provider is reachable but the check is blocked by your
network, use `--skip-preflight`.

If a model call takes too long, set a shorter timeout:

```bash
# PowerShell
$env:TASKTRACEAI_LLM_TIMEOUT="30"
```

### Permission Modes

```bash
# Default: review dangerous local actions before they run.
tasktraceai run --permission-mode review "Organize files in ./downloads"

# Safer inspection: block dangerous actions such as shell, writes, and desktop control.
tasktraceai run --permission-mode safe "Inspect this folder"

# Trusted automation only: skip prompts.
tasktraceai run --yes "Generate a local report"
```

Compatibility aliases still work for older scripts: `confirm` equals `review`.

## Dashboard

<p align="center">
  <img src="assets/dashboard.png" width="90%" alt="Dashboard Screenshot" />
</p>

The dashboard provides:

- real-time step streaming
- action and observation traces
- task result display
- basic metrics
- browser and desktop toggles
- explicit permission mode control (`Safe`, `Review`, `Auto`)

## Core Features

- ReAct-style agent loop with planning and tool use
- LLM providers: OpenAI, Anthropic, DeepSeek, Groq, Ollama
- Browser automation through Playwright
- Desktop control through screen capture plus mouse and keyboard automation
- File tools with allowed-directory checks
- Process and Docker sandbox options for shell execution
- ChromaDB-backed memory store
- MCP client/server support
- CLI, FastAPI server, and static dashboard

## Python API

```python
import asyncio

from tasktraceai import Agent, AgentConfig, create_llm


async def main():
    llm = create_llm("openai")
    config = AgentConfig(
        model="gpt-4o",
        max_steps=30,
        permission_mode="review",
        verbose=True,
    )
    agent = Agent(llm=llm, config=config)
    result = await agent.run("Write a short project summary to summary.md")
    print(result)


asyncio.run(main())
```

## Custom Tools

```python
async def get_weather(city: str) -> str:
    """Get current weather for a city."""
    import httpx

    async with httpx.AsyncClient() as client:
        resp = await client.get(f"https://wttr.in/{city}?format=3")
        return resp.text


agent.tools.register("get_weather", get_weather)
```

## Installation

### pip

```bash
pip install TaskTraceAI
pip install TaskTraceAI[local]  # optional Ollama support
```

### Docker

```bash
docker-compose up -d
```

### Source

```bash
pip install -e ".[dev]"
```

## Configuration

Recommended: use guided setup:

```bash
tasktraceai init
```

Manual option: create a `.env` file or set the provider-specific variable:

```bash
OPENAI_API_KEY="<your-openai-api-key>"
ANTHROPIC_API_KEY="<your-anthropic-api-key>"
DEEPSEEK_API_KEY="<your-deepseek-api-key>"
GROQ_API_KEY="<your-groq-api-key>"
OLLAMA_HOST="http://localhost:11434"
```

Provider keys are not interchangeable. For example, selecting DeepSeek requires
`DEEPSEEK_API_KEY`; `OPENAI_API_KEY` will not be used as a fallback.

## Safety Notes

TaskTraceAI can run commands, control a browser, write files, and optionally
control the desktop. Treat it like a powerful local automation tool:

- keep `permission_mode="review"` for interactive use
- review mode asks before dangerous local actions, not every read-only web step
- use `safe` when inspecting untrusted tasks
- set `allowed_directories` for file access boundaries
- avoid running untrusted prompts with `--yes`
- review traces before trusting output

## Community

- Issues: use this repository's Issues tab
- Discussions: use this repository's Discussions tab, if enabled
- Security: see `SECURITY.md`

## License

MIT (c) TaskTraceAI Contributors
