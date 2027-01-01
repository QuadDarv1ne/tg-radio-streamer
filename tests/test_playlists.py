"""Тесты фичи музыкальных плейлистов (streamer/playlists.py + интеграция)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from bot.callback_commands import handle_callback
from bot.control_sync import ControlSyncError, SyncRemoteController
from bot.keyboards import playlists_keyboard
from streamer.ffmpeg import build_args
from streamer.playlists import (
    build_concat_file,
    list_playlists,
    load_playlist,
    parse_playlist_source,
    playlist_cover,
)


def _make_playlist(root: Path, pid: str = "tst1", tracks: list[str] | None = None) -> Path:
    # плейлисты живут в <data_dir>/playlists/<id> — как их ищет модуль
    d = root / "playlists" / pid
    d.mkdir(parents=True)
    names = tracks if tracks is not None else ["01. a.mp3", "02. b.mp3"]
    (d / "playlist.json").write_text(
        json.dumps({"id": pid, "title": "Тестовый", "tracks": names}, ensure_ascii=False),
        encoding="utf-8",
    )
    for name in names:
        (d / name).write_bytes(b"fake-mp3")
    return d


# ---------- parse / load / list ----------


def test_parse_playlist_source_variants() -> None:
    assert parse_playlist_source("playlist:piano") == "piano"
    assert parse_playlist_source("  playlist:my_mix_2 ") == "my_mix_2"
    assert parse_playlist_source("playlist:") == ""
    assert parse_playlist_source("playlist:ПЛОХОЙ") == ""
    assert parse_playlist_source("https://example.com/stream") == ""
    assert parse_playlist_source("") == ""


def test_load_and_list_playlists(tmp_path: Path) -> None:
    _make_playlist(tmp_path)
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    assert pl["id"] == "tst1"
    assert pl["title"] == "Тестовый"
    assert len(pl["tracks"]) == 2
    # битый json → None
    (tmp_path / "playlists" / "broken").mkdir()
    (tmp_path / "playlists" / "broken" / "playlist.json").write_text("{oops", encoding="utf-8")
    assert load_playlist(str(tmp_path), "broken") is None
    # список: битый не попадает; встроенный piano из репозитория тоже виден
    ids = [p["id"] for p in list_playlists(str(tmp_path))]
    assert "tst1" in ids
    assert "piano" in ids


def test_list_playlists_empty_dir(tmp_path: Path) -> None:
    # у tmp_path нет playlists/, но встроенный piano в репо всегда есть
    ids = [p["id"] for p in list_playlists(str(tmp_path))]
    assert "piano" in ids
    # полностью пустой список — когда и встроенных нет (не бывает, но проверяем контракт фильтра)
    pls = [p for p in list_playlists(str(tmp_path)) if p["id"].startswith("нет-")]
    assert pls == []


# ---------- concat ----------


def test_build_concat_file_quotes_and_skips_missing(tmp_path: Path) -> None:
    tracks = ["01. a.mp3", "02. gone.mp3"]
    d = _make_playlist(tmp_path, tracks=tracks)
    (d / "02. gone.mp3").unlink()  # трек объявлен, но файла нет
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    out = build_concat_file(pl, str(tmp_path))
    assert os.path.isfile(out)
    content = Path(out).read_text(encoding="utf-8")
    lines = content.splitlines()
    # существующий трек с абсолютным путём на месте, отсутствующий пропущен
    assert lines == [f"file '{(tmp_path / 'playlists' / 'tst1' / '01. a.mp3').resolve()}'"]


def test_build_concat_all_missing_raises(tmp_path: Path) -> None:
    # трек в playlist.json объявлен, но файла нет: _make_playlist его создаёт,
    # поэтому удаляем вручную — имитируем пропажу
    d = _make_playlist(tmp_path, tracks=["gone.mp3"])
    (d / "gone.mp3").unlink()
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    with pytest.raises(ValueError):
        build_concat_file(pl, str(tmp_path))


def test_build_concat_escapes_single_quote(tmp_path: Path) -> None:
    _make_playlist(tmp_path, tracks=["it's.mp3"])
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    out = build_concat_file(pl, str(tmp_path))
    content = Path(out).read_text(encoding="utf-8")
    assert "it'\\''s.mp3" in content


def test_build_concat_in_user_dir_overrides_bundled(tmp_path: Path) -> None:
    """Плейлист в data/playlists/<id> приоритетнее встроенного с тем же id."""
    _make_playlist(tmp_path, pid="piano", tracks=["own.mp3"])
    pl = load_playlist(str(tmp_path), "piano")
    assert pl is not None
    out = build_concat_file(pl, str(tmp_path))
    assert "own.mp3" in Path(out).read_text(encoding="utf-8")


def test_build_concat_bundled_writes_to_data_dir(tmp_path: Path, monkeypatch) -> None:
    """Встроенный плейлист (assets, только чтение для сервиса): concat-файл
    пишется в data_dir, а не в каталог плейлиста — иначе PermissionError
    (падало на ВМ: watchdog-цикл не мог собрать piano-плейлист)."""
    import streamer.playlists as playlists_mod

    bundle = tmp_path / "assets" / "playlists"
    (bundle / "piano").mkdir(parents=True)
    (bundle / "piano" / "a.mp3").write_bytes(b"x")
    (bundle / "piano" / "playlist.json").write_text(
        json.dumps({"id": "piano", "title": "P", "tracks": ["a.mp3"]}), encoding="utf-8"
    )
    monkeypatch.setattr(playlists_mod, "_BUNDLED_ROOT", str(bundle))
    data_dir = tmp_path / "data"
    pl = load_playlist(str(data_dir), "piano")
    assert pl is not None
    out = build_concat_file(pl, str(data_dir))
    assert out == str(data_dir / "playlists" / "piano" / ".concat.m3u")
    assert "a.mp3" in Path(out).read_text(encoding="utf-8")
    # пустой data/playlists/<id> (создан build_concat_file) НЕ затеняет встроенный:
    # повторная загрузка и пересборка работают
    pl2 = load_playlist(str(data_dir), "piano")
    assert pl2 is not None and pl2["tracks"] == ["a.mp3"]
    out2 = build_concat_file(pl2, str(data_dir))
    assert "a.mp3" in Path(out2).read_text(encoding="utf-8")


# ---------- обложка ----------


def test_playlist_cover(tmp_path: Path) -> None:
    _make_playlist(tmp_path)
    assert playlist_cover(str(tmp_path), "tst1") == ""
    (tmp_path / "playlists" / "tst1" / "cover.jpg").write_bytes(b"jpg")
    assert playlist_cover(str(tmp_path), "tst1").endswith("cover.jpg")
    assert playlist_cover(str(tmp_path), "нет") == ""


# ---------- ffmpeg args ----------


def test_build_args_playlist_concat_loop() -> None:
    args = build_args(source_url="filelist:C:/data/playlists/piano/.concat.m3u", target_url="rtmps://t/123")
    joined = " ".join(args)
    # цикл и concat-вход; -re — темп реального времени (защита от OOM при затыке
    # выхода); reconnect не нужен (локальные файлы)
    assert "-stream_loop -1" in joined
    assert "-f concat" in joined
    assert "-safe 0" in joined
    assert "-reconnect" not in joined
    assert " -re " in f" {joined} "


def test_build_args_fileloop_single_file() -> None:
    # предсклеенный mp3: цикл по ОДНОМУ файлу, без concat-деmuxer'а
    # (на ffmpeg 6.1.1 -stream_loop + concat падает на границе цикла
    # и стрим идёт без звука)
    args = build_args(source_url="fileloop:C:/data/playlists/piano/.playlist.mp3", target_url="rtmps://t/123")
    joined = " ".join(args)
    assert "-stream_loop -1" in joined
    assert "-f concat" not in joined
    assert "-reconnect" not in joined
    assert " -re " in f" {joined} "
    assert "C:/data/playlists/piano/.playlist.mp3" in args


# ---------- предсклейка в один mp3 ----------


def _fake_ffmpeg_run(monkeypatch, *, fail: bool = False):
    """Подменяет subprocess.run в модуле playlists; считает вызовы.

    При успехе создаёт выходной файл (cmd[-1]), как настоящий ffmpeg.
    """
    import streamer.playlists as playlists_mod

    calls: list[list[str]] = []

    def run(cmd, **kwargs):
        calls.append(list(cmd))

        class _Res:
            returncode = 1 if fail else 0
            stderr = b"boom" if fail else b""
            stdout = b""

        if not fail:
            Path(cmd[-1]).write_bytes(b"MERGED")
        return _Res()

    monkeypatch.setattr(playlists_mod.subprocess, "run", run)
    return calls


def test_build_merged_audio_creates_and_caches(tmp_path: Path, monkeypatch) -> None:
    from streamer.playlists import build_merged_audio

    _make_playlist(tmp_path)
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    calls = _fake_ffmpeg_run(monkeypatch)
    out = build_merged_audio(pl, str(tmp_path), "ffmpeg")
    assert out.endswith(os.path.join(".playlist.mp3"))
    assert os.path.isfile(out)
    assert Path(out).read_bytes() == b"MERGED"
    # повторный вызов — кэш по составу треков, ffmpeg не дёргается
    out2 = build_merged_audio(pl, str(tmp_path), "ffmpeg")
    assert out2 == out
    assert len(calls) == 1


def test_build_merged_audio_rebuilds_on_track_change(tmp_path: Path, monkeypatch) -> None:
    from streamer.playlists import build_merged_audio

    d = _make_playlist(tmp_path)
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    calls = _fake_ffmpeg_run(monkeypatch)
    build_merged_audio(pl, str(tmp_path), "ffmpeg")
    # трек изменён (размер+mtime) → пересклейка
    track = d / "01. a.mp3"
    track.write_bytes(b"fake-mp3-longer")
    os.utime(track, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    build_merged_audio(pl, str(tmp_path), "ffmpeg")
    assert len(calls) == 2


def test_build_merged_audio_failure_returns_empty(tmp_path: Path, monkeypatch) -> None:
    from streamer.playlists import build_merged_audio

    _make_playlist(tmp_path)
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    _fake_ffmpeg_run(monkeypatch, fail=True)
    assert build_merged_audio(pl, str(tmp_path), "ffmpeg") == ""
    # мусорный tmp не остался
    assert not os.path.isfile(os.path.join(str(tmp_path), "playlists", "tst1", ".playlist.mp3.tmp"))


def test_build_merged_audio_no_available_tracks(tmp_path: Path, monkeypatch) -> None:
    from streamer.playlists import build_merged_audio

    d = _make_playlist(tmp_path, tracks=["gone.mp3"])
    (d / "gone.mp3").unlink()
    pl = load_playlist(str(tmp_path), "tst1")
    assert pl is not None
    calls = _fake_ffmpeg_run(monkeypatch)
    # ни одного доступного трека → "" без вызова ffmpeg
    assert build_merged_audio(pl, str(tmp_path), "ffmpeg") == ""
    assert calls == []


def test_build_args_radio_unchanged() -> None:
    args = build_args(source_url="https://example.com/stream.mp3", target_url="rtmps://t/123")
    joined = " ".join(args)
    assert "-reconnect 1" in joined
    assert "-stream_loop" not in joined


# ---------- воркер: set_source с плейлистом ----------


def test_worker_set_source_playlist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from streamer.config import WorkerConfig
    from streamer.worker import StreamerWorker

    _make_playlist(tmp_path, pid="piano")
    worker = StreamerWorker.__new__(StreamerWorker)  # без __init__ — только нужные поля
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker.cfg = cfg
    worker.source = "https://example.com/old.mp3"
    worker.store = type("FakeStore", (), {"all": lambda self: []})()
    worker._started_at = 0.0
    worker._last_spawn = {}
    worker._resources_cache = None
    worker.video_encoder = "libx264"
    worker.events = type("FakeLog", (), {"add": lambda *a: None})()
    monkeypatch.setattr("streamer.worker.record", lambda *a, **k: None)

    async def _noop(self, force: bool = False) -> None:
        return None

    monkeypatch.setattr(StreamerWorker, "_sync_enabled_streams", _noop)
    monkeypatch.setattr(StreamerWorker, "_sync_data_mtimes", lambda self: None)

    st = _run(worker.set_source("playlist:piano"))
    assert worker.source == "playlist:piano"
    assert st["source"] == "playlist:piano"
    assert st["source_kind"] == "playlist"
    assert st["playlist_title"] == "Тестовый"
    # источник сохранён на диск (переживает рестарт)
    assert (tmp_path / "source.txt").read_text(encoding="utf-8").strip() == "playlist:piano"
    # неизвестный плейлист → ValueError
    with pytest.raises(ValueError):
        _run(worker.set_source("playlist:ghost"))


def _run(coro: Any) -> Any:
    import asyncio

    return asyncio.run(coro)


# ---------- ffmpeg source для плейлиста через воркер ----------


def test_worker_playlist_source_for_ffmpeg(tmp_path: Path, monkeypatch) -> None:
    from streamer import worker as worker_mod
    from streamer.config import WorkerConfig
    from streamer.worker import StreamerWorker

    _make_playlist(tmp_path, pid="piano")
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker = StreamerWorker.__new__(StreamerWorker)
    worker.cfg = cfg
    # склейка не удалась → откат на concat-файл (filelist:)
    monkeypatch.setattr(worker_mod, "build_merged_audio", lambda pl, dd, fb="": "")
    out = worker._playlist_source_for_ffmpeg("playlist:piano")
    assert out.startswith("filelist:")
    assert out.endswith(".concat.m3u")
    # склейка удалась → предсклеенный mp3 (fileloop:)
    monkeypatch.setattr(
        worker_mod, "build_merged_audio", lambda pl, dd, fb="": "/data/playlists/piano/.playlist.mp3"
    )
    out2 = worker._playlist_source_for_ffmpeg("playlist:piano")
    assert out2 == "fileloop:/data/playlists/piano/.playlist.mp3"
    # не-плейлист проходит насквозь
    assert worker._playlist_source_for_ffmpeg("https://x/y") == "https://x/y"


# ---------- клавиатура и боты ----------


def test_playlists_keyboard_marks_current() -> None:
    pls = [{"id": "piano", "title": "Фортепиано", "tracks": ["a", "b"]}]
    kb = playlists_keyboard(pls, "playlist:piano")
    row = kb["inline_keyboard"][0][0]
    assert row["text"].startswith("✓")
    assert row["callback_data"] == "p:s:piano"
    # пустой список — заглушка
    kb_empty = playlists_keyboard([], "")
    assert kb_empty["inline_keyboard"][0][0]["callback_data"] == "p:l"


class SyncCtrl:
    """Синхронный фейк воркера для sync-пути (callback_commands)."""

    def __init__(self) -> None:
        self.url = ""
        self.status_called = 0

    def status(self) -> dict[str, Any]:
        self.status_called += 1
        return {"source": "playlist:piano", "targets": []}

    def set_source(self, url: str) -> dict[str, Any]:
        self.url = url
        return {"source": url, "targets": []}

    def playlists(self) -> list[dict[str, Any]]:
        return [{"id": "piano", "title": "Фортепиано", "tracks": ["a", "b"]}]

    def events(self, count: int = 20) -> list[dict[str, Any]]:
        return []

    def reload_from_disk(self) -> dict[str, Any]:
        return {}

    def station_health(self) -> dict[str, Any]:
        return {"ok": True, "health": {}}


def test_sync_playlists_open_and_pick() -> None:
    ctrl = SyncCtrl()
    reply = handle_callback("p:l", ctrl)
    assert "плейлисты" in reply.text
    kb = reply.reply_markup or {}
    assert kb["inline_keyboard"][0][0]["callback_data"] == "p:s:piano"

    reply = handle_callback("p:s:piano", ctrl)
    assert ctrl.url == "playlist:piano"
    assert "Плейлист «Фортепиано» в эфире" in reply.text


def test_sync_playlist_unknown_raises() -> None:
    with pytest.raises(ControlSyncError):
        handle_callback("p:s:ghost", SyncCtrl())


def test_sync_playlists_none_controller() -> None:
    reply = handle_callback("p:l", None)
    assert "Плейлистов пока нет" in reply.text


# ---------- SyncRemoteController: /playlists ----------


def test_sync_remote_playlists_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    c = SyncRemoteController("http://worker:8080", "t")

    class FakeResp:
        def read(self) -> bytes:
            return json.dumps({"ok": True, "playlists": [{"id": "piano", "title": "Ф"}], "current": ""}).encode()

        def __enter__(self) -> FakeResp:
            return self

        def __exit__(self, *a: Any) -> None:
            pass

    def fake_urlopen(req: Any, timeout: float | None = None) -> FakeResp:
        assert req.full_url.endswith("/playlists")
        return FakeResp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    pls = c.playlists()
    assert pls == [{"id": "piano", "title": "Ф"}]


# ---------- встроенный плейлист из репозитория ----------


def test_bundled_piano_playlist_present() -> None:
    root = Path(__file__).resolve().parent.parent
    data_dir = str(root / "data")
    pls = list_playlists(data_dir)
    ids = [p["id"] for p in pls]
    assert "piano" in ids
    piano = next(p for p in pls if p["id"] == "piano")
    assert len(piano["tracks"]) == 4
    # все 4 трека реально лежат рядом
    base = root / "assets" / "playlists" / "piano"
    for track in piano["tracks"]:
        assert (base / track).is_file(), track
    # у встроенного плейлиста есть обложка — она показывается на сайте
    cover = base / "cover.jpg"
    assert cover.is_file()
    assert cover.read_bytes()[:3] == b"\xff\xd8\xff"  # JPEG magic


def test_bundled_mp3_are_real_audio() -> None:
    """Зипованные mp3 не побились: PK/ID3-магия и валидный zip не нужны — файлы голые."""
    base = Path(__file__).resolve().parent.parent / "assets" / "playlists" / "piano"
    for mp3 in base.glob("*.mp3"):
        head = mp3.read_bytes()[:3]
        assert head in (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"), mp3.name


def test_no_zip_in_playlists_dir() -> None:
    base = Path(__file__).resolve().parent.parent / "assets" / "playlists"
    zips = [p.name for p in base.rglob("*.zip")]
    assert zips == []


# ---------- control API: обложки плейлистов ----------


def _api_worker(tmp_path: Path, token: str = "") -> Any:
    from streamer.config import WorkerConfig
    from streamer.worker import StreamerWorker

    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = token
    return StreamerWorker(cfg)


def test_api_playlists_have_cover_flag(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    d = _make_playlist(tmp_path, pid="withcover")
    (d / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0fake")
    _make_playlist(tmp_path, pid="nocover")
    client = TestClient(_api_worker(tmp_path).build_api())
    resp = client.get("/playlists")
    assert resp.status_code == 200
    covers = {p["id"]: p.get("cover") for p in resp.json()["playlists"]}
    assert covers["withcover"] is True
    assert covers["nocover"] is False


def test_api_playlist_cover_endpoint(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    d = _make_playlist(tmp_path, pid="withcover")
    (d / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0COVERBYTES")
    client = TestClient(_api_worker(tmp_path).build_api())
    resp = client.get("/playlists/withcover/cover")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert resp.content == b"\xff\xd8\xff\xe0COVERBYTES"
    assert "max-age" in resp.headers.get("cache-control", "")
    # нет обложки → 404; неизвестный id → 404; path traversal → 404
    assert client.get("/playlists/nocover/cover").status_code == 404
    assert client.get("/playlists/ghost/cover").status_code == 404
    assert client.get("/playlists/..%2F..%2Fetc/cover").status_code in (400, 404)


def test_api_playlist_cover_requires_token(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    d = _make_playlist(tmp_path, pid="withcover")
    (d / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0fake")
    client = TestClient(_api_worker(tmp_path, token="secret").build_api())
    assert client.get("/playlists/withcover/cover").status_code == 401
    # со валидным токеном — 200
    resp = client.get("/playlists/withcover/cover", headers={"X-Control-Token": "secret"})
    assert resp.status_code == 200


def test_local_controller_playlist_cover(tmp_path: Path) -> None:
    """LocalController.reads обложку с диска; нет обложки — ControllerError."""
    import asyncio

    from bot.controller import ControllerError, LocalController
    from streamer.config import WorkerConfig
    from streamer.worker import StreamerWorker

    d = _make_playlist(tmp_path, pid="withcover")
    (d / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\ndata")
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    worker = StreamerWorker.__new__(StreamerWorker)
    worker.cfg = cfg
    ctrl = LocalController(worker)
    assert asyncio.run(ctrl.playlist_cover("withcover")) == b"\x89PNG\r\n\x1a\ndata"
    with pytest.raises(ControllerError):
        asyncio.run(ctrl.playlist_cover("nocover"))
    with pytest.raises(ControllerError):
        asyncio.run(ctrl.playlist_cover("ghost"))
