"""Escaneo de la biblioteca con ffprobe + caché en SQLite."""
import json
import os
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import db, settings as cfg

ROOT = os.environ.get("LIBRARY_ROOT", "/media")
WORKERS = int(os.environ.get("SCAN_WORKERS", "6"))   # valor inicial; manda el ajuste
SCAN_ON_START = os.environ.get("SCAN_ON_START", "1") == "1"
SCAN_INTERVAL_H = float(os.environ.get("SCAN_INTERVAL_HOURS", "6"))

VIDEO_EXT = {
    ".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".mts", ".webm",
    ".wmv", ".flv", ".mpg", ".mpeg", ".ogv", ".divx", ".vob", ".rmvb",
}
# la carpeta de originales guardados no es biblioteca: si se escaneara, la app
# propondría volver a convertir las copias de seguridad
ORIGINALS_NAME = os.environ.get("ORIGINALS_DIR", "_Originales")

# carpetas que no son biblioteca. Las que empiezan por punto ya se saltan
# (.zfs de TrueNAS/ZFS y Unraid, .snapshots de btrfs/snapper, .snapshot de
# NetApp, .Recycle.Bin de Unraid…). Las instantáneas son lo peligroso: son la
# biblioteca entera repetida por cada copia (en un Synology, petabytes).
SKIP_DIRS = {
    "@eadir", "#recycle", "@tmp", "@recycle", ".trash-1000", ".trash",
    ".git", "lost+found", "system volume information", "$recycle.bin",
    "#snapshot",              # Synology (Btrfs, con «carpeta de instantáneas visible»)
    "@recently-snapshot",     # QNAP
    "~snapshot",              # NetApp y otros por SMB
    "@__thumb",               # miniaturas de QNAP
    ORIGINALS_NAME.lower(),
    "handbrake",              # salida de Codec Forge (HandBrake/Convertidos) dentro
    "convertidos",            # de la biblioteca: no es biblioteca, es ruido
}

# codec_name de ffprobe -> etiqueta normalizada
CODEC_MAP = {
    "hevc": "h265",
    "h264": "h264",
    "av1": "av1",
    "vp9": "vp9",
    "vp8": "vp8",
    "mpeg4": "mpeg4",
    "mpeg2video": "mpeg2",
    "mpeg1video": "mpeg1",
    "vc1": "vc1",
    "wmv3": "wmv3",
    "theora": "theora",
}

state = {
    "running": False,
    "total": 0,
    "done": 0,
    "skipped": 0,
    "errors": 0,
    "started": None,
    "finished": None,
    "error": None,
    "current": "",
    "active": 0,
}
_lock = threading.Lock()


def _set(**kw):
    with _lock:
        state.update(kw)


def status():
    with _lock:
        s = dict(state)
    if s["running"] and s["total"]:
        s["percent"] = round(s["done"] * 100 / s["total"], 1)
    else:
        s["percent"] = 100.0 if s["finished"] else 0.0
    return s


# carpetas que no se pudieron leer en el último recorrido (NFS caído, permisos)
_walk_errors = []


def _walk_error(err):
    _walk_errors.append(getattr(err, "filename", None) or str(err))


def _no_montadas():
    """Carpetas de primer nivel vacías o ilegibles: lo normal es que sea un
    montaje caído, no que se haya borrado todo. Lo que la caché tenga dentro
    no se toca hasta que vuelvan a tener algo."""
    try:
        tops = os.listdir(ROOT)
    except OSError:
        return None                       # ni la raíz se puede leer
    out = set()
    for d in tops:
        p = os.path.join(ROOT, d)
        if not os.path.isdir(p):
            continue
        try:
            if not os.listdir(p):
                out.add(p)
        except OSError:
            out.add(p)
    return out


