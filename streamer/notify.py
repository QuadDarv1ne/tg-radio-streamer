"""Уведомления администраторам напрямую через Bot API (без запуска бота).

Воркер живёт на отдельной машине (VPS/Docker), а бот — на serverless,
поэтому сообщения о падениях стрима воркер отправляет сам, обычным POST-ом
на api.telegram.org.
"""
from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

log = logging.getLogger(__name__)


class Notifier:
    """Шлёт сообщения в чаты ADMIN_IDS; ключ+cooldown защищают от спама при циклических падениях."""

    def __init__(self, bot_token: str, admin_ids: set[int], cooldown: float = 600.0) -> None:
        self.bot_token = bot_token
        self.admin_ids = admin_ids
        self.cooldown = cooldown
        self.enabled = bool(bot_token and admin_ids)
        self._last_sent: dict[str, float] = {}

    def notify(self, key: str, text: str) -> None:
        """Отправить уведомление, но не чаще одного на key за cooldown."""
        if not self.enabled:
            return
        now = time.monotonic()
        if now - self._last_sent.get(key, 0.0) < self.cooldown:
            return
        self._last_sent[key] = now
        asyncio.get_running_loop().create_task(self._send(text))

    async def _send(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        for chat_id in self.admin_ids:
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        url,
                        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"},
                        timeout=aiohttp.ClientTimeout(total=10),
                    ) as resp:
                        if resp.status != 200:
                            log.warning("Уведомление в чат %s не доставлено: HTTP %s", chat_id, resp.status)
            except Exception:  # noqa: BLE001 — уведомления не должны ронять воркер
                log.exception("Ошибка отправки уведомления")
