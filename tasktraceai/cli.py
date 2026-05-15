"""Command-line interface for TaskTraceAI."""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Optional

import httpx
if sys.platform == "win32":
    try:
        reconfigure = getattr(sys.stdout, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .config import load_config, get_config_source, reload_config
from .logging import setup_logging
from .paths import app_home

app = typer.Typer(
    name="tasktraceai",
    help="Local-first AI operator for desktop and browser workflows with auditable traces",
    add_completion=False,
    invoke_without_command=True,
)
console = Console()

PROVIDER_HELP = "LLM provider: openai, anthropic, deepseek, groq, ollama"
MODEL_DEFAULTS = {
    "openai": "gpt-4o", "anthropic": "claude-sonnet-4-6",
    "deepseek": "deepseek-chat", "groq": "llama-3.3-70b-versatile",
    "ollama": "llama3.2",
}
PROVIDER_API_ENV = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "groq": "GROQ_API_KEY",
}
PRECHECK_CACHE_TTL_SECONDS = 12 * 60 * 60


def _get_defaults():
    try:
        cfg = load_config()
    except Exception:
        cfg = {}
    provider = cfg.get("llm", {}).get("provider", "deepseek")
    model = cfg.get("agent", {}).get("model") or MODEL_DEFAULTS.get(provider, "deepseek-chat")
    return provider, model


def _resolve_provider_inputs(selected_provider: str = "") -> tuple[str, str, str]:
    """Resolve provider + credential env var with explicit, predictable precedence.

    Returns: (provider, api_key_env_name, source_tag)
    source_tag in {"explicit", "config", "fallback"}.
    """
    cfg = load_config()
    llm_cfg = cfg.get("llm", {}) if isinstance(cfg, dict) else {}
    providers = llm_cfg.get("providers", {}) if isinstance(llm_cfg, dict) else {}

    if selected_provider:
        provider = selected_provider
        source = "explicit"
    else:
        provider = str(llm_cfg.get("provider", "deepseek")) if isinstance(llm_cfg, dict) else "deepseek"
        source = "config" if isinstance(llm_cfg, dict) and llm_cfg.get("provider") else "fallback"

    provider_cfg = providers.get(provider, {}) if isinstance(providers, dict) else {}
    api_key_env = provider_cfg.get("api_key_env", "") if isinstance(provider_cfg, dict) else ""
    return provider, str(api_key_env), source


def _load_project_env(override: bool = True) -> None:
    """Load only the project-local .env file (no parent-directory discovery)."""
    env_path = Path.cwd() / ".env"
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=override)


def _get_provider_runtime_config(provider: str) -> tuple[dict, str, str]:
    """Return provider config, key env name, and host env name from current config."""
    cfg = load_config()
    llm_cfg = cfg.get("llm", {}) if isinstance(cfg, dict) else {}
    providers = llm_cfg.get("providers", {}) if isinstance(llm_cfg, dict) else {}
    provider_cfg = providers.get(provider, {}) if isinstance(providers, dict) else {}
    if not isinstance(provider_cfg, dict):
        provider_cfg = {}
    api_key_env = str(provider_cfg.get("api_key_env") or PROVIDER_API_ENV.get(provider, ""))
    host_env = str(provider_cfg.get("host_env") or "")
    return provider_cfg, api_key_env, host_env


def _has_provider_credentials(provider: str, api_key: str | None = None) -> tuple[bool, str]:
    """Check only local configuration state, without making network calls."""
    provider_cfg, api_key_env, host_env = _get_provider_runtime_config(provider)
    if provider == "ollama":
        host = os.getenv(host_env, provider_cfg.get("default_host", "http://localhost:11434"))
        return True, f"OLLAMA_HOST={host}"
    if api_key:
        return True, "--api-key"
    if api_key_env and os.getenv(api_key_env):
        return True, api_key_env
    return False, api_key_env or f"{provider.upper()}_API_KEY"


def _credential_fingerprint(provider: str, model: str, api_key_env: str, host_env: str) -> str:
    """Return a stable non-secret key for provider preflight cache."""
    if provider == "ollama":
        value = os.getenv(host_env, "")
    else:
        value = os.getenv(api_key_env, "")
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    return f"{provider}:{model}:{api_key_env or host_env}:{digest}"


def _preflight_cache_path() -> Path:
    return app_home() / "preflight-cache.json"


def _read_preflight_cache() -> dict[str, object]:
    path = _preflight_cache_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_preflight_cache(data: dict[str, object]) -> None:
    path = _preflight_cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    except Exception:
        pass


def _preflight_cache_valid(cache_key: str) -> bool:
    data = _read_preflight_cache()
    entry = data.get(cache_key)
    if not isinstance(entry, dict):
        return False
    if not entry.get("ok"):
        return False
    checked_at = float(entry.get("checked_at", 0))
    return (time.time() - checked_at) < PRECHECK_CACHE_TTL_SECONDS


def _remember_preflight_success(cache_key: str, detail: str) -> None:
    data = _read_preflight_cache()
    data[cache_key] = {
        "ok": True,
        "detail": detail[:200],
        "checked_at": time.time(),
    }
    _write_preflight_cache(data)


def _normalize_permission_mode(value: str, *, yes: bool = False) -> str:
    if yes:
        return "auto"
    from .security.permissions import normalize_permission_mode

    return normalize_permission_mode(value)


def _print_first_run_help(*, interactive: bool = False) -> None:
    """Show a short guided entry point for new users."""
    _load_project_env(override=True)
    reload_config()
    provider, model = _get_defaults()
    has_creds, credential_source = _has_provider_credentials(provider)
    config_source = get_config_source()

    if not config_source or not has_creds:
        console.print(Panel.fit(
            "[bold cyan]TaskTraceAI[/bold cyan]\n"
            "First-time setup is not complete.\n\n"
            "[bold]Start here:[/bold]\n"
            "  tasktraceai init\n\n"
            "Then verify:\n"
            "  tasktraceai doctor\n\n"
            "Run your first task:\n"
            '  tasktraceai run "Write hello.txt with one line of text"',
            border_style="cyan",
        ))
        if config_source:
            console.print(f"[dim]Config: {config_source}[/dim]")
        if not has_creds:
            console.print(f"[yellow]Missing credential:[/yellow] {credential_source}")
        if interactive and sys.stdin.isatty() and typer.confirm("Start setup now?", default=True):
            _run_init()
        return

    console.print(Panel.fit(
        "[bold cyan]TaskTraceAI[/bold cyan]\n"
        f"Ready: {provider}/{model}\n\n"
        "[bold]Common commands:[/bold]\n"
        "  tasktraceai doctor\n"
        '  tasktraceai run "Write hello.txt with one line of text"\n'
        "  tasktraceai serve",
        border_style="cyan",
    ))


