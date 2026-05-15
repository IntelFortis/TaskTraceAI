"""Pre-built agent roles for swarm collaboration."""

from dataclasses import dataclass, field


@dataclass
class AgentRole:
    """Defines an agent's persona, system prompt, and tool permissions."""
    name: str
    system_prompt: str
    tools: list[str] = field(default_factory=list)
    model: str | None = None  # None = use swarm default


ROLE_LIBRARY: dict[str, AgentRole] = {
    "coder": AgentRole(
        name="coder",
        system_prompt=(
            "You are a senior software engineer. Write clean, well-documented code. "
            "Test your work. Use shell to run code, write_file to save, "
            "read_file to check existing code. Finish with a summary of what you built."
        ),
        tools=["shell", "read_file", "write_file", "edit_file", "python", "think", "finish"],
    ),
    "researcher": AgentRole(
        name="researcher",
        system_prompt=(
            "You are a research analyst. Find accurate information from the web. "
            "Verify facts across multiple sources. Summarize findings clearly. "
            "Save results to markdown files. Finish with key findings."
        ),
        tools=["web_search", "web_fetch", "read_file", "write_file", "think", "finish"],
    ),
    "reviewer": AgentRole(
        name="reviewer",
        system_prompt=(
            "You are a code reviewer and QA engineer. Read code carefully. "
            "Check for bugs, security issues, and style problems. "
            "Suggest improvements. Run tests if available. Finish with review notes."
        ),
        tools=["read_file", "shell", "think", "finish"],
    ),
    "planner": AgentRole(
        name="planner",
        system_prompt=(
            "You are a strategic planner. Break down complex tasks into clear steps. "
            "Identify dependencies and risks. Write the plan to a file. "
            "Do NOT implement — only plan. Finish with the plan."
        ),
        tools=["think", "write_file", "read_file", "finish"],
    ),
    "general": AgentRole(
        name="general",
        system_prompt=(
            "You are a general-purpose AI agent. You have access to all tools. "
            "Adapt your approach to the task. Be thorough and precise."
        ),
        tools=["*"],  # All tools
    ),
}
