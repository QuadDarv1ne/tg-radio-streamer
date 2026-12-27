"""Обработка callback_data инлайн-кнопок (синхронно, для Netlify)."""
from __future__ import annotations

from .catalog_health import sync_station_health
from .control_sync import ControlSyncError, SyncRemoteController
from .favorites_kb import favorites_empty_keyboard, favorites_keyboard
from .keyboards import main_keyboard, stations_keyboard, targets_keyboard
from .metrics_format import format_metrics_summary
from .reply import BotReply
from .station_health import station_visible_in_catalog
from .station_select import format_source_picked, stations_picker_text
from .stations import STATION_BY_ID
from .status_format import format_status
from .text_commands import require_controller
from .validation import check_name


def _favorites_set(ctrl: SyncRemoteController | None) -> set[str]:
    if ctrl is None:
        return set()
    try:
        return set(ctrl.favorites())
    except ControlSyncError:
        return set()


def _stations_reply(ctrl: SyncRemoteController | None, page: int = 0) -> BotReply:
    st = _status_dict(ctrl)
    health = sync_station_health(ctrl)
    favs = _favorites_set(ctrl)
    return BotReply(
        stations_picker_text(st.get("source", ""), page),
        stations_keyboard(page=page, current_source=st.get("source", ""), health=health or None, favorites=favs),
    )


def handle_callback(data: str, ctrl: SyncRemoteController | None) -> BotReply:
    data = (data or "").strip()
    if data == "stat":
        return BotReply(_status_text(ctrl), main_keyboard())
    if data == "sum":
        return BotReply(format_metrics_summary(_status_dict(ctrl)), main_keyboard())
    if data == "rld":
        c = require_controller(ctrl)
        return BotReply(
            "🔄 Конфигурация перечитана с диска.\n\n" + format_status(c.reload_from_disk()),
            main_keyboard(),
        )
    if data == "tg":
        st = _status_dict(ctrl)
        return BotReply(format_status(st), targets_keyboard(st))
    if data == "rad":
        return _stations_reply(ctrl, 0)
    if data == "r:fv":
        favs = _favorites_set(ctrl)
        if not favs:
            return BotReply(
                "⭐ <b>Избранных пока нет</b>\n\n"
                "Откройте список станций и нажмите ☆ рядом с названием — "
                "она появится здесь и вверху общего списка.",
                favorites_empty_keyboard(),
            )
        ids = [sid for sid in favs if sid in STATION_BY_ID]
        return BotReply(
            "⭐ <b>Избранные станции</b>\nНажмите станцию — эфир переключится на неё.",
            favorites_keyboard(ids),
        )
    if data.startswith("r:f:"):
        station_id = data[4:]
        if station_id not in STATION_BY_ID:
            raise ControlSyncError(f"Неизвестная станция: {station_id}")
        c = require_controller(ctrl)
        c.toggle_favorite(station_id)
        return _stations_reply(ctrl, 0)
    if data.startswith("r:p:"):
        try:
            page = int(data[4:])
        except ValueError as e:
            raise ControlSyncError("Некорректная страница списка станций") from e
        return _stations_reply(ctrl, page)
    if data.startswith("r:s:"):
        station_id = data[4:]
        if station_id not in STATION_BY_ID:
            raise ControlSyncError(f"Неизвестная станция: {station_id}")
        c = require_controller(ctrl)
        picked = STATION_BY_ID[station_id]
        if not picked.catalog:
            raise ControlSyncError("Эта станция временно убрана из каталога — выберите другую.")
        health = sync_station_health(ctrl)
        if health and not station_visible_in_catalog(station_id, health):
            raise ControlSyncError("Поток станции сейчас недоступен (smoke-test). Выберите другую.")
        status = c.set_source(picked.url)
        favs = _favorites_set(ctrl)
        return BotReply(
            format_source_picked(station_id, status),
            stations_keyboard(current_source=picked.url, health=health or None, favorites=favs),
        )
    if data == "st:all":
        c = require_controller(ctrl)
        return BotReply(format_status(c.start()), main_keyboard())
    if data == "sp:all":
        c = require_controller(ctrl)
        return BotReply(format_status(c.stop()), main_keyboard())
    if data.startswith("st:"):
        name = data[3:]
        check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.start(name)), targets_keyboard(c.status()))
    if data.startswith("sp:"):
        name = data[3:]
        check_name(name)
        c = require_controller(ctrl)
        return BotReply(format_status(c.stop(name)), targets_keyboard(c.status()))

    raise ControlSyncError(f"Неизвестная кнопка: {data}")


def _status_dict(ctrl: SyncRemoteController | None) -> dict:
    if ctrl is None:
        return {
            "source": "воркер не подключён",
            "video_mode": "none",
            "worker_uptime": 0,
            "targets": [],
        }
    return ctrl.status()


def _status_text(ctrl: SyncRemoteController | None) -> str:
    return format_status(_status_dict(ctrl))