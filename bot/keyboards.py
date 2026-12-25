"""Инлайн-клавиатуры в формате Telegram Bot API (dict). Stdlib-only."""
from __future__ import annotations

from typing import Any


def _btn(text: str, callback_data: str) -> dict[str, str]:
    return {"text": text, "callback_data": callback_data}


def main_keyboard() -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [_btn("▶️ Запустить всё", "st:all"), _btn("⏹️ Остановить всё", "sp:all")],
            [_btn("📊 Статус", "stat"), _btn("🎯 Цели", "tg")],
            [_btn("📈 Сводка", "sum"), _btn("🔄 С диска", "rld")],
        ]
    }


def targets_keyboard(st: dict[str, Any]) -> dict[str, Any]:
    rows: list[list[dict[str, str]]] = []
    row: list[dict[str, str]] = []
    for t in st.get("targets", []):
        action = "sp" if t["running"] else "st"
        icon = "⏹️" if t["running"] else "▶️"
        row.append(_btn(f"{icon} {t['name']}", f"{action}:{t['name']}"))
        if len(row) >= 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([_btn("📊 Статус", "stat")])
    return {"inline_keyboard": rows}