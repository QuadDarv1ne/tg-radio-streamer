"""Фильтр шума ffmpeg в last_error: безвредные строки не должны попадать в /status."""

from __future__ import annotations

import pytest
import streamer.worker as worker_mod
from streamer.worker import FFmpegProcess


def _make_proc(tmp_path, lines: list[str]) -> FFmpegProcess:
    proc = FFmpegProcess("tg1", [], str(tmp_path / "tg1.log"))
    proc.log_path = str(tmp_path / "tg1.log")
    (tmp_path / "tg1.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return proc


def test_last_error_skips_thread_queue_noise(tmp_path) -> None:
    proc = _make_proc(
        tmp_path,
        [
            "frame= 100 fps= 10 q=-1.0 size=     256 time=00:00:10.00 bitrate= 20.9 kbits/s speed=0.5x",
            "[in#1/image2 @ 0x63af7c9b9b80] Thread message queue blocking; consider raising thread_queue_size",
        ],
    )
    assert proc.last_error == ""


def test_last_error_returns_real_error_after_noise(tmp_path) -> None:
    proc = _make_proc(
        tmp_path,
        [
            "[in#1/image2 @ 0x63af] Thread message queue blocking; consider raising the option",
            "rtmps://dc4-1.rtmp.t.me: Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error
    assert "Thread message queue" not in proc.last_error


def test_last_error_plain_error_line(tmp_path) -> None:
    proc = _make_proc(tmp_path, ["[tcp @ 0x1] Failed to connect to 91.108.9.3"])
    assert "Failed to connect" in proc.last_error


def test_last_error_skips_swscaler_noise(tmp_path) -> None:
    """«deprecated pixel format» — безвредное предупреждение swscaler у image-входа:
    на проде оно заглушало last_error всех трёх эфиров."""
    proc = _make_proc(
        tmp_path,
        [
            "[swscaler @ 0x5c1ffe61d4c0] deprecated pixel format used, make sure you did set range correctly",
            "frame= 100 fps= 30 q=-1.0 size= 256 time=00:00:10 bitrate=800k",
        ],
    )
    assert proc.last_error == ""


def test_last_error_skips_flv_header_noise(tmp_path) -> None:
    """«Failed to update header» — норма FLV→RTMP (filesize/duration неизвестны
    в незавершённом live-потоке); висело в last_error всех эфиров."""
    proc = _make_proc(
        tmp_path,
        [
            "[flv @ 0x1] Failed to update header with correct filesize.",
            "[flv @ 0x2] Failed to update header with correct duration.",
        ],
    )
    assert proc.last_error == ""


def test_last_error_skips_hls_id3_noise(tmp_path) -> None:
    """HLS-источники (vkplay): смена ID3-метаданных не реализована — безвредно."""
    proc = _make_proc(
        tmp_path,
        [
            "[hls @ 0x1] Changing ID3 metadata in HLS audio elementary stream is not implemented. "
            "Update your FFmpeg version to the newest one from Git.",
            "[swscaler @ 0x2] deprecated pixel format used",
        ],
    )
    assert proc.last_error == ""


def test_last_error_skips_live_hls_noise(tmp_path) -> None:
    """Live-HLS: сегменты истекают из плейлиста («skipping N segments ahead»),
    ffmpeg перевычисляет offset аудио («timestamp discontinuity») — рутина
    работающего эфира, шла в last_error vkplay парами."""
    proc = _make_proc(
        tmp_path,
        [
            "[hls @ 0x1] skipping 2 segments ahead, expired from playlists",
            "[aist#0:0/aac @ 0x2] timestamp discontinuity (stream id=0): 11981492, new offset= -131796425",
            "[hls @ 0x3] skipping 1 segments ahead, expired from playlists",
        ],
    )
    assert proc.last_error == ""


def test_last_error_real_error_after_live_hls_noise(tmp_path) -> None:
    """Реальная ошибка после live-HLS шума всё равно показывается."""
    proc = _make_proc(
        tmp_path,
        [
            "[hls @ 0x1] skipping 2 segments ahead, expired from playlists",
            "[aist#0:0/aac @ 0x2] timestamp discontinuity (stream id=0): 11981492, new offset= -131796425",
            "[https @ 0x3] Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error


def test_last_error_skips_repeated_line(tmp_path) -> None:
    """«Last message repeated N times» — отсылка к предыдущей строке, не ошибка."""
    proc = _make_proc(
        tmp_path,
        [
            "[hls @ 0x1] skipping 2 segments ahead, expired from playlists",
            "    Last message repeated 6 times",
        ],
    )
    assert proc.last_error == ""


def test_last_error_ignores_previous_session(tmp_path) -> None:
    """Финальные строки прошлой сессии (до маркера спавна) не переживают
    рестарт: после «Nothing was written» убитого процесса и маркера новой
    сессии last_error пуст, пока новая сессия не напишет ошибку."""
    proc = _make_proc(
        tmp_path,
        [
            "[out#0/tee @ 0x1] Nothing was written into output file, "
            "because at least one of its streams received no packets.",
            worker_mod._SESSION_MARKER,
        ],
    )
    assert proc.last_error == ""


def test_last_error_session_marker_shows_new_session_error(tmp_path) -> None:
    """Ошибка из текущей сессии (после маркера) показывается нормально."""
    proc = _make_proc(
        tmp_path,
        [
            "[out#0/tee @ 0x1] Nothing was written into output file.",
            worker_mod._SESSION_MARKER,
            "[rtmp @ 0x2] Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error


def test_last_error_real_error_after_header_noise(tmp_path) -> None:
    """Реальная ошибка после безвредных предупреждений всё равно показывается."""
    proc = _make_proc(
        tmp_path,
        [
            "[flv @ 0x1] Failed to update header with correct filesize.",
            "[rtmp @ 0x2] Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error


def test_last_error_real_error_after_swscaler(tmp_path) -> None:
    proc = _make_proc(
        tmp_path,
        [
            "[swscaler @ 0x1] deprecated pixel format used, make sure you did set range correctly",
            "[tee @ 0x1] Slave muxer #1 failed: Connection timed out, continuing with 1/2 slaves.",
        ],
    )
    assert "Slave muxer" in proc.last_error


def test_last_error_skips_nothing_written_summary(tmp_path) -> None:
    """«Nothing was written into output file» — финальная сводкаtee при падении
    процесса; настоящая причина строкой выше («Error opening output files»).
    /status должен показывать причину, а не сводку."""
    proc = _make_proc(
        tmp_path,
        [
            "[out#0/flv @ 0x1] Error opening output rtmps://dc4-1.rtmp.t.me/s/1: Connection timed out",
            "Error opening output files: Connection timed out",
            "[out#0/tee @ 0x2] Nothing was written into output file, "
            "because at least one of its streams received no packets.",
        ],
    )
    assert "Connection timed out" in proc.last_error
    assert "Nothing was written" not in proc.last_error


def test_last_error_nothing_written_alone_is_noise(tmp_path) -> None:
    """Если сводка — единственная строка сессии (процесс убит до записи),
    last_error пуст: показывать нечего, настоящей ошибки в логе нет."""
    proc = _make_proc(
        tmp_path,
        [
            worker_mod._SESSION_MARKER,
            "[out#0/tee @ 0x1] Nothing was written into output file, "
            "because at least one of its streams received no packets.",
        ],
    )
    assert proc.last_error == ""


def test_last_error_skips_restart_trailer_noise(tmp_path) -> None:
    """Финальный шум убитого рестартом процесса («Error writing trailer»,
    «Error closing file: Broken pipe», «All tee outputs failed») иногда
    попадает ПОСЛЕ маркера новой сессии (гонка: старый процесс умирал во
    время спавна нового) и висел в last_error живых эфиров — фильтруется."""
    proc = _make_proc(
        tmp_path,
        [
            worker_mod._SESSION_MARKER,
            "[out#0/tee @ 0x1] Error writing trailer: End of file",
            "[out#0/flv @ 0x2] Error closing file: Broken pipe",
            "[out#0/flv @ 0x3] Error writing trailer: Broken pipe",
            "[tee @ 0x4] All tee outputs failed.",
        ],
    )
    assert proc.last_error == ""


def test_last_error_real_error_after_trailer_noise(tmp_path) -> None:
    """Реальная ошибка после trailer-шума показывается."""
    proc = _make_proc(
        tmp_path,
        [
            worker_mod._SESSION_MARKER,
            "[out#0/tee @ 0x1] Error writing trailer: End of file",
            "[tcp @ 0x2] Connection to tcp://dc4-1.rtmp.t.me:443 failed: Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error


def test_last_error_uses_last_marker_not_first(tmp_path) -> None:
    """При частых рестартах окно лога содержит несколько маркеров сессий.
    last_error должен смотреть только после ПОСЛЕДНЕГО маркера: ошибки
    промежуточных упавших сессий не должны висеть у живой цели.
    (Раньше искался ПЕРВЫЙ маркер — подмешивались ошибки intermediate-сессий.)"""
    proc = _make_proc(
        tmp_path,
        [
            worker_mod._SESSION_MARKER,
            "[tcp @ 0x1] Connection timed out",  # ошибка сессии №1 (между маркерами)
            worker_mod._SESSION_MARKER,
            "[tcp @ 0x2] Connection timed out",  # ошибка сессии №2 (между маркерами)
            worker_mod._SESSION_MARKER,
            # после последнего маркера — чистая текущая сессия
        ],
    )
    assert proc.last_error == ""


def test_last_error_after_last_marker_shown(tmp_path) -> None:
    """Ошибка текущей сессии (после последнего маркера) показывается."""
    proc = _make_proc(
        tmp_path,
        [
            worker_mod._SESSION_MARKER,
            "[tcp @ 0x1] Connection timed out",
            worker_mod._SESSION_MARKER,
            "[tcp @ 0x2] Connection timed out",
        ],
    )
    assert "Connection timed out" in proc.last_error


def test_last_error_empty_log(tmp_path) -> None:
    proc = _make_proc(tmp_path, [])
    assert proc.last_error == ""


@pytest.fixture
def _no_ffmpeg_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FFmpegProcess)
