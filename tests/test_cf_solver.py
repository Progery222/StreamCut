"""Etap B: FlareSolverr client — cookie writing, disabled/unreachable handling."""

from __future__ import annotations

import io
import json

import pytest
from config import settings
from services import cf_solver

RUMBLE_URL = "https://rumble.com/v7bcv28-they-lie-you-suffer-wake-up-world.html"


def test_solve_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(settings, "flaresolverr_url", "", raising=False)
    assert cf_solver.solve(RUMBLE_URL) is None


def _fake_urlopen(payload: dict):
    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _open(req, timeout=None):
        return FakeResp(json.dumps(payload).encode())

    return _open


def test_solve_writes_netscape_cookies(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)
    monkeypatch.setattr(settings, "storage_path", str(tmp_path), raising=False)
    payload = {
        "status": "ok",
        "solution": {
            "userAgent": "Mozilla/5.0 Chrome/148 Linux",
            "cookies": [
                {
                    "name": "cf_clearance",
                    "value": "abc",
                    "domain": ".rumble.com",
                    "path": "/",
                    "secure": True,
                    "expiry": 9999999999,
                },
                {"name": "_ga", "value": "x", "domain": "rumble.com"},
            ],
        },
    }
    monkeypatch.setattr("services.cf_solver.urllib.request.urlopen", _fake_urlopen(payload))

    result = cf_solver.solve(RUMBLE_URL)
    assert result is not None
    cookiefile, ua = result
    assert ua == "Mozilla/5.0 Chrome/148 Linux"
    content = open(cookiefile, encoding="utf-8").read()
    assert content.startswith("# Netscape HTTP Cookie File")
    assert "cf_clearance" in content
    # domain is the first field; leading-dot domain -> include-subdomains TRUE
    assert "\n.rumble.com\tTRUE\t" in content
    assert "\nrumble.com\tFALSE\t" in content  # non-dot domain -> FALSE


def test_solve_unreachable_returns_none_and_logs(monkeypatch, caplog):
    import urllib.error

    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)

    def _boom(req, timeout=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("services.cf_solver.urllib.request.urlopen", _boom)
    with caplog.at_level("WARNING"):
        assert cf_solver.solve(RUMBLE_URL) is None
    assert any("flaresolverr_unreachable" in r.message for r in caplog.records)


def test_solve_no_cf_clearance_returns_none(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "flaresolverr_url", "http://fs:8191/v1", raising=False)
    monkeypatch.setattr(settings, "storage_path", str(tmp_path), raising=False)
    payload = {
        "status": "ok",
        "solution": {"userAgent": "UA", "cookies": [{"name": "_ga", "value": "x", "domain": "rumble.com"}]},
    }
    monkeypatch.setattr("services.cf_solver.urllib.request.urlopen", _fake_urlopen(payload))
    assert cf_solver.solve(RUMBLE_URL) is None
