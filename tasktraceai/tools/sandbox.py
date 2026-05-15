"""Sandbox execution — safe command and Python code execution."""

from __future__ import annotations

import asyncio
import os
import re
import sys
from dataclasses import dataclass
from typing import Any


@dataclass
class SandboxResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    timed_out: bool = False
    truncated: bool = False


DEFAULT_ALLOWED_COMMANDS = [
    "python", "python3", "pip", "git", "npm", "npx", "node",
    "curl", "wget", "ls", "dir", "cat", "type", "echo",
    "mkdir", "rmdir", "find", "grep", "findstr",
]

DEFAULT_BLOCKED_PATTERNS = [
    r"rm\s+-rf\s+/", r"sudo\b", r"chmod\s+777",
    r"/etc/passwd", r"/etc/shadow", r"~/.ssh",
    r"mkfs\.", r"dd\s+if=", r">\s*/dev/",
    r":\(\)\s*\{",  # fork bomb
    r"shutdown\b", r"reboot\b", r"init\s+[0-6]",
    r"format\s+[cdefg]:",  # Windows format
    r"del\s+/[fsq].*\\Windows",  # Windows system delete
]


class ProcessSandbox:
    """Subprocess-based sandbox with command whitelist and pattern blocking."""

    def __init__(
        self,
        allowed_commands: list[str] | None = None,
        blocked_patterns: list[str] | None = None,
        timeout: int = 120,
        max_output: int = 10000,
    ):
        self.allowed = [c.lower() for c in (allowed_commands or DEFAULT_ALLOWED_COMMANDS)]
        self.blocked = blocked_patterns or DEFAULT_BLOCKED_PATTERNS
        self.timeout = timeout
        self.max_output = max_output

    def _check_command(self, command: str) -> str | None:
        """Validate the command. Returns error string or None."""
        cmd_lower = command.strip().lower()
        executable = cmd_lower.split()[0] if cmd_lower.split() else ""

        if executable not in self.allowed:
            return (
                f"Command '{executable}' is not allowed. "
                f"Allowed: {', '.join(self.allowed)}"
            )

        for pattern in self.blocked:
            if re.search(pattern, command, re.IGNORECASE):
                return f"Command blocked by pattern: {pattern}"

        return None

    async def run(self, command: str, cwd: str = ".") -> SandboxResult:
        error = self._check_command(command)
        if error:
            return SandboxResult(stdout="", stderr=error, exit_code=1)

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout,
            )
        except asyncio.TimeoutError:
            return SandboxResult(
                stdout="",
                stderr=f"Command timed out after {self.timeout}s",
                exit_code=-1,
                timed_out=True,
            )
        except Exception as e:
            return SandboxResult(stdout="", stderr=str(e), exit_code=1)

        stdout_str = stdout.decode("utf-8", errors="replace")
        stderr_str = stderr.decode("utf-8", errors="replace") if stderr else ""

        truncated = len(stdout_str) > self.max_output
        if truncated:
            stdout_str = stdout_str[:self.max_output] + f"\n... (truncated, {len(stdout_str) - self.max_output} more chars)"

        return SandboxResult(
            stdout=stdout_str.strip() or "(no output)",
            stderr=stderr_str.strip(),
            exit_code=proc.returncode or 0,
            truncated=truncated,
        )


class PythonSandbox:
    """Sandboxed Python code execution with restricted builtins."""

    BANNED_BUILTINS = {
        "__import__", "open", "eval", "exec", "compile",
        "breakpoint", "input", "globals", "locals", "vars",
        "getattr", "setattr", "delattr", "hasattr",
    }

    SAFE_MODULES = {
        "math", "json", "re", "datetime", "collections",
        "itertools", "random", "statistics", "textwrap",
        "functools", "decimal", "fractions", "hashlib",
        "base64", "csv", "string", "typing", "enum", "dataclasses",
        "pprint", "copy",
    }

    def __init__(self, timeout: int = 30, max_output: int = 5000):
        self.timeout = timeout
        self.max_output = max_output

    def _build_globals(self) -> dict[str, Any]:
        safe_builtins = {
            k: v for k, v in __builtins__.items()
            if k not in self.BANNED_BUILTINS
        } if isinstance(__builtins__, dict) else dict(__builtins__.__dict__)

        safe_builtins = {
            k: v for k, v in safe_builtins.items()
            if k not in self.BANNED_BUILTINS
        }
        # Always allow print
        safe_builtins["print"] = print

        globs: dict[str, Any] = {"__builtins__": safe_builtins}

        for mod_name in self.SAFE_MODULES:
            try:
                globs[mod_name] = __import__(mod_name)
            except ImportError:
                pass

        return globs

    async def run(self, code: str) -> SandboxResult:
        import io

        old_recursion = sys.getrecursionlimit()
        sys.setrecursionlimit(500)

        stdout_capture = io.StringIO()
        stderr_capture = io.StringIO()

        def _execute():
            try:
                old_stdout = sys.stdout
                old_stderr = sys.stderr
                sys.stdout = stdout_capture
                sys.stderr = stderr_capture
                try:
                    globs = self._build_globals()
                    exec(code, globs)
                finally:
                    sys.stdout = old_stdout
                    sys.stderr = old_stderr
                    sys.setrecursionlimit(old_recursion)
            except Exception as e:
                print(f"{type(e).__name__}: {e}", file=stderr_capture)

        try:
            await asyncio.wait_for(asyncio.to_thread(_execute), timeout=self.timeout)
        except asyncio.TimeoutError:
            sys.setrecursionlimit(old_recursion)
            return SandboxResult(
                stdout="",
                stderr=f"Python execution timed out after {self.timeout}s",
                timed_out=True,
            )

        stdout_str = stdout_capture.getvalue()
        stderr_str = stderr_capture.getvalue()

        truncated = len(stdout_str) > self.max_output
        if truncated:
            stdout_str = stdout_str[:self.max_output] + "\n... (truncated)"

        return SandboxResult(
            stdout=stdout_str.strip() or "Executed (no output)",
            stderr=stderr_str.strip(),
            truncated=truncated,
        )


