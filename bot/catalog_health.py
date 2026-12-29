"""Каталог станций: health с диска (локально) или с control API воркера (Vercel)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .control_sync import ControlSyncError, SyncRemoteController
from .station_health import effective_catalog_stations as _effective_with_dir
from .station_health import station_visible_in_catalog
from .stations import Station, catalog_stations

if TYPE_CHECKING:
    from .controller import Controller


def _health_from_api_payload(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    health = data.get("health") if isinstance(data, dict) else None
    return health if isinstance(health, dict) else {}


def sync_station_health(ctrl: SyncRemoteController | None) -> dict[str, dict[str, Any]]:
    if ctrl is None:
        return {}
    try:
        return _health_from_api_payload(ctrl.station_health())
    except ControlSyncError:
        return {}


async def fetch_station_health(controller: Controller) -> dict[str, dict[str, Any]]:
    data = await controller.station_health()
    return _health_from_api_payload(data)


def effective_catalog_stations_from_health(health: dict[str, dict[str, Any]]) -> tuple[Station, ...]:
    return tuple(s for s in catalog_stations() if station_visible_in_catalog(s.id, health))


async def effective_catalog_for_controller(controller: Controller) -> tuple[Station, ...]:
    try:
        health = await fetch_station_health(controller)
    except Exception:
        health = {}
    if health:
        return effective_catalog_stations_from_health(health)
    return _effective_with_dir()
