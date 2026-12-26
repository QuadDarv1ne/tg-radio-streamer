"""Метрики Prometheus (text exposition format) для воркера."""

from __future__ import annotations

from typing import Any


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def render_prometheus(status: dict[str, Any]) -> str:
    targets: list[dict[str, Any]] = status.get("targets", [])
    running = sum(1 for t in targets if t.get("running"))
    enabled = sum(1 for t in targets if t.get("enabled"))
    total = len(targets)
    uptime = int(status.get("worker_uptime", 0) or 0)
    encoder = str(status.get("video_encoder", "") or "libx264")

    lines = [
        "# HELP tg_radio_worker_info Worker responds to control API (always 1 when scraped).",
        "# TYPE tg_radio_worker_info gauge",
        f'tg_radio_worker_info{{video_encoder="{_label(encoder)}"}} 1',
        "# HELP tg_radio_worker_uptime_seconds Uptime of the worker process.",
        "# TYPE tg_radio_worker_uptime_seconds gauge",
        f"tg_radio_worker_uptime_seconds {uptime}",
        "# HELP tg_radio_targets_total Configured stream targets.",
        "# TYPE tg_radio_targets_total gauge",
        f"tg_radio_targets_total {total}",
        "# HELP tg_radio_targets_enabled Targets marked enabled.",
        "# TYPE tg_radio_targets_enabled gauge",
        f"tg_radio_targets_enabled {enabled}",
        "# HELP tg_radio_running_streams Targets with a live ffmpeg process.",
        "# TYPE tg_radio_running_streams gauge",
        f"tg_radio_running_streams {running}",
    ]
    for t in targets:
        name = _label(str(t.get("name", "")))
        if not name:
            continue
        r = 1 if t.get("running") else 0
        en = 1 if t.get("enabled") else 0
        restarts = int(t.get("restarts", 0) or 0)
        up = int(t.get("uptime", 0) or 0)
        # сколько секунд назад воркер пытался включить цель; -1 = ещё не пытался
        ago = int(t.get("last_spawn_ago", -1))
        lines.extend(
            [
                f'tg_radio_target_running{{name="{name}"}} {r}',
                f'tg_radio_target_enabled{{name="{name}"}} {en}',
                f'tg_radio_target_restarts_total{{name="{name}"}} {restarts}',
                f'tg_radio_target_uptime_seconds{{name="{name}"}} {up}',
                f'tg_radio_target_last_spawn_ago_seconds{{name="{name}"}} {ago}',
            ]
        )
    return "\n".join(lines) + "\n"
