"""Core agent loop with structured logging and metrics."""

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, cast

from .llm.base import LLMProvider, Message
from .tools.registry import ToolRegistry
from .memory.store import MemoryStore
from .planning.planner import Planner
from .computer.controller import ComputerController
from .logging import get_logger, AgentMetrics, generate_id


@dataclass
class AgentStep:
    step_num: int
    thought: str
    action: str | None
    action_input: dict[str, Any] | None
    observation: str | None
    timestamp: str


@dataclass
class AgentConfig:
    model: str = "gpt-4o"
    max_steps: int = 50
    temperature: float = 0.7
    max_tokens: int = 4096
    enable_computer_control: bool = False
    enable_computer_vision: bool = False
    enable_browser: bool = False
    working_dir: str = "."
    verbose: bool = True
    allowed_directories: list[str] = field(default_factory=lambda: ["."])
    stream_steps: bool = False
    step_callback: Any = None  # async callable(AgentStep) for streaming
    plan_callback: Any = None  # async callable(plan_text) when plan is created
    permission_callback: Any = None  # async/sync callable(tool, input, risk, description) -> bool
    checkpoint_dir: str = ""
    checkpoint_every: int = 0  # 0 = disabled, N = save every N steps
    resume_from: str = ""  # run_id to resume from
    permission_mode: str = "confirm"

    def __post_init__(self) -> None:
        from .security.permissions import normalize_permission_mode

        self.permission_mode = normalize_permission_mode(self.permission_mode)


FATAL_KEYWORDS = ["401", "403", "429", "auth", "rate limit", "insufficient_quota"]


