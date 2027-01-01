"""Контроллер стримера: локальный (тот же процесс) или удалённый (HTTP API воркера).

Хендлеры бота не знают, где живёт воркер: в run_local.py им передаётся
LocalController (прямые вызовы), на Vercel/Netlify — RemoteController (HTTP).
"""

from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from typing import Any

import aiohttp

from .control_http import (
    GET_RETRY_ATTEMPTS,
    RETRYABLE_GATEWAY_STATUS,
    control_request_headers,
    format_worker_http_error,
)
from .text_commands import OFFLINE_MESSAGE

log = logging.getLogger(__name__)


class ControllerError(Exception):
    """Ошибка управления стримером; текст показывается пользователю бота."""


class Controller(ABC):
    """Единый интерфейс, которым пользуются хендлеры бота."""

    @abstractmethod
    async def status(self) -> dict[str, Any]: ...

    @abstractmethod
    async def start(self, name: str | None = None) -> dict[str, Any]: ...

    @abstractmethod
    async def stop(self, name: str | None = None) -> dict[str, Any]: ...

    @abstractmethod
    async def toggle(self, name: str) -> dict[str, Any]: ...

    @abstractmethod
    async def add_target(self, name: str, url: str) -> dict[str, Any]: ...

    @abstractmethod
    async def remove_target(self, name: str) -> dict[str, Any]: ...

    @abstractmethod
    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]: ...

    @abstractmethod
    async def set_target_source(self, name: str, url: str) -> dict[str, Any]: ...

    @abstractmethod
    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]: ...

    @abstractmethod
    async def set_source(self, url: str) -> dict[str, Any]: ...

    @abstractmethod
    async def target_log(self, name: str, lines: int = 20) -> str: ...

    @abstractmethod
    async def reload_from_disk(self) -> dict[str, Any]: ...

    @abstractmethod
    async def station_health(self) -> dict[str, Any]: ...

    @abstractmethod
    async def events(self, count: int = 20) -> list[dict[str, Any]]:
        """Последние события воркера (новые сверху): падения, ротации, смены станций."""

    @abstractmethod
    async def probe_stations(self) -> dict[str, Any]: ...

    @abstractmethod
    async def favorites(self) -> list[str]: ...

    @abstractmethod
    async def toggle_favorite(self, station_id: str) -> dict[str, Any]: ...

    @abstractmethod
    async def playlists(self) -> list[dict[str, Any]]:
        """Доступные музыкальные плейлисты [{id, title, tracks}]."""

    async def playlist_cover(self, playlist_id: str) -> bytes:
        """Обложка плейлиста (байты). По умолчанию не поддерживается —
        Local/Remote переопределяют; Sync/Offline оставляют как есть."""
        raise ControllerError("обложки плейлистов недоступны")

    @abstractmethod
    async def get_settings(self) -> dict[str, Any]:
        """Runtime-настройки качества эфира (audio_aac_bitrate, audio_loudnorm)."""

    @abstractmethod
    async def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        """Изменить runtime-настройки; apply_to_streams — перезапустить эфиры сейчас."""

    @abstractmethod
    async def metrics_text(self) -> str:
        """Тело /metrics воркера в формате Prometheus (text exposition)."""


