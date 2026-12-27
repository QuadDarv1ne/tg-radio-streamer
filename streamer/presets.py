"""Пресеты качества видеодорожки для отдельных целей стрима.

Используется воркером (подстановка в ffmpeg) и ботом (кнопки настроек цели).
Цель с preset="" использует глобальные настройки (VIDEO_SIZE/VIDEO_FPS/VIDEO_BITRATE).
"""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PRESET = ""


@dataclass(frozen=True)
class VideoPreset:
    id: str
    title: str
    emoji: str
    video_size: str  # "" = взять из глобальной конфигурации
    video_fps: str
    video_bitrate: str
    note: str = ""  # предупреждение для пользователя (показывается в боте)


VIDEO_PRESETS: dict[str, VideoPreset] = {
    # Лёгкий режим Telegram: минимум CPU/трафика, для аудио-эфира достаточно.
    "tg": VideoPreset("tg", "Telegram лёгкий", "🟢", "640x360", "10", "80k"),
    # Рекомендации VK Видео Live: 30 к/с, ключ. кадр 2 c (GOP = 2×fps).
    "vk": VideoPreset(
        "vk",
        "VK стандарт",
        "🟡",
        "640x360",
        "30",
        "800k",
        note="Ключ. кадр 2 с (GOP 60) — соответствует рекомендациям VK Play Live.",
    ),
    # Full HD: на 2 vCPU не тянет (~180% CPU) — предупреждение в note.
    "hd": VideoPreset(
        "hd",
        "Full HD",
        "🔴",
        "1920x1080",
        "30",
        "2500k",
        note="Нужно 4+ vCPU: на слабой ВМ будут рестарты потока.",
    ),
    # Дефолт: настройки из .env (VIDEO_SIZE/VIDEO_FPS/VIDEO_BITRATE).
    DEFAULT_PRESET: VideoPreset("", "Как в .env", "⚪", "", "", ""),
}

# Порядок кнопок в боте: пресеты без пустого id, затем дефолт.
PRESET_ORDER: tuple[str, ...] = ("tg", "vk", "hd", DEFAULT_PRESET)


def get_preset(preset_id: str) -> VideoPreset:
    """Пресет по id; неизвестный/пустой id → глобальные настройки."""
    return VIDEO_PRESETS.get(preset_id or DEFAULT_PRESET, VIDEO_PRESETS[DEFAULT_PRESET])


def preset_params(preset_id: str, *, size: str, fps: str, bitrate: str) -> tuple[str, str, str]:
    """Параметры энкода: пресет перекрывает только непустые поля."""
    p = get_preset(preset_id)
    return (
        p.video_size or size,
        p.video_fps or fps,
        p.video_bitrate or bitrate,
    )


def validate_preset_id(preset_id: str) -> None:
    if preset_id not in VIDEO_PRESETS:
        known = ", ".join(PRESET_ORDER)
        raise ValueError(f"Неизвестный пресет: {preset_id}. Доступны: {known}")
