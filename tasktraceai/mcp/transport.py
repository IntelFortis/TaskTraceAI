"""MCP transport layer — stdio subprocess and HTTP+SSE transports."""

import asyncio
import json
import os
from abc import ABC, abstractmethod


# ── Base Transport ──


class MCPTransport(ABC):
    """Abstract transport for MCP communication."""

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def send(self, message: dict) -> None: ...

    @abstractmethod
    async def receive(self) -> dict: ...

    @abstractmethod
    async def close(self) -> None: ...


# ── Stdio Transport ──


class StdioTransport(MCPTransport):
    """MCP transport over stdio — spawns a subprocess as MCP server."""

    def __init__(self, command: str, args: list[str] | None = None,
                 env: dict[str, str] | None = None, cwd: str | None = None):
        self.command = command
        self.args = args or []
        self.env = {**os.environ, **(env or {})}
        self.cwd = cwd
        self._process: asyncio.subprocess.Process | None = None
        self._buffer = b""

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_exec(
            self.command, *self.args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self.env,
            cwd=self.cwd,
        )

    async def send(self, message: dict) -> None:
        if self._process is None or self._process.stdin is None:
            raise RuntimeError("Transport not started")
        data = (json.dumps(message) + "\n").encode("utf-8")
        self._process.stdin.write(data)
        await self._process.stdin.drain()

    async def receive(self) -> dict:
        if self._process is None or self._process.stdout is None:
            raise RuntimeError("Transport not started")
        while True:
            line = await self._process.stdout.readline()
            if not line:
                raise ConnectionError("MCP server process exited")
            try:
                return json.loads(line.decode("utf-8").strip())
            except json.JSONDecodeError:
                continue

    async def close(self) -> None:
        if self._process is not None:
            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=5)
            except (TimeoutError, asyncio.TimeoutError):
                self._process.kill()
            self._process = None


# ── HTTP SSE Transport ──


class SSETransport(MCPTransport):
    """MCP transport over HTTP Server-Sent Events.

    Connects to an MCP server exposed via HTTP+SSE.
    """

    def __init__(self, base_url: str, api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._session_id: str | None = None
        self._request_id = 0

    async def start(self) -> None:
        import httpx

        headers = {"Accept": "text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.base_url}/sse",
                headers=headers,
            )
            # Extract session ID from response
            for line in resp.text.split("\n"):
                if line.startswith("data: ") and "session_id" in line:
                    data = json.loads(line[6:])
                    self._session_id = data.get("session_id")

    async def send(self, message: dict) -> None:
        import httpx

        self._request_id += 1
        message["id"] = str(self._request_id)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self._session_id:
            headers["X-Session-ID"] = self._session_id

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                f"{self.base_url}/message",
                json=message,
                headers=headers,
            )
            resp.raise_for_status()
            self._response_buffer = resp.json()

    async def receive(self) -> dict:
        if hasattr(self, "_response_buffer") and self._response_buffer:
            resp = self._response_buffer
            delattr(self, "_response_buffer")
            return resp
        return {"jsonrpc": "2.0", "result": None, "id": ""}

    async def close(self) -> None:
        self._session_id = None
