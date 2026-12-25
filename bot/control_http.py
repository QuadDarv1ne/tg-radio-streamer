"""Заголовки HTTP к control API воркера (туннели localtunnel и т.п.)."""
from __future__ import annotations


def default_control_timeout(base_url: str, env_value: str | None = None) -> float:
    """Сколько ждать ответ воркера (сек). loca.lt и POST /start часто >10 с."""
    if env_value:
        try:
            return max(5.0, float(env_value.strip()))
        except ValueError:
            pass
    if "loca.lt" in (base_url or ""):
        return 45.0
    return 20.0


def control_request_headers(base_url: str, token: str = "") -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "tg-radio-streamer"}
    if token:
        headers["X-Control-Token"] = token
    if "loca.lt" in (base_url or ""):
        headers["Bypass-Tunnel-Reminder"] = "true"
    return headers