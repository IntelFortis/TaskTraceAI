"""Filesystem path helpers for TaskTraceAI local data."""

from __future__ import annotations

from pathlib import Path


_PRIMARY_HOME_DIR = ".tasktraceai"


def app_home() -> Path:
    """Return the primary app home directory."""
    return Path.home() / _PRIMARY_HOME_DIR


def resolve_data_path(relative_path: str, *, is_dir: bool) -> Path:
    """Resolve a local TaskTraceAI data path."""
    return app_home() / relative_path
