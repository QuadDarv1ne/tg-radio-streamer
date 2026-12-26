"""Проверка радио-потока перед сменой источника (HTTP(S), доступность, тип audio)."""

from __future__ import annotations

import urllib.error
import urllib.request

_AUDIO_CT = ("audio/", "application/octet-stream", "mpeg")


def probe_radio_url(url: str, *, timeout: float = 12.0) -> tuple[bool, str]:
    """Вернёт (ok, detail). detail — Content-Type или текст ошибки."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        return False, "нужен http(s) URL"

    last_err = ""
    for method, headers in (
        ("HEAD", {}),
        ("GET", {"Range": "bytes=0-4095"}),
        ("GET", {}),
    ):
        req = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", 200)
                if code not in (200, 206):
                    last_err = f"HTTP {code}"
                    continue
                ct = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ct and not any(part in ct for part in _AUDIO_CT):
                    return False, f"не аудиопоток ({ct})"
                return True, ct or "audio"
        except urllib.error.HTTPError as exc:
            if exc.code in (405, 501) and method == "HEAD":
                continue
            last_err = f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            last_err = str(exc.reason or exc)
        except OSError as exc:
            last_err = str(exc)

    return False, last_err or "поток не отвечает"
