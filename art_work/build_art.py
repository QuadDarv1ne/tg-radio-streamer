#!/usr/bin/env python3
"""Сборка обложек радиостанций: FullHD 1920x1080 JPEG, белый фон.

Источники (по приоритету):
  1. Явные прямые URL логотипов (EXPLICIT).
  2. og:image / twitter:image главной страницы сайта.
  3. apple-touch-icon / icon из HTML.
  4. Google favicon 256.
Выбирается картинка с максимальной площадью, затем нормализуется ffmpeg
(масштаб логотипа + наложение на белый холст 1920x1080).

  python art_work/build_art.py                 # все станции
  python art_work/build_art.py --only evropa_plus,retro_fm
  python art_work/build_art.py --size 1920x1080
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import re
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from streamer.proc_util import popen_flags  # noqa: E402

OUT_DIR = os.path.join(ROOT, "assets", "station_art")
REPORT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.txt")

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
}

# --- официальные сайты (для скрейпа og:image / иконок) ---
SITE = {
    "rp_main": "https://radioparadise.com/",
    "rp_aac": "https://radioparadise.com/",
    "rp_mellow": "https://radioparadise.com/",
    "rp_rock": "https://radioparadise.com/",
    "rp_global": "https://radioparadise.com/",
    "evropa_plus": "https://europaplus.ru/",
    "avtoradio": "https://www.avtoradio.ru/",
    "romantika": "https://romantika.ru/",
    "vera": "https://radiovera.ru/",
    "maria": "https://radio-marija.ru/",
    "dorognoe": "https://dorognoe.ru/",
    "chanson": "https://chanson.ru/",
    "hit_fm": "https://www.hitfm.ru/",
    "maximum": "https://maximum.ru/",
    "dfm": "https://dfm.ru/",
    "jazz_fm": "https://jazzfm.ru/",
    "retro_fm": "https://retrofm.ru/",
    "montecarlo": "https://montecarlo.ru/",
    "nashe": "https://www.nashe.ru/",
    "record": "https://www.radiorecord.ru/",
    "energy": "https://www.energyfm.ru/",
    "loveradio": "https://www.loveradio.ru/",
    "orfey": "https://orfey.ru/",
    "atmosfera": "https://myradio24.org/atmo",
    "rusradio": "https://rusradio.ru/",
    "rodniki": "https://rodniki.fm/",
    "relaxfm": "https://relax-fm.ru/",
    "remixfm": "https://remixfm.ru/",
    "radio7": "https://radio7.ru/",
    "marusya": "https://radiopotok.ru/radio/1323",
    "umor_fm": "https://humorfm.ru/",
    "shanson": "https://chanson.ru/",
    "comedy": "https://comedy-radio.ru/",
    "lofi": "https://lofiradio.ru/",
    "legendy": "https://legendyfm.ru/",
}

# --- явные прямые URL (приоритет выше скрейпа) ---
EXPLICIT: dict[str, list[str]] = {
    "soma_groovesalad": ["https://somafm.com/logos/512/groovesalad512.png"],
    "soma_indiepop": ["https://somafm.com/logos/512/indiepop512.png"],
    "soma_dronezone": ["https://somafm.com/logos/512/dronezone512.png"],
}

META_RE = re.compile(rb"<meta[^>]+>", re.IGNORECASE)
CONTENT_RE = re.compile(rb'content=["\']([^"\']+)["\']', re.IGNORECASE)
PROP_RE = re.compile(rb'(?:property|name)=["\'](og:image|og:image:secure_url|twitter:image)["\']', re.IGNORECASE)
LINK_RE = re.compile(rb"<link[^>]+>", re.IGNORECASE)
HREF_RE = re.compile(rb'href=["\']([^"\']+)["\']', re.IGNORECASE)
REL_RE = re.compile(rb'rel=["\']([^"\']+)["\']', re.IGNORECASE)
IMG_SRC_RE = re.compile(rb'<img[^>]+>', re.IGNORECASE)
SRC_RE = re.compile(rb'src=["\']([^"\']+)["\']', re.IGNORECASE)


def http_get(url: str, timeout: float = 12.0, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers=headers or HEADERS)
    with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as resp:
        return resp.read()


def scrape_candidates(site: str) -> list[str]:
    out: list[str] = []
    try:
        html = http_get(site)
    except Exception:  # noqa: BLE001
        return out
    for m in META_RE.finditer(html):
        tag = m.group(0)
        if PROP_RE.search(tag):
            c = CONTENT_RE.search(tag)
            if c:
                out.append(urllib.parse.urljoin(site, c.group(1).decode("utf-8", "ignore")))
    for m in LINK_RE.finditer(html):
        tag = m.group(0)
        rel_match = REL_RE.search(tag)
        rel = rel_match.group(1).lower() if rel_match else b""
        if b"icon" in rel or b"logo" in rel:
            h = HREF_RE.search(tag)
            if h:
                out.append(urllib.parse.urljoin(site, h.group(1).decode("utf-8", "ignore")))
    # ссылки на изображения с "logo" в пути
    for m in IMG_SRC_RE.finditer(html):
        s = SRC_RE.search(m.group(0))
        if s:
            u = s.group(1).decode("utf-8", "ignore")
            if "logo" in u.lower():
                out.append(urllib.parse.urljoin(site, u))
    return out


def google_favicon(host: str) -> list[str]:
    return [
        f"https://www.google.com/s2/favicons?domain={host}&sz=256",
        f"https://www.google.com/s2/favicons?domain={host}&sz=128",
    ]


def image_dims(ffprobe: str, path: str) -> tuple[int, int] | None:
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=20, check=False, **popen_flags(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = (r.stdout or "").strip().splitlines()[0] if r.stdout.strip() else ""
    parts = line.split(",")
    if len(parts) != 2 or not parts[0].isdigit():
        return None
    return int(parts[0]), int(parts[1])


def is_image(data: bytes) -> bool:
    return (
        data.startswith(b"\xff\xd8\xff")
        or data.startswith(b"\x89PNG\r\n\x1a\n")
        or data[:6] in (b"GIF87a", b"GIF89a")
        or (data.startswith(b"RIFF") and len(data) > 12 and data[8:12] == b"WEBP")
        or data.startswith(b"BM")
    )


def ext_of(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data.startswith(b"RIFF") and len(data) > 12 and data[8:12] == b"WEBP":
        return ".webp"
    return ".bin"


def download(url: str, dest_dir: str, idx: int) -> tuple[str, str]:
    """Вернуть (путь|'', url)."""
    if not url or url.lower().endswith(".svg"):
        return "", url
    try:
        data = http_get(url, timeout=12)
    except Exception:  # noqa: BLE001
        return "", url
    if len(data) < 200 or not is_image(data):
        return "", url
    path = os.path.join(dest_dir, f"c{idx}{ext_of(data)}")
    with open(path, "wb") as fh:
        fh.write(data)
    return path, url


def normalize(ffmpeg: str, src: str, dest: str, size: str) -> bool:
    w, h = size.split("x", 1)
    logo_h = max(240, int(h) // 2)
    logo_w = int(w) * 1400 // 1920
    fc = (
        f"[0:v]scale={logo_w}:{logo_h}:force_original_aspect_ratio=decrease"
        f":flags=lanczos[logo];"
        f"color=c=white:s={w}x{h}[bg];"
        f"[bg][logo]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p"
    )
    try:
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src,
             "-filter_complex", fc, "-frames:v", "1", "-q:v", "2", "-update", "1", dest],
            check=True, timeout=120, **popen_flags(),
        )
        return os.path.isfile(dest) and os.path.getsize(dest) > 500
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return False


def ffprobe_for(ffmpeg: str) -> str:
    d, b = os.path.split(ffmpeg)
    stem, ext = os.path.splitext(b)
    if stem.lower() == "ffmpeg":
        cand = os.path.join(d, f"ffprobe{ext}") if d else f"ffprobe{ext}"
        if os.path.isfile(cand):
            return cand
    return "ffprobe"


def build_one(sid: str, size: str, ffmpeg: str, ffprobe: str) -> tuple[str, str]:
    site = SITE.get(sid, "")
    urls: list[str] = list(EXPLICIT.get(sid, []))
    if site:
        urls += scrape_candidates(site)
        host = urllib.parse.urlparse(site).netloc
        urls += google_favicon(host)
    seen: set[str] = set()
    cands = [u for u in urls if not (u in seen or seen.add(u))]

    with tempfile.TemporaryDirectory() as tmp:
        best: tuple[int, str, str, str] = (0, "", "", "")  # area,path,url,ext
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            futs = [ex.submit(download, u, tmp, i) for i, u in enumerate(cands)]
            for f in cf.as_completed(futs):
                path, url = f.result()
                if not path:
                    continue
                dims = image_dims(ffprobe, path)
                if not dims:
                    continue
                area = dims[0] * dims[1]
                if area > best[0]:
                    best = (area, path, url, os.path.splitext(path)[1])
        if not best[0]:
            return sid, "FAIL (нет валидных изображений)"
        final = os.path.join(OUT_DIR, f"{sid}.jpg")
        if not normalize(ffmpeg, best[1], final, size):
            return sid, f"FAIL normalize ({best[2]})"
        dims = image_dims(ffprobe, best[1]) or (0, 0)
        return sid, f"OK  {dims[0]}x{dims[1]} <- {best[2]}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--ffmpeg", default=os.getenv("FFMPEG_BIN", "ffmpeg"))
    args = ap.parse_args()

    os.makedirs(OUT_DIR, exist_ok=True)
    want = {x.strip() for x in args.only.split(",") if x.strip()}
    ids = [i for i in SITE if not want or i in want]
    ffprobe = ffprobe_for(args.ffmpeg)

    lines: list[str] = []
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(build_one, sid, args.size, args.ffmpeg, ffprobe): sid for sid in ids}
        for f in cf.as_completed(futs):
            sid, status = f.result()
            line = f"{sid:16} {status}"
            print(line, flush=True)
            lines.append(line)

    lines.sort()
    with open(REPORT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"\nОтчёт: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
