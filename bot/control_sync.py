"""Синхронный клиент control API воркера (urllib, для Netlify и тестов)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from .control_http import (
    GET_RETRY_ATTEMPTS,
    RETRYABLE_GATEWAY_STATUS,
    control_request_headers,
    format_worker_http_error,
)


class ControlSyncError(Exception):
    """Ошибка управления стримером; текст можно показать пользователю."""


class SyncRemoteController:
    """Зеркало bot.controller.RemoteController без aiohttp."""

    def __init__(self, base_url: str, token: str = "", timeout: float = 10.0) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = control_request_headers(self._base, self._token)
        headers["Content-Type"] = "application/json"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        url = self._base + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        wait = self._timeout if timeout is None else timeout
        attempts = GET_RETRY_ATTEMPTS if method == "GET" else 1
        text = ""
        for attempt in range(attempts):
            req = urllib.request.Request(url, data=data, headers=self._headers(), method=method)
            try:
                with urllib.request.urlopen(req, timeout=wait) as resp:
                    text = resp.read().decode("utf-8", errors="replace")
                break
            except urllib.error.HTTPError as exc:
                try:
                    text = exc.read().decode("utf-8", errors="replace")
                finally:
                    # HTTPError держит открытый дескриптор ответа — без close он течёт до GC
                    exc.close()
                try:
                    detail = json.loads(text).get("detail", text)
                except ValueError:
                    detail = text
                if method == "GET" and exc.code in RETRYABLE_GATEWAY_STATUS and attempt < attempts - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise ControlSyncError(format_worker_http_error(exc.code, str(detail), self._base)) from exc
            except urllib.error.URLError as exc:
                raise ControlSyncError(f"воркер недоступен ({url}): {exc.reason}") from exc
            except TimeoutError as exc:
                hint = " Запрос мог всё же выполниться — проверьте /status." if method != "GET" else ""
                raise ControlSyncError(f"воркер недоступен ({url}): таймаут.{hint}") from exc
        if not text:
            return {}
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ControlSyncError(f"воркер вернул некорректный ответ: {text[:200]}") from exc

    def status(self) -> dict[str, Any]:
        return self._request("GET", "/status")

    def start(self, name: str | None = None) -> dict[str, Any]:
        return self._request("POST", "/start", {"name": name})

    def stop(self, name: str | None = None) -> dict[str, Any]:
        return self._request("POST", "/stop", {"name": name})

    def add_target(self, name: str, url: str) -> dict[str, Any]:
        return self._request("POST", "/targets", {"name": name, "url": url})

    def remove_target(self, name: str) -> dict[str, Any]:
        return self._request("DELETE", f"/targets/{name}")

    def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        return self._request("POST", f"/targets/{name}/preset", {"preset": preset})

    def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        return self._request("POST", f"/targets/{name}/source", {"url": url})

    def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        return self._request("POST", f"/platforms/{platform}/source", {"url": url})

    def set_source(self, url: str) -> dict[str, Any]:
        return self._request("PUT", "/source", {"url": url})

    def target_log(self, name: str, lines: int = 20) -> str:
        lines = max(1, min(lines, 50))
        data = self._request("GET", f"/targets/{name}/log?lines={lines}")
        return str(data.get("text", ""))

    def reload_from_disk(self) -> dict[str, Any]:
        return self._request("POST", "/reload")

    def station_health(self) -> dict[str, Any]:
        return self._request("GET", "/stations/health")

    def events(self, count: int = 20) -> list[dict[str, Any]]:
        count = max(1, min(count, 200))
        data = self._request("GET", f"/events?count={count}")
        items = data.get("events", [])
        return [row for row in items if isinstance(row, dict)] if isinstance(items, list) else []

    def probe_stations(self) -> dict[str, Any]:
        return self._request("POST", "/stations/probe", {}, timeout=max(300.0, self._timeout))

    def favorites(self) -> list[str]:
        data = self._request("GET", "/favorites")
        fav = data.get("favorites", [])
        return [str(x) for x in fav] if isinstance(fav, list) else []

    def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        return self._request("POST", "/favorites/toggle", {"id": station_id})

    def get_settings(self) -> dict[str, Any]:
        data = self._request("GET", "/settings")
        st = data.get("settings", {})
        return st if isinstance(st, dict) else {}

    def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"apply_to_streams": apply_to_streams}
        if audio_aac_bitrate is not None:
            body["audio_aac_bitrate"] = audio_aac_bitrate
        if audio_loudnorm is not None:
            body["audio_loudnorm"] = audio_loudnorm
        return self._request("PUT", "/settings", body)

    def playlists(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/playlists")
        items = data.get("playlists", [])
        return [row for row in items if isinstance(row, dict)] if isinstance(items, list) else []
