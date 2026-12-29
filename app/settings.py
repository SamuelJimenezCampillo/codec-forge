"""Ajustes de la aplicación (persistidos en la tabla meta de SQLite).

Todo lo que no viene del perfil de HandBrake y antes estaba fijado en el código
o en variables de entorno vive aquí, para que cada instalación lo configure
desde la web.
"""
import json
import math
import os
import re
import urllib.parse

from . import db

KEY = "settings"

DEFAULTS = {
    # interfaz
    "server_name": "",                 # nombre de esta máquina en la web (vacío = "este servidor")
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
    # días que se guarda esa copia desde que se sustituyó (0 = para siempre)
    "originals_keep_days": 3,
    # escaneo
    "scan_workers": int(os.environ.get("SCAN_WORKERS", "6") or 6),
    # carpetas que no se escanean además de las de sistema (instantáneas,
    # papeleras…): nombres («Extras») o rutas de la biblioteca («Series/Viejas»)
    "scan_skip": os.environ.get("SCAN_SKIP", ""),
    "scan_on_start": os.environ.get("SCAN_ON_START", "1") == "1",
    # torrents: cuánto lleva compartiéndose cada fichero. Se pueden conectar
    # qBittorrent y/o Transmission a la vez (cada uno con su URL, credenciales
    # y ruta). Vacío = ese cliente no se consulta. Las credenciales no salen
    # al navegador (ver settings_get).
    "qb_url": "",                       # p. ej. http://192.168.2.34:9092
    "qb_user": "",
    "qb_pass": "",                      # secreto
    # cómo ve la biblioteca qBittorrent (sus torrents guardan /biblioteca/Pelis/…
    # y aquí la biblioteca es /media/Pelis/…)
    "qb_path": "",
    "tr_url": "",                       # p. ej. http://192.168.2.34:9091 (o …/transmission/rpc)
    "tr_user": "",
    "tr_pass": "",                      # secreto
    "tr_path": "",
    # días mínimos compartiendo antes de convertir o sustituir (0 = sin aviso)
    "min_seed_days": 7,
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
    "ssim_midcheck": False,
    "ssim_retry": False,                # reintentar una vez con RF/ICQ menor
    "ssim_retry_step": 5,               # cuánto bajar el RF/ICQ al reintentar
    "ssim_complete": False,             # seguir aunque el SSIM intermedio no llegue
    "ssim_skip_start": 90,              # segundos de cabecera/créditos que no se miden
    "ssim_skip_end": 90,                # segundos finales (créditos) que no se miden
    # sustituir el original solo al terminar, si pasan las comprobaciones y el SSIM
    "auto_replace": False,
    "auto_replace_ssim": 0.98,
    # valores por defecto del formulario de afinado
    "tune_target": 0.98,
    "tune_margin": 0.005,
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
    # Emby y Plex: misma pausa que Jellyfin (usan las mismas casillas de arriba)
    "emby_url": os.environ.get("EMBY_URL", ""),
    "emby_key": os.environ.get("EMBY_API_KEY", ""),
    "plex_url": os.environ.get("PLEX_URL", ""),
    "plex_token": os.environ.get("PLEX_TOKEN", ""),
    # tras sustituir (o deshacer) se avisa a Jellyfin/Plex para que reescaneen
    # esa carpeta. Las rutas son la carpeta de la biblioteca tal y como la ve
    # cada servidor (su montaje puede ser otro); vacío = la misma que aquí
    "media_refresh": os.environ.get("MEDIA_REFRESH", "1") == "1",
    "jellyfin_path": os.environ.get("JELLYFIN_LIBRARY_PATH", ""),
    "plex_path": os.environ.get("PLEX_LIBRARY_PATH", ""),
    # máquinas que se pausan al transcodificar Jellyfin/Emby/Plex, separadas por
    # comas ("local" = este servidor). Vacío = todas
    "pause_nodes": os.environ.get("PAUSE_NODES", ""),
    # consumo eléctrico: precio de la luz y vatios por máquina
    "price_kwh": 0.0,                  # €/kWh; 0 = sin configurar (no se enseña coste)
    "worker_watts": "",                # una línea por máquina: "local=45"
    "worker_slots": "",                # conversiones a la vez por agente: "nas=2"
    # una prueba de conversión puede ir a la vez que los encodes (de una en una)
    "tests_while_encoding": False,
    # ...y, si se activa, la conversión en marcha se pausa mientras dura la prueba
    "pause_encode_on_test": False,
    # trabajos terminados: 0 = no borrar nunca
    "retention_days": 0,
    # qué avisa por Telegram
    "notify_done": True,
    "notify_error": True,
    "notify_replace": True,
    "notify_workers": True,             # caídas y vueltas de las máquinas
    "notify_pause": True,               # pausas y reanudaciones por Jellyfin/Emby/Plex
    "notify_queue": True,               # resumen cuando la cola se queda vacía
    # muchos avisos del mismo tipo seguidos: tras los 3 primeros se juntan en
    # un resumen cada N minutos (0 = siempre uno por evento)
    "notify_group_minutes": 10,
    # apariencia
    "theme": "dark",                   # ver THEMES (auto = el del sistema)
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
    "theme": {"auto", "dark", "light", "oled", "bosque", "oceano", "ciruela", "ambar",
              "contraste", "papel", "menta"},
}