def _walk():
    # Ajustes → Biblioteca → «Carpetas que no se escanean»: un nombre se salta
    # esté donde esté; una ruta con «/» (relativa a la biblioteca), solo esa
    nombres, rutas = set(), set()
    for x in cfg.scan_skip():
        (rutas if "/" in x else nombres).add(x.lower())
    for dirpath, dirnames, filenames in os.walk(ROOT, followlinks=False, onerror=_walk_error):
        rel = os.path.relpath(dirpath, ROOT)
        rel = "" if rel == "." else rel + "/"
        dirnames[:] = [
            d for d in dirnames
            if d.lower() not in SKIP_DIRS and not d.startswith(".")
            and d.lower() not in nombres and (rel + d).lower() not in rutas
        ]
        for fn in filenames:
            if fn.startswith("."):
                continue
            if os.path.splitext(fn)[1].lower() in VIDEO_EXT:
                yield os.path.join(dirpath, fn)


def _bit_depth(pix_fmt, raw_bits):
    try:
        if raw_bits and int(raw_bits) > 0:
            return int(raw_bits)
    except (TypeError, ValueError):
        pass
    if pix_fmt:
        m = re.search(r"p(\d{2,3})(?:le|be)?$", pix_fmt)
        if m:
            return int(m.group(1))
        if pix_fmt.startswith(("yuvj", "yuva", "gray")):
            return 8
    return None


def _hdr_label(stream):
    transfer = (stream.get("color_transfer") or "").lower()
    primaries = (stream.get("color_primaries") or "").lower()
    side = json.dumps(stream.get("side_data_list") or []).lower()
    if "dovi" in side or "dolby vision" in side:
        return "DV"
    if transfer == "smpte2084":
        return "HDR10"
    if transfer == "arib-std-b67":
        return "HLG"
    if primaries in ("bt2020",) and transfer not in ("", "bt709"):
        return "HDR"
    return None


def field_order(stream):
    """Orden de los campos según ffprobe; "" si no lo dice."""
    orden = (stream.get("field_order") or "").strip().lower()
    return "" if orden == "unknown" else orden


