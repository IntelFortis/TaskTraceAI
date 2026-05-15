"""Terminal UI - Rich-powered live agent dashboard.

Design principles:
- Progressive Disclosure: tool output collapsed by default, details on demand
- Process Visibility: every step shown as it happens
- Peak-End Rule: summary panel highlights the best moments
- Aesthetic-Usability: dark cyberpunk theme with semantic colors
"""

from __future__ import annotations

import time
import sys as _sys

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.text import Text
from rich.style import Style
from rich.columns import Columns
from rich import box

# ═══════════════════════════════════════════════════════
# Color Theme — Cyberpunk Dark
# ═══════════════════════════════════════════════════════

THEME = {
    "bg": "#0d1117",
    "surface": "#161b22",
    "border": "#30363d",
    "accent": "#58a6ff",
    "accent_dim": "#1f6feb",
    "success": "#3fb950",
    "warning": "#d29922",
    "danger": "#f85149",
    "text": "#c9d1d9",
    "text_dim": "#8b949e",
    "text_bright": "#f0f6fc",
    "thought": "#a371f7",     # purple — thinking
    "action": "#58a6ff",      # blue — doing
    "observation": "#3fb950", # green — result
    "error": "#f85149",       # red — error
    "tool_shell": "#79c0ff",
    "tool_file": "#d2a8ff",
    "tool_web": "#a5d6ff",
    "tool_python": "#ffa657",
    "tool_browser": "#ff7b72",
    "tool_finish": "#56d364",
}

TOOL_COLORS = {
    "shell": THEME["tool_shell"],
    "read_file": THEME["tool_file"],
    "write_file": THEME["tool_file"],
    "edit_file": THEME["tool_file"],
    "web_search": THEME["tool_web"],
    "web_fetch": THEME["tool_web"],
    "python": THEME["tool_python"],
    "browser_navigate": THEME["tool_browser"],
    "browser_click": THEME["tool_browser"],
    "browser_type": THEME["tool_browser"],
    "browser_screenshot": THEME["tool_browser"],
    "browser_get_text": THEME["tool_browser"],
    "browser_evaluate": THEME["tool_browser"],
    "computer_use": THEME["tool_browser"],
    "computer_use_vision": THEME["tool_browser"],
    "think": THEME["thought"],
    "finish": THEME["tool_finish"],
}

SPINNER_STYLE = "dots"

def _ensure_utf8():
    """Force stdout to UTF-8 for proper terminal rendering."""
    try:
        if hasattr(_sys.stdout, "reconfigure"):
            _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_ensure_utf8()

console = Console(highlight=False, force_terminal=True, legacy_windows=False)


# ═══════════════════════════════════════════════════════
# Splash Screen
# ═══════════════════════════════════════════════════════

SPLASH = r"""[bold {accent}]
   ___           _  __  __          _
  / _ \ _ __    (_)/ _| \ \        / \
 | | | | '_ \   | |  _|  \ \  /\  / / \
 | |_| | | | |  | | |     \ \/  \/ / _ \
  \___/|_| |_| _/ |_|      \__/\__/_/ \_\
             |__/
[/bold {accent}]
[dim {text_dim}]Local-first AI operator for desktop and browser workflows with auditable traces[/dim {text_dim}]
"""

# ASCII-safe fallback for Windows GBK terminals
SPLASH_ASCII = """[bold {accent}]
  ___           _  __  __          _
 / _ \\ _ __    (_)/ _| \\ \\        / \\
| | | | '_ \\   | |  _|  \\ \\  /\\  / / \\
| |_| | | | |  | | |     \\ \\/  \\/ / _ \\
 \\___/|_| |_| _/ |_|      \\__/\\__/_/ \\_\\
            |__/
[/bold {accent}]
[dim {text_dim}]Local-first AI operator for desktop and browser workflows with auditable traces[/dim {text_dim}]
"""


def show_splash():
    """Display the TaskTraceAI splash screen."""
    splash = SPLASH.format(**THEME)
    console.print(splash)
    console.print()


# ═══════════════════════════════════════════════════════
# Status Bar
# ═══════════════════════════════════════════════════════

