# Contributing to TaskTraceAI

Thanks for contributing.

This project focuses on local-first, auditable automation. We value changes
that improve correctness, safety, reproducibility, and user trust.

## Growth Policy

We do not buy stars, run star-for-reward campaigns, or use artificial
engagement tactics. Stars should reflect real user value.

## Quick Start

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux
# source .venv/bin/activate

pip install -e ".[dev]"
```

## Project Layout

```text
tasktraceai/             Core runtime (agent, tools, server, llm, mcp)
dashboard/               Next.js dashboard
docs/                    User and contributor documentation
plugins/                 Community plugin area
```

## What to Work On

Good first contributions:

- docs clarity and reproducibility fixes
- safety and permission model hardening
- plugin tooling ergonomics
- dashboard usability improvements

Before starting, check open Issues and Discussions in:

- this repository's Issues tab
- this repository's Discussions tab, if enabled

## Development Standards

1. Keep changes scoped to the requested behavior.
2. Prefer explicit behavior over hidden magic.
3. Preserve safety defaults (`permission_mode=confirm`).
4. Do not weaken path boundaries or sandbox checks.
5. Include a clear manual validation note for behavior changes.

## Run Validation Locally

```bash
ruff check tasktraceai/
mypy tasktraceai/
cd dashboard && npm run build
```

## Pull Request Checklist

- [ ] Scope is focused and clearly described
- [ ] Local validation performed and described
- [ ] Docs updated for user-facing changes
- [ ] No placeholder links or fake claims introduced

## Communication

If you are unsure about tradeoffs, open a draft PR early with context and
expected impact. Small, iterative PRs are preferred over large rewrites.
