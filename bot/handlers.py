"""Хендлеры бота: команды и инлайн-кнопки (aiogram 3)."""
from __future__ import annotations

import logging
import os

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)
from streamer.version import __version__

from .catalog_health import effective_catalog_for_controller, fetch_station_health
from .config import split_ids
from .controller import Controller, ControllerError
from .favorites_kb import favorites_empty_keyboard as favorites_empty_keyboard_dict
from .favorites_kb import favorites_keyboard as favorites_keyboard_dict
from .keyboards import main_keyboard as main_keyboard_dict
from .keyboards import stations_keyboard as stations_keyboard_dict
from .keyboards import targets_keyboard as targets_keyboard_dict
from .log_format import format_target_log
from .menu import BOT_MENU
from .metrics_format import format_metrics_summary
from .presets import PRESET_SOURCES
from .station_health import station_visible_in_catalog
from .station_select import format_set_source_reply, format_source_picked, source_url_for_arg, stations_picker_text
from .stations import STATION_BY_ID
from .status_format import format_status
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


def stations_keyboard(
    st: dict, page: int = 0, *, health: dict | None = None, favorites: set[str] | None = None
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(
        stations_keyboard_dict(
            page=page, current_source=st.get("source", ""), health=health, favorites=favorites
        )
    )


def favorites_keyboard(ids: list[str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(favorites_keyboard_dict(ids))


def favorites_empty_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup.model_validate(favorites_empty_keyboard_dict())


async def _edit_or_answer(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    """Обновляет сообщение с кнопками; при ошибке Telegram шлёт новое."""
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
        await message.answer(
            "Формат: <code>/logs имя_цели</code>\nПример: <code>/logs tg-main</code>\n"
            "Можно указать число строк: <code>/logs tg-main 30</code> (максимум 50)."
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


async def cb_summary(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await _edit_or_answer(cb.message, format_metrics_summary(st), main_keyboard())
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


# ---------- ошибки ----------


async def on_error(event: ErrorEvent) -> bool:
    """Показываем пользователю понятную ошибку и не даём упасть поллингу/вебхуку."""
    exc = event.exception
    if isinstance(exc, (ControllerError, ValueError)):
        text = f"⚠️ {exc}"
    else:
        log.error(
            "Ошибка обработки апдейта",
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        text = "⚠️ Внутренняя ошибка (подробности в логах)"
    message = event.update.message
    if message is None and event.update.callback_query is not None:
        message = event.update.callback_query.message
    if message is not None:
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
    router.message.register(cmd_reload, Command("reload"))
    router.message.register(cmd_probe_stations, Command("probe"))
    router.message.register(cmd_version, Command("version"))

    router.callback_query.register(cb_status, F.data == "stat")
    router.callback_query.register(cb_summary, F.data == "sum")
    router.callback_query.register(cb_reload, F.data == "rld")
    router.callback_query.register(cb_targets, F.data == "tg")
    router.callback_query.register(cb_start_stop_all, F.data.in_({"st:all", "sp:all"}))
    router.callback_query.register(cb_stations_open, F.data == "rad")
    router.callback_query.register(cb_favorites_open, F.data == "r:fv")
    router.callback_query.register(cb_stations_page, F.data.startswith("r:p:"))
    router.callback_query.register(cb_station_pick, F.data.startswith("r:s:"))
    router.callback_query.register(cb_station_favorite, F.data.startswith("r:f:"))
    router.callback_query.register(cb_start_one, F.data.startswith("st:") & (F.data != "st:all"))
    router.callback_query.register(cb_stop_one, F.data.startswith("sp:") & (F.data != "sp:all"))

    router.errors.register(on_error)
    dp.include_router(router)
    return dp


async def register_bot_menu(bot: Bot) -> None:
    """Меню команд слева от поля ввода."""
    await bot.set_my_commands(BOT_MENU)