def render_status_bar(
    model: str = "",
    step: int = 0,
    max_steps: int = 50,
    elapsed: float = 0.0,
    tokens: int = 0,
    errors: int = 0,
    state: str = "thinking",
) -> Panel:
    """Render the bottom status bar."""

    state_icons = {
        "planning": ("[*]", THEME["warning"]),
        "thinking": ("...", THEME["accent"]),
        "acting": (">>", THEME["success"]),
        "observing": ("(o)", THEME["text"]),
        "done": ("OK", THEME["success"]),
        "error": ("!!", THEME["danger"]),
        "idle": ("--", THEME["text_dim"]),
        "waiting_approval": ("??", THEME["warning"]),
    }
    icon, color = state_icons.get(state, ("●", THEME["text_dim"]))

    items = [
        Text(f" {icon} ", style=color),
        Text(f"{model} ", style=THEME["text_dim"]),
        Text(f"│ Step {step}/{max_steps} ", style=THEME["text"]),
    ]
    if elapsed > 0:
        items.append(Text(f"│ {elapsed:.1f}s ", style=THEME["text_dim"]))
    if tokens > 0:
        items.append(Text(f"│ {tokens} tokens ", style=THEME["text_dim"]))
    if errors > 0:
        items.append(Text(f"│ {errors} errors ", style=THEME["danger"]))

    return Panel(
        Text.assemble(*items),
        style=Style(color=THEME["border"]),
        box=box.HORIZONTALS,
    )


# ═══════════════════════════════════════════════════════
# Step Panel
# ═══════════════════════════════════════════════════════

def render_step_panel(
    step_num: int,
    thought: str = "",
    action: str = "",
    observation: str = "",
    is_active: bool = False,
    tool_output_collapsed: bool = True,
) -> Panel:
    """Render a single agent step as a styled panel."""

    tool_color = TOOL_COLORS.get(action, THEME["accent"])
    border_style = Style(color=tool_color, bold=is_active)
    if not is_active:
        border_style = Style(color=THEME["border"])

    # Header
    header_parts = [Text(f"Step {step_num}", style=THEME["text_bright"] + " bold")]
    if action:
        header_parts.append(Text(f"  [{action}]", style=tool_color))

    content_parts = []

    # Thought (always visible, truncated)
    if thought:
        thought_display = thought[:200] + "..." if len(thought) > 200 else thought
        content_parts.append(Text(f"  {thought_display}", style=THEME["text_dim"]))
        content_parts.append(Text(""))

    # Observation (collapsible)
    if observation:
        obs_text = str(observation)[:500]
        if len(str(observation)) > 500 and tool_output_collapsed:
            obs_text += f"\n  ... ({len(str(observation)) - 500} more chars, expand to see all)"
        content_parts.append(Text(f"  {obs_text}", style=Style(color=THEME["text_dim"], italic=True)))

    return Panel(
        Text.assemble(*content_parts) if content_parts else Text("  ...", style=THEME["text_dim"]),
        title=Text.assemble(*header_parts),
        border_style=border_style,
        box=box.ROUNDED,
        padding=(0, 1),
    )


# ═══════════════════════════════════════════════════════
# Plan Preview
# ═══════════════════════════════════════════════════════

def render_plan_preview(plan_text: str) -> Panel:
    """Render the planner's plan as a scrollable preview."""
    lines = plan_text.strip().split("\n")
    content = Text()
    for line in lines[:20]:
        content.append(line + "\n", style=THEME["text_dim"])
    if len(lines) > 20:
        content.append(f"\n... ({len(lines) - 20} more lines)", style=THEME["text_dim"])

    return Panel(
        content,
        title=Text(" PLAN ", style=THEME["warning"] + " bold"),
        border_style=Style(color=THEME["warning"]),
        box=box.ROUNDED,
    )


# ═══════════════════════════════════════════════════════
# Summary Panel (Peak-End Rule)
# ═══════════════════════════════════════════════════════

