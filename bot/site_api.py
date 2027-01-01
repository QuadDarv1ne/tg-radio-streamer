"""HTTP API для статического сайта (public/): метрики, статус, каталог станций.

Сайт живёт отдельно от воркера (Vercel/Netlify отдают статику, воркер — на своей
машине), поэтому браузер не ходит в control API напрямую: токен и адрес воркера
не должны попадать в публичный JS. Здесь прокси с проверкой токена.

Доступ закрывается полностью, если CONTROL_TOKEN не задан: иначе любой прохожий
смог бы переключать эфиры.
"""

from __future__ import annotations

import logging
import re
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

from .controller import Controller, ControllerError
from .stations import Station, effective_catalog_stations, station_for_source

log = logging.getLogger(__name__)

TOKEN_HEADER = "X-Control-Token"
NO_WORKER = "воркер не подключён: CONTROL_URL не задан"

# id плейлиста — имя папки на воркере: путь ломать нельзя (path traversal).
# Только строчные буквы — как в streamer.playlists.PLAYLIST_RE: иначе сайт
# принимал бы "Piano", а воркер такой playlist:<id> не распознал бы и вернул
# путаную ошибку «Источник должен быть http(s)://…».
PLAYLIST_ID_RE = re.compile(r"^[a-z0-9_\-]{1,64}$")


class StationBody(BaseModel):
    """Переключение станции в эфир конкретной цели."""

    target: str = Field(min_length=1, max_length=64)
    station_id: str = Field(min_length=1, max_length=64)


class FavoriteBody(BaseModel):
    station_id: str = Field(min_length=1, max_length=64)


class PlaylistBody(BaseModel):
    """Включить плейлист как общий источник воркера."""

    playlist_id: str = Field(min_length=1, max_length=64)


class SettingsPatchBody(BaseModel):
    """Патч runtime-настроек звука; None = поле не менять."""

    audio_aac_bitrate: str | None = None
    audio_loudnorm: bool | None = None
    apply_to_streams: bool = False


def _station_json(st: Station, favorites: set[str]) -> dict[str, Any]:
    """Паспорт станции для сайта: без url — адреса потоков не публикуем."""
    return {
        "id": st.id,
        "title": st.title,
        "genre": st.genre,
        "nativeAac": st.native_aac,
        "favorite": st.id in favorites,
    }


def _now_playing(status: dict[str, Any]) -> dict[str, Any]:
    """Человекочитаемое «что играет» для сайта: источник уже сопоставлен с каталогом."""
    source = str(status.get("source", ""))
    kind = str(status.get("source_kind", "")) or ("playlist" if source.startswith("playlist:") else "radio")
    if kind == "playlist":
        title = str(status.get("playlist_title") or source.removeprefix("playlist:"))
    else:
        st = station_for_source(source)
        title = st.title if st else source
    return {"kind": kind, "title": title, "source_masked": source[:80]}