@app.callback()
def main(
    ctx: typer.Context,
):
    """Show guided help when no subcommand is provided."""
    if ctx.invoked_subcommand is None:
        _print_first_run_help(interactive=True)


def _join_models_url(base_url: str) -> str:
    """Build a provider models endpoint from a base URL."""
    return f"{base_url.rstrip('/')}/models"


def _probe_provider_credentials(
    provider: str,
    provider_cfg: dict,
    api_key_env: str,
    host_env: str,
) -> tuple[bool, str]:
    """Run a lightweight live auth probe for the selected provider."""
    timeout = 5.0

    if provider == "ollama":
        ollama_host = os.getenv(host_env, provider_cfg.get("default_host", "http://localhost:11434"))
        try:
            r = httpx.get(f"{ollama_host}/api/tags", timeout=timeout)
            return (r.status_code == 200, f"{ollama_host} -> HTTP {r.status_code}")
        except Exception as e:
            return (False, f"{ollama_host} ({type(e).__name__})")

    api_key = os.getenv(api_key_env) if api_key_env else ""
    if not api_key:
        return (False, f"{api_key_env or 'API key'} is missing")

    url = ""
    headers: dict[str, str] = {}
    provider_name = provider

    if provider == "openai":
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
        url = _join_models_url(base_url)
        headers = {"Authorization": f"Bearer {api_key}"}
    elif provider == "deepseek":
        base_url = os.getenv("DEEPSEEK_BASE_URL", provider_cfg.get("base_url", "https://api.deepseek.com/v1"))
        url = _join_models_url(base_url)
        headers = {"Authorization": f"Bearer {api_key}"}
    elif provider == "groq":
        base_url = provider_cfg.get("base_url", "https://api.groq.com/openai/v1")
        url = _join_models_url(base_url)
        headers = {"Authorization": f"Bearer {api_key}"}
    elif provider == "anthropic":
        url = "https://api.anthropic.com/v1/models"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
    else:
        return (False, f"Live probe not implemented for provider '{provider}'")

    try:
        r = httpx.get(url, headers=headers, timeout=timeout)
        if r.status_code == 200:
            return (True, f"{provider_name} credentials accepted")
        body = (r.text or "").strip().replace("\n", " ")
        return (False, f"{provider_name} HTTP {r.status_code}: {body[:120]}")
    except Exception as e:
        return (False, f"{provider_name} probe failed ({type(e).__name__})")


def _upsert_env_file(var_name: str, var_value: str, env_path: Path) -> None:
    """Set or append an env var in a .env file."""
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    key_prefix = f"{var_name}="
    replaced = False
    for idx, line in enumerate(lines):
        if line.startswith(key_prefix):
            lines[idx] = f'{var_name}="{var_value}"'
            replaced = True
            break
    if not replaced:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f'{var_name}="{var_value}"')

    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _ensure_gitignore_entry(project_root: Path, entry: str) -> None:
    """Ensure generated secret files are ignored by git."""
    gitignore_path = project_root / ".gitignore"
    lines: list[str] = []
    if gitignore_path.exists():
        lines = gitignore_path.read_text(encoding="utf-8").splitlines()
    if entry in {line.strip() for line in lines}:
        return
    if lines and lines[-1].strip():
        lines.append("")
    if "# Environment" not in lines:
        lines.append("# Environment")
    lines.append(entry)
    gitignore_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _upsert_provider_in_config(provider: str, model: str, config_path: Path) -> None:
    """Ensure llm.provider and agent.model are set in tasktraceai.yaml."""
    import yaml  # type: ignore[import-untyped]

    if config_path.exists():
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    else:
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}

    llm_cfg = cfg.get("llm", {}) if isinstance(cfg, dict) else {}
    if not isinstance(llm_cfg, dict):
        llm_cfg = {}
    llm_cfg["provider"] = provider
    cfg["llm"] = llm_cfg
    agent_cfg = cfg.get("agent", {}) if isinstance(cfg, dict) else {}
    if not isinstance(agent_cfg, dict):
        agent_cfg = {}
    agent_cfg["model"] = model
    cfg["agent"] = agent_cfg

    config_path.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=False),
        encoding="utf-8",
    )


def _mask_secret(value: str) -> str:
    """Return a short masked preview for user feedback."""
    if not value:
        return "(empty)"
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _sanitize_secret(raw_value: str) -> tuple[str, bool]:
    """Trim surrounding quotes/space from pasted secrets."""
    value = raw_value.strip()
    changed = False
    if len(value) >= 2 and (
        (value.startswith('"') and value.endswith('"')) or
        (value.startswith("'") and value.endswith("'"))
    ):
        value = value[1:-1].strip()
        changed = True
    return value, changed


def _prompt_secret(prompt: str) -> str:
    """Read a secret safely in terminals and reliably in scripted input."""
    console.print("[dim]Waiting for input. Paste the key and press Enter once.[/dim]")
    if sys.stdin.isatty():
        return typer.prompt(prompt, hide_input=True)
    return typer.prompt(prompt, hide_input=False)