# límites de los números (los mismos que enseña la web en cada campo)
INT_RANGE = {
    "scan_interval_hours": (0, 168),
    "scan_workers": (1, 16),
    "retention_days": (0, None),
    "notify_group_minutes": (0, 1440),
    "ssim_skip_start": (0, 900),
    "ssim_skip_end": (0, 900),
    "ssim_retry_step": (1, 30),
    "min_seed_days": (0, 3650),
    "originals_keep_days": (0, 3650),
}
SLOTS_MAX = 16
WATTS_MAX = 5000
_LANG_RE = re.compile(r"[a-z]{2,3}")


def _clean(values, notes=None):
    """Valida y normaliza. Lo que se descarta o se ajusta se apunta en `notes`
    (lista de {key, es, en}) para que la web lo diga: antes un valor fuera de
    rango o mal escrito se cambiaba o se ignoraba en silencio y la web decía
    «Ajustes guardados» igualmente."""
    def nota(key, es, en):
        if notes is not None:
            notes.append({"key": key, "es": es, "en": en})

    out = {}
    for key, val in (values or {}).items():
        if key not in DEFAULTS:
            continue
        default = DEFAULTS[key]
        if isinstance(default, bool):
            if isinstance(val, str):
                txt = val.strip().lower()
                if txt in ("1", "true", "yes", "on", "sí", "si"):
                    val = True
                elif txt in ("0", "false", "no", "off", ""):
                    val = False
                else:
                    nota(key, f"«{val}» no es verdadero ni falso: se queda el valor anterior",
                         f"“{val}” is neither true nor false: the previous value is kept")
                    continue
            out[key] = bool(val)
        elif isinstance(default, float):
            # 0,15 y 0.15 valen igual: en español se escribe con coma
            try:
                num = float(str(val).replace(",", "."))
            except (TypeError, ValueError):
                nota(key, f"«{val}» no es un número: se queda el valor anterior",
                     f"“{val}” is not a number: the previous value is kept")
                continue
            if not math.isfinite(num):
                nota(key, f"«{val}» no es un número válido: se queda el valor anterior",
                     f"“{val}” is not a valid number: the previous value is kept")
                continue
            # ssim_min va de 0 a 1; un precio de la luz tiene otro techo
            if key == "tune_target":
                lo, hi = 0.5, 1.0
            elif key == "tune_margin":
                lo, hi = 0.001, 0.05
            else:
                lo, hi = 0.0, (2.0 if key == "price_kwh" else 1.0)
            bien = min(hi, max(lo, num))
            if bien != num:
                nota(key, f"{num:g} está fuera de rango ({lo:g} a {hi:g}): se guarda {bien:g}",
                     f"{num:g} is out of range ({lo:g} to {hi:g}): saved as {bien:g}")
            out[key] = bien
        elif isinstance(default, int):
            try:
                num = float(str(val).replace(",", "."))
            except (TypeError, ValueError):
                nota(key, f"«{val}» no es un número: se queda el valor anterior",
                     f"“{val}” is not a number: the previous value is kept")
                continue
            if not math.isfinite(num):
                nota(key, f"«{val}» no es un número válido: se queda el valor anterior",
                     f"“{val}” is not a valid number: the previous value is kept")
                continue
            lo, hi = INT_RANGE.get(key, (0, None))
            # 0,5 horas no puede acabar en 0 (que apaga el rescaneo): hacia arriba
            bien = int(num) if num == int(num) else int(num) + 1
            bien = max(lo, bien)
            if hi is not None:
                bien = min(hi, bien)
            if bien != num:
                nota(key, f"{num:g} no vale (entero entre {lo} y {hi if hi is not None else '…'}): se guarda {bien}",
                     f"{num:g} is not valid (whole number from {lo} to {hi if hi is not None else '…'}): saved as {bien}")
            out[key] = bien
        else:
            val = str(val if val is not None else "").strip()
            if key in ("bench_urls", "bench_urls_h265"):
                lineas = [ln.strip() for ln in str(val).splitlines() if ln.strip()]
                buenas = [ln for ln in lineas if ln.lower().startswith(("http://", "https://"))]
                if len(buenas) < len(lineas):
                    nota(key, f"{len(lineas) - len(buenas)} línea(s) no son una URL (http…) y se descartan",
                         f"{len(lineas) - len(buenas)} line(s) are not a URL (http…) and are dropped")
                if len(buenas) > 3:
                    nota(key, f"solo se usan 3 vídeos de prueba: sobran {len(buenas) - 3}",
                         f"only 3 test videos are used: {len(buenas) - 3} dropped")
                    buenas = buenas[:3]
                if not lineas:                     # vacío = las de por defecto
                    out[key] = DEFAULTS[key]
                elif buenas:
                    out[key] = "\n".join(buenas)
                # si no queda ninguna URL válida, se queda lo anterior
                continue
            if key == "server_name":
                # un nombre corto para la interfaz: sin saltos ni triples espacios
                val = re.sub(r"\s+", " ", str(val)).strip()[:40]
                val = val.replace("<", "").replace(">", "")
            if key == "public_url":
                val = str(val).strip().rstrip("/")
                if val and not val.lower().startswith(("http://", "https://")):
                    nota(key, f"«{val}» no es una dirección (tiene que empezar por http:// o https://): se queda la anterior",
                         f"“{val}” is not an address (it must start with http:// or https://): the previous one is kept")
                    continue
            if key in ("qb_url", "tr_url"):
                val = str(val).strip().rstrip("/")
                if val:
                    # sin usuario/contraseña en la URL: eso va en sus campos y,
                    # si no, se vería en el navegador
                    try:
                        u = urllib.parse.urlsplit(val)
                        _ = u.port
                    except ValueError:
                        u = None
                    if (u is None or u.scheme.lower() not in ("http", "https")
                            or not u.hostname or u.username is not None
                            or u.password is not None or any(c.isspace() for c in val)):
                        nota(key, "tiene que ser una dirección http:// o https:// sin usuario ni contraseña: se queda la anterior",
                             "it must be an http:// or https:// address without a user or password: the previous one is kept")
                        continue
                    val = urllib.parse.urlunsplit(
                        (u.scheme.lower(), u.netloc.lower(), u.path, u.query, u.fragment))
            if key == "telegram_chat":
                val = str(val).strip()
                if val and not re.fullmatch(r"-?\d+|@\w+", val):
                    nota(key, f"«{val}» no es un chat (un número, o @canal): se queda el anterior",
                         f"“{val}” is not a chat (a number, or @channel): the previous one is kept")
                    continue
            if key == "bench_url":
                val = str(val).strip()
                if not val:            # vacío = la de por defecto
                    val = DEFAULTS["bench_url"]
                elif not val.lower().startswith(("http://", "https://")):
                    continue           # no es una URL: se queda la anterior
            if key in ("audio_langs", "sub_langs"):
                # códigos ISO 639-2 (o 639-1) separados por comas; lo demás no
                # casaría nunca con ninguna pista y no se sabría por qué
                trozos = [x.strip().lower() for x in val.replace(";", ",").split(",") if x.strip()]
                malos = [x for x in trozos if not _LANG_RE.fullmatch(x)]
                if malos:
                    nota(key, "no son códigos de idioma (tres letras, como spa o eng) y se quitan: " + ", ".join(malos[:5]),
                         "not language codes (three letters, like spa or eng), removed: " + ", ".join(malos[:5]))
                val = ",".join(x for x in trozos if _LANG_RE.fullmatch(x))
            if key == "worker_slots":
                # "máquina=N", una por línea («local» = este servidor); 1 (lo de
                # siempre) no hace falta guardarlo.
                buenas = []
                for ln in str(val).splitlines():
                    nombre, _, n = ln.partition("=")
                    nombre = nombre.strip()
                    try:
                        fn = float(n.strip().replace(",", "."))
                        if not math.isfinite(fn):
                            continue
                        n = int(fn)
                    except (ValueError, OverflowError):
                        continue
                    if n > SLOTS_MAX:      # más se ajusta al tope, no se descarta
                        nota(key, f"{nombre}: {n} conversiones a la vez pasa del máximo ({SLOTS_MAX}): se guarda {SLOTS_MAX}",
                             f"{nombre}: {n} jobs at once is over the maximum ({SLOTS_MAX}): saved as {SLOTS_MAX}")
                        n = SLOTS_MAX
                    if nombre and n >= 2:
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
                    if nombre and w > WATTS_MAX:
                        nota(key, f"{nombre}: {w:g} W pasa del máximo ({WATTS_MAX} W): se guarda {WATTS_MAX}",
                             f"{nombre}: {w:g} W is over the maximum ({WATTS_MAX} W): saved as {WATTS_MAX}")
                        w = WATTS_MAX
                    if nombre and w > 0:
                        buenas.append(f"{nombre}={w:g}")
                out[key] = "\n".join(buenas)
                continue
            if key == "audio_fallback" and val == "any":
                val = "all"            # valor antiguo
            if key in _ALLOWED and val not in _ALLOWED[key]:
                nota(key, f"«{val}» no es una opción válida: se queda la anterior",
                     f"“{val}” is not a valid option: the previous one is kept")
                continue
            out[key] = val
    return out


