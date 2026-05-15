import asyncio
from pathlib import Path

from .registry import ToolRegistry
from .sandbox import SandboxExecutor


def create_standalone_registry(working_dir: str = ".") -> ToolRegistry:
    """Create a ToolRegistry with standalone tool implementations.

    These tools operate independently of the Agent loop, suitable for
    the MCP server and CLI `mcp call`.
    """
    registry = ToolRegistry()
    wd = working_dir
    sandbox = SandboxExecutor()

    async def tool_shell(command: str) -> str:
        result = await sandbox.run_shell(command, cwd=wd)
        output = result.stdout
        if result.stderr:
            output += "\n[stderr]\n" + result.stderr
        return output

    async def tool_read_file(path: str) -> str:
        p = Path(wd) / path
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

    async def tool_write_file(path: str, content: str) -> str:
        p = Path(wd) / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return f"Written {len(content)} bytes to {p}"

    async def tool_edit_file(path: str, old: str, new: str) -> str:
        p = Path(wd) / path
        if not p.exists():
            return f"File not found: {p}"
        text = p.read_text(encoding="utf-8")
        if old not in text:
            return f"Text not found in {path}"
        text = text.replace(old, new, 1)
        p.write_text(text, encoding="utf-8")
        return f"Edited {p}"

    async def tool_web_search(query: str) -> str:
        try:
            from duckduckgo_search import DDGS
            results = await asyncio.to_thread(lambda: list(DDGS().text(query, max_results=5)))
            if results:
                return "\n\n".join(
                    f"{i+1}. {r['title']}\n   {r['href']}\n   {r['body'][:200]}"
                    for i, r in enumerate(results)
                )
        except (ImportError, Exception):
            pass
        return f"Search: {query}\n(pip install duckduckgo-search for live results)"

    async def tool_web_fetch(url: str) -> str:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(url, follow_redirects=True)
                return resp.text[:3000]
        except Exception as e:
            return f"Error: {e}"

    async def tool_python(code: str) -> str:
        result = await sandbox.run_python(code)
        output = result.stdout
        if result.stderr:
            output += "\n[stderr]\n" + result.stderr
        return output

    async def tool_think(about: str) -> str:
        return f"Analysis: {about}"

    registry.register("shell", tool_shell, "Run a shell command")
    registry.register("read_file", tool_read_file, "Read a file from the filesystem")
    registry.register("write_file", tool_write_file, "Write content to a file")
    registry.register("edit_file", tool_edit_file, "Edit a file with find-and-replace")
    registry.register("web_search", tool_web_search, "Search the web")
    registry.register("web_fetch", tool_web_fetch, "Fetch content from a URL")
    registry.register("python", tool_python, "Execute Python code")
    registry.register("think", tool_think, "Think through a problem without acting")
    return registry


__all__ = ["ToolRegistry", "create_standalone_registry"]
