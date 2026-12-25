"""Заголовки HTTP к control API воркера (туннели localtunnel и т.п.)."""
from __future__ import annotations


def control_request_headers(base_url: str, token: str = "") -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "tg-radio-streamer"}
    if token:
        headers["X-Control-Token"] = token
    if "loca.lt" in (base_url or ""):
        headers["Bypass-Tunnel-Reminder"] = "true"
    return headers