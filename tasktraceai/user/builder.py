"""UserMemoryBuilder — analyzes interactions to extract user traits."""

from __future__ import annotations

import json

from ..llm.base import LLMProvider, Message
from .profile import UserProfile


ANALYSIS_PROMPT = """Analyze this interaction with the user and extract observations about them.

User task: {task}
Agent result: {result}
Steps taken: {steps} steps, tools used: {tools_used}

From this interaction, extract 2-5 specific observations about the user. Focus on:
- Technical skill level clues (e.g. "uses advanced git commands" = expert)
- Communication style (e.g. "task was very specific and detailed" = detail_oriented)
- Preferred tools or workflows (e.g. "used web_search extensively" = research_heavy)
- Code style preferences (e.g. "accepted minimal code without comments" = prefers_concise_code)
- Personality traits (e.g. "task involved creative design" = creative)

Return a JSON array of observation strings. Each observation should be a specific, factual statement.
Example: ["The user prefers Python for automation tasks", "The user is detail-oriented, giving very specific requirements"]
Return ONLY valid JSON array, no other text."""

UPDATE_PROMPT = """You are maintaining a user profile based on accumulated observations.

Current profile:
{current_profile}

New observations:
{new_observations}

Update the profile fields based on these observations. Rules:
- Don't remove existing data, only add or refine.
- If observations contradict previous ones, note the shift don't delete old data.
- Keep personality_traits as short labels (max 5).
- Keep common_tasks as brief descriptors (max 5).
- Set communication_style to "concise" or "verbose" based on how detailed their tasks are.
- Set skill_level to "beginner", "intermediate", or "expert" based on technical clues.

Return a JSON object with ONLY the fields that should be updated. Available fields:
skill_level, communication_style, tone_preference, personality_traits (list),
primary_languages (list), preferred_tools (list), common_tasks (list),
working_style, code_style, output_format, name

Return ONLY valid JSON, no other text."""


class UserMemoryBuilder:
    """Analyzes agent interactions to build and update a UserProfile."""

    def __init__(self, llm: LLMProvider, profile: UserProfile):
        self._llm = llm
        self._profile = profile

    async def analyze_interaction(
        self,
        task: str,
        result: str,
        steps: int,
        tools_used: list[str],
    ) -> list[str]:
        """Analyze one interaction and return new observations about the user."""
        prompt = ANALYSIS_PROMPT.format(
            task=task[:500],
            result=result[:300],
            steps=steps,
            tools_used=", ".join(tools_used[:10]) if tools_used else "none",
        )

        try:
            response = await self._llm.chat(
                messages=[Message(role="user", content=prompt)],
                max_tokens=300,
                temperature=0.3,
            )
            return self._parse_observations(response)
        except Exception:
            return []

    async def update_profile(self, observations: list[str]) -> UserProfile:
        """Merge new observations into the profile using LLM."""
        if not observations:
            return self._profile

        prompt = UPDATE_PROMPT.format(
            current_profile=json.dumps(self._profile.to_dict(), indent=2, ensure_ascii=False),
            new_observations=json.dumps(observations, indent=2, ensure_ascii=False),
        )

        try:
            response = await self._llm.chat(
                messages=[Message(role="user", content=prompt)],
                max_tokens=400,
                temperature=0.2,
            )
            updates = self._parse_updates(response)
            self._apply_updates(updates)
        except Exception as e:
            import sys
            print(f"[UserMemoryBuilder] Profile update failed: {e}", file=sys.stderr)

        return self._profile

    def _parse_observations(self, response: str) -> list[str]:
        text = response.strip()
        if "```" in text:
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [str(s) for s in data if isinstance(s, str) and len(s) > 5]
        except json.JSONDecodeError:
            pass

        # Fallback: treat each non-empty line as an observation
        lines = [line.strip().lstrip("- ").strip() for line in response.split("\n")]
        return [line for line in lines if len(line) > 10 and not line.startswith("{")]

    def _parse_updates(self, response: str) -> dict:
        text = response.strip()
        if "```" in text:
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {}

    def _apply_updates(self, updates: dict) -> None:
        p = self._profile

        str_fields = [
            "skill_level", "communication_style", "tone_preference",
            "working_style", "code_style", "output_format", "name",
        ]
        for f in str_fields:
            if f in updates and isinstance(updates[f], str) and updates[f]:
                setattr(p, f, updates[f])

        list_fields = [
            "personality_traits", "primary_languages", "preferred_tools",
            "common_tasks",
        ]
        for f in list_fields:
            if f in updates and isinstance(updates[f], list):
                current = getattr(p, f) or []
                merged = list(dict.fromkeys(current + updates[f]))  # deduplicate keeping order
                setattr(p, f, merged[:10])
