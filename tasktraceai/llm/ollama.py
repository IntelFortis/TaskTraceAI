"""Ollama local LLM provider for fully offline operation."""

import os
from .base import LLMProvider, Message


class OllamaProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, host: str | None = None, **kwargs):
        super().__init__(api_key=api_key, **kwargs)
        self._host = host or os.getenv("OLLAMA_HOST", "http://localhost:11434")
        self._timeout = float(os.getenv("TASKTRACEAI_LLM_TIMEOUT", "120"))

    @property
    def default_model(self) -> str:
        return "llama3.2"

    @property
    def supports_vision(self) -> bool:
        return True  # llama3.2-vision and others support this

    async def chat(
        self,
        messages: list[Message],
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs,
    ) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._host}/api/chat",
                json={
                    "model": model or self.default_model,
                    "messages": [{"role": m.role, "content": m.content} for m in messages],
                    "options": {
                        "temperature": temperature,
                        "num_predict": max_tokens,
                    },
                    "stream": False,
                },
            )
            data = response.json()
            return data.get("message", {}).get("content", "")

    async def chat_with_images(
        self,
        messages: list[Message],
        images: list[bytes],
        model: str | None = None,
        **kwargs,
    ) -> str:
        import base64
        import httpx

        last = messages[-1]
        images_b64 = [base64.b64encode(img).decode("utf-8") for img in images]

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.post(
                f"{self._host}/api/chat",
                json={
                    "model": model or self.default_model,
                    "messages": [
                        *[{"role": m.role, "content": m.content} for m in messages[:-1]],
                        {
                            "role": last.role,
                            "content": last.content,
                            "images": images_b64,
                        },
                    ],
                    "stream": False,
                },
            )
            data = response.json()
            return data.get("message", {}).get("content", "")
