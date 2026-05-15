"""Task planning: break complex goals into executable steps."""

from ..llm.base import LLMProvider, Message


PLANNING_PROMPT = """You are a strategic planner. Given a task, break it down into a clear, ordered plan.

Respond as a JSON array of steps. Each step has:
- "step": step number (integer)
- "goal": what this step achieves (string)
- "tool": the primary tool needed (string, one of: shell, read_file, write_file, edit_file, web_search, web_fetch, python, think, finish)
- "success_criteria": how to know this step is done (string)

Rules:
1. Be concrete and specific; no vague steps
2. Each step should accomplish ONE thing
3. Order steps logically
4. Include verification steps
5. For coding tasks: read first, then write, then test
6. For browsing or web-reading tasks, prefer browser tools or web_fetch; do not plan shell/curl unless the user explicitly asks for command-line fetching.

Example for "Create a Python web scraper":
[
  {"step": 1, "goal": "Create project directory and initialize", "tool": "shell", "success_criteria": "Directory and files exist"},
  {"step": 2, "goal": "Install required packages (requests, beautifulsoup4)", "tool": "shell", "success_criteria": "Packages installed successfully"},
  {"step": 3, "goal": "Write the scraper script", "tool": "write_file", "success_criteria": "Script file created with correct code"},
  {"step": 4, "goal": "Test the scraper on a sample URL", "tool": "shell", "success_criteria": "Scraper runs and outputs data"},
  {"step": 5, "goal": "Add error handling and documentation", "tool": "edit_file", "success_criteria": "Script has try/except and docstring"}
]

Respond ONLY with the JSON array, no other text."""


class Planner:
    """Generates step-by-step plans for agent execution."""

    def __init__(self, llm: LLMProvider):
        self.llm = llm

    async def create_plan(self, task: str) -> str:
        """Create a formatted plan string from a task description."""
        messages = [
            Message(role="system", content=PLANNING_PROMPT),
            Message(role="user", content=task),
        ]

        try:
            response = await self.llm.chat(messages, temperature=0.3, max_tokens=2000)

            import json

            text = response.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            plan_data = json.loads(text)

            lines = []
            for step in plan_data:
                tool = step.get("tool", "?")
                lines.append(
                    f"  [{tool}] Step {step['step']}: {step['goal']}\n"
                    f"     Done when: {step['success_criteria']}"
                )
            return "\n".join(lines)

        except Exception:
            return (
                "Plan: Execute the task step by step.\n"
                "  1. Understand the requirements\n"
                "  2. Take appropriate actions\n"
                "  3. Verify results\n"
                "  4. Complete the task"
            )
