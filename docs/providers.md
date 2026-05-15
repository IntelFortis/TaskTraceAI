# Providers

TaskTraceAI supports these LLM providers:

- OpenAI
- Anthropic
- DeepSeek
- Groq
- Ollama (local)

## Environment Variables

Use the wizard for normal setup:

```bash
tasktraceai init
```

Manual setup is also supported. Set the variable that matches the selected
provider:

```bash
OPENAI_API_KEY=...
ANTHROPIC_API_KEY=...
DEEPSEEK_API_KEY=...
GROQ_API_KEY=...
OLLAMA_HOST=http://localhost:11434
```

Provider keys are not interchangeable. If `llm.provider` is `deepseek`,
TaskTraceAI requires `DEEPSEEK_API_KEY`; it will not fall back to
`OPENAI_API_KEY`.

## CLI Examples

```bash
tasktraceai run --provider openai --model gpt-4o "Summarize this repository"
tasktraceai run --provider deepseek --model deepseek-chat "Generate a test plan"
tasktraceai run --provider ollama --model llama3.2 "List all markdown files"
```

## Selection Notes

- For lowest latency/cost, test DeepSeek and Groq models.
- For stronger reasoning/vision behavior, test frontier hosted models.
- For local-only workflows, use Ollama and validate model-specific behavior.
