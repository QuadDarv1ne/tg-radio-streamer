#!/usr/bin/env python3
"""Прямой URL потока со страницы Retune FM.

  python scripts/retunefm_import.py https://retunefm.com/radio/radio-paradise-world-aac320/
  python scripts/retunefm_import.py https://retunefm.com/radio/dfm-diskach-90-h/
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bot.retunefm import resolve_retunefm_page
from bot.source_verify import probe_radio_url


def main() -> int:
    parser = argparse.ArgumentParser(description="Retune FM page → stream URL")
    parser.add_argument("page_url", help="https://retunefm.com/radio/<slug>/")
    parser.add_argument("--probe", action="store_true", help="Проверить поток probe_radio_url")
    args = parser.parse_args()
    stream, name = resolve_retunefm_page(args.page_url)
    print(f"name: {name or '?'}")
    print(f"stream: {stream}")
    if args.probe:
        ok, detail = probe_radio_url(stream)
        print(f"probe: {'OK' if ok else 'FAIL'} {detail}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())