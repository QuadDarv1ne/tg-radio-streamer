"""Краткая сводка метрик воркера для Telegram (не Prometheus text)."""

from __future__ import annotations

import html
from typing import Any

from .status_format import fmt_duration, format_resources


def format_metrics_summary(st: dict[str, Any]) -> str:
    targets: list[dict[str, Any]] = st.get("targets", [])
    running = sum(1 for t in targets if t.get("running"))
    enabled = sum(1 for t in targets if t.get("enabled"))
    total = len(targets)
    restarts = sum(int(t.get("restarts", 0) or 0) for t in targets)
    stalled = [str(t.get("name", "?")) for t in targets if t.get("enabled") and not t.get("running")]

    lines = [
        "<b>📈 Сводка метрик</b>",
        f"Эфир: <b>{running}</b> · включено: <b>{enabled}</b> · целей: <b>{total}</b>",
        f"Рестартов (сумма): <b>{restarts}</b>",
        f"Uptime воркера: {fmt_duration(st.get('worker_uptime', 0))}",
        f"Источник: <code>{html.escape(str(st.get('source', '?')))}</code>",
    ]
    lines.extend(format_resources(st.get("resources")))
    if stalled:
        names = ", ".join(html.escape(n) for n in stalled)
        lines.append(f"⚠️ Включены, но не стримят: <b>{names}</b>")
    elif enabled and running == enabled:
        lines.append("✅ Все включённые цели в эфире.")
    lines.append("\n<i>Prometheus: </i><code>GET /metrics</code> на воркере.")
    return "\n".join(lines)
