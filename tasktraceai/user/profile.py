"""UserProfile — persistent user model that learns across sessions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class UserProfile:
    """Accumulated knowledge about a user, built up over interactions.

    Persisted to ~/.tasktraceai/user_profile_<id>.json as JSON.
    """

    user_id: str = "default"
    name: str = ""

    # Personality & communication
    personality_traits: list[str] = field(default_factory=list)
    communication_style: str = ""       # "concise", "verbose", "balanced"
    tone_preference: str = ""           # "formal", "casual", "technical"

    # Technical ability
    skill_level: str = "intermediate"   # "beginner", "intermediate", "expert"
    primary_languages: list[str] = field(default_factory=list)
    preferred_tools: list[str] = field(default_factory=list)

    # Work habits
    common_tasks: list[str] = field(default_factory=list)
    working_style: str = ""             # "iterative", "plan_first", "exploratory"

    # Code & output preferences
    code_style: str = ""
    output_format: str = ""             # "markdown", "plain", "json"

    # Metadata
    total_interactions: int = 0
    first_seen: str = ""
    last_seen: str = ""
    recent_observations: list[str] = field(default_factory=list)

    def touch(self) -> None:
        """Record an interaction."""
        now = datetime.now(timezone.utc).isoformat()
        if not self.first_seen:
            self.first_seen = now
        self.last_seen = now
        self.total_interactions += 1

    def add_observations(self, observations: list[str]) -> None:
        """Add new observations, keeping the most recent 20."""
        for obs in observations:
            if obs not in self.recent_observations:
                self.recent_observations.append(obs)
        if len(self.recent_observations) > 20:
            self.recent_observations = self.recent_observations[-20:]

    def to_system_prompt(self) -> str:
        """Render the profile as a system prompt block for the LLM."""
        if self.total_interactions == 0:
            return ""

        parts = [
            "## User Profile (learned from past interactions)",
            f"- You have interacted with this user {self.total_interactions} times.",
            f"- First seen: {self.first_seen[:10]}, last seen: {self.last_seen[:10]}",
        ]

        if self.name:
            parts.append(f"- User name: {self.name}")

        if self.skill_level:
            parts.append(f"- Skill level: {self.skill_level}")
        if self.primary_languages:
            parts.append(f"- Primary languages: {', '.join(self.primary_languages[:5])}")
        if self.preferred_tools:
            parts.append(f"- Most used tools: {', '.join(self.preferred_tools[:5])}")

        if self.personality_traits:
            parts.append(f"- Personality traits: {', '.join(self.personality_traits)}")
        if self.communication_style:
            parts.append(f"- Communication: {self.communication_style}")
        if self.tone_preference:
            parts.append(f"- Tone: {self.tone_preference}")

        if self.working_style:
            parts.append(f"- Working style: {self.working_style}")
        if self.common_tasks:
            parts.append(f"- Common tasks: {', '.join(self.common_tasks[:5])}")
        if self.code_style:
            parts.append(f"- Code style: {self.code_style}")
        if self.output_format:
            parts.append(f"- Output format: {self.output_format}")

        if self.recent_observations:
            parts.append("- Recent observations about the user:")
            for obs in self.recent_observations[-5:]:
                parts.append(f"  * {obs}")

        parts.append("Use this profile to tailor your responses and actions.\n")
        return "\n".join(parts)

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "name": self.name,
            "personality_traits": self.personality_traits,
            "communication_style": self.communication_style,
            "tone_preference": self.tone_preference,
            "skill_level": self.skill_level,
            "primary_languages": self.primary_languages,
            "preferred_tools": self.preferred_tools,
            "common_tasks": self.common_tasks,
            "working_style": self.working_style,
            "code_style": self.code_style,
            "output_format": self.output_format,
            "total_interactions": self.total_interactions,
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "recent_observations": self.recent_observations,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "UserProfile":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
