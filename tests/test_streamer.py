"""Тесты FFmpeg-воркера: аргументы, маскирование, хранилище целей, watchdog."""

from __future__ import annotations

import asyncio
import os
import time

import pytest
import streamer.worker as worker_mod
from streamer.config import WorkerConfig
from streamer.ffmpeg import build_args, needs_audio_transcode
from streamer.targets import TargetStore, parse_seed
from streamer.worker import FFmpegProcess, StreamerWorker, mask_url, rtmp_publisher_match_key

# ---------- ffmpeg: аргументы ----------


def test_rtmp_publisher_match_key() -> None:
    assert rtmp_publisher_match_key("rtmps://dc4-1.rtmp.t.me/s/2420223303:secret") == "2420223303"
    assert rtmp_publisher_match_key("rtmp://host/live/key") == ""


def test_build_args_http_aac_transcodes_for_telegram() -> None:
    args = build_args(source_url="https://stream.radioparadise.com/aac-320", target_url="rtmps://x/y:KEY")
    assert args[:3] == ["-hide_banner", "-loglevel", "warning"]
    assert args[args.index("-c:a") + 1] == "aac"
    assert args[-2:] == ["flv", "rtmps://x/y:KEY"]
    # чёрная дорожка + радио
    assert "1:v:0" in args and "0:a:0" in args
    assert args.count("-re") == 1
    assert args[args.index("-color_range") + 1] == "tv"


def test_build_args_flac_transcodes_to_aac() -> None:
    args = build_args(source_url="https://stream.radioparadise.com/flac", target_url="rtmps://x/y:KEY")
    assert args[args.index("-c:a") + 1] == "aac"


def test_build_args_video_none() -> None:
    args = build_args(source_url="https://x/aac", target_url="rtmp://x", video_mode="none")
    assert "1:v" not in args
    assert args[args.index("-map") + 1] == "0:a:0"


def test_build_args_image_mode(tmp_path) -> None:
    img = tmp_path / "cover.jpg"
    img.write_bytes(b"x")
    args = build_args(
        source_url="https://x/aac",
        target_url="rtmp://x",
        video_mode="image",
        video_image=str(img),
    )
    assert "-loop" in args and "-f" in args and "image2" in args
    assert "1:v:0" in args and "0:a:0" in args
    vf_idx = args.index("-vf")
    vf = args[vf_idx + 1]
    assert "realtime" not in vf
    assert "scale=640:360" in vf
    assert "format=yuv420p" in vf
    assert args[args.index("-color_range") + 1] == "tv"
    assert args[args.index("-profile:v") + 1] == "baseline"
    assert args.count("-re") == 1


def test_needs_audio_transcode() -> None:
    assert needs_audio_transcode("https://stream.radioparadise.com/flac")
    assert needs_audio_transcode("https://x/aac-320")
    assert needs_audio_transcode("https://x/stream")
    assert needs_audio_transcode("/data/music.flac")
    assert needs_audio_transcode("file:///tmp/x.mp3")


def test_build_args_mp3_transcodes_to_aac(monkeypatch) -> None:
    # build_args берёт дефолт из сигнатуры (не из env): 192k для музыкального радио
    args = build_args(
        source_url="https://europaplus.hostingradio.ru:8014/europaplus320.mp3",
        target_url="rtmps://x/y:KEY",
        audio_aac_bitrate="192k",
    )
    assert args[args.index("-c:a") + 1] == "aac"
    assert args[args.index("-b:a") + 1] == "192k"
    assert args[args.index("-ar") + 1] == "44100"
    assert "aresample=async=1" in args[args.index("-af") + 1]
    assert "loudnorm" not in args[args.index("-af") + 1]  # по умолчанию выкл. в build_args


