"""Operator settings (~/.config/pse-riman/settings.json). Plain JSON, no secrets."""
from __future__ import annotations

import json
import threading
from typing import Any

from . import config

_LOCK = threading.Lock()


def load() -> dict:
    try:
        return json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(d: dict) -> None:
    config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(config.SETTINGS_FILE)


def get(key: str, default: Any = None) -> Any:
    return load().get(key, default)


def set_(key: str, value: Any) -> None:
    with _LOCK:
        d = load()
        d[key] = value
        save(d)
