"""Сборка аргументов командной строки FFmpeg: интернет-радио -> RTMP(S)."""

from __future__ import annotations

VIDEO_MODES = ("black", "image", "none")


def needs_audio_transcode(source_url: str) -> bool:
    """Всегда AAC-LC для RTMP/FLV: Telegram не играет MP3 и часто молчит на copy AAC/ADTS."""
    del source_url
    return True


def radiopotok_referer(source_url: str) -> str:
    """Referer агрегатора для потоков, пускающих только hotlink-трафик.

    restream.one (Легенды FM и др.) отдаёт 403 без `Referer: https://radiopotok.ru/`.
    """
    if "restream.one" in source_url:
        return "https://radiopotok.ru/"
    return ""


def _tee_output_specs(target_urls: list[str]) -> str:
    """Спецификация muxer tee: один encode → несколько RTMP."""
    return "|".join(f"[f=flv:onfail=ignore]{url}" for url in target_urls)


def _double_bitrate(value: str) -> str:
    """Удвоить битрейт вида "800k"/"1M"/"800000" для -bufsize (CBR-буфер ~2 сек)."""
    text = value.strip().lower()
    suffix = ""
    if text.endswith(("k", "m")):
        suffix, text = text[-1], text[:-1]
    try:
        number = float(text) * 2
    except ValueError:
        return value
    if suffix:
        return f"{int(number)}{suffix}"
    return str(int(number))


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
    video_encoder: str = "libx264",
) -> list[str]:
    """Аргументы ffmpeg для одной цели.

    - звук всегда в AAC-LC 44.1 kHz stereo (Telegram RTMP);
    - `-reconnect*` — автопереподключение к радио-источнику при обрывах;
    - `-re` только на радио (как в radio.ps1): второй `-re` на картинке даёт паузы и обрывы;
    - yuv420p tv-range: JPEG full-range (yuvj) Telegram часто показывает без звука;
    - видеодорожка 640x360@10fps: libx264 ultrafast (CPU) или h264_amf (GPU, AMD) —
      Telegram стабильнее держит соединение, когда в потоке есть видеодорожка.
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
    args += ["-fflags", "+genpts", "-re"]
    if source_url.startswith(("http://", "https://")):
        args += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"]
        # Браузерный UA: некоторые хостинги (restream.one и др.) отдают 403 без него.
        args += [
            "-user_agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        ]
        # restream.one пускает только с hotlink-Referer агрегатора, откуда поток брали.
        origin = radiopotok_referer(source_url)
        if origin:
            args += ["-headers", f"Referer: {origin}\r\n"]
    args += ["-thread_queue_size", "1024", "-i", source_url]

    if video_mode == "black":
        args += ["-f", "lavfi", "-i", f"color=c=black:s={video_size}:r={video_fps}"]
    elif video_mode == "image" and video_image:
        args += [
            "-thread_queue_size",
            "1024",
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
            if video_image_prescaled:
                # Даже без resize JPEG остаётся yuvj/full-range — Telegram часто молчит.
                vfilters.append("scale=iw:ih:in_range=jpeg:out_range=tv,format=yuv420p,setsar=1")
            else:
                w, h = video_size.lower().split("x", 1)
                vfilters.append(
                    f"scale={w}:{h}:flags=lanczos:in_range=jpeg:out_range=tv:"
                    f"force_original_aspect_ratio=increase,"
                    f"crop={w}:{h},"
                    f"format=yuv420p,"
                    f"setsar=1"
                )
        args += [
            "-map",
            "1:v:0",
            "-map",
            "0:a:0",
            "-map_metadata",
            "-1",
            *([] if not vfilters else ["-vf", ",".join(vfilters)]),
            "-c:v",
            video_encoder,
        ]
        if video_encoder == "h264_amf":
            # Аппаратный AMD-энкодер (iGPU/dGPU): разгружает CPU.
            # profile baseline этой сборкой AMF не поддерживается ("Invalid argument").
            args += [
                "-usage",
                "ultralowlatency",
                "-quality",
                "speed",
                "-rc",
                "cbr",
                "-pix_fmt",
                "yuv420p",
                "-color_range",
                "tv",
                "-g",
                str(gop),
                "-keyint_min",
                str(gop),
                "-sc_threshold",
                "0",
                "-r",
                str(fps_n),
                "-fps_mode",
                "cfr",
                "-b:v",
                video_bitrate,
            ]
        else:
            # Программный libx264: ultrafast + baseline — минимальная нагрузка на CPU.
            # CBR (minrate=maxrate=b:v + nal-hrd=cbr): на статичной картинке ABR не
            # добирает битрейт, и площадки (VK Play Live) видят 400k вместо заданных 800k.
            args += [
                "-profile:v",
                "baseline",
                "-preset",
                "ultrafast",
                "-tune",
                "stillimage",
                "-pix_fmt",
                "yuv420p",
                "-color_range",
                "tv",
                "-g",
                str(gop),
                "-keyint_min",
                str(gop),
                "-sc_threshold",
                "0",
                "-r",
                str(fps_n),
                "-fps_mode",
                "cfr",
                "-b:v",
                video_bitrate,
                "-minrate",
                video_bitrate,
                "-maxrate",
                video_bitrate,
                "-bufsize",
                _double_bitrate(video_bitrate),
                "-x264-params",
                "nal-hrd=cbr",
            ]
    else:
        args += ["-map", "0:a:0", "-map_metadata", "-1"]

    if needs_audio_transcode(source_url):
        args += [
            "-af",
            "aresample=async=1:min_hard_comp=0.100000:first_pts=0",
            "-c:a",
            "aac",
            "-b:a",
            audio_aac_bitrate,
            "-ac",
            "2",
            "-ar",
            "44100",
        ]
    else:
        args += ["-c:a", "copy"]

    args += [
        "-max_interleave_delta",
        "0",
        "-flvflags",
        "no_duration_filesize",
        "-max_muxing_queue_size",
        "1024",
    ]

    if tee_urls:
        args += ["-f", "tee", _tee_output_specs(tee_urls)]
    else:
        args += ["-rtmp_live", "live", "-f", "flv", target_url]
    return args
