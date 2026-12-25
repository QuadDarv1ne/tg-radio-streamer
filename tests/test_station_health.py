from __future__ import annotations

from bot.station_health import (
    _probe_inconclusive,
    effective_catalog_stations,
    load_health,
    save_health,
    station_visible_in_catalog,
)


def test_probe_inconclusive_ssl() -> None:
    assert _probe_inconclusive("[SSL: UNEXPECTED_EOF_WHILE_READING]")
    assert not _probe_inconclusive("HTTP 404")


def test_station_hidden_when_health_failed(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    save_health(
        {
            "dfm": {"ok": False, "detail": "timeout", "checked_at": "2026-01-01T00:00:00+00:00"},
            "rp_main": {"ok": True, "detail": "audio/aac", "checked_at": "2026-01-01T00:00:00+00:00"},
        },
        str(tmp_path),
    )
    ids = {s.id for s in effective_catalog_stations(data_dir=str(tmp_path))}
    assert "rp_main" in ids
    assert "dfm" not in ids
    assert station_visible_in_catalog("dfm", load_health(str(tmp_path))) is False
    assert station_visible_in_catalog(
        "hit_fm",
        {"hit_fm": {"ok": False, "detail": "[SSL: UNEXPECTED_EOF]"}},
    ) is True