"""Dynamic tool registry for registering, describing, and executing tools."""

import inspect
from typing import Any, Callable


class ToolRegistry:
    """Registry for agent tools with automatic schema generation."""

    def __init__(self):
        self._tools: dict[str, Callable[..., Any]] = {}
        self._schemas: dict[str, dict[str, Any]] = {}

    def register(self, name: str, func: Callable[..., Any], description: str | None = None,
                 schema: dict[str, Any] | None = None) -> None:
        """Register a callable as a tool. Schema auto-extracted from signature unless overridden."""
        self._tools[name] = func

        if schema:
            self._schemas[name] = schema
        else:
            sig = inspect.signature(func)
            params: dict[str, Any] = {}
            required: list[str] = []

            for param_name, param in sig.parameters.items():
                if param_name in ("self", "kwargs"):
                    continue
                param_type = "string"
                if param.annotation is not inspect.Parameter.empty:
                    type_map = {int: "integer", float: "number", bool: "boolean", str: "string"}
                    param_type = type_map.get(param.annotation, "string")

                params[param_name] = {"type": param_type}
                if param.default is inspect.Parameter.empty:
                    required.append(param_name)

            self._schemas[name] = {
                "name": name,
                "description": description or (func.__doc__ or "").strip().split("\n")[0],
                "parameters": {
                    "type": "object",
                    "properties": params,
                    "required": required,
                },
            }

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)
        self._schemas.pop(name, None)

    def get_descriptions(self) -> str:
        """Get a formatted string describing all registered tools."""
        lines = ["Available tools:"]
        for name, schema in self._schemas.items():
            desc = schema.get("description", "No description")
            params = schema.get("parameters", {}).get("properties", {})
            param_str = ", ".join(params.keys()) if params else "none"
            lines.append(f"  - {name}({param_str}) - {desc}")
        return "\n".join(lines)

    def get_schemas(self) -> list[dict[str, Any]]:
        return list(self._schemas.values())

    async def execute(self, name: str, inputs: dict[str, Any]) -> str:
        """Execute a tool by name with given inputs."""
        if name not in self._tools:
            return f"Unknown tool: {name}. Available: {list(self._tools.keys())}"

        func = self._tools[name]
        try:
            result = func(**inputs)
            if inspect.isawaitable(result):
                result = await result
            return str(result)
        except TypeError as e:
            return f"Invalid arguments for '{name}': {e}\nExpected: {self._schemas.get(name, {}).get('parameters', {})}"
        except Exception as e:
            return f"Tool '{name}' failed: {e}"

    @property
    def tool_names(self) -> list[str]:
        return list(self._tools.keys())

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)
