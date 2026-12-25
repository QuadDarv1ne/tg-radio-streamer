"""Сборка аргументов командной строки FFmpeg: интернет-радио -> RTMP(S)."""
from __future__ import annotations

VIDEO_MODES = ("black", "image", "none")


def needs_audio_transcode(source_url: str) -> bool:
    """FLV-контейнер официально поддерживает AAC/MP3; FLAC придётся перекодировать.

    Учитывает и «.../flac» (Radio Paradise), и обычные «.../*.flac» ссылки.
    """
    path = source_url.split("?", 1)[0].lower()
    last = path.rsplit("/", 1)[-1]
    return last == "flac" or last.endswith(".flac")


def build_args(
    *,
    source_url: str,
    target_url: str,
    video_mode: str = "black",
    video_image: str = "",
    video_size: str = "640x360",
    video_fps: str = "10",
    video_bitrate: str = "80k",
) -> list[str]:
    """Аргументы ffmpeg для одной цели.

    - звук копируется без перекодирования (-c:a copy) — качество не теряется;
      FLAC-источник автоматически перекодируется в AAC 256k;
    - `-reconnect*` — автопереподключение к радио-источнику при обрывах;
    - чёрное видео 640x360@10fps libx264 ultrafast — Telegram стабильнее
      держит соединение, когда в потоке есть видеодорожка (тот же приём,
      что и в исправленном radio.ps1: https вместо http + видеодорожка).
    """
    args = ["-hide_banner", "-loglevel", "warning", "-re"]
    if source_url.startswith(("http://", "https://")):
        args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
    args += ["-i", source_url]

    if video_mode == "black":
        args += ["-f", "lavfi", "-i", f"color=c=black:s={video_size}:r={video_fps}"]
    elif video_mode == "image" and video_image:
        # Telegram RTMP ожидает demuxer image2; иначе видео часто чёрное при живом звуке.
        args += ["-loop", "1", "-framerate", video_fps, "-f", "image2", "-i", video_image]

    if video_mode in ("black", "image"):
        # 1:v — видеодорожка (color/картинка), 0:a — радио
        try:
            fps_n = max(1, int(float(video_fps)))
        except ValueError:
            fps_n = 10
        gop = max(fps_n * 2, 10)

        vfilters: list[str] = []
        if video_mode == "image":
            w, h = video_size.lower().split("x", 1)
            # JPEG часто yuvj444p (full range). realtime — синхрон с -re на радио, иначе
            # FLV-таймстампы уезжают и клиент Telegram показывает чёрный экран.
            vfilters.append(
                f"realtime,"
                f"format=yuv420p,"
                f"scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},"
                f"setsar=1"
            )
        args += [
            "-map", "1:v",
            "-map", "0:a",
            *([] if not vfilters else ["-vf", ",".join(vfilters)]),
            "-c:v", "libx264",
            "-profile:v", "baseline",
            "-preset", "ultrafast",
            "-tune", "stillimage",
            "-pix_fmt", "yuv420p",
            "-color_range", "2",
            "-g", str(gop),
            "-keyint_min", str(gop),
            "-sc_threshold", "0",
            "-r", str(fps_n),
            "-b:v", video_bitrate,
        ]
    else:
        args += ["-map", "0:a"]

    if needs_audio_transcode(source_url):
        args += ["-c:a", "aac", "-b:a", "256k"]
    else:
        args += ["-c:a", "copy"]

    args += ["-f", "flv", target_url]
    return args
