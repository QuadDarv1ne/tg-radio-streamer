from __future__ import annotations

from bot.presets import PRESET_SOURCES
from bot.stations import STATIONS, catalog_index, display_order


def test_catalog_has_26_stations() -> None:
    assert len(STATIONS) == 26


def test_legacy_paradise_aliases() -> None:
    assert "paradise" in PRESET_SOURCES
    assert "paradise-128" in PRESET_SOURCES
    assert "paradise-flac" in PRESET_SOURCES
    assert PRESET_SOURCES["paradise"][1] == PRESET_SOURCES["rp_aac"][1]


def test_every_station_id_is_preset() -> None:
    for st in STATIONS:
        title, url = PRESET_SOURCES[st.id]
        assert st.title in title
        # Единственное исключение: Радио Мария отдаёт поток только по http
        # (https на dreamsiteradiocp4.com обрывается TLS-рукопожатием).
        assert url.startswith("https://") or st.id == "maria"


def test_display_order_favorites_first() -> None:
    fav = {"rp_rock", "evropa_plus"}
    ordered = display_order(fav)
    assert ordered[0].id == "rp_rock"
    assert ordered[1].id == "evropa_plus"
    assert ordered[2].id not in fav


def test_catalog_index_roundtrip() -> None:
    assert catalog_index("dfm") == 17
    assert STATIONS[catalog_index("dfm")].id == "dfm"