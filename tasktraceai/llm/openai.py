"""OpenAI LLM provider with GPT-4o, GPT-4.1, o-series, and compatible APIs."""

import os
from typing import Any, cast

from .base import LLMProvider, Message


class OpenAIProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, base_url: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self._api_key = api_key or os.getenv("OPENAI_API_KEY")
        self._base_url = base_url or os.getenv("OPENAI_BASE_URL")
        self._timeout = float(os.getenv("TASKTRACEAI_LLM_TIMEOUT", "60"))

    @property
    def default_model(self) -> str:
        return "gpt-4o"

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
        from openai import AsyncOpenAI

        client = AsyncOpenAI(api_key=self._api_key, base_url=self._base_url, timeout=self._timeout)
        response = await client.chat.completions.create(
            model=model or self.default_model,
            messages=cast(Any, [{"role": m.role, "content": m.content} for m in messages]),
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        return response.choices[0].message.content or ""

    async def chat_with_images(
        self,
        messages: list[Message],
        images: list[bytes],
        model: str | None = None,
        **kwargs,
    ) -> str:
        from openai import AsyncOpenAI
        import base64

        client = AsyncOpenAI(api_key=self._api_key, base_url=self._base_url, timeout=self._timeout)

        # Build multimodal content
        content: list[dict[str, Any]] = []
        for img in images:
            b64 = base64.b64encode(img).decode("utf-8")
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"},
            })

        # Last message gets the images
        msgs: list[dict[str, Any]] = [{"role": m.role, "content": m.content} for m in messages[:-1]]
        msgs.append({"role": messages[-1].role, "content": [
            {"type": "text", "text": messages[-1].content},
            *content,
        ]})

        response = await client.chat.completions.create(
            model=model or self.default_model,
            messages=cast(Any, msgs),
            **kwargs,
        )
        return response.choices[0].message.content or ""
