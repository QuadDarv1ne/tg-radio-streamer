"""Раздельные эфиры: платформы (Telegram / VK Play и др.), воркер и оба пути бота.

Регрессия от 28.12.2026: у цели vkplay был индивидуальный источник, который
перекрывал общий PUT /source — пользователь считал, что «станции не
переключаются». Экран «Раздельные эфиры» даёт явное управление платформами.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock

import pytest
import streamer.worker as worker_mod
from aiogram.types import InlineKeyboardMarkup
from bot.platforms import PLATFORM_OTHER, PLATFORM_TG, target_platform
from bot.stations import STATION_BY_ID
from streamer.config import WorkerConfig
from streamer.worker import StreamerWorker
from tests.test_streamer import FakeProc

# ---------- платформы ----------


def test_target_platform_by_url() -> None:
    assert target_platform("rtmps://dc4-1.rtmp.t.me/s/2420:KEY") == PLATFORM_TG
    assert target_platform("rtmps://dc4-1.rtmp.t.me/s/x") == PLATFORM_TG
    assert target_platform("rtmp://vsu.mycdn.me/input/123") == PLATFORM_OTHER
    assert target_platform("") == PLATFORM_OTHER
    # url_masked маскирует ключ, но не хост
    assert target_platform("rtmps://dc4-1.rtmp.t.me/s/***") == PLATFORM_TG


# ---------- воркер: set_platform_source ----------


def _make_worker(tmp_path, monkeypatch, *, fanout: bool = False) -> StreamerWorker:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))

    async def _no_orphans(url: str) -> int:
        return 0

    # иначе на Windows тест дёргает реальный PowerShell-путь снятия зомби-ffmpeg
    monkeypatch.setattr(worker_mod, "kill_orphan_ffmpeg_publishers_async", _no_orphans)
    # control_token="" — иначе CONTROL_TOKEN из локального .env даёт 401 в API-тестах
    return StreamerWorker(
        WorkerConfig(data_dir=str(tmp_path), video_mode="black", ffmpeg_fanout=fanout, control_token="")
    )


def test_set_platform_source_applies_to_all_platform_targets(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.store.upsert("hizhina", "rtmps://dc4-1.rtmp.t.me/s/2420:K", enabled=False)
    worker.store.upsert("zametki", "rtmps://dc4-1.rtmp.t.me/s/2159:K", enabled=False)
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=False)
    st = asyncio.run(worker.set_platform_source(PLATFORM_TG, "chanson"))
    rows = {t["name"]: t for t in st["targets"]}
    assert "chanson.hostingradio.ru" in rows["hizhina"]["source"]
    assert "chanson.hostingradio.ru" in rows["zametki"]["source"]
    assert rows["vkplay"]["source"] == ""  # другая платформа не тронута


def test_set_platform_source_empty_resets(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=False)
    asyncio.run(worker.set_platform_source(PLATFORM_OTHER, "rp_main"))
    st = asyncio.run(worker.set_platform_source(PLATFORM_OTHER, ""))
    row = next(t for t in st["targets"] if t["name"] == "vkplay")
    assert row["source"] == ""


def test_set_platform_source_unknown_platform(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Платформа"):
        asyncio.run(worker.set_platform_source("bogus", "rp_main"))


def test_set_platform_source_no_targets(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Целей платформы"):
        asyncio.run(worker.set_platform_source(PLATFORM_OTHER, "rp_main"))


def test_set_platform_source_rejects_bad_url(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=False)
    with pytest.raises(ValueError, match="Источник платформы"):
        asyncio.run(worker.set_platform_source(PLATFORM_OTHER, "ftp://bad"))


def test_set_platform_source_unavailable_stream(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (False, "timeout"))
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=False)
    with pytest.raises(ValueError, match="недоступен"):
        asyncio.run(worker.set_platform_source(PLATFORM_OTHER, "rp_main"))


def test_platform_groups_spawn_separate_ffmpeg(tmp_path, monkeypatch) -> None:
    """Разные платформы с разными источниками — отдельные процессы; одинаковый источник — tee."""
    worker = _make_worker(tmp_path, monkeypatch, fanout=True)
    worker.store.upsert("hizhina", "rtmps://dc4-1.rtmp.t.me/s/1:K", enabled=True)
    worker.store.upsert("zametki", "rtmps://dc4-1.rtmp.t.me/s/2:K", enabled=True)
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=True)
    asyncio.run(worker.set_platform_source(PLATFORM_OTHER, "rp_main"))
    # hizhina+zametki (общий источник) — fanout, vkplay (свой) — отдельный
    assert worker.processes["hizhina"] is worker.processes["zametki"]
    assert worker.processes["vkplay"] is not worker.processes["hizhina"]


def test_api_platform_source_endpoint(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    worker = _make_worker(tmp_path, monkeypatch)
    worker.cfg.control_token = ""  # локальный .env машины не должен ломать API-тест
    worker.store.upsert("vkplay", "rtmp://vsu.mycdn.me/input/1", enabled=False)
    client = TestClient(worker.build_api())
    resp = client.post("/platforms/other/source", json={"url": "rp_main"})
    assert resp.status_code == 200
    row = next(t for t in resp.json()["targets"] if t["name"] == "vkplay")
    assert row["source"] == "https://stream.radioparadise.com/aac-320"
    resp = client.post("/platforms/bogus/source", json={"url": ""})
    assert resp.status_code == 400


# ---------- контроллеры ----------


def test_controllers_have_platform_source_method() -> None:
    from bot.control_sync import SyncRemoteController
    from bot.controller import Controller, LocalController, OfflineController, RemoteController

    for cls in (Controller, LocalController, RemoteController, OfflineController):
        assert hasattr(cls, "set_platform_source")
    assert hasattr(SyncRemoteController, "set_platform_source")


# ---------- клавиатуры ----------


def _status_targets() -> list[dict[str, Any]]:
    return [
        {
            "name": "hizhina",
            "url_masked": "rtmps://dc4-1.rtmp.t.me/s/***",
            "enabled": True,
            "running": True,
            "uptime": 10,
            "restarts": 0,
            "last_error": "",
            "last_spawn_ago": 0,
            "preset": "",
            "source": "",
        },
        {
            "name": "zametki",
            "url_masked": "rtmps://dc4-1.rtmp.t.me/s/***",
            "enabled": True,
            "running": True,
            "uptime": 10,
            "restarts": 0,
            "last_error": "",
            "last_spawn_ago": 0,
            "preset": "",
            "source": "",
        },
        {
            "name": "vkplay",
            "url_masked": "rtmp://vsu.mycdn.me/input/***",
            "enabled": True,
            "running": False,
            "uptime": 0,
            "restarts": 0,
            "last_error": "",
            "last_spawn_ago": -1,
            "preset": "vk",
            "source": "https://s3.radiostreams.ru/novogodneeradio",
        },
    ]


def test_split_streams_keyboard_rows() -> None:
    from bot.keyboards import split_streams_keyboard

    kb = split_streams_keyboard(_status_targets(), common_source="")
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    # платформы с целями: tg и other
    assert "pl:tg" in datas and "pl:other" in datas
    texts = [b["text"] for row in kb["inline_keyboard"] for b in row]
    assert any("Telegram-каналы" in t for t in texts)
    assert any("Другие платформы" in t for t in texts)


def test_split_streams_keyboard_empty_catalog_shows_no_platforms() -> None:
    from bot.keyboards import split_streams_keyboard

    kb = split_streams_keyboard([], common_source="")
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "pl:tg" not in datas and "pl:other" not in datas


def test_platform_source_keyboard_pagination_and_reset() -> None:
    from bot.keyboards import platform_source_keyboard

    kb = platform_source_keyboard("other", page=0, target_source="https://s3.radiostreams.ru/novogodneeradio")
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert any(d.startswith("pr:other:") for d in datas)
    assert "prp:other" in datas and "pls:other:1" in datas and "pl" in datas


def test_main_keyboard_has_split_streams_button() -> None:
    from bot.keyboards import main_keyboard

    assert any(b.get("callback_data") == "pl" for row in main_keyboard()["inline_keyboard"] for b in row)


# ---------- тексты ----------


def test_format_split_streams_and_platform() -> None:
    from bot.target_settings import format_platform_settings, format_split_streams

    text = format_split_streams(_status_targets(), "https://stream.radioparadise.com/aac-320")
    assert "Раздельные эфиры" in text
    assert "hizhina" in text and "vkplay" in text

    ptext = format_platform_settings(PLATFORM_OTHER, _status_targets(), "https://stream.radioparadise.com/aac-320")
    assert "vkplay" in ptext and "Своя станция" in ptext


def test_format_platform_source_applied() -> None:
    from bot.target_settings import format_platform_source_applied

    st = {"targets": _status_targets()}
    text = format_platform_source_applied(PLATFORM_OTHER, "rp_main", st)
    assert "Radio Paradise" in text
    reset = format_platform_source_applied(PLATFORM_OTHER, "", st)
    assert "общий эфир" in reset


# ---------- sync-путь (Netlify) ----------


class _FakeSyncCtrl:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.targets = _status_targets()

    def status(self) -> dict[str, Any]:
        return {"ok": True, "source": "https://stream.radioparadise.com/aac-320", "targets": self.targets}

    def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        self.calls.append((platform, url))
        resolved = STATION_BY_ID[url].url if url in STATION_BY_ID else url
        for t in self.targets:
            from bot.platforms import target_platform

            if target_platform(t["url_masked"]) == platform:
                t["source"] = resolved
        return self.status()

    def station_health(self) -> dict[str, Any]:
        return {"health": {}}


def test_sync_handle_callback_split_streams() -> None:
    from bot.callback_commands import handle_callback

    ctrl = _FakeSyncCtrl()
    reply = handle_callback("pl", ctrl)
    assert "Раздельные эфиры" in reply.text
    assert "pl:tg" in str(reply.reply_markup)

    reply = handle_callback("pl:other", ctrl)
    assert "vkplay" in reply.text
    assert "pr:other:" in str(reply.reply_markup)

    reply = handle_callback("pr:other:rp_main", ctrl)
    assert ("other", "rp_main") in ctrl.calls
    assert "Radio Paradise" in reply.text

    reply = handle_callback("prp:other", ctrl)
    assert ("other", "") in ctrl.calls
    assert "общий эфир" in reply.text.lower()

    reply = handle_callback("pls:other:0", ctrl)
    assert "pr:other:" in str(reply.reply_markup)


# ---------- aiogram-путь (Vercel webhook) ----------


class _FakeAsyncCtrl:
    """Достаточно Controller API для aiogram-хендлеров платформ."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.targets = _status_targets()

    async def status(self) -> dict[str, Any]:
        return {"ok": True, "source": "https://stream.radioparadise.com/aac-320", "targets": self.targets}

    async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
        self.calls.append((platform, url))
        resolved = STATION_BY_ID[url].url if url in STATION_BY_ID else url
        for t in self.targets:
            from bot.platforms import target_platform

            if target_platform(t["url_masked"]) == platform:
                t["source"] = resolved
        return await self.status()

    async def station_health(self) -> dict[str, Any]:
        return {"ok": True, "health": {}}


