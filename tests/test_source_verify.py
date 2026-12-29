from __future__ import annotations

from bot import source_verify
from bot.stations import catalog_stations, default_station


def test_catalog_includes_restored_stations() -> None:
    ids = {s.id for s in catalog_stations()}
    assert "rp_main" in ids
    assert "avtoradio" in ids
    assert "record" in ids
    assert "retro_fm" in ids


def test_default_station_is_hq_aac() -> None:
    st = default_station()
    assert st.native_aac and st.id == "rp_main"


def test_probe_radioparadise(monkeypatch) -> None:
    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def getheader(self, name: str, default=None):
            if name == "Content-Type":
                return "audio/aac"
            return default

        headers = {"Content-Type": "audio/aac"}

    monkeypatch.setattr(source_verify.urllib.request, "urlopen", lambda *a, **k: Resp())
    ok, detail = source_verify.probe_radio_url("https://stream.radioparadise.com/aac-320")
    assert ok and "audio" in detail
