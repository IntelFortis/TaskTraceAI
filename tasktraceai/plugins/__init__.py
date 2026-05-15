"""Plugin system - community extensions for tools, hooks, and custom behavior."""

from .manager import PluginManager, PluginManifest, Plugin

__all__ = ["PluginManager", "PluginManifest", "Plugin"]
