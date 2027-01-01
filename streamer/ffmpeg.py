"""Сборка аргументов командной строки FFmpeg: интернет-радио -> RTMP(S)."""

from __future__ import annotations

import re
import subprocess

from .proc_util import popen_flags

VIDEO_MODES = ("black", "image", "none")

# Порядок предпочтения H.264-энкодеров при VIDEO_ENCODER=auto:
# NVENC (NVIDIA) → QSV (Intel) → AMF (AMD) → libx264 (CPU, доступен всегда).
VIDEO_ENCODER_PREFERENCE = ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")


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
    """Спецификация muxer tee: один encode → несколько RTMP.

    Без onfail=ignore: падение любого slave завершает весь tee —
    watchdog увидит exit и перезапустит группу целиком. С ignore
    отвалившийся slave оставался мёртвым молча (реальный случай:
    «Slave muxer #1 failed ... continuing» при живом процессе).
    """
    return "|".join(f"[f=flv]{url}" for url in target_urls)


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


def parse_encoders(encoders_output: str) -> list[str]:
    """Имена энкодеров из вывода `ffmpeg -encoders`.

    Строка таблицы: ' V....D h264_nvenc  NVIDIA NVENC H.264 encoder'.
    """
    found: list[str] = []
    for line in encoders_output.splitlines():
        # 6-й столбец — флаги (V/A/S + возможности), затем имя энкодера (\w+),
        # поэтому служебные строки вида "V..... = Video" не попадают в список
        match = re.match(r"\s*[A-Z.]{6}\s+(\w+)", line)
        if match:
            found.append(match.group(1))
    return found


def detect_encoders(ffmpeg_bin: str = "ffmpeg", *, timeout: float = 10.0) -> list[str]:
    """Список энкодеров этой сборки ffmpeg; [] — определить не удалось."""
    try:
        out = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **popen_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_encoders(out.stdout or "")


def probe_encoder_works(ffmpeg_bin: str, encoder: str, *, timeout: float = 8.0) -> bool:
    """Реально ли работает энкодер: короткий encode кадра в null-muxer.

    Сборка ffmpeg может содержать h264_nvenc/h264_qsv в списке -encoders,
    но без видеокарты (или без драйвера) он падает уже при запуске —
    для VIDEO_ENCODER=auto нужна проверка делом, а не только по списку.
    """
    args = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=64x64:r=10:d=0.2",
        "-frames:v",
        "1",
        "-c:v",
        encoder,
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    try:
        out = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **popen_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0


def resolve_video_encoder(requested: str, available: list[str], *, probe=None) -> str:
    """VIDEO_ENCODER=auto → первый доступный энкодер по предпочтению.

    Явно заданный энкодер возвращается как есть: не подменяем выбор
    пользователя молча (ffmpeg сам сообщит, если энкодер недоступен).

    probe — проверка «энкодер реально работает» (см. probe_encoder_works);
    если задана, кандидаты перебираются с реальным прогоном: сборка ffmpeg
    может значить nvenc/qsv в -encoders без видеокарты на машине.
    """
    value = (requested or "").strip()
    if value.lower() != "auto":
        return value or "libx264"
    for encoder in VIDEO_ENCODER_PREFERENCE:
        if encoder not in available:
            continue
        if probe is not None and not probe(encoder):
            continue
        return encoder
    return "libx264"


