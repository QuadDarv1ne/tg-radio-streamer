"""Разбор страниц Retune FM (https://retunefm.com/radio/…) → прямой URL потока.

На странице станции stream указан в JSON-LD (schema.org RadioStation) и в data кнопки Play.
Retune не даёт один URL на весь каталог — только отдельные страницы станций.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

_RETUNE_RADIO_RE = re.compile(
    r"^https?://(?:www\.)?retunefm\.com/radio/([a-z0-9][a-z0-9-]*)/?$",
    re.IGNORECASE,
)
_STREAM_QUOTED_RE = re.compile(r'"stream"\s*:\s*"(https?://[^"\\]+)"')
_URL_TEMPLATE_RE = re.compile(r'"urlTemplate"\s*:\s*"(https?://[^"\\]+)"')
_LD_JSON_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def is_retunefm_station_page(url: str) -> bool:
    return bool(_RETUNE_RADIO_RE.match((url or "").strip()))


def _fetch_html(url: str, *, timeout: float = 15.0) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "tg-radio-streamer/1.0 (+https://github.com/tg-radio-streamer)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _stream_from_ld_json(html: str) -> tuple[str, str]:
    for block in _LD_JSON_RE.findall(html):
        try:
            data = json.loads(block.strip())
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("@type") != "RadioStation":
                continue
            name = str(item.get("name") or "").strip()
            action = item.get("potentialAction") or {}
            target = action.get("target") if isinstance(action, dict) else {}
            if isinstance(target, dict):
                tmpl = target.get("urlTemplate") or target.get("url")
                if isinstance(tmpl, str) and tmpl.startswith("http"):
                    return tmpl.strip(), name
    return "", ""


def parse_retunefm_html(html: str) -> tuple[str, str]:
    stream, name = _stream_from_ld_json(html)
    if stream:
        return stream, name
    m = _STREAM_QUOTED_RE.search(html)
    if m:
        return m.group(1), name
    m = _URL_TEMPLATE_RE.search(html)
    if m:
        return m.group(1), name
    return "", name


def resolve_retunefm_page(page_url: str, *, timeout: float = 15.0) -> tuple[str, str]:
    """Вернёт (stream_url, station_name). stream_url пустой, если не удалось разобрать."""
    page_url = page_url.strip()
    if not is_retunefm_station_page(page_url):
        raise ValueError("Ожидается ссылка вида https://retunefm.com/radio/slug/")
    if not page_url.endswith("/"):
        page_url += "/"
    try:
        html = _fetch_html(page_url, timeout=timeout)
    except urllib.error.URLError as exc:
        raise ValueError(f"Не удалось открыть страницу Retune FM: {exc.reason or exc}") from exc
    stream, name = parse_retunefm_html(html)
    if not stream:
        raise ValueError("На странице Retune FM не найден прямой URL потока (stream).")
    return stream, name
