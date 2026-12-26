"""Скрипт scripts/cleanup_vercel_deploys.py: планирование очистки деплоев."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cleanup_vercel_deploys.py"


def _load_cleanup():
    spec = importlib.util.spec_from_file_location("cleanup_vercel_deploys", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _dpl(did: str, *, target: str | None = None, current: bool = False, ts: int = 0) -> dict[str, Any]:
    d: dict[str, Any] = {"id": did, "createdAt": ts}
    if target is not None:
        d["target"] = target
    if current:
        d["current"] = True
    return d


def test_plan_keeps_current_and_last_production() -> None:
    mod = _load_cleanup()
    deploys = [
        _dpl("dpl_old1", target="production", ts=1000),
        _dpl("dpl_old2", target="production", ts=2000),
        _dpl("dpl_cur", target="production", ts=3000, current=True),
        _dpl("dpl_prev", ts=4000),
    ]
    plan = mod.plan_cleanup(deploys, keep=3)
    ids = [d["id"] for d in plan]
    # production старые уходят, preview без алиаса тоже уходит
    assert ids == ["dpl_prev"]


def test_plan_respects_keep_quota() -> None:
    mod = _load_cleanup()
    deploys = [_dpl(f"dpl_p{i}", target="production", ts=i) for i in range(1, 6)]
    plan = mod.plan_cleanup(deploys, keep=2)
    ids = [d["id"] for d in plan]
    assert ids == ["dpl_p1", "dpl_p2", "dpl_p3"]


def test_plan_nothing_to_delete() -> None:
    mod = _load_cleanup()
    deploys = [
        _dpl("dpl_cur", target="production", ts=1, current=True),
        _dpl("dpl_p2", target="production", ts=2),
        _dpl("dpl_p3", target="production", ts=3),
    ]
    assert mod.plan_cleanup(deploys, keep=3) == []


def test_plan_skips_idless_entries() -> None:
    mod = _load_cleanup()
    deploys = [
        _dpl("dpl_ok", target="production", ts=1),
        {"createdAt": 2},  # без id — не должно падать
    ]
    plan = mod.plan_cleanup(deploys, keep=1)
    assert [d["id"] for d in plan] == []
