"""Проверка доступности воркера (health/status) для скриптов и webhook."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .control_http import control_request_headers


@dataclass(frozen=True)
class MonitorResult:
    ok: bool
    code: int  # 0 = ок, 1 = сбой проверки, 2 = воркер ответил, но эфир не в норме
    message: str
    data: dict[str, Any]


def fetch_worker_json(base_url: str, path: str, token: str = "", *, timeout: float = 15.0) -> dict[str, Any]:
    url = base_url.rstrip("/") + path
    req = urllib.request.Request(
        url, headers=control_request_headers(base_url, token), method="GET"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
        finally:
            # HTTPError держит открытый дескриптор ответа — без close он течёт до GC
            exc.close()
        raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"воркер недоступен: {exc.reason}") from exc
    data = json.loads(body)
    if not isinstance(data, dict):
        raise RuntimeError("воркер вернул не объект JSON")
    return data


def evaluate_health(data: dict[str, Any], *, strict_streams: bool) -> int:
    if not data.get("ok"):
        return 1
    running = int(data.get("running_streams", 0) or 0)
    total = int(data.get("targets_total", 0) or 0)
    if strict_streams and total > 0 and running == 0:
        return 1
    return 0


def evaluate_status(data: dict[str, Any], *, expect_running: bool) -> int:
    if not data.get("ok", True):
        return 1
    if not expect_running:
        return 0
    stalled = [
        str(t.get("name", "?"))
        for t in data.get("targets", [])
        if t.get("enabled") and not t.get("running")
    ]
    return 1 if stalled else 0


def stalled_target_names(data: dict[str, Any]) -> list[str]:
    return [
        str(t.get("name", "?"))
        for t in data.get("targets", [])
        if t.get("enabled") and not t.get("running")
    ]


def probe_worker(
    base_url: str,
    token: str = "",
    *,
    expect_running: bool = False,
    strict_health: bool = False,
    timeout: float = 15.0,
) -> MonitorResult:
    """Одна проверка: connectivity + опционально состояние эфиров."""
    use_status = expect_running
    path = "/status" if use_status else "/health"
    try:
        data = fetch_worker_json(base_url, path, token, timeout=timeout)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        return MonitorResult(False, 1, str(exc), {})

    if use_status:
        code = evaluate_status(data, expect_running=True)
        if code:
            names = stalled_target_names(data)
            return MonitorResult(
                False,
                2,
                "включённые цели без эфира: " + ", ".join(names),
                data,
            )
        return MonitorResult(True, 0, "ok", data)

    code = evaluate_health(data, strict_streams=strict_health)
    if code:
        return MonitorResult(
            False,
            2,
            "есть цели, но running_streams=0",
            data,
        )
    running = int(data.get("running_streams", 0) or 0)
    total = int(data.get("targets_total", 0) or 0)
    if total > 0 and running == 0:
        return MonitorResult(True, 0, "warning: стримы не идут", data)
    return MonitorResult(True, 0, "ok", data)