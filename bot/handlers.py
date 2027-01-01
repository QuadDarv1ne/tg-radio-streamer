"""Хендлеры бота: команды и инлайн-кнопки (aiogram 3)."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ErrorEvent,
    InaccessibleMessage,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)
from streamer.version import __version__

from .audio_settings import format_audio_settings, format_audio_settings_after
from .catalog_health import effective_catalog_for_controller, fetch_station_health
from .config import split_ids
from .controller import Controller, ControllerError
from .events_format import format_events
from .favorites_kb import favorites_empty_keyboard as favorites_empty_keyboard_dict
from .favorites_kb import favorites_keyboard as favorites_keyboard_dict
from .keyboards import audio_settings_keyboard as audio_settings_keyboard_dict
from .keyboards import main_keyboard as main_keyboard_dict
from .keyboards import platform_source_keyboard as platform_source_keyboard_dict
from .keyboards import playlists_keyboard as playlists_keyboard_dict
from .keyboards import split_streams_keyboard as split_streams_keyboard_dict
from .keyboards import stations_keyboard as stations_keyboard_dict
from .keyboards import target_preset_keyboard as target_preset_keyboard_dict
from .keyboards import target_settings_keyboard as target_settings_keyboard_dict
from .keyboards import target_source_keyboard as target_source_keyboard_dict
from .keyboards import targets_keyboard as targets_keyboard_dict
from .log_format import format_target_log
from .menu import COMMAND_MENU
from .metrics_format import format_metrics_summary
from .presets import PRESET_SOURCES
from .station_health import station_visible_in_catalog
from .station_select import format_set_source_reply, format_source_picked, source_url_for_arg, stations_picker_text
from .stations import STATION_BY_ID
from .status_format import format_status
from .target_settings import (
    format_platform_settings,
    format_platform_source_applied,
    format_split_streams,
    format_target_settings,
)
from .text_commands import HELP_TEXT
from .validation import check_name, check_rtmp

log = logging.getLogger(__name__)


def _admin_ids() -> set[int]:
    # split_ids молча пропускает мусорные части — иначе AdminFilter падал бы на каждом апдейте
    return split_ids(os.getenv("ADMIN_IDS", ""))


class AdminFilter(BaseFilter):
    """Если ADMIN_IDS задан — бот отвечает только администраторам; пусто — всем."""

    async def __call__(self, event: TelegramObject) -> bool:
        ids = _admin_ids()
        if not ids:
            return True
        user = getattr(event, "from_user", None)
        return bool(user and user.id in ids)


# ---------- клавиатуры ----------


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(main_keyboard_dict())


def targets_keyboard(st: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(targets_keyboard_dict(st))


def target_settings_keyboard(st: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(target_settings_keyboard_dict(st.get("targets", [])))


def target_preset_keyboard(name: str, preset_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(target_preset_keyboard_dict(name, preset_id))


def target_source_keyboard(
    name: str,
    *,
    page: int = 0,
    current_source: str = "",
    target_source: str = "",
    health: dict | None = None,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(
        target_source_keyboard_dict(
            name,
            page=page,
            current_source=current_source,
            target_source=target_source,
            health=health,
        )
    )


def stations_keyboard(
    st: dict, page: int = 0, *, health: dict | None = None, favorites: set[str] | None = None
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(
        stations_keyboard_dict(page=page, current_source=st.get("source", ""), health=health, favorites=favorites)
    )


def favorites_keyboard(ids: Iterable[str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(favorites_keyboard_dict(ids))


def favorites_empty_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(favorites_empty_keyboard_dict())


def playlists_keyboard(pls: list[dict], current_source: str = "") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(playlists_keyboard_dict(pls, current_source))


def audio_settings_keyboard(settings: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(audio_settings_keyboard_dict(settings))


def split_streams_keyboard(st: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(
        split_streams_keyboard_dict(st.get("targets", []), str(st.get("source", "")))
    )


def platform_source_keyboard(
    platform: str,
    *,
    page: int = 0,
    common_source: str = "",
    target_source: str = "",
    health: dict | None = None,
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(
        platform_source_keyboard_dict(
            platform,
            page=page,
            common_source=common_source,
            target_source=target_source,
            health=health,
        )
    )


async def _edit_or_answer(
    message: Message | InaccessibleMessage, text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    """Обновляет сообщение с кнопками; при ошибке Telegram шлёт новое.

    aiogram 3.34 типизирует CallbackQuery.message как Message | InaccessibleMessage:
    InaccessibleMessage — сообщение, удалённое из чата; редактировать/ответить
    на него нельзя, молча выходим (кнопка всё равно гасится cb.answer()).
    """
    if isinstance(message, InaccessibleMessage):
        return
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest:
        await message.answer(text, reply_markup=reply_markup)


# ---------- команды ----------


async def cmd_start(message: Message, controller: Controller) -> None:
    await message.answer(
        "Привет! Я радио-стример: гоню интернет-радио в Telegram-эфир, VK и любые "
        "RTMP-цели через FFmpeg 24/7.\n\n" + HELP_TEXT,
        reply_markup=main_keyboard(),
    )


async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT, reply_markup=main_keyboard())


async def cmd_status(message: Message, controller: Controller) -> None:
    st = await controller.status()
    await message.answer(format_status(st), reply_markup=main_keyboard())


async def cmd_play(message: Message, command: CommandObject, controller: Controller) -> None:
    name = (command.args or "").strip() or None
    if name:
        check_name(name)
    st = await controller.start(name)
    await message.answer(format_status(st), reply_markup=main_keyboard())


async def cmd_stop(message: Message, command: CommandObject, controller: Controller) -> None:
    name = (command.args or "").strip() or None
    if name:
        check_name(name)
    st = await controller.stop(name)
    await message.answer(format_status(st), reply_markup=main_keyboard())


async def cmd_targets(message: Message, controller: Controller) -> None:
    st = await controller.status()
    await message.answer(format_status(st), reply_markup=targets_keyboard(st))


async def cmd_add(message: Message, command: CommandObject, controller: Controller) -> None:
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer(
            "Формат: <code>/add имя rtmps://…</code>\n"
            "Пример: <code>/add tg-main rtmps://dc4-1.rtmp.t.me/s/1234567890:KEY</code>\n\n"
            "Если цель с таким именем уже стримится — ключ будет заменён, стрим перезапустится."
        )
        return
    name, url = parts
    check_name(name)
    try:
        check_rtmp(url)
    except ValueError as exc:
        await message.answer(str(exc))
        return
    st = await controller.add_target(name, url)
    await message.answer(f"✅ Цель <b>{name}</b> сохранена. Запуск: /play {name}\n\n" + format_status(st))


async def cmd_remove(message: Message, command: CommandObject, controller: Controller) -> None:
    name = (command.args or "").strip()
    if not name:
        await message.answer("Формат: <code>/remove имя</code>\nПример: <code>/remove tg-main</code>")
        return
    check_name(name)
    await controller.remove_target(name)
    await message.answer(f"🗑 Цель <b>{name}</b> удалена.")


async def cmd_summary(message: Message, controller: Controller) -> None:
    st = await controller.status()
    await message.answer(format_metrics_summary(st), reply_markup=main_keyboard())


async def cmd_events(message: Message, command: CommandObject, controller: Controller) -> None:
    arg = (command.args or "").strip()
    count = min(int(arg), 200) if arg.isdigit() else 20
    rows = await controller.events(count)
    await message.answer(format_events(rows), reply_markup=main_keyboard())


async def cmd_version(message: Message) -> None:
    await message.answer(f"📻 tg-radio-streamer <code>{__version__}</code>", reply_markup=main_keyboard())


async def cmd_reload(message: Message, controller: Controller) -> None:
    st = await controller.reload_from_disk()
    await message.answer(
        "🔄 Конфигурация перечитана с диска.\n\n" + format_status(st),
        reply_markup=main_keyboard(),
    )


async def cmd_probe_stations(message: Message, controller: Controller) -> None:
    await message.answer("🔍 Проверяю потоки каталога на воркере…")
    result = await controller.probe_stations()
    stations = result.get("stations") or []
    failures = int(result.get("failures", 0))
    ok_count = len(stations) - failures
    lines = [f"Каталог: {ok_count}/{len(stations)} потоков доступны."]
    for row in stations:
        if not row.get("ok"):
            lines.append(f"• <code>{row.get('id')}</code>: {row.get('detail', '')[:120]}")
    await message.answer("\n".join(lines), reply_markup=main_keyboard())


async def cmd_logs(message: Message, command: CommandObject, controller: Controller) -> None:
    parts = (command.args or "").split()
    if len(parts) < 1:
        try:
            st = await controller.status()
            names = [str(t.get("name")) for t in st.get("targets", []) if t.get("name")]
        except (ControllerError, ValueError):
            names = []
        example = names[0] if names else "tg-main"
        await message.answer(
            "Формат: <code>/logs имя_цели</code>\n"
            f"Пример: <code>/logs {example}</code>\n"
            f"Можно указать число строк: <code>/logs {example} 30</code> (максимум 50)."
        )
        return
    name = parts[0]
    check_name(name)
    lines = 20
    if len(parts) > 1 and parts[1].isdigit():
        lines = min(int(parts[1]), 50)
    text = await controller.target_log(name, lines)
    await message.answer(format_target_log(name, text))


async def cmd_radio(message: Message, controller: Controller) -> None:
    st = await controller.status()
    health = await fetch_station_health(controller)
    await message.answer(
        stations_picker_text(st.get("source", ""), 0),
        reply_markup=stations_keyboard(st, 0, health=health),
    )


async def cmd_source(message: Message, command: CommandObject, controller: Controller) -> None:
    arg = (command.args or "").strip()
    if not arg:
        stations = await effective_catalog_for_controller(controller)
        preset_lines = "\n".join(f"• <code>{s.id}</code> — {s.title}" for s in stations[:8])
        await message.answer(
            f"📻 Каталог из {len(PRESET_SOURCES)} пресетов. "
            "Удобнее: <code>/radio</code> или кнопка «Радиостанции».\n\n"
            f"Примеры:\n{preset_lines}\n…\n\n"
            "Прямой URL: <code>/source https://…</code>"
        )
        return
    url = source_url_for_arg(arg)
    st = await controller.set_source(url)
    await message.answer(format_set_source_reply(arg, url, st))


# ---------- инлайн-кнопки ----------


async def cb_status(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await _edit_or_answer(cb.message, format_status(st), main_keyboard())
    await cb.answer()


async def cb_access(cb: CallbackQuery) -> None:
    from .text_commands import access_keyboard, access_text

    user = getattr(cb, "from_user", None)
    user_id = getattr(user, "id", None)
    if cb.message:
        # токен управления показываем только администраторам из ADMIN_IDS
        await _edit_or_answer(
            cb.message,
            access_text(user_id),
            InlineKeyboardMarkup.model_validate(access_keyboard() or {"inline_keyboard": []}),
        )
    await cb.answer()


async def cb_summary(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await _edit_or_answer(cb.message, format_metrics_summary(st), main_keyboard())
    await cb.answer()


async def cb_events(cb: CallbackQuery, controller: Controller) -> None:
    rows = await controller.events(20)
    if cb.message:
        await _edit_or_answer(cb.message, format_events(rows), main_keyboard())
    await cb.answer()


async def cb_reload(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.reload_from_disk()
    if cb.message:
        await _edit_or_answer(
            cb.message,
            "🔄 Конфигурация перечитана с диска.\n\n" + format_status(st),
            main_keyboard(),
        )
    await cb.answer("Готово")


async def cb_targets(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await _edit_or_answer(cb.message, format_status(st), targets_keyboard(st))
    await cb.answer()


async def cb_start_stop_all(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.start() if cb.data == "st:all" else await controller.stop()
    if cb.message:
        await _edit_or_answer(cb.message, format_status(st), main_keyboard())
    await cb.answer("Готово")


async def cb_start_one(cb: CallbackQuery, controller: Controller) -> None:
    name = (cb.data or "")[3:]
    check_name(name)
    st = await controller.start(name)
    if cb.message:
        await _edit_or_answer(cb.message, format_status(st), targets_keyboard(st))
    await cb.answer(f"Запускаю {name}…")


async def cb_stop_one(cb: CallbackQuery, controller: Controller) -> None:
    name = (cb.data or "")[3:]
    check_name(name)
    st = await controller.stop(name)
    if cb.message:
        await _edit_or_answer(cb.message, format_status(st), targets_keyboard(st))
    await cb.answer(f"Останавливаю {name}…")


# ---------- настройки цели: пресет качества + свой источник ----------


def _find_target(st: dict, name: str) -> dict | None:
    for t in st.get("targets", []):
        if t.get("name") == name:
            return t
    return None


async def cb_target_settings_open(cb: CallbackQuery, controller: Controller) -> None:
    """⚙️ Настройки: список целей с их пресетами (tst)."""
    st = await controller.status()
    targets = st.get("targets", [])
    if not targets:
        await cb.answer("Целей нет — добавьте /add", show_alert=True)
        return
    if cb.message:
        await _edit_or_answer(cb.message, "⚙️ <b>Настройки целей</b>\nВыберите цель:", target_settings_keyboard(st))
    await cb.answer()


async def cb_target_settings(cb: CallbackQuery, controller: Controller) -> None:
    """Экран одной цели: пресет + источник (ts:<имя>)."""
    name = (cb.data or "")[3:]
    check_name(name)
    st = await controller.status()
    t = _find_target(st, name)
    if t is None:
        await cb.answer("Цель не найдена", show_alert=True)
        return
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_target_settings(t, str(st.get("source", ""))),
            _target_settings_menu(name, t),
        )
    await cb.answer()


def _target_settings_menu(name: str, t: dict) -> InlineKeyboardMarkup:
    """Кнопки экрана цели: пресет + источник + страница станции."""
    from aiogram.types import InlineKeyboardButton

    rows = [
        # tpm:<имя> — открыть меню пресетов (tp:<имя>:<id> занято применением,
        # где пустой id легитимен — пресет «Как в .env»)
        [InlineKeyboardButton(text="🎚 Качество видео", callback_data=f"tpm:{name}")],
    ]
    if t.get("source"):
        rows.append([InlineKeyboardButton(text="📻 Своя станция (страница 1)", callback_data=f"tsrc:{name}:0")])
        rows.append([InlineKeyboardButton(text="↩️ Общий источник воркера", callback_data=f"trp:{name}")])
    else:
        rows.append([InlineKeyboardButton(text="📻 Своя станция", callback_data=f"tsrc:{name}:0")])
    rows.append(
        [
            InlineKeyboardButton(text="⬅️ Все цели", callback_data="tst"),
            InlineKeyboardButton(text="🏠 Меню", callback_data="stat"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def cb_target_preset_menu(cb: CallbackQuery, controller: Controller) -> None:
    """Меню выбора пресета (tpm:<имя>)."""
    name = (cb.data or "tpm:")[4:].rstrip(":")
    check_name(name)
    st = await controller.status()
    t = _find_target(st, name)
    current = str(t.get("preset", "")) if t else ""
    if cb.message:
        await _edit_or_answer(
            cb.message,
            f"🎚 <b>Качество видео цели {name}</b>\nТекущий: {current or 'как в .env'}\n\nВыберите пресет:",
            target_preset_keyboard(name, current),
        )
    await cb.answer()


async def cb_target_preset_apply(cb: CallbackQuery, controller: Controller) -> None:
    """Применить пресет: tp:<имя>:<preset>."""
    parts = (cb.data or "").split(":", 2)
    if len(parts) != 3:
        await cb.answer("Некорректные данные кнопки", show_alert=True)
        return
    name, preset_id = parts[1], parts[2]
    check_name(name)
    try:
        st = await controller.set_target_preset(name, preset_id)
    except ControllerError as exc:
        await cb.answer(str(exc)[:200], show_alert=True)
        return
    t = _find_target(st, name)
    if cb.message:
        if t is not None:
            await _edit_or_answer(
                cb.message, format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t)
            )
        else:
            await _edit_or_answer(cb.message, format_status(st), main_keyboard())
    from streamer.presets import get_preset

    await cb.answer(f"{get_preset(preset_id).emoji} Пресет {get_preset(preset_id).title}")


async def cb_target_source_page(cb: CallbackQuery, controller: Controller) -> None:
    """Выбор станции для цели: tsrc:<имя>:<страница>."""
    parts = (cb.data or "").split(":")
    if len(parts) != 3:
        await cb.answer("Некорректные данные кнопки", show_alert=True)
        return
    name, page_raw = parts[1], parts[2]
    check_name(name)
    try:
        page = int(page_raw)
    except ValueError:
        page = 0
    st = await controller.status()
    t = _find_target(st, name)
    if t is None:
        await cb.answer("Цель не найдена", show_alert=True)
        return
    health = await fetch_station_health(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            f"📻 <b>Своя станция цели {name}</b>\nНажмите станцию — эфир цели переключится на неё.",
            target_source_keyboard(
                name,
                page=page,
                current_source=str(st.get("source", "")),
                target_source=str(t.get("source", "")),
                health=health,
            ),
        )
    await cb.answer()


async def cb_target_source_apply(cb: CallbackQuery, controller: Controller) -> None:
    """Применить станцию цели: tr:<имя>:<station_id>."""
    parts = (cb.data or "").split(":", 2)
    if len(parts) != 3:
        await cb.answer("Некорректные данные кнопки", show_alert=True)
        return
    name, station_id = parts[1], parts[2]
    check_name(name)
    if station_id not in STATION_BY_ID:
        await cb.answer("Неизвестная станция", show_alert=True)
        return
    picked = STATION_BY_ID[station_id]
    if not picked.catalog:
        await cb.answer("Станция временно недоступна в каталоге", show_alert=True)
        return
    try:
        st = await controller.set_target_source(name, station_id)
    except ControllerError as exc:
        await cb.answer(str(exc)[:200], show_alert=True)
        return
    t = _find_target(st, name)
    if cb.message:
        if t is not None:
            await _edit_or_answer(
                cb.message, format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t)
            )
        else:
            await _edit_or_answer(cb.message, format_status(st), main_keyboard())
    await cb.answer(f"📻 {picked.title[:40]}")


async def cb_target_source_reset(cb: CallbackQuery, controller: Controller) -> None:
    """Вернуть цели общий источник воркера: trp:<имя>."""
    name = (cb.data or "")[4:]
    check_name(name)
    try:
        st = await controller.set_target_source(name, "")
    except ControllerError as exc:
        await cb.answer(str(exc)[:200], show_alert=True)
        return
    t = _find_target(st, name)
    if cb.message:
        if t is not None:
            await _edit_or_answer(
                cb.message, format_target_settings(t, str(st.get("source", ""))), _target_settings_menu(name, t)
            )
        else:
            await _edit_or_answer(cb.message, format_status(st), main_keyboard())
    await cb.answer("↩️ Общий источник")


# ---------- раздельные эфиры по платформам (Telegram / VK Play и др.) ----------


async def cb_split_streams_open(cb: CallbackQuery, controller: Controller) -> None:
    """Экран «Раздельные эфиры»: pl."""
    st = await controller.status()
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_split_streams(st.get("targets", []), str(st.get("source", ""))),
            split_streams_keyboard(st),
        )
    await cb.answer()


async def cb_platform_open(cb: CallbackQuery, controller: Controller) -> None:
    """Экран платформы со списком станций: pl:<платформа> / pls:<платформа>:<стр>."""
    data = cb.data or ""
    parts = data.split(":")
    if data == "pl:" or (data.startswith("pl:") and len(parts) == 2 and not parts[1]):
        return await cb_split_streams_open(cb, controller)
    if data.startswith("pls:"):
        parts = data.split(":", 2)
        if len(parts) != 3:
            await cb.answer("Некорректные данные кнопки", show_alert=True)
            return
        platform, page_raw = parts[1], parts[2]
        try:
            page = int(page_raw)
        except ValueError:
            await cb.answer("Некорректная страница", show_alert=True)
            return
    else:
        platform, page = data[3:], 0
    st = await controller.status()
    targets = st.get("targets", [])
    own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
    health = await fetch_station_health(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_platform_settings(platform, targets, str(st.get("source", ""))),
            platform_source_keyboard(
                platform,
                page=page,
                common_source=str(st.get("source", "")),
                target_source=own,
                health=health,
            ),
        )
    await cb.answer()


async def cb_platform_source_apply(cb: CallbackQuery, controller: Controller) -> None:
    """Применить станцию платформе: pr:<платформа>:<id>."""
    parts = (cb.data or "").split(":", 2)
    if len(parts) != 3:
        await cb.answer("Некорректные данные кнопки", show_alert=True)
        return
    platform, station_id = parts[1], parts[2]
    if station_id not in STATION_BY_ID:
        await cb.answer("Неизвестная станция", show_alert=True)
        return
    picked = STATION_BY_ID[station_id]
    if not picked.catalog:
        await cb.answer("Станция временно недоступна в каталоге", show_alert=True)
        return
    try:
        st = await controller.set_platform_source(platform, station_id)
    except ControllerError as exc:
        await cb.answer(str(exc)[:200], show_alert=True)
        return
    targets = st.get("targets", [])
    health = await fetch_station_health(controller)
    own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_platform_source_applied(platform, station_id, st),
            platform_source_keyboard(
                platform,
                common_source=str(st.get("source", "")),
                target_source=own,
                health=health,
            ),
        )
    await cb.answer(f"📻 {picked.title[:40]}")


async def cb_platform_source_reset(cb: CallbackQuery, controller: Controller) -> None:
    """Вернуть платформе общий источник: prp:<платформа>."""
    platform = (cb.data or "")[4:]
    try:
        st = await controller.set_platform_source(platform, "")
    except ControllerError as exc:
        await cb.answer(str(exc)[:200], show_alert=True)
        return
    targets = st.get("targets", [])
    health = await fetch_station_health(controller)
    own = next((str(t.get("source", "")) for t in targets if t.get("source")), "")
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_platform_source_applied(platform, "", st),
            platform_source_keyboard(
                platform,
                common_source=str(st.get("source", "")),
                target_source=own,
                health=health,
            ),
        )
    await cb.answer("↩️ Общий источник")


async def cb_stations_open(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    health = await fetch_station_health(controller)
    favs = await _favorites_safe(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            stations_picker_text(st.get("source", ""), 0),
            stations_keyboard(st, 0, health=health, favorites=favs),
        )
    await cb.answer()


async def cb_stations_page(cb: CallbackQuery, controller: Controller) -> None:
    try:
        page = int((cb.data or "r:p:0")[4:])
    except ValueError:
        page = 0
    st = await controller.status()
    health = await fetch_station_health(controller)
    favs = await _favorites_safe(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            stations_picker_text(st.get("source", ""), page),
            stations_keyboard(st, page, health=health, favorites=favs),
        )
    await cb.answer()


async def cb_favorites_open(cb: CallbackQuery, controller: Controller) -> None:
    favs = await _favorites_safe(controller)
    if not favs:
        if cb.message:
            await _edit_or_answer(
                cb.message,
                "⭐ <b>Избранных пока нет</b>\n\n"
                "Откройте список станций и нажмите ☆ рядом с названием — "
                "она появится здесь и вверху общего списка.",
                favorites_empty_keyboard(),
            )
        await cb.answer()
        return
    if cb.message:
        await _edit_or_answer(
            cb.message,
            "⭐ <b>Избранные станции</b>\nНажмите станцию — эфир переключится на неё.",
            favorites_keyboard(favs),
        )
    await cb.answer()


async def cb_station_favorite(cb: CallbackQuery, controller: Controller) -> None:
    station_id = (cb.data or "")[4:]
    if station_id not in STATION_BY_ID:
        await cb.answer("Неизвестная станция", show_alert=True)
        return
    await controller.toggle_favorite(station_id)
    st = await controller.status()
    health = await fetch_station_health(controller)
    favs = await _favorites_safe(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            stations_picker_text(st.get("source", ""), 0),
            stations_keyboard(st, 0, health=health, favorites=favs),
        )
    star = "★ " if favs and station_id in favs else "☆ "
    await cb.answer(f"{star}{STATION_BY_ID[station_id].title[:40]}")


async def _favorites_safe(controller: Controller) -> set[str]:
    try:
        return set(await controller.favorites())
    except ControllerError:
        return set()


async def cb_station_pick(cb: CallbackQuery, controller: Controller) -> None:
    station_id = (cb.data or "")[4:]
    if station_id not in STATION_BY_ID:
        await cb.answer("Неизвестная станция", show_alert=True)
        return
    picked = STATION_BY_ID[station_id]
    if not picked.catalog:
        await cb.answer("Станция временно недоступна в каталоге", show_alert=True)
        return
    health = await fetch_station_health(controller)
    if health and not station_visible_in_catalog(station_id, health):
        await cb.answer("Поток недоступен (последняя проверка). Выберите другую станцию.", show_alert=True)
        return
    status = await controller.set_source(picked.url)
    favs = await _favorites_safe(controller)
    if cb.message:
        await _edit_or_answer(
            cb.message,
            format_source_picked(station_id, status),
            stations_keyboard(st=status, health=health, favorites=favs),
        )
    await cb.answer(f"📻 {picked.title[:40]}")


async def _playlists_safe(controller: Controller) -> list[dict]:
    try:
        return await controller.playlists()
    except ControllerError:
        return []


async def cb_playlists_open(cb: CallbackQuery, controller: Controller) -> None:
    pls = await _playlists_safe(controller)
    st = await controller.status()
    msg = cb.message
    if msg is not None and isinstance(msg, Message):
        if pls:
            text = "🎵 <b>Музыкальные плейлисты</b>\nНажмите плейлист — эфир переключится на него (треки по кругу)."
        else:
            text = (
                "🎵 <b>Плейлистов пока нет</b>\n\n"
                "Положите mp3 и playlist.json в папку data/playlists/&lt;id&gt;/ на сервере — "
                "плейлист появится здесь."
            )
        await _edit_or_answer(msg, text, playlists_keyboard(pls, str(st.get("source", ""))))
    await cb.answer()


async def cb_playlist_pick(cb: CallbackQuery, controller: Controller) -> None:
    pid = (cb.data or "")[4:]
    pls = await _playlists_safe(controller)
    picked = next((p for p in pls if p.get("id") == pid), None)
    if not picked:
        await cb.answer("Плейлист не найден", show_alert=True)
        return
    status = await controller.set_source(f"playlist:{pid}")
    msg = cb.message
    if msg is not None and isinstance(msg, Message):
        title = picked.get("title") or pid
        count = len(picked.get("tracks", []))
        await _edit_or_answer(
            msg,
            f"🎵 <b>Плейлист «{title}» в эфире</b> · {count} тр.\n\n{format_status(status)}",
            playlists_keyboard(pls, str(status.get("source", ""))),
        )
    await cb.answer(f"🎵 {str(picked.get('title') or pid)[:40]}")


# ---------- качество эфира (runtime-настройки воркера) ----------


async def cb_audio_settings_open(cb: CallbackQuery, controller: Controller) -> None:
    try:
        settings = await controller.get_settings()
    except ControllerError:
        settings = {}
    msg = cb.message
    if msg is not None and isinstance(msg, Message):
        await _edit_or_answer(msg, format_audio_settings(settings), audio_settings_keyboard(settings))
    await cb.answer()


async def cb_audio_settings_change(cb: CallbackQuery, controller: Controller) -> None:
    data = cb.data or ""
    if data == "cfg:ln":
        # переключить нормализацию громкости: читаем текущее значение
        settings = await controller.get_settings()
        turn_on = not bool(settings.get("audio_loudnorm", True))
        status = await controller.update_settings(audio_loudnorm=turn_on)
        flabel = "вкл 🔊" if turn_on else "выкл 🔇"
    elif data.startswith("cfg:b:"):
        bitrate = f"{data[6:]}k"
        status = await controller.update_settings(audio_aac_bitrate=bitrate)
        flabel = f"битрейт {bitrate}"
    elif data == "cfg:apply":
        await controller.update_settings(apply_to_streams=True)
        await cb.answer("🔄 Эфиры перезапускаются с новыми настройками…", show_alert=False)
        return
    else:  # pragma: no cover — роутер пускает только cfg:*
        await cb.answer("Неизвестная кнопка", show_alert=True)
        return
    msg = cb.message
    if msg is not None and isinstance(msg, Message):
        settings_now = await controller.get_settings()
        await _edit_or_answer(
            msg,
            format_audio_settings_after(settings_now, status, restarted=False),
            audio_settings_keyboard(settings_now),
        )
    await cb.answer(f"✅ {flabel}")


# ---------- ошибки ----------


async def on_error(event: ErrorEvent) -> bool:
    """Показываем пользователю понятную ошибку и не даём упасть поллингу/вебхуку."""
    exc = event.exception
    if isinstance(exc, (ControllerError, ValueError)):
        text = f"⚠️ {exc}"
    elif isinstance(exc, TelegramNetworkError):
        # Сеть до api.telegram.org моргнула (Connection reset) — команда не виновата.
        # Не пугаем «внутренней ошибкой» и не шлём полный трейс в лог.
        log.warning("Telegram недоступен при ответе: %s", exc)
        text = "⚠️ Telegram временно недоступен — повторите команду через несколько секунд."
    else:
        log.error(
            "Ошибка обработки апдейта",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        text = "⚠️ Внутренняя ошибка (подробности в логах)"
    # Колбэк-кнопку отвечаем СРАЗУ: иначе она крутится до таймаута клиента,
    # а текст улетает отдельным сообщением и теряется в ленте.
    cq = event.update.callback_query
    if cq is not None:
        try:
            await cq.answer(text[:200], show_alert=True)
        except Exception:  # noqa: BLE001
            pass
        return True
    message: Message | InaccessibleMessage | None = event.update.message
    if message is not None and not isinstance(message, InaccessibleMessage):
        try:
            await message.answer(text)
        except Exception:  # noqa: BLE001
            pass
    return True


# ---------- сборка ----------


def build_dispatcher(controller: Controller) -> Dispatcher:
    """Собирает Dispatcher со свежим Router (можно вызывать несколько раз)."""
    dp = Dispatcher()
    dp["controller"] = controller  # aiogram передаст в хендлеры как аргумент `controller`

    router = Router(name="radio")
    router.message.filter(AdminFilter())
    router.callback_query.filter(AdminFilter())

    # порядок регистрации важен: сначала точные совпадения, потом префиксы
    router.message.register(cmd_start, CommandStart())
    router.message.register(cmd_help, Command("help"))
    router.message.register(cmd_status, Command("status"))
    router.message.register(cmd_play, Command("play"))
    router.message.register(cmd_stop, Command("stop"))
    router.message.register(cmd_targets, Command("targets"))
    router.message.register(cmd_add, Command("add"))
    router.message.register(cmd_remove, Command("remove"))
    router.message.register(cmd_radio, Command("radio"))
    router.message.register(cmd_source, Command("source"))
    router.message.register(cmd_logs, Command("logs"))
    router.message.register(cmd_summary, Command("summary"))
    router.message.register(cmd_events, Command("events"))
    router.message.register(cmd_reload, Command("reload"))
    router.message.register(cmd_probe_stations, Command("probe"))
    router.message.register(cmd_version, Command("version"))

    router.callback_query.register(cb_status, F.data == "stat")
    router.callback_query.register(cb_access, F.data == "acc")
    router.callback_query.register(cb_summary, F.data == "sum")
    router.callback_query.register(cb_events, F.data == "ev")
    router.callback_query.register(cb_reload, F.data == "rld")
    router.callback_query.register(cb_targets, F.data == "tg")
    router.callback_query.register(cb_start_stop_all, F.data.in_({"st:all", "sp:all"}))
    router.callback_query.register(cb_stations_open, F.data == "rad")
    router.callback_query.register(cb_favorites_open, F.data == "r:fv")
    router.callback_query.register(cb_stations_page, F.data.startswith("r:p:"))
    router.callback_query.register(cb_station_pick, F.data.startswith("r:s:"))
    router.callback_query.register(cb_station_favorite, F.data.startswith("r:f:"))
    router.callback_query.register(cb_playlists_open, F.data == "p:l")
    router.callback_query.register(cb_playlist_pick, F.data.startswith("p:s:"))
    # качество эфира: cfg: — runtime-настройки звука воркера
    router.callback_query.register(cb_audio_settings_open, F.data == "cfg:")
    router.callback_query.register(cb_audio_settings_change, F.data.startswith("cfg:"))
    # настройки цели: точные/длинные префиксы раньше коротких;
    # tpm: (меню пресетов) раньше tp: (применение пресета) — иначе
    # "tpm:x" ловится startswith("tp:") и меню не открывается
    router.callback_query.register(cb_target_settings_open, F.data == "tst")
    router.callback_query.register(cb_target_preset_menu, F.data.startswith("tpm:"))
    router.callback_query.register(cb_target_source_page, F.data.startswith("tsrc:"))
    router.callback_query.register(cb_target_source_apply, F.data.startswith("tr:"))
    router.callback_query.register(cb_target_source_reset, F.data.startswith("trp:"))
    router.callback_query.register(cb_split_streams_open, F.data == "pl")
    router.callback_query.register(cb_platform_open, F.data.startswith("pl:") | F.data.startswith("pls:"))
    router.callback_query.register(cb_platform_source_apply, F.data.startswith("pr:"))
    router.callback_query.register(cb_platform_source_reset, F.data.startswith("prp:"))
    router.callback_query.register(cb_target_preset_apply, F.data.startswith("tp:"))
    router.callback_query.register(cb_target_settings, F.data.startswith("ts:"))
    router.callback_query.register(cb_start_one, F.data.startswith("st:") & (F.data != "st:all"))
    router.callback_query.register(cb_stop_one, F.data.startswith("sp:") & (F.data != "sp:all"))

    router.errors.register(on_error)
    dp.include_router(router)
    return dp


async def register_bot_menu(bot: Bot) -> None:
    """Меню команд слева от поля ввода."""
    await bot.set_my_commands([BotCommand(command=cmd, description=desc) for cmd, desc in COMMAND_MENU])
