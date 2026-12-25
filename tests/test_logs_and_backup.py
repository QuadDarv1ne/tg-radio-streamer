"""Логи целей (/logs) и резервное копирование data/."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from bot.log_format import format_target_log
from fastapi.testclient import TestClient
from streamer.config import WorkerConfig
from streamer.data_backup import backup_data_dir
from streamer.log_util import tail_lines
from streamer.worker import StreamerWorker

ROOT = Path(__file__).resolve().parents[1]
BACKUP_SCRIPT = ROOT / "scripts" / "backup_data.py"


def test_tail_lines_reads_end(tmp_path) -> None:
    log = tmp_path / "x.log"
    log.write_text("line1\nline2\nline3\n", encoding="utf-8")
    assert tail_lines(str(log), max_lines=2) == "line2\nline3"


def test_read_target_log_api(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("CONTROL_TOKEN", raising=False)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "tg.log").write_text("ffmpeg ok\n", encoding="utf-8")
    (tmp_path / "targets.json").write_text(
        '{"tg": {"url": "rtmp://x", "enabled": true}}', encoding="utf-8"
    )
    cfg = WorkerConfig()
    cfg.data_dir = str(tmp_path)
    cfg.control_token = ""
    worker = StreamerWorker(cfg)
    client = TestClient(worker.build_api())
    resp = client.get("/targets/tg/log?lines=5")
    assert resp.status_code == 200
    assert "ffmpeg ok" in resp.json()["text"]


def test_format_target_log_escapes_html() -> None:
    text = format_target_log("tg", "<error> & fail")
    assert "&lt;error&gt;" in text
    assert "&amp;" in text


def test_backup_prunes_old(tmp_path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "targets.json").write_text("{}", encoding="utf-8")
    for i in range(3):
        backup_data_dir(str(data), keep=2, reason=f"n{i}")
    backups = list((data / "backups").iterdir())
    assert len(backups) == 2


def test_backup_data_copies_targets(tmp_path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "targets.json").write_text("{}", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("backup_data", BACKUP_SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    saved = sys.argv
    try:
        sys.argv = ["backup_data.py", "--data-dir", str(data), "--keep", "5"]
        assert mod.main() == 0
    finally:
        sys.argv = saved
    backups = list((data / "backups").iterdir())
    assert len(backups) == 1
    assert (backups[0] / "targets.json").is_file()