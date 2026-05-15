"""Vision-based computer use: screenshot, reason about the UI, then act."""

from __future__ import annotations

import asyncio
import json

from ..llm.base import LLMProvider, Message
from ..computer.controller import ComputerController

COMPUTER_USE_SYSTEM_PROMPT = """You are controlling a computer desktop. You will be given:
1. A goal the user wants to accomplish on the desktop
2. A screenshot of the current screen state
3. A history of previous actions and their results

Based on the screenshot and goal, decide the NEXT action to take.

## Available actions

- click(x, y): Click at pixel coordinates
- double_click(x, y): Double click at coordinates
- right_click(x, y): Right click at coordinates
- type(text): Type the exact text
- press(key): Press a key (e.g. "enter", "escape", "tab", "ctrl+c")
- scroll(amount): Scroll (positive=down, negative=up)
- drag(x1, y1, x2, y2): Drag from start to end
- screenshot: Take a new screenshot (use to verify results)
- wait(seconds): Wait for the specified time
- finish(message): Goal is accomplished, report what happened
- fail(reason): Goal cannot be accomplished

## Output format
Respond with ONLY a JSON object:
{"thought": "What I see and why I'm taking this action", "action": "action_name", "action_input": {...}}

## Rules
1. Look CAREFULLY at the screenshot before deciding.
2. If you see the goal is already achieved, use finish.
3. If you're stuck after 3 attempts on the same thing, try a different approach.
4. Use exact pixel coordinates from what you SEE in the screenshot.
5. After clicking a button, consider whether you need to wait for UI to update.
6. For text input: click the field first, then type.
7. Be precise with coordinates 鈥?estimate from what you see."""


