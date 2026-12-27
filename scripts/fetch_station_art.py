#!/usr/bin/env python3
"""Скачать обложки станций в data/art/ (Full HD 1920×1080 JPEG для стрима).

  python scripts/fetch_station_art.py
  python scripts/fetch_station_art.py --size 1920x1080 --ids rp_main,evropa_plus
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.stations import STATIONS, Station  # noqa: E402
from streamer.proc_util import popen_flags  # noqa: E402

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)
DEFAULT_SIZE = "1920x1080"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLED_DIR = os.path.join(ROOT, "assets", "station_art")


def copy_bundled(st: Station, dest_jpg: str) -> bool:
    """Локальный резерв из репозитория (assets/station_art/<id>.jpg)."""
    src = os.path.join(BUNDLED_DIR, f"{st.id}.jpg")
    if not os.path.isfile(src):
        return False
    # Старый общий плейсхолдер Radio Paradise, ошибочно размноженный на все станции.
    if os.path.getsize(src) == 121230:
        return False
    try:
        shutil.copy2(src, dest_jpg)
        return os.path.getsize(dest_jpg) >= 500
    except OSError:
        return False


def _image_ext(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data.startswith(b"RIFF") and len(data) > 12 and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith(b"\x00\x00\x01\x00"):
        return ".ico"
    return ""


def download(url: str, dest_dir: str) -> str:
    """Скачать файл; вернуть путь к raw или пустую строку."""
    if not url:
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = resp.read()
        if len(data) < 80:
            return ""
        low = data[:256].lstrip().lower()
        if low.startswith(b"<!doctype") or low.startswith(b"<html"):
            return ""
        ext = _image_ext(data) or ".bin"
        if ext == ".bin":
            return ""
        path = os.path.join(dest_dir, f"raw{ext}")
        with open(path, "wb") as fh:
            fh.write(data)
        return path
    except (urllib.error.URLError, OSError, ValueError):
        return ""


def placeholder(st: Station, dest: str, size: str, ffmpeg: str) -> bool:
    """Цветная заглушка без drawtext (на Windows ffmpeg часто падает на шрифтах)."""
    w, h = size.split("x", 1)
    hue = sum(ord(c) for c in st.id) % 60
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c=0x1a2030:s={w}x{h}:r=1",
        "-vf",
        f"hue=h={hue}:s=0.35",
        "-frames:v",
        "1",
        "-update",
        "1",
        dest,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=30, **popen_flags())
        return os.path.isfile(dest) and os.path.getsize(dest) > 500
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return False


def _origin(url: str) -> str:
    from urllib.parse import urlparse

    p = urlparse(url)
    if p.scheme in ("http", "https") and p.netloc:
        return f"{p.scheme}://{p.netloc}"
    return ""


STATION_SITES: dict[str, str] = {
    "rp_main": "https://radioparadise.com",
    "rp_aac": "https://radioparadise.com",
    "rp_mellow": "https://radioparadise.com",
    "rp_rock": "https://radioparadise.com",
    "rp_global": "https://radioparadise.com",
    "soma_groovesalad": "https://somafm.com",
    "soma_indiepop": "https://somafm.com",
    "soma_dronezone": "https://somafm.com",
    "evropa_plus": "https://europaplus.ru",
    "avtoradio": "https://www.avtoradio.ru",
    "romantika": "https://romantika.ru",
    "vera": "https://radiovera.ru",
    "maria": "https://www.radiomaria.ru",
    "dorognoe": "https://dorognoe.ru",
    "chanson": "https://chanson.ru",
    "hit_fm": "https://www.hitfm.ru",
    "maximum": "https://maximum.ru",
    "dfm": "https://dfm.ru",
    "jazz_fm": "https://radiojazzfm.ru",
    "retro_fm": "https://retrofm.ru",
    "montecarlo": "https://montecarlo.ru",
    "nashe": "https://www.nashe.ru",
    "record": "https://www.radiorecord.ru",
    "energy": "https://www.energyfm.ru",
    "loveradio": "https://www.loveradio.ru",
    "orfey": "https://orfey.ru",
    "atmosfera": "https://myradio24.org",
    "rusradio": "https://rusradio.ru",
    "rodniki": "https://rodniki.fm",
    "relaxfm": "https://relax-fm.ru",
    "remixfm": "https://remixfm.ru",
    "radio7": "https://radio7.ru",
    "marusya": "https://radiopotok.ru/radio/1323",
    "umor_fm": "https://humorfm.ru",
    "shanson": "https://chanson.ru",
    "comedy": "https://comedy-radio.ru",
    "lofi": "https://lofiradio.ru",
}


def artwork_candidates(st: Station) -> list[str]:
    """Основной URL, apple-touch-icon сайта и og:image с главной."""
    seen: set[str] = set()
    out: list[str] = []

    def add(url: str) -> None:
        url = (url or "").strip()
        if url and url not in seen:
            seen.add(url)
            out.append(url)

    origin = STATION_SITES.get(st.id, "")
    host = origin.split("://", 1)[-1] if origin else ""
    art = st.artwork_url or ""
    # Крупный логотип сайта → apple-touch → Google favicon. favicon.ico и Wikimedia часто зависают.
    if art and not art.endswith("favicon.ico") and "wikimedia.org" not in art:
        add(art)
    if origin:
        add(origin + "/apple-touch-icon.png")
    if host:
        add(f"https://www.google.com/s2/favicons?domain={host}&sz=256")
        add(f"https://www.google.com/s2/favicons?domain={host}&sz=128")
    if art:
        add(art)
    return out


def _download_bytes(url: str) -> bytes:
    if not url:
        return b""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.read()
    except (urllib.error.URLError, OSError, ValueError):
        return b""


def normalize(ffmpeg: str, src: str, dest: str, size: str) -> bool:
    w, h = size.split("x", 1)
    # Логотип ~половины высоты кадра (широкие — до 1400 по ширине), белый фон.
    # overlay на color=white вместо pad: pad не учитывает альфу webp/png
    # (прозрачные пиксели чернеют).
    logo_h = max(240, int(h) // 2)
    logo_w = int(w) * 1400 // 1920
    fc = (
        f"[0:v]scale={logo_w}:{logo_h}:force_original_aspect_ratio=decrease"
        f":flags=lanczos[logo];"
        f"color=c=white:s={w}x{h}[bg];"
        f"[bg][logo]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        src,
        "-filter_complex",
        fc,
        "-frames:v",
        "1",
        "-q:v",
        "2",
        "-update",
        "1",
        dest,
    ]
    try:
        subprocess.run(cmd, check=True, timeout=120, **popen_flags())
        return os.path.isfile(dest) and os.path.getsize(dest) > 500
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired):
        return False


def fetch_one(st: Station, out_dir: str, size: str, ffmpeg: str, *, skip_existing: bool) -> str:
    final = os.path.join(out_dir, f"{st.id}.jpg")
    if skip_existing and os.path.isfile(final) and os.path.getsize(final) > 12_000:
        return "skip"
    with tempfile.TemporaryDirectory() as tmp:
        raw = ""
        for url in artwork_candidates(st):
            raw = download(url, tmp)
            if raw:
                break
        if not raw:
            if copy_bundled(st, final):
                return "bundled"
            if placeholder(st, final, size, ffmpeg):
                return "placeholder"
            return "fail"
        if normalize(ffmpeg, raw, final, size):
            bundled = os.path.join(BUNDLED_DIR, f"{st.id}.jpg")
            try:
                os.makedirs(BUNDLED_DIR, exist_ok=True)
                shutil.copy2(final, bundled)
            except OSError:
                pass
            return "ok"
        if copy_bundled(st, final):
            return "bundled"
        if placeholder(st, final, size, ffmpeg):
            return "placeholder"
    return "fail"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", default=os.getenv("DATA_DIR", "data"))
    parser.add_argument("--size", default=os.getenv("STATION_ART_SIZE", DEFAULT_SIZE))
    parser.add_argument("--ffmpeg", default=os.getenv("FFMPEG_BIN", "ffmpeg"))
    parser.add_argument("--ids", default="", help="только эти id через запятую")
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="не трогать станции, у которых уже есть data/art/<id>.jpg",
    )
    parser.add_argument(
        "--placeholder-only",
        action="store_true",
        help="сразу сгенерировать заглушку (быстро, без скачивания)",
    )
    args = parser.parse_args()

    out_dir = os.path.join(args.data_dir, "art")
    os.makedirs(out_dir, exist_ok=True)
    want = {x.strip() for x in args.ids.split(",") if x.strip()}
    stations = [s for s in STATIONS if not want or s.id in want]

    ok = fail = skip = 0
    for st in stations:
        if args.placeholder_only:
            final = os.path.join(out_dir, f"{st.id}.jpg")
            if args.skip_existing and os.path.isfile(final) and os.path.getsize(final) > 500:
                result = "skip"
            elif placeholder(st, final, args.size, args.ffmpeg):
                result = "placeholder"
            else:
                result = "fail"
        else:
            result = fetch_one(st, out_dir, args.size, args.ffmpeg, skip_existing=args.skip_existing)
        mark = {"ok": "[OK]", "bundled": "[≡]", "placeholder": "[~~]", "fail": "[!!]", "skip": "[—]"}[result]
        if result == "fail":
            fail += 1
        elif result == "skip":
            skip += 1
        else:
            ok += 1
        print(f"{mark} {st.id}", flush=True)
    print(f"\nГотово: {ok} новых, пропущено: {skip}, ошибок: {fail} ({out_dir})")
    print("Перезапустите стримы (/source <id> или /play) чтобы обновить картинку.")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())