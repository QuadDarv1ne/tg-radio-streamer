from __future__ import annotations

import time
from unittest.mock import patch

from bot.station_health import (
    _probe_inconclusive,
    effective_catalog_stations,
    load_health,
    run_station_probe,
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
    assert (
        station_visible_in_catalog(
            "hit_fm",
            {"hit_fm": {"ok": False, "detail": "[SSL: UNEXPECTED_EOF]"}},
        )
        is True
    )


def test_run_station_probe_parallel_and_saves(tmp_path) -> None:
    """Параллельный probe: 6 станций по 0.2 с укладываются заметно меньше 1.2 с последовательных."""
    from bot import station_health as sh

    # 6 фиктивных станций: probe спит 0.2 с, всё «ok»
    fake_stations = {f"st{i}": f"https://x/{i}" for i in range(6)}
    with (
        patch.object(sh, "ids_to_probe", return_value=tuple(fake_stations)),
        patch.dict(
            sh.STATION_BY_ID,
            {k: type("S", (), {"id": k, "title": k, "url": v}) for k, v in fake_stations.items()},
        ),
        patch(
            "bot.source_verify.probe_radio_url",
            side_effect=lambda url, **kw: (time.sleep(0.2), (True, "audio/aac"))[1],
        ),
    ):
        started = time.monotonic()
        rows, failures = run_station_probe(data_dir=str(tmp_path), timeout=5)
        elapsed = time.monotonic() - started
    assert failures == 0
    assert len(rows) == 6
    assert all(r["ok"] for r in rows)
    # последовательно было бы >= 1.2 с; параллельно по 8 — около 0.2-0.4 с
    assert elapsed < 1.0, f"probe затянулся: {elapsed:.2f} с"
    saved = load_health(str(tmp_path))
    assert set(saved) == set(fake_stations)