class VisionComputerController:
    """Autonomous desktop agent powered by screenshot + Vision LLM.

    Usage:
        controller = VisionComputerController(computer, llm, model="claude-sonnet-4-6")
        result = await controller.run("Open Chrome and navigate to github.com")
    """

    def __init__(
        self,
        computer: ComputerController,
        llm: LLMProvider,
        model: str = "claude-sonnet-4-6",
        max_steps: int = 15,
    ):
        self._computer = computer
        self._llm = llm
        self._model = model
        self._max_steps = max_steps
        self._screen_size = (1920, 1080)  # Will be calibrated on first screenshot
        self._consecutive_failures = 0
        self._last_coords: dict = {}

    async def run(self, goal: str) -> str:
        """Execute a goal using vision-based computer control. Returns a summary."""
        history: list[dict] = []
        step_count = 0

        for step in range(self._max_steps):
            step_count = step + 1
            # 1. Screenshot
            screenshot = await self._computer.screenshot()
            if screenshot is None:
                return "[FAIL] Could not capture screen 鈥?is a display available?"

            # Calibrate screen size on first screenshot
            if self._screen_size == (1920, 1080) and screenshot.size:
                self._screen_size = screenshot.size

            # 2. Ask Vision LLM (include screen size for coordinate calibration)
            vision_response = await self._ask_vision(goal, screenshot.data, history)


            parsed = self._parse_action(vision_response)
            if parsed is None:
                history.append({"error": "Failed to parse LLM response", "raw": vision_response[:200]})
                continue

            thought, action, inputs = parsed

            # 3. Execute action
            observation = await self._execute_action(action, inputs)
            history.append({"thought": thought, "action": action, "inputs": inputs, "observation": observation})

            # Failure recovery: track consecutive failures
            if "failed" in observation.lower():
                self._consecutive_failures += 1
            else:
                self._consecutive_failures = 0

            # After 3 consecutive failures, force a fresh screenshot and retry with different approach
            if self._consecutive_failures >= 3:
                history.append({"action": "recovery", "observation": "3 consecutive failures 鈥?recalibrating and trying different approach"})
                self._consecutive_failures = 0

            if action == "finish":
                return f"[COMPUTER USE] Goal accomplished in {step_count} steps: {inputs.get('message', observation)}"
            if action == "fail":
                return f"[COMPUTER USE] Failed after {step_count} steps: {inputs.get('reason', observation)}"

        return f"[COMPUTER USE] Reached max steps ({self._max_steps}) without completing: {goal[:100]}"

    async def _ask_vision(self, goal: str, screenshot_bytes: bytes, history: list[dict]) -> str:
        """Send screenshot + goal to Vision LLM, get action decision."""
        history_text = ""
        if history:
            recent = history[-5:]  # Keep last 5 for context
            history_text = "## Previous actions\n" + "\n".join(
                f"- {h.get('action', '?')}: {str(h.get('observation', ''))[:150]}"
                for h in recent
            )

        prompt = f"""## Goal
{goal}

{history_text}

## Current Screenshot
Analyze the screenshot above. What do you see? What action should be taken next?"""

        try:
            response = await self._llm.chat_with_images(
                messages=[
                    Message(role="system", content=COMPUTER_USE_SYSTEM_PROMPT),
                    Message(role="user", content=prompt),
                ],
                images=[screenshot_bytes],
                model=self._model,
                max_tokens=1024,
                temperature=0.3,
            )
            return response
        except Exception as e:
            return json.dumps({"thought": f"Vision LLM error: {e}", "action": "fail", "action_input": {"reason": str(e)}})

    def _parse_action(self, response: str) -> tuple[str, str, dict] | None:
        """Extract {thought, action, action_input} from LLM response."""
        text = response.strip()
        for attempt in [
            lambda t: json.loads(t),
            lambda t: json.loads(t[t.index("```json") + 7: t.index("```", t.index("```json") + 7)]),
            lambda t: json.loads(t[t.index("{") : t.rindex("}") + 1]),
        ]:
            try:
                data = attempt(text)
                if isinstance(data, dict) and "action" in data:
                    return (
                        data.get("thought", ""),
                        data.get("action", ""),
                        data.get("action_input", {}),
                    )
            except (json.JSONDecodeError, ValueError, IndexError):
                continue
        return None

    async def _execute_action(self, action: str, inputs: dict) -> str:
        """Execute a single desktop action."""
        try:
            if action == "click":
                x, y = int(inputs.get("x", 0)), int(inputs.get("y", 0))
                self._computer.click(x, y)
                return f"Clicked at ({x}, {y})"

            elif action == "double_click":
                x, y = int(inputs.get("x", 0)), int(inputs.get("y", 0))
                self._computer.click(x, y)
                await asyncio.sleep(0.1)
                self._computer.click(x, y)
                return f"Double-clicked at ({x}, {y})"

            elif action == "right_click":
                x, y = int(inputs.get("x", 0)), int(inputs.get("y", 0))
                self._computer.right_click()
                return f"Right-clicked at ({x}, {y})"

            elif action == "type":
                text = str(inputs.get("text", ""))
                self._computer.type_text(text)
                return f"Typed: {text[:50]}"

            elif action == "press":
                key = str(inputs.get("key", ""))
                self._computer.press_key(key)
                return f"Pressed: {key}"

            elif action == "scroll":
                amount = int(inputs.get("amount", 0))
                self._computer.scroll(amount)
                return f"Scrolled by {amount}"

            elif action == "drag":
                x1, y1 = int(inputs.get("x1", 0)), int(inputs.get("y1", 0))
                x2, y2 = int(inputs.get("x2", 0)), int(inputs.get("y2", 0))
                self._computer.drag(x1, y1, x2, y2)
                return f"Dragged from ({x1},{y1}) to ({x2},{y2})"

            elif action == "wait":
                seconds = float(inputs.get("seconds", 1))
                await asyncio.sleep(min(seconds, 5))
                return f"Waited {seconds}s"

            elif action == "screenshot":
                return "Screenshot taken"

            elif action == "hotkey":
                keys = str(inputs.get("keys", "")).split("+")
                self._computer.hotkey(*[k.strip() for k in keys])
                return f"Pressed hotkey: {'+'.join(keys)}"

            elif action == "finish":
                return inputs.get("message", "Task completed")

            elif action == "fail":
                return inputs.get("reason", "Unknown failure")

            else:
                return f"Unknown action: {action}"

        except Exception as e:
            return f"Action '{action}' failed: {e}"
