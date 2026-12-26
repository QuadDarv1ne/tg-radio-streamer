"""Уведомления администраторам напрямую через Bot API (без запуска бота).

Воркер живёт на отдельной машине (VPS/Docker), а бот — на serverless,
поэтому сообщения о падениях стрима воркер отправляет сам, обычным POST-ом
на api.telegram.org.
"""

from __future__ import annotations

import asyncio
import logging
import re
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
        self._blocked_chats: set[int] = set()
        # сильные ссылки на задачи: без них event loop может собрать задачу
        # сборщиком мусора до её выполнения
        self._tasks: set[asyncio.Task[None]] = set()
        # одна сессия на жизнь воркера: не платить TCP/TLS handshake за каждое уведомление
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        return self._session

    async def aclose(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None

    def notify(self, key: str, text: str) -> None:
        """Отправить уведомление, но не чаще одного на key за cooldown."""
        if not self.enabled:
            return
        now = time.monotonic()
        last = self._last_sent.get(key)
        # Нельзя сравнивать с 0.0: на Windows monotonic часто < cooldown первые минуты после загрузки.
        if last is not None and now - last < self.cooldown:
            return
        self._last_sent[key] = now
        # защита от лавины задач: если Telegram недоступен и стрим падает циклично,
        # десятки висящих _send (каждая до 10 с × чаты) копят память
        if len(self._tasks) >= 20:
            log.warning("Уведомление «%s» пропущено: %d задач _send ещё выполняется", key, len(self._tasks))
            return
        task = asyncio.get_running_loop().create_task(self._send(text))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def probe_admins(self) -> None:
        """Проверить ADMIN_IDS при старте: неверный id иначе всплывает только при первом сбое."""
        if not self.enabled:
            return
        url = f"https://api.telegram.org/bot{self.bot_token}/getChat"
        session = self._get_session()
        for chat_id in self.admin_ids:
            try:
                async with session.post(url, json={"chat_id": chat_id}) as resp:
                    if resp.status == 200:
                        continue
                    detail = (await resp.text())[:160]
                    if resp.status == 400 and "chat not found" in detail.lower():
                        self._blocked_chats.add(chat_id)
                        log.warning(
                            "ADMIN_IDS: chat_id=%s недоступен (chat not found). "
                            "Укажите свой user id (@userinfobot), напишите боту /start. "
                            "Дальнейшие уведомления на этот id отключены до перезапуска воркера.",
                            chat_id,
                        )
                    else:
                        log.warning(
                            "ADMIN_IDS: chat_id=%s проверка не удалась: HTTP %s %s",
                            chat_id,
                            resp.status,
                            detail,
                        )
            except Exception:  # noqa: BLE001
                log.exception("ADMIN_IDS: не удалось проверить chat_id=%s", chat_id)

    async def _send(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        plain = re.sub(r"</?b>", "", text)
        plain = re.sub(r"<[^>]+>", "", plain)
        payloads = (
            {"text": text, "parse_mode": "HTML"},
            {"text": plain},
        )
        # одна сессия на все отправки: админов может быть несколько
        session = self._get_session()
        for chat_id in self.admin_ids:
            if chat_id in self._blocked_chats:
                continue
            try:
                delivered = False
                for body in payloads:
                    async with session.post(url, json={"chat_id": chat_id, **body}) as resp:
                        if resp.status == 200:
                            delivered = True
                            break
                        detail = (await resp.text())[:160]
                        if resp.status == 429:
                            # flood-limit Telegram: один повтор после retry_after,
                            # чтобы уведомление о падении не потерялось молча
                            retry_after = self._parse_retry_after(detail)
                            log.warning(
                                "Уведомление в чат %s: HTTP 429 (flood limit), повтор через %s с",
                                chat_id,
                                retry_after,
                            )
                            await asyncio.sleep(retry_after)
                            delivered = await self._send_plain_retry(chat_id, url, body)
                            break
                        if resp.status == 400 and "chat not found" in detail.lower():
                            self._blocked_chats.add(chat_id)
                            log.warning(
                                "ADMIN_IDS: chat_id=%s недоступен (chat not found). "
                                "Укажите свой user id (@userinfobot), напишите боту /start. "
                                "Дальнейшие уведомления на этот id отключены до перезапуска воркера.",
                                chat_id,
                            )
                            delivered = True
                            break
                        log.warning(
                            "Уведомление в чат %s: HTTP %s %s",
                            chat_id,
                            resp.status,
                            detail,
                        )
                if not delivered:
                    log.warning(
                        "Уведомление в chat_id=%s не доставлено. "
                        "Проверьте ADMIN_IDS (нужен user id, не id группы) и /start у бота.",
                        chat_id,
                    )
            except Exception:  # noqa: BLE001 — уведомления не должны ронять воркер
                log.exception("Ошибка отправки уведомления в чат %s", chat_id)

    @staticmethod
    def _parse_retry_after(detail: str) -> float:
        """retry_after из ошибки 429 Telegram: JSON {"parameters":{"retry_after":N}}
        или текст "Too Many Requests: retry after N"."""
        m = re.search(r'"retry_after"\s*:\s*(\d+)', detail or "") or re.search(
            r"retry after\s*(\d+)", detail or "", re.IGNORECASE
        )
        if m:
            return min(60.0, max(1.0, float(m.group(1))))
        return 3.0

    async def _send_plain_retry(self, chat_id: int, url: str, body: dict) -> bool:
        """Одна повторная попытка после 429 (обычный текст без parse_mode)."""
        session = self._get_session()
        retry_body = {k: v for k, v in body.items() if k != "parse_mode"}
        try:
            async with session.post(url, json={"chat_id": chat_id, **retry_body}) as resp:
                if resp.status == 200:
                    return True
                detail = (await resp.text())[:160]
                log.warning("Повтор уведомления в чат %s: HTTP %s %s", chat_id, resp.status, detail)
        except Exception:  # noqa: BLE001
            log.exception("Повтор уведомления в чат %s не удался", chat_id)
        return False
