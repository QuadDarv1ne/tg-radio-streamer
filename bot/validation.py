"""Проверки имён целей и RTMP-URL (без зависимостей от aiogram)."""

from __future__ import annotations

import re

NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
RTMP_RE = re.compile(r"^rtmps?://", re.IGNORECASE)
HTTP_RE = re.compile(r"^https?://", re.IGNORECASE)


def check_name(name: str) -> None:
    if not NAME_RE.match(name):
        raise ValueError("Имя цели: латиница, цифры, «-» и «_», до 32 символов")


def check_rtmp(url: str) -> None:
    if not RTMP_RE.match(url):
        raise ValueError("URL цели должен начинаться с rtmps:// (Telegram) или rtmp://")


def check_http_source(url: str) -> None:
    if not HTTP_RE.match(url):
        raise ValueError("Источник должен быть http(s):// ссылкой")
