"""Журнал событий воркера: что случилось, пока вас не было в чате.

Падения/восстановления стрима, ротации ключей, смены станций и прочие заметные
действия пишутся в кольцевой буфер в памяти и периодически сбрасываются в
data/events.json — история переживает перезапуск воркера (в отличие от
Telegram-уведомлений, которые с cooldown и в потоке чата легко теряются).

Формат записи: {"ts": unix-время, "kind": <тип>, "name": <цель/платформа>,
"detail": <короткий текст>}. kind — машинный (ev_restart, ev_source, …),
человекочитаемую подпись рисует bot.events_format.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time

log = logging.getLogger(__name__)

# Типы событий (машиночитаемые; подписи — в bot/events_format.py)
EVENT_TYPES: tuple[str, ...] = (
    "stream_down",  # ffmpeg цели упал, перезапускаю
    "stream_ok",  # поток стабилен после сбоя
    "stream_spawn_fail",  # цель не запускается (ValueError спавна)
    "stream_restart_forced",  # принудительный рестарт: RSS выше потолка (memory-guard)
    "source_change",  # сменён источник (воркер/цель/платформа)
    "key_rotate",  # ключ цели обновлён (/add)
    "target_add",  # цель добавлена
    "target_remove",  # цель удалена
    "preset_change",  # пресет цели изменён
    "start_all",  # запущено всё
    "stop_all",  # остановлено всё
    "start_one",  # запущена одна цель
    "stop_one",  # остановлена одна цель
    "reload",  # конфигурация перечитана с диска
    "fallback",  # источник недоступен, авто-переключение на дефолт
    "probe_result",  # smoke-test каталога станций
)
DEFAULT_LIMIT = 200


def events_path(data_dir: str) -> str:
    return os.path.join(data_dir, "events.json")


class EventLog:
    """Кольцевой журнал последних событий (+персистентность в data/events.json).

    Записи добавляются в конец списка; при переполнении старые вытесняются.
    Запись на диск — с tempfile+os.replace (как favorites/data_backup) и без
    исключений наружу: журнал не должен ронять стрим.
    """

    def __init__(self, data_dir: str, limit: int = DEFAULT_LIMIT) -> None:
        self.path = events_path(data_dir)
        self.limit = max(10, int(limit))
        self._items: list[dict[str, object]] = self._load()

    def _load(self) -> list[dict[str, object]]:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(data, list):
            return []
        return [row for row in data if isinstance(row, dict)][: self.limit]

    def add(self, kind: str, detail: str = "", name: str = "") -> dict[str, object]:
        row: dict[str, object] = {
            "ts": int(time.time()),
            "kind": kind if kind in EVENT_TYPES else "reload",
            "name": str(name)[:32],
            "detail": str(detail)[:200],
        }
        self._items.append(row)
        if len(self._items) > self.limit:
            self._items = self._items[-self.limit :]
        self._flush()
        return row

    def recent(self, count: int = 20) -> list[dict[str, object]]:
        """Последние count событий (новые сверху), count 1..200."""
        count = max(1, min(int(count), 200))
        return list(reversed(self._items[-count:]))

    def _flush(self) -> None:
        directory = os.path.dirname(self.path)
        try:
            if directory:
                os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=directory or ".", prefix=".events-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(self._items, fh, ensure_ascii=False, indent=1)
                    fh.write("\n")
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except OSError as exc:
            log.warning("Не удалось сохранить журнал событий в %s: %s", self.path, exc)


def record(log_: EventLog, kind: str, detail: str = "", name: str = "") -> None:
    """add() без исключений наружу: события не должны ломать основной путь."""
    if log_ is None:  # на случай вызовов из путей без журнала (старые тесты)
        return
    try:
        log_.add(kind, detail, name)
    except Exception:  # noqa: BLE001
        log.exception("Не удалось записать событие %s", kind)
