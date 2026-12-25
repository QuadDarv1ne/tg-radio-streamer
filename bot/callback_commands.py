"""Обработка callback_data инлайн-кнопок (синхронно, для Netlify)."""
from __future__ import annotations

from .control_sync import ControlSyncError, SyncRemoteController
from .keyboards import main_keyboard, targets_keyboard
from .metrics_format import format_metrics_summary
from .reply import BotReply
from .status_format import format_status
from .text_commands import require_controller
from .validation import check_name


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