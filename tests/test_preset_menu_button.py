"""Регрессионный тест кнопки «Качество видео»: tpm:<имя> — меню, а не применение.

Старая кнопка слала tp:<имя>: (пустой id) — колбэк матчился на обработчик
ПРИМЕНЕНИЯ пресета и молча сбрасывал пресет цели на «Как в .env» вместо
открытия меню выбора. Пустой id в tp: легитимен (кнопка «⚪ Как в .env»),
поэтому apply-ветку менять нельзя — кнопка переведена на новый префикс tpm:.
Тест также поймал третий баг: cb_target_preset_apply импортировал get_preset
из bot.presets (его там нет) — «Как в .env» падало с ImportError в aiogram-пути.
Проверяются ОБА пути: aiogram (Vercel) и sync (Netlify).
"""

from __future__ import annotations

import asyncio

import pytest

_STATUS = {
    "ok": True,
    "source": "https://stream.radioparadise.com/aac-320",
    "targets": [
        {
            "name": "tg",
            "url_masked": "rtmps://x:***",
            "enabled": True,
            "running": True,
            "uptime": 100,
            "restarts": 0,
            "last_error": "",
            "last_spawn_ago": 5,
            "preset": "vk",
            "source": "",
        }
    ],
}


class AsyncCtrl:
    """Асинхронный контроллер для aiogram-хендлеров (все методы await-able)."""

    def __init__(self) -> None:
        self.preset_calls: list[tuple[str, str]] = []

    async def status(self) -> dict:
        return _STATUS

    async def set_target_preset(self, name: str, preset: str) -> dict:
        self.preset_calls.append((name, preset))
        st = _STATUS
        st["targets"][0]["preset"] = preset
        return st


class SyncCtrl:
    """Синхронный контроллер для sync-пути (callback_commands)."""

    def __init__(self) -> None:
        self.preset_calls: list[tuple[str, str]] = []

    def status(self) -> dict:
        return _STATUS

    def set_target_preset(self, name: str, preset: str) -> dict:
        self.preset_calls.append((name, preset))
        st = _STATUS
        st["targets"][0]["preset"] = preset
        return st


# ---------- aiogram-путь (Vercel) ----------


def _make_cb(data: str):
    """CallbackQuery без message и с мокнутым answer(): хендлеры корректно
    пропускают edit (if cb.message), факт вызова cb.answer() проверяем напрямую."""
    from aiogram.types import CallbackQuery, User

    cb = CallbackQuery(
        id="1",
        from_user=User(id=42, is_bot=False, first_name="A"),
        chat_instance="c",
        data=data,
        message=None,
    )
    answered: list[tuple[str | None, bool]] = []

    async def _answer(text: str | None = None, show_alert: bool = False, **_kw):
        answered.append((text, show_alert))

    # pydantic-модель заморожена — атрибуты для теста ставим в обход
    object.__setattr__(cb, "answer", _answer)
    object.__setattr__(cb, "answered", answered)
    return cb


def test_aiogram_preset_menu_button_opens_menu_not_apply() -> None:
    """Кнопка «Качество видео» (tpm:) открывает меню; set_target_preset НЕ вызывается."""
    from bot.handlers import _target_settings_menu, cb_target_preset_menu

    # у кнопки настроек больше нет колбэка tp:<имя>: (он применял бы пустой пресет)
    kb = _target_settings_menu("tg", {"name": "tg", "preset": "vk", "source": ""})
    datas = [b.callback_data for row in kb.inline_keyboard for b in row]
    assert "tpm:tg" in datas
    assert not any(d.startswith("tp:") for d in datas)

    ctrl = AsyncCtrl()
    cb = _make_cb("tpm:tg")
    asyncio.run(cb_target_preset_menu(cb, ctrl))
    assert ctrl.preset_calls == [], "меню пресетов не должно менять пресет"
    assert cb.answered  # type: ignore[attr-defined]


def test_aiogram_tp_empty_still_applies_default() -> None:
    """Легитимное применение «⚪ Как в .env» (tp:<имя>:) работает как раньше (фикс импорта)."""
    from bot.handlers import cb_target_preset_apply

    ctrl = AsyncCtrl()
    cb = _make_cb("tp:tg:")
    asyncio.run(cb_target_preset_apply(cb, ctrl))
    assert ctrl.preset_calls == [("tg", "")]


# ---------- sync-путь (Netlify) ----------


def test_sync_preset_menu_button_opens_menu_not_apply() -> None:
    from bot.callback_commands import handle_callback

    ctrl = SyncCtrl()
    reply = handle_callback("tpm:tg", ctrl)
    assert ctrl.preset_calls == [], "меню пресетов не должно менять пресет"
    assert "Качество видео цели tg" in reply.text
    datas = [b["callback_data"] for row in reply.reply_markup["inline_keyboard"] for b in row]
    assert "tp:tg:vk" in datas and "tp:tg:" in datas and "ts:tg" in datas


def test_sync_preset_menu_unknown_target_raises() -> None:
    from bot.callback_commands import handle_callback
    from bot.control_sync import ControlSyncError

    with pytest.raises(ControlSyncError, match="не найдена"):
        handle_callback("tpm:ghost", SyncCtrl())


def test_sync_preset_button_uses_tpm_callback() -> None:
    """Кнопка «Качество видео» в sync-клавиатуре шлёт tpm:, а не tp:<имя>:"""
    from bot.callback_commands import _target_settings_menu

    kb = _target_settings_menu("tg", {"name": "tg", "preset": "", "source": ""})
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "tpm:tg" in datas
    assert not any(d == "tp:tg:" for d in datas)
