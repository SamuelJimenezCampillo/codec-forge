"""Ajustes de la aplicación (persistidos en la tabla meta de SQLite).

Todo lo que no viene del perfil de HandBrake y antes estaba fijado en el código
o en variables de entorno vive aquí, para que cada instalación lo configure
desde la web.
"""
import json
import os
import re

from . import db

KEY = "settings"

DEFAULTS = {
    # interfaz
    "lang": "",                        # es | en | vacío = el del navegador
    # audio
    "audio_langs": "",                 # "spa,eng" (orden de preferencia); vacío = las del perfil
    "audio_fallback": "all",           # all = todas las del fichero | first = solo la primera | none = sin audio
    "audio_prefer_lightest": True,     # elegir la pista más ligera del idioma
    # subtítulos: vacío = manda el perfil de HandBrake
    "sub_langs": "",                   # "spa,eng"; vacío = los del perfil
    "sub_mode": "",                    # "" = como el perfil | all | first | none
    # conversión / biblioteca
    "default_preset": "",              # perfil preseleccionado (vacío = el primero de "Mis perfiles")
    "scan_interval_hours": int(os.environ.get("SCAN_INTERVAL_HOURS", "6") or 6),
    # 1 = el original se mueve a _Originales (se puede deshacer); por defecto
    # sí: quien instala esto por primera vez no debería perder nada por un clic
    "keep_originals": os.environ.get("KEEP_ORIGINALS", "1") == "1",
    # escaneo
    "scan_workers": int(os.environ.get("SCAN_WORKERS", "6") or 6),
    # carpetas que no se escanean además de las de sistema (instantáneas,
    # papeleras…): nombres («Extras») o rutas de la biblioteca («Series/Viejas»)
    "scan_skip": os.environ.get("SCAN_SKIP", ""),
    "scan_on_start": os.environ.get("SCAN_ON_START", "1") == "1",
    # vídeos con los que se mide una máquina (uno por línea: 720p, 1080p, 4K).
    # "auto" = se genera a partir del de 1080p escalándolo con ffmpeg.
    "bench_urls": ("https://download.blender.org/durian/trailer/sintel_trailer-720p.mp4\n"
                   "https://download.blender.org/durian/trailer/sintel_trailer-1080p.mp4\n"
                   "https://archive.org/download/bbb_sunflower_2160p_60fps_normal/"
                   "bbb_sunflower_2160p_60fps_normal.mp4"),
    # vídeos de prueba en H.265 (720p, 1080p y 4K). Los dos codecs se comportan
    # igual: se descargan y se cortan a 30 s
    "bench_urls_h265": ("https://test-videos.co.uk/vids/bigbuckbunny/mp4/h265/720/"
                        "Big_Buck_Bunny_720_10s_10MB.mp4\n"
                        "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h265/1080/"
                        "Big_Buck_Bunny_1080_10s_20MB.mp4\n"
                        "https://syd1.mirror.jellyfin.org/test-videos/HDR/HDR10/HEVC/"
                        "Test%20Jellyfin%204K%20HEVC%20HDR10%2040M.mp4"),
    # calidad
    "ssim_auto": True,                 # medir la calidad al terminar cada conversión
    "ssim_min": 0.95,
    # Jellyfin (pausa si está transcodificando)
    "jellyfin_url": os.environ.get("JELLYFIN_URL", ""),
    "jellyfin_key": os.environ.get("JELLYFIN_API_KEY", ""),
    "jellyfin_pause": os.environ.get("JELLYFIN_PAUSE", "1") == "1",
    "jellyfin_pause_audio": os.environ.get("JELLYFIN_PAUSE_ON_AUDIO", "0") == "1",
    "jellyfin_action": os.environ.get("JELLYFIN_STOP_ON_PLAYBACK", "suspend"),
    # Telegram (avisos y comandos) y URL pública para los enlaces de los avisos.
    # Vacío = lo que diga el entorno (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, PUBLIC_URL)
    "telegram_token": "",
    "telegram_chat": "",
    "public_url": "",
    # Plex: misma pausa que Jellyfin (usa las mismas casillas de arriba)
    "plex_url": os.environ.get("PLEX_URL", ""),
    "plex_token": os.environ.get("PLEX_TOKEN", ""),
    # tras sustituir (o deshacer) se avisa a Jellyfin/Plex para que reescaneen
    # esa carpeta. Las rutas son la carpeta de la biblioteca tal y como la ve
    # cada servidor (su montaje puede ser otro); vacío = la misma que aquí
    "media_refresh": os.environ.get("MEDIA_REFRESH", "1") == "1",
    "jellyfin_path": os.environ.get("JELLYFIN_LIBRARY_PATH", ""),
    "plex_path": os.environ.get("PLEX_LIBRARY_PATH", ""),
    # máquinas que se pausan al transcodificar Jellyfin/Plex, separadas por
    # comas ("local" = este servidor). Vacío = todas
    "pause_nodes": os.environ.get("PAUSE_NODES", ""),
    # consumo eléctrico: precio de la luz y vatios por máquina
    "price_kwh": 0.0,                  # €/kWh; 0 = sin configurar (no se enseña coste)
    "worker_watts": "",                # una línea por máquina: "local=45"
    "worker_slots": "",                # conversiones a la vez por agente: "nas=2"
    # trabajos terminados: 0 = no borrar nunca
    "retention_days": 0,
    # qué avisa por Telegram
    "notify_done": True,
    "notify_error": True,
    "notify_replace": True,
    "notify_workers": True,             # caídas y vueltas de las máquinas
    "notify_pause": True,               # pausas y reanudaciones por Jellyfin/Plex
    "notify_queue": True,               # resumen cuando la cola se queda vacía
    # muchos avisos del mismo tipo seguidos: tras los 3 primeros se juntan en
    # un resumen cada N minutos (0 = siempre uno por evento)
    "notify_group_minutes": 10,
    # apariencia
    "theme": "dark",                   # dark | light
    # acceso (opcional): si se activa, la web pide usuario y contraseña
    "auth_enabled": False,
    "auth_user": "",
    "auth_pass": "",                   # hash pbkdf2, nunca sale al navegador
    "auth_secret": "",                 # se genera solo la primera vez
}

