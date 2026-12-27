#!/usr/bin/env python3
"""localtunnel → .env CONTROL_URL → Vercel Production (и redeploy).

Держит туннель к воркеру на :8080; при новом URL обновляет Vercel автоматически.
Параллельно читает stdout localtunnel (иначе буфер заливается и туннель падает)
и периодически проверяет GET /health через публичный URL.

Нужны: Node/npx, запущенный ``python -m streamer.worker``, ``vercel login``.

  python scripts/localtunnel_vercel_watch.py
  python scripts/localtunnel_vercel_watch.py --no-vercel   # только .env
  python scripts/localtunnel_vercel_watch.py --dry-run

Остановка: Ctrl+C.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from bot.control_http import control_request_headers  # noqa: E402
from streamer.proc_util import popen_flags  # noqa: E402

from scripts.dotenv_util import update_dotenv_key  # noqa: E402

LT_URL_RE = re.compile(r"your url is:\s*(https://\S+)", re.IGNORECASE)
DEFAULT_LT = ("npx", "--yes", "localtunnel@2.0.2")


def worker_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def local_worker_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            data = json.loads(resp.read().decode())
        return bool(data.get("ok"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return False


def wait_tunnel_ready(public_url: str, *, attempts: int = 10, delay: float = 3.0) -> None:
    """loca.lt часто отвечает только через несколько секунд после «your url is:»."""
    for i in range(attempts):
        if tunnel_health(public_url):
            return
        if i + 1 < attempts:
            time.sleep(delay)
    raise RuntimeError("туннель поднялся, но /health через loca.lt недоступен")


def tunnel_health(public_url: str, *, timeout: float = 25.0) -> bool:
    """Проверка, что прокси loca.lt реально доходит до воркера."""
    base = public_url.rstrip("/")
    req = urllib.request.Request(
        f"{base}/health",
        headers=control_request_headers(base),
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode())
        return bool(data.get("ok"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError):
        return False


def _npx_cmd(port: int) -> list[str]:
    if os.name == "nt":
        npx = shutil.which("npx") or shutil.which("npx.cmd")
        if not npx:
            raise SystemExit("npx не найден — установите Node.js")
        return [npx, *DEFAULT_LT[1:], "--port", str(port)]
    return [*DEFAULT_LT, "--port", str(port)]


def start_localtunnel(port: int) -> subprocess.Popen[str]:
    return subprocess.Popen(
        _npx_cmd(port),
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        # npx/.cmd на Windows — консольное приложение: без флага мигает окно
        **popen_flags(),
    )


def _start_stdout_drain(proc: subprocess.Popen[str]) -> threading.Event:
    """Читать stdout до EOF — иначе localtunnel может зависнуть на полном PIPE."""
    stop = threading.Event()

    def _run() -> None:
        assert proc.stdout is not None
        while not stop.is_set():
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
                continue
            print(line, end="", flush=True)

    threading.Thread(target=_run, name="lt-drain", daemon=True).start()
    return stop


def read_tunnel_url(proc: subprocess.Popen[str], *, wait_sec: float = 90.0) -> str:
    assert proc.stdout is not None
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"localtunnel завершился (код {proc.returncode}) до выдачи URL")
        line = proc.stdout.readline()
        if not line:
            time.sleep(0.2)
            continue
        print(line, end="", flush=True)
        m = LT_URL_RE.search(line)
        if m:
            return m.group(1).rstrip("/")
    raise TimeoutError("не дождались строки «your url is:» от localtunnel")


def sync_dotenv(control_url: str) -> bool:
    env_path = ROOT / ".env"
    changed = update_dotenv_key(env_path, "CONTROL_URL", control_url)
    if changed:
        print(f"  .env CONTROL_URL = {control_url}")
    else:
        print(f"  .env CONTROL_URL уже {control_url}")
    return changed


def sync_vercel(control_url: str, *, dry_run: bool, deploy: bool) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("push_vercel_env", ROOT / "scripts" / "push_vercel_env.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("не удалось загрузить push_vercel_env.py")
    pv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pv)

    print("  Vercel Production CONTROL_URL…")
    pv.push_control_url(
        control_url,
        dry_run=dry_run,
        deploy=deploy,
        push_token=False,
    )


def cleanup_old_deploys(*, keep: int | None = None) -> None:
    """Удалить старые production-деплои после очередного deploy (каждый URL туннеля = деплой)."""
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "cleanup_vercel_deploys", ROOT / "scripts" / "cleanup_vercel_deploys.py"
        )
        if spec is None or spec.loader is None:
            return
        cl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cl)
        if keep is None:
            keep = int(os.getenv("VERCEL_KEEP_DEPLOYS", "3"))
        deployments = cl.list_deployments(str(ROOT))
        to_delete = cl.plan_cleanup(deployments, keep=keep)
        if to_delete:
            removed = cl.remove_deployments([d["id"] for d in to_delete], str(ROOT))
            print(f"  (очистка Vercel: удалено {removed}/{len(to_delete)} старых деплоев, keep={keep})")
    except (SystemExit, OSError, RuntimeError, ValueError) as exc:
        print(f"  (очистка Vercel пропущена: {exc})", file=sys.stderr)


def publish_url(
    url: str,
    *,
    last_published: str,
    use_vercel: bool,
    dry_run: bool,
    deploy: bool,
) -> str:
    """Синхронизировать .env и Vercel; redeploy только если URL изменился."""
    sync_dotenv(url)
    if not use_vercel:
        if not dry_run:
            print("  (Vercel пропущен — без --no-vercel)")
        return url
    if url != last_published or dry_run:
        need_deploy = deploy and url != last_published
        sync_vercel(url, dry_run=dry_run, deploy=need_deploy)
        if url != last_published and deploy and not dry_run:
            print("  (vercel --prod — новый URL туннеля)")
            cleanup_old_deploys()
        elif url == last_published:
            print("  (URL тот же — redeploy не нужен)")
    return url


def watch_tunnel_loop(
    proc: subprocess.Popen[str],
    url: str,
    port: int,
    *,
    health_interval: float,
    failures_to_restart: int = 3,
) -> str:
    """Ждать, пока туннель жив и отвечает /health. Возвращает причину остановки."""
    next_check = time.monotonic() + health_interval  # дать воркеру стабилизироваться после deploy
    local_fail = 0
    tunnel_fail = 0
    while proc.poll() is None:
        now = time.monotonic()
        if now >= next_check:
            if local_worker_ok(port):
                local_fail = 0
            else:
                local_fail += 1
                if local_fail >= failures_to_restart:
                    return f"воркер на 127.0.0.1 не отвечает на /health ({local_fail} подряд)"
            if tunnel_health(url):
                tunnel_fail = 0
            else:
                tunnel_fail += 1
                if tunnel_fail >= failures_to_restart:
                    return f"туннель не отвечает (502/таймаут) — перезапуск ({tunnel_fail} подряд)"
            next_check = now + health_interval
        time.sleep(1)
    return f"localtunnel завершился (код {proc.returncode})"


def run_session(
    port: int,
    *,
    last_published: str,
    use_vercel: bool,
    dry_run: bool,
    deploy: bool,
    health_interval: float,
) -> tuple[str, str]:
    print(f"Запуск localtunnel → 127.0.0.1:{port}")
    proc = start_localtunnel(port)
    drain_stop: threading.Event | None = None
    try:
        url = read_tunnel_url(proc)
        print(f"\n→ Туннель: {url}\n")
        print("  ждём доступность /health через туннель…", flush=True)
        wait_tunnel_ready(url)

        drain_stop = _start_stdout_drain(proc)
        published = publish_url(
            url,
            last_published=last_published,
            use_vercel=use_vercel,
            dry_run=dry_run,
            deploy=deploy,
        )
        print(f"\nТуннель активен (health-check каждые {health_interval:.0f} с). Ctrl+C — остановить.\n")
        reason = watch_tunnel_loop(proc, url, port, health_interval=health_interval)
        print(reason)
        return published, reason
    finally:
        if drain_stop is not None:
            drain_stop.set()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def acquire_watch_lock() -> Path | None:
    """Не запускать два watcher одновременно — лишние deploy и 502.

    O_CREAT|O_EXCL — атомарно, без гонки между двумя одновременными запусками
    (супервайзер + ручной старт): второй увидит FileExistsError.
    """
    lock = ROOT / "data" / ".tunnel_watch.lock"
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
                print(f"Уже запущен watcher (PID {old}). Остановите его или удалите {lock}", file=sys.stderr)
                return None
            if attempt == 0:
                lock.unlink(missing_ok=True)  # мёртвый PID — заменяем
                continue
            return None
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(str(os.getpid()))
            return lock
    return None


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        r = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            **popen_flags(),
        )
        return str(pid) in (r.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="localtunnel + авто-синхронизация CONTROL_URL с Vercel")
    parser.add_argument("--port", type=int, default=int(os.getenv("CONTROL_PORT", "8080")))
    parser.add_argument("--no-vercel", action="store_true", help="только обновить .env")
    parser.add_argument("--no-deploy", action="store_true", help="обновить env на Vercel без redeploy")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--health-interval",
        type=float,
        default=float(os.getenv("LT_HEALTH_INTERVAL", "45")),
        help="интервал проверки /health через туннель (сек)",
    )
    parser.add_argument(
        "--restart-delay",
        type=float,
        default=5.0,
        help="пауза перед перезапуском туннеля после обрыва",
    )
    args = parser.parse_args()
    lock_path = acquire_watch_lock()
    if lock_path is None:
        return 1

    try:
        if not worker_listening(args.port):
            print(
                f"Воркер не слушает 127.0.0.1:{args.port}. Сначала: python -m streamer.worker",
                file=sys.stderr,
            )
            return 1

        last_published = (os.getenv("CONTROL_URL") or "").strip().rstrip("/")
        while True:
            try:
                last_published, _reason = run_session(
                    args.port,
                    last_published=last_published,
                    use_vercel=not args.no_vercel,
                    dry_run=args.dry_run,
                    deploy=not args.no_deploy,
                    health_interval=max(15.0, args.health_interval),
                )
            except KeyboardInterrupt:
                print("\nОстановлено.")
                return 0
            except (RuntimeError, TimeoutError, SystemExit) as exc:
                print(f"Ошибка: {exc}", file=sys.stderr)
            if args.dry_run:
                return 1
            print(f"Перезапуск через {args.restart_delay:.0f} с…")
            time.sleep(args.restart_delay)
    finally:
        try:
            if lock_path.exists() and lock_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                lock_path.unlink(missing_ok=True)
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
