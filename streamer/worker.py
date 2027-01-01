"""FFmpeg-воркер: процессы стрима, автоперезапуск (watchdog) и control API.

Запуск:  python -m streamer.worker
Используется в Docker, systemd и на Fly.io/Railway.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
import time
import typing
from typing import Any

import uvicorn
from bot.retunefm import is_retunefm_station_page, resolve_retunefm_page
from bot.source_verify import probe_radio_url
from bot.station_health import effective_catalog_stations, load_health, run_station_probe
from bot.stations import default_station, station_for_source
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

from .asyncio_util import install_windows_asyncio_log_filter, install_windows_proactor_exception_handler
from .config import WorkerConfig
from .data_backup import backup_data_dir
from .events import EventLog, record
from .favorites import load_favorites, save_favorites, toggle_favorite
from .ffmpeg import build_args, detect_encoders, probe_encoder_works, resolve_video_encoder
from .fs_util import file_mtime
from .log_util import prune_logs_by_age, tail_lines, truncate_log_if_large
from .metrics import render_prometheus
from .notify import Notifier
from .playlists import (
    build_concat_file,
    build_merged_audio,
    list_playlists,
    load_playlist,
    parse_playlist_source,
    playlist_cover,
)
from .proc_util import kill_process_tree, kill_process_tree_async, popen_flags
from .resources import collect_resources
from .runtime_settings import apply_runtime_settings, save_runtime_settings, validate_bitrate
from .station_art import probe_image_size_cached, resolve_video_cover
from .targets import Target, TargetStore, parse_seed
from .version import __version__

log = logging.getLogger("streamer")

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
RTMP_RE = re.compile(r"^rtmps?://", re.IGNORECASE)
RTMP_CHAT_ID_RE = re.compile(r"/s/(\d+):")
HTTP_RE = re.compile(r"^https?://", re.IGNORECASE)
DEFAULT_WATCHDOG_INTERVAL = 5.0  # сек между проверками процессов (переопределяется WATCHDOG_INTERVAL)


def rtmp_publisher_match_key(url: str) -> str:
    """Публичный id эфира в URL Telegram RTMP (для поиска лишних ffmpeg на Windows)."""
    m = RTMP_CHAT_ID_RE.search(url)
    return m.group(1) if m else ""


def kill_orphan_ffmpeg_publishers(rtmp_url: str) -> int:
    """Снять «зомби»-ffmpeg после scoop-shim: воркер видит exit, процесс ещё стримит."""
    if os.name != "nt":
        return 0
    key = rtmp_publisher_match_key(rtmp_url)
    if not key:
        return 0
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='ffmpeg.exe'\" | "
        f"Where-Object {{ $_.CommandLine -like '*{key}*' }} | "
        "ForEach-Object { $_.ProcessId }"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        check=False,
        **popen_flags(),
    )
    killed = 0
    for line in out.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            kill_process_tree(int(line))
            killed += 1
    return killed


async def kill_orphan_ffmpeg_publishers_async(rtmp_url: str) -> int:
    """kill_orphan_ffmpeg_publishers запускает PowerShell (0.5-2 с) — только вне event loop."""
    return await asyncio.to_thread(kill_orphan_ffmpeg_publishers, rtmp_url)


def mask_url(url: str) -> str:
    """Прячет секретную часть RTMP-ключа, чтобы её можно было показывать в боте.

    Telegram: rtmps://dc4-1.rtmp.t.me/s/2420223303:KEY  ->  .../2420223303:***
    VK и др.: rtmp://push.host/live/KEY                 ->  .../live/**
    """
    if ":" in url.rsplit("/", 1)[-1]:  # ключ после последнего двоеточия (формат Telegram)
        return re.sub(r":[^:/]+$", ":***", url)
    return re.sub(r"/[^/]+$", "/***", url)  # ключ — последний сегмент пути


# Безвредный шум ffmpeg: попадал в last_error и захламлял /status.
# «Thread message queue blocking» — известное предупреждение image-входа
# (мы уже держим thread_queue_size 1024, дальше порога не растёт);
# «frame= ... size= ... time=» — обычные строки прогресса, а не ошибки;
# «deprecated pixel format» — безвредное предупреждение swscaler у
# image-входа: оно писалось в last_error всех эфиров и заглушало
# реальные ошибки в /status.
_FFMPEG_NOISE_RE = re.compile(
    r"Thread message queue blocking"
    r"|^\s*frame=\s*\d+.*size=\s*\d+.*time="
    r"|^\s*size=\s*\d+\s*time="
    r"|deprecated pixel format used"
    # FLV-muxer не умеет писать filesize/duration в незавершённый RTMP-поток —
    # это норма для live; предупреждение висит в last_error всех эфиров.
    r"|Failed to update header with correct (?:filesize|duration)"
    # HLS-источники (vkplay и др.): смена ID3-метаданных в аудио-потоке не
    # поддерживается декодером — безвредно, звук идёт мимо метаданных.
    r"|Changing ID3 metadata.*not implemented"
    # Live-HLS: сегменты постоянно истекают из плейлиста, ffmpeg перепрыгивает
    # их и перевычисляет timestamp-offset аудиопотока — рутина работающего
    # эфира, идёт парой «skipping N segments ahead» + «timestamp discontinuity».
    r"|skipping \d+ segments ahead, expired from playlists"
    r"|timestamp discontinuity \(stream id=\d+\)"
    # Строки-повторы ffmpeg («Last message repeated N times») — отсылка к
    # предыдущей строке, а не самостоятельное сообщение.
    r"|^Last message repeated \d+ times?$"
    # Финальная сводка tee/flv при падении процесса: «Nothing was written into
    # output file...» — следствие, а не причина; настоящая ошибка строкой выше
    # («Error opening output files: ...», «Connection timed out»). Фильтр,
    # чтобы /status показывал причину, а не малополезную сводку.
    r"|Nothing was written into output file"
    # Финальный шум убитого рестартом процесса: ffmpeg не успевает дописать
    # trailer/закрыть сокет — «Error writing trailer: End of file/Broken pipe»,
    # «Error closing file: Broken pipe», «All tee outputs failed». Иногда
    # попадают ПОСЛЕ маркера новой сессии (гонка: старый процесс умирал во
    # время спавна нового) и висели в last_error всех эфиров при живых
    # потоках. Реальный сбой эти строки не скрывают: процесс при «All tee
    # outputs failed» завершается, и watchdog рестартует группу с уведомлением.
    r"|Error (?:writing trailer|closing file): (?:End of file|Broken pipe)"
    r"|All tee outputs failed"
    # Маркер сессии, который мы пишем в лог при каждом спавне.
    r"|=== ffmpeg session started ==="
)

# last_error ищет только в текущей сессии: строки до маркера — от прошлой
# сессии (например, финальные сообщения убитого рестартом процесса) и не
# должны показываться в /status после рестарта.
_SESSION_MARKER = "=== ffmpeg session started ==="


def _trim_log_tail(path: str, keep_bytes: int) -> None:
    """Оставить в логе только хвост keep_bytes (перед новым спавном).

    В отличие от truncate_log_if_large (лимит мегабайт для диска), это
    семантическая обрезка: ошибки прошлой сессии не должны переживать
    рестарт — watchdog и /status смотрят на свежий хвост лога.
    """
    try:
        size = os.path.getsize(path)
        if size <= keep_bytes:
            return
        with open(path, "rb") as fh:
            fh.seek(size - keep_bytes)
            fh.readline()  # оборвать по началу строки
            tail = fh.read()
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(tail)
        os.replace(tmp, path)
    except OSError:
        pass  # лог — вспомогательный файл, не мешаем спавну


def _read_file_bytes(path: str) -> bytes:
    """Прочитать файл целиком (для отдачи обложек плейлистов из control API)."""
    with open(path, "rb") as fh:
        return fh.read()


class FFmpegProcess:
    """Один запущенный ffmpeg: один источник -> одна RTMP-цель.

    Помним правило «один источник на один ключ»: на каждую цель
    запускается свой процесс. Stderr пишется в лог-файл (data/logs/<имя>.log) —
    и ждём завершения процесса без PIPE, что надёжнее.
    """

    def __init__(self, name: str, args: list[str], log_path: str) -> None:
        self.name = name
        self.args = args
        self.log_path = log_path
        self.proc: asyncio.subprocess.Process | None = None
        self.started_at: float | None = None
        self.restarts = 0
        self.stop_requested = False
        self.crashed = False
        self._log_fh: typing.IO[bytes] | None = None
        self.spawn_pid: int | None = None
        self._exit_code: int | None = None
        # mtime-кэш хвоста лога: /status и watchdog читают last_error каждый тик,
        # а файл ffmpeg дописывает нечасто — незачем читать его чаще, чем он меняется
        self._last_error_cache: tuple[float, str] | None = None

    async def spawn(self) -> None:
        self.stop_requested = False
        self._exit_code = None
        log.info("[%s] запускаю ffmpeg", self.name)
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        # хвост прошлой сессии (200 КБ) оставляем для диагностики, но старые
        # ошибки не должны переживать рестарт: watchdog детектит «continuing
        # with N/M slaves» по свежему хвосту — не обрезав лог, получили бы
        # ложный рестарт на строке умершей сессии, а /status показывал бы
        # ошибку, которой больше нет
        _trim_log_tail(self.log_path, 200 * 1024)
        self._last_error_cache = None
        # Маркер сессии: last_error не смотрит в лог выше этой строки, чтобы
        # финальные сообщения прошлой сессии (например, «Nothing was written
        # into output file» убитого рестартом процесса) не висели в /status
        # до первой содержательной строки новой сессии.
        with open(self.log_path, "ab") as fh:
            fh.write(f"{_SESSION_MARKER}\n".encode())
        self._log_fh = open(self.log_path, "ab")
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *self.args,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=self._log_fh,
                # Windows: ffmpeg — консольное приложение, без флага каждый
                # спавн/рестарт открывает лишнее окно терминала
                **popen_flags(),
            )
        except BaseException:
            # не оставляем дескриптор открытым, если процесс не стартовал
            self._log_fh.close()
            self._log_fh = None
            raise
        self.started_at = time.monotonic()
        self.spawn_pid = self.proc.pid if self.proc else None

    @property
    def last_error(self) -> str:
        """Последняя содержательная строка лога ffmpeg (для показа в /status).

        mtime-кэш: повторное чтение только если файл изменился —
        status()/watchdog дергают это свойство каждые несколько секунд.
        Шум вроде «Thread message queue blocking» пропускается: это
        известное безвредное предупреждение image-входа (мы сами держим
        thread_queue_size 1024), но оно писалось в last_error каждую
        секунду и захламляло /status.
        """
        try:
            mtime = os.path.getmtime(self.log_path)
        except OSError:
            return ""
        cached = self._last_error_cache
        if cached is not None and cached[0] == mtime:
            return cached[1]
        try:
            with open(self.log_path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                fh.seek(max(0, size - 4000))
                lines = fh.read().decode("utf-8", errors="replace").strip().splitlines()
            # только текущая сессия: всё до маркера спавна — прошлые сессии.
            # Берём ПОСЛЕДНИЙ маркер в окне: при частых рестартах (волна
            # деградации RTMP) окно в 4000 байт может содержать несколько
            # маркеров, и поиск ПЕРВОГО подмешивал ошибки промежуточных
            # упавших сессий в last_error живого потока (наблюдено в /status:
            # «Error while filtering: Connection timed out» у running-цели,
            # хотя текущая сессия чистая).
            marker_idx = [i for i, line in enumerate(lines) if _SESSION_MARKER in line]
            if marker_idx:
                lines = lines[marker_idx[-1] + 1 :]
            value = ""
            for line in reversed(lines):
                text = line.strip()
                if not text:
                    continue
                if _FFMPEG_NOISE_RE.search(text):
                    continue
                value = text[-300:]
                break
        except OSError:
            return ""
        self._last_error_cache = (mtime, value)
        return value

    def is_running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def memory_mb(self) -> float | None:
        """RSS процесса в МБ по /proc/<pid>/statm (Linux) или None.

        Для memory-guard'а watchdog: tee-мультиплексор буферизует в отвалившийся
        RTMP-эфир (сокет CLOSE-WAIT) — процесс жив, но память неограниченно растёт.
        """
        pid = self.proc.pid if self.proc is not None else None
        if pid is None:
            return None
        try:
            with open(f"/proc/{pid}/statm", encoding="ascii") as fh:
                resident_pages = int(fh.read().split()[1])
        except (OSError, IndexError, ValueError):
            return None
        # SC_PAGE_SIZE существует только на Unix; /proc там же — ветка Linux-only
        page_kb = os.sysconf("SC_PAGE_SIZE") // 1024  # type: ignore[attr-defined]
        return round(resident_pages * page_kb / 1024, 1)

    @property
    def returncode(self) -> int | None:
        if self.proc is not None and self.proc.returncode is not None:
            return self.proc.returncode
        if self.proc is not None:
            return None
        return self._exit_code

    def uptime(self) -> int:
        if self.started_at and self.is_running():
            return int(time.monotonic() - self.started_at)
        return 0

    async def stop(self, timeout: float = 8.0) -> None:
        self.stop_requested = True
        if not self.is_running():
            return
        assert self.proc
        try:
            self.proc.terminate()
            await asyncio.wait_for(self.proc.wait(), timeout)
        except TimeoutError:
            self.proc.kill()
            await self.proc.wait()
        if self.spawn_pid:
            # taskkill до секунды — не блокируем loop, который ждёт uvicorn/watchdog
            await kill_process_tree_async(self.spawn_pid)
        log.info("[%s] ffmpeg остановлен", self.name)

    async def release(self) -> None:
        """Дождаться asyncio-transport и закрыть лог (важно на Windows Proactor)."""
        if self.proc is not None:
            await self.proc.wait()
            self._exit_code = self.proc.returncode
            if os.name == "nt":
                await asyncio.sleep(0)
            self.proc = None
        self.cleanup()

    def cleanup(self) -> None:
        if self.proc is not None and self.proc.returncode is not None:
            self._exit_code = self.proc.returncode
        self.proc = None
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
            self._log_fh = None


class StreamerWorker:
    """Все ffmpeg-процессы + контрольный HTTP API + автоперезапуск упавших."""

    def __init__(self, cfg: WorkerConfig) -> None:
        cfg.validate()
        self.cfg = cfg
        self.store = TargetStore(os.path.join(cfg.data_dir, "targets.json"))
        self.processes: dict[str, FFmpegProcess] = {}
        self.notifier = Notifier(cfg.bot_token, cfg.admin_ids)
        self.source = self._load_source() or cfg.radio_url
        # runtime-настройки (кнопки бота/сайта) поверх .env: файл переживает рестарты
        apply_runtime_settings(cfg)
        # энкодер видеодорожки: "auto" разрешается в _resolve_encoder (детект GPU)
        self.video_encoder = cfg.video_encoder or "libx264"
        # сеть из конструктора убрана: probe_radio_url блокирует до 36 с,
        # проверка источника идёт в run_worker/run_local после старта loop
        self._started_at = time.monotonic()
        self._last_spawn: dict[str, float] = {}
        self._backoff: dict[str, float] = {}
        self._data_mtimes_snapshot = self._current_data_mtimes()
        self._fanout_names: tuple[str, ...] | None = None
        self._cover_cache: tuple[float, tuple[str, str, str | None]] | None = None
        self._image_size_cache: dict[str, tuple[float, float, tuple[int, int] | None]] = {}
        self._resources_cache: tuple[float, dict[str, Any]] | None = None
        # журнал событий: падения/ротации/смены станций — история для /events
        self.events = EventLog(cfg.data_dir)
        # Failover источника: primary — последний источник, выбранный вручную
        # (или стартовый), failover_url — станция, на которую ушли при его смерти.
        self._failover_primary = self.source
        self._failover_url = ""  # непусто = сейчас стримим резерв
        self._failover_ok_streak = 0

    def _resolved_cover(self, *, ttl: float = 5.0, source: str = "") -> tuple[str, str, str | None]:
        """resolve_video_cover с TTL-кэшем: /health и /metrics дёргают его часто,
        а тот сканирует data/art и станции — незачем делать это на каждый запрос.

        source переопределяет источник для обложки (у цели может быть своя станция);
        общий TTL-кэш используется только для источника воркера, у цели со своей
        станцией resolve вызывается всегда (обложка может отличаться).
        """
        src = source or self.source
        cached = self._cover_cache
        now = time.monotonic()
        if cached is not None and now - cached[0] < ttl and not source:
            return cached[1]
        # обложка плейлиста: cover.jpg из папки плейлиста приоритетнее
        # station-арта (у плейлиста нет станции); если cover нет — VIDEO_IMAGE
        value_playlist = self._playlist_cover_image() if (source or self.source) == self.source or not source else ""
        if parse_playlist_source(src) and value_playlist:
            return "image", value_playlist, None
        value = resolve_video_cover(
            src,
            self.cfg.data_dir,
            cfg_video_mode=self.cfg.video_mode,
            cfg_video_image=self.cfg.video_image,
        )
        if not source:
            self._cover_cache = (now, value)
        return value

    def _playlist_source_for_ffmpeg(self, url: str) -> str:
        """playlist:<id> → fileloop:<склеенный mp3> или filelist:<concat-файл>
        (или url, если не плейлист).

        Предпочтительна предсклейка в один mp3: на ffmpeg 6.1.1 -stream_loop +
        concat demuxer падает на границе цикла и стрим идёт без звука.
        """
        pid = parse_playlist_source(url)
        if not pid:
            return url
        pl = load_playlist(self.cfg.data_dir, pid)
        if not pl:
            log.warning("Плейлист %s исчез — оставляю источник как есть", pid)
            return url
        try:
            merged = build_merged_audio(pl, self.cfg.data_dir, self.cfg.ffmpeg_bin)
            if merged:
                return "fileloop:" + merged
        except Exception:
            log.exception("Склейка плейлиста %s не удалась — откат на concat-файл", pid)
        try:
            return "filelist:" + build_concat_file(pl, self.cfg.data_dir)
        except ValueError as exc:
            log.error("Concat для плейлиста %s не собран: %s", pid, exc)
            return url

    def _playlist_cover_image(self) -> str:
        """Для источника-плейлиста: cover.jpg из папки плейлиста (или "")."""
        pid = parse_playlist_source(self.source)
        return playlist_cover(self.cfg.data_dir, pid) if pid else ""

    def _resources(self, *, ttl: float = 5.0) -> dict[str, Any]:
        """Ресурсы хоста (CPU/RAM/диск/GPU) с TTL-кэшем: /status и /health
        дёргаются часто, а nvidia-smi и скан диска — не бесплатные."""
        cached = self._resources_cache
        now = time.monotonic()
        if cached is not None and now - cached[0] < ttl:
            return cached[1]
        value = collect_resources(self.cfg.data_dir)
        self._resources_cache = (now, value)
        return value

    def _enabled_targets(self) -> list[Target]:
        return [t for t in self.store.all() if t.enabled]

    def _ensure_source_available(self) -> None:
        # плейлист — локальные файлы, сеть не нужна; достаточно что он существует
        if parse_playlist_source(self.source):
            return
        ok, detail = probe_radio_url(self.source)
        if ok:
            return
        fallback = (self.cfg.radio_url or "").strip() or default_station().url
        log.warning(
            "Источник %s недоступен (%s) — переключаюсь на %s",
            self.source,
            detail,
            fallback,
        )
        self.source = fallback
        self._save_source(fallback)
        st = station_for_source(fallback) or default_station()
        self._save_source_station(st.id)

    async def _ensure_source_available_async(self) -> None:
        """probe_radio_url блокирует до 36 с (3 попытки × timeout) — не в event loop."""
        # плейлист — локальные файлы: probe радио не нужен, проверяем существование
        pid = parse_playlist_source(self.source)
        if pid:
            if load_playlist(self.cfg.data_dir, pid):
                return
            log.warning("Плейлист %s не найден — переключаюсь на радио по умолчанию", pid)
            self.source = (self.cfg.radio_url or "").strip() or default_station().url
            self._save_source(self.source)
            self._save_source_station(default_station().id)
            return
        ok, detail = await asyncio.to_thread(probe_radio_url, self.source)
        if ok:
            return
        fallback = (self.cfg.radio_url or "").strip() or default_station().url
        log.warning(
            "Источник %s недоступен (%s) — переключаюсь на %s",
            self.source,
            detail,
            fallback,
        )
        record(self.events, "fallback", f"{self.source} → {fallback} ({detail})")
        self.source = fallback
        self._save_source(fallback)
        st = station_for_source(fallback) or default_station()
        self._save_source_station(st.id)

    async def _resolve_encoder(self) -> None:
        """VIDEO_ENCODER=auto → автоопределение аппаратного энкодера.

        Детект запускает `ffmpeg -encoders` и пробный encode (subprocess) —
        только вне event loop.
        """
        requested = (self.cfg.video_encoder or "").strip()
        if requested.lower() != "auto":
            self.video_encoder = requested or "libx264"
            return
        available = await asyncio.to_thread(detect_encoders, self.cfg.ffmpeg_bin)

        def probe(encoder: str) -> bool:
            # список -encoders может значить nvenc/qsv без видеокарты — проверяем прогоном
            return probe_encoder_works(self.cfg.ffmpeg_bin, encoder)

        self.video_encoder = await asyncio.to_thread(resolve_video_encoder, "auto", available, probe=probe)
        log.info(
            "VIDEO_ENCODER=auto → выбран %s (доступны: %s)",
            self.video_encoder,
            ", ".join(available) or "нет данных",
        )

    def _encode_kwargs_for(self, targets: list[Target]) -> dict[str, Any]:
        """kwargs энкода для группы целей: конфигурация берётся от первой.

        Пресет цели перекрывает size/fps/bitrate из глобальных настроек;
        цель со своим source даёт группе отдельный источник радио.
        """
        head = targets[0]
        # source="" = источник воркера (идёт через TTL-кэш);
        # непустой head.source = своя станция цели (resolve без кэша)
        video_mode, video_image, _cover_id = self._resolved_cover(source=head.source)
        prescaled = False
        if video_mode == "image" and video_image:
            wh = probe_image_size_cached(
                self.cfg.ffmpeg_bin,
                video_image,
                self._image_size_cache,
            )
            if wh:
                vw, vh = (int(x) for x in self.cfg.video_size.lower().split("x", 1))
                prescaled = wh == (vw, vh)
        from .presets import preset_params

        size, fps, bitrate = preset_params(
            head.preset,
            size=self.cfg.video_size,
            fps=self.cfg.video_fps,
            bitrate=self.cfg.video_bitrate,
        )
        return {
            "source_url": head.source or self.source,
            "video_mode": video_mode,
            "video_image": video_image,
            "video_image_prescaled": prescaled,
            "video_size": size,
            "video_fps": fps,
            "video_bitrate": bitrate,
            "audio_aac_bitrate": self.cfg.audio_aac_bitrate,
            "audio_loudnorm": self.cfg.audio_loudnorm,
            "ffmpeg_threads": self.cfg.ffmpeg_threads,
            "video_encoder": self.video_encoder,
        }

    def _ffmpeg_encode_kwargs(self) -> dict[str, Any]:
        """Совместимость: общие настройки (без пресетов) — для тестов и metrics."""
        return self._encode_kwargs_for([Target(name="", url="", source="", preset="")]) | {"source_url": self.source}

    async def _ffmpeg_encode_kwargs_async(self, targets: list[Target] | None = None) -> dict[str, Any]:
        """Синхронный вариант с ffprobe/сканом обложек вне event loop.

        probe_image_size_cached при промахе кэша зовёт ffprobe (до 10 с),
        а resolve_video_cover сканирует art/ и каталог станций — спавн из
        watchdog/control API не должен подвешивать uvicorn на это время.
        """
        group = targets or [Target(name="", url="", source="", preset="")]
        head = group[0]
        # source="" = источник воркера (идёт через TTL-кэш);
        # непустой head.source = своя станция цели (resolve без кэша)
        source = head.source or self.source
        video_mode, video_image, _cover_id = await asyncio.to_thread(self._resolved_cover, source=head.source)
        prescaled = False
        if video_mode == "image" and video_image:
            wh = await asyncio.to_thread(
                probe_image_size_cached,
                self.cfg.ffmpeg_bin,
                video_image,
                self._image_size_cache,
            )
            if wh:
                vw, vh = (int(x) for x in self.cfg.video_size.lower().split("x", 1))
                prescaled = wh == (vw, vh)
        # плейлист как источник: собираем concat-файл (вне event loop — диск)
        if parse_playlist_source(source):
            source = await asyncio.to_thread(self._playlist_source_for_ffmpeg, source)
        from .presets import preset_params

        size, fps, bitrate = preset_params(
            head.preset,
            size=self.cfg.video_size,
            fps=self.cfg.video_fps,
            bitrate=self.cfg.video_bitrate,
        )
        return {
            "source_url": source,
            "video_mode": video_mode,
            "video_image": video_image,
            "video_image_prescaled": prescaled,
            "video_size": size,
            "video_fps": fps,
            "video_bitrate": bitrate,
            "audio_aac_bitrate": self.cfg.audio_aac_bitrate,
            "audio_loudnorm": self.cfg.audio_loudnorm,
            "ffmpeg_threads": self.cfg.ffmpeg_threads,
            "video_encoder": self.video_encoder,
        }

    async def _dissolve_fanout(self) -> None:
        if not self._fanout_names:
            return
        names = self._fanout_names
        self._fanout_names = None
        proc = self.processes.get(names[0]) if names else None
        for n in names:
            self.processes.pop(n, None)
        if proc:
            await proc.stop()
            await proc.release()

    async def _stop_all_stream_procs(self) -> None:
        """Снять fanout и все per-target ffmpeg (без дубля kill на один процесс)."""
        self._fanout_names = None
        seen: set[int] = set()
        for name in list(self.processes.keys()):
            proc = self.processes.pop(name, None)
            if proc is None or id(proc) in seen:
                continue
            seen.add(id(proc))
            if proc.is_running():
                await proc.stop()
            await proc.release()

    async def _sync_enabled_streams(self, *, force: bool = False) -> None:
        """Группы целей с одинаковой конфигурацией едут одним ffmpeg (tee).

        Цель отличается от других, если у неё свой preset или свой source:
        такие цели получают отдельный процесс. Остальные — общий fanout.
        """
        enabled = self._enabled_targets()
        for t in self.store.all():
            if not t.enabled and t.name in self.processes:
                proc = self.processes.pop(t.name, None)
                if proc and proc.is_running():
                    await proc.stop()
                if proc:
                    await proc.release()

        if not enabled:
            await self._stop_all_stream_procs()
            return

        want = self._stream_groups(enabled)
        if not force and self._groups_match(want):
            return
        await self._stop_all_stream_procs()
        for group in want:
            for t in group:
                await kill_orphan_ffmpeg_publishers_async(t.url)
            if len(group) >= 2:
                await self._spawn_fanout(group)
            else:
                await self._spawn(group[0])

    # ---------- группы целей для спавна ----------

    @staticmethod
    def _stream_groups(enabled: list[Target]) -> list[list[Target]]:
        """Разбить включённые цели на группы: одна конфигурация = один ffmpeg.

        Ключ группы: (preset, source). Порядок — как в targets.json,
        чтобы группы были стабильны между тиками watchdog.
        """
        groups: dict[tuple[str, str], list[Target]] = {}
        for t in enabled:
            groups.setdefault((t.preset or "", t.source or ""), []).append(t)
        return list(groups.values())

    def _groups_match(self, want: list[list[Target]]) -> bool:
        """Текущие процессы соответствуют желаемым группам (без пересоздания)."""
        current: dict[tuple[str, str], list[str]] = {}
        for group in want:
            key = (group[0].preset or "", group[0].source or "")
            current[key] = [t.name for t in group]
        seen: set[int] = set()
        # каждый живой процесс должен совпадать с одной из желаемых групп
        for names in current.values():
            proc = self.processes.get(names[0])
            if proc is None or not proc.is_running() or proc.stop_requested:
                return False
            seen.add(id(proc))
            for n in names[1:]:
                if self.processes.get(n) is not proc:
                    return False
        # и не должно быть лишних живых процессов стримов
        for name, proc in self.processes.items():
            if id(proc) in seen:
                continue
            if proc.is_running() and not proc.stop_requested and name != "fanout":
                return False
        return True

    async def _spawn_fanout(
        self,
        targets: list[Target],
        *,
        prev_restarts: int | None = None,
        prev_crashed: bool | None = None,
    ) -> None:
        if len(targets) < 2:
            raise ValueError("fanout: нужно минимум 2 цели")
        # счётчик рестартов и флаг сбоя наследуются, как в _spawn: иначе
        # watchdog-рестарт fanout каждый раз обнулял статистику.
        # Явные prev_* из watchdog приоритетны: к моменту вызова старые
        # процессы уже сняты с self.processes (pop до spawn) и максимум
        # по словарю всегда давал 0.
        if prev_restarts is None:
            prev_restarts = max((p.restarts for p in self.processes.values() if p), default=0)
        if prev_crashed is None:
            prev_crashed = any(p.crashed for p in self.processes.values() if p)
        killed = 0
        for t in targets:
            killed += await kill_orphan_ffmpeg_publishers_async(t.url)
        if killed:
            log.info("fanout: снял лишние ffmpeg (%s), жду освобождения RTMP", killed)
            await asyncio.sleep(1.0)
        names = tuple(sorted(t.name for t in targets))
        urls = [t.url for t in targets]
        log_dir = os.path.join(self.cfg.data_dir, "logs")
        removed = prune_logs_by_age(log_dir, self.cfg.log_max_age_days)
        if removed:
            log.info("fanout: ротация логов по возрасту: %s", ", ".join(removed))
        log_path = os.path.join(log_dir, "_fanout.log")
        truncate_log_if_large(log_path, self.cfg.log_max_mb * 1024 * 1024)
        args = [
            self.cfg.ffmpeg_bin,
            *build_args(**(await self._ffmpeg_encode_kwargs_async(targets)), tee_urls=urls),
        ]
        proc = FFmpegProcess("fanout", args, log_path)
        proc.restarts = prev_restarts
        proc.crashed = prev_crashed
        try:
            await proc.spawn()
        except FileNotFoundError as exc:
            raise ValueError(
                f"ffmpeg не найден ({self.cfg.ffmpeg_bin}). Установите его или задайте FFMPEG_BIN."
            ) from exc
        self._fanout_names = names
        now = time.monotonic()
        for n in names:
            self.processes[n] = proc
            self._last_spawn[n] = now
            self._backoff.pop(n, None)
        log.info("fanout: один ffmpeg → %s", ", ".join(names))

    # ---------- отслеживание ручных правок data/ ----------

    def _targets_path(self) -> str:
        return os.path.join(self.cfg.data_dir, "targets.json")

    def _current_data_mtimes(self) -> tuple[float | None, float | None]:
        return file_mtime(self._targets_path()), file_mtime(self._source_path)

    def _sync_data_mtimes(self) -> None:
        self._data_mtimes_snapshot = self._current_data_mtimes()

    async def watch_station_probe(self) -> None:
        """Периодический smoke-test каталога (STATION_PROBE_INTERVAL_HOURS)."""
        interval_h = self.cfg.station_probe_interval_hours
        if interval_h <= 0:
            return
        interval = max(3600.0, interval_h * 3600.0)
        await asyncio.sleep(min(300.0, interval * 0.1))  # не долбить сразу после старта
        while True:
            try:
                result = await self.probe_stations_catalog()
                rows = result.get("stations", [])
                failed = [str(row.get("id")) for row in rows if not row.get("ok") and not row.get("inconclusive")]
                extra = f"; недоступны: {', '.join(failed)}" if failed else ""
                log.info(
                    "Автопроверка станций: %s/%s доступны%s",
                    len(rows) - result.get("failures", 0),
                    len(rows),
                    extra,
                )
                record(
                    self.events,
                    "probe_result",
                    f"{len(rows) - result.get('failures', 0)}/{len(rows)} доступны{extra}",
                )
            except Exception:  # noqa: BLE001
                log.exception("Ошибка автопроверки станций")
            await asyncio.sleep(interval)

    async def watch_failover(self) -> None:
        """Failover источника: периодический probe, уход на резерв, возврат домой.

        Схема: пока FAILOVER_PROBE_INTERVAL > 0, раз в интервал проверяем
        текущий источник. Если стримим primary и он умер — переходим на живую
        станцию каталога (первая из health-порядка). Если стримим резерв и
        primary ответил FAILOVER_RETURN_SUCCESSES раз подряд — возвращаемся.
        """
        interval = float(self.cfg.failover_probe_interval)
        if interval <= 0:
            return
        await asyncio.sleep(min(60.0, interval))  # дать стриму подняться
        while True:
            try:
                await self._failover_tick()
            except Exception:  # noqa: BLE001
                log.exception("Ошибка в failover-цикле")
            await asyncio.sleep(max(30.0, interval))

    async def _pick_fallback(self) -> str:
        """Живая станция каталога для резерва: health-порядок, исключая текущий URL.

        Дефолтная станция (cfg.radio_url / Radio Paradise) — последний шанс,
        но тоже с probe: уходить вслепую на непроверенный URL нельзя.
        """
        current = (self.source or "").strip()
        candidates = [st.url for st in effective_catalog_stations(data_dir=self.cfg.data_dir)]
        last_resort = (self.cfg.radio_url or "").strip() or default_station().url
        if last_resort and last_resort not in candidates:
            candidates.append(last_resort)
        for url in candidates:
            if url == current or url == self._failover_url:
                continue
            ok, _ = await asyncio.to_thread(probe_radio_url, url, timeout=self.cfg.failover_probe_timeout)
            if ok:
                return url
        return ""

    async def _failover_tick(self) -> None:
        primary = self._failover_primary or self.source
        if not primary:
            return
        # плейлист как источник: failover не нужен — сеть не участвует
        if parse_playlist_source(primary):
            return
        ok, detail = await asyncio.to_thread(probe_radio_url, primary, timeout=self.cfg.failover_probe_timeout)
        if self._failover_url:
            # стримим резерв: следим за primary — N успехов подряд → возврат
            if ok:
                self._failover_ok_streak += 1
                if self._failover_ok_streak >= self.cfg.failover_return_successes:
                    log.info("Failover: primary %s вернулся — возвращаюсь", mask_url(primary))
                    self._failover_url = ""
                    self._failover_ok_streak = 0
                    record(self.events, "failover_return", f"→ {mask_url(primary)}")
                    self.notifier.notify(
                        "fo:ret",
                        f"🔄 Источник восстановился — возвращаюсь на <b>{mask_url(primary)}</b>.",
                    )
                    await self._apply_failover_source(primary)
                return
            self._failover_ok_streak = 0
            return
        if ok:
            return
        # primary умер: выбираем живой резерв и уходим
        log.warning("Failover: primary %s недоступен (%s)", mask_url(primary), detail)
        fallback = await self._pick_fallback()
        if not fallback or fallback == primary:
            log.warning("Failover: живого резерва не нашлось — остаюсь на месте")
            return
        self._failover_url = fallback
        self._failover_ok_streak = 0
        record(self.events, "failover", f"{mask_url(primary)} → {mask_url(fallback)} ({detail})")
        self.notifier.notify(
            "fo:out",
            f"🔴 Источник <b>{mask_url(primary)}</b> недоступен ({detail}). "
            f"Временно перешёл на <b>{mask_url(fallback)}</b>.",
        )
        await self._apply_failover_source(fallback)

    async def _apply_failover_source(self, url: str) -> None:
        """Сменить источник без сброса failover-состояния (в отличие от set_source)."""
        self.source = url
        self._save_source(url)
        st = station_for_source(url)
        self._save_source_station(st.id if st else "")
        self._cover_cache = None
        await self._sync_enabled_streams(force=True)

    async def watch_data_files(self) -> None:
        """При WATCH_DATA_FILES=1 перечитывает targets/source после правок на диске."""
        while True:
            await asyncio.sleep(max(2.0, self.cfg.watch_data_interval))
            if not self.cfg.watch_data_files:
                continue
            try:
                if self._current_data_mtimes() != self._data_mtimes_snapshot:
                    log.info("Обнаружены изменения в data/, вызываю reload…")
                    await self.reload_from_disk()
            except Exception:  # noqa: BLE001
                log.exception("Ошибка в watch_data_files")

    # ---------- сохранение выбранного источника ----------

    @property
    def _source_path(self) -> str:
        return os.path.join(self.cfg.data_dir, "source.txt")

    def _load_source(self) -> str:
        """Источник, выбранный через /source, переживает перезапуск воркера."""
        try:
            with open(self._source_path, encoding="utf-8") as fh:
                return fh.read().strip()
        except OSError:
            return ""

    def _save_source(self, url: str) -> None:
        directory = os.path.dirname(self._source_path)
        try:
            if directory:
                os.makedirs(directory, exist_ok=True)
            with open(self._source_path, "w", encoding="utf-8") as fh:
                fh.write(url)
        except OSError:
            log.warning("Не удалось сохранить источник в %s", self._source_path)

    @property
    def _source_station_path(self) -> str:
        return os.path.join(self.cfg.data_dir, "source_station.txt")

    def _save_source_station(self, station_id: str) -> None:
        try:
            os.makedirs(self.cfg.data_dir, exist_ok=True)
            with open(self._source_station_path, "w", encoding="utf-8") as fh:
                fh.write(station_id.strip())
        except OSError:
            log.warning("Не удалось сохранить source_station в %s", self._source_station_path)

    # ---------- управление стримами ----------

    async def seed_from_env(self) -> list[str]:
        """Добавляет цели из SEED_TARGETS, если их ещё нет в хранилище.

        Цели создаются включёнными только при AUTO_START=1 — иначе AUTO_START=0
        не работал бы: watchdog сам поднимал бы любую включённую цель.
        """
        added: list[str] = []
        for name, url in parse_seed(self.cfg.seed_targets):
            if self.store.get(name) is None:
                self.store.upsert(name, url, enabled=self.cfg.auto_start)
                added.append(name)
        return added

    async def autostart(self) -> None:
        added = await self.seed_from_env()
        if added:
            log.info("Добавлены цели из SEED_TARGETS: %s", ", ".join(added))
        if not self.cfg.auto_start:
            return
        await self._sync_enabled_streams(force=True)
        self._sync_data_mtimes()

    async def _spawn(self, target: Target) -> None:
        old = self.processes.get(target.name)
        # счётчики рестартов и флаг сбоя наследуются новым процессом:
        # иначе /status всегда показывал 0 рестартов, а «поток стабилен»
        # после сбоя никогда не отправлялось (новый процесс всегда «свежий»)
        prev_restarts = old.restarts if old else 0
        prev_crashed = old.crashed if old else False
        if old:
            if old.is_running():
                await old.stop()
            else:
                # getattr: заглушки FFmpegProcess в тестах могут не иметь spawn_pid
                spawn_pid = getattr(old, "spawn_pid", None)
                if spawn_pid:
                    await kill_process_tree_async(spawn_pid)
            await old.release()
        # ротация: разросшийся лог прошлой сессии обрезаем до хвоста (LOG_MAX_MB),
        # логи старше LOG_MAX_AGE_DAYS дней удаляем
        removed = prune_logs_by_age(os.path.join(self.cfg.data_dir, "logs"), self.cfg.log_max_age_days)
        if removed:
            log.info("[%s] ротация логов по возрасту: %s", target.name, ", ".join(removed))
        truncate_log_if_large(
            os.path.join(self.cfg.data_dir, "logs", f"{target.name}.log"),
            self.cfg.log_max_mb * 1024 * 1024,
        )
        # scoop-shim на Windows: «мёртвый» asyncio-процесс, живой ffmpeg — дубли ломают картинку в Telegram
        killed = 0
        if not (old and old.is_running()):
            killed = await kill_orphan_ffmpeg_publishers_async(target.url)
        # Telegram держит ingest ещё секунду после обрыва/-10053 или снятия зомби-ffmpeg.
        if killed or (old is not None and not old.is_running()):
            if killed:
                log.info("[%s] снял лишние ffmpeg (%s), жду освобождения RTMP", target.name, killed)
            await asyncio.sleep(1.0)
        # fanout растворяем только если цель в нём была: иначе одиночный спавн
        # чужой группы (vkplay со своим источником) сносит fanout hizhina+zametki
        if self._fanout_names and target.name in self._fanout_names:
            await self._stop_all_stream_procs()
        args = [
            self.cfg.ffmpeg_bin,
            *build_args(**(await self._ffmpeg_encode_kwargs_async([target])), target_url=target.url),
        ]
        proc = FFmpegProcess(
            target.name,
            args,
            os.path.join(self.cfg.data_dir, "logs", f"{target.name}.log"),
        )
        proc.restarts = prev_restarts
        proc.crashed = prev_crashed
        try:
            await proc.spawn()
        except FileNotFoundError as exc:
            raise ValueError(
                f"ffmpeg не найден ({self.cfg.ffmpeg_bin}). Установите его или задайте FFMPEG_BIN."
            ) from exc
        self.processes[target.name] = proc
        self._last_spawn[target.name] = time.monotonic()
        self._backoff.pop(target.name, None)

    def _is_running(self, name: str) -> bool:
        proc = self.processes.get(name)
        return bool(proc and proc.is_running() and not proc.stop_requested)

    async def start(self, name: str | None = None) -> dict[str, Any]:
        """Запустить все цели или одну конкретную.

        Уже идущие цели не трогаем: /play на работающем эфире не должен
        обрывать соединение и перезапускать ffmpeg без причины.
        """
        if name is None:
            for target in self.store.all():
                self.store.set_enabled(target.name, True)
            await self._sync_enabled_streams(force=False)
            self._sync_data_mtimes()
            record(self.events, "start_all")
            return self.status()
        self._validate_name(name)
        self._get_or_raise(name)
        self.store.set_enabled(name, True)
        enabled = self._enabled_targets()
        need_fanout = self.cfg.ffmpeg_fanout and len(enabled) >= 2
        await self._sync_enabled_streams(force=need_fanout)
        self._sync_data_mtimes()
        record(self.events, "start_one", name=name)
        return self.status()

    async def stop(self, name: str | None = None) -> dict[str, Any]:
        """Остановить все цели или одну конкретную (цель выключается)."""
        if name is None:
            for t in self.store.all():
                self.store.set_enabled(t.name, False)
            await self._dissolve_fanout()
            seen: set[int] = set()
            for proc in list(self.processes.values()):
                if id(proc) in seen:
                    continue
                seen.add(id(proc))
                await proc.stop()
                await proc.release()
            self.processes.clear()
            record(self.events, "stop_all")
        else:
            self._validate_name(name)
            self.store.set_enabled(name, False)
            if self._fanout_names and name in self._fanout_names:
                await self._stop_all_stream_procs()
                await self._sync_enabled_streams(force=True)
            else:
                stopped = self.processes.get(name)
                if stopped is not None:
                    del self.processes[name]
                    await stopped.stop()
                    await stopped.release()
            record(self.events, "stop_one", name=name)
        self._sync_data_mtimes()
        return self.status()

    async def toggle(self, name: str) -> dict[str, Any]:
        self._validate_name(name)
        target = self._get_or_raise(name)
        if target.enabled:
            return await self.stop(name)
        return await self.start(name)

    async def add_target(self, name: str, url: str) -> dict[str, Any]:
        """Добавить цель или обновить её ключ (живой стрим перезапустится)."""
        self._validate_name(name)
        self._validate_rtmp(url)
        existed = self.store.get(name)
        targets_file = os.path.join(self.cfg.data_dir, "targets.json")
        if self.cfg.backup_on_target_change and os.path.isfile(targets_file):
            try:
                backup_data_dir(self.cfg.data_dir, keep=self.cfg.backup_keep, reason=f"before-{name}")
            except OSError:
                log.warning("[%s] не удалось сделать бэкап перед изменением цели", name, exc_info=True)
        self.store.upsert(name, url, enabled=existed.enabled if existed else True)
        record(self.events, "key_rotate" if existed else "target_add", mask_url(url), name=name)
        if existed and existed.enabled:
            await self._sync_enabled_streams(force=True)
            self.notifier.notify(
                f"rotate:{name}",
                f"🔁 Ключ цели <b>{name}</b> обновлён, стрим перезапущен.",
            )
        self._sync_data_mtimes()
        return self.status()

    async def remove_target(self, name: str) -> dict[str, Any]:
        self._validate_name(name)
        self._get_or_raise(name)
        await self.stop(name)
        self.store.remove(name)
        self.processes.pop(name, None)
        record(self.events, "target_remove", name=name)
        self._sync_data_mtimes()
        return self.status()

    async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
        """Пресет качества видео для одной цели; "" — глобальные настройки.

        Идущий эфир цели перезапускается с новыми параметрами.
        """
        self._validate_name(name)
        self._get_or_raise(name)
        from .presets import validate_preset_id

        validate_preset_id(preset)
        target = self.store.get(name)
        assert target is not None
        if target.preset == preset:
            return self.status()
        self.store.set_preset(name, preset)
        record(self.events, "preset_change", preset or "глобальные настройки", name=name)
        if target.enabled:
            await self._sync_enabled_streams(force=True)
        self._sync_data_mtimes()
        return self.status()

    async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
        """Отдельный источник радио для одной цели; "" — общий источник воркера.

        http(s)-URL или id станции каталога; эфир цели перезапускается.
        """
        self._validate_name(name)
        self._get_or_raise(name)
        url = (url or "").strip()
        if url:
            from bot.stations import STATION_BY_ID

            if url in STATION_BY_ID:
                url = STATION_BY_ID[url].url
            elif not HTTP_RE.match(url):
                raise ValueError(
                    "Источник цели: http(s):// ссылка, id станции из каталога "
                    "или пустая строка (общий источник воркера)"
                )
            ok, detail = await asyncio.to_thread(probe_radio_url, url)
            if not ok:
                raise ValueError(f"Поток недоступен ({detail}). Выберите станцию из каталога 📻.")
        target = self.store.get(name)
        assert target is not None
        self.store.set_source_for(name, url)
        self._cover_cache = None
        record(
            self.events,
            "source_change",
            f"{mask_url(url) if url else 'общий источник воркера'}",
            name=name,
        )
        if target.enabled:
            await self._sync_enabled_streams(force=True)
        self._sync_data_mtimes()
        return self.status()

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        """Один источник на все цели платформы («Раздельные эфиры»).

        Платформа: tg (все *.rtmp.t.me) или other (VK Play и прочие).
        "" — вернуть цели платформы на общий источник воркера.
        Станция проверяется один раз, ffmpeg пересобирается один раз —
        в отличие от N вызовов set_target_source.
        """
        from bot.platforms import PLATFORM_OTHER, PLATFORM_TG, target_platform

        if platform not in (PLATFORM_TG, PLATFORM_OTHER):
            raise ValueError("Платформа: tg (Telegram-каналы) или other (другие платформы)")
        url = (url or "").strip()
        if url:
            from bot.stations import STATION_BY_ID

            if url in STATION_BY_ID:
                url = STATION_BY_ID[url].url
            elif not HTTP_RE.match(url):
                raise ValueError(
                    "Источник платформы: http(s):// ссылка, id станции из каталога "
                    "или пустая строка (общий источник воркера)"
                )
            ok, detail = await asyncio.to_thread(probe_radio_url, url)
            if not ok:
                raise ValueError(f"Поток недоступен ({detail}). Выберите станцию из каталога 📻.")
        names = [t.name for t in self.store.all() if target_platform(t.url) == platform]
        if not names:
            raise ValueError(f"Целей платформы «{platform}» нет — добавьте цель /add")
        for name in names:
            self.store.set_source_for(name, url)
        self._cover_cache = None
        record(self.events, "source_change", mask_url(url) if url else "общий источник воркера", name=platform)
        await self._sync_enabled_streams(force=True)
        self._sync_data_mtimes()
        return self.status()

    # ---------- runtime-настройки качества ----------

    def get_settings(self) -> dict[str, Any]:
        """Текущие настройки звука: runtime-оверлей поверх значений .env."""
        return {
            "audio_aac_bitrate": self.cfg.audio_aac_bitrate,
            "audio_loudnorm": self.cfg.audio_loudnorm,
        }

    async def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        """Обновить настройки звука: к cfg сразу (новые спавны возьмут), в файл — на диск.

        apply_to_streams=True — перезапустить идущие эфиры, чтобы битрейт/громкость
        применились не при следующем рестарте, а сейчас (как смена станции).
        """
        if audio_aac_bitrate is not None:
            validate_bitrate(audio_aac_bitrate)  # ValueError → 400 в _safe
        saved = await asyncio.to_thread(
            save_runtime_settings,
            self.cfg.data_dir,
            audio_aac_bitrate=audio_aac_bitrate,
            audio_loudnorm=audio_loudnorm,
        )
        if audio_aac_bitrate is not None:
            self.cfg.audio_aac_bitrate = saved["audio_aac_bitrate"]
        if audio_loudnorm is not None:
            self.cfg.audio_loudnorm = bool(saved["audio_loudnorm"])
        record(
            self.events,
            "settings_change",
            ", ".join(
                f"{k}={saved[k]}"
                for k in ("audio_aac_bitrate", "audio_loudnorm")
                if k in saved
            ),
        )
        if apply_to_streams:
            await self._sync_enabled_streams(force=True)
        return self.status()

    async def set_source(self, url: str) -> dict[str, Any]:
        playlist_id = parse_playlist_source(url)
        if playlist_id:
            pl = load_playlist(self.cfg.data_dir, playlist_id)
            if not pl:
                raise ValueError(f"Плейлист «{playlist_id}» не найден или пуст")
            source_value = url
        else:
            if not HTTP_RE.match(url):
                raise ValueError("Источник должен быть http(s):// ссылкой, playlist:<id> или пустой строкой")
            if is_retunefm_station_page(url):
                # сеть вне event loop: 15-секундный urllib иначе замораживает
                # watchdog и control API на всё время проверки
                stream, name = await asyncio.to_thread(resolve_retunefm_page, url)
                log.info("Retune FM → %s (%s)", name or "?", stream)
                url = stream
            ok, detail = await asyncio.to_thread(probe_radio_url, url)
            if not ok:
                raise ValueError(
                    f"Поток недоступен ({detail}). Выберите станцию из каталога 📻 "
                    "(Radio Paradise, SomaFM, Европа Плюс…)."
                )
            source_value = url
        self.source = source_value
        self._save_source(source_value)
        picked = station_for_source(url)
        self._save_source_station(picked.id if picked else "")
        self._cover_cache = None  # новая станция — новая обложка без TTL-задержки
        # ручной выбор перекрывает failover: это новый primary, резерв не нужен
        self._failover_primary = source_value
        self._failover_url = ""
        self._failover_ok_streak = 0
        record(
            self.events,
            "source_change",
            f"плейлист {playlist_id}" if playlist_id else mask_url(url),
            name="worker",
        )
        await self._sync_enabled_streams(force=True)
        self._sync_data_mtimes()
        return self.status()

    def station_health_snapshot(self) -> dict[str, Any]:
        health = load_health(self.cfg.data_dir)
        return {"ok": True, "health": health}

    def events_snapshot(self, count: int = 20) -> list[dict[str, Any]]:
        return self.events.recent(count)

    def favorites_snapshot(self) -> list[str]:
        return load_favorites(self.cfg.data_dir)

    def toggle_favorite(self, station_id: str) -> dict[str, Any]:
        ids, added = toggle_favorite(self.cfg.data_dir, station_id)
        return {"ok": True, "id": station_id, "added": added, "favorites": ids}

    async def probe_stations_catalog(self) -> dict[str, Any]:
        timeout = max(3.0, self.cfg.station_probe_timeout)
        rows, failures = await asyncio.to_thread(
            run_station_probe,
            data_dir=self.cfg.data_dir,
            timeout=timeout,
        )
        return {
            "ok": failures == 0,
            "failures": failures,
            "stations": rows,
            "health": load_health(self.cfg.data_dir),
        }

    async def reload_from_disk(self) -> dict[str, Any]:
        """Перечитать targets.json и source.txt с диска; синхронизировать ffmpeg."""
        before_urls = {t.name: t.url for t in self.store.all()}
        before_enabled = {t.name: t.enabled for t in self.store.all()}
        self.store.reload()
        new_src = self._load_source()
        source_changed = bool(new_src and new_src != self.source)
        if new_src:
            self.source = new_src
        if source_changed:
            # правка source.txt с диска — ручное действие, сбрасываем failover
            self._failover_primary = new_src
            self._failover_url = ""
            self._failover_ok_streak = 0

        known = {t.name for t in self.store.all()}
        for name in list(self.processes.keys()):
            if name not in known:
                proc = self.processes.pop(name)
                await proc.stop()
                await proc.release()
                self._backoff.pop(name, None)
                self._last_spawn.pop(name, None)

        need_sync = source_changed
        for target in self.store.all():
            if not target.enabled:
                continue
            if before_urls.get(target.name) != target.url:
                need_sync = True
            if target.name not in before_urls:
                need_sync = True
            if not before_enabled.get(target.name, True):
                need_sync = True
            if not self._is_running(target.name):
                need_sync = True

        if need_sync:
            await self._sync_enabled_streams(force=True)

        log.info("Конфигурация перечитана с диска")
        record(self.events, "reload")
        self._sync_data_mtimes()
        return self.status()

    def read_target_log(self, name: str, lines: int = 20) -> str:
        self._validate_name(name)
        self._get_or_raise(name)
        if self._fanout_names and name in self._fanout_names:
            path = os.path.join(self.cfg.data_dir, "logs", "_fanout.log")
        else:
            path = os.path.join(self.cfg.data_dir, "logs", f"{name}.log")
        return tail_lines(path, max_lines=lines)

    def status(self) -> dict[str, Any]:
        targets: list[dict[str, Any]] = []
        now = time.monotonic()
        for t in self.store.all():
            proc = self.processes.get(t.name)
            last_error = proc.last_error if proc else ""
            # сколько секунд назад включённую цель пытались запустить (для алертов
            # «цель включена, но в эфире её нет»); -1 — запусков ещё не было
            last_spawn_ago = -1
            if t.enabled:
                last = self._last_spawn.get(t.name)
                if last is not None:
                    last_spawn_ago = max(0, int(now - last))
            targets.append(
                {
                    "name": t.name,
                    "url_masked": mask_url(t.url),
                    "enabled": t.enabled,
                    "running": bool(proc and proc.is_running()),
                    "uptime": proc.uptime() if proc else 0,
                    "restarts": proc.restarts if proc else 0,
                    "memory_mb": proc.memory_mb() if proc and proc.is_running() else None,
                    "last_error": last_error[-200:],
                    "last_spawn_ago": last_spawn_ago,
                    "preset": t.preset,
                    "source": t.source,
                }
            )
        eff_mode, _, cover_id = self._resolved_cover()
        playlist_id = parse_playlist_source(self.source)
        return {
            "ok": True,
            "version": __version__,
            "source": self.source,
            "source_kind": "playlist" if playlist_id else "radio",
            "playlist_title": (load_playlist(self.cfg.data_dir, playlist_id) or {}).get("title", "")
            if playlist_id
            else "",
            "video_mode": eff_mode,
            "cover_station": cover_id,
            "video_encoder": self.video_encoder,
            "worker_uptime": int(time.monotonic() - self._started_at),
            "resources": self._resources(),
            "targets": targets,
            # failover: primary — источник, выбранный вручную; failover_url
            # непустой = сейчас временно стримим резерв (source == failover_url)
            "failover": {
                "enabled": self.cfg.failover_probe_interval > 0,
                "primary": mask_url(self._failover_primary),
                "active": bool(self._failover_url),
                "fallback": mask_url(self._failover_url) if self._failover_url else "",
            },
        }

    async def shutdown(self) -> None:
        log.info("Останавливаю все стримы…")
        self._fanout_names = None
        seen: set[int] = set()
        for proc in list(self.processes.values()):
            if id(proc) in seen:
                continue
            seen.add(id(proc))
            await proc.stop()
            await proc.release()
        self.processes.clear()

    # ---------- watchdog ----------

    async def watchdog(self) -> None:
        """Следит, чтобы включённые цели стримились 24/7, и перезапускает упавшие."""
        interval = max(1.0, float(self.cfg.watchdog_interval))
        while True:
            await asyncio.sleep(interval)
            try:
                await self._watchdog_tick()
            except Exception:  # noqa: BLE001
                log.exception("Ошибка в watchdog-цикле")

    async def _watchdog_tick(self) -> None:
        now = time.monotonic()
        enabled = self._enabled_targets()
        if not enabled:
            if self._fanout_names:
                await self._dissolve_fanout()
            # страховка: выключенная цель не должна стримиться
            for target in self.store.all():
                proc = self.processes.get(target.name)
                if proc and proc.is_running() and not proc.stop_requested:
                    await proc.stop()
            return
        want_groups = self._stream_groups(enabled)
        if len(want_groups) == 1 and self.cfg.ffmpeg_fanout and len(enabled) >= 2:
            await self._watchdog_group(now, want_groups[0])
            return
        if len(want_groups) > 1 or not self.cfg.ffmpeg_fanout:
            # структура групп (спавн/снятие при изменении пресетов и источников) —
            # задача _sync_enabled_streams; живость процессов ниже разбирает
            # _watchdog_group, который ведёт счётчики рестартов и backoff
            for group in want_groups:
                await self._watchdog_group(now, group, fanout=self.cfg.ffmpeg_fanout and len(group) >= 2)
            return
        await self._watchdog_group(now, want_groups[0])

    async def _watchdog_group(self, now: float, group: list[Target], *, fanout: bool | None = None) -> None:
        """Watchdog одной группы: fanout-процесс или отдельная цель.

        При перезапуске группы остальные группы не трогаются.
        """
        names = tuple(sorted(t.name for t in group))
        head = group[0]
        is_fanout = self.cfg.ffmpeg_fanout and len(group) >= 2 if fanout is None else fanout
        # fanout-процесс хранится под именами всех целей группы (_spawn_fanout),
        # ключ "fanout" — только его внутреннее имя: ищем по первому имени,
        # иначе watchdog не найдёт живой процесс и пересоздаст группу каждый тик
        proc = self.processes.get(head.name)

        running_ok = (
            proc is not None
            and proc.is_running()
            and not proc.stop_requested
            and (not is_fanout or all(self.processes.get(n) is proc for n in names))
        )
        if running_ok and is_fanout and proc is not None:
            # ffmpeg 6.x (Ubuntu 24.04) при ошибке slave пишет «continuing with N/M
            # slaves» и живёт дальше — отвалившийся эфир остаётся мёртвым молча
            # (на ffmpeg 9 тот же сценарий даёт «aborting»). Детектируем строку в
            # свежем хвосте лога и перезапускаем группу принудительно.
            if "continuing with" in proc.last_error and "Slave muxer" in proc.last_error:
                running_ok = False
                log.warning(
                    "[%s] tee потерял slave («continuing»), форсирую рестарт группы",
                    proc.name,
                )
        if running_ok and proc is not None and self.cfg.ffmpeg_max_rss_mb > 0:
            # Memory-guard: tee буферизует в отвалившийся RTMP-эфир (сокет
            # CLOSE-WAIT, удалённая сторона закрыла соединение), процесс жив и
            # «continuing» не пишет, но RSS растёт ~1.5 МБ/с — раньше кончалась
            # ОЗУ (OOM-killer, 31.12.2026). При превышении потолка — рестарт.
            rss = proc.memory_mb()
            if rss is not None and rss > self.cfg.ffmpeg_max_rss_mb:
                running_ok = False
                log.warning(
                    "[%s] RSS %.0f МБ > потолка %d МБ (буферизация в мёртвый эфир?), форсирую рестарт группы",
                    proc.name,
                    rss,
                    self.cfg.ffmpeg_max_rss_mb,
                )
                record(
                    self.events,
                    "stream_restart_forced",
                    f"RSS {rss:.0f} МБ > {self.cfg.ffmpeg_max_rss_mb} МБ",
                    name=", ".join(names),
                )
        if running_ok:
            if proc is not None and proc.crashed and proc.uptime() > 60:
                proc.crashed = False
                for n in names:
                    self._backoff.pop(n, None)
                    self.notifier.notify(
                        f"up:{n}",
                        f"🟢 Цель <b>{n}</b>: поток стабилен после сбоя.",
                    )
                record(self.events, "stream_ok", name=", ".join(names))
            return

        if proc is not None and not proc.stop_requested:
            proc.restarts += 1
            proc.crashed = True
            last_error = proc.last_error
            if proc.is_running():
                # «continuing» (tee потерял slave) при живом ffmpeg: release()
                # делает wait() на процессе и висел бы вечно — watchdog-таск
                # замолкал бы навсегда ровно в этом сценарии. Сначала стоп.
                await proc.stop()
            exit_code = proc.returncode
            await proc.release()
            if exit_code is None:
                exit_code = proc.returncode
            detail = f"; {last_error}" if last_error else ""
            log.warning(
                "[%s] ffmpeg завершился (код %s), рестартов: %s%s",
                proc.name,
                exit_code,
                proc.restarts,
                detail,
            )
            record(self.events, "stream_down", f"код {exit_code}{detail}", name=", ".join(names))
            for n in names:
                self.notifier.notify(
                    f"down:{n}",
                    f"🔴 Цель <b>{n}</b>: процесс упал (код {exit_code}). Перезапускаю.",
                )
        elif proc is not None:
            # процесс снят запросом (stop_requested) — не считаем это падением,
            # но слот под имя надо освободить, иначе spavн не найдёт место
            pass
        wait = self._backoff.get(head.name, 0.0)
        if now - self._last_spawn.get(head.name, 0.0) >= wait:
            try:
                if is_fanout:
                    # счётчики старого процесса до его снятия: pop ниже удалит
                    # его из self.processes, и наследование внутри _spawn_fanout
                    # обнулилось бы
                    prev_restarts = proc.restarts if proc is not None else 0
                    prev_crashed = proc.crashed if proc is not None else False
                    # снять только процессы этой группы
                    for n in names:
                        p = self.processes.pop(n, None)
                        if p and p.is_running():
                            await p.stop()
                        if p:
                            await p.release()
                    await self._spawn_fanout(group, prev_restarts=prev_restarts, prev_crashed=prev_crashed)
                else:
                    for t in group:
                        await self._spawn(t)
                self._backoff[head.name] = min(wait * 2 if wait else 5.0, self.cfg.restart_backoff_max)
            except ValueError as exc:
                self._last_spawn[head.name] = now
                self._backoff[head.name] = min(wait * 2 if wait else 5.0, self.cfg.restart_backoff_max)
                record(self.events, "stream_spawn_fail", str(exc), name=", ".join(names))
                for n in names:
                    self.notifier.notify(
                        f"spawn:{n}",
                        f"⚠️ Цель <b>{n}</b>: не запускается — {exc}",
                    )

    # ---------- control API ----------

    def build_api(self) -> FastAPI:
        app = FastAPI(title="tg-radio-streamer control API", docs_url=None, redoc_url=None, openapi_url=None)
        token = self.cfg.control_token

        @app.middleware("http")
        async def check_token(request: Request, call_next):
            from bot.control_http import control_token_valid

            if request.url.path in ("/", "/health", "/metrics"):
                return await call_next(request)
            # токен из .env может прийти с висящим  (CRLF-файл, переносы Windows):
            # нормализуем обе стороны, иначе compare_digest честно отвергает пары с CR
            if token and not control_token_valid(request.headers, token.strip()):
                return JSONResponse(
                    {
                        "detail": "Нужен заголовок X-Control-Token или Authorization: Bearer <CONTROL_TOKEN>",
                    },
                    status_code=401,
                )
            return await call_next(request)

        @app.get("/")
        async def root() -> dict:
            return {"ok": True, "service": "tg-radio-streamer worker", "version": __version__}

        @app.get("/health")
        async def health() -> dict:
            # лёгкий путь: watcher дергает /health каждые 45 с, полный status()
            # (кэш обложки + last_error по каждой цели) для него избыточен
            running = sum(1 for p in self.processes.values() if p.is_running() and not p.stop_requested)
            if self._fanout_names:
                # fanout-процесс один на несколько целей: каждая цель «идёт», пока жив процесс
                running = sum(1 for t in self._enabled_targets() if t.name in self._fanout_names)
            return {
                "ok": True,
                "version": __version__,
                "running_streams": running,
                "targets_total": len(self.store.all()),
                "worker_uptime": int(time.monotonic() - self._started_at),
                "resources": self._resources(),
            }

        @app.get("/status")
        async def status() -> dict:
            return self.status()

        @app.get("/metrics")
        async def metrics() -> PlainTextResponse:
            body = render_prometheus(self.status())
            return PlainTextResponse(body, media_type="text/plain; version=0.0.4; charset=utf-8")

        @app.post("/start")
        async def start(body: NameBody) -> dict:
            return await self._safe(self.start, body.name)

        @app.post("/stop")
        async def stop(body: NameBody) -> dict:
            return await self._safe(self.stop, body.name)

        @app.post("/toggle")
        async def toggle(body: ToggleBody) -> dict:
            return await self._safe(self.toggle, body.name)

        @app.post("/targets")
        async def add_target(body: TargetBody) -> dict:
            return await self._safe(self.add_target, body.name, body.url)

        @app.post("/targets/{name}/preset")
        async def set_target_preset(name: str, body: PresetBody) -> dict:
            return await self._safe(self.set_target_preset, name, body.preset)

        @app.post("/targets/{name}/source")
        async def set_target_source(name: str, body: SourceBody) -> dict:
            return await self._safe(self.set_target_source, name, body.url)

        @app.post("/platforms/{platform}/source")
        async def set_platform_source(platform: str, body: SourceBody) -> dict:
            return await self._safe(self.set_platform_source, platform, body.url)

        @app.delete("/targets/{name}")
        async def remove_target(name: str) -> dict:
            return await self._safe(self.remove_target, name)

        @app.get("/targets/{name}/log")
        async def target_log(name: str, lines: int = Query(20, ge=1, le=50)) -> dict:
            try:
                text = self.read_target_log(name, lines)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {"ok": True, "name": name, "text": text}

        @app.put("/source")
        async def set_source(body: SourceBody) -> dict:
            return await self._safe(self.set_source, body.url)

        @app.post("/reload")
        async def reload_from_disk() -> dict:
            return await self.reload_from_disk()

        @app.get("/stations/health")
        async def stations_health() -> dict:
            return self.station_health_snapshot()

        @app.get("/events")
        async def events(count: int = Query(20, ge=1, le=200)) -> dict:
            return {"ok": True, "events": self.events_snapshot(count)}

        @app.post("/stations/probe")
        async def stations_probe() -> dict:
            return await self._safe(self.probe_stations_catalog)

        @app.get("/playlists")
        async def playlists_list() -> dict:
            pls = list_playlists(self.cfg.data_dir)
            # флаг наличия обложки: сайт по нему решает, запрашивать ли картинку
            for pl in pls:
                pl["cover"] = bool(playlist_cover(self.cfg.data_dir, str(pl.get("id", ""))))
            return {"ok": True, "playlists": pls, "current": self.source}

        @app.get("/playlists/{pid}/cover")
        async def playlist_cover_image(pid: str) -> Response:
            # playlist_cover валидирует id (PLAYLIST_RE) — path traversal невозможен
            path = playlist_cover(self.cfg.data_dir, pid)
            if not path:
                raise HTTPException(status_code=404, detail="Обложка плейлиста не найдена")
            try:
                data = await asyncio.to_thread(_read_file_bytes, path)
            except OSError as exc:
                raise HTTPException(status_code=404, detail=f"Обложка не читается: {exc}") from exc
            media = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
            }.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
            return Response(content=data, media_type=media, headers={"Cache-Control": "public, max-age=3600"})

        @app.get("/favorites")
        async def favorites_list() -> dict:
            return {"ok": True, "favorites": load_favorites(self.cfg.data_dir)}

        @app.put("/favorites")
        async def favorites_replace(body: FavoritesBody) -> dict:
            from bot.stations import STATION_BY_ID

            unknown = [sid for sid in body.ids if sid not in STATION_BY_ID]
            if unknown:
                raise HTTPException(status_code=400, detail=f"неизвестные станции: {', '.join(unknown)}")
            try:
                ids = save_favorites(self.cfg.data_dir, list(body.ids))
            except ValueError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return {"ok": True, "favorites": ids}

        @app.post("/favorites/toggle")
        async def favorites_toggle(body: FavoriteToggleBody) -> dict:
            from bot.stations import STATION_BY_ID

            if body.id not in STATION_BY_ID:
                raise HTTPException(status_code=400, detail=f"неизвестная станция: {body.id}")
            try:
                ids, added = toggle_favorite(self.cfg.data_dir, body.id)
            except ValueError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return {"ok": True, "favorites": ids, "added": added}

        @app.get("/settings")
        async def settings_get() -> dict:
            return {"ok": True, "settings": self.get_settings()}

        @app.put("/settings")
        async def settings_put(body: SettingsBody) -> dict:
            return await self._safe(
                self.update_settings,
                audio_aac_bitrate=body.audio_aac_bitrate,
                audio_loudnorm=body.audio_loudnorm,
                apply_to_streams=body.apply_to_streams,
            )

        return app

    @staticmethod
    async def _safe(func, *args, **kwargs) -> dict:
        try:
            return await func(*args, **kwargs)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ---------- вспомогательное ----------

    def _get_or_raise(self, name: str) -> Target:
        target = self.store.get(name)
        if target is None:
            raise ValueError(f"Цель «{name}» не найдена. Список целей: /targets")
        return target

    @staticmethod
    def _validate_name(name: str) -> None:
        if not NAME_RE.match(name):
            raise ValueError("Имя цели: латиница, цифры, «-» и «_», до 32 символов")

    @staticmethod
    def _validate_rtmp(url: str) -> None:
        if not RTMP_RE.match(url):
            raise ValueError("URL цели должен начинаться с rtmps:// (Telegram) или rtmp://")


# ---------- модели запросов control API (обязательно на уровне модуля:
# FastAPI резолвит аннотации через globals модуля, локальные классы не находит) ----------


class NameBody(BaseModel):
    name: str | None = None


class ToggleBody(BaseModel):
    name: str


class TargetBody(BaseModel):
    name: str
    url: str


class PresetBody(BaseModel):
    preset: str = ""


class SourceBody(BaseModel):
    url: str


class PlatformSourceBody(BaseModel):
    platform: str
    url: str


class FavoritesBody(BaseModel):
    ids: list[str]


class FavoriteToggleBody(BaseModel):
    id: str


class SettingsBody(BaseModel):
    """Патч runtime-настроек: None = поле не менять."""

    audio_aac_bitrate: str | None = None
    audio_loudnorm: bool | None = None
    apply_to_streams: bool = False


async def run_worker(cfg: WorkerConfig, host: str | None = None, port: int | None = None) -> None:
    """Точка входа: autostart + watchdog + HTTP API."""
    install_windows_proactor_exception_handler(asyncio.get_running_loop())
    worker = StreamerWorker(cfg)
    # probe_admins тянет сеть (getMe/сообщения) — HTTP API должен подняться раньше,
    # чтобы бот/супервайзер не ждали; сбой проверки не мешает стриму.
    admin_probe = asyncio.create_task(worker.notifier.probe_admins())
    await worker._resolve_encoder()
    await worker._ensure_source_available_async()
    await worker.autostart()
    server = uvicorn.Server(
        uvicorn.Config(
            worker.build_api(),
            host=host or cfg.control_host,
            port=port or cfg.control_port,
            log_level="info",
            access_log=False,
        )
    )
    watchdog_task = asyncio.create_task(worker.watchdog())
    data_watch_task = asyncio.create_task(worker.watch_data_files())
    probe_task = asyncio.create_task(worker.watch_station_probe())
    failover_task = asyncio.create_task(worker.watch_failover())
    try:
        await admin_probe
    except Exception:
        log.warning("probe_admins не удался (без сети бот-уведомления недоступны)")
    try:
        await server.serve()
    finally:
        for task in (watchdog_task, data_watch_task, probe_task, failover_task):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await worker.shutdown()
        await worker.notifier.aclose()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    install_windows_asyncio_log_filter()
    try:
        asyncio.run(run_worker(WorkerConfig()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
