"""Конфигурация стримера-воркера.

Все параметры читаются из переменных окружения (удобно задавать через .env,
см. .env.example). Используется воркером (Docker/systemd/Fly.io)
и локальным режимом run_local.py.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

try:  # python-dotenv опционален: на serverless-платформах переменные задаются в панели
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass


from bot.config import split_ids  # noqa: F401 — общий контракт с ботом


def env_clean(name: str, default: str = "") -> str:
    """os.getenv + срез CR: .env с CRLF-переводами оставляет CR в конце значений,
    и такой «токен» потом не совпадает с честным (401) или ломает HTTP-заголовки."""
    return os.getenv(name, default).rstrip("\r").strip()


@dataclass
class WorkerConfig:
    """Настройки FFmpeg-стримера и его control API."""

    # Источник радио (Radio Paradise AAC 320 по умолчанию).
    radio_url: str = field(default_factory=lambda: os.getenv("RADIO_URL", "https://stream.radioparadise.com/aac-320"))

    # Видеодорожка: black — чёрный кадр (Telegram стабильнее держит соединение),
    # image — статичная картинка (VIDEO_IMAGE), none — только звук.
    video_mode: str = field(default_factory=lambda: os.getenv("VIDEO_MODE", "black"))
    video_image: str = field(default_factory=lambda: os.getenv("VIDEO_IMAGE", ""))
    video_size: str = field(default_factory=lambda: os.getenv("VIDEO_SIZE", "640x360"))
    video_fps: str = field(default_factory=lambda: os.getenv("VIDEO_FPS", "10"))
    video_bitrate: str = field(default_factory=lambda: os.getenv("VIDEO_BITRATE", "80k"))
    # Кодировщик видеодорожки: libx264 (CPU, по умолчанию) или h264_amf/h264_nvenc/h264_qsv
    # (аппаратный GPU — существенно меньше нагрузка на CPU, картинка всё равно чёрная).
    video_encoder: str = field(default_factory=lambda: os.getenv("VIDEO_ENCODER", "libx264"))

    # AAC при перекодировании MP3/FLAC: 192k для музыкального радио (источники 320k).
    audio_aac_bitrate: str = field(default_factory=lambda: os.getenv("AUDIO_AAC_BITRATE", "192k"))
    # Нормализация громкости EBU R128 (loudnorm): единая громкость всех станций.
    audio_loudnorm: bool = field(
        default_factory=lambda: os.getenv("AUDIO_LOUDNORM", "1").lower() in ("1", "true", "yes", "on")
    )
    # Лимит потоков libx264/aac на процесс (0 — авто ffmpeg).
    ffmpeg_threads: int = field(default_factory=lambda: int(os.getenv("FFMPEG_THREADS", "0")))
    # Один ffmpeg на все цели (tee). Для Telegram RTMP стабильнее отдельный процесс на цель.
    ffmpeg_fanout: bool = field(
        default_factory=lambda: os.getenv("FFMPEG_FANOUT", "0").lower() in ("1", "true", "yes", "on")
    )

    ffmpeg_bin: str = field(default_factory=lambda: os.getenv("FFMPEG_BIN", "ffmpeg"))

    # Каталог для targets.json: переживает перезапуски, в Docker монтируется volume.
    data_dir: str = field(default_factory=lambda: os.getenv("DATA_DIR", "data"))
    auto_start: bool = field(default_factory=lambda: os.getenv("AUTO_START", "1").lower() in ("1", "true", "yes", "on"))

    # Первичное наполнение целей: "имя1=rtmps://...;имя2=rtmp://..."
    seed_targets: str = field(default_factory=lambda: os.getenv("SEED_TARGETS", ""))

    # Control API — по нему бот (на Vercel/Netlify) управляет воркером.
    control_host: str = field(default_factory=lambda: os.getenv("CONTROL_HOST", "0.0.0.0"))
    control_port: int = field(default_factory=lambda: int(os.getenv("CONTROL_PORT", "8080")))
    control_token: str = field(default_factory=lambda: env_clean("CONTROL_TOKEN"))

    # Для уведомлений о падениях стрима (шлются напрямую через Bot API).
    bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    admin_ids: set[int] = field(default_factory=lambda: split_ids(os.getenv("ADMIN_IDS", "")))

    # Потолок паузы между автоперезапусками упавшего стрима, секунды.
    restart_backoff_max: int = field(default_factory=lambda: int(os.getenv("RESTART_BACKOFF_MAX", "60")))

    # Ротация логов ffmpeg (data/logs/*.log): при превышении лимита хвост обрезается
    # перед новым спавном. 0 — не обрезать вовсе.
    log_max_mb: int = field(default_factory=lambda: int(os.getenv("LOG_MAX_MB", "5")))
    # Ротация по возрасту: логи старше этого количества дней удаляются перед
    # новым спавном. 0 — ротация по возрасту выключена.
    log_max_age_days: int = field(default_factory=lambda: int(os.getenv("LOG_MAX_AGE_DAYS", "14")))

    # Период проверок watchdog (жив ли ffmpeg), секунды.
    watchdog_interval: float = field(default_factory=lambda: float(os.getenv("WATCHDOG_INTERVAL", "5")))

    # Потолок RSS одного ffmpeg, МБ. При превышении watchdog принудительно
    # перезапускает группу: tee-MUXER буферизует в отвалившийся RTMP-эфир
    # (сокет CLOSE-WAIT), процесс жив, но память растёт ~1.5 МБ/с и кончается
    # ОЗУ (реальный случай 31.12.2026: OOM-killer убил ffmpeg, ВМ ушла в load 12).
    # 0 — проверка выключена.
    ffmpeg_max_rss_mb: int = field(default_factory=lambda: int(os.getenv("FFMPEG_MAX_RSS_MB", "700")))

    backup_on_target_change: bool = field(
        default_factory=lambda: os.getenv("BACKUP_ON_TARGET_CHANGE", "1").lower() in ("1", "true", "yes", "on")
    )
    backup_keep: int = field(default_factory=lambda: int(os.getenv("BACKUP_KEEP", "20")))

    watch_data_files: bool = field(
        default_factory=lambda: os.getenv("WATCH_DATA_FILES", "0").lower() in ("1", "true", "yes", "on")
    )
    watch_data_interval: float = field(default_factory=lambda: float(os.getenv("WATCH_DATA_INTERVAL", "10")))

    # Периодический smoke-test каталога станций на воркере (0 — выключено).
    station_probe_interval_hours: float = field(
        default_factory=lambda: float(os.getenv("STATION_PROBE_INTERVAL_HOURS", "24"))
    )
    station_probe_timeout: float = field(default_factory=lambda: float(os.getenv("STATION_PROBE_TIMEOUT", "12")))

    # Failover источника: периодический probe текущего потока (секунды, 0 — выключено).
    # При смерти источника воркер сам переходит на живую станцию каталога и
    # возвращает исходный, когда тот снова отвечает (N успехов подряд).
    failover_probe_interval: float = field(default_factory=lambda: float(os.getenv("FAILOVER_PROBE_INTERVAL", "120")))
    failover_probe_timeout: float = field(default_factory=lambda: float(os.getenv("FAILOVER_PROBE_TIMEOUT", "8")))
    # Сколько успехов подряд должно пройти, чтобы вернуться на исходный источник.
    failover_return_successes: int = field(default_factory=lambda: int(os.getenv("FAILOVER_RETURN_SUCCESSES", "2")))

    def validate(self) -> None:
        import logging

        if self.video_mode not in ("black", "image", "none"):
            raise ValueError("VIDEO_MODE должен быть black, image или none")
        if self.video_mode == "image" and not self.video_image:
            raise ValueError("VIDEO_MODE=image требует задать VIDEO_IMAGE (путь к картинке)")
        if not self.video_encoder.replace("-", "_").isidentifier():
            raise ValueError("VIDEO_ENCODER должен быть именем энкодера ffmpeg (например, libx264 или h264_amf)")
        if not self.control_token:
            logging.getLogger("streamer.config").warning(
                "CONTROL_TOKEN не задан: control API открыт без аутентификации"
            )
        if self.watch_data_interval < 2.0:
            raise ValueError("WATCH_DATA_INTERVAL должен быть не меньше 2 секунд")
        if self.log_max_mb < 0:
            raise ValueError("LOG_MAX_MB должен быть 0 (без ротации) или положительным числом мегабайт")
        if self.log_max_age_days < 0:
            raise ValueError("LOG_MAX_AGE_DAYS должен быть 0 (без ротации по возрасту) или положительным числом дней")
        if self.watchdog_interval < 1.0:
            raise ValueError("WATCHDOG_INTERVAL должен быть не меньше 1 секунды")
        if self.failover_probe_interval < 0:
            raise ValueError("FAILOVER_PROBE_INTERVAL должен быть 0 (выключено) или положительным числом секунд")
        if self.failover_probe_interval and self.failover_probe_interval < 30.0:
            raise ValueError("FAILOVER_PROBE_INTERVAL должен быть не меньше 30 секунд (не спамим источник probe'ами)")
        if self.failover_return_successes < 1:
            raise ValueError("FAILOVER_RETURN_SUCCESSES должен быть не меньше 1")