def add_site_routes(app, cfg, controller: Controller) -> None:
    """Подключает маршруты /api/* к FastAPI-приложению webhook-бота."""

    router = APIRouter(prefix="/api")

    def token_ok(request: Request) -> None:
        expected = (cfg.control_token or "").strip()
        if not expected:
            raise HTTPException(status_code=503, detail="доступ к API сайта не настроен: CONTROL_TOKEN пуст")
        supplied = (request.headers.get(TOKEN_HEADER) or "").strip()
        if not supplied or not secrets.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="нужен токен управления (X-Control-Token)")

    def worker_ready() -> None:
        if not (cfg.control_url or "").strip():
            raise HTTPException(status_code=503, detail=NO_WORKER)

    async def _controller_call(coro_factory) -> dict:
        try:
            return await coro_factory()
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @router.get("/status")
    async def status(request: Request) -> dict:
        token_ok(request)
        worker_ready()
        st = await _controller_call(controller.status)
        st["now_playing"] = _now_playing(st)
        return st

    @router.get("/metrics")
    async def metrics(request: Request) -> PlainTextResponse:
        token_ok(request)
        worker_ready()
        try:
            body = await controller.metrics_text()
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return PlainTextResponse(body, media_type="text/plain; version=0.0.4; charset=utf-8")

    @router.get("/events")
    async def events(request: Request, count: int = 20) -> dict:
        token_ok(request)
        worker_ready()
        count = max(1, min(count, 200))
        try:
            rows = await controller.events(count)
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"ok": True, "events": rows}

    @router.get("/stations")
    async def stations(request: Request) -> dict:
        token_ok(request)
        try:
            favorites = set(await controller.favorites())
        except ControllerError:
            favorites = set()
        catalog = effective_catalog_stations()
        return {
            "ok": True,
            "favorites": sorted(favorites),
            "stations": [_station_json(st, favorites) for st in catalog],
        }

    @router.post("/station")
    async def set_station(request: Request, body: StationBody) -> dict:
        token_ok(request)
        worker_ready()
        station = next((s for s in effective_catalog_stations() if s.id == body.station_id), None)
        if station is None:
            raise HTTPException(status_code=404, detail=f"станция не найдена: {body.station_id}")
        try:
            result = await controller.set_target_source(body.target, station.url)
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"ok": True, "station": station.id, "target": body.target, "result": result}

    @router.post("/favorite")
    async def set_favorite(request: Request, body: FavoriteBody) -> dict:
        token_ok(request)
        worker_ready()
        try:
            favorites = await controller.toggle_favorite(body.station_id)
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        # Контроллеры возвращают ответ воркера {"ok", "id", "added", "favorites": [...]};
        # сайт ждёт плоский список id (см. app.js: Array.isArray(data.favorites)).
        raw = favorites.get("favorites") if isinstance(favorites, dict) else favorites
        ids = [str(x) for x in raw] if isinstance(raw, list) else []
        return {"ok": True, "favorites": ids}

    @router.get("/playlists")
    async def playlists(request: Request) -> dict:
        token_ok(request)
        worker_ready()
        pls = await _controller_call(controller.playlists)
        try:
            st = await _controller_call(controller.status)
        except HTTPException:
            st = {}
        current = str(st.get("source", ""))
        return {"ok": True, "playlists": pls, "current": current, "now_playing": _now_playing(st) if st else None}

    @router.post("/playlist")
    async def set_playlist(request: Request, body: PlaylistBody) -> dict:
        token_ok(request)
        worker_ready()
        if not PLAYLIST_ID_RE.match(body.playlist_id):
            raise HTTPException(status_code=400, detail="некорректный id плейлиста")
        try:
            result = await _controller_call(lambda: controller.set_source(f"playlist:{body.playlist_id}"))
        except HTTPException as exc:
            if exc.status_code == 502:
                raise HTTPException(status_code=404, detail=str(exc.detail)) from exc
            raise
        return {"ok": True, "playlist": body.playlist_id, "result": result}

    @router.get("/playlist/cover")
    async def playlist_cover(request: Request, playlist_id: str = Query(min_length=1, max_length=64)) -> Response:
        token_ok(request)
        worker_ready()
        if not PLAYLIST_ID_RE.match(playlist_id):
            raise HTTPException(status_code=400, detail="некорректный id плейлиста")
        try:
            data = await controller.playlist_cover(playlist_id)
        except ControllerError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        # media-type определяем по магии байт: прокси не знает расширение файла
        media = "application/octet-stream"
        if data[:3] == b"\xff\xd8\xff":
            media = "image/jpeg"
        elif data[:8] == b"\x89PNG\r\n\x1a\n":
            media = "image/png"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            media = "image/webp"
        return Response(content=data, media_type=media, headers={"Cache-Control": "public, max-age=3600"})

    @router.get("/settings")
    async def settings_get(request: Request) -> dict:
        token_ok(request)
        worker_ready()
        settings = await _controller_call(controller.get_settings)
        return {"ok": True, "settings": settings}

    @router.put("/settings")
    async def settings_put(request: Request, body: SettingsPatchBody) -> dict:
        token_ok(request)
        worker_ready()
        result = await _controller_call(
            lambda: controller.update_settings(
                audio_aac_bitrate=body.audio_aac_bitrate,
                audio_loudnorm=body.audio_loudnorm,
                apply_to_streams=body.apply_to_streams,
            )
        )
        return {"ok": True, "result": result}

    app.include_router(router)
