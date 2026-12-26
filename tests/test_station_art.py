from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from streamer.station_art import art_file_path, probe_image_size, resolve_video_cover


def test_resolve_video_cover_uses_art_file(tmp_path: Path) -> None:
    art_dir = tmp_path / "art"
    art_dir.mkdir()
    jpg = art_dir / "dfm.jpg"
    jpg.write_bytes(b"\xff\xd8\xff" + b"x" * 100)
    url = "https://dfm.hostingradio.ru/dfm128.mp3"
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


def test_probe_image_size_parses_dimensions() -> None:
    fake = SimpleNamespace(returncode=0, stdout="1920,1080\n")
    with patch("streamer.station_art.subprocess.run", return_value=fake):
        assert probe_image_size("ffmpeg", "x.jpg") == (1920, 1080)


def test_probe_image_size_empty_output_is_none() -> None:
    fake = SimpleNamespace(returncode=0, stdout="")
    with patch("streamer.station_art.subprocess.run", return_value=fake):
        assert probe_image_size("ffmpeg", "x.jpg") is None


def test_probe_image_size_non_numeric_output_is_none() -> None:
    fake = SimpleNamespace(returncode=0, stdout="N/A,N/A\n")
    with patch("streamer.station_art.subprocess.run", return_value=fake):
        assert probe_image_size("ffmpeg", "x.jpg") is None