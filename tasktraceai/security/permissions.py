"""Tool risk classification and permission gate model."""

from enum import Enum
from typing import Literal


class RiskLevel(str, Enum):
    SAFE = "safe"
    MODERATE = "moderate"
    DANGEROUS = "dangerous"


TOOL_RISK: dict[str, RiskLevel] = {
    # Safe: read-only, no side effects.
    "think": RiskLevel.SAFE,
    "read_file": RiskLevel.SAFE,
    "browser_get_text": RiskLevel.SAFE,
    "browser_screenshot": RiskLevel.SAFE,
    "finish": RiskLevel.SAFE,

    # Moderate: network access or limited writes.
    "web_search": RiskLevel.MODERATE,
    "web_fetch": RiskLevel.MODERATE,
    "python": RiskLevel.MODERATE,
    "browser_navigate": RiskLevel.MODERATE,
    "browser_click": RiskLevel.MODERATE,
    "browser_type": RiskLevel.MODERATE,
    "browser_evaluate": RiskLevel.MODERATE,

    # Dangerous: system access, file writes, desktop control.
    "shell": RiskLevel.DANGEROUS,
    "write_file": RiskLevel.DANGEROUS,
    "edit_file": RiskLevel.DANGEROUS,
    "computer_use": RiskLevel.DANGEROUS,
    "computer_use_vision": RiskLevel.DANGEROUS,
}


PermissionMode = Literal["auto", "confirm", "deny_dangerous"]
PERMISSION_MODE_ALIASES = {
    "auto": "auto",
    "yes": "auto",
    "confirm": "confirm",
    "review": "confirm",
    "ask": "confirm",
    "safe": "deny_dangerous",
    "deny_dangerous": "deny_dangerous",
    "deny-dangerous": "deny_dangerous",
    "strict": "deny_dangerous",
}


def normalize_permission_mode(value: str) -> PermissionMode:
    """Normalize user-facing permission mode aliases to internal mode names."""
    normalized = PERMISSION_MODE_ALIASES.get(value.strip().lower())
    if not normalized:
        allowed = ", ".join(sorted(PERMISSION_MODE_ALIASES))
        raise ValueError(f"Unknown permission mode '{value}'. Use one of: {allowed}")
    return normalized  # type: ignore[return-value]


class PermissionGate:
    """Controls whether a tool call should be allowed based on risk level."""

    def __init__(self, mode: PermissionMode | str = "confirm"):
        self.mode = normalize_permission_mode(mode)

    def needs_approval(self, tool_name: str, tool_input: dict | None = None) -> bool:
        """Check if this tool call requires user confirmation."""
        risk = TOOL_RISK.get(tool_name, RiskLevel.DANGEROUS)
        if self.mode == "auto":
            return False
        if self.mode == "deny_dangerous":
            return risk == RiskLevel.DANGEROUS
        return risk == RiskLevel.DANGEROUS

    def is_denied(self, tool_name: str) -> bool:
        """Check if tool is completely denied in current mode."""
        if self.mode == "deny_dangerous":
            return TOOL_RISK.get(tool_name, RiskLevel.DANGEROUS) == RiskLevel.DANGEROUS
        return False

    def risk_level(self, tool_name: str) -> RiskLevel:
        """Get the risk level of a tool."""
        return TOOL_RISK.get(tool_name, RiskLevel.DANGEROUS)

    def describe_action(self, tool_name: str, tool_input: dict | None = None) -> str:
        """Generate a human-readable description of what the tool will do."""
        inputs = tool_input or {}
        if tool_name == "shell":
            return f"Run command: {inputs.get('command', '?')[:100]}"
        if tool_name in ("write_file", "edit_file"):
            return f"Write to file: {inputs.get('path', '?')}"
        if tool_name == "computer_use":
            return f"Desktop action: {inputs.get('action', '?')} at {inputs.get('x', '?')},{inputs.get('y', '?')}"
        if tool_name == "computer_use_vision":
            return f"Vision desktop control: {inputs.get('goal', '?')[:100]}"
        if tool_name.startswith("browser_"):
            return f"Browser: {tool_name}; {str(inputs)[:100]}"
        return f"{tool_name}: {str(inputs)[:100]}"
