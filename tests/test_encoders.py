"""Автоопределение и параметры H.264-энкодеров (CPU libx264 / GPU nvenc·qsv·amf)."""

from __future__ import annotations

from streamer.ffmpeg import (
    VIDEO_ENCODER_PREFERENCE,
    build_args,
    parse_encoders,
    resolve_video_encoder,
)

ENCODERS_SAMPLE = """
Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V....D h264_nvenc           NVIDIA NVENC H.264 encoder (codec h264)
 V....D h264_qsv             H.264 video encoder (Intel Quick Sync Video) (codec h264)
 V....D h264_amf             AMD AMF H.264 Encoder (codec h264)
 A..... aac                  AAC (Advanced Audio Coding)
"""


def test_parse_encoders_extracts_names_only() -> None:
    names = parse_encoders(ENCODERS_SAMPLE)
    assert "libx264" in names
    assert "h264_nvenc" in names
    assert "h264_qsv" in names
    assert "h264_amf" in names
    assert "aac" in names
    assert "=" not in names  # служебная строка "V..... = Video" не энкодер


def test_resolve_video_encoder_explicit_passthrough() -> None:
    assert resolve_video_encoder("h264_amf", ["h264_nvenc"]) == "h264_amf"
    assert resolve_video_encoder("libx264", []) == "libx264"


def test_resolve_video_encoder_auto_prefers_nvenc() -> None:
    assert resolve_video_encoder("auto", ["libx264", "h264_qsv", "h264_nvenc"]) == "h264_nvenc"


def test_resolve_video_encoder_auto_qsv_without_nvenc() -> None:
    assert resolve_video_encoder("auto", ["libx264", "h264_qsv"]) == "h264_qsv"


def test_resolve_video_encoder_auto_fallbacks() -> None:
    assert resolve_video_encoder("auto", []) == "libx264"
    assert resolve_video_encoder("AUTO", ["libx264"]) == "libx264"


def test_build_args_nvenc_has_no_x264_params() -> None:
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
        video_encoder="h264_nvenc",
        video_bitrate="800k",
    )
    assert args[args.index("-c:v") + 1] == "h264_nvenc"
    assert "-x264-params" not in args
    assert "-profile:v" not in args
    assert args[args.index("-rc") + 1] == "cbr"
    assert args[args.index("-b:v") + 1] == "800k"
    assert args[args.index("-maxrate") + 1] == "800k"
    assert args[args.index("-bufsize") + 1] == "1600k"


def test_build_args_qsv_uses_nv12() -> None:
    args = build_args(
        source_url="https://stream.radioparadise.com/aac-320",
        target_url="rtmps://x/y:KEY",
        video_encoder="h264_qsv",
        video_bitrate="800k",
    )
    assert args[args.index("-c:v") + 1] == "h264_qsv"
    assert "-x264-params" not in args
    assert args[args.index("-pix_fmt") + 1] == "nv12"
    assert args[args.index("-b:v") + 1] == "800k"


def test_video_encoder_preference_order() -> None:
    assert VIDEO_ENCODER_PREFERENCE[-1] == "libx264"
    assert VIDEO_ENCODER_PREFERENCE.index("h264_nvenc") < VIDEO_ENCODER_PREFERENCE.index("h264_amf")
