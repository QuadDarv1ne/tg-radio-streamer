"""Пресеты радио-источников для /source."""

from __future__ import annotations

from .stations import STATION_BY_ID, build_preset_sources

PRESET_SOURCES: dict[str, tuple[str, str]] = build_preset_sources()

__all__ = ["PRESET_SOURCES", "STATION_BY_ID"]
