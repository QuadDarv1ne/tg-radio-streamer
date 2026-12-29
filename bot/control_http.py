"""Заголовки HTTP к control API воркера (туннели localtunnel и т.п.)."""

from __future__ import annotations

import secrets
from collections.abc import Mapping
from typing import Any


def extract_control_token(headers: Mapping[str, Any]) -> str:
    """Токен из X-Control-Token или Authorization: Bearer …"""
    direct = headers.get("X-Control-Token") or headers.get("x-control-token")
    if direct:
        # strip() срезает и CR: .env с CRLF-переводами оставляет CR в значениях
        return str(direct).strip()
    auth = headers.get("Authorization") or headers.get("authorization") or ""
    auth = str(auth).strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def control_token_valid(headers: Mapping[str, Any], expected: str) -> bool:
    if not expected:
        return True
    supplied = extract_control_token(headers)
    # expected тоже чистим: .env с CRLF оставляет CR в конце значения,
    # и compare_digest честно отвергает пару "tok" vs "tok\r"
    return secrets.compare_digest(supplied, str(expected).strip())


RETRYABLE_GATEWAY_STATUS = frozenset({502, 503, 504})
GET_RETRY_ATTEMPTS = 3


def format_worker_http_error(status: int, detail: str, base_url: str) -> str:
    msg = f"воркер ответил {status}: {str(detail)[:200]}"
    if status not in RETRYABLE_GATEWAY_STATUS:
        return msg
    if "loca.lt" in (base_url or ""):
        return (
            f"{msg}\n"
            "<i>Туннель localtunnel иногда отдаёт 502 — подождите 10–20 с и повторите. "
            "Держите окно watcher открытым.</i>"
        )
    return f"{msg}\n<i>Шлюз до воркера временно недоступен — повторите через несколько секунд.</i>"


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
