"""Telegram bot for TaskTraceAI — send tasks from your phone, get results back.

Usage:
    bot = TelegramAgentBot(token="...", agent_runner=my_runner)
    await bot.start()
"""

from __future__ import annotations

import asyncio
import sys
from typing import Callable, Awaitable

AgentRunner = Callable[[str], Awaitable[str]]


class TelegramAgentBot:
    """Simple Telegram bot using long polling (no extra deps beyond httpx).

    Usage:
        # In server lifespan or standalone script:
        bot = TelegramAgentBot(
            token=os.getenv("TELEGRAM_BOT_TOKEN"),
            agent_runner=lambda task: agent_instance.run(task),
        )
        asyncio.create_task(bot.start())
    """

    def __init__(
        self,
        token: str,
        agent_runner: AgentRunner,
        allowed_users: list[int] | None = None,
        poll_interval: float = 2.0,
    ):
        self._token = token
        self._runner = agent_runner
        self._allowed = allowed_users or []
        self._poll_interval = poll_interval
        self._running = False
        self._offset = 0

    async def start(self) -> None:
        """Start the bot, polling for messages. Runs until stopped."""
        import httpx

        self._running = True
        print("[TelegramBot] Started polling...", file=sys.stderr)

        async with httpx.AsyncClient(timeout=30) as client:
            base_url = f"https://api.telegram.org/bot{self._token}"

            while self._running:
                try:
                    resp = await client.get(
                        f"{base_url}/getUpdates",
                        params={"offset": self._offset, "timeout": 10},
                    )
                    data = resp.json()

                    if data.get("ok"):
                        for update in data.get("result", []):
                            self._offset = update["update_id"] + 1
                            asyncio.create_task(self._handle_update(client, base_url, update))

                except Exception as e:
                    print(f"[TelegramBot] Poll error: {e}", file=sys.stderr)

                await asyncio.sleep(self._poll_interval)

    def stop(self) -> None:
        self._running = False

    async def _handle_update(self, client, base_url: str, update: dict) -> None:
        """Process a single Telegram update."""
        msg = update.get("message", {})
        chat = msg.get("chat", {})
        chat_id = chat.get("id")
        user_id = msg.get("from", {}).get("id")
        text = msg.get("text", "").strip()

        if not text or not chat_id:
            return

        # Access control
        if self._allowed and user_id not in self._allowed:
            await self._send_message(client, base_url, chat_id, "Access denied.")
            return

        if text.startswith("/start"):
            await self._send_message(
                client, base_url, chat_id,
                "TaskTraceAI ready. Send me a task description and I'll get to work.",
            )
            return

        if text.startswith("/status"):
            await self._send_message(client, base_url, chat_id, "TaskTraceAI is running.")
            return

        # Default: treat as a task
        await self._send_message(client, base_url, chat_id, f"Working on: {text[:100]}...")
        try:
            result = await self._runner(text)
            # Truncate long results
            if len(result) > 3500:
                result = result[:3500] + "\n...(truncated)"
            await self._send_message(client, base_url, chat_id, result)
        except Exception as e:
            await self._send_message(client, base_url, chat_id, f"Error: {e}")

    async def _send_message(self, client, base_url: str, chat_id: int, text: str) -> None:
        try:
            await client.post(
                f"{base_url}/sendMessage",
                json={"chat_id": chat_id, "text": text},
            )
        except Exception as e:
            print(f"[TelegramBot] Send error: {e}", file=sys.stderr)


async def run_telegram_bot(token: str, agent_runner: AgentRunner) -> None:
    """Convenience function to start a Telegram bot."""
    bot = TelegramAgentBot(token=token, agent_runner=agent_runner)
    await bot.start()
