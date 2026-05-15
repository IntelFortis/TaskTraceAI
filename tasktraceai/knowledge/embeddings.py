"""Embedding providers — convert text to vector representations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class EmbeddingProvider(ABC):
    """Abstract interface for text embedding."""

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Convert a batch of texts to embedding vectors."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Dimensionality of the embedding vectors."""


class SentenceTransformerEmbeddings(EmbeddingProvider):
    """Local embeddings via sentence-transformers (all-MiniLM-L6-v2, 384d)."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2"):
        self.model_name = model_name
        self._model = None

    def _get_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(self.model_name)
            except ImportError:
                raise ImportError(
                    "sentence-transformers required: pip install sentence-transformers"
                )
        return self._model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        import asyncio
        model = self._get_model()
        embeddings = await asyncio.to_thread(
            lambda: model.encode(texts, normalize_embeddings=True).tolist()
        )
        return embeddings

    @property
    def dimension(self) -> int:
        return 384


class OpenAIEmbeddings(EmbeddingProvider):
    """OpenAI text-embedding-3-small (1536d)."""

    def __init__(self, api_key: str | None = None, model: str = "text-embedding-3-small"):
        self.api_key = api_key
        self.model = model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        import asyncio
        import os

        def _sync():
            try:
                from openai import OpenAI
            except ImportError:
                raise ImportError("openai required: pip install openai")
            client = OpenAI(api_key=self.api_key or os.getenv("OPENAI_API_KEY"))
            resp = client.embeddings.create(model=self.model, input=texts)
            return [d.embedding for d in resp.data]

        return await asyncio.to_thread(_sync)

    @property
    def dimension(self) -> int:
        return 1536


class OllamaEmbeddings(EmbeddingProvider):
    """Ollama embeddings via /api/embed (nomic-embed-text, 768d).

    Uses Ollama's recommended /api/embed endpoint with batch support.
    Requires Ollama running locally or at a configured host.
    """

    def __init__(self, model: str = "nomic-embed-text", host: str = "http://localhost:11434"):
        self.model = model
        self.host = host.rstrip("/")

    async def embed(self, texts: list[str]) -> list[list[float]]:
        import asyncio

        def _sync():
            import httpx
            try:
                resp = httpx.post(
                    f"{self.host}/api/embed",
                    json={"model": self.model, "input": texts},
                    timeout=60,
                )
                resp.raise_for_status()
                return resp.json()["embeddings"]
            except httpx.ConnectError:
                raise RuntimeError(
                    f"Cannot connect to Ollama at {self.host}. "
                    "Is Ollama running? Install: https://ollama.com"
                )

        return await asyncio.to_thread(_sync)

    @property
    def dimension(self) -> int:
        return 768


def create_embeddings(provider: str = "sentence_transformers", **kwargs: Any) -> EmbeddingProvider:
    """Factory for creating embedding providers.

    Args:
        provider: "sentence_transformers", "openai", or "ollama"
    """
    if provider == "openai":
        return OpenAIEmbeddings(**kwargs)
    elif provider == "ollama":
        return OllamaEmbeddings(**kwargs)
    return SentenceTransformerEmbeddings(**kwargs)
