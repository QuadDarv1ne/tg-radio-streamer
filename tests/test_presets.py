from __future__ import annotations

from bot.presets import PRESET_SOURCES
from bot.stations import STATIONS, catalog_index, catalog_stations, display_order


def test_catalog_has_42_catalog_stations() -> None:
    # 43 записи всего; shanson (256 kbps) выведен из каталога как дубликат «Радио Шансон».
    assert len(STATIONS) == 43
    assert len(catalog_stations()) == 42


def test_catalog_titles_are_unique() -> None:
    """В каталоге (catalog=True) не должно быть двух станций с одинаковым названием:
    пользователь видит «Радио Шансон» дважды (chanson 128 и shanson 256), и в боте,
    и на сайте; favorites_keyboard давал две неотличимые кнопки."""
    titles = [st.title for st in catalog_stations()]
    assert len(titles) == len(set(titles))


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
