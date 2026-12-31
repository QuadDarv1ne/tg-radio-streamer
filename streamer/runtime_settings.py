"""Runtime-настройки качества эфира: JSON-файл в data_dir воркера.

Пока пользователь меняет AUDIO_AAC_BITRATE/AUDIO_LOUDNORM только через .env,
нужно править файл на сервере и рестартовать сервис. Здесь — живые настройки
с кнопок бота/сайта: воркер применяет их к своей конфигурации сразу (новые
эфир-процессы берут значения при каждом спавне), а файл переживает рестарты.

Кроссплатформенность записи — как в streamer.favorites: tempfile в том же
каталоге + os.replace.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from typing import Any

log = logging.getLogger(__name__)

# Допустимые значения AAC-битрейта: "128k"…"320k" (ffmpeg -b:a).
BITRATE_RE = re.compile(r"^(\d{2,3})k$")
BITRATE_MIN = 64
BITRATE_MAX = 320

SETTINGS_KEYS = ("audio_aac_bitrate", "audio_loudnorm")


def runtime_settings_path(data_dir: str) -> str:
    return os.path.join(data_dir, "runtime_settings.json")


def validate_bitrate(value: str) -> str:
    """"192k" → "192k"; мусор/вне диапазона → ValueError с понятным текстом."""
    m = BITRATE_RE.match((value or "").strip().lower())
    if not m:
        raise ValueError(f"Битрейт: число и «k» (например 192k), получено «{value}»")
    kbps = int(m.group(1))
    if not (BITRATE_MIN <= kbps <= BITRATE_MAX):
        raise ValueError(f"Битрейт: от {BITRATE_MIN}k до {BITRATE_MAX}k, получено {kbps}k")
    return f"{kbps}k"


def load_runtime_settings(data_dir: str) -> dict[str, Any]:
    """Сохранённые настройки; мусор отбрасывается, отсутствующие ключи — пусто."""
    try:
        with open(runtime_settings_path(data_dir), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {}
    if isinstance(data.get("audio_aac_bitrate"), str) and data["audio_aac_bitrate"]:
        try:
            out["audio_aac_bitrate"] = validate_bitrate(str(data["audio_aac_bitrate"]))
        except ValueError:
            log.warning("runtime_settings: битрейт %r испорчен — игнорирую", data["audio_aac_bitrate"])
    if isinstance(data.get("audio_loudnorm"), bool):
        out["audio_loudnorm"] = data["audio_loudnorm"]
    return out


def save_runtime_settings(
    data_dir: str,
    *,
    audio_aac_bitrate: str | None = None,
    audio_loudnorm: bool | None = None,
) -> dict[str, Any]:
    """Мерджить патч с сохранёнными и записать атомарно; возвращает итог.

    Валидность значений проверяет воркер до вызова; здесь битрейт ещё раз
    нормализуется, loudnorm приводится к bool.
    """
    current = load_runtime_settings(data_dir)
    if audio_aac_bitrate is not None:
        current["audio_aac_bitrate"] = validate_bitrate(audio_aac_bitrate)
    if audio_loudnorm is not None:
        current["audio_loudnorm"] = bool(audio_loudnorm)

    path = runtime_settings_path(data_dir)
    directory = os.path.dirname(path)
    try:
        if directory:
            os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory or ".", prefix=".cfg-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(current, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except OSError as exc:
        log.warning("Не удалось сохранить настройки в %s: %s", path, exc)
        raise ValueError("не удалось сохранить настройки на диске") from exc
    return current


def apply_runtime_settings(cfg: Any) -> None:
    """Наложить сохранённые настройки на WorkerConfig (при старте воркера).

    cfg — dataclass (не frozen): поля audio_aac_bitrate/audio_loudnorm
    мутабельны, спавны эфиров читают их при каждом запуске процесса.
    """
    saved = load_runtime_settings(cfg.data_dir)
    if "audio_aac_bitrate" in saved:
        cfg.audio_aac_bitrate = saved["audio_aac_bitrate"]
    if "audio_loudnorm" in saved:
        cfg.audio_loudnorm = saved["audio_loudnorm"]
