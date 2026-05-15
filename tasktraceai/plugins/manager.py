"""Plugin manager — discovery, loading, and hook execution."""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..paths import resolve_data_path

@dataclass
class PluginManifest:
    """Metadata for a plugin, loaded from plugin.yaml or entry point."""
    name: str
    version: str = "0.2.0"
    description: str = ""
    author: str = ""
    tools: list[dict[str, Any]] = field(default_factory=list)
    hooks: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    entry_point: str = ""


class Plugin:
    """Base class for plugins. Override methods as needed."""

    def __init__(self, manifest: PluginManifest):
        self.manifest = manifest

    def on_agent_start(self, agent: Any, task: str) -> None:
        """Called when an agent run begins."""

    def on_tool_call(self, tool_name: str, inputs: dict, result: str) -> str | None:
        """Called after each tool execution. Return modified result or None."""
        return None

    def on_agent_finish(self, agent: Any, result: str) -> str | None:
        """Called when an agent run finishes. Return modified result or None."""
        return None

    def get_tools(self) -> dict[str, Callable]:
        """Return callables to register as agent tools."""
        return {}

    async def setup(self) -> None:
        """Async setup called once on plugin load."""

    async def teardown(self) -> None:
        """Async teardown."""


class PluginManager:
    """Discovers, loads, and manages plugins.

    Usage:
        mgr = PluginManager()
        mgr.discover()
        mgr.register_to_agent(agent)
    """

    def __init__(self, search_paths: list[str] | None = None):
        primary_plugins_dir = resolve_data_path("plugins", is_dir=True)
        default_paths = [
            str(primary_plugins_dir),
        ]
        self._search_paths = search_paths or list(dict.fromkeys(default_paths))
        self._loaded: dict[str, Plugin] = {}

    def discover(self) -> list[PluginManifest]:
        """Find all available plugins."""
        manifests: list[PluginManifest] = []

        # 1. Scan plugin directories
        for search_path in self._search_paths:
            p = Path(search_path)
            if not p.exists():
                continue
            for plugin_dir in p.iterdir():
                if not plugin_dir.is_dir():
                    continue
                manifest_path = plugin_dir / "plugin.yaml"
                if not manifest_path.exists():
                    manifest_path = plugin_dir / "plugin.json"
                if manifest_path.exists():
                    m = self._load_manifest(manifest_path)
                    if m:
                        manifests.append(m)

        # 2. Discover via Python entry points
        try:
            eps = importlib.metadata.entry_points(group="tasktraceai.plugins")
            for ep in eps:
                manifests.append(PluginManifest(
                    name=ep.name,
                    entry_point=ep.value,
                    description=f"Entry point plugin: {ep.name}",
                ))
        except Exception:
            pass  # entry_points not available on older Python versions

        return manifests

    def load(self, manifest: PluginManifest) -> Plugin | None:
        """Load a single plugin from its manifest."""
        if manifest.name in self._loaded:
            return self._loaded[manifest.name]

        if not manifest.entry_point:
            return None

        try:
            module_path, attr = manifest.entry_point.rsplit(":", 1)
            module = importlib.import_module(module_path)
            factory = getattr(module, attr)
            plugin = factory(manifest) if callable(factory) else factory
            if isinstance(plugin, Plugin):
                self._loaded[manifest.name] = plugin
                return plugin
        except Exception as e:
            print(f"[PluginManager] Failed to load {manifest.name}: {e}", file=sys.stderr)

        return None

    def load_all(self) -> int:
        """Discover and load all plugins. Returns loaded count."""
        manifests = self.discover()
        for m in manifests:
            self.load(m)
        return len(self._loaded)

    def register_to_agent(self, agent: Any) -> int:
        """Register all loaded plugin tools into an agent's ToolRegistry. Returns tool count."""
        count = 0
        for plugin in self._loaded.values():
            for name, func in plugin.get_tools().items():
                agent.tools.register(name, func)
                count += 1
        return count

    def get_plugin(self, name: str) -> Plugin | None:
        return self._loaded.get(name)

    def list_plugins(self) -> list[PluginManifest]:
        return [p.manifest for p in self._loaded.values()]

    @property
    def loaded(self) -> list[Plugin]:
        return list(self._loaded.values())

    def _load_manifest(self, path: Path) -> PluginManifest | None:
        try:
            data = path.read_text(encoding="utf-8")
            if path.suffix == ".yaml":
                import yaml  # type: ignore[import-untyped]
                d = yaml.safe_load(data)
            else:
                d = json.loads(data)
            return PluginManifest(**{k: v for k, v in d.items() if k in PluginManifest.__dataclass_fields__})
        except Exception as e:
            print(f"[PluginManager] Corrupt manifest {path}: {e}", file=sys.stderr)
            return None
