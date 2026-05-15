"""Configuration loading from YAML files, environment variables, and defaults."""

import copy
import os
from pathlib import Path
from typing import Any

import yaml  # type: ignore


DEFAULT_CONFIG = {
    "agent": {
        "model": "deepseek-chat",
        "max_steps": 50,
        "temperature": 0.7,
        "max_tokens": 4096,
        "verbose": True,
        "working_dir": ".",
    },
    "server": {
        "host": "0.0.0.0",
        "port": 8000,
        "cors_origins": ["*"],
        "auth": {
            "enabled": False,
            "api_keys": [],
            "jwt_secret": "",
        },
        "rate_limit": {
            "enabled": True,
            "requests_per_minute": 60,
        },
    },
    "llm": {
        "provider": "deepseek",
        "providers": {
            "openai": {"api_key_env": "OPENAI_API_KEY", "base_url": None},
            "anthropic": {"api_key_env": "ANTHROPIC_API_KEY"},
            "deepseek": {"api_key_env": "DEEPSEEK_API_KEY", "base_url": "https://api.deepseek.com/v1"},
            "groq": {"api_key_env": "GROQ_API_KEY", "base_url": "https://api.groq.com/openai/v1"},
            "ollama": {"host_env": "OLLAMA_HOST", "default_host": "http://localhost:11434"},
        },
    },
    "logging": {
        "level": "INFO",
        "json_output": False,
    },
    "mcp": {
        "enabled": False,
        "servers": [
            # {"transport": "stdio", "command": "python", "args": ["mcp_server.py"]},
            # {"transport": "sse", "url": "https://mcp.example.com", "api_key": null},
        ],
    },
    "security": {
        "allowed_directories": ["."],
        "sandbox_shell": False,
        "command_timeout": 120,
    },
}

_config_cache: dict[str, Any] | None = None
_config_source_path: Path | None = None


def _find_config_file() -> Path | None:
    """Search for a TaskTraceAI config file in standard locations."""
    search_paths = [
        Path.cwd() / "tasktraceai.yaml",
        Path.cwd() / "config" / "tasktraceai.yaml",
        Path(os.path.expanduser("~")) / ".tasktraceai" / "config.yaml",
        Path("/etc/tasktraceai/config.yaml"),
    ]
    for p in search_paths:
        if p.exists():
            return p
    return None


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override into base."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _env_override(config: dict[str, Any], prefixes: tuple[str, ...] = ("TASKTRACEAI_",)) -> dict[str, Any]:
    """Override config from environment variables."""
    result = copy.deepcopy(config)

    for prefix in prefixes:
        for env_key, env_val in os.environ.items():
            if not env_key.startswith(prefix):
                continue
            parts = env_key[len(prefix):].lower().split("_")
            if len(parts) < 2:
                continue

            section = parts[0]
            key = "_".join(parts[1:])

            if section in result and key in result[section]:
                current = result[section][key]
                if isinstance(current, bool):
                    result[section][key] = env_val.lower() in ("true", "1", "yes")
                elif isinstance(current, int):
                    result[section][key] = int(env_val)
                elif isinstance(current, float):
                    result[section][key] = float(env_val)
                else:
                    result[section][key] = env_val

    return result


def load_config(config_path: str | None = None) -> dict[str, Any]:
    """Load configuration from YAML file, env vars, and defaults.

    Priority: env vars > YAML file > defaults
    """
    global _config_cache, _config_source_path

    if _config_cache is not None and config_path is None:
        return _config_cache

    config: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)

    # Load YAML file
    yaml_path = Path(config_path) if config_path else _find_config_file()
    if yaml_path and yaml_path.exists():
        with open(yaml_path, encoding="utf-8") as f:
            file_config = yaml.safe_load(f) or {}
        config = _deep_merge(config, file_config)
        _config_source_path = yaml_path
    else:
        _config_source_path = None

    # Override from environment
    config = _env_override(config)

    _config_cache = config
    return config


def get_config() -> dict[str, Any]:
    """Get the current cached config, loading if needed."""
    global _config_cache
    if _config_cache is None:
        return load_config()
    return _config_cache


def reload_config(config_path: str | None = None) -> dict[str, Any]:
    """Force reload configuration."""
    global _config_cache, _config_source_path
    _config_cache = None
    _config_source_path = None
    return load_config(config_path)


def get_config_source() -> Path | None:
    """Return the config file path that was loaded, if any."""
    return _config_source_path
