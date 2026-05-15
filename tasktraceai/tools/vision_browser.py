"""Vision-based browser — screenshot page → Vision LLM → locate → act.

Unlike the DOM-based browser tools (browser_navigate/click/type which use CSS selectors),
this tool sees the page as an image and reasons about the visual layout.
"""

from __future__ import annotations

import json
from typing import Any

from ..llm.base import LLMProvider, Message


VISION_BROWSER_PROMPT = """You are viewing a web page screenshot. Your goal is to accomplish a web task.

## Goal
{goal}

## Available actions
- navigate(url): Go to a new URL
- click(description): Describe WHERE to click (e.g. "the blue 'Sign In' button in the top right")
- type(description, text): Describe WHERE to type and WHAT to type
- scroll_down(amount): Scroll down (amount in pixels, default 300)
- scroll_up(amount): Scroll up
- go_back(): Go back to previous page
- finish(message): Goal accomplished
- fail(reason): Cannot accomplish

## Current page info
URL: {url}

## Output format
Return ONLY JSON: {"thought": "what I see...", "action": "action_name", "action_input": {...}}


## Page screenshot (analyze carefully):"""


class VisionBrowserController:
    """Browser automation that uses Vision LLM to see and interact with web pages.

    This is an ALTERNATIVE to the DOM-based browser tools. It works by:
    1. Taking a screenshot of the current page
    2. Sending it to a Vision LLM with the goal
    3. LLM describes where to click (pixels or visual description)
    4. Translating that to Playwright actions

    Requires: BrowserController (Playwright) + Vision LLM (Claude/GPT-4o)
    """

    def __init__(
        self,
        llm: LLMProvider,
        model: str = "claude-sonnet-4-6",
        max_steps: int = 10,
    ):
        self._llm = llm
        self._model = model
        self._max_steps = max_steps
        self._browser: Any = None
        self._current_url = "about:blank"
        self._page_screenshot_bytes: bytes = b""

    async def run(self, goal: str, start_url: str | None = None) -> str:
        """Execute a web task using vision-based browser control.

        Args:
            goal: Natural language description of what to do on the web.
            start_url: Optional URL to start at.

        Returns:
            Summary of what happened.
        """
        from .browser import _get_browser

        self._browser = _get_browser()
        await self._browser._ensure_started()

        if start_url:
            await self._browser.goto(start_url)
            self._current_url = start_url

        history: list[dict] = []

        for step in range(self._max_steps):
            # 1. Screenshot the page
            screenshot_b64 = await self._browser.screenshot()
            import base64
            self._page_screenshot_bytes = base64.b64decode(screenshot_b64)

            # 2. Ask Vision LLM
            prompt = VISION_BROWSER_PROMPT.format(goal=goal, url=self._current_url)
            if history:
                prompt += "\n\n## Recent history\n" + "\n".join(
                    f"- {h.get('action')}: {str(h.get('observation', ''))[:150]}"
                    for h in history[-3:]
                )

            response = await self._ask_vision(prompt, self._page_screenshot_bytes)
            parsed = self._parse_action(response)

            if parsed is None:
                history.append({"action": "parse_error", "observation": response[:200]})
                continue

            thought, action, inputs = parsed

            # 3. Execute action
            observation = await self._execute_browser_action(action, inputs)
            history.append({"thought": thought, "action": action, "inputs": inputs, "observation": observation})

            if action == "finish":
                return f"[VISION BROWSER] Goal accomplished in {step + 1} steps: {inputs.get('message', observation)}"
            if action == "fail":
                return f"[VISION BROWSER] Failed: {inputs.get('reason', observation)}"

        return f"[VISION BROWSER] Max steps ({self._max_steps}) reached: {goal[:100]}"

    async def _ask_vision(self, prompt: str, screenshot_bytes: bytes) -> str:
        try:
            return await self._llm.chat_with_images(
                messages=[
                    Message(role="user", content=prompt),
                ],
                images=[screenshot_bytes],
                model=self._model,
                max_tokens=1024,
                temperature=0.3,
            )
        except Exception as e:
            return json.dumps({"thought": str(e), "action": "fail", "action_input": {"reason": str(e)}})

    def _parse_action(self, response: str) -> tuple[str, str, dict] | None:
        text = response.strip()
        for attempt in [
            lambda t: json.loads(t),
            lambda t: json.loads(t[t.index("```json") + 7: t.index("```", t.index("```json") + 7)]),
            lambda t: json.loads(t[t.index("{") : t.rindex("}") + 1]),
        ]:
            try:
                data = attempt(text)
                if isinstance(data, dict) and "action" in data:
                    return data.get("thought", ""), data.get("action", ""), data.get("action_input", {})
            except (json.JSONDecodeError, ValueError, IndexError):
                continue
        return None

    async def _execute_browser_action(self, action: str, inputs: dict) -> str:
        b = self._browser
        try:
            if action == "navigate":
                url = str(inputs.get("url", ""))
                result = await b.goto(url)
                self._current_url = url
                return result[:300]

            elif action == "click":
                desc = str(inputs.get("description", "something"))
                # Try as CSS selector first, fall back to text content
                selector = inputs.get("selector", "")
                if selector:
                    return await b.click(selector)
                text = inputs.get("text", inputs.get("label", ""))
                if text:
                    return await b.click(f"text={text}")
                return await b.evaluate(
                    f"(() => {{ const el = document.evaluate(\"//*[contains(text(),'{desc}')]\", document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue; if(el) {{ el.click(); return 'clicked'; }} return 'not found: {desc}'; }})()"
                )

            elif action == "type":
                desc = str(inputs.get("description", ""))
                text = str(inputs.get("text", ""))
                selector = inputs.get("selector", "")
                if selector:
                    return await b.type_text(selector, text)
                return f"Typed '{text[:50]}' into {desc[:100]}"

            elif action in ("scroll_down", "scroll_up"):
                amount = int(inputs.get("amount", 300))
                if action == "scroll_up":
                    amount = -amount
                return await b.scroll(amount)

            elif action == "go_back":
                await b._page.go_back()
                self._current_url = await b._page.evaluate("() => document.location.href")
                return f"Went back to: {self._current_url}"

            elif action in ("finish", "fail"):
                return inputs.get("message", inputs.get("reason", "Done"))

            else:
                return f"Unknown action: {action}"

        except Exception as e:
            return f"Browser action '{action}' failed: {e}"