class LocalController(Controller):
    """Бот и стример в одном процессе (run_local.py) — прямые вызовы воркера."""

    def __init__(self, worker) -> None:
        self._worker = worker

    async def _call(self, method, *args, **kwargs):
        try:
            return await method(*args, **kwargs)
        except ValueError as exc:
            raise ControllerError(str(exc)) from exc

    async def status(self) -> dict[str, Any]:
        return self._worker.status()  # метод воркера синхронный — await не нужен

    async def start(self, name: str | None = None) -> dict[str, Any]:
        return await self._call(self._worker.start, name)

    async def stop(self, name: str | None = None) -> dict[str, Any]:
        return await self._call(self._worker.stop, name)

    async def toggle(self, name: str) -> dict[str, Any]:
        return await self._call(self._worker.toggle, name)

    async def add_target(self, name: str, url: str) -> dict[str, Any]:
        return await self._call(self._worker.add_target, name, url)

    async def remove_target(self, name: str) -> dict[str, Any]:
        return await self._call(self._worker.remove_target, name)

    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        return await self._call(self._worker.set_target_preset, name, preset)

    async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        return await self._call(self._worker.set_target_source, name, url)

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        return await self._call(self._worker.set_platform_source, platform, url)

    async def set_source(self, url: str) -> dict[str, Any]:
        return await self._call(self._worker.set_source, url)

    async def target_log(self, name: str, lines: int = 20) -> str:
        try:
            return self._worker.read_target_log(name, lines)
        except ValueError as exc:
            raise ControllerError(str(exc)) from exc

    async def reload_from_disk(self) -> dict[str, Any]:
        return await self._call(self._worker.reload_from_disk)

    async def station_health(self) -> dict[str, Any]:
        return self._worker.station_health_snapshot()

    async def events(self, count: int = 20) -> list[dict[str, Any]]:
        return self._worker.events_snapshot(count)

    async def probe_stations(self) -> dict[str, Any]:
        return await self._call(self._worker.probe_stations_catalog)

    async def favorites(self) -> list[str]:
        return await self._call(self._worker.favorites_snapshot)

    async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        return await self._call(self._worker.toggle_favorite, station_id)

    async def get_settings(self) -> dict[str, Any]:
        return self._worker.get_settings()

    async def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        return await self._call(
            self._worker.update_settings,
            audio_aac_bitrate=audio_aac_bitrate,
            audio_loudnorm=audio_loudnorm,
            apply_to_streams=apply_to_streams,
        )

    async def playlists(self) -> list[dict[str, Any]]:
        from streamer.playlists import list_playlists

        return list_playlists(self._worker.cfg.data_dir)

    async def playlist_cover(self, playlist_id: str) -> bytes:
        from streamer.playlists import playlist_cover as _playlist_cover

        path = _playlist_cover(self._worker.cfg.data_dir, playlist_id)
        if not path:
            raise ControllerError("обложка плейлиста не найдена")
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except OSError as exc:
            raise ControllerError(f"обложка не читается: {exc}") from exc

    async def metrics_text(self) -> str:
        from streamer.metrics import render_prometheus

        return render_prometheus(self._worker.status())


