"""FlareSolverr client — solves a Cloudflare challenge for a URL and hands the resulting
cf_clearance cookies (+ the matching User-Agent) to yt-dlp.

cf_clearance is bound to (egress IP + User-Agent). FlareSolverr runs on the same host as the
worker, so the egress IP matches; the caller MUST send the returned User-Agent for the cookie
to validate. Disabled when ``settings.flaresolverr_url`` is empty.
"""

import json
import logging
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)


def _write_netscape_cookies(cookies: list[dict], dest_dir: Path) -> str:
    """Write FlareSolverr cookies to a Netscape cookies.txt yt-dlp can read. Returns the path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="cf_", suffix=".txt", dir=str(dest_dir))
    lines = ["# Netscape HTTP Cookie File\n"]
    for c in cookies:
        domain = c.get("domain", "")
        include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
        path_field = c.get("path", "/")
        secure = "TRUE" if c.get("secure") else "FALSE"
        expiry = int(c.get("expiry") or c.get("expires") or (time.time() + 3600))
        lines.append(
            "\t".join([domain, include_subdomains, path_field, secure, str(expiry), c["name"], c.get("value", "")])
            + "\n"
        )
    with open(fd, "w") as f:
        f.writelines(lines)
    return path


def solve(url: str) -> tuple[str, str] | None:
    """Solve the Cloudflare challenge for ``url`` via FlareSolverr.

    Returns ``(cookiefile_path, user_agent)`` on success, or ``None`` when FlareSolverr is
    disabled, unreachable, or fails to solve. A distinct ``flaresolverr_unreachable`` warning is
    logged for connection/transport failures so an outage is diagnosable separately from a
    genuine Cloudflare block.
    """
    if not settings.flaresolverr_url:
        return None

    body = json.dumps({"cmd": "request.get", "url": url, "maxTimeout": settings.flaresolverr_timeout_ms}).encode()
    req = urllib.request.Request(settings.flaresolverr_url, data=body, headers={"Content-Type": "application/json"})
    timeout_s = settings.flaresolverr_timeout_ms / 1000 + 30
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        logger.warning(f"flaresolverr_unreachable: {settings.flaresolverr_url}: {e}")
        return None
    except Exception as e:
        logger.warning(f"FlareSolverr solve failed for {url}: {e}")
        return None

    solution = data.get("solution") or {}
    cookies = solution.get("cookies") or []
    user_agent = solution.get("userAgent")
    if data.get("status") != "ok" or not user_agent or not any(c.get("name") == "cf_clearance" for c in cookies):
        logger.warning(f"FlareSolverr did not return cf_clearance for {url}: status={data.get('status')}")
        return None

    cookiefile = _write_netscape_cookies(cookies, settings.temp_path)
    logger.info(f"FlareSolverr solved challenge for {url} ({len(cookies)} cookies)")
    return cookiefile, user_agent
