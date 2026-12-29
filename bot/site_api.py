"""HTTP API для статического сайта (public/): метрики, статус, каталог станций.

Сайт живёт отдельно от воркера (Vercel/Netlify отдают статику, воркер — на своей
машине), поэтому браузер не ходит в control API напрямую: токен и адрес воркера
не должны попадать в публичный JS. Здесь прокси с проверкой токена.

Доступ закрывается полностью, если CONTROL_TOKEN не задан: иначе любой прохожий
смог бы переключать эфиры.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .controller import Controller, ControllerError
from .stations import Station, effective_catalog_stations

log = logging.getLogger(__name__)

TOKEN_HEADER = "X-Control-Token"
NO_WORKER = "воркер не подключён: CONTROL_URL не задан"


class StationBody(BaseModel):
    """Переключение станции в эфир конкретной цели."""

    target: str = Field(min_length=1, max_length=64)
    station_id: str = Field(min_length=1, max_length=64)


class FavoriteBody(BaseModel):
    station_id: str = Field(min_length=1, max_length=64)


def _station_json(st: Station, favorites: set[str]) -> dict[str, Any]:
    """Паспорт станции для сайта: без url — адреса потоков не публикуем."""
    return {
        "id": st.id,
        "title": st.title,
        "genre": st.genre,
        "nativeAac": st.native_aac,
        "favorite": st.id in favorites,
    }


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

    @router.get("/status")
    async def status(request: Request) -> dict:
        token_ok(request)
        worker_ready()
        try:
            return await controller.status()
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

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
        try:
            favorites = await controller.toggle_favorite(body.station_id)
        except ControllerError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        # Контроллеры возвращают ответ воркера {"ok", "id", "added", "favorites": [...]};
        # сайт ждёт плоский список id (см. app.js: Array.isArray(data.favorites)).
        raw = favorites.get("favorites") if isinstance(favorites, dict) else favorites
        ids = [str(x) for x in raw] if isinstance(raw, list) else []
        return {"ok": True, "favorites": ids}

    app.include_router(router)
