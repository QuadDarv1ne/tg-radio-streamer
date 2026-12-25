"""Netlify: GET /health для мониторинга (без Telegram)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from bot.worker_monitor import probe_worker  # noqa: E402

CONTROL_URL = os.getenv("CONTROL_URL", "").strip()
CONTROL_TOKEN = os.getenv("CONTROL_TOKEN", "").strip()


def handler(event, context):
    if (event or {}).get("httpMethod", "GET") != "GET":
        return {"statusCode": 405, "body": "method not allowed"}
    body = {"ok": True, "service": "tg-radio-streamer webhook (Netlify)", "worker": None}
    if CONTROL_URL:
        result = probe_worker(CONTROL_URL, CONTROL_TOKEN, timeout=5.0)
        body["worker"] = {
            "ok": result.ok,
            "message": result.message,
            "running_streams": result.data.get("running_streams"),
            "targets_total": result.data.get("targets_total"),
        }
    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }