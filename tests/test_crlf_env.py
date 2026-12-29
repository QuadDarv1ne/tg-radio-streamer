"""Защита от CRLF в .env: CR в значениях ломал токен и заголовки (инцидент 29.12.2026)."""

from __future__ import annotations

from bot.config import env_clean
from bot.control_http import control_token_valid
from fastapi.testclient import TestClient
from streamer.config import env_clean as worker_env_clean
from tests.test_events import _make_worker  # переиспользуем фикстуру воркера


def test_env_clean_strips_cr() -> None:
    assert env_clean("NOPE_X", "abc\r") == "abc"
    assert worker_env_clean("NOPE_X", "abc\r") == "abc"


def test_control_token_valid_with_cr_expected() -> None:
    headers = {"X-Control-Token": "tok123"}
    # ожидание с CR (CRLF-.env) и без — оба случая должны принимать честный токен
    assert control_token_valid(headers, "tok123\r")
    assert control_token_valid(headers, "tok123")
    assert not control_token_valid(headers, "other\r")
    # пустой expected = токен не задан, middleware пускает всех — контракт не меняем
    assert control_token_valid(headers, "")


def test_worker_api_accepts_token_even_if_cfg_has_cr(tmp_path, monkeypatch) -> None:
    worker = _make_worker(tmp_path, monkeypatch)
    worker.cfg.control_token = "secret\r"  # как из CRLF-.env
    client = TestClient(worker.build_api())
    assert client.get("/events", headers={"X-Control-Token": "secret"}).status_code == 200
    assert client.get("/events", headers={"X-Control-Token": "secret\r"}).status_code == 200
    assert client.get("/events", headers={"X-Control-Token": "wrong"}).status_code == 401


def test_dotenv_crlf_file_token_clean(tmp_path, monkeypatch) -> None:
    """Полный цикл: CRLF-.env -> load_dotenv -> env_clean без CR."""
    (tmp_path / ".env").write_text('CONTROL_TOKEN="crlf_tok"\r\nOTHER=1\r\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    from dotenv import load_dotenv

    load_dotenv(tmp_path / ".env", override=True)
    assert env_clean("CONTROL_TOKEN") == "crlf_tok"
    assert "\r" not in env_clean("CONTROL_TOKEN")
