from __future__ import annotations

from pathlib import Path

from streamer.station_art import art_file_path, resolve_video_cover


def test_resolve_video_cover_uses_art_file(tmp_path: Path) -> None:
    art_dir = tmp_path / "art"
    art_dir.mkdir()
    jpg = art_dir / "dfm.jpg"
    jpg.write_bytes(b"\xff\xd8\xff" + b"x" * 100)
    url = "https://dfm.hostingradio.ru:8000/dfm128.mp3"
    mode, image, sid = resolve_video_cover(
        url,
        str(tmp_path),
        cfg_video_mode="black",
        cfg_video_image="",
    )
    assert mode == "image"
    assert image == str(jpg)
    assert sid == "dfm"


def test_art_file_path_missing(tmp_path: Path) -> None:
    assert art_file_path(str(tmp_path), "nope") == ""