@app.command()
def run(
    task: str = typer.Argument(..., help="The task to execute"),
    provider: str = typer.Option("", "--provider", "-p", help=PROVIDER_HELP),
    model: str = typer.Option("", "--model", "-m", help="Model name"),
    api_key: Optional[str] = typer.Option(None, "--api-key", "-k", help="API key"),
    max_steps: int = typer.Option(50, "--max-steps", "-s", help="Maximum agent steps"),
    computer: bool = typer.Option(False, "--computer", "-c", help="Enable computer control"),
    vision: bool = typer.Option(False, "--vision", help="Enable vision-based computer use (screenshot -> see -> act)"),
    browser: bool = typer.Option(False, "--browser", "-b", help="Enable browser automation"),
    mcp: bool = typer.Option(False, "--mcp", help="Load MCP servers from config"),
    record: bool = typer.Option(False, "--record", "-r", help="Record session as animated demo GIF"),
    checkpoint: int = typer.Option(0, "--checkpoint", help="Save checkpoint every N steps"),
    resume: str = typer.Option("", "--resume", help="Resume from a checkpoint run ID"),
    permission_mode: str = typer.Option(
        "review",
        "--permission-mode",
        help="review, safe, or auto. Older alias: confirm.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip all permission prompts (auto mode)"),
    verbose: bool = typer.Option(True, "--verbose/--quiet", help="Show agent thinking"),
    preflight: bool = typer.Option(
        True,
        "--preflight/--skip-preflight",
        help="Validate provider credentials before starting the agent.",
    ),
):
    """Execute a task with TaskTraceAI."""
    from .llm import create_llm
    from .agent import Agent, AgentConfig

    # Re-load .env each run so users can edit credentials without restarting shell.
    _load_project_env(override=True)
    reload_config()

    default_provider, default_model = _get_defaults()
    provider_override = bool(provider)
    provider = provider or default_provider
    model = model or (MODEL_DEFAULTS.get(provider, default_model) if provider_override else default_model)

    if provider not in MODEL_DEFAULTS:
        console.print(f"[red]Invalid provider:[/red] {provider}")
        console.print(f"Choose from: {', '.join(MODEL_DEFAULTS)}")
        raise typer.Exit(1)

    configured, credential_source = _has_provider_credentials(provider, api_key)
    if not configured:
        extra = ""
        if provider == "deepseek" and os.getenv("OPENAI_API_KEY"):
            extra = "\nOPENAI_API_KEY is set, but DeepSeek requires DEEPSEEK_API_KEY."
        console.print(Panel.fit(
            f"[bold red]Provider is not configured[/bold red]\n"
            f"{provider} is selected, but {credential_source} is missing.{extra}\n\n"
            "[bold]Fix it with:[/bold]\n"
            "  tasktraceai init\n\n"
            "[bold]Verify after setup:[/bold]\n"
            "  tasktraceai doctor",
            border_style="red",
        ))
        raise typer.Exit(1)

    if preflight:
        provider_cfg, api_key_env, host_env = _get_provider_runtime_config(provider)
        if api_key and api_key_env:
            os.environ[api_key_env] = api_key
        cache_key = _credential_fingerprint(provider, model, api_key_env, host_env)
        if _preflight_cache_valid(cache_key):
            console.print(f"[dim]Provider check recently passed for {provider}; skipping live probe.[/dim]")
        else:
            console.print(f"[dim]Checking {provider} provider before starting...[/dim]")
            ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
            if not ok:
                console.print(Panel.fit(
                    f"[bold red]Provider check failed[/bold red]\n"
                    f"{detail}\n\n"
                    "[bold]Recommended fix:[/bold]\n"
                    "  tasktraceai init\n"
                    "  tasktraceai doctor\n\n"
                    "To bypass only this startup check:\n"
                    "  tasktraceai run --skip-preflight \"your task\"",
                    border_style="red",
                ))
                raise typer.Exit(1)
            _remember_preflight_success(cache_key, detail)

    cfg = load_config()
    logging_cfg = cfg.get("logging", {}) if isinstance(cfg, dict) else {}
    setup_logging(
        level=logging_cfg.get("level", "INFO"),
        json_output=logging_cfg.get("json_output", False),
        console_output=bool(os.getenv("TASKTRACEAI_DEBUG")) or not verbose,
    )

    mcp_info = ""
    if mcp:
        mcp_cfg = cfg.get("mcp", {})
        if mcp_cfg.get("enabled") or mcp_cfg.get("servers"):
            mcp_cfg["enabled"] = True
            mcp_info = f" | MCP servers: {len(mcp_cfg.get('servers', []))}"
        else:
            mcp = False

    from .tui import show_splash, AgentLiveDashboard, THEME
    dashboard = AgentLiveDashboard(model=model, max_steps=max_steps, verbose=verbose)
    if verbose:
        show_splash()
        console.print(f"  Provider: {provider}  |  Model: {model}{mcp_info}\n", style=THEME["text_dim"])
    else:
        console.print(Panel.fit(
            f"[bold cyan]TaskTraceAI[/bold cyan] v{__version__}\n"
            f"Provider: {provider} | Model: {model}{mcp_info}",
            border_style="cyan",
        ))

    try:
        llm = create_llm(provider, api_key=api_key)
    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)

    cfg = load_config()
    agent_cfg = cfg.get("agent", {})
    try:
        resolved_permission_mode = _normalize_permission_mode(permission_mode, yes=yes)
    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)

    config = AgentConfig(
        model=model, max_steps=max_steps,
        temperature=agent_cfg.get("temperature", 0.7),
        max_tokens=agent_cfg.get("max_tokens", 4096),
        enable_computer_control=computer, enable_computer_vision=vision,
        enable_browser=browser, verbose=False,
        working_dir=agent_cfg.get("working_dir", "."),
        checkpoint_every=checkpoint,
        permission_mode=resolved_permission_mode,
        stream_steps=True,
    )

    def _confirm_permission(action, action_input, risk, description) -> bool:
        dashboard.set_waiting_approval(action, description)
        dashboard.pause()
        try:
            console.print(Panel.fit(
                f"[bold yellow]{risk.value.upper()} action requested[/bold yellow]\n"
                f"Tool: [bold]{action}[/bold]\n"
                f"{description}\n\n"
                "[dim]Y approves this one action. N denies it and lets the agent continue if possible.[/dim]",
                border_style="yellow",
            ))
            return typer.confirm("Approve this action?", default=True)
        finally:
            dashboard.resume()

    if config.permission_mode == "confirm":
        config.permission_callback = _confirm_permission

    # Set up dashboard step callback (sends steps/state to TUI in real-time)
    async def _dashboard_step(step):
        if step == "thinking":
            dashboard.set_thinking()
            return
        if isinstance(step, dict) and step.get("state") == "acting":
            dashboard.set_acting(str(step.get("action") or ""), str(step.get("thought") or ""))
            return
        dashboard.add_step(
            thought=getattr(step, "thought", ""),
            action=getattr(step, "action", ""),
            observation=getattr(step, "observation", ""),
        )
    async def _dashboard_plan(plan_text):
        if plan_text == "__planning_started__":
            dashboard.update_plan("Calling the model to build a plan...")
            return
        dashboard.update_plan(plan_text)
    config.step_callback = _dashboard_step
    config.plan_callback = _dashboard_plan

    recorder = None
    if record:
        from .recorder import SessionRecorder
        recorder = SessionRecorder()
        recorder.set_task(task)
        # Chain recorder after dashboard
        _orig_callback = config.step_callback
        async def _record_step(step):
            await _orig_callback(step)
            recorder.record_step(step)
        config.step_callback = _record_step

    if resume:
        try:
            agent = Agent.from_checkpoint(resume, llm=llm)
            console.print(f"[green]Resumed from checkpoint:[/green] {resume}")
        except FileNotFoundError:
            console.print(f"[red]Checkpoint not found:[/red] {resume}")
            raise typer.Exit(1)
    else:
        agent = Agent(llm=llm, config=config)

    async def _run():
        if mcp:
            cfg = load_config()
            mcp_cfg = cfg.get("mcp", {})
            if mcp_cfg.get("servers"):
                from .mcp.bridge import MCPBridge
                bridge = MCPBridge()
                await bridge.connect_from_config({"servers": mcp_cfg["servers"]})
                count = bridge.register_all(agent.tools)
                console.print(f"[dim]Loaded {count} MCP tool(s)[/dim]")
        return await agent.run(task)

    try:
        with dashboard:
            result = asyncio.run(_run())

        # Update user profile after task completion
        try:
            from .user import load_user_profile
            profile = load_user_profile()
            agent._user_profile = profile
            asyncio.run(agent.update_user_profile(task, result))
        except Exception:
            pass

        # Display result via dashboard
        tools_used: dict[str, int] = {}
        if agent and agent.trace:
            for s in agent.trace:
                if s.action:
                    tools_used[s.action] = tools_used.get(s.action, 0) + 1

        failed = result.strip().startswith(("[FATAL]", "[MAX_STEPS]", "[DENIED]"))
        if failed:
            dashboard.add_error(result)
        dashboard.finish(result, tools_used)

        if recorder:
            gif_path = recorder.finish()
            console.print(f"\n[green]Demo recorded:[/green] {gif_path}")
        if failed:
            raise typer.Exit(1)
    except KeyboardInterrupt:
        agent.cancel()
        console.print("\n[yellow]Cancelled by user.[/yellow]")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", "-h"),
    port: int = typer.Option(8000, "--port", "-p"),
    env: str = typer.Option("dev", "--env", help="Environment: dev, staging, production"),
):
    """Start the web dashboard server."""
    import uvicorn

    _load_project_env(override=True)
    reload_config()

    is_prod = env == "production"
    env_style = "red" if is_prod else "green"
    docs_line = (
        "API docs: [dim]disabled in production[/dim]"
        if is_prod else
        f"API docs: [bold]http://{host}:{port}/api/docs[/bold]"
    )
    docs_note = " (docs disabled)" if is_prod else ""

    console.print(Panel.fit(
        f"[bold cyan]TaskTraceAI Dashboard[/bold cyan] v{__version__}\n"
        f"Server: [bold]http://{host}:{port}[/bold]\n"
        f"{docs_line}\n"
        f"Environment: [bold {env_style}]{env}[/bold {env_style}]{docs_note}",
        border_style="cyan",
    ))

    if is_prod:
        import os
        os.environ["ENV"] = "production"

    uvicorn.run(
        "tasktraceai.server.main:app",
        host=host, port=port,
        reload=not is_prod,
        log_level="warning" if is_prod else "info",
    )


