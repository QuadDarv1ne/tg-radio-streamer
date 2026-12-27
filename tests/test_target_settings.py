"""Тесты настроек цели: пресеты качества и отдельные источники (п.1 и п.2)."""

from __future__ import annotations

import asyncio
import json

import pytest
import streamer.worker as worker_mod
from streamer.config import WorkerConfig
from streamer.presets import DEFAULT_PRESET, VIDEO_PRESETS, get_preset, preset_params, validate_preset_id
from streamer.targets import TargetStore
from streamer.worker import StreamerWorker
from tests.test_streamer import FakeProc

# ---------- presets ----------


def test_presets_catalog() -> None:
    assert set(VIDEO_PRESETS) >= {"tg", "vk", "hd", DEFAULT_PRESET}
    tg = get_preset("tg")
    assert tg.video_size == "640x360" and tg.video_fps == "10" and tg.video_bitrate == "80k"
    vk = get_preset("vk")
    # рекомендации VK: 30 fps, ключ. кадр 2 c => GOP = 2*fps = 60
    assert vk.video_fps == "30" and vk.video_bitrate == "800k"
    hd = get_preset("hd")
    assert hd.video_size == "1920x1080" and hd.note  # предупреждение о CPU
    default = get_preset("")
    assert default.video_size == "" and default.video_fps == ""


def test_preset_params_override() -> None:
    # пресет перекрывает глобальные
    assert preset_params("vk", size="1x1", fps="5", bitrate="1k") == ("640x360", "30", "800k")
    # дефолт: берём глобальные
    assert preset_params("", size="1x1", fps="5", bitrate="1k") == ("1x1", "5", "1k")


def test_validate_preset_id() -> None:
    validate_preset_id("tg")
    validate_preset_id("")
    with pytest.raises(ValueError, match="Неизвестный пресет"):
        validate_preset_id("bogus")


# ---------- TargetStore: preset и source переживают запись/перезагрузку ----------


def test_target_store_preset_and_source_roundtrip(tmp_path) -> None:
    path = str(tmp_path / "targets.json")
    store = TargetStore(path)
    store.upsert("tg", "rtmps://x/y:KEY")
    store.set_preset("tg", "vk")
    store.set_source_for("tg", "rp_main")
    reloaded = TargetStore(path)
    t = reloaded.get("tg")
    assert t is not None
    assert t.preset == "vk" and t.source == "rp_main"


def test_target_store_preset_unknown_id_in_file(tmp_path) -> None:
    """Мусорный пресет в файле не роняет загрузку; воркер валидирует при установке."""
    path = tmp_path / "targets.json"
    path.write_text(
        json.dumps({"tg": {"url": "rtmps://x", "enabled": True, "preset": "weird", "source": ""}}),
        encoding="utf-8",
    )
    store = TargetStore(str(path))
    t = store.get("tg")
    assert t is not None and t.preset == "weird"  # сохраняется как есть
    with pytest.raises(ValueError, match="Неизвестный пресет"):
        asyncio.run(_set_preset(tmp_path, "tg", "weird"))


async def _set_preset(tmp_path, name: str, preset: str) -> dict:
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black")
    worker = StreamerWorker(cfg)
    return await worker.set_target_preset(name, preset)


# ---------- воркер: set_target_preset / set_target_source ----------


