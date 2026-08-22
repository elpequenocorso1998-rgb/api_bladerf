"""
Autenticación opcional por API key.

Si `config.api_key` está vacío, no se exige nada (útil en un laboratorio
aislado). Si se define, todas las rutas bajo /api/ exigen la cabecera
`X-API-Key` con el valor correcto — controlar RF por una API abierta en
red es justo el tipo de cosa que conviene poder cerrar con una línea.
"""
from __future__ import annotations

import hmac
from functools import wraps

from flask import jsonify, request

from config import config


def require_api_key(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not config.api_key:
            return view_func(*args, **kwargs)
        provided = request.headers.get("X-API-Key", "")
        if not hmac.compare_digest(provided, config.api_key):
            return jsonify({"error": "API key inválida o ausente (cabecera X-API-Key)"}), 401
        return view_func(*args, **kwargs)
    return wrapped