_ALLOWED = {
    "lang": {"", "es", "en"},
    "audio_fallback": {"all", "first", "none"},
    "sub_mode": {"", "all", "first", "none"},
    "jellyfin_action": {"suspend", "requeue"},
    "theme": {"dark", "light"},
}


def _clean(values):
    out = {}
    for key, val in (values or {}).items():
        if key not in DEFAULTS:
            continue
        default = DEFAULTS[key]
        if isinstance(default, bool):
            out[key] = bool(val)
        elif isinstance(default, float):
            # 0,15 y 0.15 valen igual: en español se escribe con coma
            try:
                num = float(str(val).replace(",", "."))
            except (TypeError, ValueError):
                continue
            # ssim_min va de 0 a 1; un precio de la luz tiene otro techo
            out[key] = min(2.0 if key == "price_kwh" else 1.0, max(0.0, num))
        elif isinstance(default, int):
            try:
                out[key] = max(0, int(val))
            except (TypeError, ValueError):
                continue
        else:
            val = str(val if val is not None else "").strip()
            if key in ("bench_urls", "bench_urls_h265"):
                val = [ln.strip() for ln in str(val).splitlines() if ln.strip()][:3]
                buenas = []
                for ln in val:
                    if ln.lower().startswith(("http://", "https://")):
                        buenas.append(ln)
                if not val:                        # vacío = las de por defecto
                    out[key] = DEFAULTS[key]
                elif buenas:
                    out[key] = "\n".join(buenas)
                # si escribes algo que no es una URL, se queda lo anterior
                continue
            if key == "public_url":
                val = str(val).strip().rstrip("/")
                if val and not val.lower().startswith(("http://", "https://")):
                    continue           # no es una URL: se queda la anterior
            if key == "telegram_chat":
                val = str(val).strip()
                if val and not re.fullmatch(r"-?\d+|@\w+", val):
                    continue           # un chat es un número (o @canal)
            if key == "bench_url":
                val = str(val).strip()
                if not val:            # vacío = la de por defecto
                    val = DEFAULTS["bench_url"]
                elif not val.lower().startswith(("http://", "https://")):
                    continue           # no es una URL: se queda la anterior
            if key == "worker_slots":
                # "agente=N", una por línea; 1 (lo de siempre) no hace falta
                # guardarlo. «Este servidor» siempre hace una.
                buenas = []
                for ln in str(val).splitlines():
                    nombre, _, n = ln.partition("=")
                    nombre = nombre.strip()
                    try:
                        n = int(n.strip())
                    except ValueError:
                        continue
                    n = min(n, 16)          # más se ajusta al tope, no se descarta
                    if nombre and nombre != "local" and n >= 2:
                        buenas.append(f"{nombre}={n}")
                out[key] = "\n".join(buenas)
                continue
            if key == "worker_watts":
                # "máquina=vatios", una por línea. Vacío = ninguna configurada
                # (y entonces no se enseña coste). Una línea mala se descarta
                # sola, sin borrar las demás.
                buenas = []
                for ln in str(val).splitlines():
                    if "=" not in ln:
                        continue
                    nombre, _, vatios = ln.partition("=")
                    nombre = nombre.strip()
                    try:
                        w = float(vatios.strip().replace(",", "."))
                    except ValueError:
                        continue
                    if nombre and 0 < w <= 5000:
                        buenas.append(f"{nombre}={w:g}")
                out[key] = "\n".join(buenas)
                continue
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


def scan_skip():
    """Carpetas que no se escanean: nombres o rutas relativas, sin barras sueltas."""
    raw = (get("scan_skip") or "").replace(";", ",").replace("\n", ",")
    return [x.strip().strip("/") for x in raw.split(",") if x.strip().strip("/")]


def sub_langs():
    """Idiomas de subtítulos a conservar (ISO 639-2), en orden. Vacío = los del perfil."""
    raw = (get("sub_langs") or "").replace(";", ",")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def audio_langs():
    """Lista ordenada de idiomas preferidos (códigos ISO 639-2 de ffprobe)."""
    raw = (get("audio_langs") or "").replace(";", ",")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]
