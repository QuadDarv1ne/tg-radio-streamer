#!/usr/bin/env python3
"""Временный пробник источников логотипов станций (v2)."""
from __future__ import annotations

import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}


def get(url: str, timeout: float = 15.0, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers=headers or BROWSER_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as resp:
        return resp.read()


META_RE = re.compile(
    rb'<meta[^>]+(?:property|name)=["\'](og:image|twitter:image)["\'][^>]*>',
    re.IGNORECASE,
)
CONTENT_RE = re.compile(rb'content=["\']([^"\']+)["\']', re.IGNORECASE)
ICON_RE = re.compile(rb'<link[^>]+rel=["\'][^"\']*icon[^"\']*["\'][^>]*>', re.IGNORECASE)
HREF_RE = re.compile(rb'href=["\']([^"\']+)["\']', re.IGNORECASE)


def find_og(html: bytes, base: str) -> list[str]:
    out = []
    for m in META_RE.finditer(html):
        c = CONTENT_RE.search(m.group(0))
        if c:
            out.append(urllib.parse.urljoin(base, c.group(1).decode("utf-8", "ignore")))
    return out


def find_icons(html: bytes, base: str) -> list[str]:
    out = []
    for m in ICON_RE.finditer(html):
        h = HREF_RE.search(m.group(0))
        if h:
            out.append(urllib.parse.urljoin(base, h.group(1).decode("utf-8", "ignore")))
    return out


SITES = {
    "evropa_plus": "https://europaplus.ru/",
    "avtoradio": "https://www.avtoradio.ru/",
    "retro_fm": "https://retrofm.ru/",
    "chanson": "https://chanson.ru/",
    "nashe": "https://www.nashe.ru/",
    "record": "https://www.radiorecord.ru/",
    "energy": "https://www.energyfm.ru/",
    "loveradio": "https://www.loveradio.ru/",
    "dorognoe": "https://dorognoe.ru/",
    "rusradio": "https://rusradio.ru/",
    "hit_fm": "https://www.hitfm.ru/",
    "maximum": "https://maximum.ru/",
    "dfm": "https://dfm.ru/",
    "umor_fm": "https://humorfm.ru/",
    "comedy": "https://comedy-radio.ru/",
    "radio7": "https://radio7.ru/",
    "relaxfm": "https://relax-fm.ru/",
    "orfey": "https://orfey.ru/",
    "jazz_fm": "https://jazzfm.ru/",
    "montecarlo": "https://montecarlo.ru/",
    "vera": "https://radiovera.ru/",
    "maria": "https://radio-marija.ru/",
    "romantika": "https://romantika.ru/",
    "remixfm": "https://remixfm.ru/",
    "rodniki": "https://rodniki.fm/",
    "marusya": "https://radiopotok.ru/radio/1323",
    "lofi": "https://lofiradio.ru/",
    "legendy": "https://legendyfm.ru/",
    "atmosfera": "https://myradio24.org/atmo",
}

print("=== og:image по официальным сайтам ===")
for sid, url in SITES.items():
    try:
        html = get(url, timeout=15)
    except Exception as exc:  # noqa: BLE001
        print(f"[ERR] {sid:14} {type(exc).__name__}: {exc}")
        continue
    ogs = find_og(html, url)
    icons = find_icons(html, url)
    print(f"[{sid:14}] {url}")
    for u in ogs[:3]:
        print(f"    og   : {u}")
    for u in icons[:4]:
        print(f"    icon : {u}")
    if not ogs and not icons:
        print("    (нет og:image и иконок в HTML)")

print("\n=== Wikipedia REST с полными заголовками ===")
WIKI_HEADERS = {
    "User-Agent": "tg-radio-streamer-art/1.0 (contact: local dev)",
    "Accept": "application/json",
    "Accept-Language": "ru",
}
for title in ("Европа Плюс", "Ретро FM", "Наше Радио"):
    u = "https://ru.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title, safe="")
    try:
        data = get(u, headers=WIKI_HEADERS)
        s = json.loads(data)
        print(f"[OK ] {title}: orig={((s.get('originalimage') or {}).get('source',''))}")
    except Exception as exc:  # noqa: BLE001
        print(f"[ERR] {title}: {type(exc).__name__}: {exc}")
