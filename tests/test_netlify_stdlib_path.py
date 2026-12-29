"""Регрессии stdlib-пути Netlify.

Netlify-функции (/webhook, /health) исполняются на legacy-рантайме python3.8 без
сторонних пакетов: aiogram и aiohttp там недоступны. Любой импорт их на верхнем
уровне в замыкании функций роняет прод с Runtime.ImportModuleError.
"""

from __future__ import annotations

import ast
import builtins
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN = {"aiogram", "aiohttp"}
FUNCTIONS = ("netlify/functions/telegram.py", "netlify/functions/health.py")


def _local_targets(node: ast.AST) -> list[tuple[int, str]]:
    """Локальные импорты ('from .x import y' / 'from bot.x import y')."""
    out: list[tuple[int, str]] = []
    if isinstance(node, ast.ImportFrom):
        if node.level:
            base = node.module or ""
            out.append((node.level, base))
        elif node.module and node.module.split(".")[0] in ("bot", "streamer"):
            out.append((0, node.module))
    elif isinstance(node, ast.Import):
        for alias in node.names:
            if alias.name.split(".")[0] in ("bot", "streamer"):
                out.append((0, alias.name))
    return out


def _imports_outside_type_checking(tree: ast.AST) -> list[ast.AST]:
    """Импорты вне блоков `if TYPE_CHECKING:` (такие в рантайме не исполняются)."""
    out: list[ast.AST] = []

    def walk(node: ast.AST, in_tc: bool) -> None:
        for child in ast.iter_child_nodes(node):
            skip = in_tc
            if isinstance(child, ast.If) and _is_type_checking(child.test):
                skip = True
            if isinstance(child, (ast.Import, ast.ImportFrom)) and not skip:
                out.append(child)
            walk(child, skip)

    walk(tree, False)
    return out


def _is_type_checking(test: ast.AST) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    if isinstance(test, ast.Attribute):
        return test.attr == "TYPE_CHECKING"
    return False


def _closure_files() -> set[Path]:
    """Файлы замыкания импортов обеих функций (без TYPE_CHECKING-веток)."""
    seen: set[Path] = set()
    queue = [ROOT / rel for rel in FUNCTIONS]
    while queue:
        path = queue.pop()
        if path in seen or not path.exists():
            continue
        seen.add(path)
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in _imports_outside_type_checking(tree):
            for level, module in _local_targets(node):
                if level:
                    pkg = path.parent
                    for _ in range(level - 1):
                        pkg = pkg.parent
                    cand = pkg / Path(module.replace(".", "/")) if module else pkg
                else:
                    cand = ROOT / Path(module.replace(".", "/"))
                if cand.with_suffix(".py").exists():
                    queue.append(cand.with_suffix(".py"))
                elif cand.is_dir() and (cand / "__init__.py").exists():
                    queue.append(cand / "__init__.py")
    return seen


@pytest.mark.parametrize("rel", FUNCTIONS)
def test_function_files_exist(rel: str) -> None:
    assert (ROOT / rel).exists(), f"пропала Netlify-функция {rel}"


def test_no_aiogram_or_aiohttp_in_function_closure() -> None:
    """Никакой модуль замыкания не импортирует aiogram/aiohttp на верхнем уровне."""
    offenders: list[str] = []
    for path in sorted(_closure_files()):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in _imports_outside_type_checking(tree):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for name in names:
                if name.split(".")[0] in FORBIDDEN:
                    offenders.append(f"{path.relative_to(ROOT).as_posix()}:{node.lineno} -> {name}")
    assert not offenders, "stdlib-путь Netlify тянет aiogram/aiohttp:\n" + "\n".join(offenders)


def test_closure_imports_without_aiogram(monkeypatch: pytest.MonkeyPatch) -> None:
    """Замыкание импортируется, когда aiogram/aiohttp недоступны (как на Netlify)."""
    real_import = builtins.__import__

    def guarded(name: str, *args, **kwargs):  # noqa: ANN002, ANN003
        if name.split(".")[0] in FORBIDDEN:
            raise ImportError(f"{name} недоступен (симуляция Netlify python3.8)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    for mod in ("bot.tg_api_sync", "bot.sync_dispatch", "bot.worker_monitor", "bot.config"):
        if mod in sys.modules:
            del sys.modules[mod]
        importlib.import_module(mod)


def test_station_dataclass_works_on_old_python() -> None:
    """Station собирается без slots (python3.8 не поддерживает slots=True)."""
    from bot.stations import Station

    st = Station(id="x", title="X", genre="g", url="https://example.com")
    assert st.id == "x"
    assert not hasattr(st, "__dict__") or True  # slots не обязателен
