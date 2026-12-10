"""Acceso opcional a la web: usuario y contraseña guardados en los ajustes.

No hay base de usuarios ni sesiones en servidor: la cookie es un testigo firmado
con un secreto aleatorio que vive en los ajustes (y nunca sale al navegador).
"""
import base64
import hashlib
import hmac
import os
import time

from . import settings

COOKIE = "cf_session"
DAYS = 30
ITER = 200_000


def _hash(user, password):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), user.lower().encode(), ITER).hex()


def set_password(user, password):
    """Guarda usuario y hash. Devuelve los valores para settings.update()."""
    user = (user or "").strip()
    return {"auth_user": user, "auth_pass": _hash(user, password) if user and password else ""}


def check(user, password):
    user = (user or "").strip()
    stored = settings.get("auth_pass") or ""
    if not (user and stored):
        return False
    if user.lower() != (settings.get("auth_user") or "").lower():
        return False
    return hmac.compare_digest(stored, _hash(user, password))


def _secret():
    sec = settings.get("auth_secret") or ""
    if not sec:
        sec = base64.urlsafe_b64encode(os.urandom(32)).decode()
        settings.update({"auth_secret": sec})
    return sec.encode()


def issued():
    """Valor de cookie para una sesión nueva."""
    ts = str(int(time.time()))
    raw = base64.urlsafe_b64encode(ts.encode()).decode()
    sig = hmac.new(_secret(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{raw}.{sig}"


def valid(value):
    if not value or "." not in value:
        return False
    raw, sig = value.split(".", 1)
    want = hmac.new(_secret(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, want):
        return False
    try:
        ts = int(base64.urlsafe_b64decode(raw.encode()).decode())
    except (ValueError, TypeError):
        return False
    return time.time() - ts < DAYS * 86400


def enabled():
    return bool(settings.get("auth_enabled")) and bool(settings.get("auth_pass"))


# ---------------------------------------------------------------- agentes
# Token opcional para las máquinas que convierten: sin él, cualquiera en la red
# puede reclamar trabajos o dar uno por terminado (ver /api/worker/*).
WORKER_HEADER = "x-worker-token"


TOKEN_FILE = os.environ.get("WORKER_TOKEN_FILE", "/data/worker_token")


def worker_token():
    """Token de los agentes: variable de entorno o fichero en /data.

    El fichero permite activarlo o cambiarlo sin recrear el contenedor (basta
    reiniciar la app), que es lo que hay que hacer para no cortar conversiones.
    """
    tok = (os.environ.get("WORKER_TOKEN") or "").strip()
    if tok:
        return tok
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def worker_ok(value):
    """True si la petición de un agente puede pasar (o si no hay token)."""
    token = worker_token()
    if not token:
        return True
    return bool(value) and hmac.compare_digest(str(value), token)
