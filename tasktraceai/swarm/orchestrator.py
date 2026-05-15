"""Swarm orchestrator — coordinates multiple agents for complex tasks."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Callable

from ..agent import Agent, AgentConfig, AgentStep
from ..llm.base import LLMProvider, Message
from ..tools.registry import ToolRegistry
from .roles import AgentRole, ROLE_LIBRARY


@dataclass
class SwarmConfig:
    """Configuration for a swarm run."""
    roles: list[str] = field(default_factory=lambda: ["coder", "reviewer"])
    coordinator_model: str = "deepseek-chat"
    max_rounds: int = 10
    aggregation: str = "sequential"  # "sequential", "parallel", "voting"
    shared_memory: bool = True
    max_steps_per_agent: int = 30
    verbose: bool = False


@dataclass
class SwarmResult:
    """Result of a swarm run."""
    synthesis: str
    traces: dict[str, list[AgentStep]]
    rounds: int
    success: bool
    error: str | None = None


class SwarmOrchestrator:
    """Coordinates multiple specialized agents to solve complex tasks.

    Usage:
        orchestrator = SwarmOrchestrator(lambda: create_llm("deepseek"))
        result = await orchestrator.run(
            "Build a web scraper and review the code",
            roles=["coder", "reviewer"],
        )
    """

    def __init__(self, llm_factory: Callable[[], LLMProvider]):
        self._llm_factory = llm_factory

    async def run(
        self,
        task: str,
        config: SwarmConfig | None = None,
    ) -> SwarmResult:
        config = config or SwarmConfig()
        coordinator = self._llm_factory()

        if config.verbose:
            print(f"\n[SWARM] Task: {task}\n[SWARM] Roles: {config.roles} | Mode: {config.aggregation}")

        # Resolve roles
        resolved_roles: list[AgentRole] = []
        for r in config.roles:
            role = ROLE_LIBRARY.get(r)
            if role is None:
                return SwarmResult(
                    synthesis="", traces={}, rounds=0, success=False,
                    error=f"Unknown role: {r}. Available: {list(ROLE_LIBRARY.keys())}",
                )
            resolved_roles.append(role)

        # Step 1: Coordinator decomposes the task
        subtasks = await self._decompose(coordinator, task, resolved_roles)
        if config.verbose:
            for i, st in enumerate(subtasks):
                print(f"  Subtask {i+1}: [{st['role']}] {st['task'][:100]}")

        # Step 2: Execute according to aggregation mode
        if config.aggregation == "parallel":
            traces = await self._execute_parallel(subtasks, resolved_roles, config)
            synthesis = await self._synthesize(coordinator, task, traces, config)
        elif config.aggregation == "voting":
            traces = await self._execute_voting(task, resolved_roles, config)
            synthesis = await self._synthesize(coordinator, task, traces, config)
        else:  # sequential
            traces = await self._execute_sequential(subtasks, resolved_roles, config)
            synthesis = await self._synthesize(coordinator, task, traces, config)

        return SwarmResult(
            synthesis=synthesis,
            traces=traces,
            rounds=len(subtasks),
            success=True,
        )

    async def _decompose(
        self, coordinator: LLMProvider, task: str, roles: list[AgentRole],
    ) -> list[dict[str, str]]:
        """Use coordinator LLM to break task into subtasks assigned to roles."""
        role_descriptions = "\n".join(
            f"- {r.name}: {r.system_prompt[:150]}" for r in roles
        )
        prompt = (
            f"Break this task into subtasks for a team of agents:\n\n"
            f"Task: {task}\n\n"
            f"Available roles:\n{role_descriptions}\n\n"
            f"Return a JSON array: [{{\"role\": \"role_name\", \"task\": \"specific subtask\"}}]\n"
            f"Assign each subtask to the most qualified role. Be specific.\n"
            f"Return ONLY valid JSON."
        )
        response = await coordinator.chat(
            messages=[Message(role="user", content=prompt)],
            max_tokens=1000,
            temperature=0.3,
        )
        try:
            text = response.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            subtasks = json.loads(text)
            if isinstance(subtasks, list) and len(subtasks) > 0:
                return subtasks
        except (json.JSONDecodeError, IndexError):
            pass
        # Fallback: one subtask per role, same task
        return [{"role": r.name, "task": task} for r in roles]

    async def _execute_sequential(
        self, subtasks: list[dict], roles: list[AgentRole], config: SwarmConfig,
    ) -> dict[str, list[AgentStep]]:
        """Execute subtasks one after another, each seeing prior results."""
        traces: dict[str, list[AgentStep]] = {}
        role_map = {r.name: r for r in roles}
        prior_results = ""

        for i, st in enumerate(subtasks):
            role = role_map.get(st["role"], roles[0])
            enhanced_task = st["task"]
            if prior_results:
                enhanced_task += f"\n\nContext from previous steps:\n{prior_results[-500:]}"

            agent = self._create_agent(role, config)
            if config.shared_memory and i > 0:
                # Inject prior context into the task
                pass

            await agent.run(enhanced_task)
            traces[st["role"]] = list(agent.trace)
            prior_results += f"\n[{st['role']}]: {agent.trace[-1].observation if agent.trace else ''}"

        return traces

    async def _execute_parallel(
        self, subtasks: list[dict], roles: list[AgentRole], config: SwarmConfig,
    ) -> dict[str, list[AgentStep]]:
        """Execute all subtasks concurrently."""
        traces: dict[str, list[AgentStep]] = {}
        role_map = {r.name: r for r in roles}

        async def run_one(st: dict):
            role = role_map.get(st["role"], roles[0])
            agent = self._create_agent(role, config)
            await agent.run(st["task"])
            return st["role"], list(agent.trace)

        results = await asyncio.gather(*[run_one(st) for st in subtasks])
        for role_name, agent_trace in results:
            traces[role_name] = agent_trace

        return traces

    async def _execute_voting(
        self, task: str, roles: list[AgentRole], config: SwarmConfig,
    ) -> dict[str, list[AgentStep]]:
        """All agents solve the same task; coordinator picks the best."""
        traces: dict[str, list[AgentStep]] = {}

        async def run_one(role: AgentRole):
            agent = self._create_agent(role, config)
            await agent.run(task)
            return role.name, list(agent.trace)

        results = await asyncio.gather(*[run_one(r) for r in roles])
        for role_name, agent_trace in results:
            traces[role_name] = agent_trace

        return traces

    async def _synthesize(
        self, coordinator: LLMProvider, task: str,
        traces: dict[str, list[AgentStep]], config: SwarmConfig,
    ) -> str:
        """Coordinator synthesizes results from all agents into a final answer."""
        summaries = []
        for role_name, steps in traces.items():
            last_obs = (steps[-1].observation or "No output") if steps else "No output"
            summaries.append(f"[{role_name}]: {last_obs[:300]}")

        prompt = (
            f"Task: {task}\n\n"
            f"Agent results:\n" + "\n".join(summaries) + "\n\n"
            "Synthesize these results into a clear final answer. Be concise."
        )
        response = await coordinator.chat(
            messages=[Message(role="user", content=prompt)],
            max_tokens=500,
            temperature=0.3,
        )
        return response.strip()

    def _create_agent(self, role: AgentRole, config: SwarmConfig) -> Agent:
        """Build an Agent instance configured for a specific role."""
        agent_config = AgentConfig(
            model=role.model or config.coordinator_model,
            max_steps=config.max_steps_per_agent,
            verbose=False,
        )
        agent = Agent(llm=self._llm_factory(), config=agent_config)

        # Store role system prompt so agent.run() can prepend it
        agent._role_system_prompt = role.system_prompt

        # Filter tools if role restricts them
        if role.tools != ["*"]:
            filtered = ToolRegistry()
            for tool_name in role.tools:
                if tool_name in agent.tools:
                    func = agent.tools._tools.get(tool_name)
                    schema = agent.tools._schemas.get(tool_name)
                    if func:
                        filtered.register(tool_name, func, schema=schema)
            agent.tools = filtered

        return agent
