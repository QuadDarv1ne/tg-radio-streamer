# tg-radio-streamer: стример-воркер (FFmpeg + control API).
# Бот при этом может жить на Vercel/Netlify — он управляет воркером по HTTP,
# либо используйте локальный режим (run_local.py), тогда этот образ не нужен.
FROM python:3.12-slim

# ffmpeg из Debian поддерживает rtmps:// (TLS) из коробки
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot/ ./bot/
COPY streamer/ ./streamer/

ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data

EXPOSE 8080
CMD ["python", "-m", "streamer.worker"]
