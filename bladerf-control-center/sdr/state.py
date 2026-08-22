"""
Persistencia de configuración: guarda/restaura los parámetros de la radio
en un JSON, para no perder la sintonía y los modos de TX cada vez que se
reinicia el proceso.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def load_settings(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        logger.exception("No se pudo leer %s; se ignora y se usan los valores por defecto", path)
        return {}


def save_settings(path: Path, settings: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, sort_keys=True)
        tmp_path.replace(path)  # escritura atómica
    except OSError:
        logger.exception("No se pudo guardar la configuración en %s", path)
