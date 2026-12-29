"""Текстовые команды (Netlify) и синхронный клиент control API."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from bot.callback_commands import handle_callback
from bot.control_sync import ControlSyncError, SyncRemoteController
from bot.keyboards import main_keyboard, targets_keyboard
from bot.text_commands import handle_text_command


def test_help_without_worker() -> None:
    reply = handle_text_command("/help", None)
    assert "/play" in reply.text and "/status" in reply.text
    assert reply.reply_markup == main_keyboard()


def test_status_offline() -> None:
    reply = handle_text_command("/status", None)
    assert "воркер не подключён" in reply.text


def test_play_requires_worker() -> None:
    try:
        handle_text_command("/play", None)
        raise AssertionError("expected ControlSyncError")
    except ControlSyncError as exc:
        assert "CONTROL_URL" in str(exc)


def test_sync_client_parses_status() -> None:
    payload = {"ok": True, "source": "https://x", "video_mode": "black", "worker_uptime": 0, "targets": []}
    body = json.dumps(payload).encode()

    class _Resp:
        def read(self) -> bytes:
            return body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    with patch("urllib.request.urlopen", return_value=_Resp()):
        client = SyncRemoteController("http://127.0.0.1:8080", token="t")
        assert client.status() == payload


def test_handle_play_delegates_to_client() -> None:
    st = {
        "source": "https://x",
        "video_mode": "black",
        "worker_uptime": 10,
        "targets": [],
    }
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.start.return_value = st
    reply = handle_text_command("/play tg-main", ctrl)
    ctrl.start.assert_called_once_with("tg-main")
    assert "🎚" in reply.text


def test_targets_command_keyboard() -> None:
    st = {
        "source": "s",
        "video_mode": "black",
        "worker_uptime": 0,
        "targets": [{"name": "tg", "running": True, "enabled": True, "uptime": 1, "restarts": 0}],
    }
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    reply = handle_text_command("/targets", ctrl)
    assert reply.reply_markup == targets_keyboard(st)


def test_callback_stat_offline() -> None:
    reply = handle_callback("stat", None)
    assert "воркер не подключён" in reply.text


def test_callback_access_button(monkeypatch) -> None:
    """Кнопка «🔑 Доступ» (acc) объясняет, где взять токен и как применить.

    SITE_URL чистим И после импорта bot.config: ленивый import bot.config внутри
    _admin_ids срабатывает при первом вызове handle_callback и load_dotenv()
    возвращает SITE_URL из локального .env в environ — кнопка-ссылка уносится
    в ответ и сравнение меню ломается (поймано на машине с .env)."""
    from bot import config as bot_config  # форсируем импорт ДО delenv

    assert bot_config  # использование импорта
    monkeypatch.delenv("SITE_URL", raising=False)
    reply = handle_callback("acc", None)
    assert "Доступ к сайту" in reply.text
    assert "CONTROL_TOKEN" in reply.text
    assert "401" in reply.text
    assert reply.reply_markup == main_keyboard()


def test_access_text_mentioned_in_help() -> None:
    reply = handle_text_command("/help", None)
    assert "Доступ" in reply.text


def test_callback_start_all_requires_worker() -> None:
    try:
        handle_callback("st:all", None)
        raise AssertionError("expected ControlSyncError")
    except ControlSyncError:
        pass


def test_prefixed_unknown_command_is_not_dispatched() -> None:
    # '/playlist' не должно запускать все цели как /play (точный матч команды)
    reply = handle_text_command("/playlist", None)
    assert "Неизвестная команда" in reply.text


def test_command_with_bot_username_suffix() -> None:
    reply = handle_text_command("/start@my_radio_bot", None)
    assert "Привет" in reply.text


def test_logs_hint_uses_real_target_name_sync() -> None:
    """Sync-путь (Netlify): /logs без аргумента показывает реальную цель воркера."""
    st = {"targets": [{"name": "hizhina"}, {"name": "zametki"}]}
    ctrl = MagicMock(spec=SyncRemoteController)
    ctrl.status.return_value = st
    reply = handle_text_command("/logs", ctrl)
    assert "/logs hizhina" in reply.text
    assert "tg-main" not in reply.text


def test_access_text_shows_token_only_to_admins(monkeypatch) -> None:
    """Токен управления в «🔑 Доступ» виден только админам из ADMIN_IDS."""
    monkeypatch.setenv("ADMIN_IDS", "7300693178, 7261037954")
    monkeypatch.setenv("CONTROL_TOKEN", "sekret-token-abc")
    from bot.text_commands import access_text

    # админ видит токен
    for uid in (7300693178, 7261037954):
        text = access_text(uid)
        assert "sekret-token-abc" in text
    # не-админ и аноним — только инструкция
    for uid in (111, None):
        text = access_text(uid)
        assert "sekret-token-abc" not in text
        assert "Доступ к сайту" in text


def test_access_text_no_admins_means_no_token(monkeypatch) -> None:
    """Пустой ADMIN_IDS — токен никому: иначе бот без фильтра отдавал бы ключ каждому."""
    monkeypatch.setenv("ADMIN_IDS", "")
    monkeypatch.setenv("CONTROL_TOKEN", "sekret-token-abc")
    from bot.text_commands import access_text

    assert "sekret-token-abc" not in access_text(7300693178)


def test_access_text_no_token_no_leak(monkeypatch) -> None:
    """CONTROL_TOKEN пуст — показывать нечего, инструкция без токена."""
    monkeypatch.setenv("ADMIN_IDS", "7300693178")
    monkeypatch.setenv("CONTROL_TOKEN", "")
    from bot.text_commands import access_text

    assert "Ваш токен" not in access_text(7300693178)


def test_handle_callback_acc_passes_user_id(monkeypatch) -> None:
    """Sync-путь: handle_callback прокидывает user_id в access_text."""
    monkeypatch.setenv("ADMIN_IDS", "7261037954")
    monkeypatch.setenv("CONTROL_TOKEN", "sekret-token-abc")
    reply_admin = handle_callback("acc", None, user_id=7261037954)
    assert "sekret-token-abc" in reply_admin.text
    reply_stranger = handle_callback("acc", None, user_id=1)
    assert "sekret-token-abc" not in reply_stranger.text


def test_access_keyboard_url_button(monkeypatch) -> None:
    """SITE_URL задан — в клавиатуре «🔑 Доступ» есть кнопка-ссылка на /metrics."""
    monkeypatch.setenv("SITE_URL", "https://tg-radio-streamer.vercel.app")
    from bot.text_commands import access_keyboard

    kb = access_keyboard()
    assert kb is not None
    last = kb["inline_keyboard"][-1]
    assert last[0]["url"] == "https://tg-radio-streamer.vercel.app/metrics"
    assert "callback_data" not in last[0]


def test_access_keyboard_without_site_url(monkeypatch) -> None:
    """SITE_URL не задан — кнопки-ссылки нет, остаётся обычное меню."""
    monkeypatch.delenv("SITE_URL", raising=False)
    from bot.text_commands import access_keyboard, main_keyboard

    kb = access_keyboard()
    assert kb == main_keyboard()