def test_set_target_preset_updates_store_and_restarts(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    asyncio.run(worker.start("tg"))
    st = asyncio.run(worker.set_target_preset("tg", "vk"))
    row = next(t for t in st["targets"] if t["name"] == "tg")
    assert row["preset"] == "vk"
    assert worker.store.get("tg").preset == "vk"


def test_set_target_preset_rejects_unknown_target(tmp_path) -> None:
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    with pytest.raises(ValueError, match="не найдена"):
        asyncio.run(worker.set_target_preset("ghost", "vk"))


def test_set_target_source_by_station_id(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    asyncio.run(worker.start("tg"))
    st = asyncio.run(worker.set_target_source("tg", "rp_main"))
    row = next(t for t in st["targets"] if t["name"] == "tg")
    assert row["source"] == "https://stream.radioparadise.com/aac-320"


def test_set_target_source_empty_resets(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    asyncio.run(worker.set_target_source("tg", "rp_main"))
    st = asyncio.run(worker.set_target_source("tg", ""))
    row = next(t for t in st["targets"] if t["name"] == "tg")
    assert row["source"] == ""


def test_set_target_source_rejects_bad_url(tmp_path) -> None:
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    with pytest.raises(ValueError, match="Источник цели"):
        asyncio.run(worker.set_target_source("tg", "ftp://bad"))


def test_set_target_source_unavailable_stream(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (False, "timeout"))
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=True)
    with pytest.raises(ValueError, match="недоступен"):
        asyncio.run(worker.set_target_source("tg", "rp_main"))


# ---------- группы спавна ----------


def test_stream_groups_by_preset_and_source(tmp_path) -> None:
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("a", "rtmps://a", enabled=True)
    worker.store.upsert("b", "rtmps://b", enabled=True)
    worker.store.set_preset("b", "vk")
    worker.store.upsert("c", "rtmps://c", enabled=True)
    worker.store.set_source_for("c", "rp_main")
    groups = worker._stream_groups(worker._enabled_targets())
    names = [sorted(t.name for t in g) for g in groups]
    assert ["a"] in names and ["b"] in names and ["c"] in names


def test_stream_groups_default_merged(tmp_path) -> None:
    """Цели без пресета и без своего источника — одна группа."""
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("a", "rtmps://a", enabled=True)
    worker.store.upsert("b", "rtmps://b", enabled=True)
    groups = worker._stream_groups(worker._enabled_targets())
    assert len(groups) == 1 and {t.name for t in groups[0]} == {"a", "b"}


def test_groups_match_detects_missing_proc(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("a", "rtmps://a", enabled=True)
    want = worker._stream_groups(worker._enabled_targets())
    assert worker._groups_match(want) is False  # процессы ещё не запущены
    asyncio.run(worker._spawn(worker.store.get("a")))
    assert worker._groups_match(want) is True


def test_sync_splits_groups_into_separate_procs(tmp_path, monkeypatch) -> None:
    """Разные пресеты → разные ffmpeg-процессы; одинаковые — общий fanout."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black", ffmpeg_fanout=True))
    worker.store.upsert("tg", "rtmps://a", enabled=True)
    worker.store.upsert("vk", "rtmps://b", enabled=True)
    worker.store.set_preset("vk", "vk")
    asyncio.run(worker._sync_enabled_streams(force=True))
    proc_tg = worker.processes["tg"]
    proc_vk = worker.processes["vk"]
    assert proc_tg is not proc_vk  # отдельные процессы
    # а одинаковые конфигурации дают tee
    worker.store.set_preset("vk", "")
    asyncio.run(worker._sync_enabled_streams(force=True))
    assert worker.processes["tg"] is worker.processes["vk"]
    assert worker._fanout_names == ("tg", "vk")


def test_preset_changes_ffmpeg_args(tmp_path, monkeypatch) -> None:
    """vk-пресет даёт 30fps/800k в аргументах ffmpeg; дефолт — настройки .env."""
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", video_fps="10", video_bitrate="80k")
    worker = StreamerWorker(cfg)
    worker.store.upsert("vk", "rtmps://a", enabled=True)
    worker.store.set_preset("vk", "vk")
    kwargs = asyncio.run(worker._ffmpeg_encode_kwargs_async([worker.store.get("vk")]))
    assert kwargs["video_fps"] == "30" and kwargs["video_bitrate"] == "800k"
    worker.store.set_preset("vk", "")
    kwargs = asyncio.run(worker._ffmpeg_encode_kwargs_async([worker.store.get("vk")]))
    assert kwargs["video_fps"] == "10" and kwargs["video_bitrate"] == "80k"


def test_target_source_changes_source_url(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://a", enabled=True)
    worker.store.set_source_for("tg", "https://stream.example/x")
    kwargs = asyncio.run(worker._ffmpeg_encode_kwargs_async([worker.store.get("tg")]))
    assert kwargs["source_url"] == "https://stream.example/x"


# ---------- control API ----------


def test_api_target_preset_and_source_endpoints(tmp_path, monkeypatch) -> None:
    from fastapi.testclient import TestClient

    monkeypatch.setattr(worker_mod, "FFmpegProcess", FakeProc)
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    cfg = WorkerConfig(data_dir=str(tmp_path), video_mode="black", control_token="")
    worker = StreamerWorker(cfg)
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=False)
    client = TestClient(worker.build_api())

    resp = client.post("/targets/tg/preset", json={"preset": "vk"})
    assert resp.status_code == 200
    assert resp.json()["targets"][0]["preset"] == "vk"

    resp = client.post("/targets/tg/preset", json={"preset": "bogus"})
    assert resp.status_code == 400

    resp = client.post("/targets/tg/source", json={"url": "rp_main"})
    assert resp.status_code == 200
    assert resp.json()["targets"][0]["source"] == "https://stream.radioparadise.com/aac-320"

    resp = client.post("/targets/tg/source", json={"url": ""})
    assert resp.status_code == 200 and resp.json()["targets"][0]["source"] == ""


def test_status_includes_preset_and_source(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(worker_mod, "probe_radio_url", lambda url, **kw: (True, "audio/aac"))
    worker = StreamerWorker(WorkerConfig(data_dir=str(tmp_path), video_mode="black"))
    worker.store.upsert("tg", "rtmps://x/y:KEY", enabled=False)
    asyncio.run(worker.set_target_preset("tg", "vk"))
    asyncio.run(worker.set_target_source("tg", "rp_main"))
    st = worker.status()
    row = next(t for t in st["targets"] if t["name"] == "tg")
    assert row["preset"] == "vk"
    assert row["source"] == "https://stream.radioparadise.com/aac-320"


# ---------- контроллеры: методы проходят в Remote/Sync ----------


def test_controllers_have_target_settings_methods() -> None:
    from bot.control_sync import SyncRemoteController
    from bot.controller import Controller, LocalController, OfflineController, RemoteController

    for cls in (Controller, LocalController, RemoteController, OfflineController):
        assert hasattr(cls, "set_target_preset") and hasattr(cls, "set_target_source")
    assert hasattr(SyncRemoteController, "set_target_preset")
    assert hasattr(SyncRemoteController, "set_target_source")


# ---------- клавиатуры и тексты ----------


def test_target_settings_keyboards() -> None:
    from bot.keyboards import target_preset_keyboard, target_settings_keyboard, target_source_keyboard

    kb = target_settings_keyboard([{"name": "tg", "preset": "vk"}, {"name": "vk", "preset": ""}])
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "ts:tg" in datas and "ts:vk" in datas

    kb = target_preset_keyboard("tg", "vk")
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert "tp:tg:vk" in datas and "tp:tg:" in datas

    kb = target_source_keyboard("tg", page=0, target_source="https://stream.radioparadise.com/aac-320")
    datas = [b["callback_data"] for row in kb["inline_keyboard"] for b in row]
    assert any(d.startswith("tr:tg:") for d in datas)
    assert "trp:tg" in datas and "tsrc:tg:0" in datas


def test_format_target_settings_text() -> None:
    from bot.target_settings import format_target_settings

    t = {"name": "tg", "preset": "vk", "source": "", "running": True, "uptime": 61}
    text = format_target_settings(t, "https://stream.radioparadise.com/aac-320")
    assert "Цель tg" in text and "VK стандарт" in text and "Общий эфир" in text
    t["preset"] = "hd"
    text = format_target_settings(t, "")
    assert "Нужно 4+ vCPU" in text  # предупреждение пресета HD
    t["source"] = "https://stream.example/x"
    text = format_target_settings(t, "")
    assert "Свой источник" in text


def test_sync_handle_callback_target_settings(monkeypatch) -> None:
    """Sync-путь: tst → ts → tp / tsrc → tr обрабатываются без сети (кроме ctrl)."""
    from bot.callback_commands import handle_callback
    from bot.control_sync import SyncRemoteController

    calls: list[tuple] = []

    class FakeCtrl:
        def status(self):
            return {
                "ok": True,
                "source": "https://stream.radioparadise.com/aac-320",
                "targets": [
                    {
                        "name": "tg",
                        "url_masked": "rtmps://x:***",
                        "enabled": True,
                        "running": False,
                        "uptime": 0,
                        "restarts": 0,
                        "last_error": "",
                        "last_spawn_ago": -1,
                        "preset": "",
                        "source": "",
                    }
                ],
            }

        def set_target_preset(self, name, preset):
            calls.append(("preset", name, preset))
            st = self.status()
            st["targets"][0]["preset"] = preset
            return st

        def set_target_source(self, name, url):
            calls.append(("source", name, url))
            st = self.status()
            st["targets"][0]["source"] = "https://stream.radioparadise.com/aac-320" if url else ""
            return st

        def station_health(self):
            return {"health": {}}

    ctrl = FakeCtrl()  # тип не проверяется: duck-typing как в боте
    reply = handle_callback("tst", ctrl)  # список целей
    assert "ts:tg" in str(reply.reply_markup)
    reply = handle_callback("ts:tg", ctrl)  # экран цели
    assert "Качество видео" in reply.text
    reply = handle_callback("tp:tg:vk", ctrl)  # пресет
    assert ("preset", "tg", "vk") in calls and "VK стандарт" in reply.text
    reply = handle_callback("tsrc:tg:0", ctrl)  # страницы станций
    assert "tr:tg:" in str(reply.reply_markup)
    reply = handle_callback("tr:tg:rp_main", ctrl)  # станция цели
    assert ("source", "tg", "rp_main") in calls
    reply = handle_callback("trp:tg", ctrl)  # сброс на общий
    assert ("source", "tg", "") in calls
    del SyncRemoteController  # импорт держит модуль подключённым


def test_sync_callbacks_unknown_preset_raises(monkeypatch) -> None:
    from bot.callback_commands import handle_callback

    class FakeCtrl:
        def status(self):
            return {
                "source": "",
                "targets": [{"name": "tg", "preset": "", "source": "", "running": False, "uptime": 0}],
            }

        def set_target_preset(self, name, preset):
            from streamer.presets import validate_preset_id

            validate_preset_id(preset)
            return self.status()

    with pytest.raises(Exception, match="Неизвестный пресет"):
        handle_callback("tp:tg:bogus", FakeCtrl())