def test_worker_config_audio_defaults(monkeypatch) -> None:
    """Дефолты качества: AAC 192k, loudnorm включён; env перекрывает."""
    from streamer.config import WorkerConfig

    monkeypatch.delenv("AUDIO_AAC_BITRATE", raising=False)
    monkeypatch.delenv("AUDIO_LOUDNORM", raising=False)
    cfg = WorkerConfig()
    assert cfg.audio_aac_bitrate == "192k"
    assert cfg.audio_loudnorm is True

    monkeypatch.setenv("AUDIO_AAC_BITRATE", "256k")
    monkeypatch.setenv("AUDIO_LOUDNORM", "0")
    cfg2 = WorkerConfig()
    assert cfg2.audio_aac_bitrate == "256k"
    assert cfg2.audio_loudnorm is False


def test_worker_encode_kwargs_pass_audio_flags(monkeypatch, tmp_path) -> None:
    """worker передаёт audio_loudnorm/audio_aac_bitrate в build_args (оба пути)."""
    monkeypatch.delenv("AUDIO_AAC_BITRATE", raising=False)
    monkeypatch.delenv("AUDIO_LOUDNORM", raising=False)
    w = _make_worker(tmp_path)
    kw = w._ffmpeg_encode_kwargs()
    assert kw["audio_aac_bitrate"] == "192k"
    assert kw["audio_loudnorm"] is True


def test_build_args_loudnorm_appended_to_af() -> None:
    """AUDIO_LOUDNORM=1: loudnorm EBU R128 в -af после aresample."""
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
        audio_loudnorm=True,
    )
    af = args[args.index("-af") + 1]
    assert "aresample=async=1" in af
    assert "loudnorm=I=-16:TP=-1.5:LRA=11:linear=true" in af
    assert af.index("aresample") < af.index("loudnorm")  # ресемпл до нормализации


def test_build_args_loudnorm_off_by_default() -> None:
    args = build_args(source_url="https://x/aac", target_url="rtmp://x", audio_loudnorm=False)
    assert "loudnorm" not in args[args.index("-af") + 1]


def test_build_args_image_prescaled_skips_scale(tmp_path) -> None:
    img = tmp_path / "cover.jpg"
    img.write_bytes(b"x")
    args = build_args(
        source_url="https://x/aac",
        target_url="rtmp://x",
        video_mode="image",
        video_image=str(img),
        video_image_prescaled=True,
    )
    vf = args[args.index("-vf") + 1]
    assert "scale=iw:ih" in vf
    assert "in_range=jpeg" in vf
    assert "out_range=tv" in vf
    assert "realtime" not in vf


def test_build_args_tee_fanout() -> None:
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        tee_urls=["rtmps://a/x:1", "rtmps://b/y:2"],
    )
    assert args[-2] == "tee"
    # onfail=ignore запрещён: падение slave должно ронять весь tee,
    # иначе watchdog не видит отказ и эфир остаётся мёртвым молча
    assert "onfail" not in args[-1]
    assert "[f=flv]" in args[-1]
    assert "rtmps://a/x:1" in args[-1] and "rtmps://b/y:2" in args[-1]


def test_build_args_encoder_amf_skips_unsupported_profile() -> None:
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
        video_encoder="h264_amf",
    )
    assert args[args.index("-c:v") + 1] == "h264_amf"
    assert "profile" not in args  # baseline этой сборкой AMF не поддерживается
    assert args[args.index("-usage") + 1] == "ultralowlatency"
    assert args[args.index("-quality") + 1] == "speed"
    assert args[args.index("-rc") + 1] == "cbr"


def test_build_args_encoder_default_libx264_keeps_profile() -> None:
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
    )
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-profile:v") + 1] == "baseline"
    assert args[args.index("-preset") + 1] == "superfast"


def test_build_args_libx264_cbr_bitrate() -> None:
    """ABR на статичной картинке не добирает битрейт: нужен жёсткий CBR (VK Play Live)."""
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
        video_bitrate="800k",
    )
    assert args[args.index("-b:v") + 1] == "800k"
    assert args[args.index("-minrate") + 1] == "800k"
    assert args[args.index("-maxrate") + 1] == "800k"
    assert args[args.index("-bufsize") + 1] == "1600k"
    assert args[args.index("-x264-params") + 1] == "nal-hrd=cbr"


