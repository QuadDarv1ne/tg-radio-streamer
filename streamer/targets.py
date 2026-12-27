"""Хранилище целей стрима (targets.json) — переживает перезапуски воркера."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass
class Target:
    name: str
    url: str
    enabled: bool = True
    # Пресет качества видео (streamer.presets.VIDEO_PRESETS); "" — глобальные настройки .env.
    preset: str = ""
    # Отдельный источник радио для этой цели (http(s)); "" — общий источник воркера.
    source: str = ""


def parse_seed(raw: str) -> list[tuple[str, str]]:
    """'tg-main=rtmps://...;vk=rtmp://...' -> [('tg-main', 'rtmps://...'), ...]"""
    pairs: list[tuple[str, str]] = []
    for chunk in (raw or "").split(";"):
        if "=" in chunk:
            name, url = chunk.split("=", 1)
            name, url = name.strip(), url.strip()
            if name and url:
                pairs.append((name, url))
    return pairs


class TargetStore:
    """JSON-файл вида {имя: {url, enabled}}. Пишется атомарно (tmp + replace)."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._targets: dict[str, Target] = {}
        self._load()

    def reload(self) -> None:
        """Перечитать targets.json с диска (после ручного редактирования или /reload)."""
        self._targets = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
            if not isinstance(raw, dict):
                raise ValueError("ожидался JSON-объект {имя: {...}}")
            self._targets = {name: Target(name=name, **value) for name, value in raw.items()}
        except (json.JSONDecodeError, TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError(f"Не удалось прочитать {self.path}: {exc}") from exc

    def save(self) -> None:
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        t.name: {"url": t.url, "enabled": t.enabled, "preset": t.preset, "source": t.source}
                        for t in self._targets.values()
                    },
                    fh,
                    ensure_ascii=False,
                    indent=2,
                )
                fh.flush()
                os.fsync(fh.fileno())  # данные на диске до замены — файл не потеряется при сбое
            os.replace(tmp, self.path)
        except BaseException:
            # не оставляем мусорный .tmp, если запись не удалась
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def all(self) -> list[Target]:
        return list(self._targets.values())

    def get(self, name: str) -> Target | None:
        return self._targets.get(name)

    def upsert(self, name: str, url: str, enabled: bool = True) -> Target:
        existed = self._targets.get(name)
        target = Target(
            name=name,
            url=url,
            enabled=enabled,
            preset=existed.preset if existed else "",
            source=existed.source if existed else "",
        )
        self._targets[name] = target
        self.save()
        return target

    def set_preset(self, name: str, preset: str) -> Target | None:
        target = self._targets.get(name)
        if target is None:
            return None
        target.preset = preset
        self.save()
        return target

    def set_source_for(self, name: str, source: str) -> Target | None:
        target = self._targets.get(name)
        if target is None:
            return None
        target.source = source
        self.save()
        return target

    def set_enabled(self, name: str, enabled: bool) -> Target | None:
        target = self._targets.get(name)
        if target is None:
            return None
        target.enabled = enabled
        self.save()
        return target

    def remove(self, name: str) -> bool:
        if name in self._targets:
            del self._targets[name]
            self.save()
            return True
        return False
