# Tutorial: First 15 Minutes

## 1. Install

```bash
pip install TaskTraceAI
pip install playwright
playwright install chromium
```

## 2. Configure a Provider

Start with the guided flow. Running `tasktraceai` with no command also shows
the next setup step if anything is missing.

```bash
tasktraceai
tasktraceai init
```

The wizard chooses a provider, captures the key with masked feedback, writes
`tasktraceai.yaml`, stores the secret in `.env`, and validates the provider.

Manual option: set the API key for the provider you selected:

```bash
# PowerShell
$env:DEEPSEEK_API_KEY="<your-deepseek-api-key>"

# bash
# export DEEPSEEK_API_KEY="<your-deepseek-api-key>"
```

## 3. Run a Simple Task

```bash
tasktraceai run "Create a Python script that prints the first 20 Fibonacci numbers"
```

## 3.5 Run Setup Diagnostics

```bash
tasktraceai doctor
```

If any checks fail, fix those first. This reduces first-run friction and
avoids model or browser setup surprises.

## 4. Run with Browser Tools

```bash
tasktraceai run --browser "Open github.com/trending and summarize the top 3 Python repositories"
```

## 5. Launch Dashboard

```bash
tasktraceai serve
```

Open:

- `http://127.0.0.1:8000`

## 6. Use Permission Modes

```bash
tasktraceai run --permission-mode review "Organize files in ./downloads"
tasktraceai run --permission-mode safe "Inspect repository files"
tasktraceai run --yes "Generate a local report"
```

## 7. MCP Server Mode

```bash
tasktraceai mcp serve
```

## Next

- [Architecture](architecture.md)
- [Tools Reference](tools.md)
- [Providers](providers.md)