class _FakeMessage:
    def __init__(self) -> None:
        self.edits: list[tuple[str, Any]] = []

    async def edit_text(self, text: str, reply_markup: Any = None) -> None:
        self.edits.append((text, reply_markup))

    async def answer(self, text: str, reply_markup: Any = None) -> None:
        self.edits.append((text, reply_markup))


class _FakeCallback:
    def __init__(self, data: str) -> None:
        self.data = data
        self.message = _FakeMessage()
        self.answers: list[str] = []

    async def answer(self, text: str = "", show_alert: bool = False) -> None:
        self.answers.append(text)


@pytest.mark.anyio
async def test_aiogram_split_streams_flow() -> None:
    from bot.handlers import cb_platform_open, cb_platform_source_apply, cb_platform_source_reset, cb_split_streams_open

    ctrl = _FakeAsyncCtrl()

    def kb_datas(markup: Any) -> list[str]:
        return [b.callback_data for row in markup.inline_keyboard for b in row]

    cb = _FakeCallback("pl")
    await cb_split_streams_open(cb, ctrl)  # type: ignore[arg-type]
    text, markup = cb.message.edits[0]
    assert "Раздельные эфиры" in text
    assert isinstance(markup, InlineKeyboardMarkup)
    datas = kb_datas(markup)
    assert "pl:tg" in datas and "pl:other" in datas

    cb = _FakeCallback("pl:other")
    await cb_platform_open(cb, ctrl)  # type: ignore[arg-type]
    text, markup = cb.message.edits[0]
    assert "vkplay" in text
    assert any(d and d.startswith("pr:other:") for d in kb_datas(markup))

    cb = _FakeCallback("pr:other:rp_main")
    await cb_platform_source_apply(cb, ctrl)  # type: ignore[arg-type]
    assert ("other", "rp_main") in ctrl.calls
    text = cb.message.edits[-1][0]
    assert "Radio Paradise" in text

    cb = _FakeCallback("prp:other")
    await cb_platform_source_reset(cb, ctrl)  # type: ignore[arg-type]
    assert ("other", "") in ctrl.calls
    text = cb.message.edits[-1][0]
    assert "общий эфир" in text.lower()


@pytest.mark.anyio
async def test_aiogram_platform_unknown_station() -> None:
    from bot.handlers import cb_platform_source_apply

    ctrl = _FakeAsyncCtrl()
    cb = _FakeCallback("pr:other:no_such")
    await cb_platform_source_apply(cb, ctrl)  # type: ignore[arg-type]
    assert not ctrl.calls
    assert cb.answers == ["Неизвестная станция"]


def test_remote_controller_path_builds_platform_url() -> None:
    """RemoteController шлёт POST /platforms/<id>/source (путь Vercel)."""
    from bot.controller import RemoteController

    async def _scenario() -> None:
        ctrl = RemoteController("http://worker:8080", "token")
        ctrl._request = MagicMock(return_value=asyncio.Future())  # type: ignore[method-assign]
        ctrl._request.return_value.set_result({"ok": True})
        await ctrl.set_platform_source(PLATFORM_TG, "")
        args, kwargs = ctrl._request.call_args
        assert args[0] == "POST" and args[1] == "/platforms/tg/source"

    asyncio.run(_scenario())
