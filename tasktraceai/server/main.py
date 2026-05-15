"""FastAPI server for the TaskTraceAI API, dashboard, and MCP endpoints."""

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..llm import create_llm
from ..agent import Agent, AgentConfig
from ..tools import ToolRegistry, create_standalone_registry
from ..mcp.server import MCPServer
from ..logging import get_logger, setup_logging, generate_id, request_id_var
from ..config import load_config
from .. import __version__
from ..security.permissions import normalize_permission_mode

log = get_logger("server")

PROVIDER_MODEL_DEFAULTS = {
    "openai": "gpt-4o",
    "anthropic": "claude-sonnet-4-6",
    "deepseek": "deepseek-chat",
    "groq": "llama-3.3-70b-versatile",
    "ollama": "llama3.2",
}


def _server_defaults() -> tuple[str, str]:
    llm_cfg = config.get("llm", {}) if isinstance(config, dict) else {}
    agent_cfg = config.get("agent", {}) if isinstance(config, dict) else {}
    provider = str(llm_cfg.get("provider") or "deepseek") if isinstance(llm_cfg, dict) else "deepseek"
    model = str(agent_cfg.get("model") or PROVIDER_MODEL_DEFAULTS.get(provider, "deepseek-chat"))
    return provider, model


# ── Rate limiter ──
class RateLimiter:
    def __init__(self, requests_per_minute: int = 60):
        self.rpm = requests_per_minute
        self._clients: dict[str, list[float]] = {}

    def check(self, client_id: str) -> bool:
        now = time.monotonic()
        window = now - 60
        self._clients.setdefault(client_id, [])
        self._clients[client_id] = [t for t in self._clients[client_id] if t > window]
        if len(self._clients[client_id]) >= self.rpm:
            return False
        self._clients[client_id].append(now)
        return True


rate_limiter: RateLimiter | None = None
config: dict[str, Any] = load_config()


@asynccontextmanager
async def lifespan(app: FastAPI):
    global config, rate_limiter
    config = load_config()
    log_level = config.get("logging", {}).get("level", "INFO")
    json_log = config.get("logging", {}).get("json_output", False)
    setup_logging(level=log_level, json_output=json_log)

    rl_config = config.get("server", {}).get("rate_limit", {})
    if rl_config.get("enabled", True):
        rate_limiter = RateLimiter(rl_config.get("requests_per_minute", 60))

    # MCP bridge (client: connect to external MCP servers)
    global _mcp_bridge
    mcp_config = config.get("mcp", {})
    if mcp_config.get("enabled") and mcp_config.get("servers"):
        from ..mcp.bridge import MCPBridge
        _mcp_bridge = MCPBridge()
        await _mcp_bridge.connect_from_config({"servers": mcp_config["servers"]})
        log.info("mcp_loaded", extra={"tools": _mcp_bridge.tool_count, "servers": len(mcp_config["servers"])})

    # MCP server (expose TaskTraceAI tools to external MCP clients)
    global _mcp_server, _mcp_tools
    wd = config.get("agent", {}).get("working_dir", ".")
    _mcp_tools = create_standalone_registry(wd)
    _mcp_server = MCPServer()
    _mcp_server.set_tool_executor(lambda name, args: _mcp_tools.execute(name, args))
    _mcp_server.set_tool_schemas(_mcp_tools.get_schemas())
    log.info("mcp_server_ready", extra={"tools": len(_mcp_tools)})

    # Task scheduler — runs persisted scheduled tasks in background
    global _scheduler, _scheduler_task
    from ..scheduler import TaskScheduler

    async def _scheduled_runner(task: str) -> str:
        try:
            llm = create_llm(config.get("llm", {}).get("provider", "deepseek"))
            agent = Agent(llm=llm, config=AgentConfig(verbose=False))
            return await agent.run(task)
        except Exception as e:
            return f"Scheduled task failed: {e}"

    _scheduler = TaskScheduler(_scheduled_runner)
    _scheduler_task = asyncio.create_task(_scheduler.start())
    log.info("scheduler_started")

    log.info("server_starting", extra={"port": config["server"]["port"]})
    yield
    _scheduler.stop()
    _scheduler_task.cancel()
    try:
        await _scheduler_task
    except asyncio.CancelledError:
        pass
    if _mcp_bridge:
        await _mcp_bridge.close_all()
        _mcp_bridge = None
    _mcp_server = None
    # Clean up browser singleton
    try:
        from ..tools.browser import cleanup_browser
        await cleanup_browser()
    except Exception:
        pass
    log.info("server_stopping")


