"""Structured logging with request tracing and log levels."""

import sys
import uuid
import time
import json
import logging
import logging.config
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

# Request ID — propagates across async tasks
request_id_var: ContextVar[str] = ContextVar("request_id", default="")
trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")


def generate_id() -> str:
    return uuid.uuid4().hex[:12]


def get_request_id() -> str:
    return request_id_var.get() or "-"


def get_trace_id() -> str:
    return trace_id_var.get() or "-"


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter for machine parsing."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": get_request_id(),
            "trace_id": get_trace_id(),
            "module": record.module,
            "line": record.lineno,
        }
        if record.exc_info and record.exc_info[1]:
            log_entry["exception"] = str(record.exc_info[1])
        return json.dumps(log_entry, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    """Human-readable colored console formatter."""

    COLORS = {
        "DEBUG": "\033[36m",     # cyan
        "INFO": "\033[32m",      # green
        "WARNING": "\033[33m",   # yellow
        "ERROR": "\033[31m",     # red
        "CRITICAL": "\033[35m",  # magenta
    }
    RESET = "\033[0m"
    GRAY = "\033[90m"

    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, "")
        ts = datetime.now().strftime("%H:%M:%S")
        req_id = get_request_id()
        ctx = f"[{req_id}]" if req_id != "-" else ""
        return (
            f"{self.GRAY}{ts}{self.RESET} "
            f"{color}{record.levelname:<8}{self.RESET} "
            f"{self.GRAY}{record.name}{self.RESET} "
            f"{ctx} {record.getMessage()}"
        )


def setup_logging(level: str = "INFO", json_output: bool = False, console_output: bool = True):
    """Configure logging for the entire application."""
    resolved_level = getattr(logging, level.upper(), logging.INFO)
    root = logging.getLogger("tasktraceai")
    root.setLevel(resolved_level)

    # Remove existing handlers
    root.handlers.clear()

    if not console_output:
        root.addHandler(logging.NullHandler())
        return root

    if json_output:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
    else:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(ConsoleFormatter())

    root.addHandler(handler)

    # Quiet noisy third-party loggers
    for lib in ("httpx", "httpcore", "openai", "anthropic", "urllib3", "chromadb"):
        logging.getLogger(lib).setLevel(logging.WARNING)

    return root


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"tasktraceai.{name}")


class AgentMetrics:
    """Tracks agent performance metrics."""

    def __init__(self):
        self.start_time: float | None = None
        self.end_time: float | None = None
        self.total_steps: int = 0
        self.tool_calls: dict[str, int] = {}
        self.llm_calls: int = 0
        self.llm_tokens: int = 0
        self.errors: int = 0

    def start(self):
        self.start_time = time.monotonic()

    def stop(self):
        self.end_time = time.monotonic()

    def record_step(self, action: str | None):
        self.total_steps += 1
        if action:
            self.tool_calls[action] = self.tool_calls.get(action, 0) + 1

    @property
    def elapsed(self) -> float:
        if self.start_time is None:
            return 0
        end = self.end_time or time.monotonic()
        return end - self.start_time

    def summary(self) -> dict[str, Any]:
        return {
            "total_steps": self.total_steps,
            "tool_calls": self.tool_calls,
            "llm_calls": self.llm_calls,
            "llm_tokens": self.llm_tokens,
            "errors": self.errors,
            "elapsed_seconds": round(self.elapsed, 2),
        }
