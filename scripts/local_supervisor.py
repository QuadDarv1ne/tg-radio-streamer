#!/usr/bin/env python3
"""Супервайзер локального режима: держит живыми воркер и туннель-вотчер.

Запускает `python -m streamer.worker` и `python scripts/localtunnel_vercel_watch.py`
как детей, перезапускает их с экспоненциальным backoff, шлёт алерты в Telegram.

Режим «облако по умолчанию»: бот на Vercel (webhook), стример — здесь,
туннель localtunnel публикует CONTROL_URL. Воркер может быть запущен и извне
(например задачей логона) — тогда супервайзер не спавнит второй, а только
мониторит /health; то же с туннель-вотчером (его lock в data/.tunnel_watch.lock).

  python scripts/local_supervisor.py
  python scripts/local_supervisor.py --no-tunnel      # только воркер (запасной режим)
  python scripts/local_supervisor.py --check-interval 15

Остановка: Ctrl+C (дети завершаются вместе с супервайзером).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # pragma: no cover
    pass

from bot.tg_api_sync import notify_admins  # noqa: E402
from streamer.log_util import truncate_log_if_large  # noqa: E402

from scripts.localtunnel_vercel_watch import (  # noqa: E402
    _pid_alive,
    local_worker_ok,
    worker_listening,
)

log = logging.getLogger("supervisor")

RESTART_BACKOFF_BASE = 5.0
RESTART_BACKOFF_MAX = 60.0
STABLE_AFTER_SEC = 300.0


def _creation_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]


class ManagedChild:
    """Запущенный ребёнок + счётчики backoff."""

    def __init__(self, name: str, proc: subprocess.Popen[bytes] | None, *, external: bool) -> None:
        self.name = name
        self.proc = proc
        self.external = external  # запущен не супервайзером — только мониторим
        self.fail_count = 0
        self.stable_since = time.monotonic() if proc is not None or external else 0.0

    @property
    def alive(self) -> bool:
        if self.external:
            return True
        return self.proc is not None and self.proc.poll() is None

    def mark_stable(self) -> None:
        if self.alive and time.monotonic() - self.stable_since >= STABLE_AFTER_SEC:
            self.fail_count = 0

    def next_delay(self) -> float:
        return min(RESTART_BACKOFF_BASE * (2**self.fail_count), RESTART_BACKOFF_MAX)


class AlertState:
    """Cooldown-состояние алертов в data/supervisor.json."""

    def __init__(self, path: Path, cooldown: float) -> None:
        self.path = path
        self.cooldown = cooldown
        self.data = self._load()

    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def should_alert(self, key: str, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return now - float(self.data.get(key, 0)) >= self.cooldown

    def mark(self, key: str, now: float | None = None) -> None:
        self.data[key] = time.time() if now is None else now


class Supervisor:
    def __init__(self, *, with_tunnel: bool, check_interval: float, health_fail_limit: int, alerts: AlertState) -> None:
        self.with_tunnel = with_tunnel
        self.check_interval = check_interval
        self.health_fail_limit = health_fail_limit
        self.alerts = alerts
        self.py = sys.executable
        self.worker: ManagedChild | None = None
        self.tunnel: ManagedChild | None = None
        self.health_fail = 0

    # --- спавн -----------------------------------------------------------

    def _spawn(self, name: str, args: list[str], log_path: Path) -> subprocess.Popen[bytes] | None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        truncate_log_if_large(str(log_path), max_bytes=10 * 1024 * 1024)
        # дети пишут в лог-файл: форсируем UTF-8 stdout/stderr, иначе cp1251
        # роняет их на стрелках/эмодзи (UnicodeEncodeError)
        env = {
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
        log_fh = open(log_path, "ab")  # noqa: SIM115 — живёт вместе с ребёнком
        try:
            proc = subprocess.Popen(  # noqa: S603 — фиксированный список аргументов
                args,
                cwd=str(ROOT),
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                creationflags=_creation_flags(),
                env=env,
            )
        finally:
            log_fh.close()  # ребёнок держит свой дескриптор
        log.info("запущен %s (PID %s), лог: %s", name, proc.pid, log_path.name)
        return proc

    def spawn_worker(self, port: int) -> ManagedChild | None:
        if worker_listening(port):
            log.info("воркер на :%s уже запущен извне — мониторю без рестартов", port)
            return ManagedChild("worker", None, external=True)
        proc = self._spawn("worker", [self.py, "-m", "streamer.worker"], ROOT / "data" / "logs" / "worker.log")
        if proc is None:
            return None
        return ManagedChild("worker", proc, external=False)

    def spawn_tunnel(self) -> ManagedChild | None:
        lock = ROOT / "data" / ".tunnel_watch.lock"
        if lock.exists():
            try:
                old = int(lock.read_text(encoding="utf-8").strip())
            except ValueError:
                old = 0
            if old and _pid_alive(old):
                log.info("туннель-вотчер уже запущен извне (PID %s) — мониторю без рестартов", old)
                return ManagedChild("tunnel", None, external=True)
        proc = self._spawn(
            "tunnel",
            [self.py, "scripts/localtunnel_vercel_watch.py"],
            ROOT / "data" / "logs" / "tunnel.log",
        )
        if proc is None:
            return None
        return ManagedChild("tunnel", proc, external=False)

    # --- алерты ----------------------------------------------------------

    def alert(self, key: str, text: str) -> None:
        if not self.alerts.should_alert(key):
            return
        self.alerts.mark(key)
        self.alerts.save()
        bot_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
        admins = {int(x) for x in (os.getenv("ADMIN_IDS") or "").replace(";", ",").split(",") if x.strip().isdigit()}
        if not bot_token or not admins:
            log.warning("алерт без Telegram: %s", text)
            return
        notify_admins(bot_token, admins, text)
        log.info("алерт отправлен: %s", key)

    # --- цикл ------------------------------------------------------------

    def ensure_children(self, port: int) -> None:
        if self.worker is None or not self.worker.alive:
            delay = self.worker.next_delay() if self.worker else 0.0
            if self.worker is not None and not self.worker.external:
                self.alert(
                    "worker_down",
                    f"🚨 <b>tg-radio: воркер упал</b> (код {self.worker.proc.returncode if self.worker.proc else '?'})"
                    f"\nПерезапуск через {delay:.0f} с",
                )
            if delay > 0:
                time.sleep(delay)
            prev_fails = self.worker.fail_count if self.worker else 0
            self.worker = self.spawn_worker(port)
            if self.worker and not self.worker.external:
                self.worker.fail_count = prev_fails + 1
                self.worker.stable_since = time.monotonic()

        if self.with_tunnel and (self.tunnel is None or not self.tunnel.alive):
            delay = self.tunnel.next_delay() if self.tunnel else 0.0
            if self.tunnel is not None and not self.tunnel.external:
                code = self.tunnel.proc.returncode if self.tunnel.proc else "?"
                msg = f"🚨 <b>tg-radio: туннель-вотчер упал</b> (код {code})\nПерезапуск через {delay:.0f} с"
                self.alert("tunnel_down", msg)
            if delay > 0:
                time.sleep(delay)
            prev_fails = self.tunnel.fail_count if self.tunnel else 0
            self.tunnel = self.spawn_tunnel()
            if self.tunnel and not self.tunnel.external:
                self.tunnel.fail_count = prev_fails + 1
                self.tunnel.stable_since = time.monotonic()

    def check_health(self, port: int) -> None:
        assert self.worker is not None
        if self.worker.external:
            # чужой воркер: только health-алерты, рестарты не наши
            if local_worker_ok(port):
                if "health" in self.alerts.data:
                    self.alerts.data.pop("health")
                    self.alerts.save()
            else:
                self.alert("health", f"🚨 <b>tg-radio: воркер на :{port} не отвечает /health</b>")
            return

        if local_worker_ok(port):
            self.health_fail = 0
            self.worker.mark_stable()
            if "health" in self.alerts.data:
                self.alerts.data.pop("health")
                self.alerts.save()
                self.alert("recover", "🟢 <b>tg-radio: воркер снова отвечает</b>")
            return

        self.health_fail += 1
        if self.health_fail >= self.health_fail_limit:
            self.alert("health", f"🚨 <b>tg-radio: воркер не отвечает /health x{self.health_fail}</b> — перезапуск")
            log.warning("health x%s — рестарт воркера", self.health_fail)
            if self.worker.proc is not None:
                _kill_tree(self.worker.proc.pid)
            self.worker.proc = None  # ensure_children перезапустит с backoff
            self.health_fail = 0

    def run(self, port: int) -> None:
        log.info("старт супервайзера (tunnel=%s, проверка каждые %.0f с)", self.with_tunnel, self.check_interval)
        self.ensure_children(port)
        # дать воркеру подняться до первой health-проверки
        time.sleep(3.0)
        while True:
            try:
                self.ensure_children(port)
                if self.worker is not None:
                    self.check_health(port)
            except KeyboardInterrupt:
                log.info("остановка супервайзера")
                self.shutdown()
                return
            time.sleep(self.check_interval)

    def shutdown(self) -> None:
        for child in (self.worker, self.tunnel):
            if child and child.proc is not None and child.proc.poll() is None:
                _kill_tree(child.proc.pid)


def _kill_tree(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            check=False,
        )
        return
    try:
        os.kill(pid, 15)
    except OSError:
        pass


def _supervisor_lock_path() -> Path:
    return ROOT / "data" / ".supervisor.lock"


def acquire_lock() -> bool:
    """Один супервайзер на машину (lock с живым PID, атомарно).

    O_CREAT|O_EXCL — один системный вызов, гонка между двумя одновременными
    запусками (например, задача Kick и ручной старт) невозможна: второй
    увидит FileExistsError. Мёртвый PID → заменяем lock.
    """
    lock = _supervisor_lock_path()
    lock.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(2):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                old = int(lock.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                old = 0
            if old and _pid_alive(old):
                log.error("уже запущен супервайзер (PID %s)", old)
                return False
            if attempt == 0:
                lock.unlink(missing_ok=True)  # мёртвый PID — заменяем
                continue
            return False
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(str(os.getpid()))
            return True
    return False


def release_lock() -> None:
    lock = _supervisor_lock_path()
    try:
        if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            lock.unlink(missing_ok=True)
    except OSError:
        pass


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    parser = argparse.ArgumentParser(description="Супервайзер: воркер + туннель живыми держит")
    parser.add_argument("--port", type=int, default=int(os.getenv("CONTROL_PORT", "8080")))
    parser.add_argument("--no-tunnel", action="store_true", help="без туннель-вотчера (только воркер)")
    parser.add_argument("--check-interval", type=float, default=10.0)
    parser.add_argument("--health-fail-limit", type=int, default=3)
    parser.add_argument("--cooldown", type=float, default=900.0, help="секунды между одинаковыми алертами")
    args = parser.parse_args()

    if not acquire_lock():
        return 1
    alerts = AlertState(ROOT / "data" / "supervisor.json", args.cooldown)
    sup = Supervisor(
        with_tunnel=not args.no_tunnel,
        check_interval=max(5.0, args.check_interval),
        health_fail_limit=max(1, args.health_fail_limit),
        alerts=alerts,
    )
    try:
        sup.run(args.port)
    finally:
        release_lock()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
