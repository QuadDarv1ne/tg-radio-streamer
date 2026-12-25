"""Сборка аргументов командной строки FFmpeg: интернет-радио -> RTMP(S)."""
from __future__ import annotations

VIDEO_MODES = ("black", "image", "none")


def needs_audio_transcode(source_url: str) -> bool:
    """Перекодирование в AAC-LC для RTMP/FLV (Telegram).

    HTTP-радио отдаёт MP3, FLAC или ADTS-AAC — при ``-c:a copy`` в FLV звук в Telegram
    часто пропадает (MP3 не поддерживается; AAC из ICY нужен remux через encoder).
    Локальные файлы (не http/https) можно копировать.
    """
    return source_url.startswith(("http://", "https://"))


def _tee_output_specs(target_urls: list[str]) -> str:
    """Спецификация muxer tee: один encode → несколько RTMP."""
    return "|".join(f"[f=flv:onfail=ignore]{url}" for url in target_urls)


def build_args(
    *,
    source_url: str,
    target_url: str = "",
    tee_urls: list[str] | None = None,
    video_mode: str = "black",
    video_image: str = "",
    video_image_prescaled: bool = False,
    video_size: str = "640x360",
    video_fps: str = "10",
    video_bitrate: str = "80k",
    audio_aac_bitrate: str = "128k",
    ffmpeg_threads: int = 0,
) -> list[str]:
    """Аргументы ffmpeg для одной цели.

    - звук копируется без перекодирования (-c:a copy) — качество не теряется;
      FLAC-источник автоматически перекодируется в AAC 256k;
    - `-reconnect*` — автопереподключение к радио-источнику при обрывах;
    - чёрное видео 640x360@10fps libx264 ultrafast — Telegram стабильнее
      держит соединение, когда в потоке есть видеодорожка (тот же приём,
      что и в исправленном radio.ps1: https вместо http + видеодорожка).
    """
    if tee_urls:
        if target_url:
            raise ValueError("Укажите либо target_url, либо tee_urls")
        if len(tee_urls) < 2:
            raise ValueError("tee_urls нужен минимум из двух адресов")
    elif not target_url:
        raise ValueError("Нужен target_url или tee_urls")

    args = ["-hide_banner", "-loglevel", "warning"]
    if ffmpeg_threads > 0:
        args += ["-threads", str(ffmpeg_threads)]
    args += ["-re"]
    if source_url.startswith(("http://", "https://")):
        args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
    # Очередь между -re (радио) и быстрым image2/lavfi — иначе muxer и RTMP глохнут без звука.
    args += ["-thread_queue_size", "1024", "-i", source_url]

    if video_mode == "black":
        args += ["-f", "lavfi", "-i", f"color=c=black:s={video_size}:r={video_fps}"]
    elif video_mode == "image" and video_image:
        # Telegram RTMP ожидает demuxer image2; иначе видео часто чёрное при живом звуке.
        args += [
            "-thread_queue_size",
            "512",
            "-loop",
            "1",
            "-framerate",
            video_fps,
            "-f",
            "image2",
            "-i",
            video_image,
        ]

    if video_mode in ("black", "image"):
        # 1:v — видеодорожка (color/картинка), 0:a — радио
        try:
            fps_n = max(1, int(float(video_fps)))
        except ValueError:
            fps_n = 10
        gop = max(fps_n * 2, 10)

        vfilters: list[str] = []
        if video_mode == "image":
            # JPEG часто yuvj444p (full). Без vf realtime: он + -re на радио ломают звук в Telegram.
            if video_image_prescaled:
                vfilters.append("format=yuv420p,setsar=1")
            else:
                w, h = video_size.lower().split("x", 1)
                vfilters.append(
                    f"format=yuv420p,"
                    f"scale={w}:{h}:flags=fast_bilinear:in_range=full:out_range=tv:"
                    f"force_original_aspect_ratio=increase,"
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
        # MP3/FLAC: явный AAC + подравнивание pts — иначе Telegram часто без звука.
        args += [
            "-af", "aresample=async=1:first_pts=0",
            "-c:a", "aac",
            "-b:a", audio_aac_bitrate,
            "-ac", "2",
            "-ar", "44100",
        ]
    else:
        args += ["-c:a", "copy"]

    args += ["-flvflags", "no_duration_filesize", "-max_muxing_queue_size", "1024"]

    if tee_urls:
        args += ["-f", "tee", _tee_output_specs(tee_urls)]
    else:
        args += ["-f", "flv", target_url]
    return args