def render_summary_panel(
    result: str,
    steps: int,
    elapsed: float,
    tools_used: dict[str, int],
    errors: int = 0,
    highlights: list[str] | None = None,
) -> Panel:
    """Render a gorgeous summary when the agent finishes."""

    failed = errors > 0 or result.strip().startswith(("[FATAL]", "[MAX_STEPS]", "[CANCELLED]", "[DENIED]"))
    accent = THEME["danger"] if failed else THEME["success"]
    title = " RUN FAILED " if failed else " MISSION COMPLETE "
    result_label = "ERROR" if failed else "RESULT"

    content = Text()

    # Result header
    content.append(f"\n  {result_label}\n", style=accent + " bold")
    content.append("  " + "─" * 50 + "\n", style=THEME["border"])
    result_display = result[:300] + "..." if len(result) > 300 else result
    content.append(f"  {result_display}\n\n", style=THEME["text_bright"])

    # Stats
    content.append("  STATS\n", style=THEME["accent"] + " bold")
    content.append("  " + "─" * 50 + "\n", style=THEME["border"])
    content.append(f"  Total Steps: {steps}    Elapsed: {elapsed:.1f}s    Errors: {errors}\n", style=THEME["text_bright"])

    # Tool usage
    if tools_used:
        content.append("\n  TOOLS USED\n", style=THEME["accent"] + " bold")
        content.append("  " + "─" * 50 + "\n", style=THEME["border"])
        for tool, count in sorted(tools_used.items(), key=lambda x: -x[1]):
            color = TOOL_COLORS.get(tool, THEME["text"])
            bar = "█" * min(count, 20)
            content.append("  ", style=THEME["text_dim"])
            content.append(f"{tool:20s}", style=color)
            content.append(f" {bar} x{count}\n", style=THEME["text_dim"])

    # Highlights
    if highlights:
        content.append("\n  HIGHLIGHTS\n", style=THEME["warning"] + " bold")
        content.append("  " + "─" * 50 + "\n", style=THEME["border"])
        for h in highlights:
            content.append(f"  ✦ {h}\n", style=THEME["text"])

    return Panel(
        content,
        title=Text(title, style=accent + " bold"),
        border_style=Style(color=accent),
        box=box.DOUBLE,
        padding=(1, 2),
    )


# ═══════════════════════════════════════════════════════
# Permission Prompt
# ═══════════════════════════════════════════════════════

def render_permission_prompt(
    tool_name: str,
    tool_input: dict,
    risk_level: str = "moderate",
) -> Panel:
    """Render a permission prompt for high-risk tool calls."""

    risk_colors = {
        "safe": THEME["success"],
        "moderate": THEME["warning"],
        "dangerous": THEME["danger"],
    }
    color = risk_colors.get(risk_level, THEME["warning"])

    content = Text()
    content.append(f"\n  Tool: {tool_name}\n", style=THEME["text_bright"] + " bold")
    content.append(f"  Risk: {risk_level.upper()}\n", style=color + " bold")
    content.append("  Input: ", style=THEME["text_dim"])
    input_str = str(tool_input)[:200]
    content.append(f"{input_str}\n\n", style=THEME["text"])
    content.append("  [Y] Allow  [N] Deny  [A] Allow All  [S] Skip\n", style=THEME["text_dim"])

    return Panel(
        content,
        title=Text(" PERMISSION REQUIRED ", style=color + " bold"),
        border_style=Style(color=color),
        box=box.ROUNDED,
    )


# ═══════════════════════════════════════════════════════
# Live Agent Dashboard
# ═══════════════════════════════════════════════════════

