"""Хендлеры бота: команды и инлайн-кнопки (aiogram 3)."""
from __future__ import annotations

import html
import logging
import os
import re
from typing import Any

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .config import split_ids
from .controller import Controller, ControllerError

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
RTMP_RE = re.compile(r"^rtmps?://", re.IGNORECASE)

PRESET_SOURCES = {
    "paradise": ("Radio Paradise, AAC 320 kbps", "https://stream.radioparadise.com/aac-320"),
    "paradise-128": ("Radio Paradise, AAC 128 kbps", "https://stream.radioparadise.com/aac-128"),
    "paradise-flac": ("Radio Paradise, FLAC (перекодируется в AAC 256k)", "https://stream.radioparadise.com/flac"),
}

VIDEO_MODE_TITLE = {
    "black": "чёрный кадр",
    "image": "статичная картинка",
    "none": "только звук",
}

HELP_TEXT = (
    "Я стримлю интернет-радио в Telegram-эфир, VK и любые RTMP-цели через FFmpeg 24/7.\n\n"
    "/play — запустить всё или конкретную цель: <code>/play tg-main</code>\n"
    "/stop — остановить всё или конкретную\n"
    "/status — состояние целей, аптайм, рестарты\n"
    "/targets — список целей с кнопками ▶️/⏹️\n"
    "/add — добавить цель или сменить ей ключ: <code>/add имя rtmps://…</code>\n"
    "/remove — удалить цель: <code>/remove имя</code>\n"
    "/source — сменить радио (пресеты: paradise, paradise-128, paradise-flac)\n\n"
    "⚠️ Один RTMP-ключ — один источник: не запускайте параллельно OBS на тот же ключ.\n"
    "Новый эфир в Telegram = новый ключ: обновите его через /add."
)

BOT_MENU = [
    BotCommand(command="play", description="▶️ Запустить стрим"),
    BotCommand(command="stop", description="⏹️ Остановить"),
    BotCommand(command="status", description="📊 Состояние"),
    BotCommand(command="targets", description="🎯 Цели с кнопками"),
    BotCommand(command="add", description="➕ Добавить/обновить цель"),
    BotCommand(command="remove", description="🗑 Удалить цель"),
    BotCommand(command="source", description="📻 Сменить радио"),
    BotCommand(command="help", description="❓ Помощь"),
]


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
    kb = InlineKeyboardBuilder()
    kb.button(text="▶️ Запустить всё", callback_data="st:all")
    kb.button(text="⏹️ Остановить всё", callback_data="sp:all")
    kb.button(text="📊 Статус", callback_data="stat")
    kb.button(text="🎯 Цели", callback_data="tg")
    kb.adjust(2, 2)
    return kb.as_markup()


def targets_keyboard(st: dict) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for t in st.get("targets", []):
        action = "sp" if t["running"] else "st"
        icon = "⏹️" if t["running"] else "▶️"
        kb.button(text=f"{icon} {t['name']}", callback_data=f"{action}:{t['name']}")
    kb.button(text="📊 Статус", callback_data="stat")
    kb.adjust(2)
    return kb.as_markup()


# ---------- форматирование ----------


def _fmt_duration(seconds: int) -> str:
    seconds = int(seconds)
    d, seconds = divmod(seconds, 86400)
    h, seconds = divmod(seconds, 3600)
    m, s = divmod(seconds, 60)
    if d:
        return f"{d}д {h}ч {m}м"
    if h:
        return f"{h}ч {m}м"
    if m:
        return f"{m}м {s}с"
    return f"{s}с"


def format_status(st: dict) -> str:
    lines = [
        "<b>🎚 Радио-стример</b>",
        f"Источник: <code>{html.escape(str(st.get('source', '?')))}</code>",
        f"Видео: {VIDEO_MODE_TITLE.get(st.get('video_mode'), '?')}",
        f"Воркер работает: {_fmt_duration(st.get('worker_uptime', 0))}",
        "",
    ]
    targets: list[dict[str, Any]] = st.get("targets", [])
    if not targets:
        lines.append("Целей нет. Добавьте: <code>/add имя rtmps://…</code>")
    for t in targets:
        name = html.escape(str(t.get("name", "?")))
        if t["running"]:
            lines.append(f"▶️ <b>{name}</b> — эфир, {_fmt_duration(t['uptime'])}, рестартов: {t['restarts']}")
        elif t["enabled"]:
            lines.append(f"⏸ <b>{name}</b> — включена, но не идёт")
        else:
            lines.append(f"⏹️ <b>{name}</b> — выключена")
        lines.append(f"    <code>{html.escape(str(t.get('url_masked', '')))}</code>")
        if t.get("last_error"):
            lines.append(f"    ⚠️ {html.escape(str(t['last_error'])[:120])}")
    return "\n".join(lines)


