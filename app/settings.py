"""Ajustes de la aplicación (persistidos en la tabla meta de SQLite).

Todo lo que no viene del perfil de HandBrake y antes estaba fijado en el código
o en variables de entorno vive aquí, para que cada instalación lo configure
desde la web.
"""
import json
import os

from . import db

KEY = "settings"

DEFAULTS = {
    # interfaz
    "lang": "es",                      # es | en
    # audio
    "audio_langs": "",                 # "spa,eng" (orden de preferencia); vacío = las del perfil
    "audio_fallback": "all",           # all = todas las del fichero | first = solo la primera | none = sin audio
    "audio_prefer_lightest": True,     # elegir la pista más ligera del idioma
    # conversión / biblioteca
    "default_preset": "",              # perfil preseleccionado (vacío = el primero de "Mis perfiles")
    "scan_interval_hours": int(os.environ.get("SCAN_INTERVAL_HOURS", "6") or 6),
    "keep_originals": os.environ.get("KEEP_ORIGINALS", "0") == "1",
}

_ALLOWED = {
    "lang": {"es", "en"},
    "audio_fallback": {"all", "first", "none"},
}


def _clean(values):
    out = {}
    for key, val in (values or {}).items():
        if key not in DEFAULTS:
            continue
        default = DEFAULTS[key]
        if isinstance(default, bool):
            out[key] = bool(val)
        elif isinstance(default, int):
            try:
                out[key] = max(0, int(val))
            except (TypeError, ValueError):
                continue
        else:
            val = str(val if val is not None else "").strip()
            if key == "audio_fallback" and val == "any":
                val = "all"            # valor antiguo
            if key in _ALLOWED and val not in _ALLOWED[key]:
                continue
            out[key] = val
    return out


def get_all():
    conn = db.connect()
    try:
        raw = db.get_meta(conn, KEY)
    finally:
        conn.close()
    data = dict(DEFAULTS)
    if raw:
        try:
            data.update(_clean(json.loads(raw)))
        except json.JSONDecodeError:
            pass
    return data


def get(key):
    return get_all().get(key, DEFAULTS.get(key))


def update(values):
    """Fusiona y valida. Devuelve los ajustes completos resultantes."""
    data = get_all()
    data.update(_clean(values))
    conn = db.connect()
    try:
        db.set_meta(conn, KEY, json.dumps(data, ensure_ascii=False))
        conn.commit()
    finally:
        conn.close()
    return data


def audio_langs():
    """Lista ordenada de idiomas preferidos (códigos ISO 639-2 de ffprobe)."""
    raw = (get("audio_langs") or "").replace(";", ",")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]
