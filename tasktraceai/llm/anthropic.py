"""Anthropic Claude LLM provider with prompt caching support."""

import os
from typing import Any, cast

from .base import LLMProvider, Message


class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self._api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self._timeout = float(os.getenv("TASKTRACEAI_LLM_TIMEOUT", "60"))

    @property
    def default_model(self) -> str:
        return "claude-sonnet-4-6"

    @property
    def supports_vision(self) -> bool:
        return True

    async def chat(
        self,
        messages: list[Message],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> str:
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=self._api_key, timeout=self._timeout)

        # Separate system message from rest
        system_msg = ""
        chat_messages: list[Message] = []
        for m in messages:
            if m.role == "system":
                system_msg = m.content
            else:
                chat_messages.append(m)

        # Build with prompt caching for system message
        system: list[dict[str, Any]] = [{"type": "text", "text": system_msg}]
        if len(system_msg) > 100:
            system[-1]["cache_control"] = {"type": "ephemeral"}

        response = await client.messages.create(
            model=model or self.default_model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=cast(Any, system),
            messages=cast(Any, [{"role": m.role, "content": m.content} for m in chat_messages]),
            **kwargs,
        )
        return str(getattr(response.content[0], "text", ""))

    async def chat_with_images(
        self,
        messages: list[Message],
        images: list[bytes],
        model: str | None = None,
        **kwargs,
    ) -> str:
        from anthropic import AsyncAnthropic
        import base64

        client = AsyncAnthropic(api_key=self._api_key, timeout=self._timeout)

        system_msg = ""
        chat_messages: list[Message] = []
        for m in messages:
            if m.role == "system":
                system_msg = m.content
            else:
                chat_messages.append(m)

        # Last message gets images
        last = chat_messages[-1]
        content: list[dict[str, Any]] = [{"type": "text", "text": last.content}]
        for img in images:
            b64 = base64.b64encode(img).decode("utf-8")
            content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": b64,
                },
            })

        msgs: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in chat_messages[:-1]]
        msgs.append({"role": last.role, "content": content})

        response = await client.messages.create(
            model=model or self.default_model,
            max_tokens=4096,
            system=cast(Any, [{"type": "text", "text": system_msg}]),
            messages=cast(Any, msgs),
            **kwargs,
        )
        return str(getattr(response.content[0], "text", ""))
