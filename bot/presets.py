"""Пресеты радио-источников для /source."""

from __future__ import annotations

PRESET_SOURCES: dict[str, tuple[str, str]] = {
    "paradise": ("Radio Paradise, AAC 320 kbps", "https://stream.radioparadise.com/aac-320"),
    "paradise-128": ("Radio Paradise, AAC 128 kbps", "https://stream.radioparadise.com/aac-128"),
    "paradise-flac": ("Radio Paradise, FLAC (перекодируется в AAC 256k)", "https://stream.radioparadise.com/flac"),
}