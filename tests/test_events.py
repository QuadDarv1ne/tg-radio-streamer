"""Журнал событий воркера: streamer/events.py + GET /events + контроллеры + бот."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import streamer.worker as worker_mod
from bot.callback_commands import handle_callback
from bot.control_sync import SyncRemoteController
from bot.controller import Controller, LocalController, OfflineController, RemoteController
from bot.events_format import EVENT_LABELS, format_events
from bot.keyboards import main_keyboard
from bot.text_commands import handle_text_command
from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.events import EventLog, record
from streamer.worker import StreamerWorker
from tests.test_streamer import FakeProc

# ---------- EventLog: базовое поведение ----------


def test_eventlog_add_and_recent_roundtrip(tmp_path) -> None:
    log = EventLog(str(tmp_path))
    log.add("stream_down", "код 1", name="hizhina")
    log.add("stream_ok", name="hizhina")
    rows = log.recent(10)
    assert rows[0]["kind"] == "stream_ok"  # новые сверху
    assert rows[1]["kind"] == "stream_down"
    assert rows[1]["name"] == "hizhina"
    assert rows[1]["detail"] == "код 1"
    # персистентность: новый экземпляр читает те же данные
    fresh = EventLog(str(tmp_path))
    assert len(fresh.recent(10)) == 2


def test_eventlog_ring_limit_and_clamp(tmp_path) -> None:
    log = EventLog(str(tmp_path), limit=25)  # min limit = 10
    for i in range(30):
        log.add("reload", f"#{i}")
    rows = log.recent(500)
    assert len(rows) == 25  # кольцевой буфер
    assert rows[0]["detail"] == "#29"  # свежие сверху
    assert len(json.loads((tmp_path / "events.json").read_text("utf-8"))) == 25


def test_eventlog_corrupt_file_falls_back_to_empty(tmp_path) -> None:
    (tmp_path / "events.json").write_text("{битый json", encoding="utf-8")
    log = EventLog(str(tmp_path))
    assert log.recent() == []
    log.add("reload")  # и продолжает работать
    assert len(log.recent()) == 1


def test_eventlog_unknown_kind_becomes_reload_and_fields_trimmed(tmp_path) -> None:
    log = EventLog(str(tmp_path))
    row = log.add("bogus_kind", "x" * 500, name="n" * 100)
    assert row["kind"] == "reload"
    assert len(row["detail"]) == 200
    assert len(row["name"]) == 32
    assert abs(int(row["ts"]) - time.time()) < 60


def test_record_never_raises(tmp_path) -> None:
    record(None, "reload")  # None — тихий no-op

    class Boom:
        def add(self, kind: str, detail: str = "", name: str = "") -> dict[str, object]:
            raise RuntimeError("boom")

    record(Boom(), "reload")  # исключение глотается
    log = EventLog(str(tmp_path))
    record(log, "reload", "ok")
    assert len(log.recent()) == 1


# ---------- API /events ----------


def _make_worker(tmp_path, monkeypatch) -> StreamerWorker:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))

    async def _no_orphans(url: str) -> int:
        return 0

    monkeypatch.setattr(worker_mod, "kill_orphan_ffmpeg_publishers_async", _no_orphans)
    return StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black", control_token=""))


def test_api_events_requires_token(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.cfg.control_token = "secret"
    client = TestClient(worker.build_api())
    resp = client.get("/events")
    assert resp.status_code == 401
    resp = client.get("/events", headers={"X-Control-Token": "secret"})
    assert resp.status_code == 200


def test_api_events_count_bounds_and_payload(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    for i in range(5):
        worker.events.add("reload", f"#{i}")
    client = TestClient(worker.build_api())
    resp = client.get("/events?count=2")
    body = resp.json()
    assert resp.status_code == 200
    assert body["ok"] is True
    assert len(body["events"]) == 2
    assert body["events"][0]["detail"] == "#4"
    # границы параметра
    assert client.get("/events?count=0").status_code == 422
    assert client.get("/events?count=999").status_code == 422


# ---------- события в ключевых точках воркера ----------


def test_worker_records_reload_and_probe(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    asyncio.run(worker.reload_from_disk())
    rows = worker.events.recent()
    assert rows[0]["kind"] == "reload"


def test_worker_records_start_stop_and_source(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.store.upsert("tg1", "rtmps://dc4-1.rtmp.t.me/s/1:K", enabled=False)
    asyncio.run(worker.start("tg1"))
    asyncio.run(worker.stop("tg1"))
    kinds = [r["kind"] for r in worker.events.recent(10)]
    assert "start_one" in kinds
    assert "stop_one" in kinds
    asyncio.run(worker.set_source("https://example.test/stream.mp3"))
    rows = worker.events.recent(5)
    assert rows[0]["kind"] == "source_change"
    assert "example.test" in rows[0]["detail"]


def test_worker_records_add_remove_preset(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    asyncio.run(worker.add_target("vk1", "rtmp://vsu.mycdn.me/input/1"))
    asyncio.run(worker.add_target("vk1", "rtmp://vsu.mycdn.me/input/2"))  # ротация
    kinds = [r["kind"] for r in worker.events.recent(10)]
    assert "target_add" in kinds
    assert "key_rotate" in kinds
    asyncio.run(worker.remove_target("vk1"))
    assert worker.events.recent(3)[0]["kind"] == "target_remove"
    worker.store.upsert("vk2", "rtmp://vsu.mycdn.me/input/3", enabled=False)
    asyncio.run(worker.set_target_preset("vk2", "vk"))
    assert worker.events.recent(3)[0]["kind"] == "preset_change"


# ---------- контроллеры ----------


def test_controllers_have_events_method() -> None:
    for cls in (Controller, LocalController, RemoteController, OfflineController):
        assert hasattr(cls, "events")
    assert hasattr(SyncRemoteController, "events")


def test_local_controller_events(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.events.add("reload", "smoke")
    ctrl = LocalController(worker)
    rows = asyncio.run(ctrl.events(5))
    assert rows[0]["detail"] == "smoke"


def test_offline_controller_events_empty() -> None:
    assert asyncio.run(OfflineController().events()) == []


# ---------- sync-путь (Netlify) ----------


class _FakeSync(SyncRemoteController):
    """Только методы без сети: events делегирует _request."""

    def __init__(self) -> None:  # не звать super().__init__ с сетевыми параметрами
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._responses: list[dict[str, Any]] = []

    def _request(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        self.calls.append((method, {"path": path, **kw}))
        return self._responses.pop(0)


def test_sync_controller_events_builds_get() -> None:
    fake = _FakeSync.__new__(_FakeSync)
    fake.calls = []
    fake._responses = [{"ok": True, "events": [{"ts": 1, "kind": "reload"}]}]
    rows = fake.events(30)
    assert rows[0]["kind"] == "reload"
    method, info = fake.calls[0]
    assert method == "GET"
    assert info["path"] == "/events?count=30"


# ---------- формат для Telegram ----------


def test_format_events_labels_and_order() -> None:
    now = time.time()
    rows = [
        {"ts": now - 30, "kind": "stream_ok", "name": "hizhina"},
        {"ts": now - 90, "kind": "stream_down", "name": "hizhina", "detail": "код 1"},
        {"ts": now - 3600, "kind": "source_change", "name": "", "detail": "https://x/y"},
    ]
    text = format_events(rows)
    assert "🗂 Журнал событий" in text
    assert "🟢" in text and "🔴" in text and "📻" in text
    assert "hizhina" in text
    assert "30с назад" in text  # fmt_duration без пробела перед «с»
    assert text.index("восстановлено") < text.index("падение")  # новые сверху


def test_format_events_empty_and_unknown_kind() -> None:
    empty = format_events([])
    assert "Событий пока нет" in empty
    text = format_events([{"ts": time.time(), "kind": "???", "name": "", "detail": ""}])
    assert "???" in text
    from streamer.events import EVENT_TYPES

    assert set(EVENT_TYPES) == set(EVENT_LABELS)


def test_format_events_html_escapes() -> None:
    text = format_events([{"ts": time.time(), "kind": "reload", "name": "<b>", "detail": "<i>x</i>"}])
    assert "<b>&lt;b&gt;</b>" in text
    assert "<i>x</i>&lt;/i&gt;" not in text


# ---------- бот: текстовая команда и колбэк (sync-путь) ----------


class _SyncCtrl:
    """Заглушка контроллера для handle_text_command/handle_callback."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = [{"ts": time.time(), "kind": "reload", "name": "", "detail": "тест"}]

    def events(self, count: int = 20) -> list[dict[str, Any]]:
        return self._events[:count]


def test_text_command_events() -> None:
    ctrl = _SyncCtrl()
    reply = handle_text_command("/events", ctrl)
    assert "Журнал событий" in reply.text


def test_callback_events() -> None:
    ctrl = _SyncCtrl()
    reply = handle_callback("ev", ctrl, user_id=1)
    assert "Журнал событий" in reply.text


def test_main_keyboard_has_events_button() -> None:
    kb = main_keyboard()
    flat = [btn for row in kb["inline_keyboard"] for btn in row]
    assert any(btn.get("callback_data") == "ev" for btn in flat)
