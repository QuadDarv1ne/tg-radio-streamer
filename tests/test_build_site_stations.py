from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from bot.stations import catalog_stations

_ROOT = Path(__file__).resolve().parents[1]


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_site_stations", _ROOT / "scripts" / "build_site_stations.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["build_site_stations"] = module
    spec.loader.exec_module(module)
    return module


def test_build_site_stations_writes_catalog(tmp_path, monkeypatch) -> None:
    module = _load_builder()
    out = tmp_path / "stations.js"
    monkeypatch.setattr(module, "OUT", out)
    module.main()
    text = out.read_text(encoding="utf-8")
    payload = text.split("window.RADIO_STATIONS = ", 1)[1].rsplit(";", 1)[0]
    rows = json.loads(payload)
    stations = catalog_stations()
    assert len(rows) == len(stations)
    assert [r["title"] for r in rows] == [s.title for s in stations]
    assert all("nativeAac" in r for r in rows)
    # URL потоков не должны попадать на публичную страницу
    assert "http" not in text.replace("АВТОГЕНЕРАЦИЯ", "") or "://" not in payload


def test_build_site_stations_keeps_public_file_fresh() -> None:
    """Проверка актуальности коммита: stations.js соответствует каталогу."""
    path = _ROOT / "public" / "stations.js"
    assert path.exists(), "public/stations.js отсутствует — запустите scripts/build_site_stations.py"
    text = path.read_text(encoding="utf-8")
    payload = text.split("window.RADIO_STATIONS = ", 1)[1].rsplit(";", 1)[0]
    rows = json.loads(payload)
    stations = catalog_stations()
    assert len(rows) == len(stations), (
        f"stations.js устарел: {len(rows)} записей против {len(stations)} станций — "
        "запустите scripts/build_site_stations.py"
    )