def _probe(path):
    cmd = ["ffprobe", "-v", "error", "-of", "json",
           "-show_format", "-show_streams", path]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return {"probe_ok": 0, "probe_error": "timeout"}
    if r.returncode != 0:
        err = (r.stderr or "ffprobe error").strip().splitlines()[-1][:300]
        return {"probe_ok": 0, "probe_error": err}
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        return {"probe_ok": 0, "probe_error": "json inválido"}

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"
              and not (s.get("disposition") or {}).get("attached_pic")), None)
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]

    def _lang(st):
        return ((st.get("tags") or {}).get("language") or "").strip().lower() or "und"

    def _br(st):
        tags = st.get("tags") or {}
        for raw in (st.get("bit_rate"), tags.get("BPS"), tags.get("BPS-eng")):
            try:
                val = _num(raw)
            except (TypeError, ValueError):
                val = None
            if val and val > 0:
                return int(val / 1000)
        return None

    audio_tracks = [{
        "lang": _lang(s),
        "codec": (s.get("codec_name") or "").lower(),
        "channels": _int(s.get("channels")) or 0,
        "bitrate": _br(s),
    } for s in audios]
    sub_tracks = [{
        "lang": _lang(s),
        "codec": (s.get("codec_name") or "").lower(),
        "forced": bool((s.get("disposition") or {}).get("forced")),
    } for s in subs]

    out = {
        "probe_ok": 1,
        "probe_error": None,
        "container": (fmt.get("format_name") or "").split(",")[0],
        "duration": _num(fmt.get("duration")),
        "bitrate": _int(fmt.get("bit_rate")),
        "acodecs": json.dumps(sorted({s.get("codec_name", "?") for s in audios})),
        "acount": len(audios),
        "audios": json.dumps(audio_tracks, ensure_ascii=False),
        "subs": json.dumps(sub_tracks, ensure_ascii=False),
    }
    if v:
        raw = v.get("codec_name")
        out.update({
            "vcodec": CODEC_MAP.get(raw, raw or "desconocido"),
            "vcodec_raw": raw or "desconocido",
            "vprofile": v.get("profile"),
            "pix_fmt": v.get("pix_fmt"),
            "bit_depth": _bit_depth(v.get("pix_fmt"),
                                    v.get("bits_per_raw_sample") or v.get("bits_per_encoded")),
            "width": _int(v.get("width")),
            "height": _int(v.get("height")),
            "hdr": _hdr_label(v),
            "field_order": field_order(v),
            "fps": _fps(v.get("avg_frame_rate") or v.get("r_frame_rate")),
        })
    else:
        out.update({"vcodec": "desconocido", "vcodec_raw": "sin pista de vídeo"})
    return out


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _int(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def _fps(expr):
    try:
        n, d = str(expr).split("/")
        if float(d) == 0:
            return None
        return round(float(n) / float(d), 3)
    except (ValueError, ZeroDivisionError):
        return _num(expr)


def _row(path):
    try:
        st = os.stat(path)
    except OSError as e:
        return None
    ext = os.path.splitext(path)[1].lower()
    return {
        "path": path,
        "dir": os.path.dirname(path),
        "name": os.path.basename(path),
        "ext": ext,
        "size": st.st_size,
        "mtime": st.st_mtime,
        "ctime": st.st_ctime,
    }


def _cached(conn, size, mtime, path):
    row = conn.execute(
        "SELECT size, mtime, audios, subs FROM files WHERE path = ? AND probe_ok = 1", (path,)
    ).fetchone()
    # audios o subs NULL = fila antigua sin pistas detalladas: hay que volver a sondear
    return (bool(row) and row["size"] == size
            and abs((row["mtime"] or 0) - mtime) < 1
            and row["audios"] is not None and row["subs"] is not None)


def _upsert(conn, row):
    """Guarda (o actualiza) la fila de un fichero sondeado en la caché."""
    conn.execute(
        """INSERT INTO files (path, dir, name, ext, size, mtime, ctime,
               duration, bitrate, container, vcodec, vcodec_raw, vprofile,
               pix_fmt, bit_depth, width, height, hdr, fps, acodecs, acount,
               audios, subs, field_order, probe_ok, probe_error, scanned_at)
           VALUES (:path, :dir, :name, :ext, :size, :mtime, :ctime,
               :duration, :bitrate, :container, :vcodec, :vcodec_raw, :vprofile,
               :pix_fmt, :bit_depth, :width, :height, :hdr, :fps, :acodecs, :acount,
               :audios, :subs, :field_order, :probe_ok, :probe_error, :scanned_at)
           ON CONFLICT(path) DO UPDATE SET
               dir=excluded.dir, name=excluded.name, ext=excluded.ext,
               size=excluded.size, mtime=excluded.mtime, ctime=excluded.ctime,
               duration=excluded.duration, bitrate=excluded.bitrate,
               container=excluded.container, vcodec=excluded.vcodec,
               vcodec_raw=excluded.vcodec_raw, vprofile=excluded.vprofile,
               pix_fmt=excluded.pix_fmt, bit_depth=excluded.bit_depth,
               width=excluded.width, height=excluded.height, hdr=excluded.hdr,
               fps=excluded.fps, acodecs=excluded.acodecs, acount=excluded.acount,
               audios=excluded.audios, subs=excluded.subs,
               field_order=excluded.field_order,
               probe_ok=excluded.probe_ok, probe_error=excluded.probe_error,
               scanned_at=excluded.scanned_at""",
        {k: row.get(k) for k in (
            "path", "dir", "name", "ext", "size", "mtime", "ctime",
            "duration", "bitrate", "container", "vcodec", "vcodec_raw",
            "vprofile", "pix_fmt", "bit_depth", "width", "height", "hdr",
            "fps", "acodecs", "acount", "audios", "subs", "field_order",
            "probe_ok", "probe_error", "scanned_at")},
    )


def probe_one(path):
    """Sondea UN fichero ya y actualiza su fila de la caché. Devuelve la fila
    (dict) o None si el fichero no existe. Sirve para filas antiguas sin el
    detalle de pistas: la web las pide al abrir el detalle."""
    row = _row(path)
    if not row:
        return None
    row.update(_probe(path))
    row["scanned_at"] = time.time()
    conn = db.connect()
    try:
        _upsert(conn, row)
        conn.commit()
    finally:
        conn.close()
    return row


def scan(force=False):
    # reservar el escaneo es atómico: dos peticiones a la vez no pueden lanzar
    # dos hilos que comparten contadores y limpieza de caché
    with _lock:
        if state["running"]:
            return False
        state.update(running=True, total=0, done=0, skipped=0, errors=0,
                     started=time.time(), finished=None, error=None, current="", active=0)

    def run():
        conn = db.connect()
        try:
            del _walk_errors[:]
            paths = list(_walk())
            _set(total=len(paths))
            seen = set()
            todo = []
            for p in paths:
                row = _row(p)
                if not row:
                    continue
                seen.add(p)
                if not force and _cached(conn, row["size"], row["mtime"], p):
                    _set(skipped=state["skipped"] + 1, done=state["done"] + 1)
                    continue
                todo.append(row)

            def work(row):
                res = _probe(row["path"])
                row.update(res)
                row["scanned_at"] = time.time()
                return row

            try:
                workers = int(cfg.get("scan_workers") or WORKERS)
            except (TypeError, ValueError):
                workers = WORKERS
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futures = [pool.submit(work, r) for r in todo]
                for fut in as_completed(futures):
                    try:
                        row = fut.result()
                    except Exception as e:  # noqa: BLE001
                        _set(errors=state["errors"] + 1, done=state["done"] + 1)
                        state["current"] = str(e)[:120]
                        continue
                    _upsert(conn, row)
                    if not row.get("probe_ok"):
                        _set(errors=state["errors"] + 1)
                    _set(done=state["done"] + 1, current=row["name"][:120])
                    if state["done"] % 25 == 0:
                        conn.commit()

            conn.commit()

            # limpia ficheros que ya no existen… salvo que lo que falte sea el
            # montaje: con la biblioteca sin montar (NFS caído al saltar un
            # escaneo) esto vaciaba la caché entera y había que reanalizarlo todo
            rows = conn.execute("SELECT path FROM files").fetchall()
            caidas = _no_montadas()
            ilegibles = [e.rstrip("/") + "/" for e in _walk_errors if e]
            if caidas is None or (rows and not seen):
                gone = []
                _set(error="biblioteca sin montar o vacía: se conserva lo que ya estaba analizado")
            else:
                fuera = [c.rstrip("/") + "/" for c in caidas] + ilegibles
                gone = [r["path"] for r in rows if r["path"] not in seen
                        and not any(r["path"].startswith(f) for f in fuera)]
            if gone:
                conn.executemany("DELETE FROM files WHERE path = ?", [(g,) for g in gone])
            db.set_meta(conn, "last_scan", time.time())
            db.set_meta(conn, "last_scan_files", len(seen))
            conn.commit()
        except Exception as e:  # noqa: BLE001
            _set(error=f"{type(e).__name__}: {e}")
        finally:
            conn.close()
            _set(running=False, finished=time.time(), current="")

    threading.Thread(target=run, daemon=True, name="scanner").start()
    return True


def maybe_scan_on_start():
    try:
        on_start = cfg.get("scan_on_start")
    except Exception:  # noqa: BLE001
        on_start = SCAN_ON_START
    if on_start:
        threading.Timer(2.0, lambda: scan(force=False)).start()
    # el rescaneo periódico no depende de «Escanear al arrancar»: con esa
    # casilla apagada el hilo no se lanzaba y no se rescaneaba nunca
    threading.Thread(target=_scheduler_loop, args=(SCAN_INTERVAL_H,),
                     daemon=True, name="scan-scheduler").start()


def _scheduler_loop(_hours):
    """Rescaneo incremental periódico (el intervalo se lee de los ajustes)."""
    # se despierta cada minuto y mira si ya toca: así un cambio del intervalo
    # en Ajustes (de 168 h a 1 h) vale al momento, no cuando venza el anterior
    ultimo = time.time()
    while True:
        time.sleep(60)
        if _scheduler_due(ultimo, time.time()):
            ultimo = time.time()
            try:
                scan(force=False)
            except Exception:  # noqa: BLE001
                pass


def _scheduler_due(ultimo, now):
    """¿Toca rescanear? El reloj cuenta desde el último escaneo que terminó
    (también los manuales y los que siguen a una conversión)."""
    try:
        hours = float(cfg.get("scan_interval_hours") or 0)
    except (TypeError, ValueError):
        hours = 0
    if hours <= 0 or state["running"]:
        return False
    return now - max(ultimo, state.get("finished") or 0) >= hours * 3600