app = FastAPI(
    title="TaskTraceAI API",
    version=__version__,
    docs_url="/api/docs" if os.getenv("ENV") != "production" else None,
    redoc_url="/api/redoc" if os.getenv("ENV") != "production" else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.get("server", {}).get("cors_origins", ["*"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Auth middleware ──
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    # Generate request ID for tracing
    req_id = generate_id()
    request_id_var.set(req_id)
    request.state.request_id = req_id

    # Rate limiting
    if rate_limiter:
        client_id = request.headers.get("X-API-Key", request.client.host if request.client else "unknown")
        if not rate_limiter.check(client_id):
            return JSONResponse(
                status_code=429,
                content={"error": "Rate limit exceeded", "request_id": req_id},
            )

    # API key auth for protected routes
    auth_config = config.get("server", {}).get("auth", {})
    if auth_config.get("enabled") and request.url.path.startswith("/api/"):
        if request.url.path in ("/api/health", "/api/status"):
            pass  # Public endpoints
        else:
            valid_keys = auth_config.get("api_keys", [])
            if valid_keys:
                api_key = request.headers.get("X-API-Key") or request.query_params.get("api_key")
                if api_key not in valid_keys:
                    return JSONResponse(status_code=401, content={"error": "Invalid API key"})

    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    return response


# ── State ──
_agents: dict[str, Agent] = {}  # task_id -> Agent (multi-task isolation)
_mcp_bridge: Any | None = None
_mcp_server: MCPServer | None = None
_mcp_tools: ToolRegistry | None = None
_scheduler: Any | None = None
_scheduler_task: asyncio.Task | None = None
_connections: list[WebSocket] = []
_subscriptions: dict[int, set[str]] = {}
_tasks: dict[str, dict[str, Any]] = {}
_approval_waiters: dict[str, asyncio.Future[bool]] = {}


# ── Models ──
class RunRequest(BaseModel):
    task: str = Field(..., min_length=1, max_length=10000)
    model: str = ""
    provider: str = ""
    enable_computer: bool = False
    enable_browser: bool = False
    max_steps: int = Field(default=50, ge=1, le=200)
    permission_mode: str = "safe"


class AgentStatusResponse(BaseModel):
    running: bool
    steps: int
    trace: list[dict]
    metrics: dict | None = None


# ── Health & Readiness ──
@app.get("/api/health")
async def health():
    return {
        "status": "healthy",
        "version": __version__,
        "timestamp": time.time(),
    }


@app.get("/api/ready")
async def readiness():
    """Kubernetes readiness probe for API and LLM connectivity."""
    checks = {"api": True, "llm": False, "memory": True}
    try:
        # Quick LLM connectivity check
        llm = create_llm(config.get("llm", {}).get("provider", "deepseek"))
        await llm.chat(
            [type("Message", (), {"role": "user", "content": "ping"})()],
            max_tokens=1,
        )
        checks["llm"] = True
    except Exception as e:
        checks["llm"] = False
        checks["llm_error"] = str(e)[:200]

    all_ready = all(v for k, v in checks.items() if not k.startswith("llm_error"))
    status_code = 200 if all_ready else 503
    return JSONResponse(content=checks, status_code=status_code)


@app.get("/api/status", response_model=AgentStatusResponse)
async def status():
    if not _agents:
        return AgentStatusResponse(running=False, steps=0, trace=[], metrics=None)
    # Return status of most recent agent
    agent = list(_agents.values())[-1]
    return AgentStatusResponse(
        running=True,
        steps=len(agent.trace),
        trace=[
            {"step": s.step_num, "thought": s.thought[:200],
             "action": s.action, "observation": (s.observation or "")[:200]}
            for s in agent.trace[-20:]
        ],
        metrics=agent.metrics.summary() if agent.metrics else None,
    )


@app.get("/api/config")
async def runtime_config():
    provider, model = _server_defaults()
    return {
        "provider": provider,
        "model": model,
        "permission_mode": "review",
        "version": __version__,
    }


@app.post("/api/run")
async def run_task(req: RunRequest, request: Request, *, start_immediately: bool = True):
    default_provider, default_model = _server_defaults()
    provider = req.provider or default_provider
    model = req.model or default_model
    log.info("task_submitted", extra={"task": req.task[:200], "provider": provider, "model": model})

    max_runs = int(os.getenv("TASKTRACEAI_MAX_CONCURRENT_RUNS", "3"))
    active_runs = sum(1 for t in _tasks.values() if t.get("status") == "running")
    if active_runs >= max_runs:
        raise HTTPException(
            status_code=429,
            detail=f"Too many concurrent runs ({active_runs}/{max_runs}). Wait for one to finish.",
        )

    try:
        permission_mode = normalize_permission_mode(req.permission_mode)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if permission_mode == "confirm" and start_immediately:
        raise HTTPException(
            status_code=400,
            detail="Review mode requires the WebSocket dashboard approval flow. Use safe or auto for HTTP API runs.",
        )

    try:
        llm = create_llm(provider)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    task_id = generate_id()
    async def _permission_callback(action, action_input, risk, description, tid=task_id):
        approval_id = generate_id()
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        _approval_waiters[approval_id] = future
        await _broadcast_approval_request(
            task_id=tid,
            approval_id=approval_id,
            action=action,
            risk=str(getattr(risk, "value", risk)),
            description=description,
        )
        try:
            return await asyncio.wait_for(future, timeout=300)
        except asyncio.TimeoutError:
            return False
        finally:
            _approval_waiters.pop(approval_id, None)

    agent_config = AgentConfig(
        model=model,
        max_steps=req.max_steps,
        enable_computer_control=req.enable_computer,
        enable_browser=req.enable_browser,
        permission_mode=permission_mode,
        permission_callback=_permission_callback if permission_mode == "confirm" else None,
        stream_steps=True,
        step_callback=lambda step, tid=task_id: _broadcast_step(step, tid),
        plan_callback=lambda plan, tid=task_id: _broadcast_plan(plan, tid),
    )

    agent = Agent(llm=llm, config=agent_config)
    if _mcp_bridge:
        _mcp_bridge.register_all(agent.tools)
    _agents[task_id] = agent
    _tasks[task_id] = {"status": "running", "task": req.task}

    if start_immediately:
        asyncio.create_task(_run_and_broadcast(req.task, task_id, agent))
    return {"status": "started", "task_id": task_id, "task": req.task}


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    if task_id not in _tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return _tasks[task_id]


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    _connections.append(ws)
    ws_key = id(ws)
    _subscriptions[ws_key] = set()
    log.info("ws_connected", extra={"total": len(_connections)})
    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "run":
                try:
                    req = RunRequest(**msg.get("payload", {}))
                    response = await run_task(req, ws, start_immediately=False)  # type: ignore[arg-type]
                except HTTPException as e:
                    await ws.send_json({"type": "error", "error": str(e.detail)})
                    continue
                task_id = response.get("task_id")
                if task_id:
                    _subscriptions.setdefault(ws_key, set()).add(task_id)
                    await ws.send_json({"type": "started", "task_id": task_id})
                    agent = _agents.get(task_id)
                    if agent:
                        asyncio.create_task(_run_and_broadcast(req.task, task_id, agent))
            elif msg.get("type") == "subscribe":
                task_id = str(msg.get("task_id", "")).strip()
                if not task_id:
                    await ws.send_json({"type": "error", "error": "task_id is required"})
                    continue
                _subscriptions.setdefault(ws_key, set()).add(task_id)
                await ws.send_json({"type": "subscribed", "task_id": task_id})
            elif msg.get("type") == "cancel":
                task_id = msg.get("task_id", "")
                agent = _agents.get(task_id) if task_id else (list(_agents.values())[-1] if _agents else None)
                if agent:
                    agent.cancel()
                    await ws.send_json({"type": "status", "status": "cancelled"})
            elif msg.get("type") == "approval":
                approval_id = str(msg.get("approval_id", ""))
                approved = bool(msg.get("approved"))
                future = _approval_waiters.get(approval_id)
                if future and not future.done():
                    future.set_result(approved)
            elif msg.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        if ws in _connections:
            _connections.remove(ws)
        _subscriptions.pop(ws_key, None)
        log.info("ws_disconnected", extra={"total": len(_connections)})


def _state_message(state: str, action: str = "") -> str:
    if state == "planning":
        return "Building a plan with the model..."
    if state == "thinking":
        return "Waiting for the model to choose the next action..."
    if state == "acting":
        return f"Running {action}..." if action else "Running the selected action..."
    return "Agent is working..."


async def _broadcast_task_payload(task_id: str, payload: dict[str, Any]):
    dead = []
    for ws in _connections:
        subscribed = _subscriptions.get(id(ws), set())
        if task_id and task_id not in subscribed:
            continue
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in _connections:
            _connections.remove(ws)
        _subscriptions.pop(id(ws), None)


async def _broadcast_plan(plan_text: str, task_id: str = ""):
    state = "planning" if plan_text == "__planning_started__" else "plan_ready"
    await _broadcast_task_payload(task_id, {
        "type": "plan",
        "task_id": task_id,
        "state": state,
        "plan": plan_text,
        "message": _state_message("planning") if state == "planning" else "Plan ready.",
    })


async def _broadcast_step(step, task_id: str = ""):
    if isinstance(step, str):
        await _broadcast_task_payload(task_id, {
            "type": "state",
            "task_id": task_id,
            "state": step,
            "message": _state_message(step),
        })
        return

    if isinstance(step, dict):
        state = str(step.get("state") or "working")
        action = str(step.get("action") or "")
        await _broadcast_task_payload(task_id, {
            "type": "state",
            "task_id": task_id,
            "state": state,
            "action": action,
            "thought": str(step.get("thought") or ""),
            "message": _state_message(state, action),
        })
        return

    await _broadcast_task_payload(task_id, {
        "type": "step",
        "task_id": task_id,
        "step": step.step_num,
        "thought": step.thought,
        "action": step.action,
        "observation": step.observation,
    })


async def _broadcast_approval_request(
    task_id: str,
    approval_id: str,
    action: str,
    risk: str,
    description: str,
):
    await _broadcast_task_payload(task_id, {
        "type": "approval_required",
        "task_id": task_id,
        "approval_id": approval_id,
        "action": action,
        "risk": risk,
        "description": description,
    })


# ── MCP Server Endpoints (Streamable HTTP Transport) ──


@app.post("/mcp")
async def mcp_post(request: Request):
    """Handle MCP JSON-RPC requests over HTTP POST."""
    if _mcp_server is None:
        raise HTTPException(status_code=503, detail="MCP server not available")

    body = await request.json()
    method = body.get("method", "")
    params = body.get("params")
    req_id = body.get("id", "")

    session_id = request.headers.get("Mcp-Session-Id")
    session = _mcp_server.get_session(session_id) if session_id else None

    if method == "initialize":
        session = _mcp_server.create_session()
        result = await _mcp_server.handle_request(method, params, session)
        response = JSONResponse(content={
            "jsonrpc": "2.0",
            "id": req_id,
            **result,
        })
        response.headers["Mcp-Session-Id"] = session.session_id
        return response

    if session is None:
        return JSONResponse(
            status_code=400,
            content={
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32001, "message": "No session. Send initialize first."},
            },
        )

    result = await _mcp_server.handle_request(method, params, session)
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        **result,
    }


@app.get("/mcp")
async def mcp_get(request: Request):
    """SSE endpoint for MCP server-to-client notifications."""
    if _mcp_server is None:
        raise HTTPException(status_code=503, detail="MCP server not available")

    session_id = request.headers.get("Mcp-Session-Id")
    if not session_id or not _mcp_server.get_session(session_id):
        raise HTTPException(status_code=400, detail="Invalid or missing Mcp-Session-Id")

    async def event_stream():
        session = _mcp_server.get_session(session_id)
        try:
            while True:
                events = await session.get_events()
                if events:
                    for event in events:
                        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                else:
                    yield ": heartbeat\n\n"
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.delete("/mcp")
async def mcp_delete(request: Request):
    """Clean up an MCP session."""
    if _mcp_server is None:
        raise HTTPException(status_code=503, detail="MCP server not available")

    session_id = request.headers.get("Mcp-Session-Id")
    if session_id:
        _mcp_server.remove_session(session_id)
    return {"status": "ok"}


async def _run_and_broadcast(task: str, task_id: str, agent: "Agent"):
    try:
        result = await agent.run(task)
        _tasks[task_id] = {
            "status": "completed",
            "task": task,
            "result": result,
            "metrics": agent.metrics.summary(),
        }
        for ws in list(_connections):
            subscribed = _subscriptions.get(id(ws), set())
            if task_id not in subscribed:
                continue
            try:
                await ws.send_json({
                    "type": "complete",
                    "task_id": task_id,
                    "result": result,
                    "metrics": agent.metrics.summary(),
                    "trace": [
                        {"step": s.step_num, "thought": s.thought,
                         "action": s.action, "observation": s.observation}
                        for s in agent.trace
                    ],
                })
            except Exception:
                if ws in _connections:
                    _connections.remove(ws)
                _subscriptions.pop(id(ws), None)
    except Exception as e:
        log.error("task_failed", extra={"task_id": task_id, "error": str(e)})
        _tasks[task_id] = {"status": "failed", "error": str(e)}
        for ws in list(_connections):
            subscribed = _subscriptions.get(id(ws), set())
            if task_id not in subscribed:
                continue
            try:
                await ws.send_json({"type": "error", "task_id": task_id, "error": str(e)})
            except Exception:
                if ws in _connections:
                    _connections.remove(ws)
                _subscriptions.pop(id(ws), None)
    finally:
        _agents.pop(task_id, None)


# Serve static dashboard. Prefer packaged assets so `pip install TaskTraceAI`
# includes the web UI; keep the source-tree path for editable development.
dashboard_path = Path(__file__).parent / "static"
if not dashboard_path.exists():
    dashboard_path = Path(__file__).parent.parent.parent / "dashboard" / "out"
if dashboard_path.exists():
    app.mount("/", __import__("fastapi.staticfiles").staticfiles.StaticFiles(
        directory=str(dashboard_path), html=True
    ), name="dashboard")
