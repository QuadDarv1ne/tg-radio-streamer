"""Платформы целей для экрана «Раздельные эфиры».

Платформа определяется по RTMP-хосту цели: все RTMP-эндпоинты Telegram
лежат на *.rtmp.t.me, остальные (VK Play Live и прочие) — «other».
"""

from __future__ import annotations

# id платформ (участвуют в callback_data, короткие)
PLATFORM_TG = "tg"
PLATFORM_OTHER = "other"

# порядок отображения групп на экране
PLATFORM_ORDER: tuple[str, ...] = (PLATFORM_TG, PLATFORM_OTHER)

_PLATFORM_TITLES: dict[str, str] = {
    PLATFORM_TG: "Telegram-каналы",
    PLATFORM_OTHER: "Другие платформы",
}

_PLATFORM_EMOJI: dict[str, str] = {
    PLATFORM_TG: "📺",
    PLATFORM_OTHER: "🎬",
}


def target_platform(url: str) -> str:
    """Платформа цели по её RTMP-URL (url_masked из статуса тоже подходит:
    хост в нём не маскируется)."""
    low = (url or "").lower()
    return PLATFORM_TG if "rtmp.t.me" in low else PLATFORM_OTHER


def platform_title(platform: str) -> str:
    return _PLATFORM_TITLES.get(platform, platform)


def platform_emoji(platform: str) -> str:
    return _PLATFORM_EMOJI.get(platform, "📡")