class DockerSandbox:
    """Docker-based sandbox for complete isolation.

    Runs commands in a one-shot container with no network access,
    memory limits, and CPU limits.
    """

    def __init__(
        self,
        image: str = "alpine:latest",
        memory: str = "512m",
        cpus: str = "1",
        timeout: int = 120,
        max_output: int = 10000,
    ):
        self.image = image
        self.memory = memory
        self.cpus = cpus
        self.timeout = timeout
        self.max_output = max_output

    async def run(self, command: str, cwd: str = ".") -> SandboxResult:
        host_path = os.path.abspath(cwd)
        # Convert Windows path to Docker-compatible path
        if os.name == "nt":
            # On Windows Docker, use /host_mnt/c/... format or fallback
            if host_path[1:3] == ":\\":
                host_path = "/" + host_path[0].lower() + host_path[2:].replace("\\", "/")

        docker_cmd = [
            "docker", "run", "--rm",
            "--network", "none",
            f"--memory={self.memory}",
            f"--cpus={self.cpus}",
            "-v", f"{host_path}:/workspace",
            "-w", "/workspace",
            "--pull", "missing",
            self.image,
            "sh", "-c", command,
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout,
            )
        except FileNotFoundError:
            return SandboxResult(
                stderr="Docker is not installed or not available. "
                       "Install Docker or set sandbox_type to 'process' in config.",
                exit_code=1,
            )
        except asyncio.TimeoutError:
            return SandboxResult(
                stderr=f"Docker command timed out after {self.timeout}s",
                timed_out=True,
            )
        except Exception as e:
            return SandboxResult(stderr=str(e), exit_code=1)

        stdout_str = stdout.decode("utf-8", errors="replace")
        stderr_str = stderr.decode("utf-8", errors="replace") if stderr else ""

        truncated = len(stdout_str) > self.max_output
        if truncated:
            stdout_str = stdout_str[:self.max_output] + "\n... (truncated)"

        return SandboxResult(
            stdout=stdout_str.strip() or "(no output)",
            stderr=stderr_str.strip(),
            exit_code=proc.returncode or 0,
            truncated=truncated,
        )


class SandboxExecutor:
    """Unified sandbox executor — selects backend based on config."""

    def __init__(
        self,
        sandbox_type: str = "process",
        allowed_commands: list[str] | None = None,
        blocked_patterns: list[str] | None = None,
        timeout: int = 120,
    ):
        self.sandbox_type = sandbox_type
        self.timeout = timeout
        self._process_sandbox = ProcessSandbox(
            allowed_commands=allowed_commands,
            blocked_patterns=blocked_patterns,
            timeout=timeout,
        )
        self._python_sandbox = PythonSandbox(timeout=min(timeout, 30))
        self._docker_sandbox: DockerSandbox | None = None

    def _get_docker(self) -> DockerSandbox:
        if self._docker_sandbox is None:
            self._docker_sandbox = DockerSandbox(timeout=self.timeout)
        return self._docker_sandbox

    async def run_shell(self, command: str, cwd: str = ".") -> SandboxResult:
        if self.sandbox_type == "docker":
            result = await self._get_docker().run(command, cwd)
            if result.exit_code != 0 and "Docker is not installed" in result.stderr:
                return await self._process_sandbox.run(command, cwd)
            return result
        return await self._process_sandbox.run(command, cwd)

    async def run_python(self, code: str) -> SandboxResult:
        return await self._python_sandbox.run(code)
