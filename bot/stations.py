"""Каталог интернет-станций для /source и scripts/station_tui.py.

Порядок списка STATIONS — номера 1…N в TUI (N/P листают по каталогу, не по избранному).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Any

# slots доступен с Python 3.10; на Netlify-функциях legacy-рантайм python3.8.
_STATION_DATACLASS: dict[str, Any] = {"frozen": True}
if sys.version_info >= (3, 10):  # noqa: UP036
    _STATION_DATACLASS["slots"] = True


@dataclass(**_STATION_DATACLASS)
class Station:
    id: str
    title: str
    genre: str
    url: str
    artwork_url: str = ""
    # Показывать в боте и рекомендовать для 24/7 (проверенный CDN, стабильный HTTPS).
    catalog: bool = True
    # AAC в потоке — без перекодирования MP3→AAC на воркере (лучше для Telegram).
    native_aac: bool = False


# Источники логотипов/обложек (scripts/fetch_station_art.py → data/art/<id>.jpg).
RP_ART = "https://radioparadise.com/apple-touch-icon.png"

# Потоки проверены на https где возможно (Windows/ffmpeg чаще стабилен с TLS).
# Каталог: сверху HQ AAC (Radio Paradise, SomaFM), затем проверенные MP3-станции РФ.
STATIONS: tuple[Station, ...] = (
    Station(
        "rp_main",
        "Radio Paradise · Main Mix",
        "микс · HQ AAC",
        "https://stream.radioparadise.com/aac-320",
        RP_ART,
        native_aac=True,
    ),
    Station(
        "rp_aac",
        "Radio Paradise · AAC 320",
        "высокое качество",
        "https://stream.radioparadise.com/aac-320",
        RP_ART,
        native_aac=True,
    ),
    Station(
        "rp_mellow",
        "Radio Paradise · Mellow Mix",
        "спокойная · AAC",
        "https://stream.radioparadise.com/mellow-128",
        RP_ART,
        native_aac=True,
    ),
    Station(
        "rp_rock",
        "Radio Paradise · Rock Mix",
        "рок · AAC",
        "https://stream.radioparadise.com/rock-128",
        RP_ART,
        native_aac=True,
    ),
    Station(
        "rp_global",
        "Radio Paradise · Global Mix",
        "мир · AAC",
        "https://stream.radioparadise.com/global-128",
        RP_ART,
        native_aac=True,
    ),
    Station(
        "soma_groovesalad",
        "SomaFM · Groove Salad",
        "чилл / эмбиент",
        "https://ice1.somafm.com/groovesalad-128-mp3",
        "https://somafm.com/logos/512/groovesalad512.png",
    ),
    Station(
        "soma_indiepop",
        "SomaFM · Indie Pop",
        "инди",
        "https://ice1.somafm.com/indiepop-128-mp3",
        "https://somafm.com/logos/512/indiepop512.png",
    ),
    Station(
        "soma_dronezone",
        "SomaFM · Drone Zone",
        "чилл / эмбиент",
        "https://ice1.somafm.com/dronezone-128-mp3",
        "https://somafm.com/logos/512/dronezone512.png",
    ),
    Station(
        "evropa_plus",
        "Европа Плюс",
        "русская эстрада",
        "https://europaplus.hostingradio.ru:8014/europaplus320.mp3",
        "https://europaplus.ru/apple-touch-icon.png",
    ),
    Station(
        "avtoradio",
        "Авторадио",
        "русская эстрада",
        "https://hls-01-gpm.hostingradio.ru/avtoradio495/playlist.m3u8",
        "https://commons.wikimedia.org/wiki/Special:FilePath/%C2%AB%D0%90%D0%B2%D1%82%D0%BE%D1%80%D0%B0%D0%B4%D0%B8%D0%BE%C2%BB.jpg",
        native_aac=True,
    ),
    Station(
        "romantika",
        "Радио Романтика",
        "романтика",
        # HLS-поток ГПМ Радио (romantika.ru отдаёт 503, старый radio-holding.ru:9000 — 404).
        "https://hls-01-gpm.hostingradio.ru/romantika495/playlist.m3u8",
        "https://romantika.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "vera",
        "Радио Вера",
        "христианское",
        # Новый хост ГПМ (radiovera.ru:8000 не отвечает).
        "https://radiovera.hostingradio.ru:8007/radiovera_128",
        "https://radiovera.ru/favicon.ico",
    ),
    Station(
        "maria",
        "Радио Мария",
        "христианское",
        # radiovera.ru:8000 больше не раздаёт Радио Марию (404/таймаут).
        "http://dreamsiteradiocp4.com:8002/",
        "https://radio-marija.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "dorognoe",
        "Дорожное радио",
        "русская эстрада",
        "https://dorognoe.hostingradio.ru:8000/dorognoe",
        "https://dorognoe.ru/favicon.ico",
    ),
    Station(
        "chanson",
        "Радио Шансон",
        "шансон",
        "https://chanson.hostingradio.ru:8041/chanson128.mp3",
        "https://chanson.ru/favicon.ico",
    ),
    Station(
        "hit_fm",
        "Хит FM",
        "русская эстрада",
        # ГПМ перенёс потоки на 443 без порта (старый :8030 — TLS-обрыв).
        "https://hitfm.hostingradio.ru/hitfm128.mp3",
        "https://www.hitfm.ru/favicon.ico",
    ),
    Station(
        "maximum",
        "Радио MAXIMUM",
        "рок",
        "https://maximum.hostingradio.ru/maximum128.mp3",
        "https://maximum.ru/favicon.ico",
    ),
    Station(
        "dfm",
        "DFM",
        "танцевальная",
        "https://dfm.hostingradio.ru/dfm128.mp3",
        "https://dfm.ru/favicon.ico",
    ),
    Station(
        "jazz_fm",
        "Радио Jazz",
        "джаз",
        # Радио Jazz вещает с сервера Нашего Радио (jazzfm.hostingradio.ru — TLS-обрыв).
        "https://nashe1.hostingradio.ru/jazz-256",
        "https://jazzfm.ru/favicon.ico",
    ),
    Station(
        "retro_fm",
        "Ретро FM",
        "ретро",
        "https://retro.hostingradio.ru:8014/retro320.mp3",
        "https://retrofm.ru/apple-touch-icon.png",
    ),
    Station(
        "montecarlo",
        "Монте-Карло",
        "джаз",
        "https://montecarlo.hostingradio.ru/montecarlo128.mp3",
        "https://montecarlo.ru/favicon.ico",
    ),
    Station(
        "nashe",
        "Наше Радио",
        "рок",
        "https://nashe1.hostingradio.ru/nashe-128.mp3",
        "https://www.nashe.ru/favicon.ico",
    ),
    Station(
        "record",
        "Radio Record",
        "танцевальная",
        "https://radiorecord.hostingradio.ru/rr_main96.aacp",
        "https://www.radiorecord.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "novogodnee_radio",
        "Новогоднее Радио",
        "новогодний · основной",
        # Основной новогодний эфир (radio-online.ru/41666, s3.radiostreams.ru).
        "https://s3.radiostreams.ru/novogodneeradio",
        "https://radio-online.ru/uploads/posts/radio/1/novogodnie-xityi-101ru.webp",
    ),
    Station(
        "newyear_hits",
        "Новогодние Хиты",
        "новогодний",
        # Второе новогоднее (radio-online.ru/7501; AAC 64, ГПМ-прокси).
        "https://srv01.gpmradio.ru/stream/pro/aac/64/159",
        "https://radio-online.ru/uploads/posts/radio/1/novogodnie-xityi-101ru.webp",
        native_aac=True,
    ),
    Station(
        "record_ruszima",
        "Record · Русская Зима",
        "новогодний · третий",
        # HLS 112 kbps (спецпроект Record к НГ; mp3/aacp-аналог ruszima96 тоже жив).
        "https://hls-01-radiorecord.hostingradio.ru/record-ruszima/112/playlist.m3u8",
        "https://www.radiorecord.ru/favicon.ico",
    ),
    Station(
        "montecarlo_newyear",
        "Монте-Карло · Новогоднее",
        "новогодний спецпроект",
        # Сезонный поток ГПМ (montecarlo.ru/online/newyear/stream → HLS).
        "https://hls-01-montecarlo.hostingradio.ru/newyear/playlist.m3u8",
        "https://montecarlo.ru/favicon.ico",
    ),
    Station(
        "christmas_lite",
        "The Christmas Lite",
        "новогодний · лёгкий",
        # Хит FM НГ-подканал (hls-01-hitfm/hitnewyear).
        "https://hls-01-hitfm.hostingradio.ru/hitnewyear/playlist.m3u8",
        "https://www.hitfm.ru/favicon.ico",
    ),
    Station(
        "energy",
        "Радио ENERGY (NRJ)",
        "танцевальная",
        # Основной поток с сайта energyfm.ru (energy.hostingradio.ru:8040 — TLS-обрыв).
        "https://hls-01-gpm.hostingradio.ru/energyfm495/playlist.m3u8",
        "https://energyfm.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "loveradio",
        "Love Radio",
        "романтика",
        # Love Radio ушёл на n340.com (loveradio.hostingradio.ru:8000 — TLS-обрыв).
        "https://stream2.n340.com/12_love_128",
        "https://loveradio.ru/favicon.ico",
    ),
    Station(
        "orfey",
        "Радио «Орфей»",
        "классика",
        # Орфей 99.2 FM Москва (orfey.hostingradio.ru:8000 — TLS-обрыв).
        "https://orfeyfm.hostingradio.ru:8034/orfeyfm128.mp3",
        "https://orfey.ru/favicon.ico",
    ),
    Station(
        "atmosfera",
        "Атмосфера",
        "лаунж / чилл",
        "https://myradio24.org/atmo",
        "",
    ),
    Station(
        "rusradio",
        "Русское Радио",
        "русская эстрада",
        "https://rusradio.hostingradio.ru/rusradio128.mp3",
        "https://rusradio.ru/favicon.ico",
    ),
    Station(
        "rodniki",
        "Радио Родники",
        "русская эстрада",
        "https://rodniki.hostingradio.ru/rodniki128.mp3",
        "https://rodniki.fm/favicon.ico",
    ),
    Station(
        "relaxfm",
        "Relax FM",
        "лаунж / чилл",
        # HLS ГПМ Радио (relax-fm.ru отдаёт тот же поток через плеер).
        "https://hls-01-gpm.hostingradio.ru/relaxfm495/playlist.m3u8",
        "https://relax-fm.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "remixfm",
        "Remix FM",
        "танцевальная",
        "https://rmx.amgradio.ru/remixfm.aacp",
        "https://remixfm.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "radio7",
        "Радио 7 на семи холмах",
        "русская эстрада",
        "https://hls-01-regions.emgsound.ru/13_msk/playlist.m3u8",
        "https://radio7.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "marusya",
        "Маруся FM",
        "русская эстрада",
        "https://radio-holding.ru:9433/marusya_default",
        "",
    ),
    Station(
        "umor_fm",
        "Юмор FM",
        "юмор / эстрада",
        # HLS ГПМ Радио (humorfm.ru).
        "https://hls-01-gpm.hostingradio.ru/humorfm495/playlist.m3u8",
        "https://humorfm.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "shanson",
        "Радио Шансон 256",
        "шансон",
        # Поток №3 (256 kbps) со страницы radiopotok.ru/radioshanson.
        # Не в каталоге: дублирует «Радио Шансон» (chanson, 128 kbps) —
        # два одинаковых названия сбивают и бота, и сайт. Доступен по id (/source shanson).
        "https://chanson.hostingradio.ru:8041/chanson256.mp3",
        "https://chanson.ru/favicon.ico",
        catalog=False,
    ),
    Station(
        "comedy",
        "Comedy Radio",
        "юмор / эстрада",
        # HLS ГПМ Радио (comedy-radio.ru).
        "https://hls-01-gpm.hostingradio.ru/comedyradio495/playlist.m3u8",
        "https://comedy-radio.ru/favicon.ico",
        native_aac=True,
    ),
    Station(
        "lofi",
        "LoFi Радио",
        "лоу-фай / чилл",
        # 320 kbps (есть и 128: lofi_mp3_128).
        "https://live.lofiradio.ru/lofi_mp3_320",
        "https://lofiradio.ru/favicon.ico",
    ),
    Station(
        "legendy",
        "Легенды FM",
        "классический рок",
        # radiopotok.ru/radio/1756 (restream.one без браузерного UA отдаёт 403 —
        # ffmpeg ходит с браузерным User-Agent, см. streamer/ffmpeg.py).
        "https://5.restream.one/1756_1",
        "",
    ),
)

_EXTRA_LEGACY: dict[str, Station] = {
    "paradise-128": Station(
        "paradise-128",
        "Radio Paradise, AAC 128 kbps",
        "высокое качество",
        "https://stream.radioparadise.com/aac-128",
        RP_ART,
    ),
    "paradise-flac": Station(
        "paradise-flac",
        "Radio Paradise, FLAC (перекодируется в AAC 256k)",
        "высокое качество",
        "https://stream.radioparadise.com/flac",
        RP_ART,
    ),
}

STATION_BY_ID: dict[str, Station] = {s.id: s for s in STATIONS}
STATION_BY_ID.update(_EXTRA_LEGACY)


def catalog_stations() -> tuple[Station, ...]:
    """Станции для бота: catalog=True, без учёта smoke-test (см. effective_catalog_stations)."""
    return tuple(s for s in STATIONS if s.catalog)


def effective_catalog_stations(*, data_dir: str | None = None) -> tuple[Station, ...]:
    from .station_health import effective_catalog_stations as _effective

    return _effective(data_dir=data_dir or os.getenv("DATA_DIR", "data"))


def default_station() -> Station:
    return STATION_BY_ID["rp_main"]


def station_for_source(url: str) -> Station | None:
    """Найти станцию по URL потока (для обложки на стриме)."""
    key = (url or "").strip()
    if not key:
        return None
    for st in STATIONS:
        if st.url == key:
            return st
    for st in _EXTRA_LEGACY.values():
        if st.url == key:
            return st
    return None


def station_label(st: Station) -> str:
    return f"{st.title} — {st.genre}"


def preset_entry(st: Station) -> tuple[str, str]:
    return station_label(st), st.url


def build_preset_sources() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {s.id: preset_entry(s) for s in STATIONS}
    out["paradise"] = preset_entry(STATION_BY_ID["rp_aac"])
    out["paradise-128"] = preset_entry(_EXTRA_LEGACY["paradise-128"])
    out["paradise-flac"] = preset_entry(_EXTRA_LEGACY["paradise-flac"])
    return out


def catalog_index(station_id: str) -> int:
    for i, s in enumerate(STATIONS):
        if s.id == station_id:
            return i
    raise KeyError(station_id)


def display_order(favorite_ids: set[str]) -> list[Station]:
    """Избранные вверху (в порядке каталога), остальные ниже."""
    fav = [s for s in STATIONS if s.id in favorite_ids]
    rest = [s for s in STATIONS if s.id not in favorite_ids]
    return fav + rest
