"""Multi-agent swarm collaboration — role-based agent orchestration."""

from .orchestrator import SwarmOrchestrator, SwarmConfig, SwarmResult
from .roles import AgentRole, ROLE_LIBRARY

__all__ = ["SwarmOrchestrator", "SwarmConfig", "SwarmResult", "AgentRole", "ROLE_LIBRARY"]
