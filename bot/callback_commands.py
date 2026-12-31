"""Обработка callback_data инлайн-кнопок (синхронно, для Netlify)."""

from __future__ import annotations

from .audio_settings import format_audio_settings, format_audio_settings_after
from .catalog_health import sync_station_health
from .control_sync import ControlSyncError, SyncRemoteController
from .events_format import format_events
from .favorites_kb import favorites_empty_keyboard, favorites_keyboard
from .keyboards import (
    audio_settings_keyboard,
    main_keyboard,
    platform_source_keyboard,
    playlists_keyboard,
    split_streams_keyboard,
    stations_keyboard,
    target_settings_keyboard,
    target_source_keyboard,
    targets_keyboard,
)
from .metrics_format import format_metrics_summary
from .reply import BotReply
from .station_health import station_visible_in_catalog
from .station_select import format_source_picked, stations_picker_text
from .stations import STATION_BY_ID
from .status_format import format_status
from .target_settings import (
    format_platform_settings,
    format_platform_source_applied,
    format_preset_applied,
    format_split_streams,
    format_target_settings,
    format_target_source_applied,
)
from .text_commands import access_keyboard, access_text, require_controller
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


def handle_callback(data: str, ctrl: SyncRemoteController | None, user_id: int | None = None) -> BotReply:
    data = (data or "").strip()
    if data == "stat":
        return BotReply(_status_text(ctrl), main_keyboard())
    if data == "acc":
        # user_id нужен, чтобы показать токен управления только администраторам
        return BotReply(access_text(user_id), access_keyboard())
    if data == "sum":
        return BotReply(format_metrics_summary(_status_dict(ctrl)), main_keyboard())
    if data == "ev":
        c = require_controller(ctrl)
        return BotReply(format_events(c.events(20)), main_keyboard())
    if data == "rld":
        c = require_controller(ctrl)
        return BotReply(
            "🔄 Конфигурация перечитана с диска.\n\n" + format_status(c.reload_from_disk()),
            main_keyboard(),
        )
    if data == "tg":
        st = _status_dict(ctrl)
        return BotReply(format_status(st), targets_keyboard(st))
    if data == "tst":
        st = _status_dict(ctrl)
        targets = st.get("targets", [])
        if not targets:
            raise ControlSyncError("Целей нет — добавьте /add имя rtmps://…")
        return BotReply("⚙️ <b>Настройки целей</b>\nВыберите цель:", target_settings_keyboard(targets))
    if data.startswith("ts:"):
        name = data[3:]
        check_name(name)
        st = _status_dict(ctrl)
        t = _find_target(st, name)
        if t is None:
            raise ControlSyncError(f"Цель «{name}» не найдена")
        return BotReply(format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t))
    if data.startswith("tpm:"):
        # меню пресетов (кнопка «Качество видео»); tp:<имя>:<id> занято
        # применением, где пустой id легитимен — пресет «Как в .env»
        name = data[4:].rstrip(":")
        if not name:
            raise ControlSyncError("Некорректные данные кнопки пресета")
        check_name(name)
        st = _status_dict(ctrl)
        t = _find_target(st, name)
        if t is None:
            raise ControlSyncError(f"Цель «{name}» не найдена")
        current = str(t.get("preset", "")) or "как в .env"
        return BotReply(
            f"🎚 <b>Качество видео цели {name}</b>\nТекущий: {current}\n\nВыберите пресет:",
            _preset_menu_keyboard(name, str(t.get("preset", ""))),
        )
    if data == "tp:":
        raise ControlSyncError("Некорректные данные кнопки пресета")
    if data.startswith("tp:"):
        parts = data.split(":", 2)
        if len(parts) != 3:
            raise ControlSyncError("Некорректные данные кнопки пресета")
        name, preset_id = parts[1], parts[2]
        check_name(name)
        c = require_controller(ctrl)
        st = c.set_target_preset(name, preset_id)
        t = _find_target(st, name)
        if t is not None:
            return BotReply(format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t))
        return BotReply(format_preset_applied(name, preset_id, st), main_keyboard())
    if data.startswith("tsrc:"):
        parts = data.split(":")
        if len(parts) != 3:
            raise ControlSyncError("Некорректные данные кнопки станции")
        name, page_raw = parts[1], parts[2]
        check_name(name)
        try:
            page = int(page_raw)
        except ValueError as e:
            raise ControlSyncError("Некорректная страница списка станций") from e
        st = _status_dict(ctrl)
        t = _find_target(st, name)
        if t is None:
            raise ControlSyncError(f"Цель «{name}» не найдена")
        health = sync_station_health(ctrl)
        return BotReply(
            f"📻 <b>Своя станция цели {name}</b>\nНажмите станцию — эфир цели переключится на неё.",
            target_source_keyboard(
                name,
                page=page,
                current_source=str(st.get("source", "")),
                target_source=str(t.get("source", "")),
                health=health or None,
            ),
        )
    if data.startswith("trp:"):
        name = data[4:]
        check_name(name)
        c = require_controller(ctrl)
        st = c.set_target_source(name, "")
        t = _find_target(st, name)
        if t is not None:
            return BotReply(format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t))
        return BotReply(format_status(st), main_keyboard())
    if data.startswith("tr:"):
        parts = data.split(":", 2)
        if len(parts) != 3:
            raise ControlSyncError("Некорректные данные кнопки станции")
        name, station_id = parts[1], parts[2]
        check_name(name)
        if station_id not in STATION_BY_ID:
            raise ControlSyncError(f"Неизвестная станция: {station_id}")
        picked = STATION_BY_ID[station_id]
        if not picked.catalog:
            raise ControlSyncError("Эта станция временно убрана из каталога — выберите другую.")
        c = require_controller(ctrl)
        st = c.set_target_source(name, station_id)
        t = _find_target(st, name)
        if t is not None:
            return BotReply(format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t))
        return BotReply(format_target_source_applied(name, station_id, st), main_keyboard())
    if data == "pl":
        st = _status_dict(ctrl)
        return BotReply(
            format_split_streams(st.get("targets", []), str(st.get("source", ""))),
            split_streams_keyboard(st.get("targets", []), str(st.get("source", ""))),
        )
    if data.startswith("pls:") or data.startswith("pl:"):
        if data.startswith("pls:"):
            parts = data.split(":", 2)
            if len(parts) != 3:
                raise ControlSyncError("Некорректные данные кнопки станции")
            platform, page_raw = parts[1], parts[2]
            try:
                page = int(page_raw)
            except ValueError as e:
                raise ControlSyncError("Некорректная страница списка станций") from e
        else:
            platform, page = data[3:], 0
            if not platform:
                raise ControlSyncError("Некорректные данные кнопки платформы")
        st = _status_dict(ctrl)
        targets = st.get("targets", [])
        own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
        health = sync_station_health(ctrl)
        return BotReply(
            format_platform_settings(platform, targets, str(st.get("source", ""))),
            platform_source_keyboard(
                platform,
                page=page,
                common_source=str(st.get("source", "")),
                target_source=own,
                health=health or None,
            ),
        )
    if data.startswith("prp:"):
        platform = data[4:]
        c = require_controller(ctrl)
        st = c.set_platform_source(platform, "")
        targets = st.get("targets", [])
        own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
        return BotReply(
            format_platform_source_applied(platform, "", st),
            platform_source_keyboard(
                platform,
                common_source=str(st.get("source", "")),
                target_source=own,
            ),
        )
    if data.startswith("pr:"):
        parts = data.split(":", 2)
        if len(parts) != 3:
            raise ControlSyncError("Некорректные данные кнопки станции")
        platform, station_id = parts[1], parts[2]
        if station_id not in STATION_BY_ID:
            raise ControlSyncError(f"Неизвестная станция: {station_id}")
        picked = STATION_BY_ID[station_id]
        if not picked.catalog:
            raise ControlSyncError("Эта станция временно убрана из каталога — выберите другую.")
        c = require_controller(ctrl)
        st = c.set_platform_source(platform, station_id)
        targets = st.get("targets", [])
        own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
        return BotReply(
            format_platform_source_applied(platform, station_id, st),
            platform_source_keyboard(
                platform,
                common_source=str(st.get("source", "")),
                target_source=own,
            ),
        )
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
    if data == "p:l":
        # плейлисты: sync-контроллер умеет GET /playlists (playlists())
        pls: list[dict] = []
        if ctrl is not None:
            try:
                pls = ctrl.playlists()
            except ControlSyncError:
                pls = []
        st = _status_dict(ctrl)
        if pls:
            text = "🎵 <b>Музыкальные плейлисты</b>\nНажмите плейлист — эфир переключится на него (треки по кругу)."
        else:
            text = (
                "🎵 <b>Плейлистов пока нет</b>\n\n"
                "Положите mp3 и playlist.json в папку data/playlists/&lt;id&gt;/ на сервере — "
                "плейлист появится здесь."
            )
        return BotReply(text, playlists_keyboard(pls, str(st.get("source", ""))))
    if data.startswith("p:s:"):
        pid = data[4:]
        if ctrl is None:
            raise ControlSyncError("Воркер недоступен")
        pls = ctrl.playlists()
        picked_playlist: dict | None = next((p for p in pls if p.get("id") == pid), None)
        if not picked_playlist:
            raise ControlSyncError(f"Плейлист «{pid}» не найден")
        c = require_controller(ctrl)
        status = c.set_source(f"playlist:{pid}")
        title = picked_playlist.get("title") or pid
        count = len(picked_playlist.get("tracks", []))
        return BotReply(
            f"🎵 <b>Плейлист «{title}» в эфире</b> · {count} тр.\n\n{format_status(status)}",
            playlists_keyboard(pls, str(status.get("source", ""))),
        )
    if data == "cfg:":
        # качество эфира: runtime-настройки звука воркера
        settings: dict = {}
        if ctrl is not None:
            try:
                settings = ctrl.get_settings()
            except ControlSyncError:
                settings = {}
        return BotReply(format_audio_settings(settings), audio_settings_keyboard(settings))
    if data == "cfg:ln" or data.startswith("cfg:b:") or data == "cfg:apply":
        if ctrl is None:
            raise ControlSyncError("Воркер недоступен")
        c = require_controller(ctrl)
        if data == "cfg:ln":
            turn_on = not bool(c.get_settings().get("audio_loudnorm", True))
            status = c.update_settings(audio_loudnorm=turn_on)
        elif data == "cfg:apply":
            c.update_settings(apply_to_streams=True)
            return BotReply("🔄 Эфиры перезапускаются с новыми настройками…", audio_settings_keyboard(c.get_settings()))
        else:
            bitrate = f"{data[6:]}k"
            status = c.update_settings(audio_aac_bitrate=bitrate)
        settings_now = c.get_settings()
        return BotReply(
            format_audio_settings_after(settings_now, status, restarted=False),
            audio_settings_keyboard(settings_now),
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


def _find_target(st: dict, name: str) -> dict | None:
    for t in st.get("targets", []):
        if t.get("name") == name:
            return t
    return None


def _preset_menu_keyboard(name: str, preset_id: str) -> dict:
    """Кнопки меню пресетов (dict-версия для sync-пути): tp:<имя>:<id>."""
    from streamer.presets import PRESET_ORDER, VIDEO_PRESETS

    from .keyboards import _btn

    rows: list[list[dict[str, str]]] = []
    for pid in PRESET_ORDER:
        p = VIDEO_PRESETS[pid]
        mark = "✓ " if pid == (preset_id or "") else ""
        rows.append([_btn(f"{p.emoji} {mark}{p.title}", f"tp:{name}:{pid}")])
    rows.append([_btn("⬅️ К цели", f"ts:{name}"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}


def _target_settings_menu(name: str, t: dict) -> dict:
    """Кнопки экрана цели (dict-версия для sync-пути)."""
    from .keyboards import _btn

    rows = [[_btn("🎚 Качество видео", f"tpm:{name}")]]
    if t.get("source"):
        rows.append([_btn("📻 Своя станция (список)", f"tsrc:{name}:0")])
        rows.append([_btn("↩️ Общий источник воркера", f"trp:{name}")])
    else:
        rows.append([_btn("📻 Своя станция", f"tsrc:{name}:0")])
    rows.append([_btn("⬅️ Все цели", "tst"), _btn("🏠 Меню", "stat")])
    return {"inline_keyboard": rows}
