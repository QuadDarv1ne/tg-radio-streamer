"""Общие фикстуры тестов.

Изоляция от .env машины: в локальном .env лежат реальные TELEGRAM_BOT_TOKEN и
ADMIN_IDS — без этой фикстуры тесты воркера создают Notifier(enabled=True), и
при имитации падения стрима notify() реально шлёт запросы на api.telegram.org,
оставляя незакрытые aiohttp-сессии (ResourceWarning в выводе pytest) и тревожа
живой чат администраторов. Тесты, которым нужен настоящий токен, задают
переменные явно через monkeypatch.setenv.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_real_telegram_env(monkeypatch: pytest.MonkeyPatch):
    """По умолчанию в тестах Telegram-уведомления выключены (пустые env)."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setenv("ADMIN_IDS", "")
    yield