def _check_name(name: str) -> None:
    if not NAME_RE.match(name):
        raise ValueError("Имя цели: латиница, цифры, «-» и «_», до 32 символов")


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
        _check_name(name)
    st = await controller.start(name)
    await message.answer(format_status(st), reply_markup=main_keyboard())


async def cmd_stop(message: Message, command: CommandObject, controller: Controller) -> None:
    name = (command.args or "").strip() or None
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
    _check_name(name)
    if not RTMP_RE.match(url):
        await message.answer("URL цели должен начинаться с <code>rtmps://</code> (Telegram) или <code>rtmp://</code>.")
        return
    st = await controller.add_target(name, url)
    await message.answer(f"✅ Цель <b>{name}</b> сохранена. Запуск: /play {name}\n\n" + format_status(st))


async def cmd_remove(message: Message, command: CommandObject, controller: Controller) -> None:
    name = (command.args or "").strip()
    if not name:
        await message.answer("Формат: <code>/remove имя</code>\nПример: <code>/remove tg-main</code>")
        return
    _check_name(name)
    await controller.remove_target(name)
    await message.answer(f"🗑 Цель <b>{name}</b> удалена.")


async def cmd_source(message: Message, command: CommandObject, controller: Controller) -> None:
    arg = (command.args or "").strip()
    if not arg:
        presets = "\n".join(f"• <code>{key}</code> — {title}" for key, (title, _) in PRESET_SOURCES.items())
        await message.answer("Пресеты:\n" + presets + "\n\nИли прямой URL: <code>/source https://…</code>")
        return
    url = PRESET_SOURCES.get(arg, (None, arg))[1]
    st = await controller.set_source(url)
    # URL из аргумента может содержать & или < — без экранирования ломает HTML-разметку
    await message.answer(
        f"📻 Источник: <code>{html.escape(url)}</code>\nИдущие стримы перезапущены.\n\n" + format_status(st)
    )


# ---------- инлайн-кнопки ----------


async def cb_status(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await cb.message.answer(format_status(st), reply_markup=main_keyboard())
    await cb.answer()


async def cb_targets(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.status()
    if cb.message:
        await cb.message.answer(format_status(st), reply_markup=targets_keyboard(st))
    await cb.answer()


async def cb_start_stop_all(cb: CallbackQuery, controller: Controller) -> None:
    st = await controller.start() if cb.data == "st:all" else await controller.stop()
    if cb.message:
        await cb.message.answer(format_status(st), reply_markup=main_keyboard())
    await cb.answer("Готово")


async def cb_start_one(cb: CallbackQuery, controller: Controller) -> None:
    name = (cb.data or "")[3:]
    st = await controller.start(name)
    if cb.message:
        await cb.message.answer(format_status(st), reply_markup=targets_keyboard(st))
    await cb.answer(f"Запускаю {name}…")


async def cb_stop_one(cb: CallbackQuery, controller: Controller) -> None:
    name = (cb.data or "")[3:]
    st = await controller.stop(name)
    if cb.message:
        await cb.message.answer(format_status(st), reply_markup=targets_keyboard(st))
    await cb.answer(f"Останавливаю {name}…")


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
    router.message.register(cmd_source, Command("source"))

    router.callback_query.register(cb_status, F.data == "stat")
    router.callback_query.register(cb_targets, F.data == "tg")
    router.callback_query.register(cb_start_stop_all, F.data.in_({"st:all", "sp:all"}))
    router.callback_query.register(cb_start_one, F.data.startswith("st:"))
    router.callback_query.register(cb_stop_one, F.data.startswith("sp:"))

    router.errors.register(on_error)
    dp.include_router(router)
    return dp


async def register_bot_menu(bot: Bot) -> None:
    """Меню команд слева от поля ввода."""
    await bot.set_my_commands(BOT_MENU)
