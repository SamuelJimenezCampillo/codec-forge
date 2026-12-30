"""Novedades de cada versión, sacadas de CHANGELOG.md.

Al abrir la app después de actualizar se enseñan las versiones que la persona
aún no ha visto, una página por versión, de la más antigua a la más nueva.
Lo visto se guarda en la tabla meta para no repetirlo nunca.

En una instalación nueva (sin la clave guardada) solo se enseña la versión
actual: no tiene sentido recibir con un cartel todas las versiones desde el
principio de los tiempos.
"""
import json
import os
import re
import threading

from . import db, version

# junto al paquete app/, en la raíz del proyecto; se puede cambiar en pruebas
CHANGELOG = os.environ.get(
    "CHANGELOG_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "CHANGELOG.md"),
)
META_KEY = "whats_new_seen"
_LOCK = threading.Lock()
_MAX_VERSION = 32
_MAX_SEEN = 500

# versiones que se vuelven a enseñar una vez junto a la siguiente
# (la 1.7.0 estrena el panel de novedades; en la 1.7.1 sale de nuevo con ella)
REPEAT_WITH_NEXT = {"1.7.0": "1.7.1"}

# solo encabezados de versión de la app ("## 1.7.0 — 2026-12-28"); los del
# agente ("## Agente 1.5.2") y "## Sin publicar" se quedan fuera
_HEAD = re.compile(r"^##\s+v?(\d+\.\d+\.\d+)\b(?:\s*[—–-]\s*(.+?))?\s*$")
_VER = re.compile(r"^\d+\.\d+\.\d+$")


def _key(v):
    return tuple(int(x) if len(x) <= 9 else 10 ** 9 for x in v.split("."))


def _read_changelog():
    try:
        with open(CHANGELOG, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return ""


def releases():
    """Todas las versiones con contenido de CHANGELOG.md, de nueva a vieja."""
    out, cur = [], None
    for line in _read_changelog().splitlines():
        m = _HEAD.match(line)
        if m:
            cur = {"version": m.group(1), "date": (m.group(2) or "").strip(),
                   "summary": [], "body": []}
            out.append(cur)
        elif line.startswith("## "):
            cur = None
        elif cur is not None:
            # la cita (>) al principio es el resumen del cartel; el resto, el detalle
            q = re.match(r"^>\s?(.*)$", line)
            if q and not "\n".join(cur["body"]).strip():
                cur["summary"].append(q.group(1))
            else:
                cur["body"].append(line)
    rel = []
    for r in out:
        body = "\n".join(r["body"]).strip()
        summary = "\n".join(r["summary"]).strip()
        if body or summary:
            rel.append({"version": r["version"], "date": r["date"],
                        "summary": summary, "body": body})
    rel.sort(key=lambda r: _key(r["version"]), reverse=True)
    return rel


def available():
    """Versiones ya publicadas en esta app (hasta la versión actual)."""
    try:
        tope = _key(version.__version__)
    except ValueError:
        return []
    return [r for r in releases() if _key(r["version"]) <= tope]


def _parse_seen(raw):
    try:
        data = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        data = []
    if not isinstance(data, list):
        return []
    return sorted({v for v in data
                   if isinstance(v, str) and len(v) <= _MAX_VERSION and _VER.match(v)},
                  key=_key)


def seen_versions():
    conn = db.connect()
    try:
        return _parse_seen(db.get_meta(conn, META_KEY))
    finally:
        conn.close()


def unseen():
    """Versiones que hay que enseñar ahora, de nueva a vieja."""
    rels = available()
    if not rels:
        return []
    conn = db.connect()
    try:
        raw = db.get_meta(conn, META_KEY)
    finally:
        conn.close()
    seen = _parse_seen(raw)
    if not seen:
        # primera vez con este sistema (o sin historial válido): solo la versión actual
        out = [r for r in rels if r["version"] == version.__version__]
    else:
        max_seen = max((_key(v) for v in seen), default=None)
        out = []
        for r in rels:
            if r["version"] in seen:
                continue
            if max_seen is not None and _key(r["version"]) < max_seen:
                continue
            out.append(r)
    # una versión que se repite con la siguiente, aunque ya se haya visto
    actual = version.__version__
    for vieja, siguiente in REPEAT_WITH_NEXT.items():
        if actual != siguiente:
            continue
        if not any(r["version"] == actual for r in out):
            continue  # solo al enseñar la versión siguiente por primera vez
        if any(r["version"] == vieja for r in out):
            continue
        r = next((x for x in rels if x["version"] == vieja), None)
        if r:
            out.append(r)
    out.sort(key=lambda r: _key(r["version"]), reverse=True)
    return out


def mark_seen(versions):
    """Apunta como vistas las versiones indicadas. Devuelve la lista guardada."""
    validas = {r["version"] for r in available()}
    limpias = sorted({v for v in (versions or [])
                      if isinstance(v, str) and len(v) <= _MAX_VERSION
                      and _VER.match(v) and v in validas}, key=_key)
    with _LOCK:
        conn = db.connect()
        try:
            seen = _parse_seen(db.get_meta(conn, META_KEY))
            union = sorted(set(seen) | set(limpias), key=_key)
            if len(union) > _MAX_SEEN:
                union = union[-_MAX_SEEN:]
            if limpias:
                db.set_meta(conn, META_KEY, json.dumps(union))
                conn.commit()
        finally:
            conn.close()
    return union
