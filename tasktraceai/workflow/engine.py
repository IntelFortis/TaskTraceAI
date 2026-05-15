"""Workflow execution engine — DAG-based task orchestration."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from ..agent import Agent
from ..llm.base import LLMProvider
from ..paths import resolve_data_path


@dataclass
class WorkflowNode:
    """A single node in a workflow DAG."""
    id: str
    type: str  # "agent_task", "condition", "human_approval", "parallel", "loop", "tool_call"
    config: dict[str, Any] = field(default_factory=dict)
    on_success: str | None = None  # Next node ID
    on_failure: str | None = None
    retry: int = 0


@dataclass
class WorkflowEdge:
    """An edge connecting two nodes in a workflow."""
    from_node: str
    to_node: str
    condition: str | None = None  # Python expression evaluated against output


@dataclass
class Workflow:
    """A complete workflow definition."""
    id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name: str = "Untitled Workflow"
    nodes: list[WorkflowNode] = field(default_factory=list)
    edges: list[WorkflowEdge] = field(default_factory=list)
    start_node: str = ""


@dataclass
class WorkflowRun:
    """Runtime state of a workflow execution."""
    workflow_id: str
    status: str = "running"  # "running", "paused", "completed", "failed"
    current_node: str | None = None
    node_results: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


class WorkflowEngine:
    """Executes workflows by traversing a DAG of WorkflowNodes.

    Supports: agent_task, condition, human_approval, parallel, loop, tool_call.
    State is persisted to ~/.tasktraceai/workflows/.
    """

    def __init__(self, agent_factory: Callable[[], Agent], llm: LLMProvider):
        self._agent_factory = agent_factory
        self._llm = llm
        self._state_dir = resolve_data_path("workflows", is_dir=True)
        self._state_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, workflow: Workflow, context: dict[str, Any] | None = None) -> WorkflowRun:
        context = context or {}
        run = WorkflowRun(workflow_id=workflow.id)
        node_map = {n.id: n for n in workflow.nodes}

        if not workflow.start_node or workflow.start_node not in node_map:
            run.status = "failed"
            run.error = f"Invalid start_node: {workflow.start_node}"
            return run

        current_id: str | None = workflow.start_node
        max_steps = 50  # Safety limit
        step = 0

        while current_id and step < max_steps:
            step += 1
            node = node_map.get(current_id)
            if node is None:
                run.status = "failed"
                run.error = f"Node not found: {current_id}"
                return run

            run.current_node = current_id
            try:
                output = await self._execute_node(node, run, context)
                run.node_results[current_id] = output
                if run.status == "paused":
                    self._save_state(run)
                    return run
                current_id = self._resolve_next(node, output, workflow.edges)
            except Exception as e:
                if node.retry > 0:
                    node.retry -= 1
                    continue
                if node.on_failure:
                    current_id = node.on_failure
                else:
                    run.status = "failed"
                    run.error = str(e)
                    self._save_state(run)
                    return run

        run.status = "completed"
        self._save_state(run)
        return run

    async def resume(self, run: WorkflowRun, human_inputs: dict[str, str]) -> WorkflowRun:
        """Resume a paused workflow with human-provided inputs."""
        if run.status != "paused":
            raise ValueError("Can only resume a paused workflow")
        if run.current_node:
            run.node_results[run.current_node] = human_inputs
        run.status = "running"
        # Continue from saved state would require full workflow reload
        return run

    async def _execute_node(self, node: WorkflowNode, run: WorkflowRun, context: dict) -> Any:
        if node.type == "agent_task":
            return await self._exec_agent_task(node, context)
        elif node.type == "condition":
            return self._exec_condition(node, run)
        elif node.type == "human_approval":
            return await self._exec_human_approval(node, run)
        elif node.type == "parallel":
            return await self._exec_parallel(node, context)
        elif node.type == "loop":
            return await self._exec_loop(node, run, context)
        elif node.type == "tool_call":
            return await self._exec_tool_call(node)
        else:
            raise ValueError(f"Unknown node type: {node.type}")

    async def _exec_agent_task(self, node: WorkflowNode, context: dict) -> str:
        task = node.config.get("task", "")
        agent = self._agent_factory()
        return await agent.run(task)

    def _exec_condition(self, node: WorkflowNode, run: WorkflowRun) -> bool:
        expr = node.config.get("expression", "True")
        safe_globals = {"result": run.node_results, "context": {}}
        try:
            return bool(eval(expr, {"__builtins__": {}}, safe_globals))
        except Exception:
            return False

    async def _exec_human_approval(self, node: WorkflowNode, run: WorkflowRun) -> str:
        run.status = "paused"
        self._save_state(run)
        return "pending_approval"

    async def _exec_parallel(self, node: WorkflowNode, context: dict) -> list[str]:
        tasks = node.config.get("tasks", [])
        agents = [self._agent_factory() for _ in tasks]
        results = await asyncio.gather(*[a.run(t) for a, t in zip(agents, tasks)])
        return list(results)

    async def _exec_loop(self, node: WorkflowNode, run: WorkflowRun, context: dict) -> list[str]:
        max_iter = node.config.get("max_iterations", 5)
        task_template = node.config.get("task", "")
        results = []
        agent = self._agent_factory()
        for i in range(max_iter):
            result = await agent.run(task_template)
            results.append(result)
            if node.config.get("stop_condition") and self._check_condition(
                node.config["stop_condition"], run, result
            ):
                break
        return results

    async def _exec_tool_call(self, node: WorkflowNode) -> str:
        agent = self._agent_factory()
        tool_name = node.config.get("tool", "")
        tool_input = node.config.get("input", {})
        return await agent.tools.execute(tool_name, tool_input)

    def _resolve_next(self, node: WorkflowNode, output: Any, edges: list[WorkflowEdge]) -> str | None:
        # Check conditional edges first
        for edge in edges:
            if edge.from_node == node.id and edge.condition:
                if self._check_condition(edge.condition, None, output):
                    return edge.to_node
        # Fall back to unconditional edge
        for edge in edges:
            if edge.from_node == node.id and not edge.condition:
                return edge.to_node
        # Fall back to on_success
        return node.on_success

    def _check_condition(self, expr: str, run: WorkflowRun | None, output: Any) -> bool:
        safe = {"output": output, "str": str, "len": len, "bool": bool, "int": int}
        try:
            return bool(eval(expr, {"__builtins__": {}}, safe))
        except Exception:
            return False

    def _save_state(self, run: WorkflowRun) -> None:
        path = self._state_dir / f"{run.workflow_id}.json"
        path.write_text(json.dumps({
            "workflow_id": run.workflow_id,
            "status": run.status,
            "current_node": run.current_node,
            "node_results": {k: str(v)[:500] for k, v in run.node_results.items()},
            "error": run.error,
        }, indent=2, ensure_ascii=False))
