from .base import LLMProvider, Message
from .openai import OpenAIProvider
from .anthropic import AnthropicProvider
from .ollama import OllamaProvider
from .deepseek import DeepSeekProvider
from .groq import GroqProvider

__all__ = [
    "LLMProvider", "Message",
    "OpenAIProvider", "AnthropicProvider", "OllamaProvider",
    "DeepSeekProvider", "GroqProvider",
    "create_llm",
]

_PROVIDERS = {
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
    "ollama": OllamaProvider,
    "deepseek": DeepSeekProvider,
    "groq": GroqProvider,
}


def create_llm(provider: str, api_key: str | None = None, **kwargs) -> LLMProvider:
    """Factory to create an LLM provider from a string identifier.

    Supported providers: openai, anthropic, ollama, deepseek, groq

    For OpenAI-compatible APIs, use 'openai' with base_url kwarg:
        create_llm("openai", base_url="https://custom.api/v1")
    """
    if provider not in _PROVIDERS:
        raise ValueError(
            f"Unknown provider '{provider}'. Available: {list(_PROVIDERS.keys())}"
        )
    return _PROVIDERS[provider](api_key=api_key, **kwargs)
