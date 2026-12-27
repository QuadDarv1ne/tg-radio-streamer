"""Сбор ресурсов хоста (CPU/RAM/диск/GPU) для /status, /health, /metrics."""

from __future__ import annotations

from streamer import resources
from streamer.metrics import render_prometheus


def test_parse_meminfo() -> None:
    text = "MemTotal:       2048000 kB\nMemFree:  100 kB\nMemAvailable:  512000 kB\n"
    assert resources.parse_meminfo(text) == (2048000 * 1024, 512000 * 1024)


def test_parse_meminfo_without_available_falls_back_to_total() -> None:
    assert resources.parse_meminfo("MemTotal:  1024 kB\n") == (1024 * 1024, 1024 * 1024)


def test_parse_meminfo_garbage() -> None:
    assert resources.parse_meminfo("no meminfo here") is None


def test_parse_nvidia_smi() -> None:
    text = "NVIDIA GeForce RTX 3060, 15, 1234, 12288\nTesla T4, 0, 0, 15360\n"
    gpus = resources.parse_nvidia_smi(text)
    assert len(gpus) == 2
    assert gpus[0] == {"name": "NVIDIA GeForce RTX 3060", "util": 15.0, "mem_used_mb": 1234, "mem_total_mb": 12288}


def test_parse_nvidia_smi_skips_garbage() -> None:
    assert resources.parse_nvidia_smi("garbage\n\nno,commas\n") == []


def test_disk_stats(tmp_path) -> None:
    stats = resources.disk_stats(str(tmp_path))
    assert stats is not None
    assert stats["total"] > 0
    assert 0 <= stats["percent"] <= 100


def test_collect_resources_shape(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(resources, "gpu_stats", lambda **kw: [])
    res = resources.collect_resources(str(tmp_path))
    assert set(res) == {"cpu", "memory", "disk", "gpu"}
    assert res["cpu"]["count"] >= 1
    assert isinstance(res["gpu"], list)


def test_prometheus_resource_metrics() -> None:
    text = render_prometheus(
        {
            "worker_uptime": 1,
            "targets": [],
            "resources": {
                "cpu": {"count": 2, "percent": 12.5},
                "memory": {"total": 2_000_000_000, "used": 1_000_000_000, "percent": 50.0},
                "disk": {"total": 10_000_000_000, "used": 6_000_000_000, "free": 4_000_000_000, "percent": 60.0},
                "gpu": [{"name": "RTX 3060", "util": 15.0, "mem_used_mb": 1024, "mem_total_mb": 12288}],
            },
        }
    )
    assert "tg_radio_cpu_count 2" in text
    assert "tg_radio_cpu_percent 12.5" in text
    assert "tg_radio_memory_percent 50.0" in text
    assert "tg_radio_memory_used_bytes 1000000000" in text
    assert "tg_radio_disk_percent 60.0" in text
    assert "tg_radio_disk_free_bytes 4000000000" in text
    assert 'tg_radio_gpu_util_percent{gpu="0",name="RTX 3060"} 15.0' in text
    assert 'tg_radio_gpu_memory_total_bytes{gpu="0",name="RTX 3060"} 12884901888' in text


def test_prometheus_without_resources_keeps_help_lines() -> None:
    text = render_prometheus({"worker_uptime": 1, "targets": []})
    assert "# TYPE tg_radio_cpu_count gauge" in text
    assert "# TYPE tg_radio_disk_percent gauge" in text
    # нет данных — сэмплы не выдумываются
    assert "tg_radio_cpu_percent" in text  # HELP/TYPE есть
    assert "tg_radio_cpu_percent 0" not in text  # но сэмпла нет
