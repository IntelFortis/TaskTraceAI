"""Browser automation tools — Playwright-based web interaction."""

from __future__ import annotations

import asyncio
import os
from typing import Any


DEFAULT_NAVIGATION_TIMEOUT_MS = int(os.getenv("TASKTRACEAI_BROWSER_TIMEOUT_MS", "15000"))


class BrowserController:
    """Wrapper around Playwright async API for browser automation.

    Uses a module-level singleton so multiple Agent instances share
    one browser process. Lazily initialised on first tool use.
    """

    def __init__(self, headless: bool = True, browser_type: str = "chromium"):
        self.headless = headless
        self.browser_type = browser_type
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._started = False

    async def start(self) -> str:
        if self._started:
            return "Browser already running."
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            raise RuntimeError(
                "Playwright not installed. Run: pip install playwright && playwright install chromium"
            )
        self._playwright = await async_playwright().start()
        browser_launcher = getattr(self._playwright, self.browser_type)
        self._browser = await browser_launcher.launch(headless=self.headless)
        self._context = await self._browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
        )
        self._page = await self._context.new_page()
        self._page.set_default_timeout(DEFAULT_NAVIGATION_TIMEOUT_MS)
        self._page.set_default_navigation_timeout(DEFAULT_NAVIGATION_TIMEOUT_MS)
        self._started = True
        return "Browser started."

    async def stop(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._started = False

    async def _ensure_started(self) -> str:
        if not self._started:
            return await self.start()
        return "Browser already running."

    async def goto(self, url: str) -> str:
        startup = await self._ensure_started()
        try:
            response = await self._page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=DEFAULT_NAVIGATION_TIMEOUT_MS,
            )
            title = await self._page.title()
            text = await self._page.inner_text("body", timeout=5000)
            status = getattr(response, "status", None) if response else None
            status_line = f"HTTP status: {status}\n" if status else ""
            return (
                f"{startup}\n"
                f"Navigated to: {url}\n"
                f"{status_line}"
                f"Title: {title}\n\n"
                f"{text[:500]}"
            )
        except Exception as e:
            return (
                f"Browser navigation failed after {DEFAULT_NAVIGATION_TIMEOUT_MS / 1000:.0f}s: {url}\n"
                f"{type(e).__name__}: {e}\n"
                "Try again, check the network, or set TASKTRACEAI_BROWSER_TIMEOUT_MS=30000."
            )

    async def click(self, selector: str) -> str:
        await self._ensure_started()
        # Dismiss any dialogs before clicking
        await self._dismiss_dialogs()
        for attempt in range(3):
            try:
                await self._page.wait_for_selector(selector, timeout=3000)
                await self._page.click(selector, timeout=5000)
                return f"Clicked: {selector}"
            except Exception as e:
                if attempt == 2:
                    return f"Click failed after 3 attempts: {selector} — {e}"
                await asyncio.sleep(0.5)
        return f"Click failed: {selector}"

    async def type_text(self, selector: str, text: str) -> str:
        await self._ensure_started()
        await self._dismiss_dialogs()
        for attempt in range(3):
            try:
                await self._page.wait_for_selector(selector, timeout=3000)
                await self._page.fill(selector, text, timeout=5000)
                return f"Typed into {selector}: {text[:50]}"
            except Exception as e:
                if attempt == 2:
                    return f"Type failed after 3 attempts: {selector} — {e}"
                await asyncio.sleep(0.5)
        return f"Type failed: {selector}"

    async def _dismiss_dialogs(self) -> None:
        """Auto-dismiss alert/confirm/prompt dialogs (best-effort)."""
        try:
            def _dismiss(dialog):
                try:
                    dialog.dismiss()
                except Exception:
                    pass
            self._page.on("dialog", _dismiss)
        except Exception:
            pass

    async def screenshot(self) -> str:
        """Return base64-encoded PNG screenshot."""
        await self._ensure_started()
        data = await self._page.screenshot(type="png", full_page=False)
        import base64
        return base64.b64encode(data).decode("ascii")

    async def get_text(self, selector: str | None = None) -> str:
        await self._ensure_started()
        if selector:
            element = await self._page.query_selector(selector)
            if element is None:
                return f"Element not found: {selector}"
            text = await element.inner_text()
        else:
            text = await self._page.inner_text("body")
        return text[:3000]

    async def get_html(self) -> str:
        await self._ensure_started()
        html = await self._page.content()
        return html[:5000]

    async def evaluate(self, js: str) -> str:
        await self._ensure_started()
        import json
        result = await self._page.evaluate(js)
        return json.dumps(result, ensure_ascii=False, default=str)

    async def scroll(self, amount: int = 300) -> str:
        await self._ensure_started()
        await self._page.evaluate(f"window.scrollBy(0, {amount})")
        direction = "down" if amount > 0 else "up"
        return f"Scrolled {direction} by {abs(amount)}px"

    async def press_key(self, key: str) -> str:
        await self._ensure_started()
        await self._page.keyboard.press(key)
        return f"Pressed key: {key}"

    async def wait_for(self, selector: str, timeout: int = 5000) -> str:
        await self._ensure_started()
        try:
            await self._page.wait_for_selector(selector, timeout=timeout)
            return f"Element appeared: {selector}"
        except Exception:
            return f"Timeout waiting for: {selector}"


# Module-level singleton
_browser_instance: BrowserController | None = None


def _get_browser() -> BrowserController:
    global _browser_instance
    if _browser_instance is None:
        _browser_instance = BrowserController()
    return _browser_instance


# ── Tool-facing functions ──


async def tool_browser_navigate(url: str) -> str:
    """Navigate to a URL and return the page title and text content."""
    return await _get_browser().goto(url)


async def tool_browser_click(selector: str) -> str:
    """Click an element on the page by CSS selector."""
    return await _get_browser().click(selector)


async def tool_browser_type(selector: str, text: str) -> str:
    """Type text into an input field identified by CSS selector."""
    return await _get_browser().type_text(selector, text)


async def tool_browser_screenshot() -> str:
    """Take a screenshot of the current page. Returns base64-encoded PNG."""
    return await _get_browser().screenshot()


async def tool_browser_get_text(selector: str | None = None) -> str:
    """Get the visible text content of the page or a specific element."""
    return await _get_browser().get_text(selector)


async def tool_browser_evaluate(js: str) -> str:
    """Execute JavaScript in the page and return the JSON-stringified result."""
    return await _get_browser().evaluate(js)


async def cleanup_browser() -> None:
    """Shut down the browser singleton. Called on server shutdown."""
    global _browser_instance
    if _browser_instance is not None:
        await _browser_instance.stop()
        _browser_instance = None
