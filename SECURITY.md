# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in TaskTraceAI, please report it via:

- GitHub private security advisory (recommended once repository is published)
- Temporary fallback before publish: maintainers' private contact channel

**Do not** open a public GitHub issue for security vulnerabilities.

## Supported Versions

| Version | Supported          |
| ------- | ------------------ |
| 0.1.x   | :white_check_mark: |

## Security Considerations

TaskTraceAI executes code and shell commands on your machine. Always:

1. **Review tasks before running** — The dashboard shows the agent's plan before execution
2. **Use sandboxed environments** for untrusted workloads
3. **Limit computer control** — Only enable screen/mouse/keyboard access when necessary
4. **Monitor agent activity** — Use the dashboard to watch what the agent is doing in real-time
5. **Set max_steps limits** — Prevent runaway agent loops

## Safe Defaults

- Computer control is **disabled by default**
- Browser automation is **disabled by default**
- File operations are restricted to the working directory
- Max steps per task is limited to 50
