"""TaskTraceAI - local-first AI operator for desktop and browser workflows with auditable traces."""

__version__ = "0.2.0"

from .agent import Agent
from .tools.registry import ToolRegistry
from .llm.base import LLMProvider
from .computer.controller import ComputerController
from .memory.store import MemoryStore

__all__ = ["Agent", "ToolRegistry", "LLMProvider", "ComputerController", "MemoryStore"]