@app.command()
def providers():
    """List available LLM providers."""
    table = Table(title="Available LLM Providers")
    table.add_column("Provider", style="cyan")
    table.add_column("Default Model", style="green")
    table.add_column("API Key Env", style="yellow")
    table.add_column("Vision", style="magenta")

    rows = [
        ("openai", "gpt-4o", "OPENAI_API_KEY", "yes"),
        ("anthropic", "claude-sonnet-4-6", "ANTHROPIC_API_KEY", "yes"),
        ("deepseek", "deepseek-chat", "DEEPSEEK_API_KEY", "no"),
        ("groq", "llama-3.3-70b-versatile", "GROQ_API_KEY", "no"),
        ("ollama", "llama3.2", "OLLAMA_HOST", "yes (local)"),
    ]
    for row in rows:
        table.add_row(*row)
    console.print(table)


@app.command()
def version():
    """Show version info."""
    console.print(f"TaskTraceAI v{__version__}")


def _run_init(provider: str = "", model: str = "", skip_probe: bool = False) -> None:
    """Interactive first-run setup: provider, credentials, and basic validation."""
    _load_project_env(override=True)
    reload_config()

    providers = ["deepseek", "openai", "anthropic", "groq", "ollama"]
    provider = provider.strip().lower()
    if provider and provider not in providers:
        console.print(f"[red]Invalid provider:[/red] {provider}")
        console.print(f"Choose from: {', '.join(providers)}")
        raise typer.Exit(1)

    if not provider:
        console.print(Panel.fit(
            "[bold cyan]TaskTraceAI Setup Wizard[/bold cyan]\n"
            "Step 1/4: choose your model provider",
            border_style="cyan",
        ))
        for idx, p in enumerate(providers, start=1):
            console.print(f"  {idx}. {p}")
        selected = typer.prompt("Select provider number", default="1")
        try:
            provider = providers[int(selected) - 1]
        except (ValueError, IndexError):
            console.print("[red]Invalid selection.[/red]")
            raise typer.Exit(1)

    selected_model = model.strip() or MODEL_DEFAULTS.get(provider, "deepseek-chat")
    project_root = Path.cwd()
    env_path = project_root / ".env"
    config_path = project_root / "tasktraceai.yaml"
    _ensure_gitignore_entry(project_root, ".env")

    console.print(f"\n[bold]Step 2/4[/bold] Configure provider: [cyan]{provider}[/cyan]")
    console.print(f"Model: [cyan]{selected_model}[/cyan] [dim](change with --model)[/dim]")
    if provider == "ollama":
        current_host = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        host = typer.prompt("OLLAMA_HOST", default=current_host)
        _upsert_env_file("OLLAMA_HOST", host, env_path)
        os.environ["OLLAMA_HOST"] = host
    else:
        key_env = PROVIDER_API_ENV[provider]
        current_val = os.getenv(key_env, "")
        masked = f"{current_val[:6]}...{current_val[-4:]}" if len(current_val) > 12 else ""
        if current_val:
            console.print(f"{key_env} already set: [dim]{masked}[/dim]")
            console.print("Choose N to keep this key and continue.")
            replace_key = typer.confirm("Replace current key?", default=False)
            if replace_key:
                console.print("Enter a new key to replace the current one.")
                current_val = ""
            else:
                console.print("Keeping current key.")
                if not env_path.exists() or key_env not in env_path.read_text(encoding="utf-8"):
                    console.print("The current key works for this terminal session.")
                    if typer.confirm("Also save it to this project .env for next time?", default=True):
                        _upsert_env_file(key_env, current_val, env_path)
                        console.print(f"[green]Saved[/green] {key_env} to .env")
                    else:
                        console.print("[yellow]Skipped .env save; this shell must keep the key set.[/yellow]")
        if not current_val:
            while True:
                if sys.stdin.isatty():
                    console.print(
                        f"Paste {key_env}. Nothing will appear while typing; "
                        "press Enter once, then you will see a masked preview."
                    )
                key_raw = _prompt_secret(f"Paste {key_env}")
                key, changed = _sanitize_secret(key_raw)
                if changed:
                    console.print("[yellow]Detected surrounding quotes and trimmed them.[/yellow]")
                if not key:
                    console.print(f"[red]{key_env} cannot be empty.[/red]")
                    continue
                console.print(
                    f"Captured key: [dim]{_mask_secret(key)}[/dim] "
                    f"(length={len(key)})"
                )
                if typer.confirm("Use this key?", default=True):
                    _upsert_env_file(key_env, key, env_path)
                    os.environ[key_env] = key
                    break
                console.print("[yellow]Key discarded. Paste again, or press Ctrl+C to cancel.[/yellow]")

    console.print("\n[bold]Step 3/4[/bold] Write config")
    _upsert_provider_in_config(provider, selected_model, config_path)
    console.print(f"[green]Configured[/green] provider/model in {config_path.name}")

    console.print("\n[bold]Step 4/4[/bold] Validate setup")
    cfg = load_config(str(config_path))
    llm_cfg = cfg.get("llm", {}) if isinstance(cfg, dict) else {}
    provider_cfg = llm_cfg.get("providers", {}).get(provider, {}) if isinstance(llm_cfg, dict) else {}
    api_key_env = provider_cfg.get("api_key_env", PROVIDER_API_ENV.get(provider, ""))
    host_env = provider_cfg.get("host_env", "OLLAMA_HOST")

    if skip_probe:
        console.print("[yellow]Live probe skipped.[/yellow]")
    else:
        ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
        if ok:
            console.print(f"[green]Probe passed:[/green] {detail}")
            cache_key = _credential_fingerprint(provider, selected_model, api_key_env, host_env)
            _remember_preflight_success(cache_key, detail)
        else:
            console.print(f"[red]Probe failed:[/red] {detail}")
            console.print("You can still inspect with: [dim]tasktraceai doctor[/dim]")
            raise typer.Exit(1)

    console.print("\n[green]Initialization complete.[/green]")
    console.print("Next:")
    console.print('  1. tasktraceai doctor')
    console.print('  2. tasktraceai run "Write hello.txt with one line of text"')