def test_double_bitrate_variants() -> None:
    from streamer.ffmpeg import _double_bitrate

    assert _double_bitrate("800k") == "1600k"
    assert _double_bitrate("1M") == "2m"
    assert _double_bitrate("800000") == "1600000"
    assert _double_bitrate("мусор") == "мусор"


def test_worker_config_video_encoder_validation() -> None:
    cfg = WorkerConfig(video_encoder="h264_amf")
    cfg.validate()  # не должно падать
    with pytest.raises(ValueError, match="VIDEO_ENCODER"):
        WorkerConfig(video_encoder="bad encoder; rm -rf").validate()


# ---------- маскирование ключа ----------


def test_mask_url_telegram() -> None:
    assert mask_url("rtmps://dc4-1.rtmp.t.me/s/2420223303:KEY") == "rtmps://dc4-1.rtmp.t.me/s/2420223303:***"


def test_mask_url_generic() -> None:
    assert mask_url("rtmp://push.host/live/KEY") == "rtmp://push.host/live/***"


# ---------- хранилище целей ----------


def test_parse_seed() -> None:
    assert parse_seed("tg=rtmps://a:1;vk=rtmp://b") == [("tg", "rtmps://a:1"), ("vk", "rtmp://b")]
    assert parse_seed("") == []
    assert parse_seed("=rtmps://a") == []
    assert parse_seed("no-equals") == []


def test_target_store_roundtrip(tmp_path) -> None:
    path = str(tmp_path / "targets.json")
    store = TargetStore(path)
    store.upsert("tg", "rtmps://x/y:KEY")
    store.set_enabled("tg", False)
    reloaded = TargetStore(path)
    target = reloaded.get("tg")
    assert target is not None and target.url == "rtmps://x/y:KEY" and target.enabled is False
    assert reloaded.remove("tg") is True
    assert reloaded.get("tg") is None


def test_add_target_backups_existing_targets(tmp_path, monkeypatch) -> None:
    # Без патча add_target() запускал РЕАЛЬНЫЙ ffmpeg (цель enabled=True ->
    # _sync_enabled_streams -> _spawn) — зомби-процесс оставался на машине.
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)

    async def _run() -> None:
        cfg = WorkerConfig()
        cfg.data_dir = str(tmp_path)
        cfg.backup_on_target_change = True
        cfg.backup_keep = 5
        (tmp_path / "targets.json").write_text('{"tg": {"url": "rtmps://old", "enabled": true}}', encoding="utf-8")
        worker = StreamerWorker(cfg)
        await worker.add_target("tg", "rtmps://new/key")

    asyncio.run(_run())
    assert list((tmp_path / "backups").iterdir())


def test_target_store_corrupt_raises(tmp_path) -> None:
    path = tmp_path / "targets.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    with pytest.raises(RuntimeError):
        TargetStore(str(path))


# ---------- кэш обложки ----------


def test_resolved_cover_cache_ttl(tmp_path, monkeypatch) -> None:
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker = StreamerWorker(cfg)
    calls = {"n": 0}

    def fake_resolve(*args, **kwargs):
        calls["n"] += 1
        return ("black", "", None)

    monkeypatch.setattr(worker_mod, "resolve_video_cover", fake_resolve)
    first = worker._resolved_cover()
    second = worker._resolved_cover()
    assert calls["n"] == 1  # второй вызов из кэша
    assert first == second == ("black", "", None)
    # TTL истёк — снова зовём резолвер
    cached_ts, value = worker._cover_cache or (0.0, None)
    worker._cover_cache = (cached_ts - 10.0, value)
    worker._resolved_cover()
    assert calls["n"] == 2
    # инвалидация (кэш сброшен) — снова зовём резолвер
    worker._cover_cache = None
    worker._resolved_cover()
    assert calls["n"] == 3


