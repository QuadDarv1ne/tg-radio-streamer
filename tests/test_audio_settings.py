"""Runtime-настройки звука: стор на диске, API воркера, клавиатуры и оба пути бота."""

from __future__ import annotations

import json
from typing import Any

import pytest
from bot.audio_settings import format_audio_settings, format_audio_settings_after
from bot.callback_commands import handle_callback
from bot.control_sync import ControlSyncError
from bot.keyboards import audio_settings_keyboard
from streamer.config import WorkerConfig
from streamer.runtime_settings import (
    apply_runtime_settings,
    load_runtime_settings,
    save_runtime_settings,
    validate_bitrate,
)

# ---------- streamer.runtime_settings ----------


def test_validate_bitrate_accepts_and_normalizes() -> None:
    assert validate_bitrate("192k") == "192k"
    assert validate_bitrate("128K") == "128k"
    assert validate_bitrate(" 320k ") == "320k"


@pytest.mark.parametrize("bad", ["abc", "192", "10k", "500k", "-1k", ""])
def test_validate_bitrate_rejects_garbage(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_bitrate(bad)


def test_save_and_load_roundtrip(tmp_path) -> None:
    saved = save_runtime_settings(str(tmp_path), audio_aac_bitrate="256k", audio_loudnorm=False)
    assert saved == {"audio_aac_bitrate": "256k", "audio_loudnorm": False}
    assert load_runtime_settings(str(tmp_path)) == saved
    # файл читаемый JSON
    with open(tmp_path / "runtime_settings.json", encoding="utf-8") as fh:
        assert json.load(fh)["audio_aac_bitrate"] == "256k"


def test_save_merges_with_existing(tmp_path) -> None:
    save_runtime_settings(str(tmp_path), audio_aac_bitrate="256k")
    saved = save_runtime_settings(str(tmp_path), audio_loudnorm=False)
    assert saved == {"audio_aac_bitrate": "256k", "audio_loudnorm": False}
    # частичный патч не затирает другое поле
    saved2 = save_runtime_settings(str(tmp_path), audio_loudnorm=True)
    assert saved2 == {"audio_aac_bitrate": "256k", "audio_loudnorm": True}


def test_load_missing_or_corrupt_returns_empty(tmp_path) -> None:
    assert load_runtime_settings(str(tmp_path)) == {}
    (tmp_path / "runtime_settings.json").write_text("{broken", encoding="utf-8")
    assert load_runtime_settings(str(tmp_path)) == {}
    (tmp_path / "runtime_settings.json").write_text(
        '{"audio_aac_bitrate": "999k", "audio_loudnorm": "yes"}', encoding="utf-8"
    )
    assert load_runtime_settings(str(tmp_path)) == {}  # мусор отброшен


def test_apply_runtime_settings_overlays_cfg(tmp_path) -> None:
    cfg = WorkerConfig(data_dir=str(tmp_path), audio_aac_bitrate="192k", audio_loudnorm=True)
    apply_runtime_settings(cfg)  # файла нет — значения .env остаются
    assert cfg.audio_aac_bitrate == "192k"
    save_runtime_settings(str(tmp_path), audio_aac_bitrate="320k", audio_loudnorm=False)
    apply_runtime_settings(cfg)
    assert cfg.audio_aac_bitrate == "320k"
    assert cfg.audio_loudnorm is False


# ---------- API воркера (методы StreamerWorker без HTTP) ----------


class _MiniWorker:
    """Вызывает update_settings без поднятого uvicorn: нужны data_dir и _sync_enabled_streams."""

    def __init__(self, tmp_path: str) -> None:
        from streamer.events import EventLog

        # AUDIO_AAC_BITRATE может быть задан в локальном .env — задаём явно
        self.cfg = WorkerConfig(data_dir=tmp_path, audio_aac_bitrate="192k", audio_loudnorm=True)
        self.events = EventLog(tmp_path)
        self.sync_calls = 0

    from streamer.worker import StreamerWorker as _SW  # noqa: N813

    get_settings = _SW.get_settings
    update_settings = _SW.update_settings

    async def _sync_enabled_streams(self, *, force: bool = False) -> None:
        self.sync_calls += 1

    def status(self) -> dict[str, Any]:
        return {"ok": True, "targets": []}


@pytest.mark.anyio
async def test_worker_update_settings_roundtrip(tmp_path) -> None:
    worker = _MiniWorker(str(tmp_path))
    assert worker.get_settings()["audio_aac_bitrate"] == "192k"
    await worker.update_settings(audio_aac_bitrate="256k", audio_loudnorm=False)
    assert worker.cfg.audio_aac_bitrate == "256k"
    assert worker.cfg.audio_loudnorm is False
    assert worker.sync_calls == 0  # без apply_to_streams эфиры не трогаем
    await worker.update_settings(apply_to_streams=True)
    assert worker.sync_calls == 1


@pytest.mark.anyio
async def test_worker_update_settings_rejects_bad_bitrate(tmp_path) -> None:
    worker = _MiniWorker(str(tmp_path))
    with pytest.raises(ValueError):
        await worker.update_settings(audio_aac_bitrate="999k")


# ---------- клавиатура и тексты ----------


def test_audio_settings_keyboard_layout() -> None:
    kb = audio_settings_keyboard({"audio_aac_bitrate": "192k", "audio_loudnorm": True})
    rows = kb["inline_keyboard"]
    assert rows[0][0]["callback_data"] == "cfg:ln"
    assert "вкл" in rows[0][0]["text"]
    marks = [r[0]["callback_data"] for r in rows[1:5]]
    assert marks == ["cfg:b:128", "cfg:b:192", "cfg:b:256", "cfg:b:320"]
    by_cb = {r[0]["callback_data"]: r[0]["text"] for r in rows[1:5]}
    assert by_cb["cfg:b:192"].startswith("✓")  # текущий битрейт отмечен
    assert not by_cb["cfg:b:128"].startswith("✓")
    assert any(r[0]["callback_data"] == "cfg:apply" for r in rows)
    assert rows[-1][1]["callback_data"] == "stat"  # «🏠 Меню» в последней строке
    # все callback_data в лимите Telegram 64 байта
    assert all(len(b["callback_data"].encode()) <= 64 for row in rows for b in row)


def test_audio_settings_keyboard_loudnorm_off() -> None:
    kb = audio_settings_keyboard({"audio_loudnorm": False})
    assert "выкл" in kb["inline_keyboard"][0][0]["text"]


def test_format_audio_settings_text() -> None:
    text = format_audio_settings({"audio_aac_bitrate": "320k", "audio_loudnorm": False})
    assert "320k" in text
    assert "выкл" in text
    after = format_audio_settings_after({"audio_aac_bitrate": "128k", "audio_loudnorm": True}, {}, restarted=True)
    assert "128k" in after and "применены" in after


# ---------- sync-путь бота ----------


class SyncCtrl:
    """SyncRemoteController-заглушка с записью вызовов (как в test_playlists)."""

    def __init__(self) -> None:
        self.settings = {"audio_aac_bitrate": "192k", "audio_loudnorm": True}
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def status(self) -> dict[str, Any]:
        return {"source": "playlist:piano", "worker_uptime": 10, "targets": []}

    def get_settings(self) -> dict[str, Any]:
        self.calls.append(("get_settings", ()))
        return dict(self.settings)

    def update_settings(
        self,
        *,
        audio_aac_bitrate: str | None = None,
        audio_loudnorm: bool | None = None,
        apply_to_streams: bool = False,
    ) -> dict[str, Any]:
        self.calls.append(("update_settings", (audio_aac_bitrate, audio_loudnorm, apply_to_streams)))
        if audio_aac_bitrate is not None:
            validate_bitrate(audio_aac_bitrate)
            self.settings["audio_aac_bitrate"] = audio_aac_bitrate
        if audio_loudnorm is not None:
            self.settings["audio_loudnorm"] = audio_loudnorm
        return self.status()


def test_sync_cfg_open_and_change() -> None:
    ctrl = SyncCtrl()
    reply = handle_callback("cfg:", ctrl, user_id=1)
    assert "Качество эфира" in reply.text
    assert reply.reply_markup is not None

    reply = handle_callback("cfg:b:256", ctrl, user_id=1)
    assert ("update_settings", ("256k", None, False)) in ctrl.calls
    assert "256k" in reply.text

    reply = handle_callback("cfg:ln", ctrl, user_id=1)
    assert ("update_settings", (None, False, False)) in ctrl.calls
    assert "выкл" in reply.text


def test_sync_cfg_apply_calls_with_streams() -> None:
    ctrl = SyncCtrl()
    reply = handle_callback("cfg:apply", ctrl, user_id=1)
    assert ("update_settings", (None, None, True)) in ctrl.calls
    assert "перезапускаются" in reply.text


def test_sync_cfg_offline_raises() -> None:
    with pytest.raises(ControlSyncError):
        handle_callback("cfg:b:256", None, user_id=1)


# ---------- aiogram-путь: регистрация роутера ----------


def test_aiogram_router_registers_cfg_callbacks() -> None:
    from bot.controller import Controller
    from bot.handlers import build_dispatcher

    class _DummyCtrl(Controller):
        async def status(self) -> dict[str, Any]:
            return {}

        async def start(self, name: str | None = None) -> dict[str, Any]:
            return {}

        async def stop(self, name: str | None = None) -> dict[str, Any]:
            return {}

        async def toggle(self, name: str) -> dict[str, Any]:
            return {}

        async def add_target(self, name: str, url: str) -> dict[str, Any]:
            return {}

        async def remove_target(self, name: str) -> dict[str, Any]:
            return {}

        async def set_target_preset(self, name: str, preset: str) -> dict[str, Any]:
            return {}

        async def set_target_source(self, name: str, url: str) -> dict[str, Any]:
            return {}

        async def set_platform_source(self, platform: str, url: str) -> dict[str, Any]:
            return {}

        async def set_source(self, url: str) -> dict[str, Any]:
            return {}

        async def target_log(self, name: str, lines: int = 20) -> str:
            return ""

        async def reload_from_disk(self) -> dict[str, Any]:
            return {}

        async def station_health(self) -> dict[str, Any]:
            return {}

        async def events(self, count: int = 20) -> list[dict[str, Any]]:
            return []

        async def probe_stations(self) -> dict[str, Any]:
            return {}

        async def favorites(self) -> list[str]:
            return []

        async def toggle_favorite(self, station_id: str) -> dict[str, Any]:
            return {}

        async def playlists(self) -> list[dict[str, Any]]:
            return []

        async def get_settings(self) -> dict[str, Any]:
            return {}

        async def update_settings(
            self,
            *,
            audio_aac_bitrate=None,
            audio_loudnorm=None,
            apply_to_streams=False,
        ) -> dict[str, Any]:
            return {}

        async def metrics_text(self) -> str:
            return ""

    dp = build_dispatcher(_DummyCtrl())
    router = dp.sub_routers[0]
    names = set()
    for observer in router.observers.values():
        for event in observer.handlers:
            names.add(event.callback.__name__)
    assert "cb_audio_settings_open" in names
    assert "cb_audio_settings_change" in names


def test_main_keyboard_has_quality_button() -> None:
    from bot.keyboards import main_keyboard

    flat = [b for row in main_keyboard()["inline_keyboard"] for b in row]
    cfg_btns = [b for b in flat if b["callback_data"] == "cfg:"]
    assert len(cfg_btns) == 1
    assert "Качество" in cfg_btns[0]["text"]
