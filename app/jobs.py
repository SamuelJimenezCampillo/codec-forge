"""Cola de conversiones con HandBrakeCLI."""
import contextvars
import copy
import errno
import hashlib
import html
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import db, scanner, settings as cfg

LIBRARY_ROOT = os.environ.get("LIBRARY_ROOT", "/media").rstrip("/")
OUTPUT_ROOT = os.environ.get("OUTPUT_ROOT", "/output").rstrip("/")
PRESETS_FILE = os.environ.get("PRESETS_FILE", "/presets/presets.json")
HANDBRAKE = os.environ.get("HANDBRAKE_BIN", "HandBrakeCLI")
FILE_UID = int(os.environ.get("FILE_UID", "0"))
FILE_GID = int(os.environ.get("FILE_GID", "0"))
LIBRARY_RW = os.environ.get("LIBRARY_RW", "/library").rstrip("/")
ORIGINALS_NAME = os.environ.get("ORIGINALS_DIR", "_Originales")
# 1 = al sustituir, el original se mueve a _Originales (se puede deshacer).
# 0 = el original se BORRA definitivamente al sustituir (no ocupa espacio).
# compatibilidad: valor inicial; el que manda es el ajuste "keep_originals"
KEEP_ORIGINALS = os.environ.get("KEEP_ORIGINALS", "1") == "1"
# pruebas de conversión: trozo de la mitad del vídeo que se guarda en
# OUTPUT_ROOT/pruebas (no entra en la cola ni toca la biblioteca)
PRUEBAS_DIR = "pruebas"
TEST_SECONDS = 20
TEST_PARTS = 3


def jf_url():
    return (cfg.get("jellyfin_url") or "").rstrip("/")


def jf_key():
    return (cfg.get("jellyfin_key") or "").strip()


def jf_pause():
    return bool(cfg.get("jellyfin_pause"))


def px_url():
    return (cfg.get("plex_url") or "").rstrip("/")


def px_token():
    return (cfg.get("plex_token") or "").strip()


def emby_url():
    """URL de Emby sin la barra final ni el «/emby» de la API (se admite con él)."""
    url = (cfg.get("emby_url") or "").strip().rstrip("/")
    return url[:-len("/emby")] if url.lower().endswith("/emby") else url


def emby_key():
    return (cfg.get("emby_key") or "").strip()


def media_names():
    """Servidores multimedia que se vigilan, para los textos ("Jellyfin", "Plex"…)."""
    nombres = []
    if emby_url() and emby_key():
        nombres.append("Emby")
    if px_url() and px_token():
        nombres.append("Plex")
    if jf_url() and jf_key() or not nombres:
        nombres.insert(0, "Jellyfin")   # sin API de Jellyfin se mira /proc igualmente
    return "/".join(nombres)


def pause_nodes():
    """Máquinas que se pausan cuando Jellyfin/Emby/Plex transcodifica. Vacío = todas."""
    raw = (cfg.get("pause_nodes") or "").replace("\n", ",")
    return [n.strip() for n in raw.split(",") if n.strip()]


def pause_hits(worker):
    """¿La pausa por transcodificación afecta a esta máquina?

    Por defecto, a todas. Si en Ajustes se eligen máquinas concretas (p. ej. la
    que comparte equipo con Jellyfin, Emby o Plex), solo a esas: el resto sigue
    convirtiendo aunque alguien esté viendo algo transcodificado.
    """
    nodos = pause_nodes()
    return not nodos or (worker or LOCAL_WORKER) in nodos


def jf_pause_audio():
    return bool(cfg.get("jellyfin_pause_audio"))


def jf_action():
    return cfg.get("jellyfin_action") or "suspend"


def keep_originals():
    try:
        return bool(cfg.get("keep_originals"))
    except Exception:  # noqa: BLE001
        return KEEP_ORIGINALS


# ------------------------------------------------------------ coste eléctrico
def watts_map(raw=None):
    """Vatios por máquina desde los ajustes («local=45», una línea por máquina)."""
    if raw is None:
        try:
            raw = cfg.get("worker_watts") or ""
        except Exception:  # noqa: BLE001
            raw = ""
    out = {}
    for ln in str(raw).splitlines():
        if "=" not in ln:
            continue
        nombre, _, vatios = ln.partition("=")
        nombre = nombre.strip()
        try:
            w = float(vatios.strip().replace(",", "."))
        except ValueError:
            continue
        if nombre and w > 0:
            out[nombre] = w
    return out


SLOTS_MAX = 16


def worker_slots(worker, raw=None):
    """Cuántas conversiones a la vez hace esa máquina (Ajustes, «agente=2»).

    Vale para los agentes y para este servidor («local=2»).
    """
    worker = worker or LOCAL_WORKER
    if raw is None:
        try:
            raw = cfg.get("worker_slots") or ""
        except Exception:  # noqa: BLE001
            raw = ""
    for ln in str(raw).splitlines():
        nombre, _, n = ln.partition("=")
        if nombre.strip() == worker:
            try:
                return max(1, min(SLOTS_MAX, int(n.strip())))
            except ValueError:
                return 1
    return 1


def tests_while_encoding():
    """¿Se pueden lanzar pruebas de conversión mientras la máquina convierte?"""
    try:
        return bool(cfg.get("tests_while_encoding"))
    except Exception:  # noqa: BLE001
        return False


def pause_encode_on_test():
    """¿Se pausa la conversión en marcha mientras dura una prueba?"""
    try:
        return bool(cfg.get("pause_encode_on_test"))
    except Exception:  # noqa: BLE001
        return False


def auto_replace_on():
    """¿Sustituir el original automáticamente al terminar una conversión?"""
    try:
        return bool(cfg.get("auto_replace"))
    except Exception:  # noqa: BLE001
        return False


def auto_replace_ssim_min():
    """SSIM mínimo para que la autosustitución sustituya (si es menor, no)."""
    try:
        v = float(cfg.get("auto_replace_ssim") if cfg.get("auto_replace_ssim") is not None else 0.98)
    except Exception:  # noqa: BLE001
        v = 0.98
    return max(0.0, min(1.0, v))


def worker_cap(version):
    """Cuántas a la vez admite un agente según su versión: los anteriores a
    la 4 van de una en una; 4 y 5 tenían el tope en 8."""
    try:
        v = int(version or 0)
    except (TypeError, ValueError):
        v = 0
    return SLOTS_MAX if v >= 6 else (8 if v >= 4 else 1)


def price_kwh():
    try:
        return float(cfg.get("price_kwh") or 0)
    except (TypeError, ValueError):
        return 0.0


def cost_for(seconds, worker, watts=None, kwh=None):
    """Coste eléctrico de convertir durante `seconds` en esa máquina.

    Sin vatios de esa máquina o sin precio configurado devuelve None: no se
    inventa una cifra (igual que con las estimaciones de tiempo y peso).
    """
    if not seconds or seconds <= 0:
        return None
    if kwh is None:
        kwh = price_kwh()
    if not kwh:
        return None
    if watts is None:
        watts = watts_map().get(worker or "local")
    if not watts:
        return None
    # con varias conversiones a la vez el consumo de la máquina se reparte
    # entre ellas (aproximado: si va una sola, se queda corto)
    watts = float(watts) / worker_slots(worker or "local")
    return float(seconds) / 3600.0 * watts / 1000.0 * float(kwh)

HOST_PROC = os.environ.get("HOST_PROC", "/host/proc")
# los valores efectivos viven en los ajustes (settings.py); estas variables de
# entorno solo se usan como valor inicial
# suspend = congela HandBrakeCLI con SIGSTOP (conserva el progreso)
# requeue = devuelve el trabajo a la cola (pierde lo avanzado)

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
BASE_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")


# Telegram y la URL pública se pueden poner en Ajustes; las variables de entorno
# de arriba quedan como valor inicial (lo de la web manda si no está vacío).
def tg_token():
    return (cfg.get("telegram_token") or TG_TOKEN or "").strip()


def tg_chat():
    return str(cfg.get("telegram_chat") or TG_CHAT or "").strip()


def base_url():
    return (cfg.get("public_url") or BASE_URL or "").rstrip("/")


# estado general de este servidor (hilos, sustitución en curso, cartel de pausa…)
_state = {}
_lock = threading.Lock()
# Conversiones en marcha en ESTE servidor: job_id -> {pid, stop, suspended,
# manual, paused, pause_since, paused_total, jf_interrupt}. Antes había un solo
# hueco (iba dentro de _state) y por eso este servidor convertía de una en una.
_local = {}


def _lget(job_id, key, default=None):
    with _lock:
        st = _local.get(job_id)
        return st.get(key, default) if st else default


def _lset(job_id, **kw):
    with _lock:
        st = _local.get(job_id)
        if st is not None:
            st.update(kw)


def local_running():
    """Ids de los trabajos que convierte ahora este servidor."""
    with _lock:
        return sorted(_local)


def _register_local(job, pid, token=None):
    """Apunta un trabajo local recién lanzado (o reenganchado tras reiniciar)."""
    token = token if token is not None else object()
    suspended = _pid_suspended(pid) if pid else False
    # Si el proceso está congelado hay que saber por qué: una pausa manual se
    # queda (la pidió el usuario), una de Jellyfin se reanuda sola en cuanto
    # Jellyfin deja de transcodificar. Antes se daba siempre por manual y un
    # reinicio de la app durante una pausa de Jellyfin dejaba la conversión
    # congelada para siempre.
    manual = bool(job.get("pause_manual")) and suspended
    with _lock:
        _local[job["id"]] = {
            "pid": pid, "stop": False, "suspended": suspended, "manual": manual,
            "paused": _recover_pause_text(job, suspended),
            "paused_total": float(job.get("paused_sec") or 0.0),
            "pause_since": (float(job.get("pause_since") or time.time()) if suspended else None),
            "jf_interrupt": False, "token": token,
        }
    return suspended, manual


def _set(**kw):
    with _lock:
        _state.update(kw)
_presets_cache = {"mtime": None, "data": []}
# perfiles importados desde la web: se guardan aparte y se fusionan con el
# presets.json de la GUI en un fichero temporal que es el que usa HandBrakeCLI
IMPORT_FILE = os.environ.get("PRESETS_IMPORT_FILE", "/data/presets-import.json")
MERGED_FILE = os.environ.get("PRESETS_MERGED_FILE", "/data/presets-merged.json")
_merge_cache = {"key": None}

RE_PROGRESS = re.compile(r"([\d.]+)\s*%")
RE_FPS = re.compile(r"([\d.]+)\s*fps")
RE_ETA = re.compile(r"ETA\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)s")


# ---------------------------------------------------------------- sistema
def _proc_age(pid):
    """Segundos desde que arrancó el proceso (field 22 de /proc/PID/stat)."""
    try:
        with open(os.path.join(HOST_PROC, pid, "stat"), "rb") as fh:
            stat = fh.read()
        rest = stat.rsplit(b")", 1)[1].split()
        starttime = int(rest[19])
        with open(os.path.join(HOST_PROC, "uptime"), "r") as fh:
            uptime = float(fh.read().split()[0])
        return uptime - starttime / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError):
        return None


def jellyfin_sessions():
    """Sesiones activas de Jellyfin vía API. None si no hay API configurada o falla."""
    url, key = jf_url(), jf_key()
    if not (url and key):
        return None
    data = None
    for headers in (
        {"Authorization": f'MediaBrowser Token="{key}"', "Accept": "application/json"},
        {"X-Emby-Token": key, "Accept": "application/json"},
    ):
        try:
            req = urllib.request.Request(f"{url}/Sessions", headers=headers)
            with urllib.request.urlopen(req, timeout=8) as fh:
                data = json.loads(fh.read() or b"[]")
            break
        except Exception:  # noqa: BLE001
            continue
    if data is None:
        return None
    return _mb_sessions(data)


def _mb_sessions(data):
    """Sesiones con algo en reproducción de la respuesta de /Sessions.

    Vale para Jellyfin y para Emby: vienen del mismo proyecto y contestan con
    los mismos campos.
    """
    out = []
    for s in data if isinstance(data, list) else []:
        np = s.get("NowPlayingItem") or {}
        if not np:
            continue
        ti = s.get("TranscodingInfo") or {}
        # IsVideoDirect/IsAudioDirect: True = copia sin recomprimir
        v_dir = ti.get("IsVideoDirect")
        a_dir = ti.get("IsAudioDirect")
        out.append({
            "user": s.get("UserName") or "",
            "device": s.get("DeviceName") or "",
            "client": s.get("Client") or "",
            "title": np.get("Name") or np.get("SeriesName") or "",
            "series": np.get("SeriesName") or "",
            "type": np.get("Type") or "",
            "position": (s.get("PlayState") or {}).get("PositionTicks") or 0,
            "paused": bool((s.get("PlayState") or {}).get("IsPaused")),
            "transcoding": bool(ti),
            "video_transcode": bool(ti) and not bool(v_dir),
            "audio_transcode": bool(ti) and not bool(a_dir),
            "video_codec": ti.get("VideoCodec"),
            "audio_codec": ti.get("AudioCodec"),
            # Jellyfin lo da en un campo; Emby, por separado al codificar y decodificar
            "hw": (ti.get("HardwareAccelerationType") or ti.get("VideoEncoderHwAccel")
                   or ti.get("VideoDecoderHwAccel") or None),
        })
    return out


def emby_sessions():
    """Sesiones activas de Emby vía API. None si no hay API configurada o falla.

    Mismo formato que jellyfin_sessions(). La API de Emby cuelga de /emby y
    acepta la clave en X-Emby-Token.
    """
    url, key = emby_url(), emby_key()
    if not (url and key):
        return None
    try:
        req = urllib.request.Request(f"{url}/emby/Sessions", headers={
            "X-Emby-Token": key, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as fh:
            data = json.loads(fh.read() or b"[]")
    except Exception:  # noqa: BLE001
        return None
    return [dict(s, server="Emby") for s in _mb_sessions(data)]


def plex_sessions():
    """Sesiones activas de Plex vía API. None si no hay API configurada o falla.

    Mismo formato que jellyfin_sessions(). En Plex hay TranscodeSession también
    cuando solo se remuxa (direct stream): lo que cuenta es videoDecision /
    audioDecision == "transcode".
    """
    url, token = px_url(), px_token()
    if not (url and token):
        return None
    try:
        req = urllib.request.Request(f"{url}/status/sessions", headers={
            "X-Plex-Token": token, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=8) as fh:
            data = json.loads(fh.read() or b"{}")
    except Exception:  # noqa: BLE001
        return None
    out = []
    for m in ((data.get("MediaContainer") or {}).get("Metadata") or []):
        ts = m.get("TranscodeSession") or {}
        player = m.get("Player") or {}
        v_tr = (ts.get("videoDecision") or "").lower() == "transcode"
        a_tr = (ts.get("audioDecision") or "").lower() == "transcode"
        hw = None
        if ts.get("transcodeHwEncoding") or ts.get("transcodeHwDecoding"):
            hw = ts.get("transcodeHwEncoding") or ts.get("transcodeHwDecoding")
        out.append({
            "server": "Plex",
            "user": (m.get("User") or {}).get("title") or "",
            "device": player.get("title") or player.get("device") or "",
            "client": player.get("product") or "",
            "title": m.get("title") or m.get("grandparentTitle") or "",
            "series": m.get("grandparentTitle") or "",
            "type": m.get("type") or "",
            "position": m.get("viewOffset") or 0,
            "paused": (player.get("state") or "") == "paused",
            "transcoding": v_tr or a_tr,
            "video_transcode": v_tr,
            "audio_transcode": a_tr,
            "video_codec": ts.get("videoCodec"),
            "audio_codec": ts.get("audioCodec"),
            "hw": hw,
        })
    return out


def _media_dir(root, rel):
    """Carpeta del fichero tal y como la ve Jellyfin/Plex (su ruta de la biblioteca)."""
    base = (root or LIBRARY_ROOT).rstrip("/")
    d = os.path.dirname(rel.strip("/"))
    return f"{base}/{d}" if d else base


def jellyfin_refresh(rels):
    """Pide a Jellyfin que revise las carpetas de esos ficheros. (ok, detalle)."""
    url, key = jf_url(), jf_key()
    if not (url and key):
        return None, "sin API"
    dirs = sorted({_media_dir(cfg.get("jellyfin_path"), r) for r in rels})
    body = json.dumps({"Updates": [{"Path": d, "UpdateType": "Modified"} for d in dirs]}).encode()
    try:
        req = urllib.request.Request(
            f"{url}/Library/Media/Updated", data=body, method="POST",
            headers={"Authorization": f'MediaBrowser Token="{key}"',
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    return True, ", ".join(dirs)


# ------------------------------------------------- visionado al sustituir
# Al sustituir un original, si el fichero cambia de ruta (p. ej. .avi/.mp4 →
# .mkv, que es lo que sale de HandBrake) Jellyfin borra el ítem viejo y crea
# uno nuevo: otro id, y el estado de visto/en curso de cada usuario se pierde
# (o solo vuelve si Jellyfin logra reengancharlo por TMDb/IMDb). Aquí se apunta
# antes lo que tenía cada usuario y se devuelve al ítem nuevo después.
# Con la misma ruta el id no cambia y Jellyfin conserva los datos; se comprueba
# igualmente y solo se reescribe lo que se haya quedado vacío.
def _jf_api(method, path, body=None, timeout=15):
    """Llamada a la API de Jellyfin con la clave guardada. None si falla."""
    url, key = jf_url(), jf_key()
    if not (url and key):
        return None
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url + path, method=method, data=data,
        headers={"Authorization": f'MediaBrowser Token="{key}"',
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as fh:
            raw = fh.read()
        return json.loads(raw) if raw else {}
    except Exception as e:  # noqa: BLE001
        print(f"[jellyfin] {method} {path}: {type(e).__name__}: {e}", flush=True)
        return None


def _jf_items():
    """Películas y episodios con su Path, o [] si falla la API."""
    q = urllib.parse.urlencode({
        "Recursive": "true", "IncludeItemTypes": "Movie,Episode,Video",
        "Fields": "Path", "EnableImages": "false", "Limit": "20000"})
    return (_jf_api("GET", "/Items?" + q) or {}).get("Items") or []


def _jf_item_for(rel):
    """Ítem de Jellyfin que corresponde a `rel` (ruta relativa a la biblioteca):
    se cruza por el final del Path, así no hace falta configurar la ruta que
    Jellyfin ve (puede ser /Videos y aquí /media)."""
    sufijo = "/" + rel.lstrip("/")
    return next((x for x in _jf_items() if (x.get("Path") or "").endswith(sufijo)), None)


def jellyfin_watch_snapshot(rel):
    """Lo que tenía visto / a medias cada usuario en el ítem de `rel`, antes de
    sustituirlo. None si no hay Jellyfin, no se encuentra el ítem o nadie tiene
    datos (así no se toca nada)."""
    if not (jf_url() and jf_key()):
        return None
    it = _jf_item_for(rel)
    if not it:
        return None
    datos = {}
    for us in _jf_api("GET", "/Users") or []:
        d = _jf_api("GET", f"/Users/{us['Id']}/Items/{it['Id']}")
        ud = (d or {}).get("UserData") or {}
        if ud.get("Played") or ud.get("PlaybackPositionTicks") or \
                ud.get("PlayCount") or ud.get("IsFavorite"):
            datos[us["Id"]] = {k: ud.get(k) for k in (
                "Played", "PlayCount", "PlaybackPositionTicks",
                "IsFavorite", "LastPlayedDate")}
    if not datos:
        return None
    return {"item": it["Id"], "path": it.get("Path"), "users": datos}


def _jf_refresh_dir(dirpath):
    """Fuerza el escaneo de la carpeta en Jellyfin (si el vigilante no lo ve)."""
    dirpath = (dirpath or "").rstrip("/")
    if not dirpath:
        return False
    q = urllib.parse.urlencode({
        "Recursive": "true", "IncludeItemTypes": "CollectionFolder,Folder,Series,Season",
        "Fields": "Path", "EnableImages": "false", "Limit": "20000"})
    for it in (_jf_api("GET", "/Items?" + q) or {}).get("Items") or []:
        if (it.get("Path") or "").rstrip("/") == dirpath:
            qs = urllib.parse.urlencode({
                "Recursive": "true", "MetadataRefreshMode": "Default",
                "ImageRefreshMode": "Default", "ReplaceAllImages": "false",
                "ReplaceAllMetadata": "false"})
            _jf_api("POST", f"/Items/{it['Id']}/Refresh?{qs}")
            return True
    return False


def jellyfin_restore_watch(snap, rel_new, wait=60.0):
    """Devuelve a cada usuario lo que tenía visto / en curso en el ítem antiguo.

    Espera a que Jellyfin indexe la ruta nueva (refrescando la carpeta si no lo
    hace solo), y para cada usuario que tuviera datos le deja en el ítem nuevo
    los mismos valores. Si el ítem ya los conserva (misma ruta, o Jellyfin los
    reenganchó), no se toca nada. Se llama en segundo plano."""
    if not snap or not (jf_url() and jf_key()):
        return None
    fin = time.time() + wait
    nuevo, refrescado = None, False
    while True:
        nuevo = _jf_item_for(rel_new)
        if nuevo:
            break
        if time.time() >= fin:
            break
        if not refrescado:
            refrescado = True
            _jf_refresh_dir(os.path.dirname(snap.get("path") or ""))
        time.sleep(2)
    if not nuevo:
        print(f"[jellyfin] visión: no aparece el ítem de {rel_new}", flush=True)
        return {"ok": False, "error": "no item", "applied": 0, "failed": []}
    aplicados, fallidos = [], []
    for uid, ud in snap["users"].items():
        d = _jf_api("GET", f"/Users/{uid}/Items/{nuevo['Id']}")
        cur = (d or {}).get("UserData") or {}
        if cur.get("Played") or cur.get("PlaybackPositionTicks") or (cur.get("PlayCount") or 0) > 0:
            continue                       # ya lo tiene: no se pisa
        body = {k: ud.get(k) for k in ("Played", "PlayCount",
                                       "PlaybackPositionTicks", "IsFavorite")}
        if ud.get("LastPlayedDate"):
            body["LastPlayedDate"] = ud["LastPlayedDate"]
        r = _jf_api("POST", f"/UserItems/{nuevo['Id']}/UserData?" +
                    urllib.parse.urlencode({"userId": uid}), body)
        (aplicados if r is not None else fallidos).append(uid)
    print(f"[jellyfin] visión: {os.path.basename(rel_new)} — ítem {snap['item'][:8]} → "
          f"{nuevo['Id'][:8]}, devueltos {len(aplicados)} usuario(s), fallos {len(fallidos)}",
          flush=True)
    return {"ok": not fallidos, "applied": len(aplicados), "failed": fallidos,
            "old": snap["item"], "new": nuevo["Id"]}


def plex_refresh(rels):
    """Pide a Plex un escaneo parcial de esas carpetas en su sección. (ok, detalle)."""
    url, token = px_url(), px_token()
    if not (url and token):
        return None, "sin API"
    hdr = {"X-Plex-Token": token, "Accept": "application/json"}
    try:
        req = urllib.request.Request(f"{url}/library/sections", headers=hdr)
        with urllib.request.urlopen(req, timeout=10) as fh:
            data = json.loads(fh.read() or b"{}")
    except Exception as e:  # noqa: BLE001
        return False, f"{type(e).__name__}: {e}"
    secciones = []
    for d in ((data.get("MediaContainer") or {}).get("Directory") or []):
        for loc in d.get("Location") or []:
            secciones.append((str(d.get("key")), (loc.get("path") or "").rstrip("/")))
    hechas, fallos = [], []
    for carpeta in sorted({_media_dir(cfg.get("plex_path"), r) for r in rels}):
        # la sección cuya carpeta contiene el fichero (la más concreta si hay varias)
        cand = [(k, loc) for k, loc in secciones
                if loc and (carpeta == loc or carpeta.startswith(loc + "/"))]
        if not cand:
            fallos.append(f"{carpeta}: ninguna sección de Plex la contiene")
            continue
        key = max(cand, key=lambda c: len(c[1]))[0]
        q = urllib.parse.urlencode({"path": carpeta})
        try:
            req = urllib.request.Request(f"{url}/library/sections/{key}/refresh?{q}", headers=hdr)
            with urllib.request.urlopen(req, timeout=10):
                pass
            hechas.append(carpeta)
        except Exception as e:  # noqa: BLE001
            fallos.append(f"{carpeta}: {type(e).__name__}: {e}")
    if fallos:
        return False, "; ".join(fallos)
    return True, ", ".join(hechas)


def media_refresh(rels):
    """Avisa a Jellyfin y Plex de que esos ficheros han cambiado (tras sustituir o deshacer).

    Sin esto el fichero nuevo no aparece hasta su siguiente escaneo programado (y
    mientras tanto el viejo, que ya no existe, da error al reproducirlo).
    Devuelve {"jellyfin": (ok, detalle), "plex": (ok, detalle)}; None = no configurado.
    """
    rels = [r for r in (rels or []) if r]
    if not rels or not cfg.get("media_refresh"):
        return {}
    res = {"jellyfin": jellyfin_refresh(rels), "plex": plex_refresh(rels)}
    for servidor, (ok, detalle) in res.items():
        if ok is not None:
            print(f"[refresh] {servidor}: {'ok' if ok else 'error'} — {detalle}", flush=True)
    return res


def _media_refresh_async(rels):
    """media_refresh en segundo plano: un servidor lento no debe frenar la sustitución."""
    if rels and cfg.get("media_refresh") and ((jf_url() and jf_key()) or (px_url() and px_token())):
        threading.Thread(target=media_refresh, args=(list(rels),), daemon=True,
                         name="codec-forge-refresh").start()


def _heavy_reason(sessions):
    """(transcodificando, motivo) de una lista de sesiones de Jellyfin, Emby o Plex."""
    heavy = [s for s in sessions
             if s["video_transcode"] or (jf_pause_audio() and s["audio_transcode"])]
    if not heavy:
        return False, None
    s = heavy[0]
    who = s["user"] or s["device"] or "alguien"
    kind = "vídeo" if s["video_transcode"] else "solo audio"
    extra = f" ({s['device']})" if s["device"] and s["user"] else ""
    donde = f"{s['server']}: " if s.get("server") in ("Emby", "Plex") else ""
    return True, f"{donde}{who} está viendo «{s['title'][:60]}»{extra} · transcode de {kind}"


def _evaluate_jellyfin():
    """Una sola consulta: estado + sesiones activas de Jellyfin y, si están, de Emby y Plex.

    Se les pregunta a la vez: uno apagado tarda segundos en dar error y no debe
    retrasar a los demás.
    """
    with ThreadPoolExecutor(max_workers=3) as pool:
        jf, emby, plex = [pool.submit(f) for f in (jellyfin_sessions, emby_sessions,
                                                   plex_sessions)]
    sessions = jf.result()
    if sessions is None:
        busy, why = jellyfin_transcoding()
        st = {"busy": busy, "why": why, "method": "proc", "sessions": None}
    else:
        for s in sessions:
            s.setdefault("server", "Jellyfin")
        busy, why = _heavy_reason(sessions)
        st = {"busy": busy, "why": why, "method": "api", "sessions": sessions}
    for nombre, otras in (("emby", emby.result()), ("plex", plex.result())):
        if otras is None:
            continue
        o_busy, o_why = _heavy_reason(otras)
        st["sessions"] = (st["sessions"] or []) + otras
        st["method"] = f'{st["method"]}+{nombre}'
        if o_busy and not st["busy"]:
            st["busy"], st["why"] = True, o_why
    return st


def jellyfin_transcode_state():
    """(transcodificando, motivo, método). API si está configurada; si no, /proc."""
    st = _evaluate_jellyfin()
    return st["busy"], st["why"], st["method"]


def jellyfin_transcoding():
    """¿Hay un ffmpeg de Jellyfin transcodificando? (lee /host/proc en solo lectura)."""
    if not os.path.isdir(HOST_PROC):
        return False, None
    try:
        pids = os.listdir(HOST_PROC)
    except OSError:
        return False, None
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(HOST_PROC, pid, "cmdline"), "rb") as fh:
                raw = fh.read(4096)
        except OSError:
            continue
        if b"jellyfin-ffmpeg" not in raw:
            continue
        argv0 = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
        if not argv0.endswith("/jellyfin-ffmpeg/ffmpeg"):
            continue  # el propio servidor jellyfin lleva esa ruta en --ffmpeg=
        age = _proc_age(pid)
        if age is not None and age < 8:
            continue  # sondeos de metadatos recién lanzados
        return True, f"pid {pid}"
    return False, None


def _nice(cmd):
    pre = []
    if shutil.which("ionice"):
        pre += ["ionice", "-c", "3"]
    if shutil.which("nice"):
        pre = ["nice", "-n", "19"] + pre
    return pre + cmd


# ------------------------------------------------- proceso desacoplado
# HandBrakeCLI se lanza como sesión propia (setsid) con la salida a un fichero,
# así el encode sobrevive a que la app se reinicie o se actualice el código:
# solo se pierde si se recrea el contenedor entero.
LOGS_DIR = os.environ.get("LOGS_DIR", "/data/logs")


def _job_files(job_id):
    d = LOGS_DIR
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        pass
    return (os.path.join(d, "job-%d.log" % job_id),
            os.path.join(d, "job-%d.exit" % job_id),
            os.path.join(d, "job-%d.sh" % job_id))


def _cancel_flag(job_id):
    """Marca de cancelación: sobrevive a reinicios de la app (igual que el log)."""
    return os.path.join(LOGS_DIR, "job-%d.canceled" % job_id)


def _pid_alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def _signal_group(pid, sig):
    """Señal a todo el grupo del trabajo (HandBrake es líder de su propia sesión)."""
    if not pid:
        return False
    try:
        os.killpg(int(pid), sig)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        try:
            os.kill(int(pid), sig)
            return True
        except OSError:
            return False


def _pid_matches_job(pid, job_id):
    """True si ese PID es de verdad el envoltorio de este trabajo."""
    script = _job_files(job_id)[2]
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as fh:
            argv = [p.decode("utf-8", "replace") for p in fh.read().split(b"\0") if p]
    except (OSError, TypeError, ValueError):
        return False
    return len(argv) >= 2 and argv[1] == script and argv[0].endswith("sh")


def _find_pid(job_id):
    """PID vivo del trabajo, buscando por su script en /proc (sobrevive a reinicios)."""
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    for name in names:
        if name.isdigit() and _pid_matches_job(name, job_id):
            return int(name)
    return None



def _tg_call(method, params, chat=None, token=None, timeout=15, _retry=False):
    """Llama a la API del bot. Devuelve (resultado, error)."""
    tok = (token or tg_token()).strip()
    cid = (chat or tg_chat()).strip()
    if not (tok and cid):
        return None, _T("sin token o sin chat configurado", "no token or chat configured")
    datos = dict(params)
    datos.setdefault("chat_id", cid)
    try:
        data = urllib.parse.urlencode(datos).encode()
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{tok}/{method}", data=data, timeout=timeout
        ) as fh:
            resp = json.loads(fh.read() or b"{}")
        if resp.get("ok"):
            return resp.get("result"), None
        return None, str(resp.get("description") or resp)[:200]
    except urllib.error.HTTPError as e:
        body = (e.read() or b"").decode("utf-8", "replace")
        try:
            info = json.loads(body)
            desc = info.get("description", body)
        except json.JSONDecodeError:
            info, desc = {}, body
        # demasiados mensajes seguidos: Telegram dice cuánto esperar. Si es
        # poco se reintenta una vez; si es mucho, no se bloquea la conversión
        espera = (info.get("parameters") or {}).get("retry_after") if isinstance(info, dict) else None
        if e.code == 429 and not _retry and isinstance(espera, (int, float)) and espera <= 10:
            time.sleep(float(espera) + 0.5)
            return _tg_call(method, params, chat=chat, token=token, timeout=timeout, _retry=True)
        return None, f"HTTP {e.code}: {desc}"[:200]
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"[:200]


def notify(text, chat=None, token=None):
    """Manda un mensaje por Telegram. Devuelve (ok, detalle)."""
    res, err = _tg_call("sendMessage", {
        "text": text[:3800], "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }, chat=chat, token=token)
    return (res is not None), err


def notify_msg(text, reply_markup=None):
    """Como notify() pero devuelve (message_id, error) para poder editarlo.

    `reply_markup` es el teclado de botones (dict), opcional.
    """
    params = {"text": text[:3800], "parse_mode": "HTML",
              "disable_web_page_preview": "true"}
    if reply_markup is not None:
        params["reply_markup"] = json.dumps(reply_markup)
    res, err = _tg_call("sendMessage", params)
    return ((res or {}).get("message_id"), err)


def edit_msg(message_id, text, reply_markup=None):
    """Cambia el texto de un mensaje ya enviado (editMessageText).

    `reply_markup` es el teclado de botones (dict) o None para quitarlo.
    """
    params = {
        "message_id": int(message_id), "text": text[:4000],
        "parse_mode": "HTML", "disable_web_page_preview": "true",
    }
    if reply_markup is not None:
        params["reply_markup"] = json.dumps(reply_markup)
    res, err = _tg_call("editMessageText", params)
    return (res is not None), err


def notify_check():
    """Valida token/chat: getMe + mensaje de prueba."""
    out = {"configured": bool(tg_token() and tg_chat()), "chat": tg_chat() or None}
    if not tg_token():
        out["error"] = _T("falta el token", "the token is missing")
        return out
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{tg_token()}/getMe", timeout=15
        ) as fh:
            me = json.loads(fh.read() or b"{}")
        out["bot"] = (me.get("result") or {}).get("username")
        out["bot_name"] = (me.get("result") or {}).get("first_name")
    except Exception as e:  # noqa: BLE001
        out["error"] = f"token inválido o sin red: {type(e).__name__}"
        return out
    ok, err = notify(_T("🔔 <b>Prueba de notificación</b>\nCodec Forge usará este bot para avisarte.",
                        "🔔 <b>Notification test</b>\nCodec Forge will use this bot to message you."))
    out["sent"] = ok
    out["detail"] = err
    return out


# ---------------------------------------------------------------- presets
PAIR_RATIO = {
    ("h264", "av1"): 0.55, ("h265", "av1"): 0.70, ("av1", "av1"): 1.00,
    ("h264", "hevc"): 0.65, ("h265", "hevc"): 0.90, ("av1", "hevc"): 1.05,
}


def ratio_for(codec, target, base, ratios=None):
    """Ratio tamaño salida/original según el codec de origen.

    Manda la medida de ESE codec de origen si la hay (las pruebas de velocidad
    pueden medir H.264 y H.265 por separado); si no, `base` —la medida del
    perfil— para h264 y desconocido, y la tabla PAIR_RATIO para el resto.
    Sin ninguna medida de referencia devuelve None: no se inventa un número.
    """
    codec = codec or "desconocido"
    ratios = ratios or {}
    if ratios.get(codec):
        return ratios[codec]
    if base is None:
        return None
    if codec in ("h264", "desconocido"):
        return base
    return PAIR_RATIO.get((codec, target))


def estimated_saving(codec, target, base, ratios=None):
    """% de ahorro esperado (negativo si la salida crecería), o None."""
    ratio = ratio_for(codec, target, base, ratios)
    return None if ratio is None else round((1 - ratio) * 100, 1)


def _encoder_codec(enc):
    """Codec de vídeo de salida de un codificador de HandBrake."""
    e = (enc or "").lower()
    if "av1" in e:
        return "av1"
    if "265" in e or "hevc" in e:
        return "hevc"
    if "264" in e:
        return "h264"
    if "vp9" in e:
        return "vp9"
    return None


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None


_imported_cache = {"key": None, "data": []}


def imported_nodes():
    """Perfiles importados (nodos hoja tal cual vienen de HandBrake)."""
    try:
        st = os.stat(IMPORT_FILE)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    if _imported_cache["key"] == key:
        return copy.deepcopy(_imported_cache["data"])
    nodos = _imported_nodes_read()
    _imported_cache.update(key=key, data=copy.deepcopy(nodos))
    return nodos


def _imported_nodes_read():
    d = _read_json(IMPORT_FILE)
    if isinstance(d, list):
        lst = d
    elif isinstance(d, dict):
        lst = d.get("PresetList") or []
    else:
        lst = []
    return [p for p in lst if isinstance(p, dict) and p.get("PresetName")]


def _write_merged():
    """presets.json de la GUI + carpeta "Importados" → fichero que usa HandBrakeCLI."""
    base = _read_json(PRESETS_FILE)
    if isinstance(base, list):
        base = {"PresetList": base}
    if not isinstance(base, dict):
        base = {"PresetList": []}
    out = dict(base)
    def _for_hb(nodo):
        # HandBrake no conoce AudioTrackSelectionMode: se queda solo para la app
        n = copy.deepcopy(nodo)
        n.pop("AudioTrackSelectionMode", None)
        if (n.get("AudioTrackSelectionBehavior") or "first").lower() not in ("first", "all", "none"):
            n["AudioTrackSelectionBehavior"] = "first"
        return n

    node = {"PresetName": "Importados", "Folder": True, "Type": "Misc",
            "ChildrenArray": [_for_hb(x) for x in imported_nodes()]}
    out["PresetList"] = list(base.get("PresetList") or []) + [node]
    tmp = MERGED_FILE + ".tmp"
    os.makedirs(os.path.dirname(MERGED_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, MERGED_FILE)


def presets_path():
    """Fichero de perfiles efectivo: el de la GUI, o el fusionado si hay importados."""
    if not os.path.exists(IMPORT_FILE) or not imported_nodes():
        return PRESETS_FILE
    try:
        key = (os.path.getmtime(PRESETS_FILE), os.path.getmtime(IMPORT_FILE))
    except OSError:
        return PRESETS_FILE
    if _merge_cache["key"] != key or not os.path.exists(MERGED_FILE):
        _write_merged()
        _merge_cache["key"] = key
    return MERGED_FILE


def import_presets(payload, replace=False):
    """Importa perfiles de HandBrake. Acepta el JSON exportado entero, un perfil
    suelto o una lista. Devuelve un resumen."""
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as e:
            return None, _T(f"el fichero no es JSON válido: {e}", f"not valid JSON: {e}")
    if isinstance(payload, list):
        nodes = payload
    elif isinstance(payload, dict):
        nodes = payload.get("PresetList") if "PresetList" in payload else [payload]
    else:
        return None, _T("formato no reconocido", "unknown format")

    def leaves(node, out):
        for p in node or []:
            if not isinstance(p, dict):
                continue
            if p.get("Folder"):
                leaves(p.get("ChildrenArray"), out)
            else:
                out.append(p)
        return out

    incoming = leaves(nodes, [])
    if not incoming:
        return None, _T("no hay perfiles en el fichero", "no profiles in the file")

    if replace:
        # «sustituir» tira los importados que no vengan en el fichero: si la
        # cola usa alguno de esos, no
        uso = presets_in_use(keep=[p.get("PresetName") for p in incoming])
        if uso:
            return None, _in_use_error(uso)
    existing = [] if replace else imported_nodes()
    by_name = {p.get("PresetName"): p for p in existing}
    preexisting = set(by_name)
    # nombres ya usados por los perfiles de la GUI (HandBrake -Z busca por nombre)
    gui_names = set()
    for p in load_presets():
        if p["folder"] == "Importados":
            continue
        gui_names.add(p["name"])

    added = updated = 0
    skipped = []
    for p in incoming:
        name = str(p.get("PresetName") or "").strip()
        if not name or not p.get("VideoEncoder"):
            skipped.append(f"{name or '?'} (sin nombre o sin codificador)")
            continue
        if name in by_name:
            # repetido dentro del mismo fichero: gana el último, sin contarlo dos veces
            if name in preexisting:
                updated += 1
            by_name[name] = p
            continue
        if name in gui_names:
            name = f"{name} (importado)"
            p["PresetName"] = name
        base = name
        n = 1
        while name in by_name:
            name = f"{base} ({n})"
            n += 1
        p["PresetName"] = name
        by_name[name] = p
        added += 1

    out = {"VersionMajor": 1, "VersionMinor": 0, "VersionMicro": 0,
           "PresetList": list(by_name.values())}
    tmp = IMPORT_FILE + ".tmp"
    os.makedirs(os.path.dirname(IMPORT_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, IMPORT_FILE)
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None
    return {"added": added, "updated": updated, "skipped": skipped,
            "total": len(by_name)}, None


def _walk_preset_paths(nodes, path=None):
    """(ruta completa, nodo hoja) de cada perfil del árbol."""
    path = path or []
    for p in nodes or []:
        if not isinstance(p, dict):
            continue
        nombre = p.get("PresetName") or ""
        if p.get("Folder"):
            yield from _walk_preset_paths(p.get("ChildrenArray") or [], path + [nombre])
        else:
            yield "/".join(path + [nombre]), p


# velocidades que admite HandBrake, por familia de codificador. Lista vacía =
# texto libre (un codificador que no conocemos).
SPEED_CHOICES = {
    "svt_av1": [str(i) for i in range(14)],      # 0 = mejor/más lento · 13 = peor/rápido
    "x26x": ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium",
             "slow", "slower", "veryslow", "placebo"],
    "nvenc": ["fastest", "faster", "fast", "medium", "slow", "slower", "slowest"],
    "qsv": ["speed", "balanced", "quality"],
    "vce": ["speed", "balanced", "quality"],
    "vt": ["speed", "balanced", "quality"],
    "mf": ["speed", "balanced", "quality"],
    "vp": [str(i) for i in range(6)],
}


def enc_family(encoder):
    """Familia del codificador con los nombres de HandBrake (`nvenc_h265`, `qsv_av1`…).

    Ojo: el prefijo es la parte que dice la familia (`nvenc_av1`, no
    `av1_nvenc`); buscar el sufijo deja los perfiles de tarjeta sin rango ni
    velocidades.
    """
    enc = (encoder or "").lower()
    # HandBrake usa prefijo (nvenc_h265); se acepta también el sufijo
    # (h264_nvenc) porque es como lo llaman otras herramientas
    if enc.startswith("nvenc_") or enc.endswith("_nvenc"):
        return "nvenc"
    if enc.startswith("qsv_") or enc.endswith("_qsv"):
        return "qsv"
    if enc.startswith(("vce_", "vcn_")) or enc.endswith(("_vce", "_vcn")):
        return "vce"
    if enc.startswith("vt_") or enc.endswith("videotoolbox"):
        return "vt"
    if enc.startswith("mf_"):
        return "mf"
    if enc.startswith("svt_av1") or enc.startswith("av1"):
        return "svt_av1"
    if enc.startswith(("x264", "x265")):
        return "x26x"
    if enc.startswith(("vp8", "vp9")):
        return "vp"
    return ""


def speed_choices(encoder):
    """Valores válidos de `VideoPreset` para ese codificador."""
    return SPEED_CHOICES.get(enc_family(encoder), [])


def quality_range(encoder):
    """Rango de calidad que admite HandBrake con ese codificador: (mínimo, máximo).

    Menor = mejor calidad y fichero más grande. Cada familia usa su escala:
    x264/x265, NVENC, QSV y VCE(H.26x) llegan a 51; SVT-AV1 y VP8/VP9 a 63; el
    VCN AV1 de AMD va de 0 a 255 (su preset de fábrica usa 120) y VideoToolbox
    de 0 a 100. Un codificador desconocido se deja en 0-63.
    """
    fam = enc_family(encoder)
    if fam == "vce" and "av1" in (encoder or "").lower():
        return 0.0, 255.0
    if fam == "vt":
        return 0.0, 100.0
    if fam in ("svt_av1", "vp"):
        return 0.0, 63.0
    if fam in ("x26x", "nvenc", "qsv", "vce"):
        return 0.0, 51.0
    return 0.0, 63.0


def quality_name(encoder):
    """Cómo se llama la calidad en ese codificador (para la interfaz)."""
    fam = enc_family(encoder)
    if fam == "nvenc":
        return "CQ"          # constant quality de NVENC
    if fam == "qsv":
        return "ICQ"
    if fam in ("x26x", "svt_av1", "vp"):
        return "CRF"
    return "Calidad"        # QSV/VCE/VideoToolbox no usan "CRF": no se inventa el nombre


def count_preset_stats(full):
    """Muestras guardadas de un perfil (tabla `stats`, por ruta exacta)."""
    if not (full or "").strip():
        return 0
    conn = db.connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM stats WHERE preset_full = ?",
                            (full.strip(),)).fetchone()[0]
    finally:
        conn.close()


def clear_preset_stats(full):
    """Borra las muestras de ESE perfil. Devuelve cuántas se borraron.

    Solo `stats` (tiempos, tamaños y resoluciones medidos): el historial de
    trabajos y los ficheros no se tocan.
    """
    if not (full or "").strip():
        return 0
    conn = db.connect()
    try:
        cur = conn.execute("DELETE FROM stats WHERE preset_full = ?", (full.strip(),))
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


def edit_preset(full, quality=None, speed=None, name=None):
    """Cambia el CRF y/o la velocidad de un perfil y lo guarda.

    `presets.json` de la GUI está montado en solo lectura, así que editar uno
    suyo crea una copia en «Importados» (que es la que usa HandBrake al
    convertir). Un perfil que ya es importado se modifica en su sitio.
    """
    full = (full or "").strip().strip("/")
    if not full:
        return None, _T("sin perfil", "no profile")
    try:
        with open(presets_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None, _T("no se pudo leer el fichero de perfiles", "could not read the profiles file")
    original = None
    for ruta, nodo in _walk_preset_paths(data.get("PresetList") or []):
        if ruta == full:
            original = copy.deepcopy(nodo)
            break
    if original is None:
        return None, _T("no existe ese perfil", "no such profile")

    if quality is not None:
        if original.get("VideoQualityType") not in (None, 2):
            return None, _T("ese perfil usa bitrate, no CRF", "that profile uses bitrate, not CRF")
        try:
            q = float(str(quality).replace(",", "."))
        except (TypeError, ValueError):
            return None, _T("la calidad (CRF) tiene que ser un número", "quality (CRF) must be a number")
        # NaN e infinito también caen aquí: cualquier comparación con NaN es False
        lo, hi = quality_range(original.get("VideoEncoder"))
        if not lo <= q <= hi:
            return None, _T(
                f"la calidad de {original.get('VideoEncoder') or 'este perfil'} va de {lo:g} a {hi:g}",
                f"quality for {original.get('VideoEncoder') or 'this profile'} goes from {lo:g} to {hi:g}")
        original["VideoQualityType"] = 2
        original["VideoQualitySlider"] = round(q, 2)
    if speed is not None and str(speed).strip():
        sp = str(speed).strip()
        validas = speed_choices(original.get("VideoEncoder"))
        if validas and sp not in validas:
            return None, _T(
                f"esa velocidad no vale para {original.get('VideoEncoder')}",
                f"that speed is not valid for {original.get('VideoEncoder')}")
        original["VideoPreset"] = sp

    nombre_viejo = original.get("PresetName") or ""
    es_importado = full.startswith("Importados/")
    nuevo = (name or "").strip()[:80]
    if not nuevo:
        nuevo = nombre_viejo if es_importado else f"{nombre_viejo} (editado)"

    importados = {p.get("PresetName"): p for p in imported_nodes()}
    # HandBrake busca por nombre: no puede llamarse como uno de la GUI
    gui_names = {p["name"] for p in load_presets() if not p["imported"]}
    if nuevo in gui_names:
        nuevo = f"{nuevo} (importado)"
    if es_importado:
        importados.pop(nombre_viejo, None)
    base, n = nuevo, 1
    while nuevo in importados:
        nuevo = f"{base} ({n})"
        n += 1
    original["PresetName"] = nuevo
    importados[nuevo] = original

    out = {"VersionMajor": 1, "VersionMinor": 0, "VersionMicro": 0,
           "PresetList": list(importados.values())}
    tmp = IMPORT_FILE + ".tmp"
    os.makedirs(os.path.dirname(IMPORT_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, IMPORT_FILE)
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None
    full_nuevo = f"Importados/{nuevo}"
    if es_importado and nuevo != nombre_viejo:
        # renombrado: lo que está en cola con el nombre viejo se lleva el nuevo
        # (si no, arrancaría con un perfil que ya no existe)
        conn = db.connect()
        try:
            conn.execute("UPDATE jobs SET preset = ?, preset_full = ?"
                         " WHERE status = 'queued' AND preset_full = ?",
                         (nuevo, full_nuevo, f"Importados/{nombre_viejo}"))
            conn.commit()
        finally:
            conn.close()
    return {"full": full_nuevo, "name": nuevo,
            "quality": original.get("VideoQualitySlider"),
            "speed": original.get("VideoPreset"),
            # muestras del perfil resultante: si el cambio es en su sitio,
            # son de antes del cambio y las estimaciones mezclarían ajustes
            "samples": count_preset_stats(full_nuevo)}, None


# ---------------------------------------------------------------- creador de perfiles
# Se parte SIEMPRE de un perfil que ya funciona y solo se cambian los campos del
# formulario: un perfil de HandBrake tiene más de cien claves y escribirlo desde
# cero es la forma más fácil de acabar con uno que HandBrake rechaza a medias.

# codificadores que ofrece el formulario: (nombre HandBrake, ¿tiene variante de 10 bits?)
CREATOR_ENCODERS = {
    "svt_av1": True, "x265": True, "x264": False,
    "nvenc_av1": True, "nvenc_h265": True,
    "qsv_av1": True, "qsv_h265": True,
    "vce_av1": False, "vce_h265": True,
    "vt_h265": True,
}
CREATOR_RESOLUTIONS = {"2160": (3840, 2160), "1080": (1920, 1080), "720": (1280, 720)}
CREATOR_AUDIO = {"copy", "av_aac", "opus", "ac3", "eac3"}
CREATOR_FALLBACK = {"av_aac", "opus", "ac3", "eac3"}
CREATOR_MIXDOWN = {"stereo", "5point1", "none"}
# lo que se puede copiar sin recodificar; MP4 no admite TrueHD ni DTS
_COPY_ALL = ["copy:aac", "copy:ac3", "copy:eac3", "copy:truehd", "copy:dts",
             "copy:dtshd", "copy:mp3", "copy:flac", "copy:opus"]
_COPY_MP4 = ["copy:aac", "copy:ac3", "copy:eac3", "copy:mp3", "copy:flac", "copy:opus"]


def creator_options():
    """Listas que necesita el formulario (codificadores, rangos, velocidades…)."""
    encs = []
    for enc, diez in CREATOR_ENCODERS.items():
        lo, hi = quality_range(enc)
        encs.append({"encoder": enc, "ten_bit": diez, "codec": _encoder_codec(enc),
                     "machines": machines_with(enc),
                     "quality_min": lo, "quality_max": hi, "quality_name": quality_name(enc),
                     "speeds": speed_choices(enc)})
    return {"encoders": encs, "resolutions": list(CREATOR_RESOLUTIONS),
            "audio": sorted(CREATOR_AUDIO), "fallback": sorted(CREATOR_FALLBACK),
            "mixdown": sorted(CREATOR_MIXDOWN)}


def _preset_node(full):
    """Nodo completo (todas las claves de HandBrake) de un perfil, o None."""
    if full.startswith("Importados/"):
        # de aquí salen los modos propios de audio (AudioTrackSelectionMode),
        # que no están en el fichero fusionado que lee HandBrake
        for nodo in imported_nodes():
            if "Importados/" + nodo.get("PresetName", "") == full:
                return copy.deepcopy(nodo)
        return None
    data = _read_json(presets_path()) or {}
    for ruta, nodo in _walk_preset_paths(data.get("PresetList") or []):
        if ruta == full:
            return copy.deepcopy(nodo)
    return None


def _langs(raw):
    vals = raw if isinstance(raw, list) else str(raw or "").replace(";", ",").split(",")
    out = []
    for x in vals:
        x = str(x).strip().lower()
        if x:
            x = _LANG_ALIAS.get(x, x)
            if not re.fullmatch(r"[a-z]{3}|any", x):
                raise ValueError(_T(f"idioma no válido: {x} (usa códigos de 3 letras: spa, eng…)",
                                    f"invalid language: {x} (use 3-letter codes: spa, eng…)"))
            if x not in out:
                out.append(x)
    return out


_AUDIO_TRACK_MODES = ("first", "first_small", "first_big", "all")


def build_preset(base_full, f):
    """Perfil nuevo = perfil base + los campos del formulario. Devuelve (nodo, error).

    No guarda nada: lo usan crear y probar.
    """
    base = _preset_node((base_full or "").strip().strip("/"))
    if base is None:
        return None, _T("no existe el perfil base", "base profile not found")
    f = dict(f or {})
    p = base
    try:
        nombre = str(f.get("name") or "").strip()[:80]
        if not nombre:
            raise ValueError(_T("ponle un nombre al perfil", "give the profile a name"))
        p["PresetName"] = nombre
        p["PresetDescription"] = _T(f"Creado en Codec Forge a partir de «{base.get('PresetName')}»",
                                    f"Created in Codec Forge from “{base.get('PresetName')}”")
        p["Default"] = False
        p["Type"] = 1                                  # perfil de usuario

        # --- vídeo
        enc = str(f.get("encoder") or "").strip().lower()
        if enc:
            if enc not in CREATOR_ENCODERS:
                raise ValueError(_T(f"codificador no admitido: {enc}", f"unsupported encoder: {enc}"))
            if f.get("ten_bit"):
                if not CREATOR_ENCODERS[enc]:
                    raise ValueError(_T(f"{enc} no tiene variante de 10 bits", f"{enc} has no 10-bit variant"))
                enc += "_10bit"
            if enc_family(enc) != enc_family(base.get("VideoEncoder")):
                # perfil, nivel, tune y opciones extra son de cada familia: los
                # del perfil base no valen para otro codificador
                p.update(VideoProfile="auto", VideoLevel="auto", VideoTune="",
                         VideoOptionExtra="")
            p["VideoEncoder"] = enc
        enc = p.get("VideoEncoder") or ""
        if f.get("quality") not in (None, ""):
            q = float(str(f["quality"]).replace(",", "."))
            lo, hi = quality_range(enc)
            if not lo <= q <= hi:
                raise ValueError(_T(f"la calidad de {enc} va de {lo:g} a {hi:g}",
                                    f"quality for {enc} goes from {lo:g} to {hi:g}"))
            p["VideoQualityType"] = 2
            p["VideoQualitySlider"] = round(q, 2)
        if str(f.get("speed") or "").strip():
            sp = str(f["speed"]).strip()
            validas = speed_choices(enc)
            if validas and sp not in validas:
                raise ValueError(_T(f"esa velocidad no vale para {enc}", f"that speed is not valid for {enc}"))
            p["VideoPreset"] = sp
        elif speed_choices(enc) and str(p.get("VideoPreset")) not in speed_choices(enc):
            # la velocidad del perfil base es de otra familia: la del medio
            vs = speed_choices(enc)
            p["VideoPreset"] = vs[len(vs) // 2]

        # --- tamaño
        res = str(f.get("resolution") or "").strip()
        if res:
            if res not in CREATOR_RESOLUTIONS:
                raise ValueError(_T("resolución no admitida", "unsupported resolution"))
            w, h = CREATOR_RESOLUTIONS[res]
            p.update(PictureWidth=w, PictureHeight=h, PictureUseMaximumSize=True,
                     PictureAllowUpscaling=False)

        # --- contenedor
        fmt = str(f.get("format") or "").strip()
        if fmt:
            if fmt not in ("av_mkv", "av_mp4"):
                raise ValueError(_T("contenedor no admitido", "unsupported container"))
            p["FileFormat"] = fmt
        mp4 = (p.get("FileFormat") or "av_mkv") == "av_mp4"

        # --- audio
        if "audio_langs" in f:
            p["AudioLanguageList"] = _langs(f.get("audio_langs"))
        if f.get("audio_tracks"):
            modo = str(f["audio_tracks"]).strip().lower()
            if modo not in _AUDIO_TRACK_MODES:
                raise ValueError(_T("selección de audio no válida", "invalid audio selection"))
            # HandBrake solo entiende first/all; el resto lo aplica Codec Forge
            # eligiendo las pistas concretas con --audio. El modo viaja en una
            # clave propia que se quita antes de entregar el perfil a HandBrake.
            p["AudioTrackSelectionBehavior"] = "all" if modo == "all" else "first"
            p["AudioTrackSelectionMode"] = modo
        if f.get("audio_encoder"):
            a_enc = str(f["audio_encoder"]).strip().lower()
            if a_enc not in CREATOR_AUDIO:
                raise ValueError(_T(f"códec de audio no admitido: {a_enc}", f"unsupported audio codec: {a_enc}"))
            fb = str(f.get("audio_fallback") or "av_aac").strip().lower()
            if fb not in CREATOR_FALLBACK:
                # «none» no se ofrece: HandBrake acabaría usando AAC sin decirlo
                raise ValueError(_T("el códec de reserva tiene que ser uno real (AAC, Opus, AC3…)",
                                    "the fallback codec must be a real one (AAC, Opus, AC3…)"))
            mix = str(f.get("audio_mixdown") or "stereo").strip().lower()
            if mix not in CREATOR_MIXDOWN:
                raise ValueError(_T("mezcla no válida", "invalid mixdown"))
            try:
                br = int(f.get("audio_bitrate") or 0)
            except (TypeError, ValueError):
                raise ValueError(_T("el bitrate de audio tiene que ser un número", "audio bitrate must be a number"))
            if a_enc != "copy" and not 32 <= br <= 1536:
                raise ValueError(_T("el bitrate de audio va de 32 a 1536 kbps", "audio bitrate goes from 32 to 1536 kbps"))
            entrada = {"AudioEncoder": a_enc, "AudioMixdown": mix if a_enc != "copy" else "none",
                       "AudioSamplerate": "auto", "AudioCompressionLevel": -1.0,
                       "AudioDitherMethod": "auto", "AudioNormalizeMixLevel": False,
                       "AudioTrackGainSlider": 0.0, "AudioTrackDRCSlider": 0.0}
            if a_enc != "copy":
                entrada["AudioBitrate"] = br
            p["AudioList"] = [entrada]
            p["AudioEncoderFallback"] = fb
            p["AudioCopyMask"] = _COPY_MP4 if mp4 else _COPY_ALL
        elif mp4 and p.get("AudioCopyMask"):
            p["AudioCopyMask"] = [m for m in p["AudioCopyMask"] if m in _COPY_MP4]

        # --- subtítulos
        if "sub_langs" in f:
            p["SubtitleLanguageList"] = _langs(f.get("sub_langs"))
        if f.get("sub_tracks"):
            if f["sub_tracks"] not in ("none", "first", "all"):
                raise ValueError(_T("selección de subtítulos no válida", "invalid subtitle selection"))
            p["SubtitleTrackSelectionBehavior"] = f["sub_tracks"]
        if f.get("sub_burn"):
            if f["sub_burn"] not in ("none", "foreign", "first"):
                raise ValueError(_T("opción de quemado no válida", "invalid burn-in option"))
            p["SubtitleBurnBehavior"] = f["sub_burn"]
    except ValueError as e:
        return None, str(e)

    err = _check_preset(p)
    return (None, err) if err else (p, None)


def _check_preset(p):
    """Lo que nunca debe salir de aquí: un perfil que deja la conversión sin audio."""
    if (p.get("AudioTrackSelectionBehavior") or "first") == "none":
        return _T("el perfil no elegiría ninguna pista de audio", "the profile would pick no audio track")
    lista = p.get("AudioList") or []
    if not lista:
        return _T("el perfil no tiene ningún códec de audio", "the profile has no audio codec")
    return None


def create_preset(base_full, fields):
    """Crea el perfil en «Importados». Devuelve ({full, name}, None) o (None, error)."""
    nodo, err = build_preset(base_full, fields)
    if err:
        return None, err
    importados = {p.get("PresetName"): p for p in imported_nodes()}
    nombre = nodo["PresetName"]
    gui_names = {p["name"] for p in load_presets() if not p["imported"]}
    if nombre in gui_names:
        return None, _T("ya hay un perfil de HandBrake con ese nombre", "a HandBrake profile already has that name")
    if nombre in importados and not fields.get("overwrite"):
        return None, _T("ya hay un perfil importado con ese nombre", "an imported profile already has that name")
    importados[nombre] = nodo
    out = {"VersionMajor": 1, "VersionMinor": 0, "VersionMicro": 0,
           "PresetList": list(importados.values())}
    tmp = IMPORT_FILE + ".tmp"
    os.makedirs(os.path.dirname(IMPORT_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, IMPORT_FILE)
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None
    return {"full": f"Importados/{nombre}", "name": nombre}, None


def _guardar_importados(importados):
    out = {"VersionMajor": 1, "VersionMinor": 0, "VersionMicro": 0,
           "PresetList": list(importados.values())}
    tmp = IMPORT_FILE + ".tmp"
    os.makedirs(os.path.dirname(IMPORT_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, IMPORT_FILE)
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None


def replace_preset(full, fields):
    """Guarda los cambios del formulario de creación sobre un perfil.

    Un perfil de «Importados» se sustituye en su sitio (se puede renombrar,
    como en `edit_preset`); uno de la GUI es de solo lectura, así que se crea
    una copia en «Importados». Devuelve ({full, name, samples, replaced}, None)
    o (None, error).
    """
    full = (full or "").strip().strip("/")
    if not full:
        return None, _T("sin perfil", "no profile")
    if not full.startswith("Importados/"):
        f = dict(fields or {})
        if not str(f.get("name") or "").strip():
            f["name"] = f"{full.split('/')[-1]} (editado)"
        res, err = create_preset(full, f)
        if err:
            return None, err
        return {"full": res["full"], "name": res["name"],
                "samples": count_preset_stats(res["full"]), "replaced": False}, None
    importados = {p.get("PresetName"): p for p in imported_nodes()}
    viejo = full[len("Importados/"):]
    if viejo not in importados:
        return None, _T("no existe ese perfil", "no such profile")
    nodo, err = build_preset(full, fields)
    if err:
        return None, err
    nombre = str(nodo.get("PresetName") or "").strip()
    gui_names = {p["name"] for p in load_presets() if not p["imported"]}
    if nombre in gui_names:
        return None, _T("ya hay un perfil de HandBrake con ese nombre",
                        "a HandBrake profile already has that name")
    if nombre != viejo and nombre in importados:
        return None, _T("ya hay un perfil importado con ese nombre",
                        "an imported profile already has that name")
    importados.pop(viejo, None)
    importados[nombre] = nodo
    _guardar_importados(importados)
    full_nuevo = f"Importados/{nombre}"
    if nombre != viejo:
        conn = db.connect()
        try:
            conn.execute("UPDATE jobs SET preset = ?, preset_full = ?"
                         " WHERE status = 'queued' AND preset_full = ?",
                         (nombre, full_nuevo, full))
            conn.commit()
        finally:
            conn.close()
    return {"full": full_nuevo, "name": nombre,
            "samples": count_preset_stats(full_nuevo), "replaced": True}, None


def test_preset(base_full, fields, seconds=5):
    """Convierte unos segundos de un vídeo sintético con el perfil SIN guardarlo.

    Sirve para saber si HandBrake lo acepta en ESTE servidor (un codificador de
    tarjeta que aquí no existe falla, aunque en otra máquina funcione) y qué
    pistas salen. Devuelve {ok, detail, audio, subs, log}.
    """
    nodo, err = build_preset(base_full, fields)
    if err:
        return {"ok": False, "detail": err, "log": ""}
    aqui = local_encoders()
    enc = (nodo.get("VideoEncoder") or "").lower()
    if aqui is not None and enc not in aqui:
        otras = [m for m in machines_with(enc) if m != LOCAL_WORKER]
        quien = _server_name()
        return {"ok": False, "log": "", "detail": _T(
            f"{quien} no tiene el codificador {enc}, así que aquí no se puede probar"
            + (f"; lo tienen: {', '.join(otras)}" if otras else "; ninguna máquina conectada lo tiene"),
            f"{quien} does not have the {enc} encoder, so it can't be tested here"
            + (f"; available on: {', '.join(otras)}" if otras else "; no connected machine has it"))}
    tmpdir = tempfile.mkdtemp(prefix="cf-prueba-")
    try:
        src = os.path.join(tmpdir, "muestra.mkv")
        srt = os.path.join(tmpdir, "sub.srt")
        with open(srt, "w", encoding="utf-8") as fh:
            fh.write("1\n00:00:00,000 --> 00:00:02,000\nPrueba\n")
        # vídeo + audio 5.1 en español (AC3) + estéreo en inglés (AAC) + subtítulo:
        # así se ve qué pistas conserva el perfil
        try:
            gen = subprocess.run(
                ["ffmpeg", "-v", "error", "-y",
                 "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={seconds}",
                 "-f", "lavfi", "-i", f"sine=f=440:duration={seconds}",
                 "-f", "lavfi", "-i", f"sine=f=660:duration={seconds}",
                 "-i", srt, "-map", "0", "-map", "1", "-map", "2", "-map", "3",
                 "-c:v", "libx264", "-preset", "ultrafast",
                 "-c:a:0", "ac3", "-ac:a:0", "6", "-c:a:1", "aac", "-c:s", "srt",
                 "-metadata:s:a:0", "language=spa", "-metadata:s:a:1", "language=eng",
                 "-metadata:s:s:0", "language=spa", src],
                capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            gen = None
        if gen is None or gen.returncode != 0:
            return {"ok": False, "detail": _T("no se pudo generar el vídeo de prueba (¿falta ffmpeg?)",
                                              "could not generate the test video (is ffmpeg missing?)"),
                    "log": ((gen.stderr if gen else "") or "")[-1500:]}
        pfile = os.path.join(tmpdir, "perfil.json")
        # la versión del fichero importa: con una antigua (1.0.0) HandBrake
        # «actualiza» el perfil y rompe claves modernas (PictureRotate…). Se usa
        # la del presets.json real, que es la que ve HandBrake al convertir.
        real = _read_json(presets_path())
        cabecera = {k: v for k, v in (real.items() if isinstance(real, dict) else [])
                    if k.startswith("Version")} or {"VersionMajor": 59, "VersionMinor": 0,
                                                    "VersionMicro": 0}
        with open(pfile, "w", encoding="utf-8") as fh:
            json.dump(dict(cabecera, PresetList=[nodo]), fh)
        ext = ".mp4" if nodo.get("FileFormat") == "av_mp4" else ".mkv"
        out = os.path.join(tmpdir, "salida" + ext)
        try:
            r = subprocess.run([HANDBRAKE, "-i", src, "-o", out, "--preset-import-file", pfile,
                                "--preset", nodo["PresetName"], "--no-markers"],
                               capture_output=True, text=True, timeout=300)
        except FileNotFoundError:
            return {"ok": False, "detail": _T(f"HandBrakeCLI no está instalado en {_server_name()}",
                                              f"HandBrakeCLI is not installed on {_server_name()}"), "log": ""}
        except subprocess.TimeoutExpired:
            return {"ok": False, "detail": _T("HandBrake tardó demasiado (más de 5 min)",
                                              "HandBrake took too long (over 5 min)"), "log": ""}
        log = ((r.stdout or "") + (r.stderr or ""))[-3000:]
        if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
            quien = _server_name()
            return {"ok": False, "log": log, "detail": _T(
                f"HandBrake no pudo convertir con este perfil (código {r.returncode}). "
                f"Si el codificador es de tarjeta (NVENC, QSV, VCE), puede que {quien} no la tenga.",
                f"HandBrake could not convert with this profile (code {r.returncode}). "
                f"If the encoder is a GPU one (NVENC, QSV, VCE), {quien} may not have it.")}
        data = _probe(out)
        audio = [f'{(s.get("tags") or {}).get("language", "und")} {s.get("codec_name")}'
                 for s in data.get("streams", []) if s.get("codec_type") == "audio"]
        subs = [(s.get("tags") or {}).get("language", "und")
                for s in data.get("streams", []) if s.get("codec_type") == "subtitle"]
        v = _vstream(data) or {}
        ok = bool(audio)
        return {"ok": ok, "log": log, "audio": audio, "subs": subs,
                "video": f'{v.get("codec_name")} {v.get("width")}x{v.get("height")}',
                "detail": "" if ok else _T("la salida no tiene audio", "the output has no audio")}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def presets_in_use(keep=()):
    """Perfiles importados con trabajos en cola o convirtiendo, salvo los de
    `keep` (nombres que van a seguir existiendo). {nombre: cuántos}."""
    conn = db.connect()
    try:
        filas = conn.execute(
            "SELECT preset_full, COUNT(*) AS n FROM jobs"
            " WHERE status IN ('queued', 'running') AND preset_full LIKE 'Importados/%'"
            " GROUP BY preset_full").fetchall()
    finally:
        conn.close()
    return {r["preset_full"].split("/", 1)[1]: r["n"] for r in filas
            if r["preset_full"].split("/", 1)[1] not in set(keep)}


def _in_use_error(uso):
    n = sum(uso.values())
    nombres = ", ".join(list(uso)[:3]) + ("…" if len(uso) > 3 else "")
    return _T(f"hay {n} trabajo(s) en cola o convirtiendo con esos perfiles ({nombres}): "
              "se quedarían sin perfil al arrancar. Espera a que terminen o cancélalos.",
              f"{n} queued or converting job(s) use those profiles ({nombres}): "
              "they would have no profile when they start. Wait for them or cancel them.")


def clear_imported():
    """Quita todos los importados. Devuelve (ok, error)."""
    uso = presets_in_use()
    if uso:
        return False, _in_use_error(uso)
    _clear_imported()
    return True, None


def _clear_imported():
    for path in (IMPORT_FILE, MERGED_FILE):
        try:
            os.remove(path)
        except OSError:
            pass
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None


def preset_usage(full):
    """Cuántos trabajos (en cola/en marcha y terminados) usaron el perfil."""
    conn = db.connect()
    try:
        activos = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE preset_full = ?"
            " AND status IN ('queued','running')", (full,)).fetchone()[0]
        terminados = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE preset_full = ?"
            " AND status NOT IN ('queued','running')", (full,)).fetchone()[0]
        tunes = conn.execute(
            "SELECT COUNT(*) FROM tunes WHERE preset_full = ?"
            " AND status = 'running'", (full,)).fetchone()[0]
        # nombres para enseñarlos antes de cancelar: primero lo que está en
        # marcha y luego lo que espera en la cola
        filas = conn.execute(
            "SELECT name, worker, status FROM jobs WHERE preset_full = ?"
            " AND status IN ('queued','running')"
            " ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END, id",
            (full,)).fetchall()
        nombres = [{"name": r["name"] or "", "worker": r["worker"] or "",
                    "status": r["status"], "tune": False} for r in filas]
        nombres += [{"name": r["name"] or "", "worker": r["worker"] or "",
                     "status": "running", "tune": True}
                    for r in conn.execute(
                        "SELECT name, worker FROM tunes WHERE preset_full = ?"
                        " AND status = 'running' ORDER BY id", (full,)).fetchall()]
    finally:
        conn.close()
    return {"activos": activos, "terminados": terminados, "tunes": tunes,
            "nombres": nombres}


def _cancel_preset_jobs(full):
    """Cancela lo que usa el perfil al borrarlo, para que no quede huérfano.

    Los trabajos en cola se cancelan en la fila; los que están en marcha en
    otra máquina se marcan (cancel_requested) y el agente los para en su
    siguiente latido, cerrando por _close_job como cualquier cancelado (si no,
    la salida parcial del agente se quedaría huérfana); los locales en marcha
    se paran por la cola. Las sesiones de afinado en marcha con ese perfil se
    cancelan también. Devuelve cuántos eran.
    """
    conn = db.connect()
    try:
        ids = [r[0] for r in conn.execute(
            "SELECT id FROM jobs WHERE preset_full = ?"
            " AND status IN ('queued','running')", (full,)).fetchall()]
        tune_ids = [r[0] for r in conn.execute(
            "SELECT id FROM tunes WHERE preset_full = ? AND status = 'running'",
            (full,)).fetchall()]
    finally:
        conn.close()
    # en marcha aquí: cancel() para HandBrake; en cola aquí: cancel() los marca
    for jid in ids:
        try:
            cancel(jid)
        except Exception:  # noqa: BLE001
            pass
    for tid in tune_ids:
        try:
            cancel_tune(tid)
        except Exception:  # noqa: BLE001
            pass
    return len(ids) + len(tune_ids)


def delete_preset(full, force=False):
    """Borra UN perfil. Devuelve (ok, error).

    Los de «Importados» se borran del fichero. Los de `presets.json` (los de
    fábrica y los de la GUI) no se pueden tocar en disco: se quitan de la
    lista (se ocultan) y se pueden recuperar.
    Con force=True se cancela antes lo que esté en cola o en marcha con ese
    perfil: si no, al faltar el perfil esos trabajos ya no podrían arrancar.
    Los trabajos terminados no se tocan (su historial se conserva). Se llevan
    también sus medidas (tabla `stats`), que con el perfil fuera ya no valen.
    """
    full = (full or "").strip().strip("/")
    if not full:
        return False, _T("sin perfil", "no profile")
    if not force:
        uso = preset_usage(full)
        if uso["activos"] or uso["tunes"]:
            n = uso["activos"] + uso["tunes"]
            return False, _T(
                f"hay {n} trabajo{'s' if n != 1 else ''} en cola o en marcha con ese perfil: "
                "espera a que termine o cámbialos de perfil antes de borrarlo",
                f"{n} job{'s' if n != 1 else ''} queued or running use that profile: "
                "wait for it to finish or switch them before deleting it")
    if not full.startswith("Importados/"):
        return _hide_preset(full, force=force)
    nombre = full.split("/", 1)[1]
    importados = {p.get("PresetName"): p for p in imported_nodes()}
    if nombre not in importados:
        return False, _T("no existe ese perfil importado", "no such imported profile")
    if force:
        _cancel_preset_jobs(full)
    importados.pop(nombre)
    out = {"VersionMajor": 1, "VersionMinor": 0, "VersionMicro": 0,
           "PresetList": list(importados.values())}
    tmp = IMPORT_FILE + ".tmp"
    os.makedirs(os.path.dirname(IMPORT_FILE) or ".", exist_ok=True)
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False)
    os.replace(tmp, IMPORT_FILE)
    _merge_cache["key"] = None
    _presets_cache["mtime"] = None
    try:
        clear_preset_stats(full)
    except Exception:  # noqa: BLE001
        pass
    return True, None


def _jobs_using(full):
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE preset_full = ? AND status IN ('queued','running')",
            (full,)).fetchone()[0]
    finally:
        conn.close()


def hidden_presets():
    """Perfiles de presets.json que el usuario ha quitado de la lista."""
    try:
        conn = db.connect()
        try:
            raw = db.get_meta(conn, "hidden_presets")
        finally:
            conn.close()
        data = json.loads(raw) if raw else []
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def _set_hidden_presets(lista):
    conn = db.connect()
    try:
        db.set_meta(conn, "hidden_presets", json.dumps(sorted(set(lista)), ensure_ascii=False))
        conn.commit()
    finally:
        conn.close()


def visible_presets():
    """Los perfiles que se enseñan en la web (sin los quitados). HandBrake y
    los trabajos ya hechos siguen viéndolos todos: el fichero no se toca."""
    ocultos = set(hidden_presets())
    return [p for p in load_presets() if p["full"] not in ocultos]


def _hide_preset(full, force=False):
    """Quita de la lista un perfil de presets.json (no se borra del fichero)."""
    visibles = visible_presets()
    if not any(p["full"] == full for p in visibles):
        return False, _T("no existe ese perfil", "no such profile")
    if len(visibles) <= 1:
        return False, _T("es el único perfil que queda: no se puede quitar",
                         "it is the only profile left: it cannot be removed")
    if not force:
        n = _jobs_using(full)
        if n:
            return False, _T(
                f"hay {n} trabajo{'s' if n != 1 else ''} en cola o en marcha con ese perfil: "
                "espera a que termine o cámbialos de perfil antes de borrarlo",
                f"{n} job{'s' if n != 1 else ''} queued or running use that profile: "
                "wait for it to finish or switch them before deleting it")
    else:
        _cancel_preset_jobs(full)
    _set_hidden_presets(hidden_presets() + [full])
    if (cfg.get("default_preset") or "").strip() == full:
        cfg.update({"default_preset": ""})
    return True, None


def restore_hidden_presets():
    """Vuelve a enseñar todos los perfiles quitados. Devuelve cuántos eran."""
    n = len(hidden_presets())
    _set_hidden_presets([])
    return n


def _preset_order():
    """Orden personalizado de perfiles (lista de rutas completas), si lo hay."""
    try:
        conn = db.connect()
        try:
            raw = db.get_meta(conn, "preset_order")
        finally:
            conn.close()
        data = json.loads(raw) if raw else []
        return [str(x) for x in data] if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def set_preset_order(order):
    """Guarda el orden elegido en la web; devuelve la lista guardada."""
    orden = [str(x) for x in (order or [])]
    conn = db.connect()
    try:
        db.set_meta(conn, "preset_order", json.dumps(orden, ensure_ascii=False))
        conn.commit()
    finally:
        conn.close()
    _presets_cache["mtime"] = None
    _presets_cache["data"] = []
    return orden


def load_presets():
    try:
        key = (os.path.getmtime(PRESETS_FILE),
               os.path.getmtime(IMPORT_FILE) if os.path.exists(IMPORT_FILE) else 0)
    except OSError:
        return []
    # primero la caché: presets_path() relee los importados, y esto se llama
    # varias veces por trabajo en cada sondeo de la cola
    if _presets_cache["data"] and _presets_cache["mtime"] == key:
        return _presets_cache["data"]
    path = presets_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return []

    out = []

    def kids(node):
        return node.get("ChildrenArray") or node.get("PresetList") or []

    def walk(node, path):
        for p in kids(node):
            if p.get("Folder"):
                walk(p, path + [p.get("PresetName") or "?"])
                continue
            name = p.get("PresetName")
            if not name:
                continue
            out.append({
                "name": name,
                "full": "/".join(path + [name]),
                "folder": "/".join(path),
                "encoder": p.get("VideoEncoder"),
                "quality": p.get("VideoQualitySlider"),
                "quality_type": p.get("VideoQualityType"),
                "quality_min": quality_range(p.get("VideoEncoder"))[0],
                "quality_max": quality_range(p.get("VideoEncoder"))[1],
                "quality_name": quality_name(p.get("VideoEncoder")),
                "speed": p.get("VideoPreset"),
                "speeds": speed_choices(p.get("VideoEncoder")),
                "bitrate": p.get("VideoQualitySlider")
                if p.get("VideoQualityType") not in (None, 2) else None,
                "format": p.get("FileFormat") or "av_mkv",
                "width": p.get("PictureWidth"),
                "height": p.get("PictureHeight"),
                "audio_langs": [str(x).strip().lower()
                                for x in (p.get("AudioLanguageList") or [])],
                "audio_encoder": ((p.get("AudioList") or [{}])[0] or {}).get("AudioEncoder"),
                "audio_copy_mask": [str(x).lower() for x in (p.get("AudioCopyMask") or [])],
                "audio_fallback": p.get("AudioEncoderFallback"),
                "audio_bitrate": ((p.get("AudioList") or [{}])[0] or {}).get("AudioBitrate"),
                "audio_mixdown": ((p.get("AudioList") or [{}])[0] or {}).get("AudioMixdown"),
                # lista completa de codificadores y reglas de selección: con
                # ellos se predice qué pistas tendrá la salida antes de encolar
                "audio_list": [str((a or {}).get("AudioEncoder") or "").lower()
                               for a in (p.get("AudioList") or [])],
                "audio_secondary_first": p.get("AudioSecondaryEncoderMode", True) is not False,
                "audio_behavior": (p.get("AudioTrackSelectionBehavior") or "first").lower(),
                "sub_langs": [str(x).strip().lower()
                              for x in (p.get("SubtitleLanguageList") or [])],
                "sub_behavior": (p.get("SubtitleTrackSelectionBehavior") or "none").lower(),
                "sub_burn": (p.get("SubtitleBurnBehavior") or "none").lower(),
                "type": p.get("Type"),
                "codec": _encoder_codec(p.get("VideoEncoder")),
                "mine": bool(path) and path[0] == "My Presets",
                # los importados se tratan como propios en la UI
                "imported": bool(path) and path[0] == "Importados",
            })

    walk(data, [])
    # El fichero fusionado que lee la web no trae AudioTrackSelectionMode (se
    # quita para HandBrake): el modo de audio propio se recupera del original.
    raw_imported = {}
    try:
        raw_imported = {n.get("PresetName"): n for n in imported_nodes()}
    except OSError:
        pass
    for p in out:
        modo = ""
        if p["imported"]:
            modo = str((raw_imported.get(p["name"]) or {}).get("AudioTrackSelectionMode") or "").lower()
        if modo in _AUDIO_TRACK_MODES:
            p["audio_tracks"] = modo
            p["audio_tracks_explicit"] = True
        else:
            p["audio_tracks_explicit"] = False
            if p["audio_behavior"] == "all":
                p["audio_tracks"] = "all"
            elif p["audio_behavior"] == "first" and cfg.get("audio_prefer_lightest"):
                p["audio_tracks"] = "first_small"
            else:
                p["audio_tracks"] = p["audio_behavior"] or "first"
    # los propios primero, luego los importados, luego el resto por carpeta
    def rank(p):
        if p["mine"]:
            return 0
        return 1 if p["imported"] else 2

    out.sort(key=lambda x: (rank(x), x["folder"], x["name"]))
    # orden elegido a mano en la web: los que estén en la lista van en ese
    # orden y los nuevos (sin posición guardada) detrás, en el orden de arriba
    orden = _preset_order()
    if orden:
        pos = {full: i for i, full in enumerate(orden)}
        out.sort(key=lambda x: pos.get(x["full"], len(pos)))
    _presets_cache.update(mtime=key, data=out)
    return out


# ---------------------------------------------------------------- helpers
CHK_EN = {
    "file": "Output file", "probe": "ffprobe", "vstream": "Video stream",
    "codec": "Codec", "duration": "Duration", "audio": "Audio tracks",
    "audio_expected": "Expected audio tracks",
    "decode": "Decodes cleanly", "timestamps": "Timestamps in order",
    "size": "Space saved",
}


# Idioma de la petición en curso (Accept-Language). Solo se usa cuando en
# Ajustes el idioma está en automático, que es el valor de fábrica.
_LANG_PETICION = contextvars.ContextVar("idioma_peticion", default=None)


def set_request_lang(cabecera):
    """Guarda el idioma del navegador para esta petición (la llama el middleware).

    De una cabecera tipo «en-GB,en;q=0.9,es;q=0.8» basta con el primer idioma:
    si no es inglés, se contesta en español (que es el idioma base).
    """
    try:
        _LANG_PETICION.set((str(cabecera or "").strip().lower()[:2]) or None)
    except Exception:  # noqa: BLE001
        pass


def ssim_pct(v, dec=2):
    """SSIM (0–1) como porcentaje legible: 0.9832 → «98,32 %» (en inglés
    «98.32%»). Con dec=None, sin ceros de sobra (umbrales: 0.95 → «95 %»)."""
    n = float(v) * 100
    txt = f"{round(n, 3):g}" if dec is None else f"{n:.{dec}f}"
    return _T(txt.replace(".", ",") + " %", txt + "%")


def _T(es, en):
    """Texto en el idioma elegido en Ajustes; si está en automático, el del navegador."""
    try:
        idioma = (cfg.get("lang") or "").strip() or (_LANG_PETICION.get() or "es")
        return en if idioma.startswith("en") else es
    except Exception:  # noqa: BLE001
        return es


def _server_name(capital=False):
    """Nombre de esta máquina en los mensajes (Ajustes); si no hay, «este servidor»."""
    n = (cfg.get("server_name") or "").strip()
    if n:
        return n
    return _T("Este servidor" if capital else "este servidor",
              "This server" if capital else "this server")


def _chk_label(c):
    if (cfg.get("lang") or "es") == "en":
        return CHK_EN.get(c.get("key") or "", c.get("label") or "")
    return c.get("label") or ""


def _tg(texto, limite=None):
    """Escapa un texto para el HTML de Telegram (nombres de fichero, errores)."""
    t = html.escape(str(texto if texto is not None else ""), quote=False)
    return t[:limite] if limite else t


# Con 1500 trabajos en cola, un aviso por conversión son 1500 mensajes (más
# los de calidad, pausas y errores): Telegram corta a partir de ~20 por minuto
# y el chat queda inservible. Los NOTIFY_BURST primeros avisos de cada tipo
# salen como siempre; si siguen llegando dentro de la ventana, se guardan y
# sale un resumen por tipo cada «Agrupar avisos» minutos.
NOTIFY_KEYS = {"done": "notify_done", "quality": "notify_done", "error": "notify_error",
               "replace": "notify_replace", "workers": "notify_workers",
               "pause": "notify_pause", "queue": "notify_queue"}
NOTIFY_NO_GROUP = {"workers", "queue"}      # pocos e importantes: siempre al momento
NOTIFY_BURST = 3
_nb = {"lock": threading.Lock(), "sent": {}, "buf": {}, "since": {}}


def _notify_reset():
    """Olvida ráfagas y avisos guardados (pruebas)."""
    with _nb["lock"]:
        _nb["sent"].clear()
        _nb["buf"].clear()
        _nb["since"].clear()


def _notify_window():
    try:
        return max(0, int(cfg.get("notify_group_minutes") or 0)) * 60
    except Exception:  # noqa: BLE001
        return 0


def _notify_gate(kind, text, data=None, now=None):
    """¿Sale ya este aviso (True) o se guarda para el resumen (False)?"""
    ventana = _notify_window()
    if not ventana or kind in NOTIFY_NO_GROUP:
        return True
    now = now or time.time()
    with _nb["lock"]:
        recientes = [t for t in _nb["sent"].get(kind, []) if now - t < ventana]
        if not _nb["buf"].get(kind) and len(recientes) < NOTIFY_BURST:
            recientes.append(now)
            _nb["sent"][kind] = recientes
            return True
        _nb["sent"][kind] = recientes
        _nb["buf"].setdefault(kind, []).append({"text": text, "data": data or {}})
        _nb["since"].setdefault(kind, now)
        return False


def _notify_summary(kind, items, minutos):
    """Texto del resumen de un tipo de aviso."""
    n = len(items)
    datos = [i["data"] for i in items]
    hace = _T(f"en los últimos {minutos} min", f"in the last {minutos} min")

    def nombres(lista, tope=5):
        v = [f"· <i>{_tg(str(x)[:70])}</i>" for x in lista[:tope]]
        if len(lista) > tope:
            v.append(_T(f"· … y {len(lista) - tope} más", f"· … and {len(lista) - tope} more"))
        return v

    if kind == "done":
        ok = sum(1 for d in datos if d.get("ok"))
        src = sum(d.get("src") or 0 for d in datos if d.get("out"))
        out = sum(d.get("out") or 0 for d in datos)
        lineas = [_T(f"✅ <b>{n} conversiones terminadas</b> {hace}",
                     f"✅ <b>{n} conversions finished</b> {hace}"),
                  _T(f"{ok} verificadas", f"{ok} verified")
                  + (_T(f" · {n - ok} a revisar", f" · {n - ok} to check") if n - ok else "")]
        if src and out:
            lineas.append(f"{_fmt_bytes(src)} → {_fmt_bytes(out)} ({100 * (1 - out / src):.0f}%)")
        malas = [d.get("name") for d in datos if not d.get("ok") and d.get("name")]
        if malas:
            lineas.append(_T("⚠️ A revisar:", "⚠️ To check:"))
            lineas += nombres(malas)
        try:
            c = job_counts()
            lineas.append(_T(f"Quedan {c['queued']} en cola y {c['running']} convirtiendo.",
                             f"{c['queued']} queued and {c['running']} converting."))
        except Exception:  # noqa: BLE001
            pass
        return "\n".join(lineas)
    if kind == "error":
        lineas = [_T(f"❌ <b>{n} conversiones con error</b> {hace}",
                     f"❌ <b>{n} conversions failed</b> {hace}")]
        for d in datos[:5]:
            lineas.append(f"· <i>{_tg(str(d.get('name') or '?')[:70])}</i>"
                          + (f": {_tg(str(d.get('why'))[:80])}" if d.get("why") else ""))
        if n > 5:
            lineas.append(_T(f"· … y {n - 5} más", f"· … and {n - 5} more"))
        return "\n".join(lineas)
    if kind == "quality":
        return "\n".join([_T(f"⚠ <b>{n} conversiones con calidad baja</b> {hace}",
                              f"⚠ <b>{n} conversions with low quality</b> {hace}")]
                         + nombres([d.get("name") or "?" for d in datos]))
    titulo = {"replace": _T(f"🔁 <b>{n} avisos de sustitución</b> {hace}",
                            f"🔁 <b>{n} replacement notices</b> {hace}"),
              "pause": _T(f"⏸ <b>{n} pausas y reanudaciones</b> {hace}",
                          f"⏸ <b>{n} pauses and resumes</b> {hace}")}.get(
        kind, _T(f"<b>{n} avisos</b> {hace}", f"<b>{n} notices</b> {hace}"))
    # del resto, la primera línea de cada uno sin repetir (con cuántas veces)
    veces = {}
    for i in items:
        primera = (i["text"] or "").split("\n")[0][:120]
        veces[primera] = veces.get(primera, 0) + 1
    lineas = [titulo] + [f"· {t}" + (f" ×{c}" if c > 1 else "") for t, c in list(veces.items())[:6]]
    if len(veces) > 6:
        lineas.append(_T(f"· … y {len(veces) - 6} más", f"· … and {len(veces) - 6} more"))
    return "\n".join(lineas)


def notify_flush(now=None, force=False):
    """Manda los resúmenes cuya ventana ya pasó. Devuelve cuántos mandó."""
    ventana = _notify_window()
    now = now or time.time()
    listos = []
    with _nb["lock"]:
        for kind in list(_nb["buf"]):
            if force or not ventana or now - _nb["since"].get(kind, now) >= ventana:
                listos.append((kind, _nb["buf"].pop(kind)))
                _nb["since"].pop(kind, None)
    for kind, items in listos:
        if len(items) == 1:
            notify(items[0]["text"])            # uno solo: tal cual, sin resumir
        elif items:
            notify(_notify_summary(kind, items, max(1, round((ventana or 60) / 60))))
    return len(listos)


def _notify_flush_loop(interval=20):
    while True:
        time.sleep(interval)
        try:
            notify_flush()
        except Exception:  # noqa: BLE001
            pass


def notify_event(kind, text, data=None):
    """Aviso de un tipo: solo si está activado en Ajustes y, si llegan muchos
    seguidos, agrupado en un resumen (ver arriba). `data` son los datos para
    ese resumen (nombre, tamaños…)."""
    key = NOTIFY_KEYS.get(kind)
    try:
        if key and not cfg.get(key):
            return
    except Exception:  # noqa: BLE001
        pass
    if not _notify_gate(kind, text, data):
        return
    return notify(text)


# ---------------------------------------------------------- fin de la cola
# Un aviso cuando la cola se queda vacía, con el balance de todo lo convertido
# desde la última vez que lo estuvo. La cuenta se guarda en la base.
RUN_KEY = "queue_run"
_run_lock = threading.Lock()


def _queue_run_note(job_id):
    """Apunta el cierre de un trabajo y, si ya no queda nada, manda el balance."""
    texto = None
    with _run_lock:
        conn = db.connect()
        try:
            fila = conn.execute("SELECT status, verify_ok, size, out_size, kind FROM jobs"
                                " WHERE id = ?", (job_id,)).fetchone()
            if not fila or (fila["kind"] or "") in ("bench", "test") or \
                    fila["status"] not in ("done", "error"):
                return
            try:
                run = json.loads(db.get_meta(conn, RUN_KEY) or "{}")
            except (TypeError, ValueError):
                run = {}
            run.setdefault("since", time.time())
            if fila["status"] == "error":
                run["error"] = run.get("error", 0) + 1
            else:
                clave = "ok" if fila["verify_ok"] == 1 else "review"
                run[clave] = run.get(clave, 0) + 1
                if fila["out_size"] and fila["size"]:
                    run["src"] = run.get("src", 0) + fila["size"]
                    run["out"] = run.get("out", 0) + fila["out_size"]
            quedan = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')"
                " AND COALESCE(kind, '') NOT IN ('bench', 'test')").fetchone()[0]
            total = run.get("ok", 0) + run.get("review", 0) + run.get("error", 0)
            if quedan:
                db.set_meta(conn, RUN_KEY, json.dumps(run))
            else:
                db.set_meta(conn, RUN_KEY, "")
                if total >= 2:           # para una sola ya está su propio aviso
                    lineas = [_T(f"🏁 <b>Cola terminada</b>: {total} conversiones",
                                 f"🏁 <b>Queue finished</b>: {total} conversions")]
                    partes = [_T(f"{run.get('ok', 0)} verificadas", f"{run.get('ok', 0)} verified")]
                    if run.get("review"):
                        partes.append(_T(f"{run['review']} a revisar", f"{run['review']} to check"))
                    if run.get("error"):
                        partes.append(_T(f"{run['error']} con error", f"{run['error']} failed"))
                    lineas.append(" · ".join(partes))
                    if run.get("src") and run.get("out"):
                        lineas.append(f"{_fmt_bytes(run['src'])} → {_fmt_bytes(run['out'])}"
                                      f" ({100 * (1 - run['out'] / run['src']):.0f}%)")
                    lineas.append(_T(f"En {_fmt_dur_txt(time.time() - run['since'])}.",
                                     f"In {_fmt_dur_txt(time.time() - run['since'])}."))
                    texto = "\n".join(lineas)
            conn.commit()
        finally:
            conn.close()
    if texto:
        notify_flush(force=True)         # antes, lo que hubiera guardado
        notify_event("queue", texto)


def _fmt_dur_txt(seg):
    seg = int(max(0, seg))
    h, m = seg // 3600, (seg % 3600) // 60
    if h >= 48:
        return _T(f"{h // 24} días y {h % 24} h", f"{h // 24} days {h % 24} h")
    return f"{h} h {m} min" if h else f"{max(1, m)} min"


def _update(conn, job_id, **fields):
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", list(fields.values()) + [job_id])
    conn.commit()


def _update_if(conn, job_id, _was, **fields):
    """Como _update, pero solo si el trabajo sigue en ese estado. Devuelve si
    cambió algo: cancelar y arrancar un trabajo compiten, y el que llega
    segundo no puede pisar al primero."""
    cols = ", ".join(f"{k} = ?" for k in fields)
    cur = conn.execute(f"UPDATE jobs SET {cols} WHERE id = ? AND status = ?",
                       list(fields.values()) + [job_id, _was])
    conn.commit()
    return cur.rowcount > 0


LOCAL_WORKER = "local"


def _first_doable(conn, worker, only_tests=False, skip_tests=False):
    """Primer trabajo en cola de esa máquina que su HandBrake puede hacer.

    Los que necesitan un codificador que la máquina no tiene (un perfil QSV en
    un equipo sin QSV) se saltan y se quedan en cola con el motivo, en vez de
    entregarse y fallar al instante con un «error 3» que no explica nada.

    `only_tests` / `skip_tests` sirven para el hueco extra de las pruebas:
    las pruebas van de una en una aunque la máquina tenga varios huecos.
    """
    tiene = machine_encoders(worker)
    rows = conn.execute(
        "SELECT * FROM jobs WHERE status = 'queued' AND COALESCE(worker, ?) = ?"
        " ORDER BY COALESCE(priority, id), id", (LOCAL_WORKER, worker)).fetchall()
    for row in rows:
        job = dict(row)
        es_prueba = (job.get("kind") or "") == "test"
        if only_tests and not es_prueba:
            continue
        if skip_tests and es_prueba:
            continue
        enc = preset_encoder(job.get("preset_full") or "")
        if tiene is None or not enc or enc in tiene:
            return job
        motivo = "⏸ " + (encoder_problem(worker, job.get("preset_full") or "") or "")
        if job.get("message") != motivo[:250]:
            _update(conn, job["id"], message=motivo[:250])
            conn.commit()
    return None


def _next_queued(conn):
    return _first_doable(conn, LOCAL_WORKER)


def _inside(root, path):
    """¿`path` queda dentro de `root` una vez resueltos los «..»? (sin seguir enlaces:
    una biblioteca con carpetas enlazadas sigue funcionando)."""
    r = os.path.normpath(root)
    return os.path.normpath(path).startswith(r + os.sep)


def _real_inside(root, path):
    """Como `_inside` pero resolviendo enlaces. Para borrar o mover: un enlace en
    medio no puede sacar la operación del árbol que se cree comprobado."""
    r = os.path.realpath(root)
    p = os.path.realpath(path)
    return p.startswith(r + os.sep)


def library_path(raw):
    """Ruta de un fichero de la biblioteca, normalizada, o None si se sale de ella.

    «/media/../../etc/passwd» empieza por «/media/» pero no está dentro: sin
    normalizar, se encolaba y la salida (y una sustitución) se escribían fuera de
    las carpetas de la app.
    """
    if not isinstance(raw, str) or "\0" in raw:
        return None
    p = os.path.normpath(raw)
    return p if _inside(LIBRARY_ROOT, p) else None


def _unique_output(rel, ext):
    base = os.path.splitext(rel)[0]
    target = os.path.join(OUTPUT_ROOT, base)
    if not _inside(OUTPUT_ROOT, target):
        # segunda barrera: un trabajo con una ruta rara nunca escribe fuera
        raise ValueError(_T("ruta de salida fuera de la carpeta de convertidos",
                            "output path outside the output folder"))
    n = 1
    while os.path.exists(target + ext):
        target = os.path.join(OUTPUT_ROOT, f"{base} ({n})")
        n += 1
    return target


EXT_BY_FORMAT = {"av_mkv": ".mkv", "av_mp4": ".mp4", "av_webm": ".webm", "av_mp4_vob": ".mp4"}


def _preset_ext(preset_full):
    for p in load_presets():
        if p["full"] == preset_full:
            return EXT_BY_FORMAT.get((p.get("format") or "").lower(), ".mkv")
    return ".mkv"


def _fix_owner(path):
    """Ajusta el propietario de la salida para que Jellyfin/el usuario puedan gestionarla."""
    if not path or not FILE_UID:
        return
    try:
        os.chown(path, FILE_UID, FILE_GID)
        d = os.path.dirname(path)
        while d.startswith(OUTPUT_ROOT) and len(d) > len(OUTPUT_ROOT):
            os.chown(d, FILE_UID, FILE_GID)
            d = os.path.dirname(d)
    except OSError:
        pass


def _parse_eta(text):
    m = RE_ETA.search(text)
    if not m:
        return None
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


# ---------------------------------------------------------------- worker
def _avisos_maquinas(conn, alerted, now, limit=600, interval=120):
    """Textos de aviso por caídas y vueltas de cada máquina.

    `alerted` guarda, por máquina avisada, el instante en que se avisó: así se
    sabe cuánto tiempo estuvo fuera cuando vuelve.
    """
    avisos = []
    for r in conn.execute("SELECT name, last_seen FROM workers").fetchall():
        nombre, seen = r["name"], r["last_seen"] or 0
        fuera = now - seen
        if fuera > limit and not alerted.get(nombre):
            running = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status='running' AND worker = ?",
                (nombre,)).fetchone()[0]
            extra = (f" y tiene {running} trabajo(s) en marcha" if running else "")
            avisos.append(_T(
                f"⚠️ <b>{nombre} sin conexión</b>\nLleva {int(fuera / 60)} min sin dar señales{extra}.",
                f"⚠️ <b>{nombre} offline</b>\nNo signals for {int(fuera / 60)} min{extra}."))
            alerted[nombre] = now
        elif fuera <= interval * 2:
            # vuelve a dar señales: si se avisó de la caída, se avisa de la
            # vuelta con el tiempo que estuvo fuera
            caida = alerted.pop(nombre, None)
            if caida:
                minutos = max(1, int((now - caida) / 60))
                avisos.append(_T(
                    f"✅ <b>{nombre} vuelve a estar conectado</b>\nEstuvo {minutos} min sin dar señales.",
                    f"✅ <b>{nombre} is back online</b>\nIt was silent for {minutos} min."))
    return avisos


def _watchdog_loop(interval=120, limit=600):
    """Avisa cuando una máquina se cae y cuando vuelve."""
    alerted = {}
    while True:
        time.sleep(interval)
        avisos = []
        try:
            conn = db.connect()
            try:
                avisos = _avisos_maquinas(conn, alerted, time.time(), limit, interval)
            finally:
                conn.close()
        except Exception:  # noqa: BLE001
            pass
        # avisar fuera de la conexión: el envío a Telegram puede tardar
        for texto in avisos:
            notify_event("workers", texto)
        # aquí también: el bucle de conversión solo lo mira entre trabajo y
        # trabajo, y con este servidor convirtiendo algo largo un agente caído
        # seguía «convirtiendo» durante horas
        _reap_stale()


def _maintenance_loop(interval=6 * 3600):
    """Tareas de mantenimiento: copias caducadas de originales, purga por
    retención y muestras que falten."""
    espera = 60                  # la primera, nada más arrancar: con reinicios
    while True:                  # frecuentes no se llegaría nunca al intervalo
        time.sleep(espera)
        espera = interval
        try:
            purge_expired_originals()
        except Exception as e:  # noqa: BLE001
            print(f"[originales] {type(e).__name__}: {e}", flush=True)
        try:
            backfill_stats()
            prune_finished()
        except Exception:  # noqa: BLE001
            pass


def start_worker():
    if os.environ.get("CF_NO_WORKER") == "1":    # pruebas: nada de convertir
        return
    if _state.get("thread"):
        return
    orphans = _recover()
    _resume_closings()
    t = threading.Thread(target=_loop, args=(orphans,), daemon=True,
                         name="handbrake-worker")
    _state["thread"] = t
    t.start()
    threading.Thread(target=_maintenance_loop, daemon=True,
                     name="codec-forge-maintenance").start()
    threading.Thread(target=_watchdog_loop, daemon=True,
                     name="codec-forge-watchdog").start()
    threading.Thread(target=_ssim_loop, daemon=True,
                     name="codec-forge-ssim").start()
    threading.Thread(target=_jellyfin_auto_loop, daemon=True,
                     name="codec-forge-jellyfin").start()
    threading.Thread(target=_notify_flush_loop, daemon=True,
                     name="codec-forge-avisos").start()


def _recover():
    """Reengancha los trabajos que siguen vivos tras reiniciar la app.

    HandBrakeCLI corre en su propia sesión con la salida a un fichero, así que
    actualizar el código (reiniciar la app) NO lo mata: aquí se recupera su PID y
    se sigue leyendo el log. Solo se marca error si el proceso ya no existe.
    """
    vivos = []
    try:
        conn = db.connect()
        rows = conn.execute("SELECT * FROM jobs WHERE status='running'").fetchall()
        for row in rows:
            job = dict(row)
            if (job.get("worker") or LOCAL_WORKER) != LOCAL_WORKER:
                # corre en otra máquina: su proceso no está aquí, así que no hay
                # nada que reenganchar ni que dar por muerto. Lo vigila _reap_stale
                # con los latidos de esa máquina.
                continue
            cand = job.get("pid")
            pid = int(cand) if cand and _pid_matches_job(cand, job["id"]) else None
            if not pid:
                pid = _find_pid(job["id"])
            _log, exit_path, _script = _job_files(job["id"])
            if pid:
                base_out = os.path.splitext(job.get("out_path") or "")[0]
                mid_tmp = base_out + ".mid.mkv" if base_out else ""
                if mid_tmp and os.path.isfile(mid_tmp):
                    si = _ssim_info(job.get("path"))
                    if si.get("w") and si.get("h") and si.get("dur", 0) > 2:
                        prog = float(job.get("progress") or 0.0)
                        job["_mid"] = {
                            "src": job.get("path"), "tmp": mid_tmp, "si": si,
                            "pendientes": [p for p in (25.0, 50.0) if p > prog],
                            "skip_start": float(cfg.get("ssim_skip_start")
                                                if cfg.get("ssim_skip_start") is not None else 90),
                            "skip_end": float(cfg.get("ssim_skip_end")
                                              if cfg.get("ssim_skip_end") is not None else 90),
                            "ssim_min": float(cfg.get("ssim_min")
                                              if cfg.get("ssim_min") is not None else 0.95),
                            "retry": bool(cfg.get("ssim_retry")),
                            "step": float(cfg.get("ssim_retry_step") or 5),
                            "complete": bool(cfg.get("ssim_complete")),
                            "retried": False,
                        }
                _update(conn, job["id"], pid=pid,
                        message="reenganchado tras reiniciar la app")
                vivos.append((job, pid))
            elif os.path.exists(exit_path) or os.path.exists(_cancel_flag(job["id"])):
                # terminó (o lo cancelaron) mientras la app estaba caída
                vivos.append((job, None))
            else:
                # se cortó de golpe (contenedor matado, apagón): a la cola, sin
                # la salida a medias, en vez de quedarse en error
                _requeue_interrupted(conn, job, _T(
                    "se cortó a medias (la app o el contenedor se cerró)",
                    "cut short (the app or the container went down)"), count=True)
        conn.commit()
        conn.close()
    except Exception:  # noqa: BLE001
        pass
    return vivos


def _spawn_watch(job, pid, out_path, note=""):
    """Apunta el trabajo y lo vigila en su hilo (uno por conversión)."""
    token = object()
    _register_local(job, pid, token)
    job["_token"] = token

    def run():
        try:
            _watch(job["id"], job, pid, out_path, note)
        except Exception as e:  # noqa: BLE001
            try:
                conn = db.connect()
                _update_if(conn, job["id"], "running", status="error", finished=time.time(),
                           message=f"{type(e).__name__}: {e}"[:250])
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        finally:
            with _lock:
                st = _local.get(job["id"])
                if st is not None and st.get("token") is token:
                    _local.pop(job["id"], None)
    threading.Thread(target=run, daemon=True, name="job-%s" % job["id"]).start()


def _machine_load(conn, worker):
    """(conversiones en marcha, de ellas sin pausar, ¿hay una prueba?) de esa máquina."""
    normales = activas = 0
    en_prueba = False
    for r in conn.execute(
            "SELECT COALESCE(kind, '') AS kind, (COALESCE(pause_requested, 0) = 1"
            " OR COALESCE(pause_manual, 0) = 1 OR COALESCE(pause_auto, 0) = 1"
            " OR COALESCE(pause_test, 0) = 1) AS en_pausa"
            " FROM jobs WHERE status = 'running'"
            " AND COALESCE(worker, ?) = ? AND finish_rc IS NULL", (LOCAL_WORKER, worker)):
        if r["kind"] == "test":
            en_prueba = True
            continue
        normales += 1
        activas += 0 if r["en_pausa"] else 1
    return normales, activas, en_prueba


def test_slot(worker):
    """¿Puede un agente lleno pedir una prueba? Con «Poder ejecutar pruebas
    mientras codificas», siempre; sin él, si lo que lo llena está en pausa."""
    if tests_while_encoding():
        return True
    conn = db.connect()
    try:
        normales, activas, _prueba = _machine_load(conn, worker)
    finally:
        conn.close()
    return activas < normales and activas < worker_slots(worker)


def tests_blocked():
    """¿Hay pruebas en cola esperando a que acabe una conversión, por tener
    desmarcado «Poder ejecutar pruebas mientras codificas»? La web lo dice: si
    no, parece que no se pueden hacer a la vez."""
    if tests_while_encoding() or queue_hold():
        return False
    conn = db.connect()
    try:
        maquinas = [r[0] for r in conn.execute(
            "SELECT DISTINCT COALESCE(worker, ?) FROM jobs"
            " WHERE kind = 'test' AND status = 'queued'", (LOCAL_WORKER,))]
        for w in maquinas:
            _normales, activas, en_prueba = _machine_load(conn, w)
            if not en_prueba and activas >= worker_slots(w):
                return True
        return False
    finally:
        conn.close()


def _pick(conn, worker, sin_mirar_huecos=False):
    """Siguiente trabajo para una máquina, mirando huecos, pruebas y la pausa.

    - Con «Pausar cola», nada: ni trabajos ni pruebas.
    - Las pruebas de conversión van antes que la cola: se lanzan para decidir
      qué encolar. De una en una por máquina, si hay un hueco sin usar (una
      conversión en pausa no gasta máquina) o, con el ajuste «Poder ejecutar
      pruebas mientras codificas», aunque esté llena.
    - Un trabajo normal solo si hay hueco (los que están en pausa ocupan el
      suyo: siguen siendo un trabajo en marcha). Si las pruebas pausan la
      conversión, tampoco empieza otra mientras dura una.
    """
    if queue_hold():
        return None
    huecos = worker_slots(worker)
    normales, activas, en_prueba = _machine_load(conn, worker)
    if not en_prueba and (sin_mirar_huecos or activas < huecos or tests_while_encoding()):
        job = _first_doable(conn, worker, only_tests=True)
        if job:
            return job
    if normales >= huecos and not sin_mirar_huecos:
        return None
    if en_prueba and pause_encode_on_test():
        return None
    return _first_doable(conn, worker, skip_tests=True)


def _local_pick(conn):
    return _pick(conn, LOCAL_WORKER)


def _loop(orphans=()):
    """Reparte la cola de este servidor: lanza trabajos mientras queden huecos
    (Ajustes → Conversiones a la vez) y cada uno se vigila en su hilo."""
    for job, pid in orphans:
        _spawn_watch(job, pid, job.get("out_path"), "")
    ultimo_afinado = 0.0
    while True:
        job = None
        try:
            if _state.get("shutting"):
                time.sleep(1)
                continue
            if time.time() - ultimo_afinado >= 5:
                ultimo_afinado = time.time()
                _tune_reconcile()
            _reap_stale()
            # con la cola encadenada el análisis de calidad no encontraba hueco
            # nunca (una conversión a la vez) y se quedaba días esperando: se
            # hace aquí, entre trabajo y trabajo, antes de coger el siguiente
            try:
                _ssim_tick(bloqueante=not local_running())
            except Exception:  # noqa: BLE001
                pass
            conn = db.connect()
            job = _local_pick(conn)
            conn.close()
            if not job:
                _set(paused=None)
                time.sleep(1)
                continue
            if jf_pause() and pause_hits(LOCAL_WORKER):
                busy, why, _m = jellyfin_transcode_state()
                if busy:
                    _set(paused=f"{media_names()} transcodificando — {why}")
                    time.sleep(15)
                    continue
            _set(paused=None)
            es_prueba = (job.get("kind") or "") == "test"
            iniciado = False
            try:
                if es_prueba:
                    _pause_for_test(LOCAL_WORKER)
                iniciado = _run(job)   # prepara y lanza; el seguimiento va en su hilo
            finally:
                # si la prueba no llegó a arrancar (falla la preparación,
                # HandBrake ausente, cancelada antes), no dejamos congelado
                # el encode en marcha que se pausó para ella
                if es_prueba and not iniciado:
                    _resume_test_pause(LOCAL_WORKER)
        except Exception as e:  # noqa: BLE001
            time.sleep(3)
            if not job:
                continue
            try:
                conn = db.connect()
                _update(conn, job["id"], status="error", finished=time.time(),
                        message=f"{type(e).__name__}: {e}")
                conn.close()
            except Exception:  # noqa: BLE001
                pass


def _preset_audio_cfg(preset_full):
    """Ficha del preset (idiomas, encoder, mask, fallback...) o {} si no existe."""
    for p in load_presets():
        if p["full"] == preset_full:
            return p
    return {}


def _audio_bitrate_estimate(path, idx, packets=600):
    """Bitrate medio (kbps) muestreando paquetes: en MKV casi nunca hay bit_rate."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:%d" % idx,
             "-read_intervals", "%%+#%d" % packets,
             "-show_entries", "packet=size,duration_time", "-of", "json", path],
            capture_output=True, text=True, timeout=120,
        )
        pk = json.loads(r.stdout or "{}").get("packets") or []
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    size = dur = 0.0
    for s in pk:
        try:
            size += float(s.get("size") or 0)
            dur += float(s.get("duration_time") or 0)
        except (TypeError, ValueError):
            continue
    if dur <= 0 or size <= 0:
        return None
    return int(size * 8 / dur / 1000)


# Lecturas de pistas recientes, por (ruta, mtime, tamaño): la previsualización
# y _audio_plan leen el mismo fichero varias veces seguidas (y con 1000 ficheros
# marcados, ffprobe es lo que más tarda). Si el fichero cambia, cambia la clave.
_TRACKS_CACHE = {}
_TRACKS_LOCK = threading.Lock()
_TRACKS_MAX = 5000


def _tracks_cached(kind, path, read):
    try:
        st = os.stat(path)
        key = (kind, path, st.st_mtime_ns, st.st_size)
    except OSError:
        return read(path)
    with _TRACKS_LOCK:
        hit = _TRACKS_CACHE.get(key)
    if hit is not None:
        return copy.deepcopy(hit)
    val = read(path)
    if val is not None:
        with _TRACKS_LOCK:
            if len(_TRACKS_CACHE) >= _TRACKS_MAX:
                _TRACKS_CACHE.clear()
            _TRACKS_CACHE[key] = copy.deepcopy(val)
    return val


def _audio_tracks(path):
    """Pistas de audio en orden: n (1-based), idioma, canales, códec y kbps.

    Devuelve None si ffprobe no pudo leer el fichero.
    """
    return _tracks_cached("a", path, _read_audio_tracks)


def _read_audio_tracks(path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a",
             "-show_entries",
             "stream=index,codec_type,codec_name,profile,channels,bit_rate"
             ":stream_tags=language,BPS,title:stream_disposition=default,comment",
             "-of", "json", path],
            capture_output=True, text=True, timeout=90,
        )
        data = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    tracks = []
    for s in data.get("streams", []):
        if s.get("codec_type") not in (None, "audio"):
            continue
        tags = s.get("tags") or {}
        lang = (tags.get("language") or "").strip().lower()
        lang = _LANG_ALIAS.get(lang, lang) or "und"
        br = None
        for raw in (s.get("bit_rate"), tags.get("BPS"), tags.get("BPS-eng")):
            try:
                val = int(float(raw))
            except (TypeError, ValueError):
                continue
            if val > 0:
                br = int(val / 1000)
                break
        disp = s.get("disposition") or {}
        tracks.append({
            "n": len(tracks) + 1,
            "lang": lang,
            "channels": int(s.get("channels") or 0),
            "codec": (s.get("codec_name") or "").lower(),
            "profile": s.get("profile") or "",
            "br": br,
            "title": (tags.get("title") or "").strip(),
            "default": bool(disp.get("default")),
            "comment": bool(disp.get("comment")),
        })
    return tracks


def _audio_plan(path, preset_full):
    """Argumentos de audio para HandBrakeCLI + nota para la cola.

    Los idiomas preferidos y el comportamiento salen de los ajustes de la web
    (Ajustes → Audio); si no hay ninguno configurado se usan los del perfil.
    El perfil puede pedir: primera de cada idioma, primera de menor tamaño,
    primera de mayor tamaño o todas las de esos idiomas. Si el perfil es
    antiguo hereda la regla global "preferir la más ligera", que elige la más
    ligera entre las del máximo de canales.
    """
    tracks = _audio_tracks(path)
    if not tracks:
        return [], ""
    pcfg = _preset_audio_cfg(preset_full)
    wanted = [_LANG_ALIAS.get(x, x) for x in (cfg.audio_langs() or (pcfg.get("audio_langs") or []))]
    if not wanted:
        return [], ""          # sin idiomas configurados: no se toca el audio

    present = [t["lang"] for t in tracks if t["lang"] != "und"]
    keep = [l for l in wanted if l in present]
    if not keep:
        mode = cfg.get("audio_fallback") or "all"
        if mode == "none":
            return [], " (sin pista en %s)" % ", ".join(wanted)
        if mode == "first":
            # solo el audio principal: la primera pista del fichero
            keep = [tracks[0]["lang"]] if tracks else []
        else:
            keep = sorted(set(present)) or ["und"]

    # Modo de selección: el del perfil si se eligió explícitamente en el
    # editor; los perfiles antiguos mantienen la regla global de Ajustes.
    if pcfg.get("audio_tracks_explicit"):
        mode = pcfg.get("audio_tracks") or "first"
    elif (pcfg.get("audio_behavior") or "first") == "all":
        mode = "all"
    elif cfg.get("audio_prefer_lightest"):
        mode = "first_small"
    else:
        mode = "first"

    chosen, first = [], []
    for lang in keep:
        cand = sorted([t for t in tracks if t["lang"] == lang], key=lambda t: t["n"])
        if not cand:
            continue
        first.append(cand[0])
        if mode == "all":
            chosen.extend(cand)
            continue
        if mode == "first":
            chosen.append(cand[0])
            continue
        for t in cand:
            if t["br"] is None:
                est = _audio_bitrate_estimate(path, t["n"] - 1)
                if est:
                    t["br"] = est
        if mode == "first_big":
            chosen.append(max(cand, key=lambda t: (t["br"] if t["br"] is not None else -1, -t["n"])))
        elif mode == "first_small":
            chosen.append(min(cand, key=lambda t: (t["br"] if t["br"] is not None else 10 ** 9, t["n"])))
        else:
            chosen.append(cand[0])
    if not chosen:
        return [], ""

    first_idx = [t["n"] for t in sorted(first, key=lambda t: t["n"])]
    idx = [t["n"] for t in sorted(chosen, key=lambda t: t["n"])]
    lang_arg = ",".join(keep) if keep != ["und"] else "any"

    if mode != "all" and idx == first_idx:
        # la elección coincide con la de HandBrake: dejamos que el preset mande
        note = ""
        if not (set(keep) & set(wanted)):
            note = " (audio en %s, fuera de los idiomas configurados)" % lang_arg
        return ["--audio-lang-list", lang_arg], note

    # elegimos pistas concretas: hay que repetir el encoder del preset, porque
    # --audio descarta sus ajustes de audio (y sin esto saldría mp3 160)
    args = ["--audio", ",".join(str(i) for i in idx)]
    enc = (pcfg.get("audio_encoder") or "").lower()
    mask = [m.split(":", 1)[1] for m in (pcfg.get("audio_copy_mask") or []) if ":" in m]
    if enc == "copy" and mask:
        args += ["-E", "copy", "--audio-copy-mask", ",".join(mask)]
        if pcfg.get("audio_fallback"):
            args += ["--audio-fallback", pcfg["audio_fallback"]]
    elif enc:
        args += ["-E", enc]
    if pcfg.get("audio_bitrate"):
        args += ["-B", str(int(pcfg["audio_bitrate"]))]
    if pcfg.get("audio_mixdown"):
        args += ["--mixdown", pcfg["audio_mixdown"]]

    desc = ", ".join(
        "%s: pista %d (%s %s%s)" % (
            t["lang"], t["n"], t["codec"],
            ("%d kbps" % t["br"]) if t["br"] else "bitrate ?",
            "" if t["channels"] in (0, 2) else " %dch" % t["channels"],
        )
        for t in sorted(chosen, key=lambda t: t["n"])
    )
    etiqueta = {"all": "todas las pistas", "first_big": "audio más pesado",
                "first_small": "audio más ligero"}.get(mode, "audio elegido")
    return args, " (%s — %s)" % (etiqueta, desc)


# ---------------------------------------------------------------- previsualización de pistas
# Qué pistas tendrá la salida, calculado ANTES de encolar con las mismas reglas
# que HandBrake (selección por idioma + lista de codificadores + passthru). Un
# perfil con AudioList vacía o un passthru sin fallback dejaba la conversión sin
# audio y solo se sabía al verificarla, después de horas convirtiendo.

# códec de ffprobe -> nombre de passthru de HandBrake (copy:<nombre>)
_HB_COPY = {"aac": "aac", "ac3": "ac3", "eac3": "eac3", "dts": "dts",
            "truehd": "truehd", "mp3": "mp3", "mp2": "mp2", "flac": "flac", "opus": "opus"}
# subtítulos de imagen: MP4 no los admite salvo quemados
_BITMAP_SUBS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}


def _sub_tracks(path):
    """Pistas de subtítulos en orden: n, idioma, códec y si son forzadas. None si falla."""
    return _tracks_cached("s", path, _read_sub_tracks)


def _read_sub_tracks(path):
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "s",
             "-show_entries", "stream=index,codec_name:stream_tags=language,title"
             ":stream_disposition=forced,default",
             "-of", "json", path],
            capture_output=True, text=True, timeout=90,
        )
        data = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None
    out = []
    for st in data.get("streams", []):
        lang = ((st.get("tags") or {}).get("language") or "").strip().lower()
        out.append({"n": len(out) + 1, "lang": _LANG_ALIAS.get(lang, lang) or "und",
                    "codec": (st.get("codec_name") or "").lower(),
                    "forced": bool((st.get("disposition") or {}).get("forced")),
                    "default": bool((st.get("disposition") or {}).get("default")),
                    "title": ((st.get("tags") or {}).get("title") or "").strip()})
    return out


def _hb_select(tracks, langs, behavior, first_if_none):
    """Pistas que elige HandBrake por idioma (AudioTrackSelectionBehavior y similares)."""
    if behavior == "none" or not tracks:
        return []
    if not langs or "any" in langs:
        return list(tracks) if behavior == "all" else tracks[:1]
    sel = []
    for lang in langs:
        match = [t for t in tracks if t["lang"] == lang and t not in sel]
        sel += match if behavior == "all" else match[:1]
    if not sel and first_if_none:
        sel = tracks[:1]           # ninguna casa: HandBrake se queda con la primera
    return sel


def _hb_encode(enc, codec, mask, fallback):
    """Cómo sale una pista con ese codificador: 'copia ac3', 'av_aac'…

    Si no se puede copiar se usa el códec de reserva; con «none» o sin él,
    HandBrake (1.9) recodifica a AAC: no descarta la pista (comprobado).
    """
    enc = (enc or "").lower()
    if not enc.startswith("copy"):
        return enc or "av_aac"
    if ":" in enc:
        allowed = [enc.split(":", 1)[1]]
    else:
        # passthru automático: lo que permita AudioCopyMask (vacía = todo)
        allowed = [m.split(":", 1)[1] for m in mask if ":" in m] or list(_HB_COPY.values()) + ["dtshd"]
    hb = _HB_COPY.get(codec)
    if hb and (hb in allowed or (hb == "dts" and "dtshd" in allowed)):
        return f"copia {hb}"
    fb = (fallback or "").lower()
    return fb if fb not in ("", "none") else "av_aac"





def _sub_cfg(pcfg):
    """(idiomas, comportamiento, ¿lo fija Ajustes?) de subtítulos para un perfil.

    Ajustes → Subtítulos manda sobre el perfil: con idiomas y sin modo se
    conservan todas las pistas de esos idiomas (si el perfil tenía «ninguno», los
    idiomas no servirían de nada).
    """
    langs = [_LANG_ALIAS.get(x, x) for x in cfg.sub_langs()]
    mode = cfg.get("sub_mode") or ""
    if mode == "none":
        return [], "none", True
    if langs or mode:
        return langs, mode or "all", True
    return pcfg.get("sub_langs") or [], pcfg.get("sub_behavior") or "none", False


def _sub_args(preset_full):
    """Argumentos de subtítulos para HandBrakeCLI según Ajustes (vacío = el perfil)."""
    langs, behavior, propio = _sub_cfg(_preset_audio_cfg(preset_full))
    if not propio:
        return []
    if behavior == "none":
        return ["--subtitle", "none"]
    return ["--subtitle-lang-list", ",".join(langs) or "any",
            "--all-subtitles" if behavior == "all" else "--first-subtitle"]


# ------------------------------------------------ pistas elegidas a mano
# Al encolar se pueden elegir las pistas de cada fichero y, para cada pista de
# audio, cómo sale (como en la pestaña de audio de HandBrake): copiarla o
# recodificarla con un códec, bitrate y mezcla. Se guarda en jobs.track_sel y
# manda sobre las reglas del perfil y de Ajustes solo en ese trabajo.
#
#   {"audio": [{"n": 1, "enc": "copy"|"opus"|…, "br": 384|None, "mix": "5point1"|…}],
#    "subs":  [{"n": 2, "burn": False, "forced": False, "default": False}]}
#
# El orden de "audio" es el de la salida: la primera es la principal (HandBrake
# marca como predeterminada la primera pista de audio). Una misma pista puede
# salir dos veces (p. ej. copiada y en estéreo).
SEL_AUDIO_ENC = ("copy", "opus", "av_aac", "eac3", "ac3", "flac24", "mp3", "vorbis")
SEL_MIXDOWN = ("mono", "stereo", "dpl2", "5point1", "6point1", "7point1")
SEL_MAX_AUDIO = 16
SEL_MAX_SUBS = 32
# en MP4 no caben ni TrueHD ni DTS (ni copiados ni de ninguna forma: se recodifican)
_SEL_NO_MP4 = {"truehd", "dts", "dtshd"}
_SEL_NO_MP4_ENC = {"vorbis", "flac24"}


def _copy_target(t):
    """«copy:xxx» de HandBrake para copiar esa pista tal cual, o None si no se puede."""
    codec = (t.get("codec") or "").lower()
    if codec == "dts" and re.search(r"HD|MA|X", t.get("profile") or "", re.I):
        return "copy:dtshd"
    hb = _HB_COPY.get(codec)
    return f"copy:{hb}" if hb else None


def sel_default_mix(enc, channels):
    """Mezcla por defecto al recodificar: la del original, hasta lo que admite el códec."""
    tope = {"ac3": 6, "eac3": 8, "opus": 8, "av_aac": 6, "flac24": 8, "vorbis": 8, "mp3": 2}.get(enc, 2)
    ch = min(int(channels or 2), tope)
    if ch >= 8:
        return "7point1"
    if ch >= 6:
        return "5point1"
    return "mono" if ch == 1 else "stereo"


def sel_default_bitrate(enc, mix):
    """kbps por defecto de cada códec según la mezcla (los de HandBrake, redondeados)."""
    canales = {"mono": 1, "stereo": 2, "dpl2": 2, "5point1": 6, "6point1": 7, "7point1": 8}.get(mix, 2)
    tabla = {"opus": {1: 96, 2: 128, 6: 256, 7: 320, 8: 384},
             "av_aac": {1: 96, 2: 160, 6: 384, 7: 448, 8: 512},
             "ac3": {1: 96, 2: 192, 6: 448},
             "eac3": {1: 96, 2: 224, 6: 640, 7: 768, 8: 768},
             "mp3": {1: 128, 2: 192}, "vorbis": {1: 96, 2: 160, 6: 384, 7: 448, 8: 512}}
    filas = tabla.get(enc)
    if not filas:
        return None                     # copia o sin pérdida: no se fija
    return filas.get(canales) or filas[max(k for k in filas if k <= canales)]


def clean_selection(sel, path, preset_full):
    """Valida y completa una selección de pistas para ese fichero y perfil.

    Devuelve (selección limpia, None) o (None, error). None/{} = usar el perfil.
    """
    if not sel:
        return None, None
    if not isinstance(sel, dict):
        return None, _T("selección de pistas no válida", "invalid track selection")
    a_src = _audio_tracks(path)
    if a_src is None:
        return None, _T("no se pudieron leer las pistas del fichero", "could not read the file's tracks")
    s_src = _sub_tracks(path) or []
    pcfg = _preset_audio_cfg(preset_full) or {}
    mp4 = (pcfg.get("format") or "").endswith("mp4")
    audio, subs = [], []
    for a in (sel.get("audio") or [])[:SEL_MAX_AUDIO]:
        try:
            n = int(a.get("n"))
        except (TypeError, ValueError, AttributeError):
            return None, _T("pista de audio no válida", "invalid audio track")
        if not 1 <= n <= len(a_src):
            return None, _T(f"el fichero no tiene la pista de audio {n}",
                            f"the file has no audio track {n}")
        t = a_src[n - 1]
        enc = str(a.get("enc") or "copy").lower()
        if enc not in SEL_AUDIO_ENC:
            return None, _T(f"códec de audio no válido: {enc}", f"invalid audio codec: {enc}")
        if enc == "copy":
            destino = _copy_target(t)
            if not destino:
                return None, _T(f"la pista {n} ({t['codec']}) no se puede copiar: elige un códec",
                                f"track {n} ({t['codec']}) cannot be copied: pick a codec")
            if mp4 and destino.split(":", 1)[1] in _SEL_NO_MP4:
                return None, _T(f"MP4 no admite {t['codec'].upper()}: recodifica la pista {n}",
                                f"MP4 cannot hold {t['codec'].upper()}: re-encode track {n}")
            audio.append({"n": n, "enc": "copy", "br": None, "mix": "none"})
            continue
        if mp4 and enc in _SEL_NO_MP4_ENC:
            return None, _T(f"MP4 no admite {enc}", f"MP4 cannot hold {enc}")
        mix = str(a.get("mix") or "").lower() or sel_default_mix(enc, t["channels"])
        if mix not in SEL_MIXDOWN:
            return None, _T(f"mezcla no válida: {mix}", f"invalid mixdown: {mix}")
        if enc == "mp3" and mix not in ("mono", "stereo", "dpl2"):
            return None, _T("MP3 solo admite mono o estéreo", "MP3 only supports mono or stereo")
        if enc == "ac3" and mix in ("6point1", "7point1"):
            return None, _T("AC3 llega como mucho a 5.1", "AC3 goes up to 5.1")
        br = a.get("br")
        if enc == "flac24":
            br = None
        elif br in (None, "", 0):
            br = sel_default_bitrate(enc, mix)
        else:
            try:
                br = int(br)
            except (TypeError, ValueError):
                return None, _T("bitrate no válido", "invalid bitrate")
            if not 32 <= br <= 1536:
                return None, _T("el bitrate va de 32 a 1536 kbps", "bitrate must be 32–1536 kbps")
        audio.append({"n": n, "enc": enc, "br": br, "mix": mix})
    quemadas = 0
    por_defecto = 0
    vistos = set()
    for x in (sel.get("subs") or [])[:SEL_MAX_SUBS]:
        try:
            n = int(x.get("n"))
        except (TypeError, ValueError, AttributeError):
            return None, _T("pista de subtítulos no válida", "invalid subtitle track")
        if not 1 <= n <= len(s_src) or n in vistos:
            return None, _T(f"pista de subtítulos {n} no válida", f"invalid subtitle track {n}")
        vistos.add(n)
        burn, forced, default = bool(x.get("burn")), bool(x.get("forced")), bool(x.get("default"))
        quemadas += burn
        por_defecto += default and not burn
        if forced and s_src[n - 1]["codec"] not in _BITMAP_SUBS:
            # HandBrake filtra los forzados frase a frase, y eso solo existe en
            # los de imagen (PGS, VobSub): un SRT saldría vacío
            return None, _T(f"«solo los forzados» solo vale para subtítulos de imagen (pista {n})",
                            f"“forced only” only works with image subtitles (track {n})")
        if mp4 and not burn and s_src[n - 1]["codec"] in _BITMAP_SUBS:
            return None, _T(f"MP4 no admite subtítulos de imagen: quema o quita la pista {n}",
                            f"MP4 cannot hold image subtitles: burn or drop track {n}")
        subs.append({"n": n, "burn": burn, "forced": forced, "default": default and not burn})
    if quemadas > 1:
        return None, _T("solo se puede quemar una pista de subtítulos",
                        "only one subtitle track can be burned in")
    if por_defecto > 1:
        return None, _T("solo una pista de subtítulos puede ir por defecto",
                        "only one subtitle track can be the default")
    # ordenadas por pista: --subtitle-burned/default/forced numeran la lista
    # de salida, y HandBrake la saca en el orden del fichero, no en el que se
    # envíe. Así una llamada por API con las pistas al revés quema la misma.
    subs.sort(key=lambda x: x["n"])
    return {"audio": audio, "subs": subs}, None


def _sel_args(sel, path, preset_full):
    """Argumentos de HandBrakeCLI para una selección ya validada."""
    a_src = _audio_tracks(path) or []
    pcfg = _preset_audio_cfg(preset_full) or {}
    args = []
    audio = sel.get("audio") or []
    if not audio:
        args += ["--audio", "none"]
    else:
        encs = []
        for a in audio:
            if a["enc"] == "copy":
                t = a_src[a["n"] - 1] if a["n"] <= len(a_src) else {}
                encs.append(_copy_target(t) or "copy")
            else:
                encs.append(a["enc"])
        fb = (pcfg.get("audio_fallback") or "").lower()
        args += ["--audio", ",".join(str(a["n"]) for a in audio),
                 "-E", ",".join(encs),
                 "-B", ",".join(str(a["br"] or 0) for a in audio),
                 "--mixdown", ",".join(a["mix"] or "none" for a in audio),
                 # «copy:xxx» explícito: la máscara del perfil no debe impedirlo
                 "--audio-copy-mask", ",".join(sorted({e.split(":", 1)[1] for e in encs
                                                       if e.startswith("copy:")}) or ["aac"]),
                 "--audio-fallback", fb if fb and fb != "none" else "av_aac"]
    subs = sel.get("subs") or []
    if not subs:
        args += ["--subtitle", "none"]
    else:
        args += ["--subtitle", ",".join(str(x["n"]) for x in subs)]
        quema = next((i for i, x in enumerate(subs, 1) if x.get("burn")), None)
        args += ["--subtitle-burned=%s" % (quema or "none")]
        defecto = next((i for i, x in enumerate(subs, 1) if x.get("default")), None)
        args += ["--subtitle-default=%s" % (defecto or "none")]
        forzadas = [str(i) for i, x in enumerate(subs, 1) if x.get("forced")]
        if forzadas:
            args += ["--subtitle-forced=%s" % ",".join(forzadas)]
    return args


_MIX_CH = {"mono": 1, "stereo": 2, "dpl2": 2, "5point1": 6, "6point1": 7, "7point1": 8}


def _preview_sel(res, sel, a_src, s_src, pcfg):
    """preview_tracks con pistas elegidas a mano: sale exactamente lo elegido."""
    for a in sel.get("audio") or []:
        if not 1 <= a["n"] <= len(a_src):
            continue
        t = a_src[a["n"] - 1]
        if a["enc"] == "copy":
            how = "copia " + (_copy_target(t) or "copy").split(":")[-1]
            ch = t["channels"]
        else:
            how = a["enc"]
            ch = _MIX_CH.get(a.get("mix"), t["channels"])
        res["audio_out"].append({"n": a["n"], "lang": t["lang"], "codec": t["codec"],
                                 "how": how, "channels": ch, "enc": a["enc"],
                                 "br": a.get("br"), "mix": a.get("mix")})
    if a_src and not res["audio_out"]:
        res["warnings"].insert(0, _T("la salida NO tendrá audio", "the output will have NO audio"))
    for x in sel.get("subs") or []:
        if not 1 <= x["n"] <= len(s_src):
            continue
        t = s_src[x["n"] - 1]
        res["subs_out"].append({"n": x["n"], "lang": t["lang"], "codec": t["codec"],
                                "how": "quemado" if x.get("burn") else "copia"})
    res["note"] = _T("pistas elegidas a mano", "tracks picked by hand")
    res["manual"] = True
    return res


def job_selection(job):
    """La selección de pistas guardada en un trabajo (dict) o None."""
    raw = job.get("track_sel") if job else None
    if not raw:
        return None
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else None
    except (TypeError, ValueError):
        return None


# HandBrake (1.8 y posteriores, comprobado con 1.9.2) pasa los metadatos
# dinámicos (Dolby Vision y HDR10+) solo con estos codificadores; con los demás
# se quedan por el camino. No tiene opción para cambiarlo.
HDR_DYNAMIC_ENCODERS = {"x265_10bit", "x265_12bit", "svt_av1_10bit"}


def _hdr_info(path):
    """(etiqueta HDR del original, perfil Dolby Vision) — (None, None) si es SDR.

    Usa lo que guardó el escaneo; solo vuelve a mirar el fichero si no está en
    la base o si es Dolby Vision (hace falta su perfil, que no se guarda).
    """
    conn = db.connect()
    try:
        fila = conn.execute("SELECT hdr FROM files WHERE path = ?", (path,)).fetchone()
    finally:
        conn.close()
    if fila is not None and fila["hdr"] != "DV":
        return fila["hdr"] or None, None
    try:
        r = subprocess.run(
            # -show_streams, como el escaneo: así trae side_data_list (Dolby Vision)
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json",
             "-show_streams", path],
            capture_output=True, text=True, timeout=60)
        v = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return (fila["hdr"] if fila is not None else None), None
    perfil = None
    for sd in v.get("side_data_list") or []:
        if sd.get("dv_profile") is not None:
            try:
                perfil = int(sd["dv_profile"])
            except (TypeError, ValueError):
                pass
    return scanner._hdr_label(v), perfil


def hdr_warnings(path, preset_full):
    """Avisos si el perfil va a estropear el HDR o el Dolby Vision del original."""
    label, dv_profile = _hdr_info(path)
    if not label:
        return []
    nodo = _preset_node(preset_full) or {}
    enc = str(nodo.get("VideoEncoder") or "")
    if not enc:
        return []
    avisos = []
    if not re.search(r"(10|12)bit", enc):
        avisos.append(_T(
            f"el original es {label} y el perfil codifica en 8 bits ({enc}): se pierde el HDR "
            f"y los colores saldrán lavados; usa un codificador de 10 bits",
            f"the source is {label} and the profile encodes in 8 bits ({enc}): HDR is lost "
            f"and colours will look washed out; use a 10-bit encoder"))
    elif label == "DV" and enc not in HDR_DYNAMIC_ENCODERS:
        if dv_profile == 5:
            avisos.append(_T(
                f"el original es Dolby Vision perfil 5 y {enc} no conserva Dolby Vision: "
                f"ese perfil no tiene capa HDR10 de respaldo y los colores saldrán mal "
                f"(verdes o morados); usa x265 o SVT-AV1 de 10 bits",
                f"the source is Dolby Vision profile 5 and {enc} does not keep Dolby Vision: "
                f"that profile has no HDR10 fallback layer and colours will be wrong "
                f"(green or purple); use 10-bit x265 or SVT-AV1"))
        else:
            avisos.append(_T(
                f"el original es Dolby Vision y {enc} no lo conserva: se queda en HDR10 "
                f"(solo x265 y SVT-AV1 de 10 bits pasan Dolby Vision y HDR10+)",
                f"the source is Dolby Vision and {enc} does not keep it: it becomes HDR10 "
                f"(only 10-bit x265 and SVT-AV1 pass Dolby Vision and HDR10+ through)"))
    return avisos


def _field_order(path):
    """Orden de los campos del original (ver scanner.field_order).

    Las filas escaneadas antes de guardar el dato se miran ahora y se completan,
    sin obligar a reescanear la biblioteca entera.
    """
    conn = db.connect()
    try:
        fila = conn.execute("SELECT field_order FROM files WHERE path = ?", (path,)).fetchone()
        if fila is not None and fila["field_order"] is not None:
            return fila["field_order"]
        try:
            orden = scanner.field_order(_vstream(_probe(path)) or {})
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            return ""
        if fila is not None:
            conn.execute("UPDATE files SET field_order = ? WHERE path = ?", (orden, path))
            conn.commit()
        return orden
    finally:
        conn.close()


INTERLACED = ("tt", "bb", "tb", "bt")
# con --comb-detect, Decomb solo toca los fotogramas en los que ve rayas
DEINTERLACE_ARGS = ["--comb-detect", "--decomb"]


def adds_deinterlace(path, preset_full):
    """¿Hay que añadir el filtro? Original marcado como entrelazado y perfil que
    no desentrelaza. Si el perfil ya lleva su filtro, manda el perfil."""
    nodo = _preset_node(preset_full) or {}
    if str(nodo.get("PictureDeinterlaceFilter") or "off").lower() != "off":
        return False
    return _field_order(path) in INTERLACED


def video_notes(path, preset_full):
    """Lo que la app hará con la imagen por su cuenta (no son problemas)."""
    if not adds_deinterlace(path, preset_full):
        return []
    return [_T("original entrelazado: se desentrelaza al convertir (Decomb), "
               "porque el perfil no lo hace",
               "interlaced source: it will be deinterlaced while converting (Decomb), "
               "because the profile does not do it")]


def preview_tracks(path, preset_full, sel=None):
    """Pistas de audio y subtítulos previstas para la salida. No toca nada.

    Devuelve {audio_in, audio_out, subs_in, subs_out, audio_src, subs_src,
    warnings, note}. Cada pista de salida: {n, lang, codec, how, enc, br, mix};
    `how` dice si se copia, se recodifica o se quema y `n` es la pista de
    origen. Con `sel` (pistas elegidas a mano) sale lo elegido, no lo del perfil.
    """
    pcfg = _preset_audio_cfg(preset_full)
    if not pcfg:
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    a_src = _audio_tracks(path)
    s_src = _sub_tracks(path)
    res = {"audio_in": len(a_src or []), "audio_out": [], "subs_in": len(s_src or []),
           "subs_out": [], "warnings": [], "note": "",
           "audio_src": a_src or [], "subs_src": s_src or []}
    if a_src is None:
        res["warnings"].append(_T("ffprobe no pudo leer el fichero", "ffprobe could not read the file"))
        return res
    # aparte de `warnings`: no depende de las pistas y la web lo enseña arriba
    for clave, mirar in (("hdr", hdr_warnings), ("info", video_notes)):
        try:
            res[clave] = mirar(path, preset_full)
        except Exception:  # noqa: BLE001
            res[clave] = []
    if sel:
        return _preview_sel(res, sel, a_src, s_src or [], pcfg)

    mask = pcfg.get("audio_copy_mask") or []
    fallback = pcfg.get("audio_fallback")
    args, note = _audio_plan(path, preset_full) if a_src else ([], "")
    res["note"] = note.strip(" ()")
    if "--audio" in args:
        # pistas concretas elegidas por la app, todas con el mismo codificador
        idx = [int(x) for x in args[args.index("--audio") + 1].split(",")]
        enc = args[args.index("-E") + 1] if "-E" in args else (pcfg.get("audio_encoder") or "")
        fb = args[args.index("--audio-fallback") + 1] if "--audio-fallback" in args else fallback
        chosen = [t for t in a_src if t["n"] in idx]
        encoders = [enc]

    else:
        langs = pcfg.get("audio_langs") or []
        if "--audio-lang-list" in args:
            langs = args[args.index("--audio-lang-list") + 1].split(",")
        behavior = pcfg.get("audio_behavior") or "first"
        if "--audio-lang-list" in args and behavior == "none":
            behavior = "first"     # con la lista de idiomas de la app HandBrake elige igualmente
        chosen = _hb_select(a_src, langs, behavior, True)
        encoders = pcfg.get("audio_list") or []

        fb = fallback
        if a_src and chosen and not encoders:
            res["warnings"].append(_T(
                "el perfil no tiene ningún codificador de audio (AudioList vacía)",
                "the profile has no audio encoder (empty AudioList)"))
    # AudioSecondaryEncoderMode (activado por defecto en HandBrake): solo la
    # primera pista elegida sale con todos los códecs de AudioList; las demás,
    # solo con el primero. Comprobado con HandBrake 1.9.
    solo_primero = bool(pcfg.get("audio_secondary_first", True))
    for n, t in enumerate(chosen):
        for enc in (encoders if n == 0 or not solo_primero else encoders[:1]):
            how = _hb_encode(enc, t["codec"], mask, fb)
            copia = how.startswith("copia")
            res["audio_out"].append({"n": t["n"], "lang": t["lang"], "codec": t["codec"],
                                     "how": how, "channels": t["channels"],
                                     "enc": "copy" if copia else how,
                                     "br": None if copia else pcfg.get("audio_bitrate"),
                                     "mix": "none" if copia else (pcfg.get("audio_mixdown") or "")})
    if a_src and not res["audio_out"]:
        res["warnings"].insert(0, _T("la salida NO tendrá audio", "the output will have NO audio"))

    if s_src:
        s_langs, s_behavior, _propio = _sub_cfg(pcfg)
        subs = _hb_select(s_src, s_langs, s_behavior, False)
        burn = pcfg.get("sub_burn") or "none"
        quemar = subs[0] if subs and burn in ("first", "foreign_first") else None
        mp4 = (pcfg.get("format") or "").endswith("mp4")
        sin_sitio = []
        for t in subs:
            if t is quemar:
                res["subs_out"].append({"n": t["n"], "lang": t["lang"], "codec": t["codec"],
                                        "how": "quemado"})
            elif mp4 and t["codec"] in _BITMAP_SUBS:
                sin_sitio.append(t)
            else:
                res["subs_out"].append({"n": t["n"], "lang": t["lang"], "codec": t["codec"],
                                        "how": "copia"})
        if sin_sitio:
            res["warnings"].append(_T(
                "MP4 no admite subtítulos de imagen: se pierden %d" % len(sin_sitio),
                "MP4 cannot hold image subtitles: %d dropped" % len(sin_sitio)))
    return res


PREVIEW_MAX = 200        # ficheros por petición: la web los pide por tandas
PREVIEW_THREADS = 6      # ffprobe en paralelo (casi todo es esperar al disco)


def preview_key(item):
    """Lo que sale de un fichero, sin lo que es propio de él (nombre, pistas de
    entrada): ficheros con la misma clave salen igual y se enseñan juntos."""
    # sin el códec de entrada: «ac3 → opus» y «aac → opus» salen igual (y si
    # se copia, `how` ya dice cuál: «copia ac3»)
    audio = ["%s%s → %s" % (a["lang"],
                            " %dch" % a["channels"] if a.get("channels") not in (None, 0, 2) else "",
                            a["how"]) for a in item.get("audio_out") or []]
    subs = ["%s (%s)" % (t["lang"], t["how"]) if t["how"] != "copia" else t["lang"]
            for t in item.get("subs_out") or []]
    return json.dumps([audio, subs, item.get("warnings") or []], ensure_ascii=False)


def preview_many(paths, preset_full, limit=PREVIEW_MAX, worker=None):
    """Previsualización de varios ficheros, en paralelo. Cada uno lleva `key`
    (ver preview_key) para agruparlos por resultado; si pasan de `limit`, el
    resto sale en `unchecked` y la web los pide en otra tanda."""
    problema = encoder_problem(worker or LOCAL_WORKER, preset_full)
    if not _preset_audio_cfg(preset_full):
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    rutas = [r for r in (library_path(p) for p in paths[:limit]) if r]

    def uno(path):
        item = {"path": path, "name": os.path.basename(path)}
        try:
            item.update(preview_tracks(path, preset_full))
        except Exception as e:  # noqa: BLE001
            item.update(audio_in=0, audio_out=[], subs_in=0, subs_out=[], note="",
                        warnings=[f"{type(e).__name__}: {e}"[:200]])
        item["key"] = preview_key(item)
        return item

    # cada hilo con el contexto de la petición (idioma de los mensajes)
    ctx = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=PREVIEW_THREADS) as pool:
        out = list(pool.map(lambda r: ctx.copy().run(uno, r), rutas))
    return {"items": out, "unchecked": max(0, len(paths) - limit), "machine_problem": problema,
            "track_options": track_options(preset_full)}


def track_options(preset_full):
    """Lo que necesita el selector de pistas de la web: códecs, mezclas, kbps
    por defecto y el formato de salida (MP4 no admite algunas cosas)."""
    pcfg = _preset_audio_cfg(preset_full) or {}
    fmt = pcfg.get("format") or "av_mkv"
    mp4 = fmt.endswith("mp4")
    enc0 = (pcfg.get("audio_encoder") or "").lower()
    return {
        "format": fmt,
        # lo que copia el perfil: para que una regla «para todos» trate igual
        # una pista que añade que las que ya elegía el perfil
        "copy_mask": ([m.split(":", 1)[1] for m in (pcfg.get("audio_copy_mask") or []) if ":" in m]
                      if enc0 == "copy" else ([enc0.split(":", 1)[1]] if enc0.startswith("copy:") else [])),
        "profile_copies": enc0.startswith("copy"),
        "encoders": [e for e in SEL_AUDIO_ENC if not (mp4 and e in _SEL_NO_MP4_ENC)],
        "mixdowns": list(SEL_MIXDOWN),
        "bitrates": {e: {m: sel_default_bitrate(e, m) for m in SEL_MIXDOWN}
                     for e in SEL_AUDIO_ENC},
        "no_copy_mp4": sorted(_SEL_NO_MP4) if mp4 else [],
        "bitmap_subs": sorted(_BITMAP_SUBS),
    }


# ISO 639-1 -> 639-2/B: HandBrake compara con los códigos B, así que una pista
# etiquetada "es" o "ja" nunca casa con el "spa"/"jpn" de AudioLanguageList.
_LANG_ALIAS = {
    "en": "eng", "es": "spa", "ja": "jpn", "fr": "fre", "de": "ger", "it": "ita",
    "pt": "por", "ru": "rus", "ko": "kor", "zh": "chi", "ca": "cat", "pl": "pol",
    "nl": "dut", "sv": "swe", "no": "nor", "nb": "nob", "da": "dan", "fi": "fin",
    "ar": "ara", "hi": "hin", "tr": "tur", "he": "heb", "el": "gre", "cs": "cze",
    # ISO 639-2/T → /B: «deu» y «ger» son el mismo alemán, pero HandBrake y las
    # etiquetas de MKV usan la forma B. Un MP4 trae la T: sin esto, «deu» en
    # Ajustes no casaba nunca con una pista «ger» (ni al revés).
    "deu": "ger", "fra": "fre", "zho": "chi", "nld": "dut", "ces": "cze", "ell": "gre",
    "fas": "per", "ron": "rum", "slk": "slo", "sqi": "alb", "hye": "arm", "eus": "baq",
    "mya": "bur", "kat": "geo", "isl": "ice", "mkd": "mac", "msa": "may", "cym": "wel",
    "bod": "tib",
}


def _expected_codec(preset_full):
    for p in load_presets():
        if p["full"] == preset_full:
            enc = (p.get("encoder") or "").lower()
            if "av1" in enc:
                return "av1"
            if "265" in enc or "hevc" in enc:
                return "hevc"
            if "264" in enc:
                return "h264"
            if "vp9" in enc:
                return "vp9"
    return None


def _probe(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", path],
        capture_output=True, text=True, timeout=180,
    )
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "ffprobe error").strip().splitlines()[-1][:200])
    return json.loads(r.stdout or "{}")


def _vstream(data):
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic"):
            return s
    return None


def _astreams(data):
    return [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]


# Mensajes del muxer "null" que NO indican un problema del fichero: ffmpeg
# redondea los DTS al remuxar y repite valores con fps fraccionarios (23,976).
_RUIDO_MUXER = (
    "non monotonically increasing dts to muxer",
    "Application provided invalid",
    "Last message repeated",
)


def _decodes_clean(path, seconds=15):
    """Decodifica N segundos y descarta el ruido de marcas de tiempo del muxer."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", path, "-t", str(seconds), "-f", "null", "-"],
            capture_output=True, text=True, timeout=1800,
        )
    except subprocess.TimeoutExpired:
        return False, "timeout al decodificar"
    lineas = [l for l in (r.stderr or "").splitlines()
              if l.strip() and not any(x in l for x in _RUIDO_MUXER)]
    if lineas:
        return False, lineas[0][:160]
    if r.returncode != 0:
        return False, f"ffmpeg terminó con código {r.returncode}"
    return True, f"{seconds} s decodificados limpios"


def _timestamps_ok(path, packets=3000):
    """Los DTS del vídeo deben crecer siempre (ni repetidos ni hacia atrás)."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "packet=dts_time", "-of", "csv=p=0",
             "-read_intervals", f"%+#{packets}", path],
            capture_output=True, text=True, timeout=300,
        )
    except subprocess.TimeoutExpired:
        return None, "timeout"
    vals = []
    for tok in (r.stdout or "").split():
        try:
            vals.append(float(tok.strip().rstrip(",")))
        except ValueError:
            continue
    if len(vals) < 10:
        return None, "no se pudieron leer las marcas de tiempo"
    dup = sum(1 for a, b in zip(vals, vals[1:]) if b == a)
    back = sum(1 for a, b in zip(vals, vals[1:]) if b < a)
    if dup or back:
        return False, f"{dup} repetidos y {back} retrocesos en {len(vals)} paquetes"
    return True, f"{len(vals)} paquetes en orden"


def _fmt_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u in ("B", "KB") else f"{n:.2f} {u}"
        n /= 1024
    return f"{n:.2f} TB"


def _fmt_dur(sec):
    sec = float(sec or 0)
    if sec < 60:
        return f"{sec:.0f} s"
    if sec < 3600:
        return f"{sec / 60:.1f} min"
    return f"{sec / 3600:.2f} h"


def _simulated_tracks(prev, dref):
    """Pistas de salida previstas para el original, como las mostraría la prueba.

    En una prueba el vídeo codificado es un montaje sin subtítulos y con una
    sola pista de audio; pero la conversión real copiará del original las que
    diga el perfil. Se reconstruyen desde `preview_tracks` para que la prueba
    las enseñe y compruebe como pistas «original» o «convertida».
    """
    s_src = [s for s in dref.get("streams", []) if s.get("codec_type") == "subtitle"]
    audio, subs = [], []
    for t in (prev or {}).get("audio_out") or []:
        how = str(t.get("how") or "")
        if how.lower().startswith("copia"):
            codec = how.split(" ", 1)[1].lower() if " " in how else "?"
            src = "orig"
        else:
            codec = how.split(":", 1)[0].lower().replace("av_", "").replace("ff_", "")
            src = "conv"
        audio.append({"lang": (t.get("lang") or "und").lower(), "codec": codec or "?",
                      "src": src, "channels": t.get("channels") or 0,
                      "bitrate": 0, "sim": True})
    for t in (prev or {}).get("subs_out") or []:
        lang = (t.get("lang") or "und").lower()
        if t.get("how") == "quemado":
            subs.append({"lang": lang, "codec": (t.get("codec") or "?").lower(),
                         "forced": False, "src": "burn"})
        else:
            forced = any(
                ((s.get("tags") or {}).get("language") or "").strip().lower() == lang
                and bool((s.get("disposition") or {}).get("forced"))
                for s in s_src
            )
            subs.append({"lang": lang, "codec": (t.get("codec") or "?").lower(),
                         "forced": forced, "src": "orig"})
    return audio, subs


def verify_output(src, out, preset_full, size_src=None, tracks_ref=None, sel=None):
    """Comprobaciones baratas tras convertir: estructura, duración, pistas y decodificación."""
    checks = []

    def add(label, ok, detail="", key=None, tracks=None, before=None):
        # "key" permite traducir la etiqueta en la web sin tocar lo ya guardado
        item = {"key": key, "label": label, "ok": bool(ok), "detail": detail}
        if tracks is not None:
            item["tracks"] = tracks
        if before is not None:
            item["before"] = before
        checks.append(item)

    if not out or not os.path.exists(out):
        add("Fichero generado", False, "no existe la salida", "file")
        return checks
    add("Fichero generado", True, _fmt_bytes(os.path.getsize(out)), "file")

    try:
        dsrc = _probe(src)
        dout = _probe(out)
    except Exception as e:  # noqa: BLE001
        add("ffprobe", False, str(e)[:160], "probe")
        return checks
    add("ffprobe", True, "cabecera legible", "probe")

    vout, vsrc = _vstream(dout), _vstream(dsrc)
    add("Pista de vídeo", vout is not None,
        f'{vout.get("codec_name")} {vout.get("width")}x{vout.get("height")}' if vout else "sin vídeo",
        "vstream")

    expected = _expected_codec(preset_full)
    if vout and expected:
        add(f"Codec esperado ({expected})", (vout.get("codec_name") or "") == expected,
            vout.get("codec_name") or "?", "codec")

    try:
        dur_src = float(dsrc.get("format", {}).get("duration") or 0)
        dur_out = float(dout.get("format", {}).get("duration") or 0)
    except (TypeError, ValueError):
        dur_src = dur_out = 0
    if dur_src and dur_out:
        diff = abs(dur_src - dur_out)
        add("Duración", diff <= max(3.0, dur_src * 0.01),
            f"{_fmt_dur(dur_src)} → {_fmt_dur(dur_out)} (dif. {diff:.1f}s)", "duration")

    # En una prueba el montaje no trae los subtítulos ni todas las pistas de
    # audio del original: se miran las del original, que es lo que copiará la
    # conversión de verdad.
    sim = bool(tracks_ref) and os.path.abspath(tracks_ref) != os.path.abspath(src)
    dref = dsrc
    if sim:
        try:
            dref = _probe(tracks_ref)
        except Exception:  # noqa: BLE001
            dref, sim = dsrc, False
    a_src, a_out = _astreams(dref), _astreams(dout)
    def _track(st, srcs, kind):
        lang = ((st.get("tags") or {}).get("language") or "und").strip().lower() or "und"
        codec = (st.get("codec_name") or "?").lower()
        ch = st.get("channels") or 0
        try:
            br = int(st.get("bit_rate") or 0)
        except (TypeError, ValueError):
            br = 0
        copiada = False
        for s in srcs:
            scodec = (s.get("codec_name") or "?").lower()
            if scodec != codec or (s.get("channels") or 0) != ch:
                continue
            try:
                sbr = int(s.get("bit_rate") or 0)
            except (TypeError, ValueError):
                sbr = 0
            # copiar conserva el bitrate; recodificar a otro bitrate no
            if not br or not sbr or abs(br - sbr) <= max(1024, sbr * 0.02):
                copiada = True
                break
        item = {"lang": lang, "codec": codec, "src": "orig" if copiada else "conv"}
        if kind == "audio":
            item["channels"] = ch
            item["bitrate"] = br
        else:
            item["forced"] = bool((st.get("disposition") or {}).get("forced"))
        return item

    def _orig_track(st, kind):
        """Pista del original tal cual, para el antes/después de la web."""
        lang = ((st.get("tags") or {}).get("language") or "und").strip().lower() or "und"
        item = {"lang": lang, "codec": (st.get("codec_name") or "?").lower()}
        if kind == "audio":
            try:
                br = int(st.get("bit_rate") or 0)
            except (TypeError, ValueError):
                br = 0
            item.update({"channels": st.get("channels") or 0, "bitrate": br})
        else:
            item["forced"] = bool((st.get("disposition") or {}).get("forced"))
        return item

    a_before = [_orig_track(s, "audio") for s in a_src]

    # lo previsto con el perfil y los ajustes de audio (mismo cálculo que la
    # previsualización de antes de encolar): una pista de menos es un aviso
    try:
        prev = preview_tracks(tracks_ref if sim else src, preset_full, sel=sel)
    except Exception:  # noqa: BLE001
        prev = None

    if sim:
        audio_tracks, _sim_subs = _simulated_tracks(prev, dref)
        if a_src:
            # La salida real del montaje no tiene todas las pistas del original
            # (el montaje solo lleva una de audio y ninguna de subtítulos), pero
            # sí debe traer audio si el perfil lo conserva y no traerlo si no.
            if audio_tracks:
                ok_audio = len(a_out) > 0
            else:
                ok_audio = len(a_out) == 0
            add("Audio", ok_audio,
                f"{len(audio_tracks)} pista(s) simuladas vs {len(a_src)} en el original;"
                f" {len(a_out)} en el montaje",
                "audio", tracks=audio_tracks, before=a_before)
        else:
            add("Audio", True, "el original no tenía audio", "audio",
                tracks=audio_tracks, before=a_before)
    else:
        audio_tracks = [_track(s, a_src, "audio") for s in a_out]
        if a_src:
            det = f"{len(a_out)} pista(s) en la salida vs {len(a_src)} en el original"
            add("Audio", len(a_out) > 0, det, "audio", tracks=audio_tracks, before=a_before)
        else:
            add("Audio", True, "el original no tenía audio", "audio",
                tracks=audio_tracks, before=a_before)

    esperadas = len(prev["audio_out"]) if (prev and a_src) else 0
    if a_src:
        add("Pistas de audio previstas", len(audio_tracks) >= esperadas,
            f"{len(audio_tracks)} de {esperadas} previstas" + (" (simuladas)" if sim else ""),
            "audio_expected")

    s_src = [s for s in dref.get("streams", []) if s.get("codec_type") == "subtitle"]
    s_out = [s for s in dout.get("streams", []) if s.get("codec_type") == "subtitle"]
    s_before = [_orig_track(s, "sub") for s in s_src]
    if sim:
        _sim_a, subs_tracks = _simulated_tracks(prev, dref)
        # Comprueba contra las pistas REALES del original que existen tantos
        # subtítulos como anuncia la simulación (no basta con que prev coincida
        # consigo mismo: si al original le faltan, la prueba debe avisar).
        disponibles = [(str((s.get("tags") or {}).get("language") or "").lower(),
                        str(s.get("codec_name") or "").lower()) for s in s_src]
        usados = 0
        for t in subs_tracks:
            if t.get("src") == "burn":
                continue
            for i, (lang, codec) in enumerate(disponibles):
                if lang == t.get("lang") and (not t.get("codec") or codec == t.get("codec")):
                    del disponibles[i]
                    usados += 1
                    break
    else:
        subs_tracks = [_track(s, s_src, "sub") for s in s_out]
        for t in ((prev or {}).get("subs_out") or []):
            if t.get("how") == "quemado":
                subs_tracks.append({"lang": (t.get("lang") or "und").lower(),
                                    "codec": (t.get("codec") or "?").lower(),
                                    "forced": False, "src": "burn"})
    quemado = any(t.get("src") == "burn" for t in subs_tracks)
    if s_src or subs_tracks:
        if prev is not None:
            # Lo previsto con el perfil y los ajustes manda: si el perfil no
            # conserva subtítulos (o un MP4 descarta los de imagen) no es un
            # fallo que la salida no los traiga. Se compara el número de
            # pistas copiadas, no solo «hay alguna».
            copias = sum(1 for t in (prev.get("subs_out") or [])
                         if t.get("how") != "quemado")
            quema = any(t.get("how") == "quemado" for t in (prev.get("subs_out") or []))
            if sim:
                copiadas = sum(1 for t in subs_tracks if t.get("src") != "burn")
                ok_subs = copiadas >= copias and usados >= copias and (not quema or quemado)
                if copias or quema:
                    det = f"{copias} pista(s) simuladas del original ({usados} disponibles)"
                    if quema:
                        det += " + 1 quemada"
                else:
                    det = "el perfil no conserva subtítulos"
            else:
                ok_subs = len(s_out) >= copias and (not quema or quemado)
                if copias or quema:
                    det = f"{len(s_out)} pista(s) en la salida vs {copias} previstas"
                    if quema:
                        det += " + 1 quemada"
                else:
                    det = "el perfil no conserva subtítulos"
        else:
            ok_subs = len(s_out) > 0 or quemado
            det = f"{len(s_out)} pista(s) en la salida vs {len(s_src)} en el original"
        add("Subtítulos", ok_subs, det, "subs", tracks=subs_tracks, before=s_before)
    else:
        add("Subtítulos", True, "el original no tenía subtítulos", "subs",
            tracks=[], before=s_before)

    ok_dec, detail = _decodes_clean(out)
    add("Decodifica sin errores", ok_dec, detail or "15 s decodificados limpios", "decode")

    ok_ts, det_ts = _timestamps_ok(out)
    if ok_ts is not None:
        add("Marcas de tiempo", ok_ts, det_ts, "timestamps")

    src_size = (float(size_src) if size_src
                else (os.path.getsize(src) if os.path.exists(src) else 0))
    out_size = os.path.getsize(out)
    if src_size:
        saved = (1 - out_size / src_size) * 100
        cuanto = f"{saved:.0f}% menos" if saved >= 0 else f"{-saved:.0f}% más"
        add("Ahorro de espacio", out_size <= src_size * 1.05,
            f"{_fmt_bytes(src_size)} → {_fmt_bytes(out_size)} ({cuanto})", "size")

    return checks


def _ssim_ventana(src, out, w, h, fmt, inicio, duracion,
                  out_w=None, out_h=None, src_off=0.0, out_off=0.0, ent=False):
    """SSIM de un tramo concreto, con los dos ficheros buscados igual.

    `out_w`/`out_h` son las medidas reales de la salida. Si HandBrake recortó
    las bandas negras (letterbox/pillarbox), la salida tiene menos alto o
    ancho que el original: estirarla a `w`x`h` desalinea la imagen y hunde el
    SSIM aunque el encode sea bueno. En ese caso se escala conservando el
    aspecto y se centra sobre un lienzo del tamaño original. `src_off`/`out_off`
    son los start_time de cada fichero, para que un desfase de inicio no
    desplace la comparación más allá del primer fotograma.
    """
    out_w = int(out_w or w)
    out_h = int(out_h or h)
    busca_s = ["-ss", f"{max(0.0, inicio + src_off):.3f}",
               "-t", f"{duracion:.3f}"]
    busca_o = ["-ss", f"{max(0.0, inicio + out_off):.3f}",
               "-t", f"{duracion:.3f}"]
    # la salida va 5 ms por delante: MKV redondea los tiempos a milisegundos y,
    # si su fotograma cae una pizca después que el del original, ffmpeg cogía el
    # anterior (un 99,8 % real salía como un 92 %)
    antes = "[1:v]setpts=PTS-0.005/TB,"
    if (out_w, out_h) == (w, h):
        cadena_o = f"{antes}scale={w}:{h}:flags=bicubic,format={fmt}[b]"
    else:
        cadena_o = (f"{antes}scale={w}:{h}:force_original_aspect_ratio=decrease:"
                    f"flags=bicubic,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
                    f"format={fmt}[b]")
    lavfi = (f"[0:v]scale={w}:{h}:flags=bicubic,format={fmt}[a];"
             f"{cadena_o};[a][b]ssim")
    if ent:
        # original entrelazado: una salida desentrelazada no se parece a las
        # rayas del original y el SSIM se hunde aunque la imagen esté bien. Se
        # mide también contra el original desentrelazado y vale el mayor (si
        # solo estaba marcado y es progresivo, gana la medida normal).
        lavfi = (f"[0:v]split[s0][s1];[s0]scale={w}:{h}:flags=bicubic,format={fmt}[a];"
                 f"[s1]yadif=deint=all,scale={w}:{h}:flags=bicubic,format={fmt}[c];"
                 f"{cadena_o};[b]split[b0][b1];[a][b0]ssim[x];[c][b1]ssim[y]")
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", *busca_s, "-i", src,
         *busca_o, "-i", out, "-lavfi", lavfi,
         *(["-map", "[x]", "-map", "[y]"] if ent else []), "-f", "null", "-"],
        capture_output=True, text=True, timeout=3600,
    )
    m = re.findall(r"All:([\d.]+)", r.stderr or "")
    if not m:
        raise RuntimeError("SSIM no disponible: " + (r.stderr or "")[-160:])
    return max(float(x) for x in m) if ent else float(m[-1])


def _ssim_info(path):
    """Resolución, duración, profundidad y desfase de inicio de un vídeo."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height,pix_fmt,start_time,field_order:format=duration,start_time",
             "-of", "json", path],
            capture_output=True, text=True, timeout=180)
        d = json.loads(r.stdout or "{}")
        v = (d.get("streams") or [{}])[0]
        w = int(v.get("width") or 0) or None
        h = int(v.get("height") or 0) or None
        dur = float((d.get("format") or {}).get("duration") or 0)
        diez = "10" in str(v.get("pix_fmt") or "")
        # al buscar con -ss, ffmpeg ya cuenta desde el inicio del fichero: solo
        # se suma lo que el vídeo empiece después (un .mpg o .ts arranca en
        # 0,5 o 1,4 s; sumarlo entero comparaba fotogramas distintos)
        try:
            off = float(v.get("start_time") or 0) - float((d.get("format") or {}).get("start_time") or 0)
        except (TypeError, ValueError):
            off = 0.0
        return {"w": w, "h": h, "dur": dur, "diez": diez, "off": off,
                "ent": v.get("field_order") in ("tt", "bb", "tb", "bt")}
    except Exception:  # noqa: BLE001
        return {"w": None, "h": None, "dur": 0.0, "diez": False, "off": 0.0}


def _midcheck_ssim(src, tmp, si, total, pct, skip_start=0.0, skip_end=0.0):
    """SSIM de la salida parcial: mediana de 5 ventanas antes del hito.

    Misma lógica que `_midcheck_ssim` de worker.py: se salta cabecera y
    créditos para que texto o negros no arrastren el resultado.
    """
    oi = _ssim_info(tmp)
    w, h = si["w"], si["h"]
    out_w, out_h = oi["w"] or w, oi["h"] or h
    fmt = "yuv420p10le" if (si["diez"] or oi["diez"]) else "yuv420p"
    ini_rango = max(0.0, min(float(skip_start), total * 0.45))
    fin_rango = total * pct / 100.0 - max(45.0, total * 0.04)
    fin_rango = min(fin_rango, total - max(0.0, float(skip_end)) - 2.0)
    if fin_rango <= ini_rango + 8.0:
        raise RuntimeError("SSIM parcial no disponible: tramo demasiado corto")
    n = 5
    valores = []
    errores = []
    for i in range(n):
        centro = ini_rango + (fin_rango - ini_rango) * (i + 0.5) / n
        try:
            valores.append(_ssim_ventana(src, tmp, w, h, fmt, centro - 2.0, 4.0,
                                         out_w, out_h, si["off"], oi["off"],
                                         ent=bool(si.get("ent"))))
        except Exception as e:  # noqa: BLE001
            errores.append(str(e))
            continue
    if len(valores) < 3:
        raise RuntimeError("SSIM parcial no disponible: " + (errores[-1] if errores else ""))
    valores.sort()
    return valores[len(valores) // 2]


def _remux_text_subs(tmp):
    """Índices de subtítulos de texto convertibles a mov_text."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json",
             "-show_streams", "-select_streams", "s", tmp],
            capture_output=True, text=True, timeout=60)
        datos = json.loads(r.stdout or "{}")
    except Exception:  # noqa: BLE001
        return []
    texto = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}
    return [int(s["index"]) for s in datos.get("streams") or []
            if str(s.get("codec_name") or "").lower() in texto]


def _remux_mkv(tmp, salida):
    """Pasa el MKV temporal a la salida final sin recodificar (igual que el agente)."""
    if not tmp or not os.path.isfile(tmp):
        return False
    if salida.lower().endswith(".mkv"):
        try:
            os.replace(tmp, salida)
            return True
        except OSError:
            return False
    video = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-i", tmp, "-map", "0:v", "-map", "0:a?"]
    subs = _remux_text_subs(tmp)
    base = list(video)
    if subs:
        base += [arg for idx in subs for arg in ("-map", "0:%d" % idx)]
    final = salida + ".remux.mp4"
    intentos = []
    if subs:
        intentos.append(base + ["-c", "copy", "-c:s", "mov_text",
                                "-movflags", "+faststart", final])
    intentos.append(video + ["-c", "copy", "-movflags", "+faststart", final])
    for cmd in intentos:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        except Exception:  # noqa: BLE001
            continue
        if r.returncode == 0 and os.path.isfile(final):
            try:
                os.replace(final, salida)
                return True
            except OSError:
                continue
    try:
        if os.path.exists(final):
            os.remove(final)
    except OSError:
        pass
    return False


def _video_offset(data, v):
    """Cuánto empieza el vídeo después que su fichero (mismo criterio que
    _ssim_info): el inicio del fichero ya lo cuenta ffmpeg al buscar con -ss."""
    try:
        return float(v.get("start_time") or 0) - float((data.get("format") or {}).get("start_time") or 0)
    except (TypeError, ValueError):
        return 0.0


def compute_ssim_detail(src, out, seconds=60, ventanas=5, partes=None,
                        skip_start=0.0, skip_end=0.0):
    """SSIM entre el original y la salida, con el detalle de cada tramo.

    Devuelve (media, [{"i", "t", "dur", "ssim"}, ...]). Si se pasa `partes`,
    se mide el vídeo en esa cantidad de fragmentos iguales (pruebas: 3
    fragmentos de 20 s); si no, en `ventanas` tramos repartidos que suman
    `seconds` dentro del margen útil (saltando cabecera y créditos).
    El formato conserva la profundidad del original: bajar un 10-bit a 8-bit
    para medir penaliza el número sin motivo.
    """
    d = _probe(src)
    v = _vstream(d)
    if not v:
        raise RuntimeError("el original no tiene pista de vídeo")
    w, h = v["width"], v["height"]
    fmt = "yuv420p10le" if "10" in str(v.get("pix_fmt") or "") else "yuv420p"
    od = _probe(out)
    ov = _vstream(od) or {}
    out_w, out_h = int(ov.get("width") or w), int(ov.get("height") or h)
    src_off, out_off = _video_offset(d, v), _video_offset(od, ov)
    try:
        total = float((d.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        total = 0.0
    if partes and total > 0:
        n = max(1, int(partes))
        trozo = total / n
        tramos = [(i * trozo, trozo) for i in range(n)]
    else:
        n = max(1, int(ventanas))
        ini_util = max(0.0, min(float(skip_start or 0), total * 0.45)) if total > 0 else 0.0
        fin_util = total - max(0.0, float(skip_end or 0))
        if total > 0 and fin_util <= ini_util + 1.0:
            ini_util, fin_util = 0.0, total
        disponible = max(0.0, fin_util - ini_util)
        if total <= 0 or disponible <= seconds:
            tramos = [(ini_util, disponible if disponible > 0 else float(seconds))]
        else:
            trozo = seconds / n
            tramos = []
            for i in range(n):
                centro = ini_util + disponible * (i + 0.5) / n
                ini = min(max(ini_util, centro - trozo / 2), fin_util - trozo)
                tramos.append((ini, trozo))
    valores = [_ssim_ventana(src, out, w, h, fmt, ini, dur,
                             out_w, out_h, src_off, out_off,
                             ent=scanner.field_order(v) in INTERLACED)
               for ini, dur in tramos]
    frags = [{"i": i + 1, "t": round(float(ini), 2), "dur": round(float(dur), 2),
              "ssim": round(float(val), 6)}
             for i, ((ini, dur), val) in enumerate(zip(tramos, valores))]
    return sum(valores) / len(valores), frags


def compute_ssim(src, out, seconds=60, ventanas=5):
    """SSIM entre el original y la salida: media de tramos repartidos.

    Medir solo los primeros `seconds` daba falsos positivos: el arranque de una
    película (logos, rótulos, fundidos) suele ser el trozo peor y no representa
    el resto. Se reparten `ventanas` tramos por toda la duración, que suman
    `seconds` en total, y se devuelve su media. Si el vídeo dura menos, se
    compara entero.
    """
    media, _ = compute_ssim_detail(src, out, seconds=seconds, ventanas=ventanas)
    return media


def _ssim_available(job):
    """¿Se puede analizar? Devuelve (ok, error)."""
    if job.get("status") != "done":
        return False, _T("solo se puede analizar un trabajo terminado", "only a finished job can be analysed")
    out = job.get("out_path") or ""
    if not out or not os.path.exists(out):
        return False, "la conversión ya no está en disco"
    if not os.path.exists(job.get("path") or ""):
        return False, "no encuentro el original"
    return True, None


def _aviso_auto_replace(job_id, err):
    try:
        conn = db.connect()
        try:
            _update(conn, job_id,
                    message=f"completado y verificado · no se pudo autosustituir: {err}"[:250])
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        pass


def _auto_replace_retry(job_id, intentos=120):
    """Reintenta la autosustitución mientras haya otra sustitución en curso."""
    for _ in range(max(1, intentos)):
        time.sleep(5)
        ok, err = replace_original(job_id)
        if ok:
            return True
        if err and ("sustitución en curso" in err or "replacement is already running" in err):
            continue
        if err and ("ya está sustituido" in err or "already replaced" in err):
            return False
        _aviso_auto_replace(job_id, err or _T("error desconocido", "unknown error"))
        return False
    _aviso_auto_replace(job_id, _T("sigue habiendo una sustitución en curso",
                                   "a replacement is still running"))
    return False


def _lanzar_auto_replace(job_id):
    ok, err = replace_original(job_id)
    if ok:
        return True
    if err and ("sustitución en curso" in err or "replacement is already running" in err):
        threading.Thread(target=_auto_replace_retry, args=(job_id,), daemon=True,
                         name="auto-replace").start()
        return False
    _aviso_auto_replace(job_id, err or _T("error desconocido", "unknown error"))
    return False


def _auto_replace_after_ssim(job_id, value, job):
    """¿Toca sustituir ese trabajo tras conocer su SSIM? (solo los que se
    terminaron con la autosustitución activada, con todos los checks bien)."""
    if not auto_replace_on() or value is None:
        return False
    if (job.get("kind") or "") in ("bench", "test"):
        return False
    if job.get("status") != "done" or not job.get("verify_ok") or job.get("replaced"):
        return False
    try:
        if float(value) < auto_replace_ssim_min():
            return False
    except (TypeError, ValueError):
        return False
    return _lanzar_auto_replace(job_id)


def _clean_ssim_frags(frags):
    """Normaliza los tramos que manda el agente y los deja en JSON."""
    if not isinstance(frags, (list, tuple)):
        return ""
    out = []
    for i, f in enumerate(frags[:20]):
        if not isinstance(f, dict):
            continue
        try:
            val = float(f.get("ssim"))
            t = float(f.get("t", 0.0))
            dur = float(f.get("dur", 0.0))
        except (TypeError, ValueError):
            continue
        if not (0.0 <= val <= 1.0) or val != val:
            continue
        try:
            num = int(f.get("i") or (i + 1))
        except (TypeError, ValueError):
            num = i + 1
        out.append({"i": num, "t": round(t, 2), "dur": round(dur, 2),
                    "ssim": round(val, 6)})
    return json.dumps(out, ensure_ascii=False) if out else ""


def _fill_ssim_frags(job_id, src, out):
    """Mide los tramos de SSIM fuera de la petición (agentes antiguos)."""
    try:
        _, computed = compute_ssim_detail(
            src, out,
            skip_start=float(cfg.get("ssim_skip_start")
                             if cfg.get("ssim_skip_start") is not None else 90),
            skip_end=float(cfg.get("ssim_skip_end")
                           if cfg.get("ssim_skip_end") is not None else 90))
    except Exception:  # noqa: BLE001
        return
    if not computed:
        return
    conn = db.connect()
    try:
        row = conn.execute("SELECT ssim, message FROM jobs WHERE id = ?",
                           (job_id,)).fetchone()
        if (row and row["ssim"] is not None
                and not (row["message"] or "").startswith("SSIM: ")):
            _update(conn, job_id, ssim_frags=_clean_ssim_frags(computed))
            conn.commit()
    except Exception:  # noqa: BLE001
        pass
    finally:
        conn.close()


def save_ssim(job_id, value, error=None, frags=None):
    """Guarda el resultado (lo use este servidor o un agente) y avisa si es bajo."""
    conn = db.connect()
    fila = None
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return
        fila = dict(row)
        name = fila["name"] if fila else f"job {job_id}"
        if not error:
            try:
                value = float(value)
            except (TypeError, ValueError):
                error = _T("valor de SSIM no válido", "invalid SSIM value")
            else:
                if not (0.0 <= value <= 1.0) or value != value:
                    error = _T("valor de SSIM fuera de rango", "SSIM value out of range")
        if error:
            _update(conn, job_id, message=f"SSIM: {error}"[:200], ssim_requested=0,
                    auto_replace_pending=0, ssim_frags="")
        else:
            cambios = dict(ssim=value, ssim_at=time.time(), ssim_requested=0,
                           auto_replace_pending=0, ssim_frags=_clean_ssim_frags(frags))
            # si el análisis falló en un intento anterior (fichero movido y
            # luego encontrado), no dejar el «SSIM: ...» de error en el aviso
            if (fila.get("message") or "").startswith("SSIM:"):
                cambios["message"] = (_T("completado y verificado",
                                         "completed and verified")
                                      if fila.get("verify_ok") else
                                      _T("completado, revisar", "completed, check it"))
            _update(conn, job_id, **cambios)
        conn.commit()
    finally:
        conn.close()
    # Si el agente aún no manda el detalle (versiones antiguas), se mide en
    # segundo plano sobre la misma salida compartida: la petición del agente
    # vuelve enseguida y no choca con su timeout de 30 s.
    if (not error and fila and (fila.get("kind") or "") not in ("bench", "test")
            and not _clean_ssim_frags(frags)):
        src, out = fila.get("path"), fila.get("out_path")
        if src and out and os.path.isfile(src) and os.path.isfile(out):
            threading.Thread(
                target=_fill_ssim_frags, args=(job_id, src, out),
                daemon=True, name="ssim-frags-%s" % job_id).start()
    if fila and (fila["kind"] or "") == "test" and not fila["tune_id"]:
        _rm_file(fila["test_src"])     # el trozo solo hacía falta para medir el SSIM
    # el aviso de fin ya enviado: se edita para que lleve la calidad al final
    if value is not None and not error and fila and fila["tg_msg_id"]:
        try:
            edit_msg(fila["tg_msg_id"], _done_message_con_ssim(dict(fila), value))
        except Exception:  # noqa: BLE001
            pass
    if value is None or error:
        return
    try:
        raw_min = cfg.get("ssim_min")
        umbral = 0.95 if raw_min is None else float(raw_min)
        if value < umbral:
            notify_event("quality", _T(f"⚠ <b>Calidad visual baja</b>\n<i>{_tg(name[:80])}</i>\n"
                                       f"SSIM {ssim_pct(value)} (umbral {ssim_pct(umbral, None)})",
                                       f"⚠ <b>Low visual quality</b>\n<i>{_tg(name[:80])}</i>\n"
                                       f"SSIM {ssim_pct(value)} (threshold {ssim_pct(umbral, None)})"),
                         {"name": f"{name[:60]} (SSIM {ssim_pct(value, 1)})"})
    except Exception:  # noqa: BLE001
        pass
    # autosustitución: solo si esta conversión quedó pendiente de SSIM y lo pasó
    try:
        if value is not None and not error and fila and fila["auto_replace_pending"]:
            _auto_replace_after_ssim(job_id, value, dict(fila))
    except Exception:  # noqa: BLE001
        pass


def _ssim_job(job):
    """Analiza en este servidor y guarda el resultado."""
    try:
        if (job.get("kind") or "") in ("bench", "test"):
            raise ValueError("test job")
        ok, err = _ssim_available(job)
        if not ok:
            # el fichero se movió o lo borraron mientras esperaba turno: mejor
            # un motivo claro que el «No such file or directory» de ffmpeg
            save_ssim(job["id"], None, err)
            return
        val, frags = compute_ssim_detail(
            job["path"], job["out_path"],
            skip_start=float(cfg.get("ssim_skip_start") if cfg.get("ssim_skip_start") is not None else 90),
            skip_end=float(cfg.get("ssim_skip_end") if cfg.get("ssim_skip_end") is not None else 90))
        save_ssim(job["id"], val, frags=frags)
    except Exception as e:  # noqa: BLE001
        save_ssim(job["id"], None, f"{type(e).__name__}: {e}")
    finally:
        with _lock:
            _state["ssim_running"] = False


def _mark_ssim(job_id):
    conn = db.connect()
    try:
        _update(conn, job_id, ssim_requested=1)
        conn.commit()
    finally:
        conn.close()


def request_ssim(job_id):
    """Analiza la calidad. Si el trabajo lo hizo otra máquina, lo hace ella.

    Devuelve (ok, error). `ok` con el trabajo en otra máquina solo significa que
    queda en su cola: el agente lo analiza en cuanto esté libre y el resultado
    aparece en la fila (la interfaz va mirando).
    """
    conn = db.connect()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    if not row:
        return False, _T("no existe ese trabajo", "no such job")
    job = dict(row)
    if (job.get("kind") or "") in ("bench", "test"):
        return False, _T("las pruebas no necesitan análisis de calidad aparte",
                        "tests do not need a separate quality check")
    ok, err = _ssim_available(job)
    if not ok:
        return False, err

    worker = job.get("worker") or LOCAL_WORKER
    if worker != LOCAL_WORKER:
        # lo analiza la máquina que lo convirtió: tiene los ficheros montados y
        # no compite con la conversión de este servidor
        _mark_ssim(job_id)
        return True, None

    ocupado = _local_busy_for_ssim()
    with _lock:
        if _state.get("ssim_running") or ocupado:
            _mark_ssim(job_id)          # se hará en cuanto quede libre
            return True, None
        _state["ssim_running"] = True
    threading.Thread(target=_ssim_job, args=(job,), daemon=True, name="ssim").start()
    return True, None


def pending_ssim(worker, limit=3):
    """Análisis que le tocan a una máquina (los pide su agente)."""
    conn = db.connect()
    try:
        # se le dan aunque tenga trabajo en cola: el agente los pide al acabar
        # cada trabajo y son unos segundos (60 s de vídeo); con la cola por
        # delante, el análisis no se hacía nunca
        rows = conn.execute(
            "SELECT id, path, out_path, name FROM jobs"
            " WHERE ssim_requested = 1 AND status = 'done'"
            " AND COALESCE(kind, '') NOT IN ('bench', 'test')"
            " AND COALESCE(worker, ?) = ? AND out_path IS NOT NULL"
            " ORDER BY id LIMIT ?", (LOCAL_WORKER, worker, limit)).fetchall()
    finally:
        conn.close()
    out = []
    ss = float(cfg.get("ssim_skip_start") if cfg.get("ssim_skip_start") is not None else 90)
    se = float(cfg.get("ssim_skip_end") if cfg.get("ssim_skip_end") is not None else 90)
    for r in rows:
        d = dict(r)
        d["ssim_skip_start"] = ss
        d["ssim_skip_end"] = se
        out.append(d)
    return out


def _local_busy_for_ssim():
    """¿Este servidor está demasiado ocupado para analizar calidad? Con un
    hueco se espera a que no convierta nada (como siempre); con varios la
    máquina no queda libre nunca mientras haya cola, así que se analiza igual
    (de uno en uno)."""
    if not local_running():
        return False
    return worker_slots(LOCAL_WORKER) <= 1


def _ssim_siguiente():
    """Trabajo de este servidor pendiente de análisis, o None."""
    try:
        conn = db.connect()
        try:
            row = conn.execute(
                "SELECT * FROM jobs WHERE ssim_requested = 1 AND status = 'done'"
                " AND COALESCE(kind, '') NOT IN ('bench', 'test')"
                " AND COALESCE(worker, ?) = ? AND out_path IS NOT NULL"
                " ORDER BY id LIMIT 1", (LOCAL_WORKER, LOCAL_WORKER)).fetchone()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return None
    return dict(row) if row else None


def _ssim_tick(bloqueante=False):
    """Lanza un análisis pendiente si hay hueco. Devuelve si lo ha hecho.

    Con `bloqueante` se hace en este hilo y se espera a que acabe: lo usa el
    bucle de conversión entre trabajo y trabajo, donde sí hay un hueco real.
    """
    if _state.get("ssim_running") or _local_busy_for_ssim():
        return False
    job = _ssim_siguiente()
    if not job:
        return False
    with _lock:
        if _state.get("ssim_running"):
            return False
        _state["ssim_running"] = True
    if bloqueante:
        _ssim_job(job)
    else:
        threading.Thread(target=_ssim_job, args=(job,), daemon=True,
                         name="ssim").start()
    return True


def _ssim_loop(interval=15):
    """Recoge los análisis que quedaron pendientes en este servidor."""
    while True:
        time.sleep(interval)
        _ssim_tick()


def _mark_paused(job_id):
    """Anota el inicio de la pausa en curso (no llamar con el lock cogido)."""
    with _lock:
        st = _local.get(job_id)
        if st is not None and not st.get("pause_since"):
            st["pause_since"] = time.time()


def _mark_resumed(job_id):
    """Acumula los segundos de la pausa que acaba de terminar."""
    with _lock:
        st = _local.get(job_id)
        t0 = st.get("pause_since") if st else None
        if t0:
            st["paused_total"] = (st.get("paused_total") or 0.0) + (time.time() - t0)
            st["pause_since"] = None


def _paused_seconds(job_id):
    """Segundos totales en pausa de ese trabajo (incluye la pausa abierta)."""
    with _lock:
        st = _local.get(job_id) or {}
        total = st.get("paused_total") or 0.0
        t0 = st.get("pause_since")
    if t0:
        total += time.time() - t0
    return max(0.0, total)


def _pid_suspended(pid):
    """True si el proceso está detenido (SIGSTOP), leyendo su estado de /proc."""
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as fh:
            stat = fh.read()
        return stat.rsplit(b")", 1)[1].split()[0:1] == [b"T"]
    except (OSError, ValueError, TypeError):
        return False


def _pause_for_test(worker):
    """Pausa los encodes en marcha de esa máquina mientras dura una prueba.

    Solo si el ajuste «Pausar la conversión actual mientras se ejecuta una
    prueba» está activo; una pausa manual o de Jellyfin/Plex manda y no se toca.
    En local, `_pause_monitor` congela el proceso al ver `pause_test`; en un
    agente, se pide con `pause_requested` y se reanuda al quitar la bandera.
    """
    if not pause_encode_on_test():
        return
    worker = worker or LOCAL_WORKER
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE status = 'running' AND finish_rc IS NULL AND COALESCE(worker, ?) = ?"
            " AND COALESCE(kind, '') != 'test'"
            " AND COALESCE(pause_manual, 0) = 0 AND COALESCE(pause_auto, 0) = 0"
            " AND COALESCE(pause_test, 0) = 0", (LOCAL_WORKER, worker)).fetchall()
        for r in rows:
            campos = dict(pause_test=1, pause_since=time.time(),
                          message="⏸ pausado mientras se hace una prueba")
            if worker != LOCAL_WORKER:
                campos["pause_requested"] = 1
            _update(conn, r["id"], **campos)
    finally:
        conn.close()


def _test_active(conn, worker):
    """¿Hay una prueba en marcha en esa máquina, o en cola y a punto de salir?
    Con la cola en pausa las que esperan no van a salir: no cuentan (si no, la
    conversión pausada por la última prueba no acabaría nunca)."""
    en_cola = "" if queue_hold() else ", 'queued'"
    return conn.execute(
        f"SELECT 1 FROM jobs WHERE kind = 'test' AND status IN ('running'{en_cola})"
        " AND COALESCE(worker, ?) = ? LIMIT 1", (LOCAL_WORKER, worker)).fetchone() is not None


def _resume_test_pause(worker):
    """Quita la pausa puesta para una prueba, sin pisar una pausa manual.

    Si en esa máquina queda otra prueba activa (los otros trozos de un afinado
    o una prueba en cola) no se reanuda todavía: se reanudaría entre trozos.
    """
    worker = worker or LOCAL_WORKER
    conn = db.connect()
    try:
        if _test_active(conn, worker):
            return
        now = time.time()
        rows = [dict(r) for r in conn.execute(
            "SELECT id, pause_manual, pause_auto, pause_since, paused_sec FROM jobs"
            " WHERE COALESCE(pause_test, 0) = 1 AND COALESCE(worker, ?) = ?",
            (LOCAL_WORKER, worker))]
        for r in rows:
            if r.get("pause_manual") or r.get("pause_auto"):
                # sigue pausada a mano o por Jellyfin: solo se quita la bandera
                _update(conn, r["id"], pause_test=0)
                continue
            if worker == LOCAL_WORKER:
                # el monitor local acumula la pausa en memoria y reanuda el
                # proceso al ver pause_test=0
                _update(conn, r["id"], pause_test=0, pause_since=None)
                continue
            extra = max(0.0, now - float(r["pause_since"])) if r.get("pause_since") else 0.0
            _update(conn, r["id"], pause_test=0, pause_requested=0,
                    paused_sec=float(r.get("paused_sec") or 0.0) + extra,
                    pause_since=None, message="▶ reanudado")
    finally:
        conn.close()


def _pause_monitor(pid, job_id):
    """Congela/reanuda HandBrakeCLI por pausa manual o por transcodificación de Jellyfin.

    SIGSTOP no pierde el progreso: el proceso sigue en memoria y continúa al
    recibir SIGCONT. Se trabaja con el PID y su grupo (no con el objeto Popen)
    para poder reengancharse después de reiniciar la app.

    También mientras se prepara un vídeo para verlo: quien ha dado al play está
    esperando. Es corta y no avisa por Telegram.
    """
    conn = db.connect()
    por_ver = False                  # congelado solo porque se prepara un vídeo
    try:
        while _pid_alive(pid):
            manual = bool(_lget(job_id, "manual"))
            auto, why = False, None
            if jf_pause() and jf_action() == "suspend" and pause_hits(LOCAL_WORKER):
                cache = jellyfin_state(6)
                auto, why = cache["busy"], cache["why"]
            try:
                fila = conn.execute("SELECT COALESCE(pause_test, 0) AS pt FROM jobs"
                                    " WHERE id = ?", (job_id,)).fetchone()
                test_pause = bool(fila and fila["pt"])
            except Exception:  # noqa: BLE001
                test_pause = False
            otra = manual or auto or test_pause
            want = otra or compat_busy()
            suspended = bool(_lget(job_id, "suspended"))

            # si aparece otro motivo mientras tanto, se cuenta el nuevo
            if want and (not suspended or (por_ver and otra)):
                if not _signal_group(pid, signal.SIGSTOP):
                    break
                _mark_paused(job_id)
                por_ver = not otra
                if por_ver:
                    motivo = "⏸ pausado mientras se prepara un vídeo para verlo"
                    banner = "se está preparando un vídeo para verlo"
                elif manual and auto:
                    motivo = f"pausado por ti ({media_names()} también transcodifica)"
                    banner = "pausa manual"
                elif manual:
                    motivo = "⏸ pausado por ti"
                    banner = "pausa manual"
                elif test_pause and not auto:
                    motivo = "⏸ pausado mientras se hace una prueba"
                    banner = "pausa por prueba"
                else:
                    motivo = f"⏸ pausado: {media_names()} transcodificando — {why}"
                    banner = f"{media_names()} transcodificando — {why}"
                _lset(job_id, suspended=True, paused=banner)
                # también en la fila: el filtro «Pausados» de la cola la cuenta
                _update(conn, job_id, message=motivo[:250],
                        pause_auto=1 if (auto and not manual) else 0)
                if test_pause and not manual and not auto:
                    notify_event("pause", _T(
                        "⏸ <b>Conversión pausada</b>\nSe está haciendo una prueba de conversión; se reanuda sola al terminar.",
                        "⏸ <b>Conversion paused</b>\nA conversion test is running; it resumes by itself when done."))
                elif auto and not manual:
                    notify_event("pause", _T(
                        f"⏸ <b>Conversión pausada</b>\n{why}\nSe reanuda sola al terminar.",
                        f"⏸ <b>Conversion paused</b>\n{why}\nIt resumes by itself when done."))
            elif not want and suspended:
                if not _signal_group(pid, signal.SIGCONT):
                    break
                _mark_resumed(job_id)
                _lset(job_id, suspended=False, paused=None)
                _update(conn, job_id, message="▶ reanudado", pause_auto=0)
                if not por_ver:
                    notify_event("pause", _T("▶️ <b>Conversión reanudada</b>",
                                             "▶️ <b>Conversion resumed</b>"))
            time.sleep(2)
    finally:
        if _lget(job_id, "suspended"):
            _signal_group(pid, signal.SIGCONT)
            _mark_resumed(job_id)
            _lset(job_id, suspended=False, paused=None, manual=False)
        conn.close()


def pause(job_id):
    """Pausa manual: SIGSTOP si es local, bandera si el trabajo está en otra máquina."""
    conn = db.connect()
    row = conn.execute("SELECT id, status, worker, paused_sec, pause_since"
                       " FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        conn.close()
        return False, _T("no existe ese trabajo", "no such job")
    job = dict(row)
    if job["status"] != "running":
        conn.close()
        return False, _T("ese trabajo no está en ejecución", "that job is not running")
    if (job.get("worker") or LOCAL_WORKER) != LOCAL_WORKER:
        _update(conn, job_id, pause_requested=1, pause_manual=1,
                pause_since=job.get("pause_since") or time.time(),
                message="⏸ pausa pedida a %s" % job["worker"])
        conn.close()
        return True, None
    conn.close()
    with _lock:
        st = _local.get(job_id)
        if not st or not st.get("pid"):
            return False, _T("ese trabajo no está en ejecución", "that job is not running")
        st["manual"] = True
        pid = st["pid"]
        if not st.get("suspended"):
            if not _signal_group(pid, signal.SIGSTOP):
                return False, _T("el proceso ya no existe", "the process is gone")
            st["suspended"] = True
            st["paused"] = "pausa manual"
    _mark_paused(job_id)
    conn = db.connect()
    # el estado se guarda también en la fila: si la app se reinicia mientras el
    # trabajo está congelado, al reengancharlo hay que saber si la pausa la pidió
    # el usuario (se queda) o Jellyfin (se reanuda sola)
    _update(conn, job_id, message="⏸ pausado por ti", pause_manual=1,
            pause_since=job.get("pause_since") or time.time())
    conn.close()
    return True, None


def resume(job_id):
    """Reanuda el trabajo pausado (SIGCONT o bandera, según dónde corra)."""
    conn = db.connect()
    row = conn.execute("SELECT id, status, worker, paused_sec, pause_since"
                       " FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if row:
        job = dict(row)
        if (job.get("worker") or LOCAL_WORKER) != LOCAL_WORKER and \
                job["status"] == "running":
            # igual que en local: si Jellyfin sigue transcodificando, no se
            # reanuda (el agente volvería a congelarse en el siguiente reporte)
            if jf_pause() and jf_action() == "suspend" and pause_hits(job["worker"]):
                cache = jellyfin_state(2)
                if cache["busy"]:
                    conn.close()
                    return False, _T(f'no se puede reanudar: {cache["why"]}', f'cannot resume: {cache["why"]}')
            _update(conn, job_id, pause_requested=0, pause_manual=0, pause_auto=0,
                    pause_test=0, paused_sec=_sum_paused(job), pause_since=None,
                    message="▶ reanudando en %s" % job["worker"])
            conn.close()
            return True, None
    conn.close()
    with _lock:
        st = _local.get(job_id)
        if not st or not st.get("pid"):
            return False, _T("ese trabajo no está en ejecución", "that job is not running")
        pid = st["pid"]
    if jf_pause() and jf_action() == "suspend" and pause_hits(LOCAL_WORKER):
        cache = jellyfin_state(2)
        if cache["busy"]:
            return False, _T(f'no se puede reanudar: {cache["why"]}', f'cannot resume: {cache["why"]}')
    with _lock:
        st = _local.get(job_id)
        if st is not None:
            st["manual"] = False
            if st.get("suspended"):
                if not _signal_group(pid, signal.SIGCONT):
                    return False, _T("el proceso ya no existe", "the process is gone")
                st["suspended"] = False
                st["paused"] = None
    _mark_resumed(job_id)
    conn = db.connect()
    _update(conn, job_id, message="▶ reanudado", pause_manual=0, pause_auto=0,
            pause_test=0, paused_sec=_sum_paused(job) if row else 0.0, pause_since=None)
    conn.close()
    return True, None


def _sum_paused(job, now=None):
    """Segundos en pausa acumulados, más la pausa que esté abierta."""
    total = float(job.get("paused_sec") or 0)
    since = job.get("pause_since")
    if since:
        total += max(0.0, (now or time.time()) - float(since))
    return total


def _jellyfin_auto(conn, busy, why=None, action="suspend", now=None):
    """Pausa o devuelve a la cola los trabajos de las OTRAS máquinas.

    Los de este servidor los congela `_pause_monitor` en su propio proceso. Un
    agente remoto no puede consultar Jellyfin (puede estar en otro equipo), así
    que la bandera la escribe el servidor y el agente congela su HandBrake al
    verla en el siguiente reporte de progreso. Devuelve los avisos a mandar,
    que se envían fuera de la conexión.
    """
    ahora = now or time.time()
    avisos = []
    rows = [dict(r) for r in conn.execute(
        "SELECT id, name, worker, pause_requested, pause_manual, pause_auto,"
        " paused_sec, pause_since, cancel_requested, requeue_after_jf"
        " FROM jobs WHERE status = 'running'"
        " AND worker IS NOT NULL AND worker != ?", (LOCAL_WORKER,))]
    servidor = media_names()
    for job in rows:
        nombre = _tg((job.get("name") or "")[:80])
        quien = _tg(job.get("worker") or "")
        # solo las máquinas elegidas en Ajustes (vacío = todas); las demás se
        # tratan como si no hubiera transcodificación y, si estaban pausadas
        # por ella, se reanudan
        afecta = busy and pause_hits(job.get("worker"))
        if afecta and action == "requeue":
            if job.get("cancel_requested") or job.get("requeue_after_jf"):
                continue
            _update(conn, job["id"], cancel_requested=1, requeue_after_jf=1,
                    pause_requested=0, pause_auto=0,
                    paused_sec=_sum_paused(job, ahora), pause_since=None,
                    message=f"reencolado: {servidor} empezó a transcodificar")
            # el aviso lo manda _close_job al devolverlo a la cola
        elif afecta:
            if job.get("pause_requested"):
                continue        # ya pausado (por el usuario o por Jellyfin)
            _update(conn, job["id"], pause_requested=1, pause_auto=1,
                    pause_since=job.get("pause_since") or ahora,
                    message=f"⏸ pausado: {servidor} transcodificando — {why}")
            avisos.append(_T(
                f"⏸ <b>Conversión pausada</b>\n<i>{nombre}</i> en <b>{quien}</b>\n{_tg(why or '')}\nSe reanuda sola al terminar.",
                f"⏸ <b>Conversion paused</b>\n<i>{nombre}</i> on <b>{quien}</b>\n{_tg(why or '')}\nIt resumes by itself when done."))
        elif job.get("pause_auto") and not job.get("pause_manual"):
            _update(conn, job["id"], pause_requested=0, pause_auto=0,
                    paused_sec=_sum_paused(job, ahora), pause_since=None,
                    message="▶ reanudado")
            avisos.append(_T(
                f"▶️ <b>Conversión reanudada</b>\n<i>{nombre}</i> en <b>{quien}</b>",
                f"▶️ <b>Conversion resumed</b>\n<i>{nombre}</i> on <b>{quien}</b>"))
    return avisos


def _jellyfin_auto_loop(interval=15):
    """Vigila Jellyfin y pausa los encodes de las otras máquinas."""
    while True:
        time.sleep(interval)
        try:
            if jf_pause():
                cache = jellyfin_state(8)
                busy, why = cache["busy"], cache["why"]
            else:
                busy, why = False, None
            conn = db.connect()
            try:
                avisos = _jellyfin_auto(conn, busy, why, jf_action())
            finally:
                conn.close()
            for texto in avisos:
                notify_event("pause", texto)
        except Exception:  # noqa: BLE001
            pass


def _cleanup_temp_preset(job):
    ruta = (job or {}).get("_temp_preset")
    if not ruta:
        return
    try:
        if os.path.exists(ruta):
            os.remove(ruta)
    except OSError:
        pass


def _find_quality_node_app(node, preset_name):
    if not isinstance(node, dict):
        return None
    if (node.get("PresetName") == preset_name
            and isinstance(node.get("VideoQualitySlider"), (int, float))):
        return node
    for child in node.get("ChildrenArray") or []:
        got = _find_quality_node_app(child, preset_name)
        if got is not None:
            return got
    return None


def _lower_preset_file(preset_name, drop):
    """JSON temporal con el mismo perfil y el RF/ICQ bajado (reintento local)."""
    if not preset_name:
        return None
    try:
        with open(presets_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):
        raices = [data] + list(data.get("PresetList") or [])
    elif isinstance(data, list):
        raices = list(data)
    else:
        return None
    nodo = None
    for raiz in raices:
        nodo = _find_quality_node_app(raiz, preset_name)
        if nodo is not None:
            break
    if nodo is None:
        return None
    try:
        antes = float(nodo.get("VideoQualitySlider"))
        despues = max(0.0, antes - float(drop))
    except (TypeError, ValueError):
        return None
    if despues >= antes:
        return None
    nodo["VideoQualitySlider"] = int(despues) if float(despues).is_integer() else despues
    base = tempfile.gettempdir()
    ruta = os.path.join(base, ".retry-%d-%d.json" % (
        int(time.time() * 1000), threading.get_ident()))
    try:
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    except OSError:
        return None
    return antes, despues, ruta


def _build_cmd(job):
    """(argv, ruta_salida, nota) de un trabajo: preset + plan de audio resueltos.

    Una prueba de conversión (kind='test') codifica el trozo ya cortado
    (test_src) y guarda el resultado en OUTPUT_ROOT/pruebas.
    """
    ext = _preset_ext(job["preset_full"] or "")
    es_prueba = (job.get("kind") or "") == "test"
    if es_prueba and not job.get("test_src"):
        raise ValueError(_T("la prueba no tiene su trozo de vídeo", "the test has no video clip"))
    origen = job["test_src"] if es_prueba else job["path"]
    if not es_prueba and not os.path.exists(origen):
        # si la biblioteca movió o renombró el fichero, HandBrake acabaría con
        # un «No title found» (código 2) que no dice nada: mejor pararlo aquí
        raise FileNotFoundError(_T(
            f"el fichero original ya no existe: {origen}"
            " (¿lo ha movido o renombrado la biblioteca?)",
            f"the source file no longer exists: {origen}"
            " (moved or renamed by the library?)"))
    if es_prueba:
        # En el afinado los tres trozos de una iteración se codifican a la vez
        # en la misma máquina: sin un sufijo propio los tres escribirían en el
        # mismo fichero y se lo borrarían al cerrar el primero.
        sufijo = ""
        if job.get("tune_id"):
            sufijo = f" · iter{job.get('tune_iter') or 1}p{int(job.get('tune_part') or 0) + 1}"
        elif job.get("id"):
            # dos pruebas del mismo vídeo con perfiles distintos no deben
            # compartir fichero: se pisarían y una mediría el tamaño de la otra
            sufijo = f" · #{job['id']}"
        out_base = _test_output_base(job["rel"], ext, sufijo)
        os.makedirs(_pruebas_root(), exist_ok=True)
    else:
        out_base = _unique_output(job["rel"], ext)
        os.makedirs(os.path.dirname(out_base) or OUTPUT_ROOT, exist_ok=True)
    cmd = [
        HANDBRAKE,
        "-i", origen,
        "-o", out_base + ext,
        "--preset-import-file", job.get("_preset_file") or presets_path(),
        "--preset", job["preset"],
        "--no-markers",
    ]
    if es_prueba:
        # HandBrake decide el recorte automático mirando el trozo; dos trozos
        # del mismo vídeo pueden salir con anchos distintos. Un píxel menos
        # desalinea el SSIM y lo hunde aunque el encode sea bueno.
        cmd += ["--crop", "0:0:0:0"]
    sel = None if es_prueba else job_selection(job)
    if sel is not None:
        # pistas elegidas a mano al encolar: mandan sobre el perfil y Ajustes
        audio_args, note = _sel_args(sel, origen, job["preset_full"] or ""), \
            _T(" (pistas elegidas a mano)", " (tracks picked by hand)")
    else:
        audio_args, note = _audio_plan(origen, job["preset_full"] or "")
    if (job.get("kind") or "") != "bench" and adds_deinterlace(job["path"], job["preset_full"] or ""):
        cmd += DEINTERLACE_ARGS
        note = (note or "") + _T(" (desentrelazado)", " (deinterlaced)")
    if job.get("tune_q") is not None:
        # afinado de perfil: el RF de esa iteración manda sobre el del perfil
        cmd += ["-q", f"{float(job['tune_q']):g}"]
    cmd += audio_args
    if sel is None:
        cmd += _sub_args(job["preset_full"] or "")
    return cmd, out_base + ext, note


def _run(job, retry=False):
    """Prepara y lanza la conversión en un proceso desacoplado de la app."""
    job_id = job["id"]
    cmd, out_path, note = _build_cmd(job)
    if job.get("_retry_note"):
        note = (note or "") + job["_retry_note"]
    mid = None
    if (cfg.get("ssim_midcheck") and (job.get("kind") or "") not in ("test", "bench")
            and not job.get("_ssim_retried")):
        src = job.get("path")
        si = _ssim_info(src) if src else {}
        if si.get("w") and si.get("h") and si.get("dur", 0) > 2:
            tmp = os.path.splitext(out_path)[0] + ".mid.mkv"
            try:
                i_out = cmd.index("-o") + 1
                cmd[i_out] = tmp
            except (ValueError, IndexError):
                pass
            if "--format" not in cmd:
                cmd += ["--format", "av_mkv"]
            mid = {
                "src": src, "tmp": tmp, "si": si, "pendientes": [25, 50],
                "skip_start": float(cfg.get("ssim_skip_start") if cfg.get("ssim_skip_start") is not None else 90),
                "skip_end": float(cfg.get("ssim_skip_end") if cfg.get("ssim_skip_end") is not None else 90),
                "ssim_min": float(cfg.get("ssim_min") if cfg.get("ssim_min") is not None else 0.95),
                "retry": bool(cfg.get("ssim_retry")),
                "step": float(cfg.get("ssim_retry_step") or 5),
                "complete": bool(cfg.get("ssim_complete")),
                "retried": bool(job.get("_ssim_retried")),
            }
            job["_mid"] = mid
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    log_path, exit_path, script_path = _job_files(job_id)
    for p in (log_path, exit_path, _cancel_flag(job_id)):
        try:
            os.remove(p)
        except OSError:
            pass
    # El script deja el código de salida en disco: así el resultado se conoce
    # aunque la app se haya reiniciado mientras el encode seguía en marcha.
    with open(script_path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n")
        fh.write(shlex.join(_nice(cmd)) + "\n")
        fh.write("echo $? > %s\n" % shlex.quote(exit_path))

    conn = db.connect()
    # preparar el comando lleva su rato (lee las pistas): si entretanto lo han
    # cancelado, quitado o movido a otra máquina, no se arranca. Antes un
    # «cancelar todo» dejaba uno convirtiendo.
    if retry:
        fila = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not fila or fila["status"] != "running":
            conn.close()
            _cleanup_temp_preset(job)
            return False
        _update(conn, job_id, status="running", started=time.time(),
                progress=0.0, out_path=out_path, pid=None, fps=None, eta=None,
                ssim=None, ssim_frags="",
                message="reintentando con RF/ICQ menor", cancel_requested=0)
    elif not _update_if(conn, job_id, "queued", status="running", started=time.time(),
                        progress=0.0, out_path=out_path, pid=None, fps=None, eta=None,
                        message="arrancando HandBrakeCLI", cancel_requested=0):
        conn.close()
        _cleanup_temp_preset(job)
        return False
    try:
        logf = open(log_path, "wb")
        proc = subprocess.Popen(
            ["/bin/sh", script_path], stdout=logf, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True,
        )
    except OSError as e:
        try:
            logf.close()
        except Exception:  # noqa: BLE001
            pass
        _update(conn, job_id, status="error", finished=time.time(),
                message=f"no se pudo arrancar HandBrakeCLI: {type(e).__name__}: {e}"[:200])
        conn.close()
        _cleanup_temp_preset(job)
        return False

    _update(conn, job_id, pid=proc.pid)
    conn.close()
    # el trabajo queda apuntado antes de volver (así el reparto cuenta bien los
    # huecos) y se vigila en su propio hilo
    _spawn_watch(job, proc.pid, out_path, note)
    return True


def _tail_log(job_id, pid, log_path, exit_path, conn, keep, job=None):
    """Sigue el log del trabajo (progreso, fps, ETA) y devuelve (código, aviso).

    Lee el fichero en vez del pipe: HandBrake escribe con \r sin \n y el proceso
    ya no es hijo de la app, así que hay que poder reanudar la lectura.
    `aviso` es None, "retry" o "mid_fail" si tocó cortar por el SSIM intermedio.
    """
    pos = 0
    buf = ""
    grace = 0
    last_save = 0.0
    last_jf_check = time.time()
    mid = (job or {}).get("_mid")
    outcome = None
    last_pct = 0.0

    def cortar(sig=signal.SIGTERM):
        try:
            _signal_group(pid, signal.SIGCONT)
        except Exception:  # noqa: BLE001
            pass
        try:
            _signal_group(pid, sig)
        except Exception:  # noqa: BLE001
            pass
        if sig != signal.SIGKILL:
            threading.Timer(8, lambda: _signal_group(pid, signal.SIGKILL)).start()

    def mid_at(pct):
        nonlocal outcome
        if not mid or outcome:
            return
        while mid["pendientes"] and pct >= mid["pendientes"][0]:
            pct_m = mid["pendientes"].pop(0)
            val = None
            try:
                _signal_group(pid, signal.SIGSTOP)
                time.sleep(0.8)
                try:
                    val = _midcheck_ssim(
                        mid["src"], mid["tmp"], mid["si"], mid["si"]["dur"], pct_m,
                        mid["skip_start"], mid["skip_end"])
                finally:
                    _signal_group(pid, signal.SIGCONT)
            except Exception as e:  # noqa: BLE001
                keep(f"SSIM al %g%%: no disponible (%s)" % (pct_m, e))
            if val is None:
                continue
            try:
                _update(conn, job_id, message="SSIM al %g%%: %s" % (pct_m, ssim_pct(val)))
            except Exception:  # noqa: BLE001
                pass
            keep("SSIM al %g%%: %s (umbral %s)" % (pct_m, ssim_pct(val), ssim_pct(mid["ssim_min"], None)))
            if val < mid["ssim_min"]:
                aviso = ("SSIM al %g%% %s por debajo del umbral %s"
                         % (pct_m, ssim_pct(val), ssim_pct(mid["ssim_min"], None)))
                if mid["retry"] and not mid["retried"]:
                    outcome = "retry"
                    mid["retry_requested"] = True
                    keep(aviso + "; reintentando con RF/ICQ menor")
                    cortar()
                    mid["pendientes"] = []
                    return
                if mid["complete"]:
                    keep(aviso + "; continúo la conversión")
                    continue
                outcome = "mid_fail"
                mid["fail"] = aviso + "; conversión detenida"
                keep(mid["fail"])
                cortar()
                mid["pendientes"] = []
                return

    def parse(line):
        nonlocal last_save, last_pct
        keep(line[:300])
        m = RE_PROGRESS.search(line)
        if not (m and "Encoding:" in line):
            return
        last_pct = min(100.0, float(m.group(1)))
        if mid:
            mid_at(last_pct)
        now = time.time()
        if now - last_save < 2:
            return
        fps = RE_FPS.search(line)
        try:
            _update(conn, job_id, progress=last_pct,
                    fps=float(fps.group(1)) if fps else None,
                    eta=_parse_eta(line), message=line[:200])
        except Exception:  # noqa: BLE001
            pass
        last_save = now

    while True:
        try:
            size = os.path.getsize(log_path)
        except OSError:
            size = 0
        if size > pos:
            try:
                with open(log_path, "rb") as fh:
                    fh.seek(pos)
                    chunk = fh.read(size - pos)
                pos = size
            except OSError:
                chunk = b""
            for ch in chunk.decode("utf-8", "replace"):
                if ch in ("\r", "\n"):
                    line = buf.strip()
                    buf = ""
                    if line:
                        parse(line)
                else:
                    buf += ch
                    if len(buf) > 4000:
                        buf = buf[-2000:]

        if os.path.exists(exit_path):
            time.sleep(0.2)          # que el wrapper acabe de escribir el log
            try:
                with open(exit_path, "r", encoding="utf-8", errors="replace") as fh:
                    txt = fh.read().strip()
            except OSError:
                txt = ""
            try:
                return int(txt), outcome
            except ValueError:
                return None, outcome

        if os.path.exists(_cancel_flag(job_id)):
            return None, outcome

        if jf_action() == "requeue" and pause_hits(LOCAL_WORKER) and \
                time.time() - last_jf_check > 60:
            last_jf_check = time.time()
            busy, _why, _m = jellyfin_transcode_state()
            if busy:
                _lset(job_id, jf_interrupt=True, stop=True)
                _signal_group(pid, signal.SIGTERM)

        if _pid_alive(pid):
            grace = 0
        else:
            grace += 1
            if grace > 20:           # 10 s muerto y sin código: se da por fallido
                return None, outcome
        time.sleep(0.5)


# Marca que deja run.sh al parar el contenedor (no al reiniciar solo la app,
# que no corta HandBrake). Con ella, al cerrar la app se reencola lo que iba.
STOP_FLAG = os.environ.get("STOP_FLAG", "/data/stop-app")
INTERRUPT_MAX = 3      # interrumpido tantas veces seguidas: a error, no en bucle


def _requeue_interrupted(conn, job, why, count=False):
    """Devuelve a la cola un trabajo que se cortó a medias (contenedor parado,
    apagón): se borra la salida parcial y se convertirá otra vez desde cero.

    `count`: solo los cortes de golpe cuentan para el tope (un fichero que
    tumba el contenedor no puede reencolarse sin fin); parar el contenedor
    para actualizar no cuenta, por muchas veces que pase."""
    _drop_outputs(os.path.splitext(job.get("out_path") or "")[0])
    for p in list(_job_files(job["id"])[:2]) + [_cancel_flag(job["id"])]:
        try:
            os.remove(p)
        except OSError:
            pass
    veces = int(job.get("interrupted") or 0) + (1 if count else 0)
    if count and veces >= INTERRUPT_MAX:
        _update(conn, job["id"], status="error", finished=time.time(), pid=None,
                out_path=None, interrupted=veces,
                message=_T(f"se interrumpió {veces} veces seguidas ({why}): revísalo",
                           f"interrupted {veces} times in a row ({why}): check it"))
        if (job.get("kind") or "") == "test":
            if not job.get("tune_id"):
                _rm_file(job.get("test_src"))
            _resume_test_pause(job.get("worker") or LOCAL_WORKER)
            if job.get("tune_id"):
                _tune_job_failed_async(job["id"])
        return False
    _update(conn, job["id"], status="queued", progress=0.0, fps=None, eta=None,
            started=None, claimed_at=None, out_path=None, pid=None,
            cancel_requested=0, requeue_after_jf=0, pause_requested=0,
            pause_auto=0, pause_manual=0, pause_test=0, pause_since=None, paused_sec=0,
            finish_rc=None, interrupted=veces,
            message=_T(f"reencolado: {why}", f"re-queued: {why}"))
    if (job.get("kind") or "") == "test":
        _resume_test_pause(job.get("worker") or LOCAL_WORKER)
    return True


def _still_running(pid):
    """¿Sigue vivo de verdad? Un proceso muerto sin recoger (zombi) responde a
    kill(0) y haría esperar los 4 s enteros: si es hijo nuestro se recoge, y
    si no, se mira su estado en /proc."""
    try:
        if os.waitpid(int(pid), os.WNOHANG)[0]:
            return False
    except (ChildProcessError, OSError, ValueError):
        pass
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as fh:
            if fh.read().rsplit(b")", 1)[-1].split()[0] == b"Z":
                return False
    except (OSError, ValueError, IndexError):
        pass
    return _pid_alive(pid)


def on_shutdown():
    """La app se cierra. Si es porque se para el contenedor (marca de run.sh),
    se corta lo que convierte esta máquina y vuelve a la cola, con la salida a
    medias borrada. Si solo se reinicia la app, HandBrake sigue (como siempre).
    Tiene que caber en los 10 s que da Docker antes de matarlo todo."""
    if not os.path.exists(STOP_FLAG):
        return False
    with _lock:
        _state["shutting"] = True
        vivos = {jid: st.get("pid") for jid, st in _local.items()}
    pids = [pid for pid in vivos.values() if pid]
    for pid in pids:
        _signal_group(pid, signal.SIGCONT)      # congelado no atiende a SIGTERM
        _signal_group(pid, signal.SIGTERM)
    limite = time.time() + 4
    while any(_still_running(pid) for pid in pids) and time.time() < limite:
        time.sleep(0.2)
    for pid in pids:
        if _still_running(pid):
            _signal_group(pid, signal.SIGKILL)
    if not vivos:
        return False
    hechos = 0
    conn = db.connect()
    try:
        for jid in vivos:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
            if row and row["status"] == "running":
                _requeue_interrupted(conn, dict(row), _T("el contenedor se paró",
                                                         "the container was stopped"))
                hechos += 1
        conn.commit()
    finally:
        conn.close()
    return hechos > 0


def _drop_outputs(out_base):
    """Borra la salida parcial (y sus extensiones habituales) de un trabajo."""
    for suffix in ("", ".mkv", ".mp4", ".m4v", ".webm", ".mid.mkv"):
        try:
            if out_base and os.path.exists(out_base + suffix):
                os.remove(out_base + suffix)
        except OSError:
            pass


def _test_source_share(conn, job):
    """Bytes del original que corresponden a la duración codificada en la prueba."""
    try:
        full = job.get("path")
        full_size = os.path.getsize(full) if full else 0
        fila = conn.execute("SELECT duration FROM files WHERE path = ?", (full,)).fetchone()
        full_dur = float(fila["duration"]) if fila and fila["duration"] else 0.0
        if full_dur <= 0:
            full_dur = float(_probe_duration(full) or 0)
        clip_dur = float(job.get("duration") or 0)
        if full_size and full_dur > 0 and clip_dur > 0:
            return float(full_size) * clip_dur / full_dur
    except Exception:  # noqa: BLE001
        pass
    return None


def _test_estimates(conn, job, size, fin):
    """(tamaño, segundos) estimados del vídeo completo a partir de la prueba.

    La prueba codifica un montaje de fragmentos de duración conocida (job.duration);
    si el resultado ocupa `size` y tardó `fin - started`, el vídeo completo de
    `files.duration` ocupará y tardará proporcionalmente lo mismo.
    """
    try:
        clip_dur = float(job.get("duration") or 0)
    except (TypeError, ValueError):
        clip_dur = 0.0
    src_dur = None
    try:
        fila = conn.execute("SELECT duration FROM files WHERE path = ?",
                            (job.get("path"),)).fetchone()
        if fila and fila["duration"]:
            src_dur = float(fila["duration"])
    except Exception:  # noqa: BLE001
        src_dur = None
    if not src_dur:
        try:
            src_dur = float(_probe_duration(job.get("path")) or 0) or None
        except Exception:  # noqa: BLE001
            src_dur = None
    if not (clip_dur > 0 and src_dur and src_dur > 0 and size):
        return None, None
    factor = src_dur / clip_dur
    est_size = int(round(float(size) * factor))
    est_seconds = None
    try:
        fila = conn.execute("SELECT started, created FROM jobs WHERE id = ?",
                            (job.get("id"),)).fetchone()
        t0 = (fila["started"] or fila["created"]) if fila else job.get("started")
        if t0 and fin and fin > t0:
            est_seconds = round((float(fin) - float(t0)) * factor, 1)
    except Exception:  # noqa: BLE001
        est_seconds = None
    return est_size, est_seconds


def _close_job(conn, job, rc, out_path, note, log_lines, canceled, jf_interrupt, pausado,
               finished=None):
    """Cierra un trabajo: éxito con verificación, cancelado, reencolado o error.

    `finished` permite pasar el instante en que terminó de verdad (el agente lo
    sabe antes que el servidor, que puede tardar en ver el fichero por NFS).
    """
    fin = finished or time.time()
    out_base = os.path.splitext(out_path or "")[0]
    if rc == 0 and not canceled and (job.get("kind") or "") == "test":
        # prueba de conversión: mismas comprobaciones que una conversión real,
        # pero sobre el trozo de 30 s; sin avisos, sin muestras y sin escanear
        final = out_path if out_path and os.path.exists(out_path) else None
        src = job.get("test_src")
        if not src:
            # sin trozo no se toca nada de la biblioteca: se cierra como error
            _update(conn, job["id"], status="error", finished=fin, progress=100.0,
                    eta=0, paused_sec=pausado, out_path=out_path or out_base,
                    message=(_T("prueba sin trozo de vídeo: no se ha tocado la biblioteca",
                                "test has no video clip: the library was left untouched"))[:250],
                    log="\n".join(log_lines[-25:]))
            try:
                os.remove(_cancel_flag(job["id"]))
            except OSError:
                pass
            conn.close()
            _resume_test_pause(job.get("worker") or LOCAL_WORKER)
            return
        size = None
        if final:
            try:
                size = os.path.getsize(final)
            except OSError:
                size = None
            _fix_owner(final)
            # El ahorro debe compararse con la parte proporcional del original,
            # no con el trozo sin comprimir: si no, salta un «97 % menos» falso.
            size_src = _test_source_share(conn, job)
            try:
                checks = verify_output(src, final, job.get("preset_full") or "",
                                       size_src=size_src, tracks_ref=job["path"])
            except Exception as e:  # noqa: BLE001
                checks = [{"label": "verificación", "ok": False, "detail": str(e)[:160]}]
            ok = bool(checks) and all(c["ok"] for c in checks)
            ssim = None
            ssim_frags = []
            try:
                # el SSIM de la prueba se mide aquí, sea local o remota: el
                # montaje son 3 fragmentos de 20 s y se mide cada uno por
                # separado, así sale al momento sin esperar a que el agente
                # quede libre de la conversión en marcha
                ssim, ssim_frags = compute_ssim_detail(src, final, partes=TEST_PARTS)
            except Exception as e:  # noqa: BLE001
                log_lines.append(f"SSIM: {type(e).__name__}: {e}"[:200])
            if not job.get("tune_id") or job.get("verify_tune"):
                _rm_file(src)                # trozo o montaje ya no hacen falta
            est_size, est_seconds = _test_estimates(conn, job, size, fin)
            _update(conn, job["id"], status="done", progress=100.0, finished=fin,
                    out_path=final, out_size=size, est_size=est_size,
                    est_seconds=est_seconds, eta=0, paused_sec=pausado,
                    verify=json.dumps(checks, ensure_ascii=False),
                    verify_ok=1 if ok else 0,
                    ssim=ssim, ssim_at=time.time() if ssim is not None else None,
                    ssim_frags=_clean_ssim_frags(ssim_frags) if ssim is not None else "",
                    message=((("completado y verificado" if ok else "completado, revisar")
                              + note + _T(" (prueba)", " (test)"))[:250]),
                    log="\n".join(log_lines[-25:]))
        else:
            _update(conn, job["id"], status="done", progress=100.0, finished=fin,
                    out_path=out_path or out_base, out_size=None, eta=0,
                    paused_sec=pausado, verify_ok=0,
                    verify=json.dumps([{"label": "Fichero generado", "ok": False,
                                        "detail": "no existe la salida", "key": "file"}],
                                      ensure_ascii=False),
                    message=(_T("prueba sin salida", "test produced no output") + note)[:250],
                    log="\n".join(log_lines[-25:]))
            if not job.get("tune_id") or job.get("verify_tune"):
                _rm_file(src)
        try:
            os.remove(_cancel_flag(job["id"]))
        except OSError:
            pass
        conn.close()
        _resume_test_pause(job.get("worker") or LOCAL_WORKER)
        if job.get("tune_id"):
            _tune_job_closed(job["id"])
        elif job.get("verify_tune"):
            _tune_verify_finish(job["id"])
            _tune_cleanup(job["verify_tune"])
        return
    if rc == 0 and not canceled and job.get("kind") == "bench":
        # prueba de velocidad: solo interesa la muestra (velocidad y ratio),
        # sin verificación, sin avisos y sin dejar basura en Convertidos
        final = out_path if out_path and os.path.exists(out_path) else None
        size = None
        try:
            size = os.path.getsize(final) if final else None
        except OSError:
            size = None
        _update(conn, job["id"], status="done", progress=100.0, finished=fin,
                out_path=None, out_size=size, message="prueba de velocidad",
                log="\n".join(log_lines[-8:]))
        try:
            _record_stat(conn, dict(job, out_size=size, finished=fin,
                                    label=_bench_label_of(job.get("name"))))
        except Exception:  # noqa: BLE001
            pass
        conn.commit()
        try:
            os.remove(_cancel_flag(job["id"]))
        except OSError:
            pass
        if final:
            try:
                os.remove(final)
            except OSError:
                pass
        conn.close()          # el resto de ramas lo cierra al final
        return
    if rc == 0 and not canceled:
        final = out_path if out_path and os.path.exists(out_path) else None
        try:
            size = os.path.getsize(final) if final else None
        except OSError:
            size = None
        _fix_owner(final)
        try:
            checks = verify_output(job["path"], final, job["preset_full"] or "",
                                   sel=job_selection(job))
        except Exception as e:  # noqa: BLE001
            checks = [{"label": "verificación", "ok": False, "detail": str(e)[:160]}]
        ok = bool(checks) and all(c["ok"] for c in checks)
        # autosustitución: queda pendiente hasta conocer el SSIM (y solo si los
        # checks pasaron; si alguno falla no se sustituye nunca)
        auto_pend = 1 if (ok and final and auto_replace_on()) else 0
        with _lock:                      # con rename_output: o antes o después, no a la vez
            fila = conn.execute("SELECT out_name FROM jobs WHERE id = ?", (job["id"],)).fetchone()
            job = dict(job, out_name=fila["out_name"] if fila else None)
            final = _apply_out_name(final, job["out_name"])
            _update(conn, job["id"], status="done", progress=100.0, finished=fin,
                    out_path=final or out_base, out_size=size, eta=0, paused_sec=pausado,
                    verify=json.dumps(checks, ensure_ascii=False), verify_ok=1 if ok else 0,
                    auto_replace_pending=auto_pend,
                    message=("completado y verificado" if ok else "completado, revisar") + note,
                    log="\n".join(log_lines[-25:]))
        # muestra para las estimaciones (no depende de que el historial se borre)
        try:
            _record_stat(conn, dict(job, out_size=size, finished=fin))
        except Exception:  # noqa: BLE001
            pass
        # el aviso se guarda con su id: cuando llegue el SSIM se edita y se
        # añade la calidad al mismo mensaje, sin mandar otro
        aviso = dict(job, out_path=final)
        mid = _notify_done_msg(job, _done_message(aviso, size, ok, checks),
                               {"name": _final_name(aviso), "ok": bool(ok),
                                "src": job.get("size") or 0, "out": size or 0})
        if mid:
            try:
                _update(conn, job["id"], tg_msg_id=mid)
            except Exception:  # noqa: BLE001
                pass
        try:
            # con autosustitución el SSIM es imprescindible aunque esté
            # apagado «Analizar SSIM tras cada conversión»
            if (cfg.get("ssim_auto") or (auto_replace_on() and ok)) and final:
                request_ssim(job["id"])
        except Exception:  # noqa: BLE001
            pass
        # indexa el fichero nuevo para que aparezca en la biblioteca
        try:
            scanner.scan(force=False)
        except Exception:  # noqa: BLE001
            pass
    elif canceled and jf_interrupt:
        _drop_outputs(out_base)
        # al volver a la cola se limpian las banderas: si no, el siguiente
        # cierre volvería a reencolarlo y el agente lo cancelaría en bucle
        _update(conn, job["id"], status="queued", progress=0.0, fps=None, eta=None,
                started=None, out_path=None, pid=None,
                cancel_requested=0, requeue_after_jf=0, pause_requested=0,
                pause_auto=0, pause_manual=0, pause_since=None, paused_sec=0,
                message=f"reencolado: {media_names()} empezó a transcodificar")
        notify_event("pause", _T(
            f"⏸ <b>Conversión pausada</b>\n{media_names()} está transcodificando, así que "
            f"<i>{_tg(job['name'][:80])}</i> vuelve a la cola.",
            f"⏸ <b>Conversion re-queued</b>\n{media_names()} is transcoding, so "
            f"<i>{_tg(job['name'][:80])}</i> goes back to the queue."))
    elif canceled:
        _update(conn, job["id"], status="canceled", finished=fin, paused_sec=pausado,
                message="cancelado por el usuario", log="\n".join(log_lines[-15:]))
        _drop_outputs(out_base)
    else:
        motivo = encoder_problem(job.get("worker") or LOCAL_WORKER, job.get("preset_full") or "")
        _update(conn, job["id"], status="error", finished=fin, paused_sec=pausado,
                message=(f"HandBrake salió con código {rc}: {motivo}" if motivo
                         else f"HandBrake salió con código {rc}")[:250],
                log="\n".join(log_lines[-25:]))
        if (job.get("kind") or "") != "test":
            notify_event("error", _T(f"❌ <b>Error al convertir</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                     f"código {rc}: {_tg((log_lines[-1] if log_lines else '')[:150])}",
                                     f"❌ <b>Conversion failed</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                     f"code {rc}: {_tg((log_lines[-1] if log_lines else '')[:150])}"),
                         {"name": job.get("name"),
                          "why": (motivo or _T(f"código {rc}", f"code {rc}"))})
    if (job.get("kind") or "") == "test":
        _resume_test_pause(job.get("worker") or LOCAL_WORKER)
        if not (canceled and jf_interrupt):
            if job.get("tune_id"):
                _tune_job_failed_async(job["id"])
            elif job.get("verify_tune"):
                _rm_file(job.get("test_src"))
                _tune_verify_failed_async(job["id"])
            else:
                _rm_file(job.get("test_src"))  # una prueba que falla o se cancela no deja el trozo
    try:
        os.remove(_cancel_flag(job["id"]))
    except OSError:
        pass
    conn.close()
    try:
        _queue_run_note(job["id"])       # ¿se ha vaciado la cola? balance final
    except Exception:  # noqa: BLE001
        pass


def _recover_pause_text(job, suspended):
    """Cómo se describe una pausa recuperada al reiniciar la app (None si no lo está)."""
    if not suspended:
        return None
    return "pausa manual" if job.get("pause_manual") else f"pausado por {media_names()}"


def _watch(job_id, job, pid, out_path, note=""):
    """Vigila un trabajo ya lanzado y lo cierra cuando HandBrake termina.

    Sirve tanto para el arranque normal como para reengancharse tras reiniciar
    la app (el proceso de HandBrake sigue vivo en su propia sesión).
    """
    log_path, exit_path, _script = _job_files(job_id)
    conn = db.connect()
    log_lines = []

    def keep(line):
        if not line:
            return
        log_lines.append(line)
        if len(log_lines) > 60:
            del log_lines[:-60]

    with _lock:
        st = _local.get(job_id)
    if st is None:                       # llamado suelto (pruebas): se apunta aquí
        _register_local(job, pid)
    suspended = bool(_lget(job_id, "suspended"))
    manual = bool(_lget(job_id, "manual"))
    if suspended:
        _update(conn, job_id, message=("⏸ pausado por ti (recuperado tras reinicio)"
                                       if manual else
                                       f"⏸ pausado por {media_names()} (recuperado tras reinicio)"))
    if pid:
        threading.Thread(target=_pause_monitor, args=(pid, job_id),
                         daemon=True, name="pause-monitor").start()

    rc, outcome = _tail_log(job_id, pid, log_path, exit_path, conn, keep, job=job)
    if _state.get("shutting"):
        return              # se para el contenedor: lo reencola on_shutdown
    mid = job.get("_mid") or {}
    if (outcome == "retry" or outcome == "mid_fail") and mid.get("tmp"):
        try:
            if os.path.exists(mid["tmp"]):
                os.remove(mid["tmp"])
        except OSError:
            pass
        # el intento cortado no dejó salida válida; se borra lo parcial
        _drop_outputs(os.path.splitext(out_path)[0])
    if outcome == "retry" and (os.path.exists(_cancel_flag(job_id))
                                or _state.get("shutting")):
        outcome = None       # cancelado justo al reintentar: se cierra como cancelado
    if outcome == "retry":
        info = _lower_preset_file(job.get("preset"), mid.get("step") or 5)
        if info:
            antes, despues, ruta = info
            nuevo = dict(job)
            nuevo.update({
                "_ssim_retried": True,
                "_preset_file": ruta,
                "_temp_preset": ruta,
                "_retry_from": antes,
                "_retry_to": despues,
                "_retry_note": _T(
                    f" · RF/ICQ bajado de {antes:g} a {despues:g} (reintento)",
                    f" · RF/ICQ lowered from {antes:g} to {despues:g} (retry)"),
            })
            for clave in ("_mid",):
                nuevo.pop(clave, None)
            _run(nuevo, retry=True)
            conn.close()
            return
        outcome = "mid_fail"
        mid["fail"] = _T("no se pudo bajar el RF/ICQ para el reintento",
                         "could not lower RF/ICQ for the retry") + "; " + str(mid.get("fail") or "")
        keep(mid["fail"])
    if outcome is None and rc == 0 and mid.get("tmp"):
        if not _remux_mkv(mid["tmp"], out_path):
            rc = 1
            note = (note or "") + " · " + _T("falló el remux del MKV temporal",
                                              "temporary MKV remux failed")
            keep(_T("remux del MKV temporal falló", "temporary MKV remux failed"))
    if mid.get("tmp"):
        try:
            if os.path.exists(mid["tmp"]):
                os.remove(mid["tmp"])
        except OSError:
            pass
    if outcome == "mid_fail":
        rc = 1
        if mid.get("fail"):
            note = (note or "") + " · " + mid["fail"]
    pausado = round(_paused_seconds(job_id), 1)
    with _lock:
        st_actual = _local.get(job_id)
        token = job.get("_token")
        if st_actual is not None and (token is None or st_actual.get("token") is token):
            st = _local.pop(job_id, None) or {}
        else:
            st = {}
    _cleanup_temp_preset(job)

    canceled = st.get("stop") or os.path.exists(_cancel_flag(job_id))
    _close_job(conn, job, rc, out_path, note, log_lines, canceled,
               bool(st.get("jf_interrupt")), pausado)


def _elapsed(job):
    """Segundos de reloj desde que arrancó hasta que terminó."""
    st = job.get("started")
    if not st:
        return 0.0
    fin = job.get("finished") or time.time()
    try:
        return max(0.0, float(fin) - float(st))
    except (TypeError, ValueError):
        return 0.0


def _linea_ssim(valor):
    """Línea de calidad para el aviso, con aviso si baja del umbral."""
    try:
        raw_min = cfg.get("ssim_min")
        umbral = 0.95 if raw_min is None else float(raw_min)
    except Exception:  # noqa: BLE001
        umbral = 0.95
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return ""
    if v < umbral:
        return _T(f"\n⚠️ Calidad visual (SSIM) {ssim_pct(v)}, por debajo del umbral {ssim_pct(umbral, None)}",
                  f"\n⚠️ Visual quality (SSIM) {ssim_pct(v)}, below the {ssim_pct(umbral, None)} threshold")
    return _T(f"\n🎚️ Calidad visual (SSIM) {ssim_pct(v)}", f"\n🎚️ Visual quality (SSIM) {ssim_pct(v)}")


def _done_message_con_ssim(job, valor):
    """El mismo aviso de fin, reconstruido, con la calidad añadida al final."""
    try:
        checks = json.loads(job.get("verify") or "[]")
    except Exception:  # noqa: BLE001
        checks = []
    return (_done_message(job, job.get("out_size"), bool(job.get("verify_ok")), checks)
            + _linea_ssim(valor))


def _notify_done_msg(job, texto, data=None):
    """Manda el aviso de fin y devuelve el id del mensaje (None si no toca o si
    se guarda para el resumen: entonces no hay mensaje propio que editar)."""
    try:
        if not cfg.get("notify_done"):
            return None
    except Exception:  # noqa: BLE001
        pass
    if not _notify_gate("done", texto, data):
        return None
    mid, err = notify_msg(texto)
    if err:
        return None
    return mid


def _final_name(job):
    """Nombre del fichero convertido: el del original con la extensión de la
    salida («Peli.mpg» → «Peli.mkv»), o el que se le dio desde la cola."""
    nombre = job.get("name") or ""
    ext = os.path.splitext(job.get("out_path") or "")[1]
    if not ext:
        return nombre
    return (job.get("out_name") or os.path.splitext(nombre)[0]) + ext


def _done_message(job, size, ok, checks):
    src_size = job.get("size") or 0
    saved = f" ({100 * (1 - size / src_size):.0f}%)" if src_size and size else ""
    head = (_T("✅ <b>Conversión terminada</b>", "✅ <b>Conversion finished</b>") if ok
            else _T("⚠️ <b>Conversión terminada, revisar</b>", "⚠️ <b>Conversion finished, needs review</b>"))
    if checks:
        pasan = sum(1 for c in checks if c.get("ok"))
        if ok:
            head += " " + (_T("· verificado (%d/%d)", "· verified (%d/%d)")
                           % (pasan, len(checks)))
        else:
            head += " " + (_T("· revisar (%d/%d)", "· check (%d/%d)")
                           % (pasan, len(checks)))
    lines = [head, f"<i>{_tg(_final_name(job))[:90]}</i>"]
    if size and src_size:
        lines.append(f"{_fmt_bytes(src_size)} → {_fmt_bytes(size)}{saved}")
    elif size:
        lines.append(_fmt_bytes(size))
    # las mismas comprobaciones que enseña la web, una por línea con su ✓ o ✗
    for c in checks:
        etiqueta = _chk_label(c)
        detalle = "" if c.get("key") == "codec" else (c.get("detail") or "")
        texto = f'{"✓" if c.get("ok") else "✗"} {etiqueta}'
        if detalle:
            texto += f' — {_tg(detalle)}'
        lines.append(texto[:250])
    seg = _elapsed(job)
    if seg:
        pausa = float(job.get("paused_sec") or 0)
        efectivo = max(0.0, seg - pausa)
        linea = _T(f"⏱ Reloj {_fmt_dur(seg)} · efectivo {_fmt_dur(efectivo)}",
                   f"⏱ Wall {_fmt_dur(seg)} · effective {_fmt_dur(efectivo)}")
        if job.get("duration"):
            linea += _T(f" ({efectivo / job['duration']:.2f}× la duración del vídeo)",
                        f" ({efectivo / job['duration']:.2f}× the video duration)")
        if pausa >= 60:
            linea += _T(f" · {_fmt_dur(pausa)} en pausa", f" · {_fmt_dur(pausa)} paused")
        lines.append(linea)
    if base_url():
        lines.append(f'<a href="{base_url()}?v=queue">{_T("Abrir la cola", "Open the queue")}</a>')
    return "\n".join(lines)



# ------------------------------------------------------------ pruebas de conversión
def _pruebas_root():
    return os.path.join(OUTPUT_ROOT, PRUEBAS_DIR)


def _rm_file(path):
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def _test_output_base(rel, ext, suffix=""):
    """Ruta (sin extensión) del vídeo de una prueba: OUTPUT_ROOT/pruebas."""
    root = _pruebas_root()
    stem = os.path.splitext(os.path.basename(rel or ""))[0] or "prueba"
    base = os.path.join(root, f"{stem} - prueba{suffix}")
    if not _inside(OUTPUT_ROOT, base):
        raise ValueError(_T("ruta de salida fuera de la carpeta de convertidos",
                            "output path outside the output folder"))
    n = 1
    target = base
    while os.path.exists(target + ext):
        target = f"{base} ({n})"
        n += 1
    return target


def _cut_test_clip(src, at, seconds, ext):
    """Corta un trozo del original sin pérdida y con marcas de tiempo a cero.

    No se copia el flujo (-c copy): al buscar entre fotogramas clave el trozo
    empezaba con retraso o con B-frames descuadrados y HandBrake descartaba
    fotogramas al codificarlo. Eso desalineaba la comparación y el SSIM salía
    igual de bajo aunque se bajara mucho el RF. Recodificar el trozo en
    sin pérdida (libx264 qp 0) apenas cuesta unos segundos y lo deja limpio.

    El trozo temporario va siempre en MKV: libx264 y FFV1 no caben en WebM
    (ni en otros contenedores que no los admiten), y el nombre solo lo usa
    HandBrake como fuente; la extensión final la decide el perfil.
    """
    os.makedirs(_pruebas_root(), exist_ok=True)
    clip = os.path.join(_pruebas_root(), f".fuente-{uuid.uuid4().hex[:10]}.mkv")
    try:
        v = _vstream(_probe(src)) or {}
    except Exception:  # noqa: BLE001
        v = {}
    pix = str(v.get("pix_fmt") or "yuv420p")
    soportados = {"yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le",
                  "yuv444p10le", "gray", "gray10le"}
    if pix in soportados:
        vargs = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", pix]
    else:
        vargs = ["-c:v", "ffv1", "-level", "3", "-pix_fmt", pix]
    # el audio se recodifica (no se copia): al copiarlo con -ss entran
    # paquetes de antes del corte, que con make_zero retrasan el vídeo varios
    # segundos y estiran el trozo más allá de los 10 s
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y",
           "-ss", f"{at:.3f}", "-i", src, "-t", f"{seconds:.3f}",
           "-map", "0:v:0?", "-map", "0:a?", "-c:a", "aac", "-b:a", "192k"] + vargs + [
           "-map_metadata", "0", "-map_chapters", "-1",
           "-avoid_negative_ts", "make_zero", clip]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except FileNotFoundError as e:
        raise ValueError(_T("falta ffmpeg para cortar el trozo de prueba",
                            "ffmpeg is needed to cut the test clip")) from e
    except subprocess.TimeoutExpired as e:
        _rm_file(clip)
        raise ValueError(_T("ffmpeg tardó demasiado en cortar el trozo",
                            "ffmpeg took too long to cut the clip")) from e
    if r.returncode != 0 or not os.path.isfile(clip) or os.path.getsize(clip) == 0:
        _rm_file(clip)
        lineas = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
        detalle = lineas[-1][:160] if lineas else f"código {r.returncode}"
        raise ValueError(_T("no se pudo cortar el trozo de prueba: ",
                            "could not cut the test clip: ") + detalle)
    return clip


def _test_fragments(dur):
    """Elige los 3 fragmentos de 20 s repartidos por el vídeo (inicio, centro y final).

    Devuelve (segundos_por_fragmento, [inicios...]). Si el vídeo dura menos de
    60 s se reparte en tres trozos iguales sin solaparse.
    """
    dur = float(dur)
    partes = TEST_PARTS
    if dur <= TEST_SECONDS * partes:
        largo = dur / partes
        return largo, [i * largo for i in range(partes)]
    largo = float(TEST_SECONDS)
    inicios = []
    for i in range(partes):
        centro = (i + 0.5) * dur / partes
        inicios.append(max(0.0, min(dur - largo, centro - largo / 2.0)))
    return largo, inicios


def _pick_motion_start(src, dur, seconds=10.0):
    """Inicio del fragmento de ``seconds`` con más movimiento (según el bitrate).

    Lee solo los tamaños de paquete de vídeo con ffprobe, sin decodificar; el
    tramo de 10 s con más bytes suele coincidir con la escena de más detalle o
    movimiento. Devuelve None si no se puede leer (la prueba sigue sin él).
    """
    dur = float(dur or 0)
    seconds = float(seconds)
    if dur <= 0:
        return None
    # Leer los paquetes de una película grande por NFS lleva su tiempo (unos
    # 110 MB/s: 2 min para 14 GB). El límite se calcula por tamaño para no
    # abortar siempre en películas largas.
    limite = 45.0
    try:
        limite = max(limite, os.path.getsize(src) / (30.0 * 1024 * 1024))
    except OSError:
        pass
    limite = min(limite, 1800.0)
    try:
        cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
               "-show_entries", "packet=pts_time,size", "-of", "csv=p=0", src]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=limite)
    except subprocess.TimeoutExpired:
        print(f"[prueba] ffprobe tardó más de {limite:.0f} s en {os.path.basename(src)}: "
              "sin prueba de movimiento", flush=True)
        return None
    except Exception:  # noqa: BLE001
        return None
    if r.returncode != 0:
        return None
    bins = {}
    for linea in (r.stdout or "").splitlines():
        partes = linea.strip().split(",")
        if len(partes) < 2:
            continue
        try:
            t = float(partes[0])
            size = float(partes[1])
        except ValueError:
            continue
        b = int(t // 2.0)
        bins[b] = bins.get(b, 0.0) + size
    if not bins:
        return None
    cuantos = max(1, int(round(seconds / 2.0)))
    margen = min(300.0, max(90.0, dur * 0.10))
    if dur - seconds <= 2 * margen:
        margen = 0.0
    mejor = None
    mejor_total = -1.0
    for b in bins:
        inicio_b = float(b) * 2.0
        if inicio_b < margen or inicio_b > dur - seconds - margen:
            continue  # fuera de la cabecera/créditos y del final
        total = sum(bins.get(b + i, 0.0) for i in range(cuantos))
        if total > mejor_total:
            mejor_total = total
            mejor = b
    if mejor is None:
        for b in bins:
            total = sum(bins.get(b + i, 0.0) for i in range(cuantos))
            if total > mejor_total:
                mejor_total = total
                mejor = b
    inicio = max(0.0, min(float(mejor) * 2.0, max(0.0, dur - seconds)))
    return inicio


def _cut_test_montage(src, inicios, seconds, ext):
    """Corta los trozos de una prueba y los une en un solo vídeo sin pérdida.

    Se hace en un único ffmpeg con el filtro concat: unir los trozos ya
    cortados con -c copy dejaba huecos de marcas de tiempo en las juntas
    (HandBrake descartaba fotogramas y la salida quedaba desalineada, con un
    SSIM falsamente bajo). Codificar el montaje con libx264 qp 0 mantiene la
    calidad y deja un flujo constante.
    """
    os.makedirs(_pruebas_root(), exist_ok=True)
    # Matroska admite tanto libx264 como FFV1; usar la extensión del original
    # (WebM/MP4) hacía fallar la prueba con códecs que su contenedor no admite.
    out = os.path.join(_pruebas_root(), f".fuente-{uuid.uuid4().hex[:10]}.mkv")
    try:
        info = _probe(src)
    except Exception as e:  # noqa: BLE001
        raise ValueError(_T("no se pudo leer el vídeo para la prueba: ",
                            "could not read the video for the test: ") + str(e)[:160]) from e
    v = _vstream(info) or {}
    if not v:
        raise ValueError(_T("el vídeo no tiene pista de vídeo", "the video has no video track"))
    pix = str(v.get("pix_fmt") or "yuv420p")
    soportados = {"yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le",
                  "yuv444p10le", "gray", "gray10le"}
    if pix in soportados:
        vargs = ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-pix_fmt", pix]
    else:
        vargs = ["-c:v", "ffv1", "-level", "3", "-pix_fmt", pix]
    fps = str(v.get("avg_frame_rate") or "")
    if not fps or fps.startswith("0/") or fps.endswith("/0"):
        fps = str(v.get("r_frame_rate") or "")
    if not fps or fps.startswith("0/") or fps.endswith("/0"):
        fps = ""
    hay_audio = any(st.get("codec_type") == "audio" for st in (info.get("streams") or []))
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-y"]
    for at in inicios:
        cmd += ["-ss", f"{float(at):.3f}", "-t", f"{float(seconds):.3f}", "-i", src]
    n = len(inicios)
    if hay_audio:
        pares = "".join(f"[{i}:v:0][{i}:a:0]" for i in range(n))
        fc = f"{pares}concat=n={n}:v=1:a=1[v][a]"
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                "-c:a", "aac", "-b:a", "192k"]
    else:
        pares = "".join(f"[{i}:v:0]" for i in range(n))
        fc = f"{pares}concat=n={n}:v=1:a=0[v]"
        cmd += ["-filter_complex", fc, "-map", "[v]"]
    cmd += vargs
    if fps:
        cmd += ["-fps_mode", "cfr", "-r", fps]
    cmd += ["-map_metadata", "-1", "-map_chapters", "-1", out]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError as e:
        _rm_file(out)
        raise ValueError(_T("falta ffmpeg para preparar la prueba",
                            "ffmpeg is needed to prepare the test")) from e
    except subprocess.TimeoutExpired as e:
        _rm_file(out)
        raise ValueError(_T("ffmpeg tardó demasiado en preparar la prueba",
                            "ffmpeg took too long to prepare the test")) from e
    if r.returncode != 0 or not os.path.isfile(out) or os.path.getsize(out) == 0:
        _rm_file(out)
        lineas = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
        detalle = lineas[-1][:160] if lineas else f"código {r.returncode}"
        raise ValueError(_T("no se pudo preparar la prueba: ",
                            "could not prepare the test: ") + detalle)
    return out


def _add_motion_test(parent_id, src, rel, name, preset, preset_full, worker,
                     quality, priority, dur, created=None):
    """Crea una prueba hija de 10 s con la escena de más movimiento."""
    m_clip = None

    def padre_activo():
        conn = db.connect()
        try:
            r = conn.execute("SELECT status FROM jobs WHERE id = ?",
                             (parent_id,)).fetchone()
        finally:
            conn.close()
        return bool(r and r["status"] in ("queued", "running", "done"))

    try:
        m_sec = min(10.0, float(dur))
        if m_sec <= 0:
            return None
        m_at = _pick_motion_start(src, dur, m_sec)
        if m_at is None:
            print(f"[prueba] no se pudo localizar el trozo con más movimiento para "
                  f"#{parent_id} ({os.path.basename(src)})", flush=True)
            return None
        if not padre_activo():
            print(f"[prueba] la prueba #{parent_id} ya no está activa: "
                  "no se añade la de movimiento", flush=True)
            return None
        src_ext = os.path.splitext(src)[1].lower()
        if src_ext not in (".mkv", ".mp4", ".avi", ".mov", ".ts", ".m4v"):
            src_ext = ".mkv"
        m_clip = _cut_test_clip(src, m_at, m_sec, src_ext)
        m_dur = _probe_duration(m_clip) or m_sec
        m_size = os.path.getsize(m_clip)
        if not padre_activo():
            _rm_file(m_clip)
            print(f"[prueba] la prueba #{parent_id} ya no está activa: "
                  "no se añade la de movimiento", flush=True)
            return None
        conn = db.connect()
        try:
            # mientras se buscaba la escena, la principal pudo cambiar de
            # máquina o de puesto en la cola: la hija va donde esté ahora
            p = conn.execute("SELECT worker, priority FROM jobs WHERE id = ?",
                             (parent_id,)).fetchone()
            if p:
                worker = p["worker"] or worker
                priority = p["priority"] + 1 if p["priority"] is not None else priority
            cur = conn.execute(
                "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full,"
                " status, created, worker, priority, kind, test_src, test_at,"
                " parent_test, verify_tune, tune_q)"
                " VALUES (?,?,?,?,?,?,?,'queued',?,?,?,'test',?,?,?,?,?)",
                (src, rel, name, m_size, m_dur, preset, preset_full,
                 created if created is not None else time.time(), worker,
                 priority, m_clip, m_at, parent_id, None, quality))
            conn.commit()
            return cur.lastrowid
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    except Exception:
        if m_clip:
            try:
                if os.path.exists(m_clip):
                    os.remove(m_clip)
            except Exception:  # noqa: BLE001
                pass
        return None


# Se pueden lanzar pruebas mientras otras se preparan: los fragmentos se cortan
# de uno en uno (varios ffmpeg a la vez ahogarían el disco) y lo que aún no
# está en la cola se apunta aquí para no duplicarlo.
_test_cut_lock = threading.Lock()
# Pruebas pedidas cuyos fragmentos aún no se han cortado. Cortarlos lleva
# segundos por vídeo: con cientos, las últimas tardan mucho en estar en la cola,
# y mientras tanto hay que poder verlas y cancelarlas. Llevan un id negativo
# (todavía no son un trabajo); _prep_jobs dice en qué trabajo acabó cada una.
_test_prep = {}                  # id -> {path, name, preset, …}, en el orden en que se cortan
_prep_jobs = {}                  # id -> id del trabajo (las últimas PREP_JOBS_MAX)
PREP_JOBS_MAX = 5000
_prep_ids = itertools.count(-1, -1)


def _prep_drop(pid, job_id=None):
    """Quita una prueba de las que se están preparando: porque se cancela o,
    con `job_id`, porque ya es un trabajo. False si ya no estaba."""
    with _lock:
        if _test_prep.pop(pid, None) is None:
            return False
        if job_id:
            _prep_jobs[pid] = job_id
            while len(_prep_jobs) > PREP_JOBS_MAX:
                _prep_jobs.pop(next(iter(_prep_jobs)))
        return True


def _prep_list():
    """Las que se están preparando y se enseñan en la pestaña Prueba."""
    with _lock:
        return [dict(p, id=pid) for pid, p in _test_prep.items() if p["visible"]]


def start_test(paths, preset, worker=LOCAL_WORKER, verify_tune=None, quality=None, launch=None):
    """Encola pruebas de conversión: 3 fragmentos de 20 s repartidos por el vídeo.

    Los trozos se cortan ya (sin recodificar) y se unen en OUTPUT_ROOT/pruebas;
    el trabajo que se encola es un HandBrake normal sobre ese montaje, con las
    mismas comprobaciones que una conversión de verdad. No entra en la cola
    visible.

    `launch` es la marca de la tanda que pide la web: con ella, las que faltan
    por preparar salen en la pestaña Prueba y se pueden cancelar.
    """
    if verify_tune:                      # la del afinado no compite con las manuales
        return _prepare_tests(paths, preset, worker, verify_tune, quality)
    rutas = [(raw, library_path(raw)) for raw in paths]
    libres, ocupadas, pids = [], [], []
    ahora = time.time()
    with _lock:
        en_ello = {(p["path"], p["preset_full"]) for p in _test_prep.values()}
        for raw, p in rutas:
            if p and (p, preset) in en_ello:
                ocupadas.append({"path": p, "name": os.path.basename(p), "reason": "queued"})
                continue
            pid = None
            if p:
                en_ello.add((p, preset))
                pid = next(_prep_ids)
                _test_prep[pid] = {
                    "path": p, "name": os.path.basename(p), "preset_full": preset,
                    "preset": preset.rsplit("/", 1)[-1], "worker": worker or LOCAL_WORKER,
                    "created": ahora, "launch": launch, "visible": bool(launch), "cutting": False}
            libres.append(raw)
            pids.append(pid)
    try:
        created, skipped = _prepare_tests(libres, preset, worker, None, quality, pids)
    finally:
        for pid in pids:
            _prep_drop(pid)
    return created, ocupadas + skipped


def _prepare_tests(paths, preset, worker, verify_tune, quality, pids=None):
    """Corta los fragmentos de cada vídeo y encola su prueba (ver start_test).
    `pids`: el id en _test_prep de cada una; si ya no está, se canceló."""
    presets = {p["full"]: p for p in load_presets()}
    if preset not in presets:
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    leaf = presets[preset]["name"]
    problema = encoder_problem(worker or LOCAL_WORKER, preset)
    if problema:
        raise ValueError(problema)
    os.makedirs(_pruebas_root(), exist_ok=True)
    created, skipped = [], []
    ahora = time.time()

    def cancelada(pid, cortando=False):
        if pid is None:
            return False
        with _lock:
            if pid not in _test_prep:
                return True
            _test_prep[pid]["cutting"] = cortando
            return False

    for raw, pid in zip(paths, pids or [None] * len(paths)):
        p = library_path(raw)
        if cancelada(pid):
            skipped.append({"path": str(raw), "name": os.path.basename(str(raw)),
                            "reason": "canceled"})
            continue
        if not p:
            skipped.append({"path": str(raw), "name": os.path.basename(str(raw)),
                            "reason": "outside"})
            continue
        if not os.path.isfile(p):
            skipped.append({"path": p, "name": os.path.basename(p), "reason": "missing"})
            continue
        conn = db.connect()
        try:
            # La prueba de validación del afinado no debe quedarse esperando a
            # una prueba manual del mismo vídeo/perfil: forma parte del afinado.
            if verify_tune:
                dup = None
            else:
                dup = conn.execute(
                    "SELECT status FROM jobs WHERE path = ? AND kind = 'test'"
                    " AND status IN ('queued', 'running') AND preset_full = ?",
                    (p, preset)).fetchone()
            fila = conn.execute("SELECT name, size, duration FROM files WHERE path = ?",
                                (p,)).fetchone()
        finally:
            conn.close()
        if dup:
            skipped.append({"path": p, "name": os.path.basename(p), "reason": "queued"})
            continue
        dur = _probe_duration(p)
        if not dur or dur <= 0:
            dur = fila["duration"] if fila else None
        if not dur or dur <= 0:
            skipped.append({"path": p, "name": os.path.basename(p), "reason": "probe"})
            continue
        trozo, inicios = _test_fragments(dur)
        at = inicios[0]
        src_ext = os.path.splitext(p)[1].lower()
        if src_ext not in (".mkv", ".mp4", ".mov", ".m4v", ".avi", ".ts", ".webm"):
            src_ext = ".mkv"
        try:
            with _test_cut_lock:
                # esperando el turno también se puede cancelar
                clip = None if cancelada(pid, True) else _cut_test_montage(p, inicios, trozo, src_ext)
        except ValueError as e:
            skipped.append({"path": p, "name": os.path.basename(p), "reason": "cut",
                            "detail": str(e)})
            continue
        if clip is None or cancelada(pid, True):
            if clip:
                _rm_file(clip)
            skipped.append({"path": p, "name": os.path.basename(p), "reason": "canceled"})
            continue
        clip_dur = _probe_duration(clip) or trozo
        try:
            clip_size = os.path.getsize(clip)
        except OSError:
            clip_size = 0
        conn = db.connect()
        try:
            prio = conn.execute(
                "SELECT MIN(COALESCE(priority, id)) FROM jobs WHERE status = 'queued'"
                " AND COALESCE(kind, '') != 'bench'").fetchone()[0]
            prio = (prio if prio is not None else 0) - 10   # la prueba pasa delante
            cur = conn.execute(
                "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full,"
                " status, created, worker, priority, kind, test_src, test_at,"
                " verify_tune, tune_q)"
                " VALUES (?,?,?,?,?,?,?,'queued',?,?,?,'test',?,?,?,?)",
                (p, p[len(LIBRARY_ROOT) + 1:],
                 fila["name"] if fila else os.path.basename(p),
                 clip_size, clip_dur, leaf, preset, ahora, worker or LOCAL_WORKER,
                 prio, clip, at, verify_tune, quality))
            parent_id = cur.lastrowid
            conn.commit()
            if pid is not None and not _prep_drop(pid, parent_id):
                # la cancelaron justo ahora: el trabajo recién creado sobra
                cancel(parent_id)
                delete_test(parent_id)
                skipped.append({"path": p, "name": os.path.basename(p), "reason": "canceled"})
                continue
            created.append(parent_id)
            # La prueba hija (10 s de más movimiento) no se crea en los
            # fragmentos del afinado (tune_id): se añade a las pruebas manuales
            # y, al terminar bien, a la prueba independiente del afinado.
            if parent_id and not verify_tune:
                threading.Thread(
                    target=_add_motion_test,
                    args=(parent_id, p, p[len(LIBRARY_ROOT) + 1:],
                          fila["name"] if fila else os.path.basename(p),
                          leaf, preset, worker or LOCAL_WORKER, quality,
                          prio + 1, dur, ahora),
                    name=f"prueba-mov-{parent_id}", daemon=True).start()
        except Exception:
            conn.rollback()
            _rm_file(clip)
            raise
        finally:
            conn.close()
    if created and (worker or LOCAL_WORKER) == LOCAL_WORKER:
        start_worker()
    return created, skipped


_TEST_FIELDS = ("id, path, rel, name, preset, preset_full, status, progress, fps, eta,"
                " message, out_path, out_size, est_size, est_seconds, created, started,"
                " finished, verify, verify_ok, ssim, ssim_frags, ssim_requested, worker, test_at, duration,"
                " cancel_requested, parent_test")


TESTS_MAX = 1000                 # tope de tarjetas que se piden de una vez


def list_tests(limit=50, ids=None):
    """Pruebas de conversión para la pestaña Prueba, en el orden de
    test_briefs(). Con `ids`, solo esas (las de un filtro o una búsqueda)."""
    limit = max(1, min(int(limit), TESTS_MAX))
    if ids is None:
        ids = [b["id"] for b in test_briefs()]
    ids = [int(i) for i in ids][:limit]
    puesto = {tid: n for n, tid in enumerate(ids)}
    preparando = [dict(p, status="preparing", progress=0, duration=60.0)
                  for p in _prep_list() if p["id"] in puesto]
    repitiendo = _repeating()
    conn = db.connect()
    out = []
    try:
        rows = conn.execute(
            f"SELECT {_TEST_FIELDS} FROM jobs WHERE kind = 'test'"
            " AND COALESCE(tune_id, 0) = 0 AND COALESCE(parent_test, 0) = 0"
            f" AND id IN ({','.join('?' * len(ids))})", ids).fetchall()
        for r in sorted(rows, key=lambda r: puesto[r["id"]]):
            d = dict(r)
            d["video"] = bool(output_file(d))
            # El fichero manda: si se pisó por dos pruebas con la misma ruta,
            # el tamaño guardado (48 B, por ejemplo) era el de otro fichero.
            try:
                if d["status"] == "done" and d.get("out_path") and os.path.exists(d["out_path"]):
                    real = os.path.getsize(d["out_path"])
                    if real != d.get("out_size"):
                        d["out_size"] = real
                        d["est_size"] = None
                        d["est_seconds"] = None
                        conn.execute("UPDATE jobs SET out_size = ?, est_size = NULL,"
                                     " est_seconds = NULL WHERE id = ?", (real, d["id"]))
                        conn.commit()
            except OSError:
                pass
            if d["status"] == "done" and d.get("verify") and d.get("out_size"):
                # Corrige pruebas antiguas que comparaban el ahorro con el trozo
                # sin comprimir en vez de con la parte proporcional del original.
                try:
                    checks = json.loads(d["verify"])
                except (TypeError, ValueError):
                    checks = []
                src_share = _test_source_share(conn, d)
                if src_share and checks:
                    cambiado = False
                    for c in checks:
                        if c.get("key") == "size" or c.get("label") == "Ahorro de espacio":
                            saved = (1 - float(d["out_size"]) / src_share) * 100
                            cuanto = (f"{saved:.0f}% menos" if saved >= 0
                                      else f"{-saved:.0f}% más")
                            c["detail"] = (f"{_fmt_bytes(src_share)} → "
                                           f"{_fmt_bytes(d['out_size'])} ({cuanto})")
                            c["ok"] = d["out_size"] <= src_share * 1.05
                            cambiado = True
                    if cambiado:
                        d["verify"] = json.dumps(checks, ensure_ascii=False)
                        conn.execute("UPDATE jobs SET verify = ? WHERE id = ?",
                                     (d["verify"], d["id"]))
                        conn.commit()
            if (d["status"] == "done" and d.get("est_size") is None
                    and d.get("out_size") and d.get("duration")):
                es, et = _test_estimates(conn, d, d["out_size"], d.get("finished"))
                if es or et:
                    conn.execute("UPDATE jobs SET est_size = ?, est_seconds = ? WHERE id = ?",
                                 (es, et, d["id"]))
                    conn.commit()
                    d["est_size"], d["est_seconds"] = es, et
            hijo = conn.execute(
                f"SELECT {_TEST_FIELDS} FROM jobs WHERE kind = 'test' AND parent_test = ?"
                " ORDER BY id DESC LIMIT 1", (d["id"],)).fetchone()
            if hijo:
                m = dict(hijo)
                m["video"] = bool(output_file(m))
                d["motion"] = m
            if d["id"] in repitiendo:
                d.update(status="preparing", cutting=True)
            out.append(d)
    finally:
        conn.close()
    return sorted(out + preparando, key=lambda d: puesto[d["id"]])


# filtros de la pestaña Prueba: cada prueba está en uno y solo en uno
TEST_GROUPS = ("running", "queued", "ok", "review", "error", "canceled")


def _test_group(status, verify_ok, active, encoding):
    """Filtro que le toca a una prueba. Mientras le quede algo por convertir
    (también la escena muy movida) cuenta como en marcha o en cola."""
    if active:                   # incluye las que se están preparando para repetirse
        return "running" if encoding else "queued"
    if status == "done":
        return "ok" if verify_ok == 1 else "review"
    return "canceled" if status == "canceled" else "error"


def name_clause(q, cols):
    """(condición, parámetros) SQL para buscar `q` dentro de esas columnas."""
    q = (q or "").strip()
    if not q:
        return "1", []
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return ("(" + " OR ".join(f"COALESCE({c}, '') LIKE ? ESCAPE '\\'" for c in cols) + ")",
            [like] * len(cols))


def test_briefs(q=""):
    """Todas las pruebas de la pestaña Prueba (o las que se llaman como `q`),
    resumidas y sin el límite de la lista: {id, status, worker, active,
    encoding, group}. `active` cuenta también la de la escena muy movida;
    `encoding`, que alguna de las dos está convirtiendo ya; `group`, su filtro
    (TEST_GROUPS). Primero lo que convierte, luego lo que espera en el orden
    en que va a salir (como la Cola), lo que se está preparando y después el
    resto, lo más nuevo arriba. `prep` es el id que tenía mientras se preparaba:
    lo marcado en la web sigue marcado al convertirse en trabajo."""
    cond, params = name_clause(q, ["t.name"])
    repitiendo = _repeating()
    # antes que la base: si una pasa a trabajo entremedias sale dos veces, no ninguna
    preparando = [p for p in _prep_list() if (q or "").strip().lower() in p["name"].lower()]
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT t.id, t.status, t.verify_ok, COALESCE(t.worker, ?) AS worker,"
            " MAX(CASE WHEN h.status IN ('queued','running') THEN 1 ELSE 0 END) AS hija,"
            " MAX(CASE WHEN h.status = 'running' THEN 1 ELSE 0 END) AS hija_run"
            " FROM jobs t LEFT JOIN jobs h ON h.parent_test = t.id AND h.kind = 'test'"
            " WHERE t.kind = 'test' AND COALESCE(t.tune_id, 0) = 0"
            f" AND COALESCE(t.parent_test, 0) = 0 AND {cond}"
            " GROUP BY t.id ORDER BY CASE t.status WHEN 'running' THEN 0"
            " WHEN 'queued' THEN 1 ELSE 2 END,"
            " CASE WHEN t.status = 'queued' THEN COALESCE(t.priority, t.id) ELSE 0 END,"
            " t.id DESC", [LOCAL_WORKER, *params]).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        prepara = r["id"] in repitiendo
        activa = prepara or r["status"] in ("queued", "running") or bool(r["hija"])
        convirtiendo = r["status"] == "running" or bool(r["hija_run"])
        out.append({"id": r["id"], "status": "preparing" if prepara else r["status"],
                    "worker": r["worker"], "active": activa, "encoding": convirtiendo,
                    "group": _test_group(r["status"], r["verify_ok"], activa, convirtiendo)})
    with _lock:
        antes = {job: pid for pid, job in _prep_jobs.items()}
    for b in out:
        if b["id"] in antes:
            b["prep"] = antes[b["id"]]
    ya = {b.get("prep") for b in out}
    n = sum(1 for r in rows if r["status"] in ("running", "queued"))
    out[n:n] = [{"id": p["id"], "status": "preparing", "worker": p["worker"], "active": True,
                 "encoding": False, "group": "queued", "launch": p["launch"]}
                for p in preparando if p["id"] not in ya]
    return out


def tests_counts(briefs=None):
    """Cuántas pruebas de la pestaña Prueba se pueden borrar y cuántas están en
    marcha (contando las de la escena muy movida), sin depender del límite de
    la lista. Mismo criterio que delete_all_tests."""
    briefs = test_briefs() if briefs is None else briefs
    en_marcha = sum(1 for b in briefs if b["active"])
    return {"clearable": len(briefs) - en_marcha, "running": en_marcha}


# --------------------------------------------------- repetir pruebas
# Repetir una prueba es cortar otra vez sus fragmentos, y con un vídeo grande
# son segundos o minutos: se hace en un hilo, de una en una. La vieja se queda
# (y se ve «preparando») hasta que la nueva está en cola, así que si algo falla
# o la app se reinicia no se pierde. Solo vive en memoria, a propósito.
_repeat = {"ids": [], "running": False}
_repeat_lock = threading.Lock()


def _repeating():
    """Ids de las pruebas que esperan a que se corten otra vez sus fragmentos."""
    with _repeat_lock:
        return set(_repeat["ids"])


def _repeat_drop(job_id):
    """Quita una prueba de las que se van a repetir. True si estaba."""
    with _repeat_lock:
        if job_id not in _repeat["ids"]:
            return False
        _repeat["ids"].remove(job_id)
        return True


def repeat_tests(ids):
    """Vuelve a lanzar esas pruebas (con error, canceladas o a revisar) con el
    mismo vídeo, perfil y máquina. Vuelve en seguida; se preparan en segundo
    plano. Devuelve (aceptadas, [{id, error}])."""
    info = {b["id"]: b for b in test_briefs()}
    aceptadas, errores = [], []
    for tid in ids:
        b = info.get(tid)
        if not b:
            err = _T("no existe esa prueba", "no such test")
        elif b["group"] not in ("error", "canceled", "review"):
            err = _T("solo se repite lo fallido, cancelado o a revisar",
                     "only failed, canceled or to-check tests can be repeated")
        else:
            err = encoder_problem(b["worker"], (get_job(tid) or {}).get("preset_full") or "")
        if err:
            errores.append({"id": tid, "error": err})
            continue
        with _repeat_lock:
            if tid not in _repeat["ids"]:
                _repeat["ids"].append(tid)
        aceptadas.append(tid)
    with _repeat_lock:
        arrancar = bool(_repeat["ids"]) and not _repeat["running"]
        if arrancar:
            _repeat["running"] = True
    if arrancar:
        threading.Thread(target=_repeat_loop, daemon=True, name="prueba-repetir").start()
    return aceptadas, errores


def _repeat_loop():
    while True:
        with _repeat_lock:
            if not _repeat["ids"]:
                _repeat["running"] = False
                return
            tid = _repeat["ids"][0]
        try:
            _repeat_one(tid)
        except Exception as e:  # noqa: BLE001
            print(f"[prueba] no se pudo repetir #{tid}: {type(e).__name__}: {e}", flush=True)
            _repeat_failed(tid, f"{type(e).__name__}: {e}")
        finally:
            _repeat_drop(tid)


def _repeat_failed(tid, motivo):
    conn = db.connect()
    try:
        _update(conn, tid, message=f"no se pudo repetir: {motivo}"[:250])
    finally:
        conn.close()


def _repeat_one(tid):
    job = get_job(tid)
    if not job:
        return
    creadas, saltadas = start_test([job["path"]], job.get("preset_full") or "",
                                   job.get("worker") or LOCAL_WORKER,
                                   quality=job.get("tune_q"))
    if not _repeat_drop(tid):
        # la cancelaron mientras se cortaba: la nueva sobra y la vieja se queda
        for nueva in creadas:
            cancel(nueva)
            delete_test(nueva)
        return
    if creadas:
        _ok, _rutas, err = delete_test(tid)
        if err:
            _repeat_failed(tid, f"la nueva está en marcha, pero esta no se pudo borrar: {err}")
        return
    s = saltadas[0] if saltadas else {}
    _repeat_failed(tid, {
        "outside": "el original está fuera de la biblioteca",
        "missing": "el original ya no está",
        "queued": "ya hay otra igual en marcha",
        "probe": "no se pudo leer la duración del vídeo",
    }.get(s.get("reason")) or s.get("detail") or "no se pudieron cortar los fragmentos")


def move_tests(ids, edge):
    """Lleva esas pruebas en cola al principio o al final de las pruebas que
    esperan, en el orden en que estaban. Solo se reparten entre ellas los
    puestos que ya ocupan: no adelantan ni retrasan a las conversiones.
    Devuelve (movidas, [{id, error}])."""
    ids = set(ids)
    conn = db.connect()
    try:
        filas = [dict(r) for r in conn.execute(
            "SELECT id, COALESCE(parent_test, 0) AS padre, COALESCE(priority, id) AS p FROM jobs"
            " WHERE status = 'queued' AND kind = 'test' AND COALESCE(tune_id, 0) = 0"
            " ORDER BY COALESCE(priority, id), id")]
        movidas = [f["id"] for f in filas if f["id"] in ids and not f["padre"]]
        # la escena muy movida va con su prueba
        tocan = [f for f in filas if (f["padre"] or f["id"]) in movidas]
        resto = [f for f in filas if (f["padre"] or f["id"]) not in movidas]
        anterior = None
        for f, puesto in zip(tocan + resto if edge == "top" else resto + tocan,
                             [f["p"] for f in filas]):
            if anterior is not None and puesto <= anterior:
                puesto = anterior + 0.001        # dos con el mismo puesto: que no empaten
            conn.execute("UPDATE jobs SET priority = ? WHERE id = ? AND status = 'queued'",
                         (puesto, f["id"]))
            anterior = puesto
        conn.commit()
    finally:
        conn.close()
    return movidas, [{"id": i, "error": _T("solo se mueve lo que está en cola",
                                          "only queued tests can be moved")}
                     for i in sorted(ids - set(movidas))]


def _set_test_worker(test_id, worker):
    """Cambia la máquina de una prueba en cola, con su escena muy movida."""
    ok, err = set_job_worker(test_id, worker)
    if ok:
        conn = db.connect()
        try:
            conn.execute("UPDATE jobs SET worker = ?, message = NULL WHERE kind = 'test'"
                         " AND parent_test = ? AND status = 'queued'", (worker, test_id))
            conn.commit()
        finally:
            conn.close()
    return ok, err


TEST_BULK_ACTIONS = ("cancel", "delete", "full", "retry", "worker", "top", "bottom")


def bulk_tests(action, ids, worker=None):
    """_bulk_tests, con los ids de las que se estaban preparando al pedirlo
    cambiados por los del trabajo en que se hayan convertido desde entonces."""
    with _lock:
        pedidas = {_prep_jobs.get(int(i), int(i)): int(i) for i in ids}
    hechas, errores = _bulk_tests(action, list(pedidas), worker)
    return ([pedidas.get(i, i) for i in hechas],
            [dict(e, id=pedidas.get(e["id"], e["id"])) for e in errores])


def _bulk_tests(action, ids, worker=None):
    """El botón de cada tarjeta de Prueba, para muchas a la vez: cancelar,
    borrar, convertir completamente, repetir, cambiar de máquina o de puesto.
    Las que no admiten la acción se saltan con su motivo. Devuelve
    (hechas, [{id, error}])."""
    if action not in TEST_BULK_ACTIONS:
        raise ValueError(_T("acción desconocida", "unknown action"))
    if action == "retry":
        return repeat_tests(sorted({int(i) for i in ids}))
    if action in ("top", "bottom"):
        return move_tests([int(i) for i in ids], action)
    info = {b["id"]: b for b in test_briefs()}
    pedidas = sorted({int(i) for i in ids})      # en el orden en que se lanzaron
    if action == "cancel":
        # las que esperan, antes que las que convierten: al soltar la máquina
        # no debe arrancar otra que también se iba a cancelar
        pedidas.sort(key=lambda i: bool(info.get(i, {}).get("encoding")))
    hechas, errores = [], []
    for tid in pedidas:
        b = info.get(tid)
        try:
            if tid < 0 and action == "cancel":
                ok, err = cancel(tid), _T("no existe esa prueba", "no such test")
            elif not b:
                ok, err = False, _T("no existe esa prueba", "no such test")
            elif action == "cancel":
                # con la principal ya terminada, cancel() solo para la de la
                # escena muy movida y devuelve False: también cuenta
                solo_hija = b["active"] and b["status"] not in ("queued", "running")
                ok = b["active"] and (cancel(tid) or solo_hija)
                err = _T("la prueba no está en marcha", "the test is not running")
            elif action == "delete":
                ok, _rutas, err = delete_test(tid)
            elif action == "worker":
                ok, err = _set_test_worker(tid, worker or "")
            elif b["active"] or b["status"] != "done":
                ok, err = False, _T("la prueba no ha terminado bien",
                                    "the test has not finished successfully")
            else:
                aviso = full_test(tid).get("warning")
                ok = not aviso
                err = aviso and _T(f"encolada, pero la prueba no se pudo borrar: {aviso}",
                                   f"queued, but the test could not be deleted: {aviso}")
        except ValueError as e:
            ok, err = False, str(e)
        except Exception as e:  # noqa: BLE001
            ok, err = False, f"{type(e).__name__}: {e}"[:200]
        if ok:
            hechas.append(tid)
        else:
            errores.append({"id": tid, "error": err or _T("no se pudo", "could not")})
    return hechas, errores


def delete_all_tests():
    """Borra todas las pruebas que no estén en marcha (las del afinado no son
    de la pestaña Prueba y no se tocan). Devuelve {deleted, running, errors}."""
    conn = db.connect()
    try:
        filas = [dict(r) for r in conn.execute(
            "SELECT id, name, status FROM jobs WHERE kind = 'test'"
            " AND COALESCE(tune_id, 0) = 0 AND COALESCE(parent_test, 0) = 0").fetchall()]
    finally:
        conn.close()
    borradas, en_marcha, errores = 0, 0, []
    for f in filas:
        if f["status"] in ("queued", "running"):
            en_marcha += 1
            continue
        ok, _rutas, err = delete_test(f["id"])
        if ok:
            borradas += 1
        elif err:
            # una hija en marcha cuenta como prueba en marcha, no como error
            if "en marcha" in err or "still running" in err:
                en_marcha += 1
            else:
                errores.append({"id": f["id"], "name": f["name"], "error": err})
    return {"deleted": borradas, "running": en_marcha, "errors": errores}


def delete_test(job_id):
    """Borra una prueba terminada: su vídeo, el trozo y la fila.

    Devuelve (ok, rutas_borradas, error).
    """
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ? AND kind = 'test'",
                           (job_id,)).fetchone()
        if not row or row["tune_id"]:
            return False, [], _T("no existe esa prueba", "no such test")
        job = dict(row)
        if job["status"] in ("queued", "running") or job_id in _repeating():
            return False, [], _T("la prueba está en marcha", "the test is still running")
        hijos = [dict(x) for x in conn.execute(
            "SELECT * FROM jobs WHERE kind = 'test' AND parent_test = ?", (job_id,)).fetchall()]
        if any(h["status"] in ("queued", "running") for h in hijos):
            return False, [], _T("la prueba está en marcha", "the test is still running")
        borrados = []
        f, ferr = _remove_output(job)
        if ferr:
            return False, [], ferr
        if f:
            borrados.append(f)
        clip = job.get("test_src")
        if clip and os.path.exists(clip):
            try:
                os.remove(clip)
                borrados.append(clip)
            except OSError as e:
                return False, borrados, f"{os.path.basename(clip)}: {e.strerror or e}"
        for h in hijos:
            fh, ferr = _remove_output(h)
            if ferr:
                return False, borrados, ferr
            if fh:
                borrados.append(fh)
            ch = h.get("test_src")
            if ch and os.path.exists(ch):
                try:
                    os.remove(ch)
                    borrados.append(ch)
                except OSError as e:
                    return False, borrados, f"{os.path.basename(ch)}: {e.strerror or e}"
            conn.execute("DELETE FROM jobs WHERE id = ?", (h["id"],))
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        conn.commit()
        try:
            os.rmdir(_pruebas_root())          # si ya no queda ninguna prueba
        except OSError:
            pass
        return True, borrados, None
    finally:
        conn.close()


def full_test(job_id):
    """Encola la conversión completa del original y borra la prueba.

    Devuelve {"ok": True, "job_id": new_id, "test_deleted": bool, "warning": ...};
    si no se puede encolar (ya convertido, perfil desconocido, en marcha) lanza
    ValueError y la prueba se queda como estaba.
    """
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ? AND kind = 'test'",
                           (job_id,)).fetchone()
    finally:
        conn.close()
    if not row or row["tune_id"]:
        raise ValueError(_T("no existe esa prueba", "no such test"))
    job = dict(row)
    if job["status"] in ("queued", "running"):
        raise ValueError(_T("la prueba está en marcha: espera a que termine",
                            "the test is still running: wait for it to finish"))
    try:
        ids, skipped = enqueue([job["path"]], job.get("preset_full") or "",
                               job.get("worker") or LOCAL_WORKER)
    except ValueError as e:
        raise ValueError(str(e)) from e
    if not ids:
        motivo = (skipped[0].get("reason") if skipped else "") or ""
        if motivo == "done":
            txt = _T("ya está convertido con este perfil y sin sustituir",
                     "it is already converted with this profile and not replaced")
        elif motivo == "queued":
            txt = _T("ya está en cola o convirtiendo", "it is already queued or converting")
        elif motivo == "outside":
            txt = _T("el original está fuera de la biblioteca",
                     "the original is outside the library")
        else:
            txt = _T("no se pudo encolar la conversión", "could not queue the conversion")
        raise ValueError(txt)
    ok, _borrados, err = delete_test(job_id)
    return {"ok": True, "job_id": ids[0], "test_deleted": bool(ok),
            "warning": err if not ok else None}


# ---------------------------------------------------------------- afinar perfil
TUNE_OFFSETS = (0.10, 0.50, 0.80)   # tres fragmentos del vídeo
TUNE_CLIP_SECONDS = 10
TUNE_MAX_ITER = 12


def _tune_num(v, name_es, name_en):
    try:
        x = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        raise ValueError(_T(f"{name_es} tiene que ser un número", f"{name_en} must be a number"))
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(_T(f"{name_es} no es un número válido", f"{name_en} is not a valid number"))
    return x


def _tune_get(conn, tune_id):
    row = conn.execute("SELECT * FROM tunes WHERE id = ?", (tune_id,)).fetchone()
    return dict(row) if row else None


def _tune_fields(tune, with_parts=False):
    """Fila de `tunes` lista para la API (historial y piezas actuales)."""
    out = dict(tune)
    out.pop("clips", None)
    try:
        out["history"] = json.loads(tune.get("history") or "[]")
    except (TypeError, ValueError):
        out["history"] = []
    if with_parts:
        conn = db.connect()
        try:
            parts = conn.execute(
                "SELECT tune_part, status, ssim, message, progress, fps, eta FROM jobs"
                " WHERE tune_id = ? AND tune_iter = ? ORDER BY tune_part",
                (tune["id"], tune["iteration"])).fetchall()
        finally:
            conn.close()
        out["parts"] = [dict(r) for r in parts]
        if tune.get("verify_job"):
            conn = db.connect()
            try:
                ver = conn.execute(
                    "SELECT id, status, ssim, message, progress, fps, eta, tune_q"
                    " FROM jobs WHERE id = ?", (tune["verify_job"],)).fetchone()
            finally:
                conn.close()
            if ver:
                out["verify"] = dict(ver)
    return out


def _tune_enqueue(conn, tune, quality, iteration):
    """Encola los tres fragmentos de una iteración con el RF indicado."""
    try:
        clips = json.loads(tune.get("clips") or "[]")
    except (TypeError, ValueError):
        clips = []
    prio = conn.execute(
        "SELECT MIN(COALESCE(priority, id)) FROM jobs WHERE status = 'queued'"
        " AND COALESCE(kind, '') != 'bench'").fetchone()[0]
    prio = (prio if prio is not None else 0) - 20
    ahora = time.time()
    rel = tune["path"][len(LIBRARY_ROOT) + 1:] if tune["path"].startswith(LIBRARY_ROOT + os.sep) else tune["name"]
    ids = []
    for i, clip in enumerate(clips):
        dur = clip.get("duration") or 0
        size = 0
        try:
            size = os.path.getsize(clip.get("src") or "")
        except OSError:
            pass
        cur = conn.execute(
            "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full,"
            " status, created, worker, priority, kind, test_src, test_at,"
            " tune_id, tune_q, tune_part, tune_iter)"
            " VALUES (?,?,?,?,?,?,?,'queued',?,?,?,'test',?,?,?,?,?,?)",
            (tune["path"], rel, tune["name"], size, dur, tune["preset_name"],
             tune["preset_full"], ahora, tune["worker"] or LOCAL_WORKER, prio,
             clip.get("src"), clip.get("at"), tune["id"], float(quality), i, iteration))
        ids.append(cur.lastrowid)
    return ids


def _tune_fragments(dur):
    """Elige los 3 trozos del afinado SIN solapar los de la prueba.

    La prueba usa 3×20 s centrados en los tercios; el afinado usa 3×10 s en los
    huecos libres (los tres más anchos), así ninguna escena se mide dos veces y
    el afinado no puede «aprobar» un RF mirando las mismas imágenes que validan.
    """
    dur = float(dur)
    largo = float(TUNE_CLIP_SECONDS)
    partes = len(TUNE_OFFSETS)
    test_largo, test_inicios = _test_fragments(dur)
    ocupados = sorted((float(a), float(a) + float(test_largo)) for a in test_inicios)
    huecos = []
    prev = 0.0
    for a, b in ocupados:
        if a - prev >= largo + 2.0:
            huecos.append((prev, a))
        prev = max(prev, b)
    if dur - prev >= largo + 2.0:
        huecos.append((prev, dur))
    huecos.sort(key=lambda g: g[1] - g[0], reverse=True)
    if len(huecos) >= partes:
        huecos = huecos[:partes]
        inicios = [round(a + (b - a - largo) / 2.0, 3) for a, b in huecos]
        return largo, sorted(inicios)
    # Vídeo demasiado corto para seis trozos disjuntos: reparto en tercios.
    if dur <= largo * partes:
        trozo = dur / partes
        return trozo, [i * trozo for i in range(partes)]
    trozo = largo
    return trozo, [max(0.0, min(dur * pct, dur - trozo)) for pct in TUNE_OFFSETS]


def _tune_prepare(tune_id, src, ext, worker):
    """Corta los trozos y encola la primera iteración fuera de la petición HTTP.

    Así el botón de empezar afinado responde enseguida: la sesión ya existe y la
    ventana se puede pintar mientras se preparan los fragmentos.
    """
    hechos = []
    try:
        dur = _probe_duration(src)
        if not dur or dur <= 0:
            conn = db.connect()
            try:
                fila = conn.execute("SELECT duration FROM files WHERE path = ?", (src,)).fetchone()
            finally:
                conn.close()
            dur = fila["duration"] if fila else None
        if not dur or dur <= 0:
            raise ValueError(_T("no se pudo leer la duración del vídeo",
                                "could not read the video duration"))
        trozo, inicios = _tune_fragments(dur)
        clips = []
        for pct, at in zip(TUNE_OFFSETS, inicios):
            clip = _cut_test_clip(src, at, trozo, ext)
            hechos.append(clip)
            dclip = _probe_duration(clip) or trozo
            clips.append({"at": at, "src": clip, "duration": dclip, "pct": pct})
        with _TUNE_LOCK:
            conn = db.connect()
            try:
                tune = _tune_get(conn, tune_id)
                if not tune or tune["status"] != "running":
                    for f in hechos:
                        _rm_file(f)
                    return
                cur = conn.execute(
                    "UPDATE tunes SET clips = ?, message = NULL"
                    " WHERE id = ? AND status = 'running'",
                    (json.dumps(clips, ensure_ascii=False), tune_id))
                if cur.rowcount == 0:
                    for f in hechos:
                        _rm_file(f)
                    return
                tune = _tune_get(conn, tune_id)
                _tune_enqueue(conn, tune, float(tune["quality"]), int(tune["iteration"]))
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        if (worker or LOCAL_WORKER) == LOCAL_WORKER:
            start_worker()
    except Exception as e:  # noqa: BLE001
        for f in hechos:
            _rm_file(f)
        if isinstance(e, ValueError):
            msg = str(e)
        else:
            msg = _T("no se pudieron preparar los trozos del afinado: ",
                     "could not prepare the tuning clips: ") + f"{type(e).__name__}: {e}"
        _tune_fail(tune_id, msg[:400])
    finally:
        with _TUNE_LOCK:
            _TUNE_PREPARING.discard(tune_id)


def start_tune(preset, path, worker=LOCAL_WORKER, target=0.98, margin=0.005,
               background=False, result_preset_name=None):
    """Crea una sesión de afinado y encola la primera iteración (3 trozos de 10 s).

    Con result_preset_name el RF afinado se guarda en una copia en
    «Importados» con ese nombre, sin tocar el perfil original.
    """
    presets = {p["full"]: p for p in load_presets()}
    if preset not in presets:
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    p = presets[preset]
    if p.get("quality_type") not in (None, 2):
        raise ValueError(_T("ese perfil usa bitrate, no RF/ICQ", "that profile uses bitrate, not RF/ICQ"))
    q0 = p.get("quality")
    if q0 is None:
        raise ValueError(_T("ese perfil no tiene RF/ICQ que afinar", "that profile has no RF/ICQ to tune"))
    q0 = float(q0)
    qmin, qmax = p.get("quality_min"), p.get("quality_max")
    destino = (result_preset_name or "").strip()[:80] or None
    if destino:
        if "/" in destino or "\\" in destino or destino in (".", ".."):
            raise ValueError(_T("el nombre del perfil resultante no puede llevar «/»",
                                "the resulting profile name cannot contain «/»"))
        gui_names = {x["name"] for x in load_presets() if not x["imported"]}
        if destino in gui_names:
            raise ValueError(_T("ya hay un perfil de HandBrake con ese nombre",
                                "a HandBrake profile already has that name"))
    target = _tune_num(target, "el SSIM objetivo", "the target SSIM")
    margin = _tune_num(margin, "el margen", "the margin")
    if not 0 < target < 1:
        raise ValueError(_T("el SSIM objetivo tiene que estar entre 0 y 1", "the target SSIM must be between 0 and 1"))
    if not 0 < margin <= 0.05:
        raise ValueError(_T("el margen tiene que ser mayor que 0 y como mucho 0,05",
                            "the margin must be greater than 0 and at most 0.05"))
    problema = encoder_problem(worker or LOCAL_WORKER, preset)
    if problema:
        raise ValueError(problema)
    src = library_path(path)
    if not src or not os.path.isfile(src):
        raise ValueError(_T("no encuentro ese vídeo en la biblioteca", "that video is not in the library"))
    # Evitar sesiones duplicadas por pulsar varias veces: si ya hay un afinado
    # en marcha para el mismo vídeo, perfil y máquina, se devuelve ese.
    conn = db.connect()
    try:
        fila = conn.execute(
            "SELECT id FROM tunes WHERE status IN ('running', 'queued')"
            " AND path = ? AND preset_full = ? AND worker = ?"
            " AND COALESCE(result_preset_name, '') = ? ORDER BY id LIMIT 1",
            (src, preset, worker or LOCAL_WORKER, destino or "")).fetchone()
        if fila:
            return _tune_fields(_tune_get(conn, fila["id"]), with_parts=True)
    finally:
        conn.close()
    ext = os.path.splitext(src)[1].lower()
    if ext not in (".mkv", ".mp4", ".mov", ".m4v", ".avi", ".ts", ".webm"):
        ext = ".mkv"
    if background:
        conn = db.connect()
        try:
            cur = conn.execute(
                "INSERT INTO tunes (preset_full, preset_name, path, name, worker, target, margin,"
                " quality, iteration, status, history, clips, result_preset_name, created, message)"
                " VALUES (?,?,?,?,?,?,?,?,?, 'running', '[]', '[]', ?, ?, ?)",
                (preset, p["name"], src, os.path.basename(src), worker or LOCAL_WORKER,
                 target, margin, q0, 1, destino, time.time(),
                 _T("preparando los fragmentos del afinado…",
                    "preparing the tuning clips…")))
            tune_id = cur.lastrowid
            conn.commit()
            with _TUNE_LOCK:
                _TUNE_PREPARING.add(tune_id)
        finally:
            conn.close()
        threading.Thread(target=_tune_prepare,
                         args=(tune_id, src, ext, worker or LOCAL_WORKER),
                         daemon=True, name="tune-prepare").start()
        conn = db.connect()
        try:
            return _tune_fields(_tune_get(conn, tune_id), with_parts=True)
        finally:
            conn.close()
    dur = _probe_duration(src)
    if not dur or dur <= 0:
        conn = db.connect()
        try:
            fila = conn.execute("SELECT duration FROM files WHERE path = ?", (src,)).fetchone()
        finally:
            conn.close()
        dur = fila["duration"] if fila else None
    if not dur or dur <= 0:
        raise ValueError(_T("no se pudo leer la duración del vídeo",
                            "could not read the video duration"))
    clips, hechos = [], []
    try:
        # El afinado y la prueba usan fragmentos DISTINTOS a propósito: si se
        # miden las mismas escenas, un RF que solo va bien en ellas pasa por
        # bueno. La prueba (3×20 s en los tercios) es la validación independiente.
        trozo, inicios = _tune_fragments(dur)
        for i, (pct, at) in enumerate(zip(TUNE_OFFSETS, inicios)):
            clip = _cut_test_clip(src, at, trozo, ext)
            hechos.append(clip)
            dclip = _probe_duration(clip) or trozo
            clips.append({"at": at, "src": clip, "duration": dclip, "pct": pct})
        conn = db.connect()
        try:
            cur = conn.execute(
                "INSERT INTO tunes (preset_full, preset_name, path, name, worker, target, margin,"
                " quality, iteration, status, history, clips, result_preset_name, created)"
                " VALUES (?,?,?,?,?,?,?,?,?, 'running', '[]', ?, ?, ?)",
                (preset, p["name"], src, os.path.basename(src), worker or LOCAL_WORKER,
                 target, margin, q0, 1, json.dumps(clips, ensure_ascii=False), destino, time.time()))
            tune_id = cur.lastrowid
            tune = _tune_get(conn, tune_id)
            _tune_enqueue(conn, tune, q0, 1)
            conn.commit()
        finally:
            conn.close()
    except Exception:
        for f in hechos:
            _rm_file(f)
        raise
    if (worker or LOCAL_WORKER) == LOCAL_WORKER:
        start_worker()
    conn = db.connect()
    try:
        return _tune_fields(_tune_get(conn, tune_id), with_parts=True)
    finally:
        conn.close()


# Serializa las transiciones de estado de una sesión de afinado: el cierre de
# un trozo (hilo de trabajo) y _tune_reconcile pueden coincidir y encolar dos
# veces la misma iteración.
_TUNE_LOCK = threading.RLock()
# IDs de sesiones cuyo hilo de preparación sigue vivo en este proceso. Tras un
# reinicio están vacíos: una sesión sin trozos ni trabajos ya no se va a preparar.
_TUNE_PREPARING = set()


def _tune_verify_needed(mean, target, margin, q, history):
    """¿Toca la prueba independiente en este RF?

    Además del caso normal (afinado dentro del margen), si el afinado se pasa
    de bueno pero ya hay una prueba independiente que se quedó corta en un RF
    mayor, hay que validar este RF en vez de volver a subir el RF: las pruebas
    independientes suelen dar algo menos de SSIM que el afinado, y exigir que
    el afinado esté en rango antes de validar hacía rebotar el RF en bucle.
    """
    if abs(mean - target) <= margin + 1e-9:
        return True
    for h in history:
        if not h.get("verified"):
            continue
        s = float(h.get("ssim", 0))
        hq = float(h.get("quality", 0))
        if mean > target + margin and s < target - margin and hq > q:
            return True
        if mean < target - margin and s > target + margin and hq < q:
            return True
    return False


def _tune_next(history, target, margin, qmin, qmax):
    """Siguiente RF con saltos progresivos; None si ya no puede afinar más."""
    if not history:
        return None
    last = history[-1]
    q = float(last["quality"])
    s = float(last["ssim"])
    diff = s - target
    # más RF = más compresión = menos SSIM. Si sobra SSIM se sube el RF.
    paso = 2.0 if abs(diff) <= margin * 2 + 1e-9 else 5.0
    cand = q + (paso if diff > 0 else -paso)
    # si ya hay muestras a ambos lados del objetivo, acotar por bisección
    arriba = [float(h["quality"]) for h in history if h["ssim"] > target]
    abajo = [float(h["quality"]) for h in history if h["ssim"] <= target]
    tried = {round(float(h["quality"]), 3) for h in history}
    if arriba and abajo:
        # arriba del objetivo suele ser un RF menor; abajo uno mayor. Se
        # biseca en el intervalo MÁS ESTRECHO: si hay 30→alto, 35→alto y
        # 37→bajo, el siguiente punto es 36, no 33,5 (ya probado y alejado).
        lo, hi = max(arriba), min(abajo)
        if lo > hi:
            lo, hi = min(arriba), max(abajo)
        cand = (lo + hi) / 2.0
        if round(cand, 3) in tried:
            return None
        cand = round(cand, 1)
        if round(cand, 3) in tried:
            return None
    else:
        cand = round(cand, 1)
    if qmin is not None:
        cand = max(float(qmin), cand)
    if qmax is not None:
        cand = min(float(qmax), cand)
    if round(cand, 3) in tried:
        return None
    return cand


def _tune_save_copy(full, quality, destino):
    """Guarda el RF afinado en una copia en «Importados» con otro nombre.

    Nunca pisa el perfil original (ni aunque ya sea importado): si el nombre
    ya existe, se le añade « (1)», « (2)»… para no sobrescribir nada.
    """
    nodo = _preset_node(full)
    if nodo is None:
        return None, _T("no existe ese perfil", "no such profile")
    if nodo.get("VideoQualityType") not in (None, 2):
        return None, _T("ese perfil usa bitrate, no CRF", "that profile uses bitrate, not CRF")
    try:
        q = float(str(quality).replace(",", "."))
    except (TypeError, ValueError):
        return None, _T("la calidad (CRF) tiene que ser un número",
                        "quality (CRF) must be a number")
    lo, hi = quality_range(nodo.get("VideoEncoder"))
    if not lo <= q <= hi:
        return None, _T(f"la calidad de {nodo.get('VideoEncoder') or 'este perfil'} va de {lo:g} a {hi:g}",
                        f"quality for {nodo.get('VideoEncoder') or 'this profile'} goes from {lo:g} to {hi:g}")
    nodo["VideoQualityType"] = 2
    nodo["VideoQualitySlider"] = round(q, 2)
    importados = {p.get("PresetName"): p for p in imported_nodes()}
    gui_names = {p["name"] for p in load_presets() if not p["imported"]}
    nombre = destino
    if nombre in gui_names:
        nombre = f"{nombre} (importado)"
    base, n = nombre, 1
    while nombre in importados:
        nombre = f"{base} ({n})"
        n += 1
    nodo["PresetName"] = nombre
    importados[nombre] = nodo
    _guardar_importados(importados)
    full_nuevo = f"Importados/{nombre}"
    return {"full": full_nuevo, "name": nombre,
            "quality": nodo.get("VideoQualitySlider"),
            "speed": nodo.get("VideoPreset"),
            "samples": count_preset_stats(full_nuevo)}, None


# Asíntota: si al bajar el RF el SSIM sube menos de esto por cada punto de RF,
# o al ritmo medido no se llegaría al objetivo antes del RF mínimo, se para.
TUNE_MIN_GAIN_PER_POINT = 0.0002


def _tune_size_ratio(conn, tune, rows):
    """Tamaño de los trozos codificados / parte proporcional del original.

    Mayor que 1 = con ese RF el vídeo ocuparía más que el original. None si
    falta algún dato (duración del original, tamaño de alguna salida…).
    """
    try:
        full_size = os.path.getsize(tune["path"])
        fila = conn.execute("SELECT duration FROM files WHERE path = ?",
                            (tune["path"],)).fetchone()
        full_dur = float(fila["duration"]) if fila and fila["duration"] else 0.0
        if full_dur <= 0:
            full_dur = float(_probe_duration(tune["path"]) or 0)
        if not full_size or full_dur <= 0:
            return None
        salida = parte = 0.0
        for r in rows:
            if not r.get("out_size") or not r.get("duration"):
                return None
            salida += float(r["out_size"])
            parte += full_size * float(r["duration"]) / full_dur
        return round(salida / parte, 4) if parte > 0 else None
    except Exception:  # noqa: BLE001
        return None


def _tune_pct(ratio):
    """Tamaño frente al original en %, redondeado igual que la web (mitad hacia
    arriba): 101 o más = engorda; 100 = cabe con el redondeo que se enseña."""
    return int(float(ratio) * 100 + 0.5)


def _tune_give_up(history, target, margin, qmin):
    """Motivo para dejar de afinar aunque no se haya llegado al objetivo, o None.

    Solo aplica cuando falta calidad (hay que bajar el RF): o el fichero ya
    ocupa más que el original, o el SSIM se ha estancado y bajar más el RF solo
    engordaría el fichero.
    """
    if not history:
        return None
    last = history[-1]
    s, q = float(last["ssim"]), float(last["quality"])
    if s >= target - margin:
        return None
    ratio = last.get("size_ratio")
    if ratio is not None and _tune_pct(ratio) > 100:
        return _T(f"con RF {q:g} ya ocupa más que el original ({_tune_pct(ratio)} %) "
                  f"y el SSIM ({ssim_pct(s)}) sigue por debajo del objetivo",
                  f"at RF {q:g} it is already larger than the original ({_tune_pct(ratio)} %) "
                  f"and the SSIM ({ssim_pct(s)}) is still below the target")
    # Estancamiento: comparar con la medición anterior de RF mayor.
    previas = [h for h in history[:-1] if float(h["quality"]) > q]
    if not previas:
        return None
    prev = min(previas, key=lambda h: float(h["quality"]) - q)
    dq = float(prev["quality"]) - q
    gain = (s - float(prev["ssim"])) / dq
    suelo = float(qmin) if qmin is not None else 0.0
    falta = (target - margin) - s
    if gain < TUNE_MIN_GAIN_PER_POINT or q - falta / gain < suelo:
        return _T(f"el SSIM se ha estancado ({ssim_pct(prev['ssim'])} con RF {float(prev['quality']):g}, "
                  f"{ssim_pct(s)} con RF {q:g}): bajar más el RF solo engordaría el fichero "
                  f"sin llegar a {ssim_pct(target, None)}",
                  f"the SSIM has plateaued ({ssim_pct(prev['ssim'])} at RF {float(prev['quality']):g}, "
                  f"{ssim_pct(s)} at RF {q:g}): lowering the RF further would only grow the file "
                  f"without reaching {ssim_pct(target, None)}")
    return None


def _tune_best_not_bigger(history):
    """La medición de más SSIM que no ocupe más que el original (o None)."""
    validas = [h for h in history
               if h.get("size_ratio") is None or _tune_pct(h["size_ratio"]) <= 100]
    return max(validas, key=lambda h: float(h["ssim"])) if validas else None


def _tune_finish(tune_id, quality, ssim, history, status, message, launch_test=True):
    """Guarda el RF en el perfil y cierra la sesión (limpia los trozos)."""
    with _TUNE_LOCK:
        conn = db.connect()
        try:
            tune = _tune_get(conn, tune_id)
        finally:
            conn.close()
        if not tune or tune["status"] != "running":
            return
        res_full = res_name = None
        err = None
        actual = None
        destino = (tune.get("result_preset_name") or "").strip() or None
        _tune_orig_full = tune["preset_full"]
        _tune_orig_name = tune["preset_name"]
        try:
            for p in load_presets():
                if p["full"] == tune["preset_full"]:
                    actual = p.get("quality")
                    break
        except Exception:  # noqa: BLE001
            pass
        if destino:
            # guarda en una copia con el nombre pedido, sin tocar el original
            if quality is not None:
                try:
                    res, err = _tune_save_copy(tune["preset_full"], quality, destino)
                    if res:
                        res_full, res_name = res.get("full"), res.get("name")
                except Exception as e:  # noqa: BLE001
                    err = f"{type(e).__name__}: {e}"[:160]
        elif quality is not None and actual is not None and abs(float(actual) - float(quality)) < 1e-6:
            # ya tenía ese RF: no hace falta tocar el perfil
            res_full, res_name = tune["preset_full"], tune["preset_name"]
        elif quality is not None:
            try:
                res, err = edit_preset(tune["preset_full"], quality=quality)
                if res:
                    res_full, res_name = res.get("full"), res.get("name")
            except Exception as e:  # noqa: BLE001
                err = f"{type(e).__name__}: {e}"[:160]
        if err:
            if not res_full:
                status = "failed"
            if not message:
                message = _T("no se pudo guardar el RF en el perfil: ",
                             "could not save the RF into the profile: ") + str(err)
        conn = db.connect()
        try:
            # Solo cierra si sigue en marcha: una cancelación concurrente gana.
            cur = conn.execute(
                "UPDATE tunes SET status = ?, quality = ?, ssim = ?, result_full = ?, result_name = ?,"
                " result_quality = ?, message = ?, history = ?, finished = ?"
                " WHERE id = ? AND status = 'running'",
                (status, quality, ssim, res_full, res_name, quality, (message or "")[:400],
                 json.dumps(history, ensure_ascii=False), time.time(), tune_id))
            conn.commit()
            aplicado = cur.rowcount > 0
        finally:
            conn.close()
        if not aplicado:
            return
    _tune_cleanup(tune_id)
    # La prueba final se lanza en segundo plano: el cierre del trabajo no debe
    # esperar al montaje de 60 s en lossless.
    if res_full and launch_test:
        def lanzar():
            try:
                creados, _skipped = start_test([tune["path"]], res_full,
                                               worker=tune.get("worker") or LOCAL_WORKER)
                if not creados:
                    print(f"[tune {tune_id}] no se lanzó la prueba final (duplicada o no válida)", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"[tune {tune_id}] no se pudo lanzar la prueba final: {type(e).__name__}: {e}",
                      flush=True)
        threading.Thread(target=lanzar, daemon=True, name=f"tune-test-{tune_id}").start()


def _tune_start_verify(tune_id):
    """Lanza la prueba independiente (3×20 s en otros puntos) para validar el RF."""
    with _TUNE_LOCK:
        conn = db.connect()
        try:
            tune = _tune_get(conn, tune_id)
        finally:
            conn.close()
        if not tune or tune["status"] != "running" or tune.get("verify_job"):
            return
        try:
            creados, skipped = start_test(
                [tune["path"]], tune["preset_full"],
                worker=tune.get("worker") or LOCAL_WORKER,
                verify_tune=tune_id, quality=float(tune["quality"]))
        except Exception as e:  # noqa: BLE001
            _tune_fail(tune_id, _T("no se pudo lanzar la prueba independiente: ",
                                   "could not launch the independent test: ")
                       + f"{type(e).__name__}: {e}")
            return
        if not creados:
            _tune_fail(tune_id, _T("no se pudo lanzar la prueba independiente: ",
                                   "could not launch the independent test: ")
                       + str(skipped)[:160])
            return
        jid = creados[0]
        conn = db.connect()
        try:
            cur = conn.execute(
                "UPDATE tunes SET verify_job = ?, message = ?"
                " WHERE id = ? AND status = 'running' AND COALESCE(verify_job, 0) = 0",
                (jid, _T("comprobando el RF con la prueba independiente…",
                         "checking the RF with the independent test…"), tune_id))
            conn.commit()
            guardado = cur.rowcount > 0
        finally:
            conn.close()
        if not guardado:
            try:
                cancel(jid)
            except Exception:  # noqa: BLE001
                pass


def _tune_verify_finish(job_id):
    """La prueba independiente ha terminado: guarda el RF o sigue afinando."""
    with _TUNE_LOCK:
        conn = db.connect()
        try:
            job = conn.execute(
                "SELECT verify_tune, status, ssim, tune_q FROM jobs WHERE id = ?",
                (job_id,)).fetchone()
            if not job or not job["verify_tune"]:
                return
            tid = job["verify_tune"]
            tune = _tune_get(conn, tid)
            if not tune or tune["status"] != "running":
                return
            if int(tune.get("verify_job") or 0) != int(job_id):
                return
            if job["status"] in ("queued", "running"):
                return
            if job["status"] != "done" or job["ssim"] is None:
                conn.execute("UPDATE tunes SET verify_job = NULL WHERE id = ?", (tid,))
                conn.commit()
                conn.close()
                _tune_fail(tid, _T("no se pudo medir el SSIM de la prueba independiente",
                                   "could not measure the SSIM of the independent test"))
                return
            q = float(job["tune_q"] if job["tune_q"] is not None else tune["quality"])
            s = round(float(job["ssim"]), 5)
            try:
                history = json.loads(tune.get("history") or "[]")
            except (TypeError, ValueError):
                history = []
            # Sustituye la medición del afinado por la de la prueba independiente
            # para el mismo RF: así la bisección no ve dos valores del mismo punto.
            entrada = None
            for h in reversed(history):
                if abs(float(h.get("quality", -999)) - q) < 1e-6 and not h.get("verified"):
                    entrada = h
                    break
            if entrada is not None:
                entrada["tune_ssim"] = entrada.get("ssim")
                entrada["ssim"] = s
                entrada["verified"] = True
            else:
                history.append({"quality": q, "iteration": tune["iteration"],
                                "ssim": s, "parts": [], "verified": True})
            objetivo, margen = float(tune["target"]), float(tune["margin"])
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        prec = None
        try:
            for p in load_presets():
                if p["full"] == tune["preset_full"]:
                    prec = p
                    break
        except Exception:  # noqa: BLE001
            pass
        qmin = prec.get("quality_min") if prec else None
        qmax = prec.get("quality_max") if prec else None
        if abs(s - objetivo) <= margen + 1e-9:
            tune_ssim = (entrada or {}).get("tune_ssim")
            if tune_ssim is None:
                msg = _T(f"prueba independiente {ssim_pct(s)} dentro del objetivo "
                         f"({ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)})",
                         f"independent test {ssim_pct(s)} within the target "
                         f"({ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)})")
            else:
                msg = _T(f"afinado {ssim_pct(tune_ssim)} (3×10 s); prueba independiente "
                         f"{ssim_pct(s)} (3×20 s) dentro de {ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)}",
                         f"tuned {ssim_pct(tune_ssim)} (3×10 s); independent test "
                         f"{ssim_pct(s)} (3×20 s) within {ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)}")
            conn = db.connect()
            try:
                conn.execute("UPDATE tunes SET verify_job = NULL, history = ? WHERE id = ?",
                             (json.dumps(history, ensure_ascii=False), tid))
                conn.commit()
            finally:
                conn.close()
            # La prueba independiente que da en el objetivo es la que ve el
            # usuario: añádele también la escena de 10 s de más movimiento para
            # que pueda ver cómo queda sin lanzar otra prueba.
            try:
                conn = db.connect()
                try:
                    pj = conn.execute(
                        "SELECT path, rel, name, preset, preset_full, worker, priority"
                        " FROM jobs WHERE id = ?", (job_id,)).fetchone()
                    ff = conn.execute(
                        "SELECT duration FROM files WHERE path = ?",
                        (tune["path"],)).fetchone() if pj else None
                finally:
                    conn.close()
                if pj:
                    dur = (ff["duration"] if ff and ff["duration"]
                           else _probe_duration(pj["path"]))
                    if dur:
                        _add_motion_test(
                            job_id, pj["path"], pj["rel"], pj["name"],
                            pj["preset"], pj["preset_full"],
                            pj["worker"] or (tune.get("worker") or LOCAL_WORKER),
                            q,
                            (pj["priority"] if pj["priority"] is not None else job_id) + 1,
                            float(dur))
            except Exception:  # noqa: BLE001
                pass
            _tune_finish(tid, q, s, history, "done", msg, launch_test=False)
            return
        it = int(tune["iteration"])
        nxt = None if it >= TUNE_MAX_ITER else _tune_next(history, objetivo, margen, qmin, qmax)
        if nxt is None:
            msg = _T(f"la prueba independiente da {s:.4f}, fuera de {objetivo:g} ± {margen:g}; "
                     f"no se cambia el RF del perfil",
                     f"the independent test gives {s:.4f}, outside {objetivo:g} ± {margen:g}; "
                     f"the profile RF is left unchanged")
            conn = db.connect()
            try:
                conn.execute("UPDATE tunes SET verify_job = NULL, history = ? WHERE id = ?",
                             (json.dumps(history, ensure_ascii=False), tid))
                conn.commit()
            finally:
                conn.close()
            _tune_finish(tid, None, s, history, "failed", msg, launch_test=False)
            return
        conn = db.connect()
        try:
            tune["iteration"] = it + 1
            conn.execute(
                "UPDATE tunes SET verify_job = NULL, history = ?, quality = ?, iteration = ?,"
                " message = NULL WHERE id = ?",
                (json.dumps(history, ensure_ascii=False), nxt, it + 1, tid))
            _tune_enqueue(conn, tune, nxt, it + 1)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _tune_verify_failed_async(job_id):
    """Cierra una prueba de validación fallida/error fuera de la transacción."""
    def run():
        time.sleep(0.3)
        try:
            _tune_verify_finish(job_id)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=run, daemon=True, name="tune-verify-finish").start()


def _tune_fail(tune_id, message):
    """Marca una sesión como fallida y cancela lo que quede en cola."""
    conn = db.connect()
    try:
        tune = _tune_get(conn, tune_id)
        if not tune or tune["status"] != "running":
            # Si ya estaba cancelada o fallida, limpia los trozos que quedaran
            # cuando el último trabajo en marcha cierre.
            if tune:
                _tune_cleanup(tune_id)
            return
        conn.execute("UPDATE tunes SET status = 'failed', message = ?, finished = ? WHERE id = ?",
                     ((message or "")[:400], time.time(), tune_id))
        conn.execute("UPDATE jobs SET status = 'canceled', finished = ?,"
                     " message = 'afinado cancelado'"
                     " WHERE (tune_id = ? OR verify_tune = ?) AND status = 'queued'",
                     (time.time(), tune_id, tune_id))
        conn.commit()
    finally:
        conn.close()
    _tune_drop_verify_srcs(tune_id)
    _tune_cleanup(tune_id)


def _tune_drop_verify_srcs(tune_id):
    """Borra los montajes de pruebas de validación que ya no se van a usar."""
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT test_src FROM jobs WHERE verify_tune = ? AND status = 'canceled'"
            " AND test_src IS NOT NULL", (tune_id,)).fetchall()
    finally:
        conn.close()
    for r in rows:
        _rm_file(r["test_src"])


def _tune_cleanup(tune_id):
    """Borra los trozos cuando ya no queda ningún trabajo de esa sesión activo."""
    conn = db.connect()
    try:
        activos = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE tune_id = ? AND status IN ('queued', 'running')",
            (tune_id,)).fetchone()[0]
        if activos:
            return
        tune = _tune_get(conn, tune_id)
        if not tune or tune["status"] == "running":
            # mientras el afinado siga vivo (p. ej. verificando) los trozos
            # todavía pueden hacer falta en la siguiente iteración
            return
        try:
            clips = json.loads(tune.get("clips") or "[]")
        except (TypeError, ValueError):
            clips = []
    finally:
        conn.close()
    for c in clips:
        _rm_file(c.get("src"))
    conn = db.connect()
    try:
        conn.execute("UPDATE tunes SET clips = '[]' WHERE id = ?", (tune_id,))
        conn.commit()
    finally:
        conn.close()
    try:
        os.rmdir(_pruebas_root())
    except OSError:
        pass


def _tune_advance(tune_id):
    """Revisa una sesión: si la iteración ha terminado, decide o encola la siguiente."""
    with _TUNE_LOCK:
        return _tune_advance_locked(tune_id)


def _tune_advance_locked(tune_id):
    conn = db.connect()
    try:
        tune = _tune_get(conn, tune_id)
        if not tune or tune["status"] != "running":
            return
        if tune.get("verify_job"):
            # Hay una prueba independiente pendiente o terminada sin procesar.
            jid = tune["verify_job"]
            conn.close()
            _tune_verify_finish(jid)
            return
        it = tune["iteration"]
        rows = [dict(r) for r in conn.execute(
            "SELECT id, status, ssim, message, out_size, duration FROM jobs"
            " WHERE tune_id = ? AND tune_iter = ? ORDER BY tune_part", (tune_id, it))]
        try:
            clips_actuales = json.loads(tune.get("clips") or "[]")
        except (TypeError, ValueError):
            clips_actuales = []
        if not rows and not clips_actuales and tune_id not in _TUNE_PREPARING:
            # Reinicio (o hilo de preparación muerto) entre insertar la sesión y
            # encolar su primera iteración: no hay nada que vaya a avanzar.
            conn.rollback()
            conn.close()
            _tune_fail(tune_id, _T(
                "la preparación de los fragmentos se interrumpió; vuelve a intentarlo",
                "clip preparation was interrupted; please try again"))
            return
        if any(r["status"] in ("error", "canceled") for r in rows):
            conn.rollback()
            conn.close()
            _tune_fail(tune_id, _T("un fragmento falló o se canceló", "one clip failed or was cancelled"))
            return
        if len(rows) < len(TUNE_OFFSETS) or any(
                r["status"] != "done" or r["ssim"] is None for r in rows):
            return                                  # todavía faltan fragmentos
        try:
            history = json.loads(tune.get("history") or "[]")
            clips = json.loads(tune.get("clips") or "[]")
        except (TypeError, ValueError):
            history, clips = [], []
        mean = sum(float(r["ssim"]) for r in rows) / len(rows)
        entrada = {"quality": float(tune["quality"]), "iteration": it,
                   "ssim": round(mean, 5),
                   "parts": [round(float(r["ssim"]), 5) for r in rows]}
        ratio = _tune_size_ratio(conn, tune, rows)
        if ratio is not None:
            entrada["size_ratio"] = ratio
        history.append(entrada)
        objetivo, margen = float(tune["target"]), float(tune["margin"])
        prec = None
        try:
            for p in load_presets():
                if p["full"] == tune["preset_full"]:
                    prec = p
                    break
        except Exception:  # noqa: BLE001
            pass
        qmin = prec.get("quality_min") if prec else None
        qmax = prec.get("quality_max") if prec else None
        if _tune_verify_needed(mean, objetivo, margen, float(tune["quality"]), history):
            # No se guarda todavía: la prueba independiente (3×20 s en otros
            # puntos) tiene que confirmar el RF antes de tocar el perfil.
            conn.execute("UPDATE tunes SET history = ?, message = ? WHERE id = ?",
                         (json.dumps(history, ensure_ascii=False),
                          _T("comprobando el RF con la prueba independiente…",
                             "checking the RF with the independent test…"), tune_id))
            conn.commit()
            conn.close()
            _tune_start_verify(tune_id)
            return
        motivo = _tune_give_up(history, objetivo, margen, qmin)
        if motivo:
            best = _tune_best_not_bigger(history)
            conn.execute("UPDATE tunes SET history = ? WHERE id = ?",
                         (json.dumps(history, ensure_ascii=False), tune_id))
            conn.commit()
            conn.close()
            if best is None:
                msg = motivo + _T("; no se cambia el RF del perfil",
                                  "; the profile RF is left unchanged")
                _tune_finish(tune_id, None, float(history[-1]["ssim"]), history,
                             "failed", msg, launch_test=False)
            else:
                msg = motivo + _T(f"; se guarda RF {float(best['quality']):g} ({ssim_pct(best['ssim'])})",
                                  f"; saving RF {float(best['quality']):g} ({ssim_pct(best['ssim'])})")
                _tune_finish(tune_id, float(best["quality"]), float(best["ssim"]), history,
                             "failed", msg)
            return
        nxt = None if it >= TUNE_MAX_ITER else _tune_next(history, objetivo, margen, qmin, qmax)
        if nxt is None:
            best = min(history, key=lambda h: abs(float(h["ssim"]) - objetivo))
            conn.execute("UPDATE tunes SET history = ? WHERE id = ?",
                         (json.dumps(history, ensure_ascii=False), tune_id))
            conn.commit()
            conn.close()
            msg = _T(
                f"no se llegó a {ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)}; se guarda el RF más cercano ({ssim_pct(best['ssim'])})",
                f"could not reach {ssim_pct(objetivo, None)} ± {ssim_pct(margen, None)}; saving the closest RF ({ssim_pct(best['ssim'])})")
            _tune_finish(tune_id, float(best["quality"]), float(best["ssim"]), history, "failed", msg)
            return
        tune["iteration"] = it + 1
        conn.execute("UPDATE tunes SET history = ?, quality = ?, iteration = ? WHERE id = ?",
                     (json.dumps(history, ensure_ascii=False), nxt, it + 1, tune_id))
        _tune_enqueue(conn, tune, nxt, it + 1)
        conn.commit()
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _tune_job_closed(job_id):
    """Un fragmento de prueba de afinado ha terminado bien: borra su salida y avanza."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT tune_id, out_path, ssim, status FROM jobs WHERE id = ?",
                           (job_id,)).fetchone()
        if row:
            if row["out_path"]:
                _rm_file(row["out_path"])
            conn.execute("UPDATE jobs SET out_path = NULL WHERE id = ?", (job_id,))
            conn.commit()
    finally:
        conn.close()
    if row and row["tune_id"]:
        if row["status"] != "done" or row["ssim"] is None:
            _tune_fail(row["tune_id"], _T("no se pudo medir el SSIM de un fragmento",
                                          "could not measure the SSIM of a clip"))
            return
        try:
            _tune_advance(row["tune_id"])
        except Exception as e:  # noqa: BLE001
            _tune_fail(row["tune_id"], f"{type(e).__name__}: {e}")
        _tune_cleanup(row["tune_id"])


def _tune_job_failed_async(job_id):
    """La escritura de jobs puede estar en una transacción: ciérralo en otro hilo."""
    def run():
        time.sleep(0.3)
        try:
            conn = db.connect()
            try:
                row = conn.execute("SELECT tune_id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            finally:
                conn.close()
            if row and row["tune_id"]:
                _tune_fail(row["tune_id"], _T("un fragmento de la prueba falló", "a test clip failed"))
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=run, daemon=True, name="tune-fail").start()


def _tune_reconcile():
    """Recupera sesiones a medias (p. ej. tras reiniciar la app)."""
    try:
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id FROM tunes WHERE status = 'running'")]
        finally:
            conn.close()
        for r in rows:
            _tune_advance(r["id"])
        # limpiar trozos de sesiones terminadas que aún los tengan
        conn = db.connect()
        try:
            cerradas = [r["id"] for r in conn.execute(
                "SELECT t.id FROM tunes t WHERE t.status != 'running' AND t.clips IS NOT NULL"
                " AND t.clips != '[]'"
                " AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.tune_id = t.id"
                "   AND j.status IN ('queued', 'running')) LIMIT 20")]
        finally:
            conn.close()
        for tid in cerradas:
            _tune_cleanup(tid)
        _resume_stale_test_pause()
    except Exception:  # noqa: BLE001
        pass


def list_tunes(limit=20):
    """Sesiones de afinado, la más nueva arriba; si hay una en marcha, con sus piezas."""
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM tunes ORDER BY id DESC LIMIT ?", (max(1, min(int(limit), 100)),))]
    finally:
        conn.close()
    return [_tune_fields(r, with_parts=(r["status"] == "running")) for r in rows]


def cancel_tune(tune_id):
    """Cancela una sesión en marcha y lo que tenga en cola."""
    with _TUNE_LOCK:
        conn = db.connect()
        try:
            tune = _tune_get(conn, tune_id)
            if not tune:
                return False, _T("no existe esa sesión de afinado", "no such tuning session")
            if tune["status"] != "running":
                return False, _T("esa sesión ya ha terminado", "that session has already finished")
            cur = conn.execute(
                "UPDATE tunes SET status = 'canceled', finished = ?, message = ?"
                " WHERE id = ? AND status = 'running'",
                (time.time(), _T("cancelado por el usuario", "cancelled by the user"), tune_id))
            if cur.rowcount == 0:
                conn.rollback()
                return False, _T("esa sesión ya ha terminado", "that session has already finished")
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM jobs WHERE (tune_id = ? OR verify_tune = ?)"
                " AND status IN ('queued', 'running')", (tune_id, tune_id))]
            conn.execute("UPDATE jobs SET status = 'canceled', finished = ?,"
                         " message = 'afinado cancelado'"
                         " WHERE (tune_id = ? OR verify_tune = ?) AND status = 'queued'",
                         (time.time(), tune_id, tune_id))
            conn.commit()
        finally:
            conn.close()
    for jid in ids:
        try:
            cancel(jid)   # el que esté en marcha (HandBrake) se para en la siguiente vuelta
        except Exception:  # noqa: BLE001
            pass
    _tune_drop_verify_srcs(tune_id)
    _tune_cleanup(tune_id)
    _resume_stale_test_pause(tune.get("worker") or LOCAL_WORKER)
    return True, None


def _resume_stale_test_pause(worker=None):
    """Quita una pausa por prueba si ya no queda ninguna prueba activa.

    Si una sesión de afinado se cancela o la app se reinicia a mitad, un
    trabajo puede quedarse con pause_test=1 esperando una prueba que ya no
    existe; se reanuda aquí.
    """
    conn = db.connect()
    try:
        if worker:
            workers = [worker]
        else:
            workers = [r[0] for r in conn.execute(
                "SELECT DISTINCT COALESCE(worker, 'local') FROM jobs"
                " WHERE status = 'running' AND COALESCE(pause_test, 0) = 1")]
        for w in workers:
            if not _test_active(conn, w):
                _resume_test_pause(w)
    finally:
        conn.close()



# ---------------------------------------------------------------- api helpers
def enqueue(paths, preset, worker=LOCAL_WORKER, sels=None):
    """Encola conversiones. `sels` ({ruta: selección}) son las pistas elegidas
    a mano para algunos ficheros; se validan todas antes de encolar nada."""
    presets = {p["full"]: p for p in load_presets()}
    if preset not in presets:
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    leaf = presets[preset]["name"]
    problema = encoder_problem(worker or LOCAL_WORKER, preset)
    if problema:
        raise ValueError(problema)
    limpias = {}
    for raw, sel in (sels or {}).items():
        ruta = library_path(raw)
        if not ruta or not sel:
            continue
        limpia, err = clean_selection(sel, ruta, preset)
        if err:
            raise ValueError(f"{os.path.basename(ruta)}: {err}")
        if limpia is not None:
            limpias[ruta] = json.dumps(limpia, ensure_ascii=False)

    conn = db.connect()
    created = []
    # lo que no se encola, con su motivo («queued»: ya está en cola o
    # convirtiendo; «done»: ya convertido con este perfil y sin sustituir;
    # «outside»: fuera de la biblioteca). Antes se descartaba en silencio.
    skipped = []
    now = time.time()
    # Al final de la cola, con orden explícito: tras usar ↑/↓ las prioridades
    # se renumeran (0, 10, 20…) y un trabajo nuevo sin prioridad (ordenado por
    # su id) se colaba en mitad.
    prio = conn.execute("SELECT MAX(COALESCE(priority, id)) FROM jobs"
                        " WHERE status = 'queued'").fetchone()[0] or 0
    for p in paths:
        raw = p
        p = library_path(p)
        if not p:
            skipped.append({"path": str(raw), "name": os.path.basename(str(raw)), "reason": "outside"})
            continue                       # fuera de la biblioteca (o con «..»)
        dup = conn.execute(
            "SELECT status FROM jobs WHERE path = ? AND ((status IN ('queued','running')"
            "     AND COALESCE(kind, '') NOT IN ('bench', 'test'))"
            " OR (status = 'done' AND COALESCE(replaced, 0) = 0 AND preset_full = ?"
            "     AND COALESCE(kind, '') NOT IN ('bench', 'test')))"
            " ORDER BY CASE status WHEN 'done' THEN 1 ELSE 0 END LIMIT 1", (p, preset)
        ).fetchone()
        if dup:
            skipped.append({"path": p, "name": os.path.basename(p),
                            "reason": "done" if dup["status"] == "done" else "queued"})
            continue
        row = conn.execute("SELECT name, size, duration, vcodec FROM files WHERE path = ?", (p,)).fetchone()
        name = row["name"] if row else os.path.basename(p)
        size = row["size"] if row else None
        dur = row["duration"] if row else None
        rel = p[len(LIBRARY_ROOT) + 1:]
        prio += 10
        cur = conn.execute(
            "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full,"
            " status, created, worker, priority, track_sel)"
            " VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?)",
            (p, rel, name, size, dur, leaf, preset, now, worker or LOCAL_WORKER, prio,
             limpias.get(p)),
        )
        created.append(cur.lastrowid)
    conn.commit()
    conn.close()
    if created and (worker or LOCAL_WORKER) == LOCAL_WORKER:
        start_worker()
    return created, skipped


def set_job_tracks(job_id, sel):
    """Cambia (o quita, con None) las pistas elegidas de un trabajo en cola."""
    job = get_job(job_id)
    if not job:
        return None, _T("no existe ese trabajo", "no such job")
    if job.get("status") != "queued" or (job.get("kind") or "") in ("bench", "test"):
        return None, _T("solo se pueden cambiar las pistas de un trabajo en cola",
                        "tracks can only be changed for a queued job")
    limpia, err = clean_selection(sel, job["path"], job.get("preset_full") or "")
    if err:
        return None, err
    conn = db.connect()
    try:
        # condición en el UPDATE: si justo ha arrancado, no se cambia a medias
        cur = conn.execute("UPDATE jobs SET track_sel = ? WHERE id = ? AND status = 'queued'",
                           (json.dumps(limpia, ensure_ascii=False) if limpia else None, job_id))
        conn.commit()
    finally:
        conn.close()
    if not cur.rowcount:
        return None, _T("el trabajo ya ha empezado", "the job has already started")
    return limpia, None


def job_tracks_info(job_id):
    """Pistas del fichero de un trabajo, lo que haría el perfil y lo elegido."""
    job = get_job(job_id)
    if not job:
        return None, _T("no existe ese trabajo", "no such job")
    perfil = preview_tracks(job["path"], job.get("preset_full") or "")
    sel = job_selection(job)
    return {"profile": perfil, "sel": sel,
            "manual": preview_tracks(job["path"], job.get("preset_full") or "", sel=sel) if sel else None,
            "track_options": track_options(job.get("preset_full") or ""),
            "editable": job.get("status") == "queued"}, None


def get_job(job_id):
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    finally:
        conn.close()
    return dict(row) if row else None


# filtros de la cola (los chips de la web): clave -> condición SQL. «review»
# son los terminados cuya verificación no salió bien del todo (el «⚠ revisar»)
JOB_FILTERS = {
    "": "1",
    "running": "status = 'running'",
    # pausados: a mano (pause_manual) o la pausa pedida a un agente; en este
    # servidor, la pausa a mano también queda en la fila
    "paused": "status = 'running' AND (COALESCE(pause_requested, 0) = 1"
              " OR COALESCE(pause_manual, 0) = 1 OR COALESCE(pause_auto, 0) = 1"
              " OR COALESCE(pause_test, 0) = 1)",
    "queued": "status = 'queued'",
    "done": "status = 'done'",
    "unreplaced": "status = 'done' AND COALESCE(replaced, 0) = 0",
    "replaced": "status = 'done' AND COALESCE(replaced, 0) = 1",
    "review": "status = 'done' AND COALESCE(verify_ok, 0) != 1",
    "error": "status = 'error'",
    "canceled": "status = 'canceled'",
}


JOB_NAME_COLS = ["name", "out_name"]     # el del original y el que se le puso en la cola


def job_counts(q=""):
    """Cuántos trabajos hay con cada filtro, contando todos (la lista se pide
    por páginas y los chips no pueden contar solo lo cargado). Con `q`, solo
    los que se llaman así."""
    busca, params = name_clause(q, JOB_NAME_COLS)
    conn = db.connect()
    try:
        sel = ", ".join(f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) AS \"{k or 'all'}\""
                        for k, cond in JOB_FILTERS.items())
        row = conn.execute(f"SELECT {sel} FROM jobs WHERE COALESCE(kind,'') NOT IN ('bench', 'test')"
                           f" AND {busca}", params).fetchone()
        return {k: int(row[k or "all"] or 0) for k in JOB_FILTERS}
    finally:
        conn.close()


def job_briefs(filt=None, ids=None, q=""):
    """Resumen de trabajos para la selección de la cola: lo justo para saber
    qué acciones admite cada uno, sin cargar las tarjetas (con «Seleccionar
    todo» pueden ser miles). Por filtro y búsqueda (todos los suyos) o por ids."""
    conn = db.connect()
    try:
        if ids is not None:
            ids = [int(i) for i in ids][:20000]
            if not ids:
                return []
            marks = ",".join("?" * len(ids))
            cond, params = f"id IN ({marks})", ids
        else:
            busca, params = name_clause(q, JOB_NAME_COLS)
            cond = f"({JOB_FILTERS.get(filt or '', '1')}) AND {busca}"
        rows = conn.execute(
            "SELECT id, name, out_name, status, worker, verify_ok, replaced, out_path, ssim,"
            " ssim_requested, pause_requested, backup_path, message FROM jobs"
            f" WHERE COALESCE(kind,'') NOT IN ('bench', 'test') AND ({cond}) ORDER BY id", params).fetchall()
    finally:
        conn.close()
    with _lock:
        local_paused = {j for j, st in _local.items() if st.get("suspended")}
    out = []
    for r in rows:
        w = r["worker"] or LOCAL_WORKER
        out.append({
            "id": r["id"], "name": r["name"], "out_name": r["out_name"],
            "status": r["status"], "worker": w,
            "verify_ok": r["verify_ok"], "replaced": bool(r["replaced"]),
            "out_path": bool(r["out_path"]), "ssim": r["ssim"] is not None,
            "ssim_requested": bool(r["ssim_requested"]),
            "has_backup": job_has_backup(dict(r)),
            # pausado como lo pinta la tarjeta: en local, el proceso congelado;
            # en un agente, la petición de pausa
            "paused": r["status"] == "running" and (
                r["id"] in local_paused if w == LOCAL_WORKER else bool(r["pause_requested"])),
        })
    return out


BULK_ACTIONS = ("cancel", "retry", "pause", "resume", "ssim", "undo", "worker", "top", "bottom")


def move_to_edge(ids, edge):
    """Lleva esos trabajos en cola al principio o al final de la cola de su
    máquina, en el orden en que estaban (las flechas ↑↓ de la tarjeta, en
    bloque). Devuelve (movidos, [{id, error}])."""
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, status, COALESCE(priority, id) AS p FROM jobs WHERE id IN (%s)"
            % ",".join("?" * len(ids)), ids)] if ids else []
        mover = sorted((r for r in rows if r["status"] == "queued"), key=lambda r: (r["p"], r["id"]))
        errores = [{"id": r["id"], "error": _T("solo se mueve lo que está en cola",
                                              "only queued jobs can be moved")}
                   for r in rows if r["status"] != "queued"]
        lim = conn.execute("SELECT MIN(COALESCE(priority, id)), MAX(COALESCE(priority, id))"
                           " FROM jobs WHERE status = 'queued'").fetchone()
        lo, hi = (lim[0] or 0), (lim[1] or 0)
        n = len(mover)
        for k, r in enumerate(mover):
            p = (lo - 10 * (n - k)) if edge == "top" else (hi + 10 * (k + 1))
            conn.execute("UPDATE jobs SET priority = ? WHERE id = ?", (p, r["id"]))
        conn.commit()
        return [r["id"] for r in mover], errores
    finally:
        conn.close()


def bulk_action(action, ids, worker=None):
    """Lo mismo que el botón de cada tarjeta, para muchos a la vez. Cada uno
    se comprueba como si fuera solo: los que no admiten la acción se saltan
    con su motivo. Devuelve (hechos, [{id, error}])."""
    if action not in BULK_ACTIONS:
        raise ValueError(_T("acción desconocida", "unknown action"))
    if action in ("top", "bottom"):
        return move_to_edge([int(i) for i in ids], action)
    if action == "undo" and len(ids) > 1:
        return undo_many(ids)
    hechos, errores = [], []
    for jid in [int(i) for i in ids]:
        try:
            if action == "cancel":
                ok, err = cancel(jid), _T("no está en cola ni convirtiendo",
                                          "it is neither queued nor running")
            elif action == "retry":
                ok, err = retry(jid), _T("solo se reintenta lo fallido, cancelado o a revisar",
                                         "only failed, canceled or to-check jobs can be retried")
            elif action == "pause":
                ok, err = pause(jid)
            elif action == "resume":
                ok, err = resume(jid)
            elif action == "ssim":
                ok, err = request_ssim(jid)
            elif action == "undo":
                ok, err = undo_replace(jid)
            else:
                ok, err = set_job_worker(jid, worker or "")
        except Exception as e:  # noqa: BLE001
            ok, err = False, f"{type(e).__name__}: {e}"[:200]
        if ok:
            hechos.append(jid)
        else:
            errores.append({"id": jid, "error": err or _T("no se pudo", "could not")})
    return hechos, errores


def list_jobs(limit=200, filt="", logs=None, q=""):
    """Trabajos para la cola. `logs` (ids) es para la web: sin él va todo como
    siempre; con él, el comando no viaja y el log solo el de las tarjetas que
    lo tienen abierto (con 1500 terminados cargados eran megas cada 2 s)."""
    conn = db.connect()
    cond = JOB_FILTERS.get(filt or "", "1")
    busca, params = name_clause(q, JOB_NAME_COLS)
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM jobs WHERE COALESCE(kind,'') NOT IN ('bench', 'test') AND ({cond})"
        f" AND {busca}"
        " ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1"
        " ELSE 2 END,"
        # los encolados, en el orden en que van a salir (el mismo que usa el
        # agente al reclamar); el resto, del más reciente al más antiguo
        " CASE WHEN status = 'queued' THEN COALESCE(priority, id) ELSE 0 END,"
        " id DESC LIMIT ?", (*params, limit)
    ).fetchall()]
    cache = {}
    try:
        for j in rows:
            if j.get("status") != "queued":
                continue
            info = _file_info(conn, j["path"])
            px = _out_px(j["preset_full"], info.get("width"), info.get("height"), info.get("fps"))
            key = (j.get("preset_full") or "", j.get("worker") or LOCAL_WORKER, round(px / 1e6))
            if key not in cache:
                target = _encoder_codec(key[0]) or "av1"
                cache[key] = estimates(conn, target, key[0], key[1], px)
            est = cache[key]
            cap_w, cap_h = _preset_size(j.get("preset_full") or "")
            if info.get("width") and (cap_w or cap_h):
                j["out_w"] = int(min(float(info["width"]), float(cap_w or info["width"])))
                j["out_h"] = int(min(float(info["height"] or 0), float(cap_h or info["height"] or 0)))
                j["src_w"], j["src_h"] = info.get("width"), info.get("height")
            dur = (info.get("duration") or 0) or (j.get("duration") or 0)
            size = j.get("size") or info.get("size") or 0
            ratio = (ratio_for(info.get("vcodec"), est["target"], est["ratio"],
                               est.get("ratios")) if info else None)
            j["est_target"] = est["target"]
            # si la velocidad sale de esa máquina o de la media general
            j["est_worker"] = (j.get("worker") or LOCAL_WORKER) if est.get("worker") else None
            j["est_seconds"] = (int(px * dur / est["throughput"])
                                if (est.get("throughput") and dur) else None)
            j["est_size"] = int(size * ratio) if (ratio and size) else None
    except Exception:  # noqa: BLE001
        pass
    finally:
        conn.close()
    # coste eléctrico: estimado para lo que está en cola y real (tiempo de
    # reloj, pausas incluidas) para lo que está en marcha o ya terminó
    try:
        st = cfg.get_all()
        kwh = float(st.get("price_kwh") or 0)
        watts = watts_map(st.get("worker_watts") or "")
        ahora = time.time()
        for j in rows:
            w = j.get("worker") or LOCAL_WORKER
            vatios = watts.get(w)
            j["watts"] = vatios
            j["est_cost"] = cost_for(j.get("est_seconds"), w, vatios, kwh)
            seg = None
            if j.get("started"):
                fin = j.get("finished") or (ahora if j.get("status") == "running" else None)
                if fin and fin >= j["started"]:
                    seg = fin - j["started"]
            j["cost"] = cost_for(seg, w, vatios, kwh)
    except Exception:  # noqa: BLE001
        pass
    for j in rows:
        j["has_backup"] = job_has_backup(j)
    # pausado y el porqué: en local, el proceso congelado con el texto que
    # quedó en `_local`; en un agente, la petición de pausa y su mensaje
    with _lock:
        local_paused = {j: st.get("paused") for j, st in _local.items() if st.get("suspended")}
    for j in rows:
        w = j.get("worker") or LOCAL_WORKER
        congelado = j.get("status") == "running" and (
            j["id"] in local_paused if w == LOCAL_WORKER else bool(j.get("pause_requested")))
        j["paused"] = congelado
        j["paused_text"] = (((local_paused.get(j["id"]) if w == LOCAL_WORKER else None)
                            or j.get("message") or None) if congelado else None)
        if logs is not None:
            j.pop("cmd", None)
            if j.get("log") and j["id"] not in logs:
                j["log"] = "…"           # hay log: llega entero al abrirlo
    return rows


BENCH_DIR = os.path.join(OUTPUT_ROOT, ".benchmark")
# por defecto: Sintel (Blender Foundation) en 720p y 1080p y Big Buck Bunny 4K
# (CC BY 3.0). Es el mismo juego que los ajustes de fábrica (settings.DEFAULTS).
BENCH_DEFAULT_URLS = [
    "https://download.blender.org/durian/trailer/sintel_trailer-720p.mp4",
    "https://download.blender.org/durian/trailer/sintel_trailer-1080p.mp4",
    "https://archive.org/download/bbb_sunflower_2160p_60fps_normal/"
    "bbb_sunflower_2160p_60fps_normal.mp4",
]
# H.265: Big Buck Bunny (test-videos.co.uk, SDR) en 720p y 1080p y el 4K HEVC
# HDR10 del espejo de Jellyfin (CC BY-SA, 10 bits). Comprobados con ffprobe.
BENCH_DEFAULT_URLS_H265 = [
    "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h265/720/"
    "Big_Buck_Bunny_720_10s_10MB.mp4",
    "https://test-videos.co.uk/vids/bigbuckbunny/mp4/h265/1080/"
    "Big_Buck_Bunny_1080_10s_20MB.mp4",
    "https://syd1.mirror.jellyfin.org/test-videos/HDR/HDR10/HEVC/"
    "Test%20Jellyfin%204K%20HEVC%20HDR10%2040M.mp4",
]
BENCH_LABELS = ["720p", "1080p", "4K"]


def bench_urls(codec="h264"):
    """Vídeos de prueba de ese codec (máximo 3: 720p, 1080p, 4K).

    Vacío = los de fábrica. H.264 y H.265 son listas independientes, pero se
    comportan igual: los dos se descargan y se cortan a 30 s.
    """
    clave = "bench_urls_h265" if str(codec).lower() in ("h265", "hevc") else "bench_urls"
    try:
        raw = cfg.get(clave) or ""
    except Exception:  # noqa: BLE001
        raw = ""
    urls = [ln.strip() for ln in str(raw).splitlines() if ln.strip()][:3]
    if urls:
        return urls
    return list(BENCH_DEFAULT_URLS_H265 if clave == "bench_urls_h265"
                else BENCH_DEFAULT_URLS)


def bench_label(idx):
    return BENCH_LABELS[idx] if idx < len(BENCH_LABELS) else f"#{idx + 1}"


def bench_clip_path(url):
    """Ruta estable por fuente: si cambias el vídeo, no se reutiliza el anterior."""
    name = os.path.basename(urllib.parse.urlparse(url).path) or "clip.mp4"
    name = re.sub(r"[^A-Za-z0-9._-]", "_", name)[-60:]
    tag = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
    return os.path.join(BENCH_DIR, f"{tag}-{name}")


def _download(url, path, progress=None):
    """Baja el fichero entero avisando del avance (bytes, total)."""
    tmp = path + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "CodecForge"})
    with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as fh:
        total = int(r.headers.get("Content-Length") or 0)
        hecho = 0
        while True:
            trozo = r.read(1 << 20)
            if not trozo:
                break
            fh.write(trozo)
            hecho += len(trozo)
            if progress:
                progress(hecho, total)
    os.replace(tmp, path)


BENCH_SECONDS = 30


def _fetch_cut(url, path, seconds=BENCH_SECONDS, progress=None, limit=900):
    """Baja solo los primeros segundos con -c copy (sin recodificar): un 4K de
    10 minutos se queda en ~10 MB en vez de 670.

    ffmpeg no informa del avance por stdout, pero va escribiendo el .part: se
    mira su tamaño mientras corre para que la web enseñe algo.

    `limit` es el tope de tiempo (antes lo ponía el timeout de subprocess.run):
    con Popen hay que mirarlo a mano o un ffmpeg colgado deja la preparación sin
    terminar para siempre, la prueba «en marcha» y no se puede lanzar otra.
    """
    tmp = path + ".part.mp4"
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", "0", "-t", str(seconds),
                             "-i", url, "-c", "copy", "-y", tmp])
    tope = time.time() + float(limit)
    try:
        while proc.poll() is None:
            if time.time() > tope:
                proc.kill()
                try:
                    proc.wait(timeout=10)
                except Exception:  # noqa: BLE001
                    pass
                raise TimeoutError(f"ffmpeg no terminó en {limit:g} s: {url}")
            if progress:
                try:
                    progress(os.path.getsize(tmp), 0)
                except OSError:
                    pass
            time.sleep(0.5)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, "ffmpeg")
    finally:
        if proc.poll() is None:        # cualquier salida deja el proceso vivo
            proc.kill()
    os.replace(tmp, path)


def ensure_bench_clip(url, urls=None, progress=None):
    """Deja el vídeo de prueba en disco y devuelve su ruta (se baja una vez)."""
    path = bench_clip_path(url)
    try:
        if os.path.getsize(path) > 1_000_000:
            return path
    except OSError:
        pass
    os.makedirs(BENCH_DIR, exist_ok=True)
    try:
        _fetch_cut(url, path, progress=progress)
    except Exception:  # noqa: BLE001
        _download(url, path, progress=progress)   # servidores que no admiten cortes
    return path


BENCH_CODECS = ("h264", "h265")
BENCH_CODEC_NAMES = {"h264": "H.264", "h265": "H.265"}


# Estado del preparado (descarga y corte de los clips), para que la web pueda
# enseñar qué está pasando mientras tanto.
_BENCH_PREP = {"v": None}


def _prep(**kw):
    actual = dict(_BENCH_PREP["v"] or {})
    actual.update(kw)
    _BENCH_PREP["v"] = actual
    return actual


def bench_preparing():
    """Lo que está haciendo la preparación de la prueba, o None."""
    return _BENCH_PREP["v"]


def _bench_plan(pedidos):
    """[(codec, etiqueta, url)] por resolución, validando que haya vídeos."""
    plan = []
    for codec in pedidos:
        urls = bench_urls(codec)
        if not urls:
            raise ValueError(_T(f"no hay vídeos de prueba {BENCH_CODEC_NAMES[codec]}",
                                 f"no test videos for {BENCH_CODEC_NAMES[codec]}"))
        for idx, url in enumerate(urls):
            plan.append((codec, bench_label(idx), url))
    return plan


def cancel_benchmark(worker):
    """Cancela la prueba de velocidad de esa máquina (lo que esté en cola o
    convirtiendo). El aviso decía «cancélala» y no había con qué."""
    worker = worker or LOCAL_WORKER
    conn = db.connect()
    try:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM jobs WHERE kind = 'bench' AND status IN ('queued', 'running')"
            " AND COALESCE(worker, ?) = ?", (LOCAL_WORKER, worker))]
    finally:
        conn.close()
    return [i for i in ids if cancel(i)]


def _bench_run(worker, preset, pedidos):
    """Descarga los clips (avisando), crea los trabajos y devuelve sus ids."""
    plan = _bench_plan(pedidos)
    presets = {p["full"]: p for p in load_presets()}
    hoja = (presets.get(preset) or {}).get("name") or preset.split("/")[-1]
    total = len(plan)
    prepared = []          # (codec, etiqueta, ruta, tamaño, duración)
    for n, (codec, etiqueta, url) in enumerate(plan, start=1):
        _prep(index=n, total=total, codec=codec, label=etiqueta,
              phase="download", bytes=0, size=0)

        def avance(hecho, tam, _n=n, _c=codec, _e=etiqueta):
            _prep(index=_n, codec=_c, label=_e, bytes=int(hecho or 0),
                  size=int(tam or 0))

        path = ensure_bench_clip(url, progress=avance)
        prepared.append((codec, etiqueta, path,
                         os.path.getsize(path), _probe_duration(path)))
    _prep(phase="queue", bytes=0)

    conn = db.connect()
    ids = []
    try:
        # las muestras de prueba son por máquina y perfil: se reemplazan solo
        # esas (si no, cada pasada acumula filas y el ratio promedia datos
        # viejos). Las de otras máquinas u otros perfiles se conservan.
        conn.execute("DELETE FROM stats WHERE label IS NOT NULL AND worker = ?"
                     " AND preset_full = ?", (worker, preset))
        # solo los de esa máquina: otra prueba en otro equipo sigue viva
        conn.execute("DELETE FROM jobs WHERE kind = 'bench' AND COALESCE(worker, ?) = ?",
                     (LOCAL_WORKER, worker))
        # por delante de lo que haya en cola: son unos segundos, y detrás de
        # 1500 conversiones la prueba no llegaba en días
        frente = conn.execute("SELECT MIN(COALESCE(priority, id)) FROM jobs"
                              " WHERE status = 'queued'").fetchone()[0] or 0
        frente -= 10 * (len(prepared) + 1)
        for codec, etiqueta, path, size, dur in prepared:
            nombre = f"Prueba de velocidad {etiqueta} ({BENCH_CODEC_NAMES[codec]})"
            frente += 10
            cur = conn.execute(
                "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full, status,"
                " created, worker, kind, progress, priority) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (path, f".benchmark/prueba-{codec}-{etiqueta}", nombre,
                 size, dur, hoja, preset, "queued",
                 time.time(), worker, "bench", 0.0, frente))
            ids.append(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()
    if worker == LOCAL_WORKER:
        start_worker()
    return ids


def _bench_lanzar(worker, preset, pedidos):
    """Hilo del preparado: ejecuta _bench_run y deja el estado para la web."""
    try:
        ids = _bench_run(worker, preset, pedidos)
        _prep(phase="done", finished=True, ids=ids, bytes=0)
    except Exception as e:  # noqa: BLE001
        _prep(phase="error", finished=True, error=f"{type(e).__name__}: {e}"[:200])


def start_benchmark(worker, preset, codecs=None, wait=False):
    """Encola conversiones cortas para medir velocidad y ratio.

    Por cada codec de origen marcado (H.264 y/o H.265) se prepara un clip por
    resolución —720p, 1080p y 4K— desde la lista de vídeos de prueba de ESE
    codec. Los dos se comportan igual: se descargan y se cortan a 30 s, y cada
    muestra queda etiquetada con su codec de origen.

    Por defecto vuelve en seguida y trabaja en un hilo (descargar el 4K de
    H.265 son ~150 MB): el avance se consulta con `bench_preparing()`.
    Con `wait=True` lo hace todo antes de volver (lo usan las pruebas).
    """
    presets = {p["full"]: p for p in load_presets()}
    if preset not in presets:
        raise ValueError(_T("perfil desconocido", "unknown profile"))
    pedidos = [c for c in (codecs or ["h264"]) if c in BENCH_CODECS] or ["h264"]
    worker = worker or LOCAL_WORKER
    _bench_plan(pedidos)             # valida que haya vídeos, aquí y no en el hilo
    # dos pruebas a la vez se pisaban: la segunda borraba los trabajos de la
    # primera, incluso el que estaba convirtiendo, y se quedaba un HandBrake
    # huérfano. Se rechaza la segunda con un mensaje claro.
    prep = _BENCH_PREP["v"] or {}
    if prep and not prep.get("finished"):
        raise ValueError(_T("ya hay una prueba de velocidad en marcha; espera a que acabe",
                        "a speed test is already running; wait for it to finish"))
    conn = db.connect()
    try:
        en_curso = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE kind = 'bench' AND status IN ('running','queued')"
            " AND COALESCE(worker, ?) = ?", (LOCAL_WORKER, worker)).fetchone()[0]
    finally:
        conn.close()
    if en_curso:
        raise ValueError(_T("ya hay una prueba en la cola para esa máquina; "
                            "espera a que termine o cancélala",
                            "this machine already has a test queued; "
                            "wait for it to finish or cancel it"))

    if wait:
        _prep(worker=worker, preset=preset, phase="start", index=0, total=0,
              bytes=0, size=0, error=None, finished=False, started=time.time())
        try:
            return _bench_run(worker, preset, pedidos)
        finally:
            _BENCH_PREP["v"] = None
    _prep(worker=worker, preset=preset, phase="start", index=0, total=0, bytes=0,
          size=0, error=None, finished=False, started=time.time())
    threading.Thread(target=_bench_lanzar, args=(worker, preset, pedidos),
                     daemon=True, name="bench-prep").start()
    return []


def _bench_label_of(name):
    """'Prueba de velocidad 1080p (Sintel…)' → '1080p'."""
    m = re.search(r"(720p|1080p|4K)", name or "")
    return m.group(1) if m else (name or "?")


def bench_status():
    """Estado (y resultado) de las pruebas de velocidad en curso o últimas."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT * FROM jobs WHERE kind = 'bench' ORDER BY id").fetchall()
        out = []
        for r in rows:
            j = dict(r)
            st = conn.execute("SELECT * FROM stats WHERE job_id = ?", (j["id"],)).fetchone()
            item = {"id": j["id"], "name": j["name"], "status": j["status"],
                    "worker": j.get("worker"), "progress": j.get("progress"),
                    "label": _bench_label_of(j["name"]),
                    # codec de origen de esta prueba (el nombre lo dice)
                    "codec": "h265" if "H.265" in (j["name"] or "") else "h264"}
            if j["status"] in ("queued", "running"):
                w = j.get("worker") or LOCAL_WORKER
                seen = conn.execute("SELECT last_seen FROM workers WHERE name = ?", (w,)).fetchone()
                # el propio servidor está en línea por definición: si contesta
                # la API, la máquina existe (no tiene latido en workers)
                item["online"] = (w == LOCAL_WORKER) or bool(
                    seen and time.time() - (seen["last_seen"] or 0) < 90)
                item["queue_ahead"] = conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE COALESCE(worker, ?) = ? AND status <> 'done'"
                    " AND status <> 'error' AND status <> 'canceled' AND status <> 'running'"
                    " AND (COALESCE(priority, id), id) < (COALESCE(?, id), ?)",
                    (LOCAL_WORKER, w, j.get("priority"), j["id"])).fetchone()[0]
                item["running_now"] = conn.execute(
                    "SELECT COUNT(*) FROM jobs WHERE COALESCE(worker, ?) = ? AND status = 'running'",
                    (LOCAL_WORKER, w)).fetchone()[0]
            if st and st["seconds"]:
                item["speed"] = round(st["duration"] / st["seconds"], 2) if st["duration"] else None
                item["ratio"] = round(st["out_size"] / st["in_size"], 3) if (st["out_size"] and st["in_size"]) else None
                item["width"], item["height"] = st["width"], st["height"]
                item["out_size"], item["in_size"] = st["out_size"], st["in_size"]
                if st["duration"] and st["seconds"] and st["width"] and st["height"]:
                    fps = (st["fps"] or 24)
                    # fotogramas por segundo que se convierten a ESA resolución
                    item["fps"] = round(st["duration"] * fps / st["seconds"], 1)
                    item["fps1080"] = round(item["fps"] * (st["width"] * st["height"]) / (1920 * 1080), 1)
                    item["resolution"] = f'{st["width"]}x{st["height"]}' 
            out.append(item)
    finally:
        conn.close()
    return out


def _probe_stream(path):
    """(ancho, alto, fps, codec) del primer stream de vídeo.

    El codec sale normalizado (h264/h265/av1…) con el mismo mapa que usa el
    escáner, y es lo que permite que una prueba de velocidad cuente para su
    codec de origen. Si falla: (None, None, None, None).
    """
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height,r_frame_rate,codec_name",
                            "-of", "default=nw=1", path],
                           capture_output=True, text=True, timeout=60)
        vals = dict(ln.split("=", 1) for ln in r.stdout.strip().splitlines() if "=" in ln)
        w = int(vals.get("width") or 0) or None
        h = int(vals.get("height") or 0) or None
        num, _, den = (vals.get("r_frame_rate") or "24/1").partition("/")
        fps = float(num) / float(den or 1) if num else 24.0
        crudo = (vals.get("codec_name") or "").strip().lower()
        codec = scanner.CODEC_MAP.get(crudo, crudo) or None
        return w, h, fps, codec
    except Exception:  # noqa: BLE001
        return None, None, None, None


def _probe_duration(path):
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", path],
                           capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip())
    except Exception:  # noqa: BLE001
        return None


def _file_info(conn, path):
    try:
        r = conn.execute("SELECT vcodec, duration, size, width, height, fps FROM files WHERE path = ?",
                         (path,)).fetchone()
        return dict(r) if r else {}
    except Exception:  # noqa: BLE001
        return {}


def _kill_later(pid, seconds=8):
    """Si tras pedirle a HandBrake que pare sigue vivo, se le mata sin miramientos."""
    time.sleep(seconds)
    if _pid_alive(pid):
        _signal_group(pid, signal.SIGKILL)


def cancel(job_id, _again=False):
    if job_id < 0:                      # prueba que se está preparando
        if _prep_drop(job_id):
            return True
        with _lock:                     # justo acaba de pasar a la cola
            job_id = _prep_jobs.get(job_id)
        if not job_id:
            return False
    if _repeat_drop(job_id):
        return True                     # prueba que se iba a repetir: se queda como estaba
    # Cancelar una prueba cancela también su fragmento de escena movida.
    conn0 = db.connect()
    try:
        for h in conn0.execute(
                "SELECT id FROM jobs WHERE kind = 'test' AND parent_test = ?"
                " AND status IN ('queued','running')", (job_id,)).fetchall():
            cancel(h["id"])
    finally:
        conn0.close()
    with _lock:
        st = _local.get(job_id)
        if st and st.get("pid"):
            st["stop"] = True
            try:
                open(_cancel_flag(job_id), "w").close()
            except OSError:
                pass
            pid = st["pid"]
            if st.get("suspended"):
                _signal_group(pid, signal.SIGCONT)  # un proceso parado no recibe SIGTERM
            _signal_group(pid, signal.SIGTERM)
            threading.Thread(target=_kill_later, args=(pid,), daemon=True,
                             name="cancel-kill").start()
            return True
    conn = db.connect()
    row = conn.execute("SELECT status, COALESCE(worker, ?) AS worker FROM jobs WHERE id = ?",
                       (LOCAL_WORKER, job_id)).fetchone()
    if row and row["status"] == "running" and row["worker"] != LOCAL_WORKER:
        # la otra máquina lo verá en su siguiente latido (cada ~3 s)
        _update(conn, job_id, cancel_requested=1,
                message=f"cancelando en {row['worker']}…")
        conn.close()
        return True
    if row and row["status"] == "queued":
        hecho = _update_if(conn, job_id, "queued", status="canceled", finished=time.time(),
                           message="cancelado antes de empezar")
        if hecho:
            clip = conn.execute("SELECT test_src FROM jobs WHERE id = ?", (job_id,)).fetchone()
            conn.close()
            if clip and clip["test_src"]:
                _rm_file(clip["test_src"])
            return True
        conn.close()
        # justo acaba de arrancar (aquí o en un agente): se cancela como tal
        return False if _again else cancel(job_id, _again=True)
    conn.close()
    return False


def can_retry(job):
    """Fallido, cancelado o terminado «a revisar» (la verificación no salió
    bien: duración cortada, sin audio…) y sin sustituir."""
    if (job.get("kind") or "") in ("bench", "test"):
        return False                    # las pruebas se lanzan de nuevo, no se reintentan
    st = job.get("status")
    if st in ("error", "canceled"):
        return True
    return st == "done" and job.get("verify_ok") != 1 and not job.get("replaced")


def retry(job_id):
    conn = db.connect()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row or not can_retry(dict(row)):
        conn.close()
        return False
    job = dict(row)
    # lo que dejó el intento anterior (la conversión mala, o el trozo de una
    # que falló o se cortó) se borra: si no, la nueva saldría como «(1)» al
    # lado y lo viejo quedaría sin trabajo que lo recuerde. Solo dentro de la
    # carpeta de salida.
    vieja = output_file(job)
    if vieja:
        try:
            os.remove(vieja)
        except OSError:
            pass
    # interrupted a 0: el tope de cortes seguidos es para este intento, no para
    # la vida entera del trabajo (si no, un reintento tras 2 cortes caía al 3.º)
    _update(conn, job_id, status="queued", progress=0.0, message=None, log=None,
            started=None, finished=None, eta=None, fps=None, out_path=None,
            out_size=None, verify=None, verify_ok=None, ssim=None, ssim_at=None,
            ssim_requested=0, tg_msg_id=None, cancel_requested=0, pause_requested=0,
            pause_manual=0, pause_auto=0, pause_since=None, paused_sec=0,
            requeue_after_jf=0, interrupted=0, finish_rc=None)
    conn.close()
    start_worker()
    return True


def output_file(job):
    """Fichero convertido de un trabajo, si su copia sigue en la carpeta de salida.

    None cuando no hay ruta, cuando apunta fuera de OUTPUT_ROOT (nunca se borra
    nada de la biblioteca) o cuando ya no está (sustituido, borrado a mano…).
    """
    out = (job.get("out_path") or "").strip()
    if not out:
        return None
    root = os.path.realpath(OUTPUT_ROOT)
    real = os.path.realpath(out)
    if not real.startswith(root + os.sep):
        return None
    return real if os.path.isfile(real) else None


def playable_file(job):
    """Fichero que se puede reproducir de un trabajo terminado.

    Si ya se sustituyó el original, la conversión vive en la biblioteca; si no,
    en la carpeta de salida. Solo se devuelven rutas dentro de la biblioteca o
    de la salida.
    """
    out = (job.get("out_path") or "").strip()
    if job.get("replaced") and out:
        src = (job.get("path") or "").strip()
        if src:
            # el mismo cálculo que al sustituir (extensión nueva o nombre
            # cambiado desde la cola), pero sobre el montaje de lectura
            dest = _replace_dest(job, src)
            real = os.path.realpath(dest)
            root = os.path.realpath(LIBRARY_ROOT)
            if real.startswith(root + os.sep) and os.path.isfile(real):
                return real
    return output_file(job)


# ------------------------------------------------ audio para «Ver vídeo»
# Los navegadores no decodifican AC3, E-AC3, DTS ni TrueHD (y con varias
# pistas eligen la primera que entienden). Para oír cualquier pista, el
# servidor la pasa al vuelo a AAC estéreo y la web la reproduce junto al vídeo.
BROWSER_AUDIO = {"aac", "opus", "mp3", "flac", "vorbis"}


def video_audio_tracks(job):
    """Pistas de audio del vídeo de un trabajo terminado, para el reproductor."""
    f = playable_file(job)
    if not f:
        return None
    pistas = _audio_tracks(f) or []
    return [{"n": t["n"], "lang": t["lang"], "codec": t["codec"], "channels": t["channels"],
             "title": t.get("title") or "", "browser": t["codec"] in BROWSER_AUDIO}
            for t in pistas]


def video_codec(path):
    """Códec de la primera pista de vídeo (av1, hevc, h264…) o "" si no se sabe."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                           capture_output=True, text=True, timeout=30)
        return (r.stdout or "").strip().splitlines()[0].lower() if r.stdout.strip() else ""
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return ""


# ------------------------------------------------ copia MP4 para Safari
# Safari no abre MKV. Para verlo ahí, el servidor hace una vez una copia en
# MP4 con el vídeo tal cual (sin recodificar: es casi solo leer y escribir) y
# todas las pistas de audio en AAC estéreo, y la sirve con Range. Se guardan las
# últimas que quepan en PREVIEW_BYTES (y siempre las PREVIEW_KEEP últimas, por
# grandes que sean); se rehace si el fichero cambia.
PREVIEW_DIR = os.environ.get("PREVIEW_DIR") or os.path.join(
    os.path.dirname(db.DB_PATH) or "/data", "preview")
PREVIEW_KEEP = 3
PREVIEW_BYTES = 2 * 1024 ** 3    # con un tope por número, las pruebas se borraban entre sí
PREVIEW_TTL = 12 * 3600          # segundos: después se borra aunque no haya más
_compat = {}
_compat_lock = threading.Lock()


def compat_file(job):
    """Ruta de la copia MP4 de un trabajo (exista o no), o None si no hay vídeo."""
    src = playable_file(job)
    if not src:
        return None, None
    try:
        st = os.stat(src)
    except OSError:
        return None, None
    return src, os.path.join(PREVIEW_DIR, f"{int(job['id'])}-{int(st.st_mtime)}-{st.st_size}.mp4")


def compat_cmd(src, dst, vcodec=""):
    """ffmpeg para la copia MP4: vídeo copiado, audio en AAC estéreo, progreso por stdout."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src,
           "-map", "0:v:0", "-map", "0:a?", "-c:v", "copy"]
    if vcodec in ("hevc", "h265"):
        cmd += ["-tag:v", "hvc1"]          # Safari solo acepta HEVC en MP4 con esta etiqueta
    cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-sn", "-dn", "-map_chapters", "-1",
            "-progress", "pipe:1", "-nostats", "-f", "mp4", dst]
    return cmd


def compat_status(job):
    """{"state": none|running|done|error, "pct", "error"} de la copia MP4."""
    src, dst = compat_file(job)
    if not dst:
        return {"state": "error", "pct": 0, "error": _T("el vídeo convertido ya no está",
                                                        "the converted video is gone")}
    if os.path.exists(dst):
        return {"state": "done", "pct": 100, "error": None}
    with _compat_lock:
        st = dict(_compat.get(dst) or {})
    if not st:
        return {"state": "none", "pct": 0, "error": None}
    return {"state": st["state"], "pct": st.get("pct", 0), "error": st.get("error")}


def compat_start(job):
    """Empieza (si hace falta) la copia MP4 y devuelve su estado."""
    _compat_cleanup()
    src, dst = compat_file(job)
    if not dst:
        return compat_status(job)
    if os.path.exists(dst):
        compat_touch(dst)
        return compat_status(job)
    with _compat_lock:
        cur = _compat.get(dst)
        if cur and cur["state"] == "running":
            return compat_status(job)
        _compat[dst] = {"state": "running", "pct": 0, "error": None}
    dur = float(job.get("duration") or 0) or None
    threading.Thread(target=_compat_run, args=(src, dst, dur), daemon=True,
                     name="compat-mp4").start()
    return compat_status(job)


def compat_busy():
    """¿Se está preparando ahora alguna copia para verla?"""
    with _compat_lock:
        return any(st.get("state") == "running" for st in _compat.values())


def _compat_set(dst, **kw):
    with _compat_lock:
        _compat.setdefault(dst, {}).update(kw)


def _compat_run(src, dst, dur):
    tmp = dst + ".part"
    try:
        os.makedirs(PREVIEW_DIR, exist_ok=True)
        if not dur:
            try:
                r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", src], capture_output=True, text=True, timeout=60)
                dur = float((r.stdout or "0").strip() or 0) or None
            except (OSError, subprocess.TimeoutExpired, ValueError):
                dur = None
        proc = subprocess.Popen(compat_cmd(src, tmp, video_codec(src)),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        # stderr se lee en paralelo: si ffmpeg escribiera más de un buffer de
        # tubería mientras solo leemos stdout, se quedaría bloqueado.
        err_parte = []

        def _drenar():
            if proc.stderr is None:
                return
            try:
                err_parte.append(proc.stderr.read())
            except (OSError, ValueError):
                pass

        hilo_err = threading.Thread(target=_drenar, args=(), daemon=True, name="compat-mp4-err")
        hilo_err.start()
        for linea in proc.stdout:
            if linea.startswith("out_time_us=") and dur:
                try:
                    hecho = int(linea.split("=", 1)[1]) / 1e6
                except ValueError:
                    continue
                _compat_set(dst, pct=round(max(0.0, min(99.0, hecho * 100 / dur)), 1))
        rc = proc.wait()
        hilo_err.join(timeout=5)
        err = err_parte[0] if err_parte else ""
        if rc != 0 or not os.path.exists(tmp):
            raise RuntimeError((err or f"ffmpeg rc={rc}").strip().splitlines()[-1][:200]
                               if (err or "").strip() else f"ffmpeg rc={rc}")
        os.replace(tmp, dst)
        _compat_set(dst, state="done", pct=100)
        _compat_cleanup()
    except Exception as e:  # noqa: BLE001
        try:
            os.unlink(tmp)
        except OSError:
            pass
        _compat_set(dst, state="error", error=str(e)[:200])


def compat_touch(ruta):
    """Apunta que la copia se está viendo, para que no caduque ni la borre otra.
    Solo cambia la hora de acceso: con la de modificación cambiaría su ETag y el
    navegador dejaría de pedir los trozos que le faltan."""
    try:
        os.utime(ruta, (time.time(), os.stat(ruta).st_mtime))
    except OSError:
        pass


def _compat_cleanup(startup=False):
    """Borra copias sin usar en PREVIEW_TTL, las más antiguas si entre todas
    pasan de PREVIEW_BYTES (dejando siempre PREVIEW_KEEP) y, al arrancar, los «.part» de una preparación que se cortó a medias."""
    try:
        nombres = os.listdir(PREVIEW_DIR)
    except OSError:
        return
    ahora = time.time()
    with _compat_lock:
        en_marcha = {d + ".part" for d, st in _compat.items() if st.get("state") == "running"}
    for f in nombres:
        ruta = os.path.join(PREVIEW_DIR, f)
        if f.endswith(".part") and (startup or ruta not in en_marcha):
            _rm_quiet(ruta)
    vivos = []                       # (último uso, tamaño, ruta)
    for f in nombres:
        ruta = os.path.join(PREVIEW_DIR, f)
        if not f.endswith(".mp4"):
            continue
        try:
            st = os.stat(ruta)
        except OSError:
            continue
        uso = max(st.st_atime, st.st_mtime)
        if ahora - uso > PREVIEW_TTL:
            _rm_quiet(ruta)
            _compat_pop(ruta)
        else:
            vivos.append((uso, st.st_size, ruta))
    total = 0
    for i, (_uso, peso, ruta) in enumerate(sorted(vivos, reverse=True)):
        total += peso
        if i >= PREVIEW_KEEP and total > PREVIEW_BYTES:
            _rm_quiet(ruta)
            _compat_pop(ruta)


def _compat_pop(ruta):
    """Olvida el estado de una copia que ya no está (si no está en marcha)."""
    with _compat_lock:
        st = _compat.get(ruta)
        if st and st.get("state") != "running":
            _compat.pop(ruta, None)


def compat_forget(job_id):
    """Borra las copias de un trabajo (se quitó, se borró o se sustituyó)."""
    try:
        nombres = os.listdir(PREVIEW_DIR)
    except OSError:
        return
    pref = f"{int(job_id)}-"
    for f in nombres:
        if f.startswith(pref) and f.endswith(".mp4"):
            ruta = os.path.join(PREVIEW_DIR, f)
            _rm_quiet(ruta)
            _compat_pop(ruta)


def _rm_quiet(ruta):
    try:
        os.unlink(ruta)
    except OSError:
        pass


def audio_preview_cmd(path, n, start=0.0):
    """ffmpeg que saca la pista de audio n (1-based) desde `start` en AAC estéreo."""
    return ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, float(start)):.3f}",
            "-i", path, "-map", f"0:a:{int(n) - 1}", "-vn", "-sn", "-dn",
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-f", "adts", "pipe:1"]


def _remove_output(job):
    """Borra la conversión descartada. Devuelve (ruta borrada, error)."""
    f = output_file(job)
    if not f:
        return None, None
    try:
        os.remove(f)
    except OSError as e:
        return None, f"{os.path.basename(f)}: {e.strerror or e}"
    # HandBrake creó la carpeta (Peliculas/2001/): se dejan limpias las que
    # quedan vacías, como al deshacer una sustitución
    root = os.path.realpath(OUTPUT_ROOT)
    d = os.path.dirname(f)
    while d != root and d.startswith(root + os.sep):
        try:
            os.rmdir(d)
        except OSError:
            break
        d = os.path.dirname(d)
    return f, None


def _removable(conn, jid):
    """Fila del trabajo que se puede quitar, o (None, motivo)."""
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
    if not row:
        return None, {"id": jid, "error": _T("no existe", "does not exist")}
    if row["status"] in ("queued", "running"):
        return None, {"id": jid, "name": row["name"],
                      "error": _T("está en cola o convirtiendo", "queued or encoding")}
    if _in_batch(jid):
        return None, {"id": jid, "name": row["name"],
                      "error": _T("está en la sustitución en curso: espera a que termine o párala",
                                  "it is part of the running replacement: wait for it or stop it")}
    return dict(row), None


def remove_preview(ids):
    """Qué se borraría al quitar esos trabajos. No toca nada.

    Devuelve (ficheros, omitidos): una entrada por conversión que desaparecería
    de la carpeta de salida.
    """
    conn = db.connect()
    files, skipped = [], []
    try:
        for jid in [int(i) for i in ids]:
            job, err = _removable(conn, jid)
            if err:
                skipped.append(err)
                continue
            f = output_file(job)
            if f:
                files.append({"id": job["id"], "name": job["name"], "file": f,
                              "rel": os.path.relpath(f, os.path.realpath(OUTPUT_ROOT)),
                              "size": job.get("out_size")})
    finally:
        conn.close()
    return files, skipped


def delete(job_id, keep_output=False):
    """Quita un trabajo terminado y borra su conversión si sigue en la salida.

    Con keep_output=True solo se quita de la cola: la conversión se queda en la
    carpeta de salida tal cual.

    Devuelve (quitado, ruta borrada, error). Si el fichero no se puede borrar no
    se quita la fila: el trabajo se quedaría huérfano sin forma de encontrarlo.
    """
    conn = db.connect()
    try:
        job, err = _removable(conn, job_id)
        if err:
            return False, None, err["error"]
        f, ferr = (None, None) if keep_output else _remove_output(job)
        if ferr:
            return False, None, ferr
        if (job.get("kind") or "") == "test" and not job.get("tune_id"):
            clip = job.get("test_src")
            if clip and os.path.exists(clip):
                try:
                    os.remove(clip)
                except OSError as e:
                    return False, f, f"{os.path.basename(clip)}: {e.strerror or e}"
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        conn.commit()
        compat_forget(job_id)
        return True, f, None
    finally:
        conn.close()


def delete_many(ids, keep_output=False):
    """Quita varios trabajos terminados y borra sus conversiones.

    Con keep_output=True solo se quitan de la cola y no se borra ningún fichero.
    Devuelve (quitados, omitidos, ficheros borrados).
    """
    conn = db.connect()
    deleted, skipped, files = [], [], []
    try:
        for jid in [int(i) for i in ids]:
            job, err = _removable(conn, jid)
            if err:
                skipped.append(err)
                continue
            f, ferr = (None, None) if keep_output else _remove_output(job)
            if ferr:
                skipped.append({"id": jid, "name": job["name"], "error": ferr})
                continue
            if (job.get("kind") or "") == "test":
                clip = job.get("test_src")
                if clip and os.path.exists(clip):
                    try:
                        os.remove(clip)
                    except OSError as e:
                        skipped.append({"id": jid, "name": job["name"],
                                        "error": f"{os.path.basename(clip)}: {e.strerror or e}"})
                        continue
            conn.execute("DELETE FROM jobs WHERE id = ?", (jid,))
            compat_forget(jid)
            deleted.append(jid)
            if f:
                files.append(f)
        conn.commit()
    finally:
        conn.close()
    return deleted, skipped, files


def prune_finished():
    """Borra trabajos terminados más antiguos que retention_days (0 = nunca)."""
    try:
        days = int(cfg.get("retention_days") or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        return 0
    cut = time.time() - days * 86400
    conn = db.connect()
    try:
        # solo los que sustituyeron el original: el resto (errores, cancelados y
        # conversiones sin sustituir) se conservan siempre
        ids = [r["id"] for r in conn.execute(
            "SELECT * FROM jobs WHERE COALESCE(replaced, 0) = 1"
            " AND COALESCE(replaced_at, finished, created, 0) < ?", (cut,))
            # mientras haya copia en disco la fila se queda: es la que dice de
            # quién es y la que permite verla en Ajustes y purgarla más adelante
            if not _saved_original(dict(r))]
        conn.executemany("DELETE FROM jobs WHERE id = ?", [(i,) for i in ids])
        conn.commit()
        return len(ids)
    finally:
        conn.close()


def current():
    ids = local_running()
    return {"job_id": ids[0] if ids else None, "job_ids": ids}


_jf_cache = {"t": 0.0, "busy": False, "why": None, "method": None, "sessions": None}


def jellyfin_state(max_age=8.0):
    now = time.time()
    if now - _jf_cache["t"] > max_age:
        st = _evaluate_jellyfin()
        _jf_cache.update(t=now, busy=st["busy"], why=st["why"],
                         method=st["method"], sessions=st["sessions"])
    return _jf_cache


# ------------------------------------------------------------ pausa general
# «Pausar cola»: no se empieza nada nuevo en ninguna máquina, tampoco pruebas.
# Se guarda en la base para que, al actualizar y reiniciar, nada arranque hasta
# reanudar.
#   drain:  lo que está en marcha termina (lo seguro antes de actualizar)
#   freeze: además se congela lo que está en marcha (se reanuda donde iba,
#           pero se pierde si se reinicia el contenedor mientras tanto)
HOLD_KEY = "queue_hold"


def queue_hold():
    """{mode, since, frozen: [ids]} o None si la cola no está en pausa."""
    try:
        conn = db.connect()
        try:
            raw = db.get_meta(conn, HOLD_KEY)
        finally:
            conn.close()
        data = json.loads(raw) if raw else None
        return data if isinstance(data, dict) and data.get("mode") else None
    except Exception:  # noqa: BLE001
        return None


def _save_hold(data):
    conn = db.connect()
    try:
        db.set_meta(conn, HOLD_KEY, json.dumps(data) if data else "")
        conn.commit()
    finally:
        conn.close()


def hold_queue(mode="drain"):
    """Pausa toda la cola. Devuelve el estado guardado."""
    if mode not in ("drain", "freeze"):
        raise ValueError(_T("modo de pausa desconocido", "unknown pause mode"))
    prev = queue_hold() or {}
    frozen = list(prev.get("frozen") or [])
    if mode == "freeze":
        conn = db.connect()
        try:
            # lo que un agente tiene en pausa por una prueba también se congela:
            # si no, se reanudaría al terminar la prueba con la cola en pausa
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM jobs WHERE status='running'"
                " AND (COALESCE(pause_requested,0)=0 OR COALESCE(pause_test,0)=1)"
                " ORDER BY id")]
        finally:
            conn.close()
        for jid in ids:
            ok, _err = pause(jid)
            if ok and jid not in frozen:
                frozen.append(jid)          # solo se reanudan luego los que paró esto
    data = {"mode": mode, "since": prev.get("since") or time.time(), "frozen": frozen}
    _save_hold(data)
    return data


def release_queue():
    """Quita la pausa general y reanuda lo que está en pausa: lo que congeló
    ella y también lo pausado a mano (es lo que se espera de «Reanudar cola»).
    Lo pausado por Jellyfin/Plex no se toca: se reanuda solo al terminar."""
    data = queue_hold() or {}
    _save_hold(None)
    reanudados, esperando, fallidos = 0, 0, []
    conn = db.connect()
    try:
        a_mano = [r["id"] for r in conn.execute(
            "SELECT id FROM jobs WHERE status = 'running' AND COALESCE(pause_manual, 0) = 1")]
    finally:
        conn.close()
    for jid in list(dict.fromkeys(list(data.get("frozen") or []) + a_mano)):
        # lo que terminó, se canceló o falló mientras estaba congelado no es un
        # fallo al reanudar: simplemente ya no está en marcha
        conn = db.connect()
        try:
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (jid,)).fetchone()
        finally:
            conn.close()
        if not row or row["status"] != "running":
            continue
        ok, err = resume(jid)
        if ok:
            reanudados += 1
        elif _pause_to_auto(jid):
            # no se puede ahora (Jellyfin/Plex transcodifica): deja de ser una
            # pausa a mano y se reanuda sola cuando terminen. Antes se quedaba
            # pausado para siempre, sin la pausa general y sin nadie que lo soltara.
            esperando += 1
        else:
            fallidos.append(jid)
    # si se congeló una prueba a medias, la conversión que ella pausaba la espera
    conn = db.connect()
    try:
        con_prueba = [r[0] for r in conn.execute(
            "SELECT DISTINCT COALESCE(worker, ?) FROM jobs"
            " WHERE status = 'running' AND kind = 'test'", (LOCAL_WORKER,))]
    finally:
        conn.close()
    for w in con_prueba:
        _pause_for_test(w)
    start_worker()
    return {"resumed": reanudados, "waiting": esperando, "failed": fallidos}


def _pause_to_auto(job_id):
    """Convierte la pausa a mano de un trabajo en pausa automática (la de
    Jellyfin/Plex), si de verdad están transcodificando. Devuelve si lo hizo."""
    try:
        if not (jf_pause() and jellyfin_state(2)["busy"]):
            return False
    except Exception:  # noqa: BLE001
        return False
    conn = db.connect()
    try:
        row = conn.execute("SELECT status, worker FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row or row["status"] != "running":
            return False
        if (row["worker"] or LOCAL_WORKER) == LOCAL_WORKER:
            _lset(job_id, manual=False)             # el vigilante la suelta al acabar
        _update(conn, job_id, pause_manual=0, pause_auto=1,
                message=f"⏸ pausado: {media_names()} transcodificando; se reanuda solo")
        return True
    finally:
        conn.close()


def status():
    hold = queue_hold()
    with _lock:
        ids = sorted(_local)
        pausados = sorted(j for j, x in _local.items() if x.get("suspended"))
        # el cartel general: lo que diga el reparto (Jellyfin antes de
        # arrancar) o, si TODO lo de este servidor está congelado, el
        # motivo; con parte convirtiendo no hay «en pausa» general
        cartel = _state.get("paused")
        if not cartel and ids and len(pausados) == len(ids):
            cartel = next((x.get("paused") for x in _local.values() if x.get("paused")), None)
        a_mano = bool(pausados) and all(_local[j].get("manual") for j in pausados)
        # «se reanuda sola» solo si nada de lo parado lo paró el usuario
        sola = bool(cartel) and not hold and not any(_local[j].get("manual") for j in pausados)
    with _lock:
        st = {
            "job_id": ids[0] if ids else None,       # compatibilidad: el primero
            "job_ids": ids,                          # todos los de este servidor
            "local_paused": pausados,                # los congelados
            "paused": cartel,
            "paused_auto": sola,
            "ssim_running": bool(_state.get("ssim_running")),
            "jellyfin_pause": jf_pause(),
            "jellyfin_pause_audio": jf_pause_audio(),
            "jellyfin_stop": jf_action(),
            "suspended": bool(pausados),
            "pause_manual": a_mano,
            "jellyfin_api": bool(jf_url() and jf_key()),
            "emby_api": bool(emby_url() and emby_key()),
            "plex_api": bool(px_url() and px_token()),
            "media_names": media_names(),
            "library_root": LIBRARY_ROOT,      # ejemplo en Ajustes → rutas de Jellyfin/Plex
            "pause_nodes": pause_nodes(),
            "keep_originals": keep_originals(),
            "originals_keep_days": originals_keep_days(),
            "originals_problem": originals_problem(),   # la web lo explica en vez de sustituir
            # cuántas a la vez por máquina: el resumen de tiempo que queda lo calcula la web
            "worker_slots": str(cfg.get("worker_slots") or ""),
            # solo si hay bot Y chat: nunca el token, que no salga al navegador
            "notify": bool(tg_token() and tg_chat()),
        }
        rep = _state.get("replacing")
        st["replace"] = dict(rep) if isinstance(rep, dict) else None
    st["hold"] = hold
    if jf_pause() or jf_url() or emby_url() or px_url():
        cache = jellyfin_state()
        st["jellyfin_transcoding"] = cache["busy"]
        st["jellyfin_why"] = cache["why"]
        st["jellyfin_method"] = cache["method"]
        st["sessions"] = cache["sessions"]
    return st


# Sin datos medidos: AV1 comprime más que H.265 y es más lento de codificar
def _record_stat(conn, job):
    """Guarda una muestra de una conversión terminada (sobrevive al historial)."""
    try:
        job = dict(job)          # sqlite3.Row no tiene .get()
        # los tiempos se leen de la base: cuando el trabajo sale de claim, la
        # fila se leyó antes de escribir "started" y llegaría vacío (y sin
        # segundos no hay velocidad ni estimaciones)
        fila = conn.execute("SELECT started, finished FROM jobs WHERE id = ?",
                            (job["id"],)).fetchone()
        if fila:
            job["started"] = fila["started"] or job.get("started")
            job["finished"] = fila["finished"] or job.get("finished")
        target = _preset_target(job["preset_full"] or "")
        src = w = h = f = None
        row = conn.execute("SELECT vcodec, width, height, fps FROM files WHERE path = ?",
                           (job["path"],)).fetchone()
        if row:
            src, w, h, f = row["vcodec"], row["width"], row["height"], row["fps"]
        else:
            # el vídeo de prueba no está en la biblioteca: se mira al vuelo
            # (también el codec, para que la prueba cuente para su origen)
            w, h, f, src = _probe_stream(job["path"])
        # resolución del original y, si el perfil recorta, la de salida
        in_w, in_h = w, h
        cap_w, cap_h = _preset_size(job["preset_full"] or "")
        if cap_w or cap_h:
            ow, oh, of, _oc = _probe_stream(job.get("out_path") or "")
            if ow and oh:
                w, h, f = ow, oh, (of or f)
        seconds = (job["finished"] - job["started"]) if job.get("started") and job.get("finished") else None
        conn.execute(
            "INSERT OR REPLACE INTO stats"
            " (job_id, preset_full, preset_name, src, target, in_size, out_size, duration, seconds,"
            " finished, worker, width, height, fps, label, in_width, in_height)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job["id"], job["preset_full"] or "", (job["preset_full"] or "").split("/")[-1],
             src, target, job.get("size"), job.get("out_size"), job.get("duration"),
             seconds, job.get("finished") or time.time(), job.get("worker") or "local",
             w, h, f, job.get("label"), in_w, in_h),
        )
        conn.commit()
    except Exception:  # noqa: BLE001
        pass


def backfill_stats(conn=None):
    """Rellena `stats` con los trabajos terminados que aún no estén dentro."""
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute(
            "SELECT id, path, preset_full, size, out_size, duration, started, finished, worker FROM jobs"
            " WHERE status = 'done' AND out_size IS NOT NULL"
            " AND COALESCE(kind, '') NOT IN ('bench', 'test')"
            " AND id NOT IN (SELECT job_id FROM stats)").fetchall()
        for r in rows:
            _record_stat(conn, r)
        return len(rows)
    except Exception:  # noqa: BLE001
        return 0
    finally:
        if own:
            conn.close()


# píxeles por segundo de referencia: 1080p a 24 fps
REF_PX = 1920.0 * 1080.0 * 24.0


def _preset_target(preset_full):
    """Codec de salida del perfil, por su codificador (no por su nombre).

    Antes se miraba el *nombre* del perfil: «AV1 Pelis» caía en av1 por
    casualidad, pero «prueba grafica» (que codifica con nvenc_av1) se quedaba
    en NULL y su muestra no contaba para ninguna estimación.
    """
    try:
        for p in load_presets():
            if p["full"] == (preset_full or ""):
                t = _encoder_codec(p.get("encoder") or "")
                if t:
                    return t
    except Exception:  # noqa: BLE001
        pass
    return _encoder_codec(preset_full or "")


def _preset_size(preset_full):
    """(ancho, alto) que impone el perfil, o (None, None) si no recorta."""
    try:
        for p in load_presets():
            if p["full"] == (preset_full or ""):
                return p.get("width"), p.get("height")
    except Exception:  # noqa: BLE001
        pass
    return None, None


def _out_px(preset_full, w, h, fps):
    """Píxeles por segundo que se CODIFICAN: el perfil puede bajar la resolución."""
    cap_w, cap_h = _preset_size(preset_full)
    if cap_w and w:
        w = min(float(w), float(cap_w))
    if cap_h and h:
        h = min(float(h), float(cap_h))
    return _px_rate(w, h, fps)


def _px_rate(w, h, fps):
    """Píxeles por segundo de una fuente (1080p24 si no se sabe)."""
    try:
        w, h = float(w or 0), float(h or 0)
    except (TypeError, ValueError):
        return REF_PX
    if not (w and h):
        return REF_PX
    return w * h * float(fps or 24)


def estimates(conn, target="av1", preset=None, worker=None, px=None):
    """Velocidad y ratio de tamaño medidos.

    La velocidad depende sobre todo de la máquina: se usan las muestras de ese
    worker. El ratio depende de los ajustes de codificación: se usan las del
    perfil. Cada uno cae a las globales si no tiene muestras suficientes.
    """
    target = "hevc" if str(target).lower() in ("hevc", "h265") else "av1"
    try:
        rows = conn.execute(
            "SELECT preset_full, worker, in_size, out_size, duration, seconds, width, height, fps, src"
            " FROM stats WHERE target = ?", (target,)).fetchall()
    except Exception:  # noqa: BLE001
        rows = []

    def agg(rs):
        px = si = so = seg = 0.0
        for r in rs:
            if r["in_size"] and r["out_size"]:
                si += r["in_size"]
                so += r["out_size"]
            if r["duration"] and r["seconds"] and r["seconds"] > 0:
                px += _px_rate(r["width"], r["height"], r["fps"]) * r["duration"]
                seg += r["seconds"]
        # píxeles por segundo que esta máquina/perfil es capaz de convertir
        return (px / seg if seg else None,
                float(so) / float(si) if si and so else None, len(rs))

    plain = [dict(r) for r in rows]
    speed_rows = [r for r in plain if worker and (r["worker"] or "local") == worker]
    if not speed_rows:                      # con una sola muestra ya se estima
        speed_rows = plain
    # la velocidad depende de la máquina Y del codificador: una GPU y el SVT-AV1
    # de la CPU de la misma máquina no se parecen en nada. Si hay medidas de
    # este mismo perfil, mandan ellas; si no, las de la máquina.
    propio = [r for r in speed_rows if preset and (r["preset_full"] or "") == preset]
    if propio:
        speed_rows = propio
    if px:
        # si hay medidas de una resolución parecida, esas manda (el rendimiento
        # en píxeles/segundo no es idéntico a 720p, 1080p y 4K)
        cerca = [r for r in speed_rows
                 if 0.65 <= (_px_rate(r["width"], r["height"], r["fps"]) / float(px)) <= 1.5]
        if cerca:
            speed_rows = cerca
    ratio_rows = [r for r in plain if preset and (r["preset_full"] or "") == preset]
    if not ratio_rows:
        ratio_rows = plain

    throughput, _r1, n_speed = agg(speed_rows)
    _sp, ratio, n_ratio = agg(ratio_rows)

    # ratio medido por codec de origen: una prueba con H.265 no se mezcla con
    # las de H.264 y no hace falta tirar del valor fijo de PAIR_RATIO
    por_src = {}
    for r in ratio_rows:
        s = (r.get("src") or "").strip().lower()
        if not s or not r.get("in_size") or not r.get("out_size"):
            continue
        acc = por_src.setdefault(s, [0, 0])
        acc[0] += r["in_size"]
        acc[1] += r["out_size"]
    ratios = {k: (v[1] / v[0]) for k, v in por_src.items() if v[0]}

    # sin muestras no se inventa nada: speed/ratio quedan en None y la UI
    # escribe «sin datos» en lugar de dar una cifra falsa
    return {
        "target": target,
        # velocidad equivalente a 1080p24 (compatibilidad con la UI)
        "speed": (throughput / REF_PX) if throughput else None,
        "throughput": throughput,          # píxeles por segundo
        "ratio": ratio,
        "ratios": ratios,                  # por codec de origen (h264, h265…)
        "measured": bool(throughput and ratio),
        "samples": len(plain),
        "speed_samples": n_speed if throughput else 0,
        "ratio_samples": n_ratio if ratio else 0,
        "preset": bool(preset) and ratio is not None and ratio_rows is not plain,
        "worker": bool(worker) and throughput is not None and speed_rows is not plain,
    }

# ---------------------------------------------------------------- sustituir
CHUNK_BYTES = 8 * 1024 * 1024


def _swap_paths(job):
    rel = job["path"][len(LIBRARY_ROOT) + 1:]
    src_rw = os.path.join(LIBRARY_RW, rel)
    if not library_path(job["path"]) or not _inside(LIBRARY_RW, src_rw):
        # segunda barrera: nunca se sustituye nada fuera de la biblioteca
        raise ValueError(_T("ruta fuera de la biblioteca", "path outside the library"))
    return rel, src_rw


class _CopyProgress:
    """Acumula los bytes movidos en una sustitución y publica % y velocidad en _state."""

    def __init__(self, total):
        self.total = max(1, int(total or 1))
        self.done = 0
        self._last = 0.0
        self._speed_bytes = 0
        self._speed_t = time.time()

    def add(self, n):
        """Suma n bytes movidos (delta, no posición absoluta)."""
        self.done += n
        now = time.time()
        if now - self._last >= 0.25:
            self._last = now
            self._publish()

    def finish_file(self):
        self._publish()

    def _publish(self):
        now = time.time()
        pct = 100.0 * min(self.done, self.total) / self.total
        speed = None
        dt = now - self._speed_t
        if dt >= 0.4:
            speed = max(0.0, (self.done - self._speed_bytes) / dt)
            self._speed_t = now
            self._speed_bytes = self.done
        with _lock:
            cur = _state.get("replacing")
            if isinstance(cur, dict):
                cur["pct"] = round(pct, 1)
                cur["copied"] = self.done
                cur["bytes"] = self.total
                if speed is not None:
                    cur["speed"] = round(speed)
                    rest = max(0, self.total - min(self.done, self.total))
                    cur["eta"] = int(rest / speed) if speed > 1024 else None


def _file_mode(path):
    """Permisos de un fichero, o None si no dicen nada útil.

    En una carpeta con ACL (Synology…) el modo puede salir 000 aunque el fichero
    se lea bien: quien manda es la ACL. Copiar ese 000 fuera de ahí deja un
    fichero que nadie puede abrir.
    """
    try:
        modo = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None
    return modo if modo & stat.S_IRUSR else None


def _apply_mode(dst, mode):
    """Deja dst legible con el modo pedido; si ni el original ni el destino se
    veían legibles (ACL), usa 0644 como haría la copia con el umask normal.

    No tumba la sustitución si el chmod falla: se avisa en el log.
    """
    if mode is None:
        if _file_mode(dst) is not None:
            return
        mode = 0o644
    try:
        os.chmod(dst, mode)
    except OSError as e:
        print("[replace] no pude aplicar permisos a %s: %s" % (dst, e), flush=True)


def _copy_meta(src, dst, mode=None):
    """Fecha y permisos de una copia: los de mode, si no los de src, y si no
    son legibles se dejan los que el sistema puso al crear dst."""
    st = os.stat(src)
    os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
    mode = mode or _file_mode(src)
    if mode:
        os.chmod(dst, mode)


def _copy_with_meta(src, dst):
    """copy_function de shutil.move que no arrastra permisos ilegibles."""
    shutil.copyfile(src, dst)
    _copy_meta(src, dst)
    return dst


def _copy_file_progress(src, dst, prog, size, mode=None):
    """Copia src→dst por bloques informando del progreso."""
    try:
        with open(src, "rb") as fi, open(dst, "wb") as fo:
            while True:
                buf = fi.read(CHUNK_BYTES)
                if not buf:
                    break
                fo.write(buf)
                prog.add(len(buf))
        _copy_meta(src, dst, mode)
        prog.finish_file()
    except BaseException:
        try:
            os.unlink(dst)
        except OSError:
            pass
        raise


def _move_with_progress(src, dst, prog, mode=None):
    """rename si es posible (instantáneo); si cruza sistemas de ficheros, copia con progreso."""
    size = os.path.getsize(src)
    try:
        os.replace(src, dst)
        _apply_mode(dst, mode)            # el rename conserva el modo de src
        prog.add(size)
        prog.finish_file()
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    _copy_file_progress(src, dst, prog, size, mode)
    os.unlink(src)


def _replace_dest(job, src_rw):
    """Dónde queda la conversión en la biblioteca al sustituir.

    Sin renombrar y con la misma extensión, en el sitio exacto del original; si
    cambia la extensión (mp4 → mkv), junto a él con la nueva; si se renombró
    desde la cola (out_name), en la misma carpeta con ese nombre.
    """
    ext_out = os.path.splitext(job.get("out_path") or "")[1]
    nombre = (job.get("out_name") or "").strip()
    if not nombre and os.path.splitext(src_rw)[1].lower() == ext_out.lower():
        return src_rw
    stem = nombre or os.path.splitext(os.path.basename(src_rw))[0]
    return os.path.join(os.path.dirname(src_rw), stem + ext_out)


_OUT_NAME_EXTS = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".mts",
                  ".webm", ".mpg", ".mpeg", ".wmv", ".flv"}


def _clean_out_name(raw, ext):
    """Nombre de fichero (sin extensión) válido para renombrar una conversión,
    o (None, error). Si traen una extensión de vídeo (la de la salida u otra),
    se quita."""
    nombre = " ".join(str(raw or "").split())
    # la extensión de salida (o la de otro vídeo: «Peli.avi» con salida mkv)
    # no es parte del nombre; si no, quedaría «Peli.avi.mkv»
    base, suyo = os.path.splitext(nombre)
    if suyo and (ext and suyo.lower() == ext.lower()
                 or suyo.lower() in _OUT_NAME_EXTS):
        nombre = base.rstrip()
    if not nombre:
        return None, _T("el nombre no puede estar vacío", "the name cannot be empty")
    if any(c in nombre for c in "/\\\0") or nombre in (".", "..") or nombre.startswith("."):
        return None, _T("ese nombre no vale: sin «/», «\\» ni punto al principio",
                        "invalid name: no «/», «\\» or leading dot")
    if len((nombre + ext).encode("utf-8")) > 240:
        return None, _T("el nombre es demasiado largo", "the name is too long")
    return nombre, None


def _apply_out_name(out, nombre):
    """Pone a la conversión recién hecha el nombre elegido mientras estaba en
    cola o convirtiéndose. Si no se puede (ya hay otro fichero así), se queda
    con el que tiene: al sustituir se usará el elegido igualmente."""
    if not out or not nombre:
        return out
    nuevo = os.path.join(os.path.dirname(out), nombre + os.path.splitext(out)[1])
    if nuevo == out or os.path.exists(nuevo) or not _real_inside(OUTPUT_ROOT, nuevo):
        return out
    try:
        os.rename(out, nuevo)
    except OSError as e:
        print(f"[renombrar] {os.path.basename(out)}: {e.strerror or e}", flush=True)
        return out
    return nuevo


def rename_output(job_id, raw_name):
    """Renombra la conversión de un trabajo sin sustituir.

    En cola o convirtiéndose solo se apunta el nombre: HandBrake está
    escribiendo el fichero, y se le pone al terminar (_apply_out_name).

    Terminado, se renombra en la carpeta de salida y se apunta el nombre: al sustituir, el
    definitivo de la biblioteca se llama así (y el original se borra o va a
    _Originales como siempre). Poner el nombre del original lo deja como antes.
    Devuelve (trabajo, None) o (None, error).
    """
    job = get_job(job_id)
    if not job:
        return None, _T("no existe ese trabajo", "no such job")
    if (job.get("kind") or "") in ("bench", "test"):
        return None, _T("las pruebas no se renombran", "tests cannot be renamed")
    activo = job.get("status") in ("queued", "running")
    if not activo and job.get("status") != "done":
        return None, _T("solo se renombra lo que está en cola, convirtiéndose o terminado",
                        "only queued, running or finished conversions can be renamed")
    if job.get("replaced"):
        return None, _T("ya está sustituido: renómbralo en la biblioteca",
                        "already replaced: rename it in the library")
    out = job.get("out_path") or ""
    if not activo and (not out or not os.path.exists(out)):
        return None, _T("la conversión ya no está en disco", "the conversion is no longer on disk")
    ext = _preset_ext(job.get("preset_full") or "") if activo else os.path.splitext(out)[1]
    nombre, err = _clean_out_name(raw_name, ext)
    if err:
        return None, err
    try:
        _rel, src_rw = _swap_paths(job)
    except ValueError as e:
        return None, str(e)
    stem_orig = os.path.splitext(os.path.basename(job["path"]))[0]
    guardar = None if nombre == stem_orig else nombre
    nuevo = os.path.join(os.path.dirname(out) or OUTPUT_ROOT, nombre + ext)
    if not _real_inside(OUTPUT_ROOT, nuevo):
        return None, _T("ruta de salida fuera de la carpeta de convertidos",
                        "output path outside the output folder")
    # en la biblioteca no se pisa nunca otro fichero: se avisa ya, no al sustituir
    destino = _replace_dest(dict(job, out_name=guardar, out_path=nuevo), src_rw)
    if destino != src_rw and os.path.exists(destino) and not (
            os.path.exists(src_rw) and os.path.samefile(destino, src_rw)):
        return None, _T(f"en la biblioteca ya hay un «{os.path.basename(destino)}»",
                        f"the library already has a «{os.path.basename(destino)}»")
    if activo:
        with _lock:
            conn = db.connect()
            try:
                hecho = _update_if(conn, job_id, job["status"], out_name=guardar)
            finally:
                conn.close()
        # arrancó o terminó mientras tanto: otra vez, con el estado de ahora
        return (get_job(job_id), None) if hecho else rename_output(job_id, raw_name)
    with _lock:
        cur = _state.get("replacing")
        if isinstance(cur, dict) and job_id in (cur.get("ids") or []):
            return None, _T("se está sustituyendo: espera a que termine",
                            "it is being replaced: wait until it finishes")
        if nuevo != out:
            if os.path.exists(nuevo) and not os.path.samefile(nuevo, out):
                return None, _T(f"en la carpeta de salida ya hay un «{os.path.basename(nuevo)}»",
                                f"the output folder already has a «{os.path.basename(nuevo)}»")
            os.rename(out, nuevo)
        conn = db.connect()
        try:
            _update(conn, job_id, out_path=nuevo, out_name=guardar)
            conn.commit()
        finally:
            conn.close()
    return get_job(job_id), None


def _mounts():
    """[(punto de montaje, tipo)] de este proceso; vacío si no hay /proc."""
    out = []
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as fh:
            for ln in fh:
                izq, _sep, der = ln.partition(" - ")
                campos, tipo = izq.split(), der.split()
                if len(campos) < 5 or not tipo:
                    continue
                # el kernel escapa espacios y tabuladores en octal (\040)
                punto = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), campos[4])
                out.append((punto, tipo[0]))
    except OSError:
        pass
    return out


def _in_container(mounts):
    return (os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")
            or any(p == "/" and t == "overlay" for p, t in mounts))


def _lost_with_container(path):
    """¿Lo que se escriba en path vive solo dentro del contenedor?

    Pasa si ningún volumen lo cubre (cuelga de la raíz del contenedor) o si es
    un tmpfs: al recrearlo o actualizarlo, desaparece.
    """
    mounts = _mounts()
    if not _in_container(mounts):
        return False
    real = os.path.realpath(path)
    mejor = None
    for punto, tipo in mounts:
        if punto == "/" or real == punto or real.startswith(punto + "/"):
            # a igual punto manda el último montado, que tapa a los anteriores
            if mejor is None or len(punto) >= len(mejor[0]):
                mejor = (punto, tipo)
    return mejor is not None and (mejor[0] == "/" or mejor[1] in ("tmpfs", "ramfs"))


def originals_problem():
    """Por qué no se puede guardar la copia del original, o None si se puede.

    Si solo se montan las subcarpetas (/library/Pelis, /library/Series…),
    /library/_Originales queda dentro del contenedor: el original salía de la
    biblioteca a un sitio que nadie ve y que se pierde al recrearlo.
    """
    if not keep_originals():
        return None
    ruta = os.path.join(LIBRARY_RW, ORIGINALS_NAME)
    if not _lost_with_container(ruta):
        return None
    return _T(f"{ruta} no está montada: la copia del original se "
              f"perdería al recrear el contenedor. Monta una carpeta del servidor en {ruta}, "
              "o la biblioteca entera en " + LIBRARY_RW,
              f"{ruta} is not mounted: the copy of the original would be "
              f"lost when the container is recreated. Mount a server folder at {ruta}, "
              "or the whole library at " + LIBRARY_RW)


def _prepare_replace(job_id):
    """Comprueba que el trabajo se puede sustituir y calcula rutas. (item, error)."""
    conn = db.connect()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    conn.close()
    if not row:
        return None, _T("no existe ese trabajo", "no such job")
    job = dict(row)
    if job["status"] != "done":
        return None, _T("el trabajo no está terminado", "the job is not finished")
    if (job.get("kind") or "") in ("bench", "test"):
        return None, _T("las pruebas no se sustituyen: sustituye la conversión completa",
                        "tests are never replaced: replace the full conversion")
    if not job.get("verify_ok"):
        return None, _T("la verificación no pasó: revísalo antes de sustituir",
                        "verification did not pass: check it before replacing")
    if job.get("replaced"):
        return None, _T("ese original ya está sustituido", "that original is already replaced")
    problema = originals_problem()
    if problema:
        return None, problema
    out = job.get("out_path")
    if not out or not os.path.exists(out):
        return None, _T("la conversión ya no está en disco", "the conversion is no longer on disk")

    try:
        rel, src_rw = _swap_paths(job)
    except ValueError as e:
        return None, str(e)
    if not os.path.exists(src_rw):
        return None, _T("no encuentro el original en el montaje de escritura",
                        "cannot find the original in the writable mount")
    dest = _replace_dest(job, src_rw)
    if not _inside(LIBRARY_RW, dest):
        return None, _T("ruta fuera de la biblioteca", "path outside the library")
    # el destino es otro fichero que ya existe (nombre nuevo, o la misma
    # película con la otra extensión): nunca se pisa
    if dest != src_rw and os.path.exists(dest) and not os.path.samefile(dest, src_rw):
        return None, _T(f"en la biblioteca ya hay un «{os.path.basename(dest)}»",
                        f"the library already has a «{os.path.basename(dest)}»")

    backup = None
    if keep_originals():
        # solo se calcula la ruta: esta función es el dry-run y no debe tocar
        # el disco (creaba _Originales/<carpeta> con solo mirar la lista)
        dest_dir = os.path.join(LIBRARY_RW, ORIGINALS_NAME)
        backup = os.path.join(dest_dir, rel)
        n = 1
        while os.path.exists(backup):
            backup = os.path.join(dest_dir, f"{os.path.splitext(rel)[0]} ({n}){os.path.splitext(rel)[1]}")
            n += 1
    return {"job": job, "backup": backup, "src_rw": src_rw, "dest": dest}, None


def replace_original(job_id):
    """Deja la conversión en el sitio del original.

    Con KEEP_ORIGINALS=1 el original se mueve a _Originales (se puede deshacer);
    con 0 (por defecto) el original se borra definitivamente al sustituir.
    """
    started, errors = replace_many([job_id])
    if not started:
        return False, (errors[0]["error"] if errors else _T("no se pudo sustituir", "could not replace"))
    return True, None


def _valid_replace(ids):
    """Comprueba sin tocar nada qué trabajos se pueden sustituir. (items, errores)."""
    items, errors, vistos = [], [], set()
    for jid in [int(i) for i in ids]:
        item, err = _prepare_replace(jid)
        if not err and item["job"]["path"] in vistos:
            # el mismo fichero convertido dos veces: solo se sustituye con uno
            err = _T("otro trabajo seleccionado sustituye ese mismo fichero: elige solo uno",
                     "another selected job replaces that same file: pick only one")
        if err:
            errors.append({"id": jid, "error": err})
        else:
            vistos.add(item["job"]["path"])
            items.append(item)
    return items, errors


def validate_replace(ids):
    """Lista (sin modificar nada) los ficheros que se sustituirían."""
    items, errors = _valid_replace(ids)
    return [{"id": it["job"]["id"], "name": it["job"]["name"], "path": it["job"]["path"]}
            for it in items], errors


def replace_many(ids):
    """Sustituye varios trabajos en serie (uno cada vez).

    Devuelve (ids_aceptados, [{"id", "error"}]) por los que no se pudieron encolar.
    """
    items, errors = _valid_replace(ids)
    if not items:
        return [], errors
    batch = {
        "ids": [it["job"]["id"] for it in items],
        "total": len(items), "index": 0, "done": 0, "ok": 0, "failed": 0,
        "pct": 0.0, "current": None, "current_name": None, "copied": 0, "bytes": 0,
        "errors": [],
    }
    # una sola sustitución a la vez: un doble clic lanzaba dos hilos y el segundo
    # movía la conversión ya sustituida a _Originales (dejando el hueco en la
    # biblioteca) y fallaba al no encontrar la salida
    with _lock:
        cur = _state.get("replacing")
        if cur:
            return [], [{"id": jid, "error": _T("ya hay una sustitución en curso",
                                                "a replacement is already running")} for jid in ids]
        _state["replacing"] = batch
    try:
        threading.Thread(target=_do_replace_batch, args=(items,), daemon=True,
                         name="replace").start()
    except Exception as e:  # noqa: BLE001
        _set(replacing=None)
        return [], [{"id": jid, "error": f"no se pudo arrancar la sustitución: {e}"} for jid in ids]
    return batch["ids"], errors


def stop_replace():
    """Pide parar el lote en curso (sustituir o deshacer) al acabar el fichero
    que tiene entre manos. Devuelve si había lote."""
    with _lock:
        cur = _state.get("replacing")
        if isinstance(cur, dict):
            cur["stop"] = True
            return True
    return False


def _in_batch(job_id):
    """¿Ese trabajo está en el lote en curso y aún no le ha tocado?"""
    with _lock:
        cur = _state.get("replacing")
        if not isinstance(cur, dict):
            return False
        ids = list(cur.get("ids") or [])
        return job_id in ids and ids.index(job_id) + 1 >= int(cur.get("index") or 0)


def undo_many(ids):
    """Deshace varias sustituciones en segundo plano, de una en una, con la
    misma barra y el mismo candado que sustituir: dentro de la petición, 50
    ficheros entre montajes eran muchos minutos sin progreso, y un segundo
    toque lanzaba otra pasada sobre los mismos ficheros."""
    ids = [int(i) for i in ids]
    conn = db.connect()
    try:
        filas = {r["id"]: dict(r) for r in conn.execute(
            "SELECT id, name, replaced FROM jobs WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)}
    finally:
        conn.close()
    buenos = [i for i in ids if filas.get(i, {}).get("replaced")]
    errores = [{"id": i, "error": _T("ese trabajo no está sustituido", "that job is not replaced")}
               for i in ids if i not in buenos]
    if not buenos:
        return [], errores
    batch = {"mode": "undo", "ids": buenos, "total": len(buenos), "index": 0, "done": 0,
             "ok": 0, "failed": 0, "pct": 0.0, "current": None, "current_name": None,
             "copied": 0, "bytes": 0, "errors": []}
    with _lock:
        if _state.get("replacing"):
            return [], [{"id": i, "error": _T("ya hay una sustitución en curso",
                                              "a replacement is already running")} for i in ids]
        _state["replacing"] = batch
    threading.Thread(target=_do_undo_batch, args=(buenos, filas), daemon=True,
                     name="undo").start()
    return buenos, errores


def _do_undo_batch(ids, filas):
    try:
        for n, jid in enumerate(ids, start=1):
            with _lock:
                cur = _state.get("replacing")
                if isinstance(cur, dict) and cur.get("stop"):
                    break
                if isinstance(cur, dict):
                    cur.update(index=n, current=jid, current_name=filas[jid]["name"],
                               pct=100.0 * (n - 1) / len(ids))
            try:
                ok, err = undo_replace(jid)
            except Exception as e:  # noqa: BLE001
                ok, err = False, f"{type(e).__name__}: {e}"
            with _lock:
                cur = _state.get("replacing")
                if isinstance(cur, dict):
                    cur["done"] = n
                    cur["pct"] = 100.0 * n / len(ids)
                    cur["ok" if ok else "failed"] = cur.get("ok" if ok else "failed", 0) + 1
                    if not ok:
                        cur.setdefault("errors", []).append(
                            {"id": jid, "name": filas[jid]["name"], "error": err})
            if not ok:
                conn = db.connect()
                try:
                    _update(conn, jid, message=f"no se pudo deshacer: {err}"[:200])
                finally:
                    conn.close()
    finally:
        _set(replacing=None)


def _do_replace_batch(items):
    notify_each = len(items) == 1
    ok_n = fail_n = sin_hacer = 0
    cambiados = []                 # rutas relativas sustituidas: se avisa a Jellyfin/Plex
    try:
        for n, item in enumerate(items, start=1):
            job = item["job"]
            with _lock:
                cur = _state.get("replacing")
                parar = isinstance(cur, dict) and cur.get("stop")
                if isinstance(cur, dict) and not parar:
                    cur.update(index=n, current=job["id"], current_name=job["name"],
                               pct=0.0, copied=0)
            if parar:
                # «Parar»: el que estaba a medias se terminó entero; los demás
                # se quedan como estaban, sin tocar
                sin_hacer = len(items) - (n - 1)
                break
            try:
                ok, err = _replace_one(item, notify_item=notify_each)
            except Exception as e:  # noqa: BLE001
                ok, err = False, f"{type(e).__name__}: {e}"
                print(f"[replace] job {job['id']} excepción no controlada: {err}", flush=True)
                conn = db.connect()
                _update(conn, job["id"], message=f"error al sustituir: {err}"[:200])
                conn.close()
                if notify_each:
                    notify_event("replace", _T(f"❌ <b>No se pudo sustituir</b>\n<i>{_tg(job['name'][:80])}</i>\n{_tg(err)}",
                                               f"❌ <b>Could not replace</b>\n<i>{_tg(job['name'][:80])}</i>\n{_tg(err)}"))
            with _lock:
                cur = _state.get("replacing")
                if isinstance(cur, dict):
                    cur["done"] = n
                    if ok:
                        cur["ok"] = cur.get("ok", 0) + 1
                    else:
                        cur["failed"] = cur.get("failed", 0) + 1
                        cur.setdefault("errors", []).append(
                            {"id": job["id"], "name": job["name"], "error": err})
            ok_n += 1 if ok else 0
            fail_n += 0 if ok else 1
            if ok:
                cambiados.append(job.get("rel") or job["path"][len(LIBRARY_ROOT) + 1:])
                if item.get("dest") and item["dest"] != item["src_rw"]:
                    cambiados.append(os.path.relpath(item["dest"], LIBRARY_RW))
        if not notify_each:
            notify_event("replace", _T(f"🔁 <b>Sustituciones en lote</b>\n{ok_n} correctas"
                                       + (f", {fail_n} con error" if fail_n else "")
                                       + (f"\nParado: {sin_hacer} sin sustituir" if sin_hacer else ""),
                                       f"🔁 <b>Bulk replacements</b>\n{ok_n} done"
                                       + (f", {fail_n} failed" if fail_n else "")
                                       + (f"\nStopped: {sin_hacer} not replaced" if sin_hacer else "")))
    finally:
        _set(replacing=None)
        try:
            scanner.scan(force=False)
        except Exception:  # noqa: BLE001
            pass
        _media_refresh_async(cambiados)


def _replace_one(item, notify_item=True):
    """Mueve la conversión al sitio del original. Devuelve (ok, error)."""
    job, backup, src_rw = item["job"], item["backup"], item["src_rw"]
    out = job["out_path"]
    dest = item.get("dest") or _replace_dest(job, src_rw)
    # el mismo fichero con otro nombre solo en mayúsculas (sistema de ficheros
    # que no las distingue): el original no se borra aparte, sería el nuevo
    alias = dest != src_rw and os.path.exists(dest) and os.path.samefile(dest, src_rw)
    rel = job["path"][len(LIBRARY_ROOT) + 1:] if job.get("path", "").startswith(LIBRARY_ROOT + "/") else ""
    rel_new = rel if dest == src_rw else os.path.relpath(dest, LIBRARY_RW)
    # antes de mover nada: qué tenía visto cada usuario en el ítem de Jellyfin
    # (si el fichero cambia de extensión, Jellyfin lo verá como uno nuevo)
    watch = None
    try:
        if rel and jf_url() and jf_key():
            watch = jellyfin_watch_snapshot(rel)
    except Exception as e:  # noqa: BLE001
        print(f"[jellyfin] visión: no pude apuntar el estado de {job.get('name')}: {e}", flush=True)

    conn = db.connect()
    _update(conn, job["id"], message="sustituyendo el original…")
    conn.close()

    t_start = time.time()
    total = (os.path.getsize(src_rw) + os.path.getsize(out)) if backup else os.path.getsize(out)
    print(f"[replace] job {job['id']} inicio: {job['name'][:70]} ({total / 1e9:.2f} GB)", flush=True)
    prog = _CopyProgress(total)
    # la conversión se queda con los permisos del original al que sustituye: los
    # de la carpeta de salida no tienen por qué valer en la biblioteca
    modo = _file_mode(src_rw)
    moved_backup = False
    tmp = dest + ".sustituyendo"
    # la ruta de la copia se calculó al preparar el lote: si entretanto ya hay
    # algo ahí (otra sustitución), se busca otro nombre. En _Originales no se
    # pisa nunca nada.
    if backup:
        base, ext = os.path.splitext(backup)
        n = 1
        while os.path.exists(backup):
            backup = f"{base} ({n}){ext}"
            n += 1
    try:
        if backup:
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            _fix_owner(os.path.dirname(backup))     # _Originales también, no solo el fichero
            _move_with_progress(src_rw, backup, prog)   # original → _Originales
            moved_backup = True
            _move_with_progress(out, dest, prog, modo)  # conversión → su sitio
        else:
            # si la conversión y la biblioteca están en el mismo sistema de
            # ficheros, un rename atómico basta: instantáneo y sin gastar
            # espacio. Si no (EXDEV), se copia junto al destino y se renombra
            # al final, así el original solo desaparece en ese paso.
            try:
                os.replace(out, dest)
                _apply_mode(dest, modo)     # el rename conserva el modo de out
                prog.add(total)
                prog.finish_file()
                if dest != src_rw and not alias:
                    os.unlink(src_rw)                   # otro nombre o extensión: fuera el original
            except OSError as e:
                if e.errno != errno.EXDEV:
                    raise
                _copy_file_progress(out, tmp, prog, total, modo)
                os.replace(tmp, dest)                   # sustituye el original de golpe
                if dest != src_rw and not alias:
                    os.unlink(src_rw)
                os.unlink(out)                          # la conversión ya vive en la biblioteca
        _fix_owner(dest)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        if not backup:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        elif moved_backup and not os.path.exists(src_rw):
            # deja el original donde estaba en vez de perderlo
            try:
                os.replace(backup, src_rw)
            except OSError:
                pass
        conn = db.connect()
        _update(conn, job["id"], message=f"error al sustituir: {err}"[:200])
        conn.close()
        if notify_item:
            notify_event("replace", _T(
                f"❌ <b>No se pudo sustituir</b>\n<i>{_tg(job['name'][:80])}</i>\n{_tg(err)}",
                f"❌ <b>Could not replace</b>\n<i>{_tg(job['name'][:80])}</i>\n{_tg(err)}"))
        return False, err

    conn = db.connect()
    compat_forget(job["id"])
    _update(conn, job["id"], replaced=1, replaced_at=time.time(),
            backup_path=backup or None,     # dónde quedó la copia (para deshacer)
            message=("original sustituido (copia en " + ORIGINALS_NAME + ")") if backup
            else "original sustituido (original borrado)")
    conn.commit()
    conn.close()
    dur = max(0.001, time.time() - t_start)
    print(f"[replace] job {job['id']} ok en {dur:.1f}s ({total / dur / 1e6:.0f} MB/s)", flush=True)
    if watch and rel_new:
        # en segundo plano: esperar a que Jellyfin indexe y devolver el visionado
        threading.Thread(target=jellyfin_restore_watch, args=(watch, rel_new),
                         daemon=True, name="jellyfin-watch").start()
    if notify_item:
        if backup:
            notify_event("replace", _T(f"🔁 <b>Original sustituido</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                       f'Respaldo en <code>{ORIGINALS_NAME}/</code>',
                                       f"🔁 <b>Original replaced</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                       f'Backup in <code>{ORIGINALS_NAME}/</code>'))
        else:
            notify_event("replace", _T(f"🔁 <b>Original sustituido</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                       "Original borrado (sin copia de seguridad)",
                                       f"🔁 <b>Original replaced</b>\n<i>{_tg(job['name'][:80])}</i>\n"
                                       "Original deleted (no backup)"))
    return True, None


def job_has_backup(job):
    """¿Se guardó copia del original al sustituir? True / False / None (no se
    sabe: trabajos de antes de guardar la ruta)."""
    if not job.get("replaced"):
        return None
    if job.get("backup_path"):
        return True
    msg = job.get("message") or ""
    if "original borrado" in msg:
        return False
    if ORIGINALS_NAME in msg:
        return True
    return None


# deshacer y borrar copias no pueden coincidir sobre el mismo fichero
_originals_lock = threading.Lock()


def _prune_originals_dirs(carpeta):
    """Quita las carpetas vacías que queden en _Originales, hacia arriba."""
    raiz = os.path.join(LIBRARY_RW, ORIGINALS_NAME)
    while carpeta.startswith(raiz + os.sep):
        try:
            os.rmdir(carpeta)
        except OSError:
            break
        carpeta = os.path.dirname(carpeta)


def originals_keep_days():
    """Días que se guarda la copia del original tras sustituir (0 = siempre)."""
    try:
        return max(0, int(cfg.get("originals_keep_days") or 0))
    except (TypeError, ValueError):
        return 0


def _saved_original(job):
    """(copia, conversión en su sitio) de un trabajo sustituido, o None si no
    tiene copia en disco. Solo mira dentro de _Originales."""
    if job_has_backup(job) is not True:
        return None
    try:
        rel, src_rw = _swap_paths(job)
    except ValueError:
        return None
    raiz = os.path.join(LIBRARY_RW, ORIGINALS_NAME)
    copia = job.get("backup_path") or os.path.join(raiz, rel)
    if not _real_inside(raiz, copia) or not os.path.isfile(copia):
        return None
    return copia, os.path.isfile(_replace_dest(job, src_rw))


def saved_originals():
    """Copias de originales que aún se pueden restaurar: {count, size, orphan}.

    `orphan` son las que no se borran porque la conversión ya no está en la
    biblioteca: esa copia puede ser lo único que queda del vídeo.
    """
    conn = db.connect()
    try:
        filas = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE replaced = 1")]
    finally:
        conn.close()
    res = {"count": 0, "size": 0, "orphan": 0}
    vistas = set()
    for job in filas:
        copia = _saved_original(job)
        if not copia or copia[0] in vistas:
            continue
        vistas.add(copia[0])
        if not copia[1]:
            res["orphan"] += 1
            continue
        try:
            res["size"] += os.path.getsize(copia[0])
        except OSError:
            continue
        res["count"] += 1
    return res


def purge_originals(older_than_days=None):
    """Borra para siempre las copias de originales ya sustituidos.

    Con `older_than_days`, solo las sustituidas hace más de esos días. Nunca se
    borra la copia si la conversión ya no está en la biblioteca, ni nada de
    _Originales que no sea la copia de un trabajo.
    Devuelve {deleted, freed, errors: [{id, name, error}]}.
    """
    res = {"deleted": 0, "freed": 0, "errors": []}
    corte = None if older_than_days is None else time.time() - older_than_days * 86400
    conn = db.connect()
    try:
        ids = [r["id"] for r in conn.execute(
            "SELECT id FROM jobs WHERE replaced = 1"
            " AND (? IS NULL OR COALESCE(replaced_at, finished, created) < ?)", (corte, corte))]
        for jid in ids:
            with _originals_lock:
                # se relee: se pudo deshacer mientras se borraban las anteriores
                fila = conn.execute("SELECT * FROM jobs WHERE id = ? AND replaced = 1",
                                    (jid,)).fetchone()
                copia = _saved_original(dict(fila)) if fila else None
                if not copia or not copia[1]:
                    continue
                try:
                    tam = os.path.getsize(copia[0])
                    os.unlink(copia[0])
                except OSError as e:
                    res["errors"].append({"id": jid, "name": fila["name"],
                                          "error": e.strerror or str(e)})
                    continue
                _update(conn, jid, backup_path=None,
                        message="original sustituido (original borrado)")
                conn.commit()
                _prune_originals_dirs(os.path.dirname(copia[0]))
                res["deleted"] += 1
                res["freed"] += tam
    finally:
        conn.close()
    if res["deleted"] or res["errors"]:
        print(f"[originales] {res['deleted']} copias borradas ({_fmt_bytes(res['freed'])}),"
              f" {len(res['errors'])} con error", flush=True)
    return res


def purge_expired_originals():
    """Lo que hace sola la app: borrar las copias que pasan de los días de Ajustes."""
    dias = originals_keep_days()
    return purge_originals(dias) if dias else None


def undo_replace(job_id):
    """Devuelve el original a su sitio y la conversión a la carpeta de salida."""
    with _originals_lock:
        return _undo_replace(job_id)


def _undo_replace(job_id):
    conn = db.connect()
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row or not row["replaced"]:
        conn.close()
        return False, _T("ese trabajo no está sustituido", "that job is not replaced")
    job = dict(row)
    try:
        rel, src_rw = _swap_paths(job)
    except ValueError as e:
        conn.close()
        return False, str(e)
    # se decide por la copia de ESTE trabajo, no por cómo esté hoy «Guardar
    # copia del original»: se podía haber sustituido con copia y desmarcarlo
    # después (y no dejaba deshacer), o al revés. La ruta se guarda al
    # sustituir; en trabajos anteriores se busca donde se dejaba siempre.
    backup = job.get("backup_path") or os.path.join(LIBRARY_RW, ORIGINALS_NAME, rel)
    if not os.path.exists(backup):
        conn.close()
        if job_has_backup(job) is False:
            return False, _T("al sustituir se borró el original: no hay nada que restaurar",
                             "the original was deleted on replace: nothing to restore")
        return False, _T("no encuentro la copia de seguridad", "cannot find the backup")
    # la conversión puede tener otra extensión que el original (mp4 → mkv): se
    # devuelve a SU ruta de salida, no a la del original, o el trabajo se queda
    # sin fichero y ya no se puede volver a sustituir
    # y con el nombre que se le dio desde la cola, si se renombró
    dest = _replace_dest(job, src_rw)
    cur = dest if os.path.exists(dest) else src_rw
    salida = job.get("out_path") or ""
    raiz = OUTPUT_ROOT.rstrip("/") + "/"
    if not salida.startswith(raiz):
        salida = os.path.join(OUTPUT_ROOT,
                              os.path.splitext(rel)[0] + os.path.splitext(job.get("out_path") or "")[1])
    try:
        os.makedirs(os.path.dirname(salida) or OUTPUT_ROOT, exist_ok=True)
        shutil.move(cur, salida, copy_function=_copy_with_meta)
        shutil.move(backup, src_rw, copy_function=_copy_with_meta)
        _fix_owner(src_rw)
        # /library y /output son dos montajes del mismo NFS: el movimiento de
        # vuelta es copia + borrado y el fichero sale con el dueño del proceso
        # (root). Se deja como el resto de conversiones.
        _fix_owner(salida)
        _prune_originals_dirs(os.path.dirname(backup))
    except Exception as e:  # noqa: BLE001
        conn.close()
        return False, f"{type(e).__name__}: {e}"
    compat_forget(job_id)
    _update(conn, job_id, replaced=0, replaced_at=None, backup_path=None,
            message="sustitución deshecha")
    _media_refresh_async([rel] + ([os.path.relpath(cur, LIBRARY_RW)] if cur != src_rw else []))
    conn.commit()
    conn.close()
    # la biblioteca cambió (vuelve el original y desaparece el .mkv): sin esto
    # la caché seguía enseñando el fichero sustituido hasta el siguiente escaneo
    try:
        scanner.scan(force=False)
    except Exception:  # noqa: BLE001
        pass
    return True, None


# ---------------------------------------------------------------- máquinas (workers)
def parse_encoders(help_text):
    """Codificadores de vídeo que ofrece HandBrakeCLI en esta máquina (de su --help).

    HandBrake solo lista los que puede usar aquí: sin la tarjeta (o sin su
    driver) QSV, NVENC o VCE ni aparecen. Devuelve una lista en minúsculas, o
    None si el texto no trae la sección (versión rara o error).
    """
    out, dentro = [], False
    for linea in (help_text or "").splitlines():
        t = linea.strip()
        if t.startswith("-e, --encoder"):
            dentro = True
            continue
        if dentro:
            if t.startswith("-") or not t:
                break
            out.append(t.split()[0].lower())
    return out or None


_local_encoders = {"t": 0.0, "list": None}


def local_encoders(max_age=3600):
    """Codificadores de este servidor (se miran una vez por hora)."""
    if _local_encoders["list"] is None or time.time() - _local_encoders["t"] > max_age:
        try:
            r = subprocess.run([HANDBRAKE, "--help"], capture_output=True, text=True, timeout=30)
            lista = parse_encoders((r.stdout or "") + (r.stderr or ""))
        except (OSError, subprocess.TimeoutExpired):
            lista = None
        _local_encoders.update(t=time.time(), list=lista)
    return _local_encoders["list"]


def machine_encoders(worker):
    """Codificadores de una máquina, o None si no se saben (agente antiguo, sin HandBrake…)."""
    if (worker or LOCAL_WORKER) == LOCAL_WORKER:
        return local_encoders()
    conn = db.connect()
    try:
        row = conn.execute("SELECT encoders FROM workers WHERE name = ?", (worker,)).fetchone()
    finally:
        conn.close()
    try:
        lista = json.loads(row["encoders"]) if row and row["encoders"] else None
    except (TypeError, ValueError):
        lista = None
    return [str(e).lower() for e in lista] if isinstance(lista, list) else None


def preset_encoder(preset_full):
    """Codificador de vídeo de un perfil (minúsculas), o None."""
    for p in load_presets():
        if p["full"] == preset_full:
            return (p.get("encoder") or "").lower() or None
    return None


def machines_with(encoder):
    """Máquinas (por nombre) que tienen ese codificador. Las desconocidas no cuentan."""
    nombres = [LOCAL_WORKER]
    conn = db.connect()
    try:
        nombres += [r["name"] for r in conn.execute("SELECT name FROM workers ORDER BY name")
                    if r["name"] != LOCAL_WORKER]
    finally:
        conn.close()
    return [n for n in nombres if encoder in (machine_encoders(n) or [])]


def encoder_problem(worker, preset_full):
    """Texto del problema si esa máquina no puede usar el codificador del perfil; None si puede
    (o si no se sabe: un agente antiguo no informa y se le deja intentarlo, como antes)."""
    enc = preset_encoder(preset_full)
    tiene = machine_encoders(worker)
    if not enc or tiene is None or enc in tiene:
        return None
    nombre = _server_name()
    quien = worker if (worker or LOCAL_WORKER) != LOCAL_WORKER else nombre
    otras = [m if m != LOCAL_WORKER else nombre for m in machines_with(enc)]
    donde = (_T(f"; lo tienen: {', '.join(otras)}", f"; available on: {', '.join(otras)}") if otras
             else _T("; ninguna máquina lo tiene", "; no machine has it"))
    return _T(f"{quien} no tiene el codificador {enc}{donde}",
              f"{quien} does not have the {enc} encoder{donde}")


def touch_worker(name, host="", version="", job_id=None, reports_jobs=False, encoders=None,
                 job_ids=None):
    """Marca la máquina como viva (se llama en cada petición del agente).

    Los agentes que informan de su trabajo en curso (versión 2 o superior)
    permiten detectar el caso de reinicio a mitad: si dicen que no están
    convirtiendo nada y aquí consta un trabajo `running` suyo, ese trabajo está
    muerto y se marca como error en vez de quedarse congelado al X %. Los de
    versión 4 mandan la lista entera (`job_ids`): convierten varios a la vez.
    """
    conn = db.connect()
    conn.execute(
        "INSERT INTO workers(name, host, last_seen, version) VALUES(?,?,?,?)"
        " ON CONFLICT(name) DO UPDATE SET last_seen=excluded.last_seen,"
        " host=COALESCE(NULLIF(excluded.host,''), workers.host),"
        " version=COALESCE(NULLIF(excluded.version,''), workers.version)",
        (name, host, time.time(), version),
    )
    if isinstance(encoders, list):
        # los agentes nuevos dicen qué codificadores tiene su HandBrake
        conn.execute("UPDATE workers SET encoders = ? WHERE name = ?",
                     (json.dumps(sorted({str(e).lower() for e in encoders})), name))
    conn.commit()
    vivos = None
    if isinstance(job_ids, list):
        vivos = {int(x) for x in job_ids if str(x).lstrip("-").isdigit()}
    elif reports_jobs and job_id is None:
        vivos = set()
    if vivos is not None:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM jobs WHERE status='running' AND worker = ?"
            " AND finish_rc IS NULL", (name,))]
        for r in rows:
            if r["id"] in vivos or r["id"] in _closing:
                continue
            # `started` se escribe con el primer reporte de progreso: hasta
            # entonces el reloj de referencia es el claim, no cero (que daría
            # «se reinició» en el acto).
            desde = r["started"] or r.get("claimed_at") or 0
            if time.time() - desde > 90:   # margen para arrancar
                # vuelve a la cola para hacerse entero (antes quedaba en error)
                sigue = _requeue_interrupted(conn, r, _T(
                    f"la máquina {name} se reinició a mitad", f"machine {name} restarted mid-job"),
                    count=True)
                notify_event("error", _T(
                    f"🔁 <b>Conversión interrumpida</b>\n<i>{_tg(name)}</i> se reinició a mitad de "
                    f"<i>{_tg((r.get('name') or '')[:80])}</i>."
                    + (" Vuelve a la cola." if sigue else " Ya van varias veces: queda en error."),
                    f"🔁 <b>Conversion interrupted</b>\n<i>{_tg(name)}</i> restarted in the middle of "
                    f"<i>{_tg((r.get('name') or '')[:80])}</i>."
                    + (" Back to the queue." if sigue else " Several times now: left as failed.")),
                    {"name": r.get("name"), "why": _T("máquina reiniciada", "machine restarted")})
        conn.commit()
    conn.close()


def workers_status():
    """Lista de máquinas para el selector: la local + las registradas."""
    conn = db.connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM workers ORDER BY name")]
    cur, n_running = {}, {}
    for r in conn.execute("SELECT id, worker, name, progress FROM jobs WHERE status='running'"
                          " ORDER BY id"):
        w = r["worker"] or LOCAL_WORKER
        n_running[w] = n_running.get(w, 0) + 1
        cur.setdefault(w, {"id": r["id"], "name": r["name"], "progress": r["progress"]})
    conn.close()
    raw_slots = cfg.get("worker_slots") or ""
    out = [{"name": LOCAL_WORKER, "label": _server_name(capital=True), "host": "",
            "online": True, "current": cur.get(LOCAL_WORKER),
            "running": n_running.get(LOCAL_WORKER, 0),
            "slots": worker_slots(LOCAL_WORKER, raw_slots), "slots_cap": SLOTS_MAX,
            "encoders": local_encoders()}]
    now = time.time()
    for w in rows:
        seen = w.get("last_seen") or 0
        try:
            encs = json.loads(w["encoders"]) if w.get("encoders") else None
        except (TypeError, ValueError):
            encs = None
        out.append({"name": w["name"], "label": w["name"], "host": w.get("host") or "",
                    "online": (now - seen) < 120, "seen": seen,
                    "current": cur.get(w["name"]), "encoders": encs,
                    "running": n_running.get(w["name"], 0),
                    "version": w.get("version") or "",
                    # lo configurado y lo que ese agente puede de verdad
                    "slots_set": worker_slots(w["name"], raw_slots),
                    "slots_cap": worker_cap(w.get("version")),
                    "slots": min(worker_slots(w["name"], raw_slots),
                                 worker_cap(w.get("version")))})
    return out


_claim_lock = threading.Lock()


def claim(worker_name, extra=False):
    """Entrega a una máquina el siguiente trabajo suyo (atómico).

    Con varias conversiones a la vez, como mucho las que tenga en Ajustes.
    `extra=True` lo manda un agente ya lleno si `test_slot` se lo permite. Qué
    se le da (una prueba, un trabajo normal o nada) lo decide `_pick`.
    """
    # con Jellyfin transcodificando no se arranca nada nuevo en ninguna máquina:
    # el agente vuelve a preguntar en la siguiente vuelta
    if jf_pause() and pause_hits(worker_name):
        cache = jellyfin_state(8)
        if cache["busy"]:
            return None
    conn = db.connect()
    try:
        # las entregas van de una en una (como antes), pero con un candado
        # propio: preparar el comando lee las pistas con ffprobe (segundos por
        # NFS) y hacerlo con la base bloqueada para escritura dejaba en cola
        # los reportes de progreso de todas las demás conversiones
        with _claim_lock:
            # con varias a la vez, como mucho las que tenga en Ajustes. Con
            # una (lo normal) no se mira: el agente solo pide con el hueco
            # libre, y uno que se reinicia a mitad puede seguir sin esperar
            # a que el trabajo perdido se dé por muerto (como siempre)
            job = _pick(conn, worker_name,
                        sin_mirar_huecos=not extra and worker_slots(worker_name) == 1)
            if not job:
                return None
            try:
                cmd, out_path, note = _build_cmd(job)
            except Exception as e:  # noqa: BLE001
                _update_if(conn, job["id"], "queued", status="error", finished=time.time(),
                           message=f"no se pudo preparar: {type(e).__name__}: {e}"[:200])
                return {"error": "error al preparar el trabajo"}
            # `started` se deja vacío: el agente puede tardar (descargar presets,
            # tareas de SSIM antes de arrancar) y contar desde el claim hincha los
            # segundos → velocidades falsas. Lo pone el primer reporte de progreso,
            # que es cuando HandBrake está convirtiendo de verdad.
            # Solo si sigue en cola: si lo cancelaron mientras se preparaba, no se entrega.
            if not _update_if(conn, job["id"], "queued", status="running", started=None,
                              claimed_at=time.time(), progress=0.0, out_path=out_path,
                              cmd=json.dumps(cmd), cancel_requested=0, pause_requested=0,
                              pause_auto=0, pause_manual=0, pause_since=None, pid=None,
                              finish_rc=None,
                              message=f"en marcha en {worker_name}"):
                return None
        if (job.get("kind") or "") == "test":
            _pause_for_test(worker_name)        # si toca, pausa los encodes en marcha
        mid = (bool(cfg.get("ssim_midcheck"))
               and (job.get("kind") or "") not in ("test", "bench"))
        return {"job_id": job["id"], "name": job["name"], "cmd": cmd,
                "out_path": out_path, "note": note or "", "preset": job["preset"],
                "kind": job.get("kind"),
                "path": job.get("path"), "ssim_midcheck": mid,
                "ssim_retry": bool(mid and cfg.get("ssim_retry")),
                "ssim_retry_step": int(cfg.get("ssim_retry_step")
                                        if cfg.get("ssim_retry_step") is not None else 5),
                "ssim_complete": bool(mid and cfg.get("ssim_complete")),
                "ssim_min": float(cfg.get("ssim_min")
                                  if cfg.get("ssim_min") is not None else 0.95),
                "ssim_skip_start": int(cfg.get("ssim_skip_start") if cfg.get("ssim_skip_start") is not None else 90),
                "ssim_skip_end": int(cfg.get("ssim_skip_end") if cfg.get("ssim_skip_end") is not None else 90)}
    finally:
        conn.close()


def move_job(job_id, direction):
    """Sube o baja un trabajo un puesto en la cola, tal como se ve en la web.

    La lista enseña los trabajos de todas las máquinas en un solo orden (cada
    máquina coge los suyos siguiendo ese mismo orden). Antes se intercambiaba
    con el vecino de la MISMA máquina y se renumeraban solo los de esa máquina:
    con varias, el trabajo a veces no se movía a la vista, y el resto quedaba
    barajado respecto a las demás.
    """
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return False, _T("no existe", "does not exist")
        if row["status"] != "queued":
            return False, _T("solo se puede mover lo que está en cola", "only queued jobs can be moved")
        rows = [dict(r) for r in conn.execute(
            "SELECT id, COALESCE(kind, '') AS kind FROM jobs WHERE status='queued'"
            " ORDER BY COALESCE(priority, id), id")]
        # las pruebas de velocidad están en la cola pero no se ven: el vecino
        # es el siguiente que SÍ se ve
        visibles = [r["id"] for r in rows if r["kind"] not in ("bench", "test")]
        i = visibles.index(job_id)
        j = i - 1 if direction == "up" else i + 1
        if j < 0 or j >= len(visibles):
            return False, _T("ya está en un extremo", "it is already at the end")
        # se materializa el orden de toda la cola y se intercambian los dos
        puesto = {r["id"]: k * 10 for k, r in enumerate(rows)}
        vecino = visibles[j]
        puesto[job_id], puesto[vecino] = puesto[vecino], puesto[job_id]
        conn.executemany("UPDATE jobs SET priority = ? WHERE id = ?",
                         [(p, jid) for jid, p in puesto.items()])
        conn.commit()
        return True, None
    finally:
        conn.close()


def set_job_worker(job_id, worker):
    """Cambia la máquina de un trabajo que aún no ha empezado."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return False, _T("no existe", "does not exist")
        if row["status"] != "queued":
            return False, _T("solo se puede cambiar mientras está en cola",
                             "it can only be changed while queued")
        conocidas = {r["name"] for r in conn.execute("SELECT name FROM workers")} | {LOCAL_WORKER}
        if worker not in conocidas:
            return False, _T("máquina desconocida", "unknown machine")
        preset = conn.execute("SELECT preset_full FROM jobs WHERE id = ?", (job_id,)).fetchone()[0]
        problema = encoder_problem(worker, preset or "")
        if problema:
            return False, problema
        conn.execute("UPDATE jobs SET worker = ?, message = NULL WHERE id = ?", (worker, job_id))
        conn.commit()
    finally:
        conn.close()
    if worker == LOCAL_WORKER:
        start_worker()
    return True, None


def performance():
    """Rendimiento medido por máquina y resolución (para la tabla de Ajustes)."""
    conn = db.connect()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT worker, width, height, fps, duration, seconds, in_size, out_size, finished,"
            " preset_name, preset_full, label, in_width, in_height, src FROM stats")]
    finally:
        conn.close()
    grupos = {}
    for r in rows:
        if not (r["width"] and r["height"]):
            continue
        # por perfil: un H.265 y un AV1 con el mismo nombre de resolución no se
        # parecen en nada, y la tabla se filtra por el perfil elegido. El codec
        # de origen entra en la clave: medir H.264 y H.265 en la misma máquina
        # y resolución da dos filas (el ratio es distinto), no una mezclada.
        src = (r.get("src") or "").strip().lower() or None
        clave = (r["preset_full"] or "", r["worker"] or "local", r["width"], r["height"], src)
        g = grupos.setdefault(clave, {"worker": clave[1], "width": r["width"],
                                      "height": r["height"], "src": src, "n": 0, "dur": 0.0,
                                      "seg": 0.0, "frames": 0.0, "size_in": 0,
                                      "size_out": 0, "last": 0,
                                      "preset": r["preset_name"] or r["preset_full"],
                                      "preset_full": r["preset_full"] or "",
                                      "label": r.get("label") or "",
                                      "in_w": r.get("in_width"), "in_h": r.get("in_height")})
        g["n"] += 1
        g["dur"] += r["duration"] or 0
        g["frames"] += (r["duration"] or 0) * (r["fps"] or 24)
        g["seg"] += r["seconds"] or 0
        g["size_in"] += r["in_size"] or 0
        g["size_out"] += r["out_size"] or 0
        g["last"] = max(g["last"], r["finished"] or 0)
        if not g["in_w"] and r.get("in_width"):
            g["in_w"], g["in_h"] = r["in_width"], r["in_height"]
    out = []
    kwh = price_kwh()
    watts = watts_map()
    for g in grupos.values():
        if not g["seg"]:
            continue
        fps_src = g["frames"] / g["seg"]
        vatios = watts.get(g["worker"])
        out.append({
            "worker": g["worker"], "width": g["width"], "height": g["height"],
            "fps": round(fps_src, 1),
            "ratio": round(g["size_out"] / g["size_in"], 3) if g["size_in"] and g["size_out"] else None,
            "samples": g["n"], "last": int(g["last"]), "preset": g["preset"],
            "preset_full": g["preset_full"], "label": g["label"],
            "src": g.get("src"),
            "in_width": g["in_w"], "in_height": g["in_h"],
            # lo que cuesta tener esa máquina convirtiendo una hora (sin IVA ni
            # el resto del consumo del equipo: solo los vatios configurados)
            "watts": vatios,
            "cost_hour": (vatios / 1000.0 * kwh) if (vatios and kwh) else None,
        })
    return sorted(out, key=lambda x: (x["worker"] != "local", x["worker"],
                                      x["preset_full"], x["height"], x.get("src") or ""))


def worker_owns(job_id, worker):
    """True/False si el trabajo es de esa máquina; None si no existe el trabajo."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT COALESCE(worker, ?) AS w FROM jobs WHERE id = ?",
                           (LOCAL_WORKER, job_id)).fetchone()
        if not row:
            return None
        return row["w"] == worker
    finally:
        conn.close()


def worker_progress(job_id, pct=None, fps=None, eta=None, message=None):
    conn = db.connect()
    row = conn.execute("SELECT status, cancel_requested, pause_requested, started"
                       " FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not row:
        conn.close()
        return {"ok": False, "cancel": True}
    fields = {}
    if row["started"] is None and (pct is not None or fps is not None):
        # primer reporte del agente: aquí empieza a contar el tiempo real
        fields["started"] = time.time()
    if pct is not None:
        fields["progress"] = max(0.0, min(100.0, float(pct)))
    if fps is not None:
        fields["fps"] = float(fps)
    if eta is not None:
        fields["eta"] = int(eta)
    # el agente, mientras está en pausa, solo repite «⏸ en pausa»: el motivo lo
    # escribe el servidor y no se puede perder en cada vuelta
    if message and message.strip() != "⏸ en pausa":
        fields["message"] = message[:200]
    if fields:
        _update(conn, job_id, **fields)
    cancelar = bool(row["cancel_requested"]) or row["status"] != "running"
    pausado = bool(row["pause_requested"]) and not cancelar
    conn.close()
    return {"ok": True, "cancel": cancelar, "pause": pausado}


def _wait_for_output(path, timeout=150):
    """Espera a que exista la salida escrita por otra máquina.

    La biblioteca está en el NAS por NFS: cuando el fichero lo crea un worker
    remoto, la caché de atributos del mini PC puede tardar decenas de segundos
    en verlo. Sin esto la verificación falla con "no existe la salida".
    """
    if not path:
        return None
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if os.path.exists(path) and os.path.getsize(path) > 0:
                return path
        except OSError:
            pass
        time.sleep(2)
    return None


# trabajos de agentes que se están cerrando ahora (verificar puede tardar
# minutos por NFS): el agente reintenta la entrega y no puede cerrarse dos veces
_closing = set()
_closing_lock = threading.Lock()


def worker_finish(job_id, rc, log_text="", requeue=False, wait=False):
    """El agente entrega el resultado de un trabajo.

    Se contesta enseguida y el cierre (esperar a ver la salida por NFS,
    verificarla) va en un hilo: dentro de la petición podían ser minutos, el
    agente se quedaba esperando con el hueco ocupado y, si se cansaba, el
    trabajo acababa marcado como perdido aunque estuviera bien. Lo entregado
    se apunta en la fila (finish_rc) para retomarlo si la app se reinicia a
    mitad. `wait=True` lo cierra antes de volver (pruebas).
    """
    with _closing_lock:
        if job_id in _closing:
            return True, None            # ya se está cerrando: entregado
        _closing.add(job_id)
    suelta = True
    try:
        conn = db.connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return False, _T("no existe ese trabajo", "no such job")
            job = dict(row)
            if job.get("status") != "running":
                # entrega repetida (el agente no vio la respuesta de la primera) o
                # un trabajo que ya se reencoló o canceló: nada que cerrar
                return True, None
            if requeue:
                # el agente se está parando (docker stop, actualización): lo ha
                # cortado y vuelve a la cola para hacerse entero
                _requeue_interrupted(conn, job, _T(f"{job.get('worker')} se paró",
                                                   f"{job.get('worker')} was stopped"))
                conn.commit()
                return True, None
            logs = [ln for ln in (log_text or "").splitlines() if ln.strip()][-25:]
            campos = {"finish_rc": int(rc) if rc is not None else -1, "log": "\n".join(logs)}
            if rc == 0 and not job.get("cancel_requested"):
                campos.update(progress=100.0, eta=0,
                              message="comprobando la conversión…")
            _update(conn, job_id, **campos)
        finally:
            conn.close()
        # el instante de cierre es AHORA (el agente acaba de terminar); esperar a
        # ver la salida por NFS puede tardar minutos y eso hinchaba los segundos
        fin = time.time()
        if wait:
            _finish_close(job_id, fin)
        else:
            suelta = False               # lo suelta el hilo al acabar
            threading.Thread(target=_finish_close, args=(job_id, fin), daemon=True,
                             name="cierre-%s" % job_id).start()
        return True, None
    finally:
        if suelta:
            with _closing_lock:
                _closing.discard(job_id)


def _finish_close(job_id, fin=None):
    """Cierra un trabajo ya entregado por su agente (ver worker_finish)."""
    procesado = False
    try:
        conn = db.connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row or row["status"] != "running" or row["finish_rc"] is None:
                return
            job = dict(row)
            rc = job["finish_rc"]
            logs = [ln for ln in (job.get("log") or "").splitlines() if ln.strip()]
            nota = ""
            for ln in logs:
                if ln.startswith("RF/ICQ bajado de "):
                    nota = " · " + ln[:160]
            if all(a in (job.get("cmd") or "") for a in DEINTERLACE_ARGS):
                nota = _T(" (desentrelazado)", " (deinterlaced)") + nota
            canceled = bool(job.get("cancel_requested"))
            if not canceled and rc == 0:
                _wait_for_output(job.get("out_path"))
            # tiempo en pausa: el agente no lo cuenta, lo acumula el servidor
            # (_close_job cierra la conexión que recibe)
            _close_job(conn, job, rc, job.get("out_path"), nota, logs, canceled,
                       bool(job.get("requeue_after_jf")), _sum_paused(job),
                       finished=fin or time.time())
            procesado = True
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    except Exception as e:  # noqa: BLE001
        try:
            conn = db.connect()
            _update_if(conn, job_id, "running", status="error", finished=time.time(),
                       message=f"no se pudo cerrar: {type(e).__name__}: {e}"[:250])
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            if procesado:
                conn = db.connect()
                _update(conn, job_id, finish_rc=None)
                conn.close()
        except Exception:  # noqa: BLE001
            pass
        with _closing_lock:
            _closing.discard(job_id)


def _resume_closings():
    """Al arrancar: lo que un agente entregó y no se llegó a cerrar (la app se
    reinició mientras se verificaba) se cierra ahora. Sin esto quedaba como
    «convirtiendo» sin nadie que lo llevara y acababa reencolado y convertido
    otra vez."""
    try:
        conn = db.connect()
        try:
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM jobs WHERE status = 'running' AND finish_rc IS NOT NULL")]
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return []
    for jid in ids:
        with _closing_lock:
            if jid in _closing:
                continue
            _closing.add(jid)
        threading.Thread(target=_finish_close, args=(jid,), daemon=True,
                         name="cierre-%s" % jid).start()
    return ids


_BOOT = time.time()


def _reap_stale(max_age=180, now=None):
    """Trabajos en máquinas que dejaron de dar señales: vuelven a la cola
    (antes quedaban en error) para hacerse enteros cuando la máquina vuelva.

    Recién arrancado el servidor no se da a nadie por muerto: si estuvo caído
    más de `max_age` (una actualización larga, un reinicio del NAS), el último
    latido de todos los agentes es de antes de la caída aunque sigan
    convirtiendo, y se les mataba el trabajo al volver.
    """
    now = now or time.time()
    if now - _BOOT < max_age + 60:
        return
    try:
        conn = db.connect()
        rows = [dict(r) for r in conn.execute(
            "SELECT j.*, w.last_seen AS w_seen FROM jobs j"
            " LEFT JOIN workers w ON w.name = j.worker"
            " WHERE j.status='running' AND j.worker IS NOT NULL AND j.worker != ?"
            " AND j.finish_rc IS NULL",
            (LOCAL_WORKER,))]
        for job in rows:
            if now - (job.get("w_seen") or 0) > max_age:
                _requeue_interrupted(conn, job, _T(
                    f"la máquina {job['worker']} dejó de responder",
                    f"machine {job['worker']} stopped responding"), count=True)
        conn.commit()
        conn.close()
    except Exception:  # noqa: BLE001
        pass