@app.command()
def init(
    provider: str = typer.Option(
        "",
        "--provider",
        "-p",
        help="Provider to initialize (openai, anthropic, deepseek, groq, ollama).",
    ),
    model: str = typer.Option(
        "",
        "--model",
        "-m",
        help="Model to use. Defaults to the recommended model for the selected provider.",
    ),
    skip_probe: bool = typer.Option(
        False,
        "--skip-probe",
        help="Skip live credential probe during initialization.",
    ),
):
    """Interactive first-run setup: provider, credentials, and basic validation."""
    _run_init(provider=provider, model=model, skip_probe=skip_probe)


@app.command()
def doctor(
    probe_credentials: bool = typer.Option(
        True,
        "--probe-credentials/--skip-probe-credentials",
        help="Run a live provider auth probe to catch invalid keys before first run.",
    ),
):
    """Check local setup for reliable first-run success."""
    _load_project_env(override=True)
    cfg = reload_config()
    provider, model = _get_defaults()
    resolved_provider, api_key_env_name, provider_source = _resolve_provider_inputs(provider)
    provider = resolved_provider
    llm_cfg = cfg.get("llm", {})
    providers = llm_cfg.get("providers", {}) if isinstance(llm_cfg, dict) else {}
    provider_cfg = providers.get(provider, {}) if isinstance(providers, dict) else {}
    api_key_env = api_key_env_name or provider_cfg.get("api_key_env", "")
    host_env = provider_cfg.get("host_env", "")
    ollama_host = (
        os.getenv(host_env, provider_cfg.get("default_host", "http://localhost:11434"))
        if host_env else ""
    )

    table = Table(title="TaskTraceAI Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status", style="bold")
    table.add_column("Detail", style="white")

    checks: list[tuple[str, bool, str]] = []
    checks.append((
        "Python version",
        sys.version_info >= (3, 11),
        f"{sys.version.split()[0]} (required >= 3.11)",
    ))
    config_exists = Path("tasktraceai.yaml").exists()
    config_source = get_config_source()
    config_detail = (
        f"{config_source.name} loaded from {config_source.parent}"
        if config_source else
        "tasktraceai.yaml in project root"
    )
    checks.append(("Config file", config_exists, config_detail))
    playwright_path = shutil.which("playwright")
    checks.append((
        "Playwright CLI",
        playwright_path is not None,
        f"Found at {playwright_path}" if playwright_path else
        "Install with: pip install playwright && playwright install chromium",
    ))
    checks.append((
        "Resolved provider",
        True,
        f"{provider} (source: {provider_source})",
    ))

    if provider == "ollama":
        if probe_credentials:
            ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
            checks.append(("Ollama endpoint (live probe)", ok, detail))
        else:
            checks.append(("Ollama endpoint", True, f"Skipped live probe ({ollama_host})"))
    elif api_key_env:
        has_key = bool(os.getenv(api_key_env))
        key_msg = f"{api_key_env} is {'set' if has_key else 'missing'}"
        if provider == "deepseek" and not has_key and os.getenv("OPENAI_API_KEY"):
            key_msg += "; OPENAI_API_KEY is set (not used for deepseek)"
        checks.append((f"{provider} API key", has_key, key_msg))
        if probe_credentials:
            if has_key:
                ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
                checks.append((f"{provider} credential probe", ok, detail))
            else:
                checks.append((f"{provider} credential probe", False, f"Cannot probe: {api_key_env} is missing"))
        else:
            checks.append((f"{provider} credential probe", True, "Skipped live probe"))
    else:
        checks.append(("Provider credentials", False, f"No credential mapping found for '{provider}'"))

    checks.append(("Default provider/model", True, f"{provider}/{model}"))

    for name, ok, detail in checks:
        table.add_row(name, "[green]PASS[/green]" if ok else "[red]FAIL[/red]", detail)
    console.print(table)

    failed = [item for item in checks if not item[1]]
    if failed:
        console.print("\n[yellow]Suggested next actions:[/yellow]")
        console.print("  1. Configure provider credentials in .env or shell")
        console.print("  2. Run `playwright install chromium` for browser automation")
        console.print("  3. If tasks appear stuck at planning, set a shorter model timeout:")
        console.print("     [dim]$env:TASKTRACEAI_LLM_TIMEOUT='30'[/dim]")
        console.print("  4. If your network blocks provider APIs, retry doctor with:")
        console.print("     [dim]tasktraceai doctor --skip-probe-credentials[/dim]")
        console.print("  5. Retry with a minimal task:")
        console.print("     [dim]tasktraceai run \"Write hello.txt with one line of text\"[/dim]")
        raise typer.Exit(1)

    console.print("\n[green]Environment looks ready for first run.[/green]")


