"""scripts/local_supervisor.py — backoff, алерты, lock, монтирование детей."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "local_supervisor.py"


def _load():
    spec = importlib.util.spec_from_file_location("local_supervisor", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_alert_state_cooldown_and_persist(tmp_path) -> None:
    mod = _load()
    path = tmp_path / "supervisor.json"
    st = mod.AlertState(path, cooldown=60.0)
    assert st.should_alert("k")
    st.mark("k", now=1000.0)
    st.save()
    assert not st.should_alert("k", now=1030.0)
    assert st.should_alert("k", now=1061.0)
    # перечитали с диска — состояние сохранилось
    st2 = mod.AlertState(path, cooldown=60.0)
    assert not st2.should_alert("k", now=1030.0)


def test_managed_child_backoff_grows_and_resets() -> None:
    mod = _load()
    child = mod.ManagedChild("w", None, external=True)
    child.fail_count = 3
    child.stable_since -= mod.STABLE_AFTER_SEC + 1
    child.mark_stable()
    assert child.fail_count == 0
    assert child.next_delay() == mod.RESTART_BACKOFF_BASE


def _sup(tmp_path):
    mod = _load()
    return mod, mod.Supervisor(
        with_tunnel=False, check_interval=5, health_fail_limit=3, alerts=mod.AlertState(tmp_path / "s.json", 60)
    )


def test_spawn_worker_skips_when_port_taken(tmp_path, monkeypatch) -> None:
    mod, sup = _sup(tmp_path)
    monkeypatch.setattr(mod, "worker_listening", lambda port: True)
    child = sup.spawn_worker(8080)
    assert child is not None and child.external and child.alive


def test_spawn_worker_creates_process(tmp_path, monkeypatch) -> None:
    mod, sup = _sup(tmp_path)
    monkeypatch.setattr(mod, "worker_listening", lambda port: False)
    fake = SimpleNamespace(poll=lambda: 0, pid=4242, returncode=0)

    def fake_popen(*a, **k):
        return fake

    with patch.object(mod.subprocess, "Popen", fake_popen), patch.object(mod, "_kill_tree"):
        child = sup.spawn_worker(8080)
    assert child is not None and not child.external and child.proc is fake


def test_ensure_children_restarts_after_delay(tmp_path, monkeypatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, "worker_listening", lambda port: False)
    monkeypatch.setattr(mod, "time", mod.time)  # реальный time
    sleeps: list[float] = []
    monkeypatch.setattr(mod.time, "sleep", lambda s: sleeps.append(s))
    spawns: list[str] = []

    def fake_spawn(self, port):  # noqa: ARG001 — сигнатура метода
        spawns.append("worker")
        return mod.ManagedChild("worker", None, external=False)

    mod, sup = _sup(tmp_path)
    # ребёнок уже умер
    dead = mod.ManagedChild("worker", SimpleNamespace(poll=lambda: 1, returncode=3, pid=1), external=False)
    dead.fail_count = 2
    sup.worker = dead
    with patch.object(mod.Supervisor, "spawn_worker", fake_spawn):
        sup.ensure_children(8080)
    assert spawns == ["worker"]
    assert sup.worker.fail_count == 3
    assert 20.0 in sleeps  # 5 * 2**2


def test_check_health_external_worker_alerts_without_restart(tmp_path, monkeypatch) -> None:
    mod = _load()
    alerts = mod.AlertState(tmp_path / "s.json", 60)
    sup = mod.Supervisor(with_tunnel=False, check_interval=5, health_fail_limit=1, alerts=alerts)
    sup.worker = mod.ManagedChild("worker", None, external=True)
    sent: list[str] = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:t")
    monkeypatch.setenv("ADMIN_IDS", "42")
    monkeypatch.setattr(mod, "notify_admins", lambda t, ids, text: sent.append(text))
    monkeypatch.setattr(mod, "local_worker_ok", lambda port: False)
    sup.check_health(8080)
    assert sup.worker.alive  # внешний не рестартится
    assert sent and "не отвечает" in sent[0]


def test_check_health_restarts_after_failures(tmp_path, monkeypatch) -> None:
    mod = _load()
    alerts = mod.AlertState(tmp_path / "s.json", 60)
    sup = mod.Supervisor(with_tunnel=False, check_interval=5, health_fail_limit=2, alerts=alerts)
    proc = SimpleNamespace(pid=999, poll=lambda: None, returncode=None)
    sup.worker = mod.ManagedChild("worker", proc, external=False)
    killed: list[int] = []
    monkeypatch.setattr(mod, "_kill_tree", lambda pid: killed.append(pid))
    monkeypatch.setattr(mod, "local_worker_ok", lambda port: False)
    sup.check_health(8080)
    assert killed == []  # первый сбой — ещё терпим
    sup.check_health(8080)
    assert killed == [999]  # второй подряд — рестарт
    assert sup.health_fail == 0


def test_check_health_recovers(tmp_path, monkeypatch) -> None:
    mod = _load()
    alerts = mod.AlertState(tmp_path / "s.json", 60)
    alerts.mark("health", now=1.0)
    sup = mod.Supervisor(with_tunnel=False, check_interval=5, health_fail_limit=1, alerts=alerts)
    sup.worker = mod.ManagedChild("worker", SimpleNamespace(pid=1, poll=lambda: None), external=False)
    sent: list[str] = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:t")
    monkeypatch.setenv("ADMIN_IDS", "42")
    monkeypatch.setattr(mod, "notify_admins", lambda t, ids, text: sent.append(text))
    monkeypatch.setattr(mod, "local_worker_ok", lambda port: True)
    sup.check_health(8080)
    assert sent and "🟢" in sent[0]
    assert "health" not in alerts.data


def test_supervisor_lock(tmp_path, monkeypatch) -> None:
    mod = _load()
    monkeypatch.setattr(mod, "_supervisor_lock_path", lambda: tmp_path / ".supervisor.lock")
    assert mod.acquire_lock()
    assert not mod.acquire_lock()  # второй не проходит
    mod.release_lock()
    assert mod.acquire_lock()


def test_lock_ignores_dead_pid(tmp_path, monkeypatch) -> None:
    mod = _load()
    lock = tmp_path / ".supervisor.lock"
    lock.write_text("999999999", encoding="utf-8")
    monkeypatch.setattr(mod, "_supervisor_lock_path", lambda: lock)
    monkeypatch.setattr(mod, "_pid_alive", lambda pid: False)
    assert mod.acquire_lock()


def test_alerts_without_telegram_env_only_log(tmp_path, monkeypatch) -> None:
    mod = _load()
    alerts = mod.AlertState(tmp_path / "s.json", 60)
    sup = mod.Supervisor(with_tunnel=False, check_interval=5, health_fail_limit=1, alerts=alerts)
    sent: list[str] = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "")
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    monkeypatch.setattr(mod, "notify_admins", lambda t, ids, text: sent.append(text))
    sup.alert("k", "тест")
    assert sent == []
    assert "k" in alerts.data  # помечен, чтобы не спамить при каждом цикле
