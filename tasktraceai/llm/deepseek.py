"""DeepSeek LLM provider with native API support."""

import os
from typing import Any, AsyncIterator, cast

from .base import LLMProvider, Message
from .retry import retry


class DeepSeekProvider(LLMProvider):
    """Native DeepSeek provider using the OpenAI-compatible DeepSeek API."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self._api_key = api_key or os.getenv("DEEPSEEK_API_KEY")
        self._base_url = base_url or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        self._timeout = float(os.getenv("TASKTRACEAI_LLM_TIMEOUT", "60"))

    @property
    def default_model(self) -> str:
        return "deepseek-chat"

    @property
    def supports_vision(self) -> bool:
        return False

    @retry(max_retries=3, base_delay=1.0)
    async def chat(
        self,
        messages: list[Message],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> str:
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self._api_key, base_url=self._base_url, timeout=self._timeout)
        response = await client.chat.completions.create(
            model=model or self.default_model,
            messages=cast(Any, [{"role": m.role, "content": m.content} for m in messages]),
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        choice = response.choices[0]
        content = choice.message.content or ""

        if hasattr(choice.message, "reasoning_content") and choice.message.reasoning_content:
            content = f"[Reasoning]\n{choice.message.reasoning_content}\n\n[Answer]\n{content}"

        return content

    async def chat_with_images(
        self,
        messages: list[Message],
        images: list[bytes],
        model: str | None = None,
        **kwargs,
    ) -> str:
        msg = Message(role="user", content="[Images not supported by DeepSeek; using text-only mode]")
        return await self.chat(messages + [msg], model=model, **kwargs)

    async def chat_stream(
        self,
        messages: list[Message],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> AsyncIterator[str]:
        """Stream tokens as they arrive."""
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self._api_key, base_url=self._base_url, timeout=self._timeout)
        stream = await client.chat.completions.create(
            model=model or self.default_model,
            messages=cast(Any, [{"role": m.role, "content": m.content} for m in messages]),
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            **kwargs,
        )
        async_stream = cast(Any, stream)
        async for chunk in async_stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