@app.command(name="doctor-json")
def doctor_json(
    probe_credentials: bool = typer.Option(
        True,
        "--probe-credentials/--skip-probe-credentials",
        help="Run a live provider auth probe to catch invalid keys before first run.",
    ),
):
    """Emit machine-readable setup diagnostics."""
    _load_project_env(override=True)
    cfg = reload_config()
    provider, model = _get_defaults()
    resolved_provider, api_key_env_name, provider_source = _resolve_provider_inputs(provider)
    provider = resolved_provider
    llm_cfg = cfg.get("llm", {})
    providers = llm_cfg.get("providers", {}) if isinstance(llm_cfg, dict) else {}
    provider_cfg = providers.get(provider, {}) if isinstance(providers, dict) else {}
    api_key_env = api_key_env_name or provider_cfg.get("api_key_env", "")
    host_env = provider_cfg.get("host_env", "")
    ollama_host = (
        os.getenv(host_env, provider_cfg.get("default_host", "http://localhost:11434"))
        if host_env else ""
    )

    config_source = get_config_source()
    config_detail = (
        f"{config_source.name} loaded from {config_source.parent}"
        if config_source else
        "tasktraceai.yaml in project root"
    )
    playwright_path = shutil.which("playwright")

    checks: list[dict[str, object]] = [
        {
            "name": "python_version",
            "ok": sys.version_info >= (3, 11),
            "detail": f"{sys.version.split()[0]} (required >= 3.11)",
        },
        {
            "name": "config_file",
            "ok": Path("tasktraceai.yaml").exists(),
            "detail": config_detail,
        },
        {
            "name": "playwright_cli",
            "ok": playwright_path is not None,
            "detail": (
                f"Found at {playwright_path}" if playwright_path else
                "Install with: pip install playwright && playwright install chromium"
            ),
        },
        {
            "name": "resolved_provider",
            "ok": True,
            "detail": f"{provider} (source: {provider_source})",
        },
    ]

    if provider == "ollama":
        if probe_credentials:
            ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
            checks.append({"name": "ollama_endpoint_probe", "ok": ok, "detail": detail})
        else:
            checks.append({"name": "ollama_endpoint_probe", "ok": True, "detail": f"skipped ({ollama_host})"})
    elif api_key_env:
        has_key = bool(os.getenv(api_key_env))
        key_detail = f"{api_key_env} is {'set' if has_key else 'missing'}"
        if provider == "deepseek" and not has_key and os.getenv("OPENAI_API_KEY"):
            key_detail += "; OPENAI_API_KEY is set (not used for deepseek)"
        checks.append({
            "name": "provider_credentials",
            "ok": has_key,
            "detail": key_detail,
        })
        if probe_credentials:
            if has_key:
                ok, detail = _probe_provider_credentials(provider, provider_cfg, api_key_env, host_env)
                checks.append({"name": "provider_credentials_probe", "ok": ok, "detail": detail})
            else:
                checks.append({
                    "name": "provider_credentials_probe",
                    "ok": False,
                    "detail": f"Cannot probe: {api_key_env} is missing",
                })
        else:
            checks.append({"name": "provider_credentials_probe", "ok": True, "detail": "skipped"})
    else:
        checks.append({
            "name": "provider_credentials",
            "ok": False,
            "detail": f"No credential mapping found for '{provider}'",
        })

    checks.append({"name": "default_provider_model", "ok": True, "detail": f"{provider}/{model}"})

    payload = {
        "ok": all(bool(c["ok"]) for c in checks),
        "provider": provider,
        "model": model,
        "probe_credentials": probe_credentials,
        "checks": checks,
    }
    console.print_json(data=payload)
    if not payload["ok"]:
        raise typer.Exit(1)


# -- MCP subcommand group --

mcp_app = typer.Typer(help="MCP server and tool management", add_completion=False)