def _video_encoder_args(encoder: str, *, gop: int, fps: int, bitrate: str) -> list[str]:
    """Ключи кодирования под конкретный H.264-энкодер.

    libx264 — программный (baseline + superfast + жёсткий CBR);
    h264_amf / h264_nvenc / h264_qsv — аппаратные GPU-энкодеры: у каждого
    свои ключи rate-control и набор поддерживаемых опций (x264-параметры
    и -keyint_min им не подходят).
    """
    if encoder == "h264_amf":
        # AMD AMF: profile baseline этой сборкой не поддерживается ("Invalid argument").
        return [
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
            str(fps),
            "-fps_mode",
            "cfr",
            "-b:v",
            bitrate,
        ]
    if encoder == "h264_nvenc":
        # NVIDIA NVENC: p1 — самый быстрый пресет, ll — низкая задержка,
        # cbr держит битрейт на статичной картинке (аналог nal-hrd=cbr у x264).
        return [
            "-preset",
            "p1",
            "-tune",
            "ll",
            "-rc",
            "cbr",
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-g",
            str(gop),
            "-r",
            str(fps),
            "-fps_mode",
            "cfr",
            "-b:v",
            bitrate,
            "-maxrate",
            bitrate,
            "-bufsize",
            _double_bitrate(bitrate),
        ]
    if encoder == "h264_qsv":
        # Intel Quick Sync: nv12 — нативный формат, CBR через b:v/maxrate.
        return [
            "-preset",
            "veryfast",
            "-pix_fmt",
            "nv12",
            "-g",
            str(gop),
            "-r",
            str(fps),
            "-fps_mode",
            "cfr",
            "-b:v",
            bitrate,
            "-maxrate",
            bitrate,
            "-bufsize",
            _double_bitrate(bitrate),
        ]
    # libx264 и прочие программные: baseline + superfast, CBR
    # (minrate=maxrate=b:v + nal-hrd=cbr): на статике ABR не добирает битрейт,
    # и VK Play Live видит 400k вместо заданных 800k. superfast вместо ultrafast:
    # на статичной картинке с tune stillimage кодирование лёгкое, а качество/битрейт лучше.
    return [
        "-profile:v",
        "baseline",
        "-preset",
        "superfast",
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
        str(fps),
        "-fps_mode",
        "cfr",
        "-b:v",
        bitrate,
        "-minrate",
        bitrate,
        "-maxrate",
        bitrate,
        "-bufsize",
        _double_bitrate(bitrate),
        "-x264-params",
        "nal-hrd=cbr",
    ]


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
    audio_loudnorm: bool = False,
    ffmpeg_threads: int = 0,
    video_encoder: str = "libx264",
) -> list[str]:
    """Аргументы ffmpeg для одной цели.

    - звук всегда в AAC-LC 44.1 kHz stereo (Telegram RTMP);
    - audio_loudnorm — нормализация громкости EBU R128 (единая громкость станций);
    - `-reconnect*` — автопереподключение к радио-источнику при обрывах;
    - `-re` только на радио (как в radio.ps1): второй `-re` на картинке даёт паузы и обрывы;
    - yuv420p tv-range: JPEG full-range (yuvj) Telegram часто показывает без звука;
    - видеодорожка 640x360@10fps: libx264 superfast (CPU) или h264_amf (GPU, AMD) —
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
    if source_url.startswith("fileloop:"):
        # плейлист, заранее склеенный в один mp3 (playlists.build_merged_audio).
        # Один файл крутится без concat-деmuxer'а: на ffmpeg 6.1.1 связка
        # -stream_loop + concat падает на границе цикла ("Error during
        # demuxing: Operation not permitted") и стрим продолжает идти БЕЗ
        # звука. -re — темп реального времени (защита от OOM при затыке
        # выхода); reconnect не нужен — источник локальный.
        args += ["-re", "-stream_loop", "-1", "-i", source_url[len("fileloop:") :]]
    elif source_url.startswith("filelist:"):
        # плейлист: concat-файл с абсолютными путями mp3 (резервный путь,
        # когда предсклейка не удалась).
        # -stream_loop -1 — бесконечный цикл; -re — чтение в реальном времени:
        # без него ffmpeg читает локальные файлы со скоростью диска, и при
        # затыке выхода (таймаут RTMP) буферы раздуваются до OOM (наблюдалось:
        # 1.5 ГБ и убийство ядром). reconnect-флаги не нужны — источник локальный.
        args += ["-re", "-stream_loop", "-1", "-f", "concat", "-safe", "0", "-i", source_url[len("filelist:") :]]
    else:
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
        # Ключи кодирования зависят от энкодера (CPU libx264 / GPU amf·nvenc·qsv):
        # у аппаратных нет x264-параметров и свой rate-control.
        args += _video_encoder_args(video_encoder, gop=gop, fps=fps_n, bitrate=video_bitrate)
    else:
        args += ["-map", "0:a:0", "-map_metadata", "-1"]

    if needs_audio_transcode(source_url):
        af = "aresample=async=1:min_hard_comp=0.100000:first_pts=0"
        if audio_loudnorm:
            # EBU R128: I=-16 LUFS (стандарт стриминга), TP=-1.5 dBTP от клиппинга.
            # Линейный режим (linear=true) не меняет динамику, только усиление.
            af += ",loudnorm=I=-16:TP=-1.5:LRA=11:linear=true"
        args += [
            "-af",
            af,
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
