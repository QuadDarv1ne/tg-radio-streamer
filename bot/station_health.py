"""Состояние проверки потоков (smoke-test) для каталога станций в боте."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Any

from .stations import STATION_BY_ID, STATIONS, Station
from .stations import catalog_stations as _base_catalog

# Сколько станций проверять одновременно (вся пачка при 12 с таймауте
# заняла бы 30 × 36 с в очереди — параллельно укладывается в ~1 минуту).
PROBE_CONCURRENCY = 8


def health_path(data_dir: str = "data") -> str:
    return os.path.join(data_dir, "station_health.json")


def _now_iso() -> str:
    # timezone.utc вместо datetime.UTC: Netlify-функции работают на python3.8
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()  # noqa: UP017


def load_health(data_dir: str = "data") -> dict[str, dict[str, Any]]:
    path = health_path(data_dir)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def save_health(data: dict[str, dict[str, Any]], data_dir: str = "data") -> str:
    path = health_path(data_dir)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path


def _probe_inconclusive(detail: str) -> bool:
    """urllib часто падает на hostingradio по TLS, тогда как ffmpeg стримит нормально."""
    low = (detail or "").lower()
    return any(x in low for x in ("ssl", "wrong_version", "timed out", "handshake", "certificate", "eof occurred"))


def station_visible_in_catalog(station_id: str, health: dict[str, dict[str, Any]]) -> bool:
    """Станция в каталоге, если не помечена последней проверкой как down."""
    row = health.get(station_id)
    if not row:
        return True
    if bool(row.get("ok", True)):
        return True
    if _probe_inconclusive(str(row.get("detail", ""))):
        return True
    return False


def effective_catalog_stations(*, data_dir: str = "data") -> tuple[Station, ...]:
    health = load_health(data_dir)
    return tuple(s for s in _base_catalog() if station_visible_in_catalog(s.id, health))


def ids_to_probe(*, data_dir: str = "data") -> tuple[str, ...]:
    """Все id с catalog=True + ранее упавшие (чтобы вернуть в список после восстановления)."""
    base = {s.id for s in STATIONS if s.catalog}
    health = load_health(data_dir)
    retry = {sid for sid, row in health.items() if not row.get("ok")}
    return tuple(sorted(base | retry))


def run_station_probe(*, data_dir: str = "data", timeout: float = 12.0) -> tuple[list[dict], int]:
    """Smoke-test потоков каталога; пишет station_health.json. Возвращает (строки, число fail).

    Станции проверяются параллельно (PROBE_CONCURRENCY) — sequential-обход
    каталога из ~30 станций с таймаутом 12 с растягивался на минуты.
    """
    from .source_verify import probe_radio_url

    async def _collect() -> tuple[list[dict], int]:
        health = load_health(data_dir)
        sids = ids_to_probe(data_dir=data_dir)
        sem = asyncio.Semaphore(PROBE_CONCURRENCY)
        rows: list[dict] = []
        failures = 0

        async def _probe_one(sid: str) -> dict:
            st = STATION_BY_ID.get(sid)
            if st is None:
                return {"id": sid, "title": "", "ok": True, "inconclusive": False, "detail": "нет в каталоге"}
            async with sem:
                ok, detail = await asyncio.to_thread(probe_radio_url, st.url, timeout=timeout)
            inconclusive = not ok and _probe_inconclusive(detail)
            health[sid] = {
                "ok": ok or inconclusive,
                "detail": detail if not inconclusive else f"inconclusive: {detail}",
                "checked_at": _now_iso(),
                "url": st.url,
            }
            if not ok and not inconclusive:
                nonlocal failures
                failures += 1
            return {
                "id": sid,
                "title": st.title,
                "ok": ok,
                "inconclusive": inconclusive,
                "detail": detail,
            }

        rows = list(await asyncio.gather(*(_probe_one(sid) for sid in sids)))
        save_health(health, data_dir)
        return rows, failures

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        # вызов из async-контекста (например, тестов) — отдельный поток с собственным loop
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(lambda: asyncio.run(_collect())).result()
    return asyncio.run(_collect())
