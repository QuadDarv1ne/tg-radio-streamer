"""Сбор ресурсов хоста воркера: CPU, память, диск (SSD) и GPU (опционально).

Без обязательных внешних зависимостей: psutil используется, если установлен,
иначе — кросс-платформенные fallback (/proc на Linux, shutil.disk_usage,
nvidia-smi для NVIDIA). Любая недоступная величина возвращается как None —
сбор ресурсов не должен ломать /status и /metrics.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any

from .proc_util import popen_flags


def _try_psutil():
    """psutil, если установлен; иначе None (работаем на stdlib-fallback)."""
    try:
        # psutil — необязательная зависимость; стабов типов нет
        import psutil  # noqa: PLC0415  # type: ignore[import-untyped,import-not-found]

        return psutil
    except ImportError:
        return None


def _kb(line: str) -> int | None:
    """Число из строки /proc/meminfo вида 'MemTotal:  2048000 kB' (в килобайтах)."""
    parts = line.split()
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def parse_meminfo(text: str) -> tuple[int, int] | None:
    """(total_bytes, available_bytes) из /proc/meminfo; None — не распознано."""
    total_kb: int | None = None
    avail_kb: int | None = None
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            total_kb = _kb(line)
        elif line.startswith("MemAvailable:"):
            avail_kb = _kb(line)
    if total_kb is None:
        return None
    return total_kb * 1024, (avail_kb if avail_kb is not None else total_kb) * 1024


class _CpuSampler:
    """CPU-загрузка из /proc/stat между двумя вызовами (Linux fallback)."""

    def __init__(self) -> None:
        self._prev: tuple[int, int] | None = None

    def percent(self) -> float | None:
        try:
            with open("/proc/stat", encoding="ascii") as fh:
                first = fh.readline()
        except OSError:
            return None
        if not first.startswith("cpu "):
            return None
        try:
            values = [int(x) for x in first.split()[1:]]
        except ValueError:
            return None
        if len(values) < 4:
            return None
        idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
        total = sum(values)
        prev = self._prev
        self._prev = (idle, total)
        if prev is None:
            return None  # первый замер — нет дельты
        d_idle = idle - prev[0]
        d_total = total - prev[1]
        if d_total <= 0:
            return None
        return round(max(0.0, min(100.0, (d_total - d_idle) / d_total * 100.0)), 1)


_CPU_SAMPLER = _CpuSampler()


def cpu_percent(psutil=None) -> float | None:
    """Загрузка CPU в процентах; None — недоступно (Windows без psutil)."""
    if psutil is not None:
        try:
            return round(float(psutil.cpu_percent(interval=None)), 1)
        except Exception:  # noqa: BLE001 — psutil не должен ронять сбор
            pass
    return _CPU_SAMPLER.percent()


def memory_stats(psutil=None) -> dict[str, Any] | None:
    """Память: total/used/percent (байты)."""
    if psutil is not None:
        try:
            vm = psutil.virtual_memory()
            return {"total": int(vm.total), "used": int(vm.used), "percent": round(float(vm.percent), 1)}
        except Exception:  # noqa: BLE001
            pass
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            parsed = parse_meminfo(fh.read())
    except OSError:
        return None
    if not parsed:
        return None
    total, available = parsed
    used = max(0, total - available)
    percent = round(used / total * 100.0, 1) if total else 0.0
    return {"total": total, "used": used, "percent": percent}


def disk_stats(path: str = "data") -> dict[str, Any] | None:
    """Диск (SSD/HDD): total/used/free/percent для каталога DATA_DIR."""
    target = path if os.path.isdir(path) else (os.path.dirname(path) or ".")
    try:
        usage = shutil.disk_usage(target)
    except OSError:
        return None
    percent = round(usage.used / usage.total * 100.0, 1) if usage.total else 0.0
    return {"total": usage.total, "used": usage.used, "free": usage.free, "percent": percent}


def parse_nvidia_smi(text: str) -> list[dict[str, Any]]:
    """Строки 'name, util, mem_used_mb, mem_total_mb' из nvidia-smi (CSV, nounits)."""
    gpus: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        try:
            util = float(parts[1])
            mem_used = int(float(parts[2]))
            mem_total = int(float(parts[3]))
        except ValueError:
            continue
        gpus.append({"name": parts[0], "util": util, "mem_used_mb": mem_used, "mem_total_mb": mem_total})
    return gpus


def gpu_stats(*, timeout: float = 4.0) -> list[dict[str, Any]]:
    """GPU NVIDIA через nvidia-smi; [] — нет NVIDIA/nvidia-smi."""
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **popen_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode != 0:
        return []
    return parse_nvidia_smi(out.stdout or "")


def collect_resources(data_dir: str = "data") -> dict[str, Any]:
    """Снимок ресурсов хоста: cpu, memory, disk, gpu (любое поле может быть None/[])."""
    psutil = _try_psutil()
    return {
        "cpu": {"count": os.cpu_count() or 1, "percent": cpu_percent(psutil)},
        "memory": memory_stats(psutil),
        "disk": disk_stats(data_dir),
        "gpu": gpu_stats(),
    }
