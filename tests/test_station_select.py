from __future__ import annotations

from bot.station_select import format_set_source_reply, station_id_for_source_arg
from bot.stations import STATION_BY_ID


def test_station_id_for_legacy_paradise_alias() -> None:
    url = STATION_BY_ID["rp_aac"].url
    assert station_id_for_source_arg("paradise", url) == "rp_aac"


def test_station_id_for_legacy_flac_preset() -> None:
    from bot.presets import PRESET_SOURCES

    title, url = PRESET_SOURCES["paradise-flac"]
    assert station_id_for_source_arg("paradise-flac", url) == "paradise-flac"
    assert title


def test_format_set_source_reply_escapes_raw_url() -> None:
    url = "https://x/stream?a=1&b=<2>"
    text = format_set_source_reply(url, url, {"source": url, "video_mode": "black", "worker_uptime": 0, "targets": []})
    assert "a=1&amp;b=&lt;2&gt;" in text
    assert "a=1&b=<2>" not in text


def test_format_set_source_reply_named_station() -> None:
    st = STATION_BY_ID["dfm"]
    status = {
        "source": st.url,
        "video_mode": "image",
        "cover_station": "dfm",
        "worker_uptime": 0,
        "targets": [],
    }
    text = format_set_source_reply("dfm", st.url, status)
    assert "DFM" in text and "dfm" in text