def test_encode_kwargs_use_cover_cache(tmp_path, monkeypatch) -> None:
    """Спавн цели не должен пересканировать art/ и станции: resolve берётся из TTL-кэша."""
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker = StreamerWorker(cfg)
    calls = {"n": 0}

    def fake_resolve(*args, **kwargs):
        calls["n"] += 1
        return ("black", "", None)

    monkeypatch.setattr(worker_mod, "resolve_video_cover", fake_resolve)
    kwargs1 = worker._ffmpeg_encode_kwargs()
    kwargs2 = worker._ffmpeg_encode_kwargs()
    assert calls["n"] == 1  # второй спавн берёт обложку из кэша
    assert kwargs1["video_mode"] == kwargs2["video_mode"] == "black"
    assert kwargs1["video_encoder"] == cfg.video_encoder


def test_last_error_mtime_cache(tmp_path) -> None:
    """Повторное чтение last_error не переоткрывает файл, пока он не изменился."""
    log_path = tmp_path / "tg.log"
    proc = FFmpegProcess("tg", ["ffmpeg"], str(log_path))
    log_path.write_text("line1\nError: boom\n", encoding="utf-8")
    first = proc.last_error
    assert first == "Error: boom"
    # файл не менялся — значение из кэша (mtime совпадает)
    assert proc.last_error == "Error: boom"
    # дописали в лог — кэш должен обновиться
    import os as os_mod
    import time as time_mod

    stat1 = log_path.stat().st_mtime_ns
    time_mod.sleep(0.02)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write("Error: second\n")
    os_mod.utime(log_path, ns=(stat1 + 1_000_000, stat1 + 1_000_000))
    assert proc.last_error == "Error: second"


def test_watchdog_interval_from_config(tmp_path, monkeypatch) -> None:
    """watchdog использует cfg.watchdog_interval (env WATCHDOG_INTERVAL)."""
    from streamer.asyncio_util import install_windows_proactor_exception_handler  # noqa: F401

    assert worker_mod.DEFAULT_WATCHDOG_INTERVAL == 5.0
    cfg = WorkerConfig(watchdog_interval=2.5)
    cfg.validate()  # не должно падать
    assert cfg.watchdog_interval == 2.5
    with pytest.raises(ValueError, match="WATCHDOG_INTERVAL"):
        WorkerConfig(watchdog_interval=0.5).validate()


# ---------- watchdog и счётчики ----------


class FakeProc:
    """Заглушка FFmpegProcess: не запускает реальный ffmpeg."""

    def __init__(self, name: str, args: list[str], log_path: str) -> None:
        self.name = name
        self.args = args
        self.log_path = log_path
        self.proc = None
        self.started_at = None
        self.restarts = 0
        self.stop_requested = False
        self.crashed = False
        self.running = True
        self._uptime = 0

    async def spawn(self) -> None:
        self.running = True

    @property
    def last_error(self) -> str:
        return ""

    def memory_mb(self) -> float | None:
        return None

    def is_running(self) -> bool:
        return self.running

    @property
    def returncode(self) -> int | None:
        return None if self.running else 1

    def uptime(self) -> int:
        return self._uptime

    async def stop(self, timeout: float = 8.0) -> None:
        self.stop_requested = True
        self.running = False

    async def release(self) -> None:
        self.cleanup()

    def cleanup(self) -> None:
        pass


def _make_worker(tmp_path, **kwargs) -> StreamerWorker:
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", **kwargs)
    return StreamerWorker(cfg)


