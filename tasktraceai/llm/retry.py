"""Exponential backoff retry with jitter for LLM API calls."""

import asyncio
import random
import functools
from typing import TypeVar, Callable, Any

T = TypeVar("T")

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
RETRYABLE_EXCEPTIONS = (
    ConnectionError, TimeoutError, asyncio.TimeoutError,
    OSError,  # includes ConnectionResetError, etc.
)


def is_retryable(error: Exception) -> bool:
    """Check if an error is transient and worth retrying."""
    error_str = str(error).lower()

    for status in RETRYABLE_STATUSES:
        if str(status) in error_str:
            return True

    for keyword in ["timeout", "connection", "rate limit", "server error",
                     "service unavailable", "too many requests"]:
        if keyword in error_str:
            return True

    return isinstance(error, RETRYABLE_EXCEPTIONS)


def retry(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential: bool = True,
):
    """Decorator for async functions with exponential backoff + jitter."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            last_error: Exception | None = None

            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except Exception as e:
                    last_error = e
                    if attempt == max_retries or not is_retryable(e):
                        raise

                    if exponential:
                        delay = min(base_delay * (2 ** attempt), max_delay)
                    else:
                        delay = min(base_delay * (attempt + 1), max_delay)

                    jitter = random.uniform(0, delay * 0.3)
                    total_delay = delay + jitter

                    import logging
                    log = logging.getLogger("tasktraceai.llm.retry")
                    log.warning(
                        f"LLM call failed (attempt {attempt + 1}/{max_retries + 1}), "
                        f"retrying in {total_delay:.1f}s: {e!r}"
                    )
                    await asyncio.sleep(total_delay)

            raise last_error  # type: ignore[misc]

        return wrapper

    return decorator