def _partir_url(val):
    """(url sin usuario:contraseña, usuario, contraseña) de una URL guardada."""
    try:
        u = urllib.parse.urlsplit(str(val or "").strip())
        if u.username is None and u.password is None:
            return val, "", ""
        host = u.hostname or ""
        if ":" in host:
            host = "[" + host + "]"
        if u.port:
            host += ":" + str(u.port)
        limpia = urllib.parse.urlunsplit((u.scheme, host, u.path, u.query, u.fragment))
        return (limpia, urllib.parse.unquote(u.username or ""),
                urllib.parse.unquote(u.password or ""))
    except ValueError:
        return val, "", ""


def get_all():
    conn = db.connect()
    try:
        raw = db.get_meta(conn, KEY)
    finally:
        conn.close()
    data = dict(DEFAULTS)
    previo = {}
    if raw:
        try:
            previo = json.loads(raw)
            if not isinstance(previo, dict):
                previo = {}
            # URLs antiguas con usuario:contraseña dentro: se pasan a sus campos
            for pre in ("qb", "tr"):
                limpia, usuario, clave = _partir_url(previo.get(pre + "_url"))
                if usuario or clave:
                    previo[pre + "_url"] = limpia
                    if not previo.get(pre + "_user"):
                        previo[pre + "_user"] = usuario
                    if not previo.get(pre + "_pass"):
                        previo[pre + "_pass"] = clave
            if previo.get("torrent_url"):
                limpia, usuario, clave = _partir_url(previo["torrent_url"])
                if usuario or clave:
                    previo["torrent_url"] = limpia
                    if not previo.get("torrent_user"):
                        previo["torrent_user"] = usuario
                    if not previo.get("torrent_pass"):
                        previo["torrent_pass"] = clave
            data.update(_clean(previo))
        except json.JSONDecodeError:
            previo = {}
    # ajustes antiguos de un solo cliente: se pasan a su sección
    leg = previo.get("torrent_client") if isinstance(previo, dict) else ""
    pre = {"qbittorrent": "qb", "transmission": "tr"}.get(str(leg or "").strip().lower())
    if pre and previo.get("torrent_url") and not data.get(pre + "_url"):
        data.update(_clean({
            pre + "_url": previo.get("torrent_url"), pre + "_user": previo.get("torrent_user"),
            pre + "_pass": previo.get("torrent_pass"), pre + "_path": previo.get("torrent_path"),
        }))
    if data.get("auto_replace") and not data.get("ssim_auto"):
        data["auto_replace"] = False
    return data


def get(key):
    return get_all().get(key, DEFAULTS.get(key))


def update(values, notes=None):
    """Fusiona y valida. Devuelve los ajustes completos resultantes. En `notes`
    (una lista) quedan los valores que se descartaron o se ajustaron."""
    data = get_all()
    antes = {k: data.get(k) for k in ("qb_url", "tr_url")}
    limpios = _clean(values, notes)
    data.update(limpios)
    # si cambia la URL de un cliente y no se escribe su contraseña, se borra:
    # así no se puede mandar la contraseña guardada a otro host
    for pre in ("qb", "tr"):
        if data.get(pre + "_url") != antes[pre + "_url"] and (pre + "_pass") not in limpios:
            data[pre + "_pass"] = ""
    # sin medir el SSIM no se puede decidir si sustituir: la autosustitución
    # depende de «Analizar SSIM tras cada conversión»
    if data.get("auto_replace") and not data.get("ssim_auto"):
        data["auto_replace"] = False
        if notes is not None:
            notes.append({"key": "auto_replace",
                          "es": "para sustituir automáticamente hace falta «Analizar SSIM tras cada conversión»: se ha desactivado",
                          "en": "automatic replace needs “Run SSIM after every conversion”: it has been turned off"})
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