@mcp_app.command(name="serve")
def mcp_serve():
    """Run as a stdio MCP server (for Claude Desktop, etc.)."""
    from .mcp.server import MCPServer
    from .tools import create_standalone_registry

    setup_logging()
    cfg = load_config()
    wd = cfg.get("agent", {}).get("working_dir", ".")

    registry = create_standalone_registry(wd)

    server = MCPServer()
    server.set_tool_executor(lambda name, args: registry.execute(name, args))
    server.set_tool_schemas(registry.get_schemas())

    console.print("[bold cyan]TaskTraceAI MCP Server[/bold cyan] - listening on stdio", file=sys.stderr)
    asyncio.run(server.run_stdio())


@mcp_app.command(name="list")
def mcp_list():
    """List tools exposed by the MCP server."""
    from .tools import create_standalone_registry

    cfg = load_config()
    wd = cfg.get("agent", {}).get("working_dir", ".")
    registry = create_standalone_registry(wd)

    table = Table(title="MCP Tools")
    table.add_column("Name", style="cyan")
    table.add_column("Parameters", style="yellow")
    table.add_column("Description", style="white")

    for schema in registry.get_schemas():
        name = schema.get("name", "?")
        desc = schema.get("description", "")
        params = schema.get("parameters", {}).get("properties", {})
        param_str = ", ".join(params.keys()) if params else "-"
        table.add_row(name, param_str, desc)

    console.print(table)


@mcp_app.command(name="call")
def mcp_call(
    tool: str = typer.Argument(..., help="Tool name to invoke"),
    args: str = typer.Option("{}", "--args", "-a", help="JSON arguments for the tool"),
):
    """Call an MCP tool directly."""
    from .tools import create_standalone_registry

    cfg = load_config()
    wd = cfg.get("agent", {}).get("working_dir", ".")
    registry = create_standalone_registry(wd)

    if tool not in registry:
        console.print(f"[red]Unknown tool:[/red] {tool}")
        console.print(f"Available: {', '.join(registry.tool_names)}")
        raise typer.Exit(1)

    try:
        arguments = json.loads(args)
    except json.JSONDecodeError as e:
        console.print(f"[red]Invalid JSON args:[/red] {e}")
        raise typer.Exit(1)

    console.print(f"[bold]Calling[/bold] {tool} with {arguments}")

    async def _call():
        return await registry.execute(tool, arguments)

    result = asyncio.run(_call())
    console.print(Panel(result, title=f"[bold green]{tool} result[/bold green]", border_style="green"))


app.add_typer(mcp_app, name="mcp")

# -- Swarm subcommand group --

swarm_app = typer.Typer(help="Multi-agent swarm collaboration", add_completion=False)


@swarm_app.command(name="run")
def swarm_run(
    task: str = typer.Argument(..., help="The task for the swarm to execute"),
    roles: str = typer.Option("coder,reviewer", "--roles", "-r", help="Comma-separated role names"),
    aggregation: str = typer.Option("sequential", "--mode", "-m", help="sequential, parallel, voting"),
    provider: str = typer.Option("", "--provider", "-p", help=PROVIDER_HELP),
    model: str = typer.Option("", "--model", help="Model for coordinator"),
    max_rounds: int = typer.Option(10, "--max-rounds", help="Maximum rounds"),
):
    """Execute a task with a multi-agent swarm."""
    from .swarm import SwarmOrchestrator, SwarmConfig
    from .llm import create_llm

    # Re-load .env each run so users can edit credentials without restarting shell.
    _load_project_env(override=True)
    reload_config()

    default_provider, default_model = _get_defaults()
    provider = provider or default_provider
    model = model or default_model

    role_list = [r.strip() for r in roles.split(",")]
    config = SwarmConfig(
        roles=role_list, coordinator_model=model,
        aggregation=aggregation, max_rounds=max_rounds, verbose=True,
    )

    console.print(Panel.fit(
        f"[bold cyan]TaskTraceAI Swarm[/bold cyan]\n"
        f"Task: {task[:100]}\n"
        f"Roles: {', '.join(role_list)} | Mode: {aggregation}",
        border_style="cyan",
    ))

    async def _run():
        orch = SwarmOrchestrator(lambda: create_llm(provider))
        return await orch.run(task, config)

    try:
        result = asyncio.run(_run())
        if result.success:
            console.print(Panel(result.synthesis, title="[bold green]Swarm Result[/bold green]", border_style="green"))
        else:
            console.print(f"[red]Swarm failed:[/red] {result.error}")
    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled.[/yellow]")


# -- Workflow subcommand --

@app.command(name="workflow-run")
def workflow_run(
    workflow_file: str = typer.Argument(..., help="Path to workflow YAML/JSON definition"),
):
    """Execute a workflow from a YAML or JSON definition file."""
    from .workflow import WorkflowEngine, Workflow, WorkflowNode, WorkflowEdge
    from .llm import create_llm

    wf_path = Path(workflow_file)
    if not wf_path.exists():
        console.print(f"[red]Workflow file not found:[/red] {workflow_file}")
        raise typer.Exit(1)

    data = wf_path.read_text(encoding="utf-8")
    if wf_path.suffix in (".yaml", ".yml"):
        import yaml  # type: ignore[import-untyped]
        wf_dict = yaml.safe_load(data)
    else:
        wf_dict = json.loads(data)

    workflow = Workflow(
        id=wf_dict.get("id", str(uuid.uuid4())[:8]),
        name=wf_dict.get("name", "Workflow"),
        nodes=[WorkflowNode(**n) for n in wf_dict.get("nodes", [])],
        edges=[WorkflowEdge(**e) for e in wf_dict.get("edges", [])],
        start_node=wf_dict.get("start_node", ""),
    )

    console.print(f"[bold cyan]Running workflow:[/bold cyan] {workflow.name}")

    async def _run():
        from .agent import Agent, AgentConfig

        provider, _ = _get_defaults()
        llm = create_llm(provider)
        engine = WorkflowEngine(
            lambda: Agent(llm=llm, config=AgentConfig(max_steps=20, verbose=False)),
            llm,
        )
        return await engine.run(workflow)

    result = asyncio.run(_run())
    if result.status == "completed":
        console.print(f"[green]Workflow completed:[/green] {len(result.node_results)} nodes executed")
    elif result.status == "paused":
        console.print(f"[yellow]Workflow paused at:[/yellow] {result.current_node}")
    else:
        console.print(f"[red]Workflow failed:[/red] {result.error}")


