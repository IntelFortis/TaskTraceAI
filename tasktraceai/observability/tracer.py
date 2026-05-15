"""Agent tracer — lightweight span recording with optional OpenTelemetry export."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Span:
    """A single trace span recording a unit of work."""
    name: str
    span_id: str
    parent_id: str | None = None
    start_time: float = 0.0
    end_time: float = 0.0
    attributes: dict[str, Any] = field(default_factory=dict)
    children: list[Span] = field(default_factory=list)

    @property
    def duration_ms(self) -> float:
        return (self.end_time - self.start_time) * 1000


class AgentTracer:
    """Records agent runs as spans for debugging and analysis.

    In-memory by default. Optionally exports via OpenTelemetry if installed.

    Usage:
        tracer = AgentTracer()
        run_span = tracer.start_run("Build a calculator", "run-001")
        step_span = tracer.span_step(run_span, 1, "Writing code", "write_file")
        ...
        tracer.end_run(run_span, "Done", {"steps": 5})
        tracer.save("traces/latest.json")
    """

    def __init__(self, service_name: str = "TaskTraceAI"):
        self.service_name = service_name
        self._runs: list[Span] = []
        self._span_counter = 0
        self._otel_tracer: Any | None = None
        self._try_init_otel()

    def _try_init_otel(self) -> None:
        try:
            from opentelemetry import trace
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import SimpleSpanProcessor, ConsoleSpanExporter

            provider = TracerProvider()
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
            trace.set_tracer_provider(provider)
            self._otel_tracer = trace.get_tracer(self.service_name)
        except ImportError:
            self._otel_tracer = None

    def _next_id(self) -> str:
        self._span_counter += 1
        return f"span-{self._span_counter:04d}"

    def start_run(self, task: str, run_id: str) -> Span:
        """Create the root span for an agent run."""
        span = Span(
            name="agent.run",
            span_id=run_id,
            start_time=time.time(),
            attributes={"task": task, "run_id": run_id},
        )
        self._runs.append(span)
        return span

    def end_run(self, span: Span, result: str, metrics: dict | None = None) -> None:
        """Close the root span."""
        span.end_time = time.time()
        span.attributes["result"] = result[:200]
        if metrics:
            span.attributes["metrics"] = metrics

    def span_step(self, parent: Span, step_num: int, thought: str, action: str) -> Span:
        """Create a span for a single agent step."""
        span = Span(
            name=f"agent.step.{step_num}",
            span_id=self._next_id(),
            parent_id=parent.span_id,
            start_time=time.time(),
            attributes={
                "step": step_num,
                "thought": thought[:150],
                "action": action,
            },
        )
        parent.children.append(span)
        return span

    def span_tool_call(self, parent: Span, tool_name: str, inputs: dict, result: str) -> Span:
        """Create a span for a tool execution."""
        span = Span(
            name=f"tool.{tool_name}",
            span_id=self._next_id(),
            parent_id=parent.span_id,
            start_time=time.time(),
            end_time=time.time(),
            attributes={
                "tool.name": tool_name,
                "tool.inputs": {k: str(v)[:100] for k, v in inputs.items()},
                "tool.result": result[:200],
            },
        )
        parent.children.append(span)
        return span

    def span_llm_call(self, parent: Span, model: str, input_tokens: int, output_tokens: int) -> Span:
        """Create a span for an LLM call."""
        span = Span(
            name=f"llm.{model}",
            span_id=self._next_id(),
            parent_id=parent.span_id,
            start_time=time.time(),
            end_time=time.time(),
            attributes={
                "llm.model": model,
                "llm.input_tokens": input_tokens,
                "llm.output_tokens": output_tokens,
            },
        )
        parent.children.append(span)
        return span

    def get_run(self, run_id: str) -> Span | None:
        """Retrieve a completed run by ID."""
        for r in self._runs:
            if r.span_id == run_id:
                return r
        return None

    def list_runs(self) -> list[dict]:
        """List all recorded runs with summary info."""
        return [
            {
                "run_id": r.span_id,
                "task": r.attributes.get("task", "")[:100],
                "steps": len(r.children),
                "duration_ms": round(r.duration_ms, 1),
                "result": r.attributes.get("result", "")[:100],
            }
            for r in self._runs
        ]

    def save(self, path: str) -> None:
        """Export all runs as JSON."""
        def span_to_dict(s: Span) -> dict:
            return {
                "name": s.name,
                "span_id": s.span_id,
                "parent_id": s.parent_id,
                "duration_ms": round(s.duration_ms, 1),
                "attributes": s.attributes,
                "children": [span_to_dict(c) for c in s.children],
            }
        data = {"runs": [span_to_dict(r) for r in self._runs], "service": self.service_name}
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False))