class Agent:
    """Autonomous agent with structured logging and metrics."""

    def __init__(
        self,
        llm: LLMProvider,
        config: AgentConfig | None = None,
        tools: ToolRegistry | None = None,
        memory: MemoryStore | None = None,
        computer: ComputerController | None = None,
        user_profile=None,
    ):
        self.llm = llm
        self.config = config or AgentConfig()
        self.tools = tools or ToolRegistry()
        self.memory = memory or MemoryStore()
        self.computer = computer or ComputerController()
        self.planner = Planner(llm)
        self.metrics = AgentMetrics()
        self.log = get_logger("agent")
        self._user_profile = user_profile
        self._plugin_manager = None
        self._role_system_prompt = ""

        from .security.permissions import PermissionGate, PermissionMode
        self._permission_gate = PermissionGate(mode=cast(PermissionMode, self.config.permission_mode))

        from .tools.sandbox import SandboxExecutor
        from .config import get_config
        cfg = get_config()
        sec = cfg.get("security", {})
        self._sandbox = SandboxExecutor(
            sandbox_type="docker" if sec.get("sandbox_shell") else "process",
            timeout=sec.get("command_timeout", 120),
        )

        self._history: list[Message] = []
        self._steps: list[AgentStep] = []
        self._cancelled = False
        self._run_id = generate_id()

        self._setup_tools()

    def _setup_tools(self) -> None:
        core_tools: list[tuple[str, Callable[..., Any]]] = [
            ("shell", self._tool_shell), ("read_file", self._tool_read_file),
            ("write_file", self._tool_write_file), ("edit_file", self._tool_edit_file),
            ("web_search", self._tool_web_search), ("web_fetch", self._tool_web_fetch),
            ("python", self._tool_python), ("think", self._tool_think),
            ("finish", self._tool_finish),
        ]
        for name, func in core_tools:
            self.tools.register(name, func)
        if self.config.enable_computer_control:
            self.tools.register("computer_use", self._tool_computer_use)
        if getattr(self.config, "enable_computer_vision", False):
            self.tools.register("computer_use_vision", self._tool_computer_use_vision)
        if self.config.enable_browser:
            from .tools.browser import (
                tool_browser_navigate, tool_browser_click, tool_browser_type,
                tool_browser_screenshot, tool_browser_get_text, tool_browser_evaluate,
            )
            self.tools.register("browser_navigate", tool_browser_navigate)
            self.tools.register("browser_click", tool_browser_click)
            self.tools.register("browser_type", tool_browser_type)
            self.tools.register("browser_screenshot", tool_browser_screenshot)
            self.tools.register("browser_get_text", tool_browser_get_text)
            self.tools.register("browser_evaluate", tool_browser_evaluate)

    def cancel(self) -> None:
        self._cancelled = True
        self.log.info("Agent cancelled", extra={"run_id": self._run_id})

    async def run(self, task: str) -> str:
        self._cancelled = False
        self._steps = []
        self.metrics.start()
        self.log.info("agent_run_start", extra={"task": task[:200], "model": self.config.model})

        # Plugin hook: on_agent_start
        if self._plugin_manager:
            for plugin in self._plugin_manager.loaded:
                try:
                    plugin.on_agent_start(self, task)
                except Exception as e:
                    self.log.warning("plugin_hook_error", extra={"hook": "on_agent_start", "error": str(e)})

        env_info = (
            f"Working directory: {self.config.working_dir}\n"
            f"Computer control: {'enabled' if self.config.enable_computer_control else 'disabled'}\n"
            f"Vision computer use: {'enabled' if self.config.enable_computer_vision else 'disabled'}\n"
            f"Browser: {'enabled' if self.config.enable_browser else 'disabled'}\n"
        )

        # Build user profile context if available
        user_context = ""
        if self._user_profile:
            user_context = self._user_profile.to_system_prompt()

        vision_tool_line = (
            "- computer_use_vision: Autonomous desktop control using vision. Input: {\"goal\": \"...\"}\n"
            if self.config.enable_computer_vision else ""
        )
        computer_tool_line = (
            "- computer_use: Manual desktop action. Input: {\"action\": \"screenshot|click|type|scroll|move|drag\", \"x\": 0, \"y\": 0, \"text\": \"...\"}\n"
            if self.config.enable_computer_control else ""
        )
        browser_tool_lines = (
            "- browser_navigate: Navigate to URL. Input: {\"url\": \"...\"}\n"
            "- browser_click: Click element. Input: {\"selector\": \"...\"}\n"
            "- browser_type: Type into field. Input: {\"selector\": \"...\", \"text\": \"...\"}\n"
            "- browser_screenshot: Take page screenshot.\n"
            "- browser_get_text: Get page text. Input: {\"selector\": \"...\"}\n"
            "- browser_evaluate: Run JS. Input: {\"js\": \"...\"}\n"
            if self.config.enable_browser else ""
        )
        profile_prefix = user_context + "\n" if user_context else ""
        role_prompt = getattr(self, "_role_system_prompt", "")
        system_msg = (
            (role_prompt + "\n\n" if role_prompt else "You are TaskTraceAI, an autonomous AI agent.\n\n") +
            profile_prefix +
            "## Response Format\n"
            "Respond with JSON: {\"thought\": \"...\", \"action\": \"tool_name\", \"action_input\": {...}}\n\n"
            "## Available Actions\n"
            "- shell: Run shell command. Input: {\"command\": \"...\"}\n"
            "- read_file: Read a file. Input: {\"path\": \"...\"}\n"
            "- write_file: Write a file. Input: {\"path\": \"...\", \"content\": \"...\"}\n"
            "- edit_file: Edit a file. Input: {\"path\": \"...\", \"old\": \"...\", \"new\": \"...\"}\n"
            "- web_search: Search the web. Input: {\"query\": \"...\"}\n"
            "- web_fetch: Fetch a URL. Input: {\"url\": \"...\"}\n"
            "- python: Run Python code. Input: {\"code\": \"...\"}\n"
            "- think: Plan without acting. Input: {\"about\": \"...\"}\n"
            "- finish: Task complete. Input: {\"summary\": \"...\"}\n" +
            vision_tool_line +
            computer_tool_line +
            browser_tool_lines +
            "\n## Rules\n"
            "1. Valid JSON only, no extra text\n"
            "2. Read files before editing\n"
            "3. Verify results after each action\n"
            "4. Use finish when done\n"
            "5. For browser or web-reading tasks, prefer browser_* tools or web_fetch.\n"
            "6. Do not use shell/curl as a web-browsing fallback unless the user explicitly asks for shell commands.\n"
            "7. If a tool is denied, choose a safer available alternative or finish with a clear limitation.\n\n"
            "## Environment\n" + env_info
        )

        self._history = [
            Message(role="system", content=system_msg),
            Message(role="user", content=task),
        ]

        # Planning
        if self.config.plan_callback:
            maybe = self.config.plan_callback("__planning_started__")
            if hasattr(maybe, "__await__"):
                await maybe
        plan = await self.planner.create_plan(task)
        self.log.info("plan_created", extra={"plan": plan[:200]})
        if self.config.plan_callback:
            await self.config.plan_callback(plan)
        if self.config.verbose:
            print(f"\n{'='*60}\n[PLAN]: {plan}\n{'='*60}\n")

        # Main loop
        for step_num in range(1, self.config.max_steps + 1):
            if self._cancelled:
                return self._finish("[CANCELLED] Cancelled by user.")

            try:
                self.metrics.llm_calls += 1
                if self.config.step_callback:
                    # Keep UI responsive during long LLM round-trips.
                    maybe = self.config.step_callback("thinking")
                    if hasattr(maybe, "__await__"):
                        await maybe
                response = await self.llm.chat(
                    messages=self._history,
                    model=self.config.model,
                    temperature=self.config.temperature,
                    max_tokens=self.config.max_tokens,
                )

                parsed = self._parse_response(response)
                if parsed is None:
                    self.log.warning("parse_failed", extra={"step": step_num, "response": response[:200]})
                    self._history.append(Message(
                        role="user",
                        content="Invalid JSON. Respond with ONLY: {\"thought\": \"...\", \"action\": \"...\", \"action_input\": {...}}"
                    ))
                    continue

                thought, action, action_input = parsed
                self.metrics.record_step(action)
                self.log.debug("step", extra={"step": step_num, "action": action, "thought": thought[:150]})

                if self.config.verbose:
                    print(f"\n{'-'*60}\n[STEP {step_num}]: {thought}")

                if action == "finish":
                    summary = action_input.get("summary", "Task completed.")
                    return self._finish(summary, step_num, thought, action_input)

                if self.config.step_callback:
                    maybe = self.config.step_callback({
                        "state": "acting",
                        "action": action,
                        "thought": thought,
                    })
                    if hasattr(maybe, "__await__"):
                        await maybe

                permitted, deny_reason = await self._check_permission(action, action_input)
                if not permitted:
                    observation = deny_reason
                    if self.config.verbose:
                        print(f"[{action}]: {str(observation)[:200]}")
                    self._record_step(step_num, thought, action, action_input, observation)
                    if self.config.stream_steps and self.config.step_callback:
                        await self.config.step_callback(self._steps[-1])
                    self._history.append(Message(
                        role="assistant",
                        content=json.dumps({"thought": thought, "action": action, "action_input": action_input}),
                    ))
                    self._history.append(Message(
                        role="user",
                        content=(
                            f"Observation: {observation}\n"
                            "Continue with a safer available alternative. "
                            "Do not repeat the denied action."
                        ),
                    ))
                    continue
                else:
                    observation = await self.tools.execute(action, action_input)

                # Plugin hook: on_tool_call
                if self._plugin_manager:
                    for plugin in self._plugin_manager.loaded:
                        try:
                            modified = plugin.on_tool_call(action, action_input, observation)
                            if modified is not None:
                                observation = modified
                        except Exception as e:
                            self.log.warning("plugin_hook_error", extra={"hook": "on_tool_call", "error": str(e)})

                if self.config.verbose:
                    print(f"[{action}]: {str(observation)[:200]}")

                self._record_step(step_num, thought, action, action_input, observation)

                assistant_msg = json.dumps({"thought": thought, "action": action, "action_input": action_input})
                self._history.append(Message(role="assistant", content=assistant_msg))
                self._history.append(Message(role="user", content=f"Observation: {observation}"))

                await self.memory.add(f"Step {step_num}: {thought}\nResult: {str(observation)[:500]}")

                if len(self._history) > 30:
                    self._history = [self._history[0]] + self._history[-29:]

                if self.config.stream_steps and self.config.step_callback:
                    await self.config.step_callback(self._steps[-1])

                # Auto-checkpoint
                if self.config.checkpoint_every > 0 and step_num % self.config.checkpoint_every == 0:
                    self.save_checkpoint()

            except Exception as e:
                error_str = str(e)
                self.metrics.errors += 1
                self.log.error("step_error", extra={"step": step_num, "error": error_str[:300]})

                for keyword in FATAL_KEYWORDS:
                    if keyword in error_str.lower():
                        return self._finish(f"[FATAL] {error_str[:300]}")

                if self.config.verbose:
                    print(f"[ERROR]: {error_str[:200]}")
                self._history.append(Message(role="user", content=f"Error: {error_str}"))

        return self._finish("[MAX_STEPS] Reached maximum steps without completing the task.")

    def _finish(self, result: str, step_num: int = 0, thought: str = "",
                action_input: dict | None = None) -> str:
        self.metrics.stop()
        self.log.info("agent_run_end", extra={
            "result": result[:300],
            "run_id": self._run_id,
            **self.metrics.summary(),
        })
        if self.config.verbose:
            print(f"\n[DONE]: {result}")
            print(f"[METRICS]: {self.metrics.elapsed:.1f}s | {self.metrics.total_steps} steps | "
                  f"{self.metrics.llm_calls} LLM calls | {self.metrics.errors} errors")
        if step_num > 0:
            self._record_step(step_num, thought, "finish", action_input, result)

        # Plugin hook: on_agent_finish
        if self._plugin_manager:
            for plugin in self._plugin_manager.loaded:
                try:
                    modified = plugin.on_agent_finish(self, result)
                    if modified is not None:
                        result = modified
                except Exception as e:
                    self.log.warning("plugin_hook_error", extra={"hook": "on_agent_finish", "error": str(e)})

        # Update user profile
        if self._user_profile:
            self._user_profile.touch()
        return result

    async def update_user_profile(self, task: str, result: str) -> None:
        """Analyze this interaction and update the user profile."""
        if not self._user_profile:
            return
        try:
            from .user.builder import UserMemoryBuilder
            tools_used = list(set(s.action for s in self._steps if s.action))
            builder = UserMemoryBuilder(self.llm, self._user_profile)
            observations = await builder.analyze_interaction(
                task, result, len(self._steps), tools_used,
            )
            if observations:
                self._user_profile.add_observations(observations)
                await builder.update_profile(observations)
                from .user.persistence import save_user_profile
                save_user_profile(self._user_profile)
        except Exception as _e:
            self.log.debug("user_profile_update_skipped", extra={"reason": str(_e)[:100]})

    def _parse_response(self, response: str) -> tuple[str, str, dict[str, Any]] | None:
        text = response.strip()
        candidates = [text, *self._json_candidate_blocks(text)]
        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(data, dict) or "action" not in data:
                continue
            action_input = data.get("action_input") or {}
            if not isinstance(action_input, dict):
                action_input = {"value": action_input}
            return str(data.get("thought", "")), str(data.get("action", "")), action_input
        return None

    @staticmethod
    def _json_candidate_blocks(text: str) -> list[str]:
        """Extract likely JSON objects from model replies that include extra prose."""
        candidates: list[str] = []

        for match in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE):
            block = match.group(1).strip()
            if block:
                candidates.append(block)

        start = text.find("{")
        while start != -1:
            depth = 0
            in_string = False
            escaped = False
            for pos in range(start, len(text)):
                char = text[pos]
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue
                if char == '"':
                    in_string = True
                elif char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start:pos + 1])
                        break
            start = text.find("{", start + 1)

        deduped: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            if candidate not in seen:
                seen.add(candidate)
                deduped.append(candidate)
        return deduped

    def _record_step(self, num: int, thought: str, action: str | None,
                     action_input: dict | None, observation: str | None) -> None:
        self._steps.append(AgentStep(
            step_num=num, thought=thought, action=action,
            action_input=action_input,
            observation=str(observation)[:1000] if observation else None,
            timestamp=datetime.now(timezone.utc).isoformat(),
        ))

    async def _check_permission(self, action: str, action_input: dict[str, Any]) -> tuple[bool, str]:
        """Apply the configured permission mode before a tool executes."""
        if self._permission_gate.is_denied(action):
            reason = (
                f"[DENIED] Tool '{action}' is blocked in safe mode. "
                "Re-run with --permission-mode review to approve risky actions, "
                "or --permission-mode auto for unattended execution."
            )
            self.log.warning("tool_denied", extra={"action": action, "mode": self.config.permission_mode})
            return False, reason

        if not self._permission_gate.needs_approval(action, action_input):
            return True, ""

        risk = self._permission_gate.risk_level(action)
        description = self._permission_gate.describe_action(action, action_input)
        callback = self.config.permission_callback
        if callback is None:
            reason = (
                f"[DENIED] Approval required for {risk.value} action: {description}. "
                "Use the CLI review prompt, the dashboard approval dialog, or --permission-mode auto."
            )
            self.log.warning(
                "tool_approval_missing",
                extra={"action": action, "risk": risk.value, "description": description},
            )
            return False, reason

        try:
            decision = callback(action, action_input, risk, description)
            if hasattr(decision, "__await__"):
                decision = await decision
        except Exception as e:
            reason = f"[DENIED] Permission callback failed for '{action}': {e}"
            self.log.warning("tool_approval_error", extra={"action": action, "error": str(e)})
            return False, reason

        if decision:
            self.log.info("tool_approved", extra={"action": action, "risk": risk.value})
            return True, ""

        reason = f"[DENIED] User rejected {risk.value} action: {description}"
        self.log.warning("tool_rejected", extra={"action": action, "risk": risk.value})
        return False, reason

    def _path_allowed(self, p: Path) -> bool:
        """Check if a path is within allowed directories."""
        allowed = self.config.allowed_directories or ["."]
        try:
            resolved = p.resolve()
        except Exception:
            return False
        for d in allowed:
            try:
                allowed_path = Path(d)
                if not allowed_path.is_absolute():
                    allowed_path = Path(self.config.working_dir) / allowed_path
                resolved.relative_to(allowed_path.resolve())
                return True
            except Exception:
                continue
        return False

    @property
    def trace(self) -> list[AgentStep]:
        return self._steps

    # ── Checkpointing ──

    @staticmethod
    def _checkpoint_search_dirs(checkpoint_dir: str = "") -> list[Path]:
        if checkpoint_dir:
            return [Path(checkpoint_dir)]
        home = Path.home()
        return [
            home / ".tasktraceai" / "checkpoints",
        ]

    @staticmethod
    def _checkpoint_write_dir(checkpoint_dir: str = "") -> Path:
        if checkpoint_dir:
            return Path(checkpoint_dir)
        return Path.home() / ".tasktraceai" / "checkpoints"

    def save_checkpoint(self) -> str:
        """Save current agent state to disk. Returns checkpoint path."""
        import json as _json
        ckpt_dir = self._checkpoint_write_dir(self.config.checkpoint_dir)
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        ckpt_path = ckpt_dir / f"{self._run_id}.json"

        state = {
            "run_id": self._run_id,
            "task": self._history[1].content if len(self._history) > 1 else "",
            "steps": len(self._steps),
            "history": [{"role": m.role, "content": m.content} for m in self._history],
            "steps_data": [
                {"step_num": s.step_num, "thought": s.thought, "action": s.action,
                 "action_input": s.action_input, "observation": s.observation, "timestamp": s.timestamp}
                for s in self._steps
            ],
            "metrics": self.metrics.summary(),
            "config": {
                "model": self.config.model, "max_steps": self.config.max_steps,
                "working_dir": self.config.working_dir,
            },
        }
        ckpt_path.write_text(_json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
        self.log.info("checkpoint_saved", extra={"path": str(ckpt_path), "steps": len(self._steps)})
        return str(ckpt_path)

    @classmethod
    def from_checkpoint(cls, run_id: str, llm, tools=None, memory=None, computer=None, checkpoint_dir: str = "") -> "Agent":
        """Restore an Agent from a saved checkpoint."""
        import json as _json
        ckpt_dirs = cls._checkpoint_search_dirs(checkpoint_dir)
        ckpt_path = None
        for d in ckpt_dirs:
            p = d / f"{run_id}.json"
            if p.exists():
                ckpt_path = p
                break
        if ckpt_path is None:
            raise FileNotFoundError(f"Checkpoint not found: {ckpt_dirs[0] / f'{run_id}.json'}")
        ckpt_dir = ckpt_path.parent

        data = _json.loads(ckpt_path.read_text(encoding="utf-8"))
        cfg = AgentConfig(
            model=data["config"]["model"],
            max_steps=data["config"]["max_steps"],
            working_dir=data["config"].get("working_dir", "."),
            checkpoint_dir=str(ckpt_dir),
        )
        agent = cls(llm=llm, config=cfg, tools=tools, memory=memory, computer=computer)
        agent._run_id = data["run_id"]
        agent._history = [Message(role=m["role"], content=m["content"]) for m in data["history"]]
        agent._steps = [
            AgentStep(step_num=s["step_num"], thought=s["thought"], action=s["action"],
                      action_input=s.get("action_input"), observation=s.get("observation"),
                      timestamp=s.get("timestamp", ""))
            for s in data.get("steps_data", [])
        ]
        agent.log.info("checkpoint_restored", extra={"run_id": run_id, "steps": len(agent._steps)})
        return agent

    def list_checkpoints(self) -> list[dict]:
        """List all available checkpoints."""
        checkpoints = []
        seen: set[str] = set()
        for ckpt_dir in self._checkpoint_search_dirs(self.config.checkpoint_dir):
            if not ckpt_dir.exists():
                continue
            for f in sorted(ckpt_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                    run_id = str(data.get("run_id", ""))
                    if run_id and run_id in seen:
                        continue
                    if run_id:
                        seen.add(run_id)
                    checkpoints.append({"run_id": run_id, "steps": data.get("steps", 0), "file": str(f)})
                except Exception:
                    pass
        return checkpoints

    # ── Tools ──

    async def _tool_shell(self, command: str, **kwargs) -> str:
        self.log.debug("tool_shell", extra={"command": command[:200]})
        result = await self._sandbox.run_shell(command, cwd=self.config.working_dir)
        output = result.stdout
        if result.stderr:
            output += "\n[stderr]\n" + result.stderr
        if result.timed_out:
            output += "\n[TIMEOUT]"
        return output

    async def _tool_read_file(self, path: str, **kwargs) -> str:
        p = Path(self.config.working_dir) / path
        if not self._path_allowed(p):
            return f"Access denied: {p} is outside allowed directories"
        if not p.exists():
            return f"File not found: {p}"
        try:
            content = p.read_text(encoding="utf-8")
            lines = content.split("\n")
            if len(lines) > 200:
                return "\n".join(lines[:200]) + f"\n... ({len(lines) - 200} more lines)"
            return content
        except Exception as e:
            return f"Error reading file: {e}"

    async def _tool_write_file(self, path: str, content: str, **kwargs) -> str:
        p = Path(self.config.working_dir) / path
        if not self._path_allowed(p):
            return f"Access denied: {p} is outside allowed directories"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        self.log.info("file_written", extra={"path": str(p), "bytes": len(content)})
        return f"Written {len(content)} bytes to {p}"

    async def _tool_edit_file(self, path: str, old: str, new: str, **kwargs) -> str:
        p = Path(self.config.working_dir) / path
        if not self._path_allowed(p):
            return f"Access denied: {p} is outside allowed directories"
        if not p.exists():
            return f"File not found: {p}"
        content = p.read_text(encoding="utf-8")
        if old not in content:
            return f"Text not found in {path}"
        content = content.replace(old, new, 1)
        p.write_text(content, encoding="utf-8")
        return f"Edited {p}"

    async def _tool_web_search(self, query: str, **kwargs) -> str:
        """Real web search via DuckDuckGo (free, no API key needed)."""
        try:
            from duckduckgo_search import DDGS
            results = await asyncio.to_thread(
                lambda: list(DDGS().text(query, max_results=5))
            )
            if results:
                return "\n\n".join(
                    f"{i+1}. {r['title']}\n   {r['href']}\n   {r['body'][:200]}"
                    for i, r in enumerate(results)
                )
        except ImportError:
            pass
        # Fallback: HTTP-based search
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(
                    "https://html.duckduckgo.com/html/",
                    params={"q": query},
                    headers={"User-Agent": "tasktraceai/0.2"},
                )
                from html.parser import HTMLParser

                class ResultParser(HTMLParser):
                    def __init__(self):
                        super().__init__()
                        self.results = []
                        self._in_result = False
                        self._current = {}
                        self._text = ""

                    def handle_starttag(self, tag, attrs):
                        attrs_d = dict(attrs)
                        if tag == "a" and "result__a" in attrs_d.get("class", ""):
                            self._in_result = True
                            self._current = {"title": "", "href": attrs_d.get("href", ""), "snippet": ""}
                        if tag == "a" and "result__snippet" in attrs_d.get("class", ""):
                            self._text = ""

                    def handle_data(self, data):
                        if self._in_result and not self._current.get("title"):
                            self._current["title"] = data.strip()
                        self._text += data

                    def handle_endtag(self, tag):
                        if tag == "a" and self._in_result:
                            self._current["snippet"] = self._text.strip()[:300]
                            if self._current["title"]:
                                self.results.append(self._current)
                            self._in_result = False
                            self._current = {}
                            self._text = ""

                parser = ResultParser()
                parser.feed(resp.text)
                if parser.results:
                    return "\n\n".join(
                        f"{i+1}. {r['title']}\n   {r['href']}\n   {r['snippet']}"
                        for i, r in enumerate(parser.results[:5])
                    )
        except Exception:
            pass
        return f"No results found for: {query}\n(Install duckduckgo-search for better results: pip install duckduckgo-search)"

    async def _tool_web_fetch(self, url: str, **kwargs) -> str:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(url, follow_redirects=True)
                return resp.text[:3000]
        except Exception as e:
            return f"Error: {e}"

    async def _tool_python(self, code: str, **kwargs) -> str:
        result = await self._sandbox.run_python(code)
        output = result.stdout
        if result.stderr:
            output += "\n[stderr]\n" + result.stderr
        if result.timed_out:
            output += "\n[TIMEOUT]"
        return output

    async def _tool_think(self, about: str, **kwargs) -> str:
        return f"Analysis: {about}"

    async def _tool_finish(self, summary: str, **kwargs) -> str:
        return summary

    async def _tool_computer_use(self, action: str, **kwargs) -> str:
        if action == "screenshot":
            ss = await self.computer.screenshot()
            return f"Screenshot: {ss.size}"
        elif action == "click":
            self.computer.click(kwargs.get("x", 0), kwargs.get("y", 0))
            return f"Clicked ({kwargs.get('x')}, {kwargs.get('y')})"
        elif action == "type":
            self.computer.type_text(kwargs.get("text", ""))
            return f"Typed: {str(kwargs.get('text', ''))[:50]}"
        elif action == "scroll":
            self.computer.scroll(kwargs.get("amount", 0))
            return f"Scrolled {kwargs.get('amount', 0)}"
        elif action == "move":
            self.computer.move(kwargs.get("x", 0), kwargs.get("y", 0))
            return f"Moved to ({kwargs.get('x')}, {kwargs.get('y')})"
        elif action == "drag":
            self.computer.drag(kwargs.get("x1", 0), kwargs.get("y1", 0), kwargs.get("x2", 0), kwargs.get("y2", 0))
            return "Dragged"
        else:
            return f"Unknown computer action: {action}"

    async def _tool_computer_use_vision(self, goal: str) -> str:
        """Autonomous desktop control using vision — sees the screen and acts.

        The agent screenshots the desktop, sends the image to a Vision LLM,
        which decides what to click, type, or scroll. Repeats until done.
        Requires a Vision-capable LLM (Claude, GPT-4o).
        """
        from .tools.vision_computer import VisionComputerController

        vc = VisionComputerController(
            computer=self.computer,
            llm=self.llm,
            model=self.config.model,
            max_steps=15,
        )
        return await vc.run(goal)
