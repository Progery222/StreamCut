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