class AgentLiveDashboard:
    """Real-time streaming agent dashboard using Rich Live.

    Usage:
        dashboard = AgentLiveDashboard(model="claude-sonnet-4-6", max_steps=50)
        with dashboard:
            dashboard.update_plan("Step 1: ... Step 2: ...")
            dashboard.add_step(thought="I need to...", action="shell", observation="...")
            dashboard.finish(result="Task completed!", tools_used={"shell": 3, "python": 1})
    """

    def __init__(
        self,
        model: str = "deepseek-chat",
        max_steps: int = 50,
        verbose: bool = True,
    ):
        self.model = model
        self.max_steps = max_steps
        self.verbose = verbose
        self._live: Live | None = None
        self._steps: list[dict] = []
        self._plan: str = ""
        self._start_time = time.time()
        self._tokens = 0
        self._errors = 0
        self._state = "planning"
        self._active_action = ""
        if not verbose:
            return

    def _build_layout(self) -> Layout:
        """Build the full dashboard layout."""
        layout = Layout()
        layout.split(
            Layout(name="header", size=1),
            Layout(name="plan", size=3),
            Layout(name="body"),
            Layout(name="status", size=1),
        )
        layout["header"].update(
            Panel(
                Text(" TaskTraceAI ", style=THEME["accent"] + " bold"),
                style=Style(color=THEME["border"]),
                box=box.HORIZONTALS,
            )
        )
        plan_text = self._plan or "Preparing..."
        layout["plan"].update(
            Panel(Text(plan_text, style=THEME["warning"]),
                  title=Text(" PLAN ", style=THEME["warning"] + " bold"),
                  border_style=Style(color=THEME["warning"]), box=box.ROUNDED)
        )
        if self._steps:
            step_panels = []
            for i, s in enumerate(self._steps[-10:]):
                is_last = (i == len(self._steps[-10:]) - 1)
                step_panels.append(render_step_panel(
                    s["num"], s["thought"], s["action"],
                    s["observation"], is_active=is_last,
                ))
            layout["body"].update(
                Panel(
                    Columns(step_panels) if step_panels else Text("No completed steps yet.", style=THEME["text_dim"]),
                    title=Text(" RECENT STEPS ", style=THEME["accent"] + " bold"),
                    border_style=Style(color=THEME["border"]),
                    box=box.ROUNDED,
                )
            )
        else:
            waiting_message = {
                "planning": "Waiting for the model to return a plan...",
                "thinking": "Waiting for the model to choose the next action...",
                "acting": self._active_action or "Running the selected action...",
                "waiting_approval": self._active_action or "Waiting for approval...",
                "error": "Run stopped because an error occurred.",
            }.get(self._state, "Waiting for the first action...")
            body_title = " APPROVAL REQUIRED " if self._state == "waiting_approval" else (
                " CURRENT ACTION " if self._state == "acting" else " CURRENT STATUS "
            )
            layout["body"].update(
                Panel(Text(f"\n  {waiting_message}\n", style=THEME["text_dim"]),
                      title=Text(body_title, style=THEME["accent"] + " bold"),
                      border_style=Style(color=THEME["border"]), box=box.ROUNDED)
            )
        layout["status"].update(render_status_bar(
            self.model, len(self._steps), self.max_steps,
            time.time() - self._start_time, self._tokens, self._errors, self._state,
        ))
        return layout

    def __enter__(self) -> "AgentLiveDashboard":
        if self.verbose:
            self._live = Live(
                self._build_layout(),
                console=console,
                refresh_per_second=8,
                screen=True,
                transient=True,
            )
            self._live.start()
        return self

    def __exit__(self, *args):
        if self._live:
            self._live.stop()

    def pause(self):
        """Temporarily stop live rendering so an interactive prompt is visible."""
        if self._live:
            self._live.stop()
            self._live = None

    def resume(self):
        """Resume live rendering after an interactive prompt."""
        if self.verbose and self._live is None:
            self._live = Live(
                self._build_layout(),
                console=console,
                refresh_per_second=8,
                screen=True,
                transient=True,
            )
            self._live.start()

    def update_plan(self, plan_text: str):
        """Show the plan to the user."""
        self._plan = plan_text
        self._state = "planning"
        if self._live:
            self._live.update(self._build_layout())
        elif self.verbose:
            console.print(render_plan_preview(plan_text))

    def add_step(self, thought: str = "", action: str = "", observation: str = ""):
        """Record a completed agent step."""
        self._steps.append({
            "num": len(self._steps) + 1,
            "thought": thought,
            "action": action,
            "observation": observation,
        })
        self._state = "observing" if observation else "acting"
        if self._live:
            self._live.update(self._build_layout())
        elif self.verbose:
            console.print(render_step_panel(
                len(self._steps), thought, action, observation,
            ))

    def set_thinking(self):
        """Indicate the agent is thinking (LLM call in progress)."""
        self._state = "thinking"
        if self._live:
            self._live.update(self._build_layout())

    def set_acting(self, action: str = "", thought: str = ""):
        """Indicate the agent is executing a selected action."""
        self._state = "acting"
        action_label = action or "tool"
        self._active_action = f"Running {action_label}..."
        if thought:
            self._active_action += f"\n\n  {thought}"
        if self._live:
            self._live.update(self._build_layout())

    def set_waiting_approval(self, action: str = "", description: str = ""):
        """Indicate the agent is blocked on a human approval prompt."""
        self._state = "waiting_approval"
        action_label = action or "action"
        self._active_action = f"Waiting for approval: {action_label}"
        if description:
            self._active_action += f"\n\n  {description}"
        if self._live:
            self._live.update(self._build_layout())

    def add_error(self, error: str):
        """Record an error."""
        self._errors += 1
        self._state = "error"
        if self._live:
            self._live.update(self._build_layout())

    def add_tokens(self, count: int):
        """Track token usage."""
        self._tokens += count

    def finish(
        self,
        result: str,
        tools_used: dict[str, int] | None = None,
        highlights: list[str] | None = None,
    ):
        """Display the final summary panel."""
        failed = self._errors > 0 or result.strip().startswith(("[FATAL]", "[MAX_STEPS]", "[CANCELLED]", "[DENIED]"))
        self._state = "error" if failed else "done"
        elapsed = time.time() - self._start_time
        if self._live:
            self._live.stop()
            self._live = None

        console.print(render_summary_panel(
            result, len(self._steps), elapsed,
            tools_used or {}, self._errors, highlights,
        ))

    @property
    def step_count(self) -> int:
        return len(self._steps)
