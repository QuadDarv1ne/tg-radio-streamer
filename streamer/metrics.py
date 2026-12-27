"""Метрики Prometheus (text exposition format) для воркера."""

from __future__ import annotations

from typing import Any


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _resource_lines(res: dict[str, Any]) -> list[str]:
    """Метрики ресурсов хоста (CPU/RAM/диск/GPU); None-значения пропускаем."""
    cpu = res.get("cpu") or {}
    mem = res.get("memory") or {}
    disk = res.get("disk") or {}
    gpus = res.get("gpu") or []
    out = [
        "# HELP tg_radio_cpu_count Logical CPU cores.",
        "# TYPE tg_radio_cpu_count gauge",
        f"tg_radio_cpu_count {int(cpu.get('count', 0) or 0)}",
        "# HELP tg_radio_cpu_percent CPU utilisation percent (0-100).",
        "# TYPE tg_radio_cpu_percent gauge",
        "# HELP tg_radio_memory_percent RAM utilisation percent (0-100).",
        "# TYPE tg_radio_memory_percent gauge",
        "# HELP tg_radio_memory_used_bytes RAM used bytes.",
        "# TYPE tg_radio_memory_used_bytes gauge",
        "# HELP tg_radio_memory_total_bytes RAM total bytes.",
        "# TYPE tg_radio_memory_total_bytes gauge",
        "# HELP tg_radio_disk_percent Data-dir filesystem utilisation percent.",
        "# TYPE tg_radio_disk_percent gauge",
        "# HELP tg_radio_disk_free_bytes Data-dir filesystem free bytes.",
        "# TYPE tg_radio_disk_free_bytes gauge",
        "# HELP tg_radio_disk_used_bytes Data-dir filesystem used bytes.",
        "# TYPE tg_radio_disk_used_bytes gauge",
        "# HELP tg_radio_disk_total_bytes Data-dir filesystem total bytes.",
        "# TYPE tg_radio_disk_total_bytes gauge",
        "# HELP tg_radio_gpu_util_percent GPU utilisation percent.",
        "# TYPE tg_radio_gpu_util_percent gauge",
        "# HELP tg_radio_gpu_memory_used_bytes GPU used framebuffer bytes.",
        "# TYPE tg_radio_gpu_memory_used_bytes gauge",
        "# HELP tg_radio_gpu_memory_total_bytes GPU total framebuffer bytes.",
        "# TYPE tg_radio_gpu_memory_total_bytes gauge",
    ]
    if cpu.get("percent") is not None:
        out.append(f"tg_radio_cpu_percent {cpu['percent']}")
    if mem.get("percent") is not None:
        out.append(f"tg_radio_memory_percent {mem['percent']}")
        out.append(f"tg_radio_memory_used_bytes {int(mem.get('used', 0) or 0)}")
        out.append(f"tg_radio_memory_total_bytes {int(mem.get('total', 0) or 0)}")
    if disk.get("percent") is not None:
        out.append(f"tg_radio_disk_percent {disk['percent']}")
        out.append(f"tg_radio_disk_free_bytes {int(disk.get('free', 0) or 0)}")
        out.append(f"tg_radio_disk_used_bytes {int(disk.get('used', 0) or 0)}")
        out.append(f"tg_radio_disk_total_bytes {int(disk.get('total', 0) or 0)}")
    for idx, gpu in enumerate(gpus):
        name = _label(str(gpu.get("name", "")))
        if gpu.get("util") is not None:
            out.append(f'tg_radio_gpu_util_percent{{gpu="{idx}",name="{name}"}} {gpu["util"]}')
        if gpu.get("mem_used_mb") is not None:
            out.append(
                f'tg_radio_gpu_memory_used_bytes{{gpu="{idx}",name="{name}"}} {int(gpu["mem_used_mb"]) * 1024 * 1024}'
            )
        if gpu.get("mem_total_mb") is not None:
            out.append(
                f'tg_radio_gpu_memory_total_bytes{{gpu="{idx}",name="{name}"}} {int(gpu["mem_total_mb"]) * 1024 * 1024}'
            )
    return out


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
    lines.extend(_resource_lines(status.get("resources") or {}))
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