def test_seed_with_auto_start_off_creates_disabled(tmp_path, monkeypatch) -> None:
    """AUTO_START=0 не должен приводить к автозапуску: цель создаётся выключенной."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=False)
    asyncio.run(worker.autostart())
    assert worker.store.get("tg").enabled is False
    assert "tg" not in worker.processes


def test_seed_with_auto_start_on_starts_target(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=True)
    asyncio.run(worker.autostart())
    assert worker.store.get("tg").enabled is True
    assert worker.processes["tg"].is_running()


def test_watchdog_preserves_restart_counters(tmp_path, monkeypatch) -> None:
    """Счётчик рестартов и флаг сбоя наследуются новым процессом,
    а «поток стабилен» срабатывает через 60 с после успешного рестарта."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=False)
    asyncio.run(worker.autostart())
    asyncio.run(worker.start("tg"))

    first = worker.processes["tg"]
    first.running = False  # имитация падения
    asyncio.run(worker._watchdog_tick())

    second = worker.processes["tg"]
    assert second is not first
    assert second.restarts == 1
    assert second.crashed is True

    second._uptime = 61
    asyncio.run(worker._watchdog_tick())
    assert second.crashed is False


def test_watchdog_backoff_grows_on_failed_spawn(tmp_path, monkeypatch) -> None:
    """Если цель не запускается (например, нет ffmpeg), watchdog растит паузу
    и не долбит попытки каждый тик."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="", auto_start=False)
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)

    spawn_calls = 0

    async def _fail_spawn(target):
        nonlocal spawn_calls
        spawn_calls += 1
        raise ValueError("ffmpeg не найден")

    monkeypatch.setattr(worker, "_spawn", _fail_spawn)
    asyncio.run(worker._watchdog_tick())
    assert spawn_calls == 1
    assert worker._backoff.get("tg", 0) == 5.0
    # следующий тик: пауза ещё не прошла — повторного спавна нет
    asyncio.run(worker._watchdog_tick())
    assert spawn_calls == 1


def test_start_does_not_restart_running_target(tmp_path, monkeypatch) -> None:
    """/play на уже идущей цели не обрывает эфир: процесс остаётся тем же."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=False)
    asyncio.run(worker.autostart())  # создаёт цель из SEED_TARGETS (выключенной)
    asyncio.run(worker.start("tg"))
    first = worker.processes["tg"]
    asyncio.run(worker.start("tg"))
    assert worker.processes["tg"] is first
    assert first.is_running()