class RemoteController(Controller):
    """Бот на Vercel/Netlify управляет воркером через его control API."""

    def __init__(self, base_url: str, token: str = "", timeout: float = 10.0) -> None:
        self._base = base_url.rstrip("/")
        self._headers = control_request_headers(base_url, token)
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def _request(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        timeout: aiohttp.ClientTimeout | None = None,
    ) -> dict[str, Any]:
        url = self._base + path
        attempts = GET_RETRY_ATTEMPTS if method == "GET" else 1
        try:
            async with aiohttp.ClientSession() as session:
                for attempt in range(attempts):
                    async with session.request(
                        method, url, json=body, headers=self._headers, timeout=timeout or self._timeout
                    ) as resp:
                        text = await resp.text()
                        if resp.status == 200:
                            if not text:
                                return {}
                            try:
                                return json.loads(text)
                            except ValueError as exc:
                                raise ControllerError(f"воркер вернул некорректный ответ: {text[:200]}") from exc
                        try:
                            detail = json.loads(text).get("detail", text)
                        except ValueError:
                            detail = text
                        if method == "GET" and resp.status in RETRYABLE_GATEWAY_STATUS and attempt < attempts - 1:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
                        raise ControllerError(format_worker_http_error(resp.status, str(detail), self._base))
        except (TimeoutError, aiohttp.ClientError) as exc:
            hint = ""
            if isinstance(exc, TimeoutError) and method != "GET":
                hint = " Запрос мог всё же выполниться — проверьте /status."
            raise ControllerError(f"воркер недоступен ({url}): {exc.__class__.__name__}.{hint}") from exc
        # недостижимо: цикл всегда return или raise; строка — для mypy
        raise ControllerError(f"воркер недоступен ({url}): неизвестная ошибка")

    async def status(self) -> dict[str, Any]:
        return await self._request("GET", "/status")

    async def start(self, name: str | None = None) -> dict[str, Any]:
        return await self._request("POST", "/start", {"name": name})

    async def stop(self, name: str | None = None) -> dict[str, Any]:
        return await self._request("POST", "/stop", {"name": name})

    async def toggle(self, name: str) -> dict[str, Any]:
        return await self._request("POST", "/toggle", {"name": name})

    async def add_target(self, name: str, url: str) -> dict[str, Any]:
        return await self._request("POST", "/targets", {"name": name, "url": url})

    async def remove_target(self, name: str) -> dict[str, Any]:
        return await self._request("DELETE", f"/targets/{name}")

    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        return await self._request("POST", f"/targets/{name}/preset", {"preset": preset})

    async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        return await self._request("POST", f"/targets/{name}/source", {"url": url})

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        return await self._request("POST", f"/platforms/{platform}/source", {"url": url})

    async def set_source(self, url: str) -> dict[str, Any]:
        return await self._request("PUT", "/source", {"url": url})

    async def target_log(self, name: str, lines: int = 20) -> str:
        lines = max(1, min(lines, 50))
        data = await self._request("GET", f"/targets/{name}/log?lines={lines}")
        return str(data.get("text", ""))

    async def reload_from_disk(self) -> dict[str, Any]:
        return await self._request("POST", "/reload")

    async def station_health(self) -> dict[str, Any]:
        return await self._request("GET", "/stations/health")

    async def events(self, count: int = 20) -> list[dict[str, Any]]:
        count = max(1, min(count, 200))
        data = await self._request("GET", f"/events?count={count}")
        items = data.get("events", [])
        return [row for row in items if isinstance(row, dict)] if isinstance(items, list) else []

    async def probe_stations(self) -> dict[str, Any]:
        total = float(self._timeout.total or 10)
        probe_timeout = aiohttp.ClientTimeout(total=max(300.0, total))
        return await self._request("POST", "/stations/probe", {}, timeout=probe_timeout)

    async def favorites(self) -> list[str]:
        data = await self._request("GET", "/favorites")
        fav = data.get("favorites", [])
        return [str(x) for x in fav] if isinstance(fav, list) else []

    async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        return await self._request("POST", "/favorites/toggle", {"id": station_id})

    async def get_settings(self) -> dict[str, Any]:
        data = await self._request("GET", "/settings")
        st = data.get("settings", {})
        return st if isinstance(st, dict) else {}

    async def update_settings(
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
        return await self._request("PUT", "/settings", body)

    async def playlists(self) -> list[dict[str, Any]]:
        data = await self._request("GET", "/playlists")
        items = data.get("playlists", [])
        return [row for row in items if isinstance(row, dict)] if isinstance(items, list) else []

    async def playlist_cover(self, playlist_id: str) -> bytes:
        """GET /playlists/<id>/cover — байты картинки, а не JSON."""
        url = self._base + f"/playlists/{playlist_id}/cover"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=self._headers, timeout=self._timeout) as resp:
                    data = await resp.read()
                    if resp.status == 200:
                        return data
                    raise ControllerError(
                        format_worker_http_error(resp.status, data[:200].decode("utf-8", "replace"), self._base)
                    )
        except (TimeoutError, aiohttp.ClientError) as exc:
            raise ControllerError(f"воркер недоступен ({url}): {exc.__class__.__name__}") from exc

    async def metrics_text(self) -> str:
        """GET /metrics — текст Prometheus, а не JSON, поэтому отдельный запрос."""
        url = self._base + "/metrics"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=self._headers, timeout=self._timeout) as resp:
                    text = await resp.text()
                    if resp.status == 200:
                        return text
                    raise ControllerError(format_worker_http_error(resp.status, text[:200], self._base))
        except (TimeoutError, aiohttp.ClientError) as exc:
            raise ControllerError(f"воркер недоступен ({url}): {exc.__class__.__name__}") from exc


class OfflineController(Controller):
    """CONTROL_URL не задан: бот отвечает, но управлять нечем."""

    MESSAGE = OFFLINE_MESSAGE

    async def status(self) -> dict[str, Any]:
        return {
            "source": "воркер не подключён",
            "video_mode": "none",
            "worker_uptime": 0,
            "targets": [],
        }

    async def start(self, name: str | None = None) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def stop(self, name: str | None = None) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def toggle(self, name: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def add_target(self, name: str, url: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def remove_target(self, name: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def set_source(self, url: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def target_log(self, name: str, lines: int = 20) -> str:
        raise ControllerError(self.MESSAGE)

    async def reload_from_disk(self) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def station_health(self) -> dict[str, Any]:
        return {"ok": True, "health": {}}

    async def events(self, count: int = 20) -> list[dict[str, Any]]:
        return []

    async def probe_stations(self) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def favorites(self) -> list[str]:
        return []

    async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def get_settings(self) -> dict[str, Any]:
        return {}

    async def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        raise ControllerError(self.MESSAGE)

    async def playlists(self) -> list[dict[str, Any]]:
        return []

    async def metrics_text(self) -> str:
        raise ControllerError(self.MESSAGE)


def make_controller(cfg) -> Controller:
    """Для webhook-режима (Vercel/Netlify): удалённое управление воркером."""
    cfg.validate()
    if not cfg.control_url:
        log.warning("CONTROL_URL не задан — бот работает без воркера (OfflineController)")
        return OfflineController()
    return RemoteController(cfg.control_url, cfg.control_token, timeout=cfg.control_timeout)
