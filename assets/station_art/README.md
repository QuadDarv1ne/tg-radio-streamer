# Обложки станций для эфира

Файлы `<id>.jpg` совпадают с `id` в `bot/stations.py` и лежат в Full HD 1920×1080. При деплое или после клона:

```bash
python scripts/sync_bundled_art.py
```

Скрипт `fetch_station_art.py` также копирует сюда при неудачной загрузке из интернета.