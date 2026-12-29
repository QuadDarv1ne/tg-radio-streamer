"""Правка отдельных ключей в .env без перезаписи всего файла."""

from __future__ import annotations

from pathlib import Path


def update_dotenv_key(path: Path, key: str, value: str) -> bool:
    """Заменить или добавить KEY=value. Возвращает True, если файл изменился."""
    key = key.strip()
    if not key:
        raise ValueError("пустой key")
    new_line = f"{key}={value}\n"
    if not path.is_file():
        path.write_text(new_line, encoding="utf-8")
        return True
    raw = path.read_text(encoding="utf-8")
    lines = raw.splitlines(keepends=True)
    if not lines and not raw.endswith("\n"):
        lines = [raw] if raw else []
    prefix = f"{key}="
    found = False
    out: list[str] = []
    changed = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(prefix):
            if line != new_line:
                changed = True
            out.append(new_line)
            found = True
        else:
            out.append(line if line.endswith("\n") else line + "\n")
    if not found:
        if out and not out[-1].endswith("\n"):
            out[-1] = out[-1] + "\n"
        out.append(new_line)
        changed = True
    if not changed:
        return False
    path.write_text("".join(out), encoding="utf-8")
    return True