def test_source_persists_across_worker_restart(tmp_path, monkeypatch) -> None:
    """Источник, выбранный через /source, переживает перезапуск воркера."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(
        worker_mod,
        "probe_radio_url",
        lambda url, **kw: (True, "audio/aac"),
    )
    worker = _make_worker(tmp_path, auto_start=False)
    asyncio.run(worker.set_source("https://stream.example/aac?token=1&x=2"))
    assert worker.source == "https://stream.example/aac?token=1&x=2"
    restarted = _make_worker(tmp_path, auto_start=False)
    assert restarted.source == "https://stream.example/aac?token=1&x=2"


def test_target_store_save_failure_cleans_tmp(tmp_path, monkeypatch) -> None:
    """При сбое записи не остаётся мусорный targets.json.tmp."""
    import os as os_mod

    path = str(tmp_path / "targets.json")
    store = TargetStore(path)

    def _boom(src, dst):
        raise OSError("диск недоступен")

    monkeypatch.setattr(os_mod, "replace", _boom)
    with pytest.raises(OSError):
        store.upsert("tg", "rtmps://x/y:KEY")
    assert not (tmp_path / "targets.json.tmp").exists()


# ---------- LocalController ----------


def test_local_controller_wraps_value_error() -> None:
    from bot.controller import ControllerError, LocalController

    class _Worker:
        async def start(self, name=None):
            raise ValueError("Цель «x» не найдена")

    async def _run() -> None:
        with pytest.raises(ControllerError):
            await LocalController(_Worker()).start("x")

    asyncio.run(_run())


# ---------- Notifier: задачи не теряются сборщиком мусора ----------


def test_notifier_keeps_strong_task_reference() -> None:
    from streamer.notify import Notifier

    async def _run() -> None:
        notifier = Notifier("token", {1, 2})
        sent: list[str] = []

        async def _fake_send(text: str) -> None:
            sent.append(text)

        notifier._send = _fake_send  # type: ignore[method-assign]
        notifier.notify("down:tg", "текст")
        await asyncio.sleep(0)  # даём задаче стартовать/завершиться
        await asyncio.sleep(0)
        assert sent == ["текст"]
        # повторный вызов в пределах cooldown игнорируется
        notifier.notify("down:tg", "текст")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert not notifier._tasks
        assert sent == ["текст"]

    asyncio.run(_run())


# ---------- FFmpegProcess: лог-файл не течёт при ошибке spawn ----------


def test_health_reports_running_counts(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["running_streams"] == 0
    assert data["targets_total"] == 0


def test_health_light_path_counts_running(tmp_path, monkeypatch) -> None:
    """/health считается напрямую: FakeProc стримит — health видит running без status()."""
    from fastapi.testclient import TestClient

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=False)
    asyncio.run(worker.autostart())
    asyncio.run(worker.start("tg"))
    client = TestClient(worker.build_api())
    data = client.get("/health").json()
    assert data["running_streams"] == 1
    assert data["targets_total"] == 1
    # выключили цель — running 0
    asyncio.run(worker.stop("tg"))
    data = client.get("/health").json()
    assert data["running_streams"] == 0


def test_status_includes_video_encoder(tmp_path) -> None:
    from fastapi.testclient import TestClient

    cfg = WorkerConfig(video_encoder="h264_amf")
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    data = client.get("/status").json()
    assert data["video_encoder"] == "h264_amf"


def test_status_accepts_control_token_or_bearer(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.setenv("CONTROL_TOKEN", "test-secret")
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = "test-secret"
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    assert client.get("/status").status_code == 401
    assert client.get("/status", headers={"X-Control-Token": "test-secret"}).status_code == 200
    assert client.get("/status", headers={"Authorization": "Bearer test-secret"}).status_code == 200


def test_ffmpeg_process_keeps_returncode_after_release(tmp_path) -> None:
    import sys

    async def _run() -> None:
        proc = FFmpegProcess(
            "tg",
            [sys.executable, "-c", "raise SystemExit(7)"],
            str(tmp_path / "tg.log"),
        )
        await proc.spawn()
        assert proc.proc is not None
        await proc.proc.wait()
        assert proc.returncode == 7
        await proc.release()
        assert proc.returncode == 7
        assert proc.proc is None

    asyncio.run(_run())


def test_spawn_closes_log_handle_on_failure(tmp_path, monkeypatch) -> None:
    async def _boom(*args, **kwargs):
        raise FileNotFoundError("ffmpeg нет")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _boom)
    proc = FFmpegProcess("tg", ["ffmpeg"], str(tmp_path / "logs" / "tg.log"))

    async def _run() -> None:
        with pytest.raises(FileNotFoundError):
            await proc.spawn()

    asyncio.run(_run())
    assert proc._log_fh is None


# ---------- мои: last_spawn_ago в /status ----------


def test_status_includes_last_spawn_ago(tmp_path, monkeypatch) -> None:
    """Для включённой цели после попытки запуска last_spawn_ago >= 0;
    выключенная цель и цель без попыток запуска получают -1."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = _make_worker(tmp_path, seed_targets="tg=rtmps://x/y:KEY", auto_start=False)
    asyncio.run(worker.autostart())
    status = worker.status()
    rows = {t["name"]: t for t in status["targets"]}
    # цель создана выключенной (AUTO_START=0), запусков не было
    assert rows["tg"]["last_spawn_ago"] == -1
    asyncio.run(worker.start("tg"))
    rows = {t["name"]: t for t in worker.status()["targets"]}
    assert rows["tg"]["last_spawn_ago"] >= 0
    asyncio.run(worker.stop("tg"))
    rows = {t["name"]: t for t in worker.status()["targets"]}
    assert rows["tg"]["last_spawn_ago"] == -1