app.add_typer(swarm_app, name="swarm")

# -- User profile commands --


@app.command(name="schedule-add")
def schedule_add(
    name: str = typer.Argument(..., help="Name for the scheduled task"),
    task: str = typer.Argument(..., help="The task to run on schedule"),
    cron: str = typer.Option("1h", "--every", "-e", help="Schedule interval: 30m, 1h, daily, etc."),
):
    """Schedule a recurring agent task."""
    from .scheduler import TaskScheduler

    async def _noop(t): return ""
    s = TaskScheduler(_noop)
    t = s.add(name, task, cron)
    console.print(f"[green]Scheduled:[/green] {t.name} [dim](id={t.id})[/dim] every {cron}")


@app.command(name="schedule-list")
def schedule_list():
    """List scheduled tasks."""
    from .scheduler import TaskScheduler

    async def _noop(t): return ""
    s = TaskScheduler(_noop)
    tasks = s.list_tasks()

    if not tasks:
        console.print("[dim]No scheduled tasks.[/dim]")
        return

    table = Table(title="Scheduled Tasks")
    table.add_column("ID", style="dim")
    table.add_column("Name", style="cyan")
    table.add_column("Task", style="white")
    table.add_column("Every", style="yellow")
    table.add_column("Runs", style="green")

    for t in tasks:
        table.add_row(t.id[:8], t.name, t.task[:60], t.cron, str(t.run_count))

    console.print(table)


@app.command(name="schedule-remove")
def schedule_remove(task_id: str = typer.Argument(..., help="Task ID to remove")):
    """Remove a scheduled task."""
    from .scheduler import TaskScheduler

    async def _noop(t): return ""
    s = TaskScheduler(_noop)
    if s.remove(task_id):
        console.print(f"[green]Removed:[/green] {task_id}")
    else:
        console.print(f"[red]Not found:[/red] {task_id}")


@app.command(name="checkpoint-list")
def checkpoint_list():
    """List saved agent checkpoints."""
    from .agent import Agent, AgentConfig

    config = AgentConfig(max_steps=1, verbose=False)
    agent = Agent(llm=None, config=config)  # LLM not needed for listing

    ckpts = agent.list_checkpoints()
    if not ckpts:
        console.print("[dim]No checkpoints found.[/dim]")
        return

    table = Table(title="Agent Checkpoints")
    table.add_column("Run ID", style="cyan")
    table.add_column("Steps", style="green")
    table.add_column("File", style="dim")

    for ckpt in ckpts:
        table.add_row(ckpt["run_id"][:16], str(ckpt["steps"]), ckpt["file"])

    console.print(table)


@app.command(name="user-show")
def user_show():
    """Display the learned user profile."""
    from .user import load_user_profile

    profile = load_user_profile()

    if profile.total_interactions == 0:
        console.print("[dim]No user profile yet. Run some tasks to build one.[/dim]")
        return

    table = Table(title=f"User Profile - {profile.total_interactions} interactions")
    table.add_column("Field", style="cyan")
    table.add_column("Value", style="white")

    fields = [
        ("Name", profile.name or "(not set)"),
        ("Skill Level", profile.skill_level),
        ("Communication", profile.communication_style or "(not learned yet)"),
        ("Tone", profile.tone_preference or "(not learned yet)"),
        ("Working Style", profile.working_style or "(not learned yet)"),
        ("Code Style", profile.code_style or "(not learned yet)"),
        ("Output Format", profile.output_format or "(not learned yet)"),
        ("Languages", ", ".join(profile.primary_languages) or "(not learned yet)"),
        ("Preferred Tools", ", ".join(profile.preferred_tools) or "(not learned yet)"),
        ("Common Tasks", ", ".join(profile.common_tasks) or "(not learned yet)"),
        ("Personality", ", ".join(profile.personality_traits) or "(not learned yet)"),
        ("First Seen", profile.first_seen[:19] if profile.first_seen else "-"),
        ("Last Seen", profile.last_seen[:19] if profile.last_seen else "-"),
    ]
    for field, value in fields:
        table.add_row(field, str(value)[:80])

    console.print(table)

    if profile.recent_observations:
        console.print("\n[bold]Recent Observations:[/bold]")
        for obs in profile.recent_observations[-5:]:
            console.print(f"  [dim]- {obs}[/dim]")


@app.command(name="user-reset")
def user_reset():
    """Reset the user profile to blank."""
    from .user import save_user_profile
    from .user.profile import UserProfile

    profile = UserProfile()
    save_user_profile(profile)
    console.print("[yellow]User profile reset.[/yellow]")


@app.command()
def chat(
    provider: str = typer.Option("", "--provider", "-p", help=PROVIDER_HELP),
    model: str = typer.Option("", "--model", "-m", help="Model name"),
    api_key: Optional[str] = typer.Option(None, "--api-key", "-k", help="API key"),
):
    """Interactive chat mode with the LLM (no tools)."""
    from .llm import create_llm, Message

    default_provider, default_model = _get_defaults()
    provider = provider or default_provider
    model = model or default_model

    try:
        llm = create_llm(provider, api_key=api_key)
    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1)

    messages: list[Message] = []
    console.print(f"[bold cyan]TaskTraceAI Chat[/bold cyan] - {provider}/{model} - /exit to quit\n")

    while True:
        try:
            user_input = console.input("[bold green]You>[/bold green] ")
        except (EOFError, KeyboardInterrupt):
            break
        if user_input.lower() in ("/exit", "/quit"):
            break

        messages.append(Message(role="user", content=user_input))

        async def _chat():
            return await llm.chat(messages, model=model)

        try:
            response = asyncio.run(_chat())
            messages.append(Message(role="assistant", content=response))
            console.print(f"[bold blue]Agent>[/bold blue] {response}\n")
        except Exception as e:
            console.print(f"[red]Error:[/red] {e}\n")

    console.print("\n[yellow]Goodbye![/yellow]")


if __name__ == "__main__":
    app()
