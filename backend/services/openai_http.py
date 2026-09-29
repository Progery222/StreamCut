"""httpx client factory for OpenAI SDK clients.

When settings.openai_proxy is set (e.g. http://146.103.120.54:3128), OpenAI SDK
traffic is tunnelled through that forward proxy via CONNECT, so the geo-blocked
server egress never talks to api.openai.com directly. Scoped on purpose: only the
clients built with this helper are proxied — a global HTTPS_PROXY would also route
yt-dlp/media downloads through the proxy host.
"""

import httpx
from config import settings


def openai_http_client(timeout: httpx.Timeout | float | None = None) -> httpx.AsyncClient | None:
    """AsyncClient routed via settings.openai_proxy, or None to keep the SDK default."""
    if not settings.openai_proxy:
        return None
    return httpx.AsyncClient(proxy=settings.openai_proxy, timeout=timeout)


def chat_client_credentials() -> tuple[str, str | None]:
    """(api_key, base_url) for the analyzer/post-generator chat client (never for Whisper),
    switched as a PAIR keyed on settings.llm_base_url so a key for one provider can never be
    sent to the other: LLM_BASE_URL set -> LLM_API_KEY at that base_url (LLM_API_KEY must also
    be set, or this raises); LLM_BASE_URL empty -> plain OpenAI via OPENAI_API_KEY, ignoring a
    stray LLM_API_KEY with no base_url to send it to.
    """
    if settings.llm_base_url:
        if not settings.llm_api_key:
            raise RuntimeError("LLM_BASE_URL задан, но LLM_API_KEY пуст")
        return settings.llm_api_key, settings.llm_base_url
    return settings.openai_api_key, None
