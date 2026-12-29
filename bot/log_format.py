"""Формат вывода /logs для Telegram HTML."""

from __future__ import annotations

import html

_MAX_CHARS = 3500


def format_target_log(name: str, text: str) -> str:
    safe_name = html.escape(name)
    if not text.strip():
        return f"📋 Лог <b>{safe_name}</b> пуст или файл ещё не создан (запустите цель /play)."
    body = html.escape(text[-_MAX_CHARS:])
    if len(text) > _MAX_CHARS:
        body = "…\n" + body
    return f"📋 <b>{safe_name}</b> (хвост лога ffmpeg):\n<pre>{body}</pre>"
