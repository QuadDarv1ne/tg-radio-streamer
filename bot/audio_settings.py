"""Экран «Качество эфира» в боте: runtime-настройки звука воркера.

Форматтеры текста для обоих путей (aiogram и sync): текущие значения,
что они значат и что произошло после изменения.
"""

from __future__ import annotations

from typing import Any

from .status_format import format_status

LOUDNORM_HINT = "Единая громкость всех станций (EBU R128): тихие поднимаются, громкие приглушаются."


def format_audio_settings(settings: dict[str, Any]) -> str:
    ln = bool(settings.get("audio_loudnorm", True))
    bitrate = str(settings.get("audio_aac_bitrate", "192k"))
    return (
        "🎚 <b>Качество эфира</b>\n\n"
        f"Нормализация громкости: <b>{'вкл 🔊' if ln else 'выкл 🔇'}</b>\n"
        f"<i>{LOUDNORM_HINT}</i>\n\n"
        f"AAC-битрейт: <b>{bitrate}</b>\n"
        "<i>Чем выше — тем чище звук и больше трафик на эфир.</i>\n\n"
        "Кнопка ниже применит настройки к идущим эфирам (перезапуск потока, "
        "несколько секунд). Без неё новые значения возьмёт следующий запуск эфира."
    )


def format_audio_settings_after(settings: dict[str, Any], status: dict[str, Any], *, restarted: bool) -> str:
    """Экран настроек после изменения: значения + хвост статуса."""
    head = format_audio_settings(settings)
    tail = _status_short(status)
    note = "✅ Настройки применены к идущим эфирам." if restarted else "ℹ️ Применится при следующем запуске эфиров."
    return f"{head}\n{note}\n\n{tail}" if tail else f"{head}\n{note}"


def _status_short(status: dict[str, Any] | None) -> str:
    """Краткий хвост статуса: только цели (без шапки)."""
    if not status:
        return ""
    full = format_status(status)
    idx = full.find("\n\n")
    return full[idx + 2 :] if idx >= 0 else full