# ---------- мои: ротация логов ----------


def test_truncate_log_if_large(tmp_path) -> None:
    from streamer.log_util import truncate_log_if_large

    log = tmp_path / "tg.log"
    log.write_bytes(b"x" * 3000 + b"\nlast line\n")
    assert truncate_log_if_large(str(log), 1000) is True
    data = log.read_bytes()
    assert len(data) < 1500
    assert data.startswith(b"[log truncated")
    assert data.endswith(b"last line\n")
    # маленький файл не трогаем; .trunc-мусора нет
    small = tmp_path / "ok.log"
    small.write_text("tiny", encoding="utf-8")
    assert truncate_log_if_large(str(small), 1000) is False
    assert list(tmp_path.glob("*.trunc")) == []


def test_truncate_log_disabled_when_zero(tmp_path) -> None:
    from streamer.log_util import truncate_log_if_large

    log = tmp_path / "tg.log"
    log.write_bytes(b"x" * 5000)
    assert truncate_log_if_large(str(log), 0) is False
    assert log.stat().st_size == 5000


def test_spawn_truncates_grown_log(tmp_path, monkeypatch) -> None:
    """Перед новым спавном разросшийся лог прошлой сессии обрезается (LOG_MAX_MB)."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", log_max_mb=1)
    worker = StreamerWorker(cfg)
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    log_file = tmp_path / "logs" / "tg.log"
    log_file.parent.mkdir(exist_ok=True)
    log_file.write_bytes(b"y" * (2 * 1024 * 1024))
    asyncio.run(worker._spawn(worker.store.get("tg")))
    assert log_file.stat().st_size < 1024 * 1024


def test_config_log_max_mb_validation() -> None:
    with pytest.raises(ValueError, match="LOG_MAX_MB"):
        WorkerConfig(log_max_mb=-1).validate()
    WorkerConfig(log_max_mb=0).validate()  # 0 = без ротации, валидно


def test_prune_logs_by_age(tmp_path) -> None:
    from streamer.log_util import prune_logs_by_age

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    old = log_dir / "old.log"
    old.write_text("old", encoding="utf-8")
    fresh = log_dir / "fresh.log"
    fresh.write_text("fresh", encoding="utf-8")
    other = log_dir / "keep.txt"
    other.write_text("not a log", encoding="utf-8")
    two_weeks_ago = time.time() - 15 * 86400
    os.utime(old, (two_weeks_ago, two_weeks_ago))
    # старый .log удаляется, свежий и не-.log остаются
    assert prune_logs_by_age(str(log_dir), 14) == ["old.log"]
    assert not old.exists()
    assert fresh.exists()
    assert other.exists()
    # 0 — ротация выключена
    os.utime(fresh, (two_weeks_ago, two_weeks_ago))
    assert prune_logs_by_age(str(log_dir), 0) == []
    assert fresh.exists()
    # несуществующий каталог — не падает
    assert prune_logs_by_age(str(tmp_path / "nope"), 14) == []


def test_config_log_max_age_days_validation() -> None:
    with pytest.raises(ValueError, match="LOG_MAX_AGE_DAYS"):
        WorkerConfig(log_max_age_days=-1).validate()
    WorkerConfig(log_max_age_days=0).validate()  # 0 = без ротации по возрасту


def test_spawn_prunes_old_logs(tmp_path, monkeypatch) -> None:
    """Перед новым спавном логи старше LOG_MAX_AGE_DAYS дней удаляются."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", log_max_age_days=14)
    worker = StreamerWorker(cfg)
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    log_dir = tmp_path / "logs"
    log_dir.mkdir(exist_ok=True)
    stale = log_dir / "stale.log"
    stale.write_text("stale", encoding="utf-8")
    two_weeks_ago = time.time() - 15 * 86400
    os.utime(stale, (two_weeks_ago, two_weeks_ago))
    asyncio.run(worker._spawn(worker.store.get("tg")))
    assert not stale.exists()
