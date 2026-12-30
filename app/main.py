import asyncio
import csv
import io
import json
import time
import os
import urllib.parse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, bot, db, insights, jobs, scanner, settings, torrents, wizard, whatsnew
from . import version

ROOT = os.environ.get("LIBRARY_ROOT", "/media").rstrip("/")
STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")

CODEC_LABELS = {
    "av1": "AV1",
    "h265": "H.265 / HEVC",
    "h264": "H.264",
    "mpeg4": "MPEG-4",
    "mpeg2": "MPEG-2",
    "mpeg1": "MPEG-1",
    "vc1": "VC-1",
    "vp9": "VP9",
    "vp8": "VP8",
    "wmv3": "WMV3",
    "theora": "Theora",
    "desconocido": "Sin pista de vídeo",
}

SORTABLE = {
    "name": "name",
    "size": "size",
    "mtime": "mtime",
    "ctime": "ctime",
    "vcodec": "vcodec",
    "bit_depth": "bit_depth",
    "height": "height",
    "duration": "duration",
    "bitrate": "bitrate",
}

app = FastAPI(title="Codec Forge", docs_url="/api/docs")


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# los ratios origen→destino viven en jobs.py (ratio_for / estimated_saving)


def _scope_clause(scope, target="av1"):
    """Agrupa por codec de origen para la vista de pendientes.

    'other' = el codec moderno que NO es el destino (H.265→AV1 o AV1→H.265).
    """
    scope = (scope or "pending").lower()
    target = "hevc" if str(target).lower() in ("hevc", "h265") else "av1"
    other = "h265" if target == "av1" else "av1"
    if scope in ("other", "recompress"):
        return f"vcodec = '{other}'"
    if scope == "h265":
        return "vcodec = 'h265'"
    if scope == "av1":
        return "vcodec = 'av1'"
    if scope == "all":
        # "todo" = todo lo que no está ya en el codec de destino
        tgt = "av1" if target == "av1" else "h265"
        return f"COALESCE(vcodec,'') <> '{tgt}'"
    # por defecto: lo que no está ya en AV1/H.265
    return "COALESCE(vcodec,'') NOT IN ('av1','h265')"


def _rel_path(raw: str) -> str:
    p = (raw or "").strip().strip("/")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise HTTPException(400, jobs._T("ruta inválida", "invalid path"))
    return "/".join(parts)


def _abs(rel: str) -> str:
    return ROOT + ("/" + rel if rel else "")


def _codec_clause(sel):
    """Filtro de codec; 'desconocido' también cubre vcodec NULL en la BD."""
    if not sel:
        return "", []
    clauses = ["vcodec IN (%s)" % ",".join("?" * len(sel))]
    params = list(sel)
    if "desconocido" in sel:
        clauses.append("vcodec IS NULL")
    return "(" + " OR ".join(clauses) + ")", params


class LoginIn(BaseModel):
    user: str = ""
    password: str = ""


@app.get("/login")
def login_page():
    # sin acceso configurado no hay nada que pedir: a la app (una pestaña vieja
    # en /login parecía que la app tenía contraseña)
    if not auth.enabled():
        return RedirectResponse("/", status_code=303)
    return FileResponse(os.path.join(STATIC_DIR, "login.html"),
                        headers={"Cache-Control": "no-store"})


# intentos fallidos por IP: [fallos, bloqueado_hasta]
LOGIN_FALLOS = {}
LOGIN_MAX, LOGIN_VENTANA, LOGIN_CASTIGO = 5, 900, 300


@app.post("/api/login")
def login(req: LoginIn, request: Request, response: Response):
    ip = (request.client.host if request.client else "") or "?"
    ahora = time.time()
    estado = LOGIN_FALLOS.get(ip)
    if estado and estado[1] > ahora:
        faltan = max(1, int((estado[1] - ahora) / 60) + 1)
        raise HTTPException(429, jobs._T(f"demasiados intentos: espera {faltan} min",
                                       f"too many attempts: wait {faltan} min"))
    if not auth.check(req.user, req.password):
        fallos = (estado[0] if estado else 0) + 1
        bloqueo = ahora + LOGIN_CASTIGO if fallos >= LOGIN_MAX else 0.0
        LOGIN_FALLOS[ip] = [0 if bloqueo else fallos, bloqueo]
        if len(LOGIN_FALLOS) > 500:      # no crecer sin límite
            for k in [k for k, v in LOGIN_FALLOS.items()
                      if v[1] < ahora and v[0] == 0][:200]:
                LOGIN_FALLOS.pop(k, None)
        raise HTTPException(401, jobs._T("usuario o contraseña incorrectos", "wrong user or password"))
    LOGIN_FALLOS.pop(ip, None)
    response.set_cookie(auth.COOKIE, auth.issued(), max_age=auth.DAYS * 86400,
                        httponly=True, samesite="lax", path="/")
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@app.middleware("http")
async def _auth_mw(request: Request, call_next):
    """Acceso a la web y, aparte, token de los agentes.

    - Si el acceso está activado, todo pide sesión menos el login, lo estático
      y los agentes (que van por red local y no tienen navegador).
    - Si hay WORKER_TOKEN, las rutas /api/worker lo exigen siempre: sin él
      cualquiera podría reclamar un trabajo o darlo por terminado.
    """
    path = request.url.path
    # ojo: "/api/workers" (la lista para la web) NO es la API de los agentes
    if path == "/api/worker" or path.startswith("/api/worker/"):
        if not auth.worker_ok(request.headers.get(auth.WORKER_HEADER)):
            return JSONResponse({"detail": "token de agente incorrecto"}, status_code=401)
        return await call_next(request)
    if not auth.enabled():
        return await call_next(request)
    if (path.startswith("/static") or path in ("/login", "/favicon.ico", "/api/login", "/api/logout")):
        return await call_next(request)
    if auth.valid(request.cookies.get(auth.COOKIE)):
        return await call_next(request)
    if path.startswith("/api"):
        return JSONResponse({"detail": "no autorizado"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


def _init():
    db.init()
    try:
        jobs.backfill_stats()
    except Exception:  # noqa: BLE001
        pass
    try:
        jobs.prune_finished()
    except Exception:  # noqa: BLE001
        pass
    jobs._compat_cleanup(startup=True)     # copias MP4 caducadas o a medias
    jobs.start_worker()
    bot.start()                  # comandos del bot (/status)
    scanner.maybe_scan_on_start()


_init()


@app.on_event("shutdown")
def _al_cerrar():
    # contenedor parándose: lo que convierte este servidor vuelve a la cola
    try:
        jobs.on_shutdown()
    except Exception:  # noqa: BLE001
        pass


@app.middleware("http")
async def _idioma_peticion(request, call_next):
    """Si en Ajustes el idioma está en automático, los mensajes del servidor
    (los que la web enseña como aviso) salen en el idioma del navegador."""
    jobs.set_request_lang(request.headers.get("accept-language") or "")
    return await call_next(request)


# ficheros con una conversión terminada cuyo original no se ha sustituido
DONE_UNREPLACED = ("path IN (SELECT path FROM jobs WHERE status = 'done'"
                   " AND COALESCE(replaced, 0) = 0"
                   " AND COALESCE(kind, '') NOT IN ('bench', 'test'))")


def _files_where(base, sel, q, recursive, hide_converted=False):
    """Filtro de la lista de ficheros: solo este nivel, o todo el subárbol si
    recursive=1, más los códecs marcados y la búsqueda."""
    if recursive:
        where = ["path LIKE ? ESCAPE '\\'"]
        params = [_esc(base) + "/%"]
    else:
        where = ["dir = ?"]
        params = [base]
    clause, cparams = _codec_clause(sel)
    if clause:
        where.append(clause)
        params.extend(cparams)
    if q:
        where.append("name LIKE ? ESCAPE '\\'")
        params.append("%" + _esc(q) + "%")
    if hide_converted:
        where.append("NOT (" + DONE_UNREPLACED + ")")
    return " AND ".join(where), params


@app.get("/api/browse")
def browse(
    path: str = "",
    codecs: str = "",
    q: str = "",
    sort: str = "name",
    order: str = "asc",
    offset: int = 0,
    limit: int = 300,
    recursive: bool = False,
    hide_converted: bool = False,
):
    rel = _rel_path(path)
    base = _abs(rel)
    sel = [c for c in (codecs or "").split(",") if c]
    sort_col = SORTABLE.get(sort, "name")
    direction = "DESC" if str(order).lower() == "desc" else "ASC"
    limit = max(1, min(limit, 2000))

    conn = db.connect()
    try:
        like = _esc(base) + "/%"
        rows = conn.execute(
            "SELECT path, size, vcodec, bit_depth, height, hdr FROM files "
            "WHERE path LIKE ? ESCAPE '\\'",
            (like,),
        ).fetchall()

        # estadísticas del subárbol + agregado por subcarpeta
        ocultos = set()
        if hide_converted:
            ocultos = {r["path"] for r in conn.execute(
                "SELECT DISTINCT path FROM jobs WHERE status = 'done'"
                " AND COALESCE(replaced, 0) = 0"
                " AND COALESCE(kind, '') NOT IN ('bench', 'test')")}
        stats = {}
        dirs_map = {}
        total_count = 0
        total_size = 0
        sel_count = 0
        sel_size = 0
        for r in rows:
            if hide_converted and r["path"] in ocultos:
                continue
            codec = r["vcodec"] or "desconocido"
            total_count += 1
            total_size += r["size"] or 0
            st = stats.setdefault(codec, {"codec": codec, "count": 0, "size": 0})
            st["count"] += 1
            st["size"] += r["size"] or 0
            if not sel or codec in sel:
                sel_count += 1
                sel_size += r["size"] or 0
            rest = r["path"][len(base) + 1:]
            if "/" in rest:
                top = rest.split("/", 1)[0]
                d = dirs_map.setdefault(top, {"name": top, "count": 0, "size": 0,
                                              "codecs": {}, "files": 0, "vsize": 0})
                d["count"] += 1
                d["size"] += r["size"] or 0
                d["codecs"][codec] = d["codecs"].get(codec, 0) + 1

        wsql, params = _files_where(base, sel, q, recursive, hide_converted)
        count = conn.execute(f"SELECT COUNT(*) c FROM files WHERE {wsql}", params).fetchone()["c"]
        hidden = 0
        if hide_converted:
            wsql_all, params_all = _files_where(base, sel, q, recursive)
            hidden = conn.execute(f"SELECT COUNT(*) c FROM files WHERE {wsql_all}",
                                  params_all).fetchone()["c"] - count
        seed_orden = sort == "seed" and bool(torrents.config()["clients"])
        if seed_orden:
            # el tiempo compartido no está en SQLite: se ordena en memoria
            frows = conn.execute(
                f"SELECT * FROM files WHERE {wsql} ORDER BY name ASC", params).fetchall()
        else:
            frows = conn.execute(
                f"SELECT * FROM files WHERE {wsql} ORDER BY {sort_col} {direction}, name ASC "
                f"LIMIT ? OFFSET ?",
                params + [limit, max(0, offset)],
            ).fetchall()

        files = []
        for r in frows:
            d = dict(r)
            d["acodecs"] = json.loads(d.get("acodecs") or "[]")
            # sin el detalle de pistas (fila de antes de la 1.5.3): la web lo
            # pide al abrir el fichero en vez de enseñar «sin subtítulos»
            d["tracks_ok"] = d.get("audios") is not None and d.get("subs") is not None
            d["audios"] = json.loads(d.get("audios") or "[]")
            d["subs"] = json.loads(d.get("subs") or "[]")
            d["vcodec"] = d.get("vcodec") or "desconocido"
            d["rel"] = d["path"][len(ROOT) + 1:]
            # subcarpeta relativa: la web la muestra cuando se listan subcarpetas
            d["folder"] = d["dir"][len(base) + 1:] if len(d["dir"]) > len(base) else ""
            files.append(d)

        seed = torrents.snapshot()
        if seed["configured"] and seed["ok"]:
            hits = torrents.annotate([f["path"] for f in files], seed)
            limite = seed["min_days"] * 86400
            for f in files:
                h = hits.get(f["path"])
                f["seed_seconds"] = h["seconds"] if h else None
                f["seed_torrent"] = h["name"] if h else ""
                f["seed_below"] = bool(h and limite and h["seconds"] < limite)
            if seed_orden:
                con = lambda f: (f.get("seed_seconds") is None,
                                 (f.get("seed_seconds") or 0) * (1 if direction == "ASC" else -1),
                                 (f.get("name") or "").lower())
                files.sort(key=con)
                files = files[max(0, offset): max(0, offset) + limit]
        else:
            for f in files:
                f["seed_seconds"] = None
                f["seed_torrent"] = ""
                f["seed_below"] = False
            if seed_orden:
                files = files[max(0, offset): max(0, offset) + limit]

        crumbs = [{"name": jobs._T("Biblioteca", "Library"), "path": ""}]
        acc = []
        for part in ([p for p in rel.split("/") if p] if rel else []):
            acc.append(part)
            crumbs.append({"name": part, "path": "/".join(acc)})

        dirs = sorted(dirs_map.values(), key=lambda d: d["name"].lower())
        last_scan = db.get_meta(conn, "last_scan")
    finally:
        conn.close()

    return {
        "path": rel,
        "crumbs": crumbs,
        "dirs": dirs,
        "files": files,
        "total": count,
        "offset": offset,
        "limit": limit,
        "recursive": recursive,
        "hidden_converted": hidden,
        "stats": sorted(stats.values(), key=lambda s: -s["size"]),
        "total_count": total_count,
        "total_size": total_size,
        "sel_count": sel_count,
        "sel_size": sel_size,
        "labels": CODEC_LABELS,
        "scan": scanner.status(),
        "last_scan": float(last_scan) if last_scan else None,
        "root": ROOT,
        "seed": {"configured": seed["configured"], "ok": seed["ok"],
                 "error": seed["error"], "min_days": seed["min_days"]},
    }

@app.get("/api/browse/paths")
def browse_paths(path: str = "", codecs: str = "", q: str = "", recursive: bool = False,
                 hide_converted: bool = False):
    """Todos los ficheros de la vista actual (mismos filtros que /api/browse,
    sin paginar), para que «seleccionar todo» no se quede en los cargados."""
    base = _abs(_rel_path(path))
    sel = [c for c in (codecs or "").split(",") if c]
    wsql, params = _files_where(base, sel, q, recursive, hide_converted)
    conn = db.connect()
    try:
        rows = conn.execute(f"SELECT path, size FROM files WHERE {wsql}", params).fetchall()
    finally:
        conn.close()
    return {"files": [{"path": r["path"], "size": r["size"] or 0} for r in rows]}


@app.get("/api/scan/status")
def scan_status():
    return scanner.status()


class JobRequest(BaseModel):
    paths: list[str]
    preset: str
    worker: str = jobs.LOCAL_WORKER
    # pistas elegidas a mano: {ruta: {"audio": [...], "subs": [...]}}
    tracks: dict[str, dict] | None = None


class WorkerReq(BaseModel):
    worker: str
    host: str = ""
    version: str = ""
    job_id: int | None = None
    job_ids: list[int] | None = None      # agentes 4+: todos los que convierte ahora
    encoders: list[str] | None = None     # agentes nuevos: codificadores de su HandBrake
    extra: bool = False                   # agente lleno: pide hueco extra (pruebas)


class WorkerProgress(BaseModel):
    worker: str
    pct: float | None = None
    fps: float | None = None
    eta: int | None = None
    message: str | None = None


class WorkerFinish(BaseModel):
    worker: str
    rc: int | None = None
    log: str = ""
    requeue: bool = False          # agentes 5+: se paraba y lo cortó a medias


@app.post("/api/worker/heartbeat")
def worker_heartbeat(req: WorkerReq):
    try:
        v = int(req.version or 0)
    except (TypeError, ValueError):
        v = 0
    # solo los agentes nuevos informan de su trabajo en curso
    jobs.touch_worker(req.worker, req.host, req.version, req.job_id, reports_jobs=v >= 2,
                      encoders=req.encoders, job_ids=req.job_ids if v >= 4 else None)
    return {"ok": True, "local": jobs.LOCAL_WORKER, "slots": jobs.worker_slots(req.worker),
            "test_slot": jobs.test_slot(req.worker)}


@app.post("/api/worker/claim")
def worker_claim(req: WorkerReq):
    jobs.touch_worker(req.worker, req.host, req.version, encoders=req.encoders)
    # `slots`: cuántos puede llevar a la vez (los agentes 4+ piden hasta llenarlos)
    # `test_slot`: puede pedir una prueba extra estando lleno (agentes 7+)
    return {"job": jobs.claim(req.worker, extra=req.extra),
            "slots": jobs.worker_slots(req.worker),
            "test_slot": jobs.test_slot(req.worker)}


@app.post("/api/worker/{job_id}/progress")
def worker_progress(job_id: int, req: WorkerProgress):
    if not req.worker:
        raise HTTPException(400, "falta el nombre de la máquina")
    dueno = jobs.worker_owns(job_id, req.worker)
    if dueno is None:
        raise HTTPException(404, "no existe ese trabajo")
    if not dueno:
        raise HTTPException(403, "ese trabajo no es de esa máquina")
    jobs.touch_worker(req.worker)
    return jobs.worker_progress(job_id, req.pct, req.fps, req.eta, req.message)


@app.get("/api/worker/tasks")
def worker_tasks(worker: str):
    """Lo que ese agente puede hacer mientras está libre (análisis de calidad)."""
    return {"tasks": jobs.pending_ssim(worker)}


class SsimIn(BaseModel):
    worker: str = ""
    ssim: float | None = None
    error: str = ""
    frags: list | None = None


@app.post("/api/worker/{job_id}/ssim")
def worker_ssim(job_id: int, body: SsimIn):
    if not body.worker:
        raise HTTPException(400, "falta el nombre de la máquina")
    dueno = jobs.worker_owns(job_id, body.worker)
    if dueno is None:
        raise HTTPException(404, "no existe ese trabajo")
    if not dueno:
        raise HTTPException(403, "ese trabajo no es de esa máquina")
    jobs.save_ssim(job_id, body.ssim, (body.error or None), frags=body.frags)
    return {"ok": True}


@app.post("/api/worker/{job_id}/finish")
def worker_finish(job_id: int, req: WorkerFinish):
    if not req.worker:
        raise HTTPException(400, "falta el nombre de la máquina")
    dueno = jobs.worker_owns(job_id, req.worker)
    if dueno is None:
        raise HTTPException(404, "no existe ese trabajo")
    if not dueno:
        raise HTTPException(403, "ese trabajo no es de esa máquina")
    jobs.touch_worker(req.worker)
    ok, err = jobs.worker_finish(job_id, req.rc, req.log, requeue=req.requeue)
    if not ok:
        raise HTTPException(404, err or jobs._T("no existe ese trabajo", "no such job"))
    return {"ok": True}


@app.get("/api/workers")
def workers_list():
    return {"workers": jobs.workers_status(), "local": jobs.LOCAL_WORKER}


class SettingsIn(BaseModel):
    values: dict = {}


@app.get("/api/version")
def api_version():
    return {"version": version.__version__}


class WhatsNewSeenIn(BaseModel):
    versions: list[str] = Field(default_factory=list, max_length=200)


@app.get("/api/whats-new")
def whats_new(all: bool = False):
    """Novedades que le toca ver al navegador. Con all=1, todas las versiones."""
    rels = whatsnew.available() if all else whatsnew.unseen()
    return {"current": version.__version__, "releases": rels,
            "seen": whatsnew.seen_versions()}


@app.post("/api/whats-new/seen")
def whats_new_seen(body: WhatsNewSeenIn):
    return {"seen": whatsnew.mark_seen(body.versions)}


class SeedPathsIn(BaseModel):
    paths: list[str] = Field(default_factory=list, max_length=2000)


@app.get("/api/seed/status")
def seed_status():
    """Prueba de la conexión con qBittorrent/Transmission (botón de ajustes)."""
    return torrents.status()


@app.post("/api/seed/check")
def seed_check(body: SeedPathsIn):
    """De `paths`, los que aún no llegan al mínimo de días compartiendo."""
    return torrents.check(body.paths)


def _url_sin_credenciales(u):
    """Quita usuario:contraseña de una URL antes de mandarla al navegador."""
    try:
        p = urllib.parse.urlsplit(u or "")
        if p.username is None and p.password is None:
            return u
        host = p.hostname or ""
        if ":" in host:
            host = "[" + host + "]"
        if p.port:
            host += ":" + str(p.port)
        return urllib.parse.urlunsplit((p.scheme, host, p.path, p.query, p.fragment))
    except (ValueError, TypeError):
        return ""


@app.get("/api/settings")
def settings_get():
    data = settings.get_all()
    for k in ("qb_url", "tr_url"):
        data[k] = _url_sin_credenciales(data.get(k) or "")
    data["jellyfin_key"] = ""          # los secretos no salen al navegador
    data["jellyfin_key_set"] = bool(settings.get("jellyfin_key"))
    data["emby_key"] = ""
    data["emby_key_set"] = bool(settings.get("emby_key"))
    data["plex_token"] = ""
    data["plex_token_set"] = bool(settings.get("plex_token"))
    data["telegram_token"] = ""
    data["telegram_token_set"] = bool(jobs.tg_token())
    data["auth_pass"] = ""
    data["auth_pass_set"] = bool(settings.get("auth_pass"))
    data["auth_secret"] = ""
    data["qb_pass"] = ""
    data["qb_pass_set"] = bool(settings.get("qb_pass"))
    data["tr_pass"] = ""
    data["tr_pass_set"] = bool(settings.get("tr_pass"))
    # sin usuario/contraseña guardados no se puede pedir acceso
    data["auth_ready"] = bool(settings.get("auth_user") and settings.get("auth_pass"))
    data["originals_problem"] = jobs.originals_problem()
    # los defaults también salen al navegador: nada de secretos de entorno ahí
    defaults = dict(settings.DEFAULTS)
    for secreto in ("jellyfin_key", "emby_key", "plex_token", "telegram_token",
                    "auth_pass", "auth_secret", "qb_pass", "tr_pass"):
        defaults[secreto] = ""
    return {"settings": data, "defaults": defaults}


@app.put("/api/settings")
def settings_put(body: SettingsIn):
    values = dict(body.values or {})
    # vacío = no cambiar; "__clear__" = borrar la clave
    for secreto in ("jellyfin_key", "emby_key", "plex_token", "telegram_token",
                    "qb_pass", "tr_pass"):
        key = values.pop(secreto, None)
        if key == "__clear__":
            values[secreto] = ""
        elif key:
            values[secreto] = key
    values.pop("auth_secret", None)                 # lo gestiona el servidor
    pw = values.pop("auth_pass", None)
    user = values.get("auth_user")
    if pw == "__clear__":
        values.update({"auth_pass": "", "auth_enabled": False})
    elif pw:
        values.update(auth.set_password(user if user is not None else settings.get("auth_user"), pw))
    elif user is not None and str(user).strip() != (settings.get("auth_user") or "") \
            and settings.get("auth_pass"):
        # la contraseña guardada va atada al usuario: sin reescribirla no se
        # puede cambiar el nombre. Antes esto borraba la contraseña y apagaba
        # el acceso sin decir nada, con un «Ajustes guardados».
        raise HTTPException(400, jobs._T(
            "para cambiar el usuario hay que escribir también la contraseña (la guardada va unida al nombre)",
            "to change the user you must also type the password (the saved one is tied to the name)"))
    notas = []
    data = settings.update(values, notas)
    data["jellyfin_key"] = ""
    data["jellyfin_key_set"] = bool(settings.get("jellyfin_key"))
    data["emby_key"] = ""
    data["emby_key_set"] = bool(settings.get("emby_key"))
    data["plex_token"] = ""
    data["plex_token_set"] = bool(settings.get("plex_token"))
    data["telegram_token"] = ""
    data["telegram_token_set"] = bool(jobs.tg_token())
    data["auth_pass"] = ""
    data["auth_pass_set"] = bool(settings.get("auth_pass"))
    data["auth_secret"] = ""
    data["qb_pass"] = ""
    data["qb_pass_set"] = bool(settings.get("qb_pass"))
    data["tr_pass"] = ""
    data["tr_pass_set"] = bool(settings.get("tr_pass"))
    bot.start()                     # por si se acaba de poner el token del bot
    data["auth_ready"] = bool(settings.get("auth_user") and settings.get("auth_pass"))
    data["originals_problem"] = jobs.originals_problem()   # la web repinta con esto
    # lo que se descartó o se ajustó, en el idioma de la web
    return {"settings": data,
            "notes": [{"key": n["key"], "text": jobs._T(n["es"], n["en"])} for n in notas]}


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Los navegadores lo piden siempre en la raíz: el mismo icono que la web."""
    return FileResponse(os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "favicon.svg"),
                        media_type="image/svg+xml")


@app.get("/api/presets")
def presets():
    data = jobs.visible_presets()
    elegido = (settings.get("default_preset") or "").strip()
    return {
        "presets": data,
        "hidden": len(jobs.hidden_presets()),
        # el de Ajustes → Conversión si sigue existiendo; si no, el primero propio
        "default": next((p["full"] for p in data if p["full"] == elegido), None)
        or next((p["full"] for p in data if p["mine"]), None)
        or next((p["full"] for p in data), None),
    }


@app.get("/api/worker/presets")
def worker_presets():
    """Los perfiles para los agentes, bajo su propia ruta: con «pedir usuario
    y contraseña» activado, /api/presets/file exige sesión y los agentes (que
    no tienen navegador) se quedaban sin perfiles y fallaba toda su cola."""
    return FileResponse(jobs.presets_path(), media_type="application/json",
                        filename="presets.json")


@app.get("/api/presets/file")
def presets_file():
    """El presets.json efectivo (GUI + importados), para que las máquinas
    remotas trabajen con el mismo fichero."""
    return FileResponse(jobs.presets_path(), media_type="application/json",
                        filename="presets.json")


class PresetImport(BaseModel):
    data: str = ""
    replace: bool = False


@app.post("/api/presets/import")
def presets_import(body: PresetImport):
    if not body.data.strip():
        raise HTTPException(400, jobs._T("el fichero está vacío", "the file is empty"))
    res, err = jobs.import_presets(body.data, replace=body.replace)
    if err:
        raise HTTPException(400, err)
    return res


@app.post("/api/presets/import/clear")
def presets_import_clear():
    ok, err = jobs.clear_imported()
    if not ok:
        raise HTTPException(409, err)
    return {"ok": True}


class PresetEdit(BaseModel):
    full: str = ""
    quality: float | None = None
    speed: str = ""
    name: str = ""


@app.post("/api/presets/edit")
def presets_edit(body: PresetEdit):
    """Cambia CRF y/o velocidad de un perfil y lo guarda."""
    res, err = jobs.edit_preset(body.full, body.quality, body.speed, body.name)
    if err:
        raise HTTPException(400, err)
    return res


class PresetOrder(BaseModel):
    order: list[str] = []


@app.post("/api/presets/order")
def presets_order(body: PresetOrder):
    """Guarda el orden de la lista de perfiles elegido en la web."""
    return {"order": jobs.set_preset_order(body.order)}


class FilePath(BaseModel):
    path: str


@app.post("/api/files/tracks")
def file_tracks(body: FilePath):
    """Vuelve a leer las pistas de un fichero de la biblioteca y actualiza la caché."""
    full = jobs.library_path(body.path)
    if not full:
        raise HTTPException(400, jobs._T("ruta fuera de la biblioteca", "path outside the library"))
    row = scanner.probe_one(full)
    if not row:
        raise HTTPException(404, jobs._T("no encuentro ese fichero", "file not found"))
    if not row.get("probe_ok"):
        raise HTTPException(409, row.get("probe_error") or jobs._T("ffprobe no pudo leerlo",
                                                                  "ffprobe could not read it"))
    return {"audios": json.loads(row.get("audios") or "[]"),
            "subs": json.loads(row.get("subs") or "[]"),
            "acodecs": json.loads(row.get("acodecs") or "[]"),
            "acount": row.get("acount") or 0}


class PresetDelete(BaseModel):
    full: str = ""
    force: bool = False


@app.post("/api/presets/restore")
def presets_restore():
    """Vuelve a enseñar los perfiles de fábrica que se quitaron."""
    return {"restored": jobs.restore_hidden_presets()}


@app.get("/api/presets/usage")
def presets_usage(full: str = ""):
    """Trabajos que usan el perfil: para avisar antes de borrarlo."""
    return jobs.preset_usage((full or "").strip().strip("/"))


@app.post("/api/presets/delete")
def presets_delete(body: PresetDelete):
    """Borra un perfil importado, o quita de la lista uno de presets.json.

    Sin force, si hay trabajos en cola o en marcha con ese perfil no
    borra (409); con force los cancela y borra igualmente.
    """
    uso = jobs.preset_usage(body.full)
    if not body.force and (uso["activos"] or uso["tunes"]):
        raise HTTPException(409, jobs._T(
            "hay trabajos en cola o en marcha con ese perfil",
            "jobs are queued or running with that profile"))
    ok, err = jobs.delete_preset(body.full, force=body.force)
    if err:
        raise HTTPException(400, err)
    return {"ok": ok, "usage": uso}


class PresetCreate(BaseModel):
    base: str = ""                 # perfil del que se parte (ruta completa)
    fields: dict = {}              # campos del formulario; los que falten se heredan


@app.get("/api/presets/creator")
def presets_creator():
    """Opciones del formulario de creación (codificadores, rangos, velocidades…)."""
    return jobs.creator_options()


@app.post("/api/presets/create")
def presets_create(body: PresetCreate):
    """Crea un perfil en «Importados» a partir de otro, cambiando solo lo pedido."""
    res, err = jobs.create_preset(body.base, body.fields)
    if err:
        raise HTTPException(400, err)
    return res


class WizardIn(BaseModel):
    paths: list[str] = []
    worker: str = jobs.LOCAL_WORKER
    codec: str = "av1"
    goal: str = "balanced"
    encoder: str | None = None
    resolution: str = ""


@app.post("/api/presets/wizard")
def presets_wizard(body: WizardIn):
    """Propuesta de perfil para unos ficheros (asistente de la Biblioteca)."""
    if not body.paths:
        raise HTTPException(400, jobs._T("sin ficheros seleccionados", "no files selected"))
    return wizard.propose(body.paths, body.worker, body.codec, body.goal,
                          body.encoder, body.resolution)


class WizardCreate(BaseModel):
    fields: dict = {}


@app.post("/api/presets/wizard/create")
def presets_wizard_create(body: WizardCreate):
    """Crea el perfil del asistente en «Importados»."""
    try:
        res, err = wizard.create(body.fields)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if err:
        raise HTTPException(400, err)
    return res


class PresetUpdate(BaseModel):
    full: str = ""
    fields: dict = {}


@app.post("/api/presets/update")
def presets_update(body: PresetUpdate):
    """Guarda el formulario de creación sobre un perfil (importado) o crea una
    copia en «Importados» si el perfil es de HandBrake (solo lectura)."""
    res, err = jobs.replace_preset(body.full, body.fields)
    if err:
        raise HTTPException(400, err)
    return res


@app.post("/api/presets/test")
def presets_test(body: PresetCreate):
    """Convierte 5 s de un vídeo sintético con el perfil, sin guardarlo."""
    return jobs.test_preset(body.base, body.fields)


class PresetStats(BaseModel):
    full: str = ""


@app.post("/api/presets/stats/clear")
def presets_stats_clear(body: PresetStats):
    """Borra las medidas de ESE perfil (tiempos y pesos). El historial no se toca."""
    deleted = jobs.clear_preset_stats(body.full)
    return {"deleted": deleted}


class RelinkRequest(BaseModel):
    path: str


@app.get("/api/jobs")
def job_list(filter: str = "", limit: int = 200, logs: str = "", q: str = ""):
    """Cola por páginas: la web pide más al deslizar. `counts` cuenta todos los
    trabajos de cada filtro (no solo los devueltos); `found`, los que además se
    llaman como `q`, y `total`, los del filtro y la búsqueda."""
    if filter not in jobs.JOB_FILTERS:
        filter = ""
    limit = max(1, min(limit, 5000))
    counts = jobs.job_counts()
    found = jobs.job_counts(q) if q.strip() else counts
    abiertos = {int(x) for x in logs.split(",") if x.strip().isdigit()}
    lista = jobs.list_jobs(limit, filter, logs=abiertos, q=q)
    # la cola entera, reaprovechando la lectura si ya viene completa y sin búsqueda
    completa = lista if filter == "" and not q.strip() and found[""] <= limit else None
    return {"jobs": lista, "system": jobs.status(),
            "queue": insights.cola(completa)["queue"],
            "counts": counts, "found": found, "total": found[filter], "filter": filter, "limit": limit}


@app.get("/api/summary")
def api_summary():
    """Lo ya conseguido (para la pestaña Inicio) y cómo va la cola."""
    return insights.summary()


@app.get("/api/missing")
def api_missing():
    """Trabajos en espera cuyo original ya no está, con posibles rutas nuevas."""
    return {"missing": insights.faltan()}


@app.post("/api/missing/{job_id}/relink")
def api_relink(job_id: int, req: RelinkRequest):
    """Repunta el trabajo a la ruta nueva que se le diga."""
    try:
        return insights.reanudar(job_id, req.path)
    except KeyError:
        raise HTTPException(404, jobs._T("trabajo no encontrado", "job not found"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/jobs")
def job_create(req: JobRequest):
    if not req.paths:
        raise HTTPException(400, jobs._T("sin ficheros seleccionados", "no files selected"))
    try:
        ids, skipped = jobs.enqueue(req.paths, req.preset, req.worker, sels=req.tracks)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"created": len(ids), "ids": ids, "skipped": skipped}


class TestRequest(BaseModel):
    paths: list[str]
    preset: str
    worker: str = jobs.LOCAL_WORKER
    launch: str = ""          # marca de la tanda: la web reconoce con ella las que se preparan


class TuneRequest(BaseModel):
    preset: str
    path: str
    worker: str = "local"
    target: float | None = None
    margin: float | None = None
    result_preset_name: str | None = None


@app.post("/api/tunes")
def tune_create(req: TuneRequest):
    """Afinar un perfil: busca el RF que da el SSIM objetivo (± margen)."""
    try:
        cfg = settings.get_all()
        target = req.target
        margin = req.margin
        if target is None:
            target = float(cfg.get("tune_target", 0.98))
        if margin is None:
            margin = float(cfg.get("tune_margin", 0.005))
        return {"tune": jobs.start_tune(req.preset, req.path, req.worker,
                                        target, margin, background=True,
                                        result_preset_name=req.result_preset_name)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/tunes")
def tune_list(limit: int = 20):
    return {"tunes": jobs.list_tunes(limit)}


@app.delete("/api/tunes/{tune_id}")
def tune_cancel(tune_id: int):
    ok, err = jobs.cancel_tune(tune_id)
    if err:
        raise HTTPException(409, err)
    return {"ok": ok}


@app.post("/api/tests")
def test_create(req: TestRequest):
    """Pruebas de conversión: tres fragmentos de 20 s repartidos por cada vídeo."""
    if not req.paths:
        raise HTTPException(400, jobs._T("sin ficheros seleccionados", "no files selected"))
    try:
        ids, skipped = jobs.start_test(req.paths, req.preset, req.worker,
                                       launch=req.launch[:40] or "api")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    # los mismos avisos de imagen que enseña el panel de «Convertir»
    saltados = {s["path"] for s in skipped}
    avisos, notas = [], []
    for p in dict.fromkeys(jobs.library_path(x) for x in req.paths) if ids else ():
        if p and p not in saltados:
            avisos += [a for a in jobs.hdr_warnings(p, req.preset) if a not in avisos]
            notas += [n for n in jobs.video_notes(p, req.preset) if n not in notas]
    return {"created": len(ids), "ids": ids, "skipped": skipped,
            "warnings": avisos, "notes": notas}


@app.get("/api/tests")
def test_list(limit: int = 50, filter: str = "", q: str = ""):
    """Pruebas por páginas: la web pide más al deslizar. `all` son todas las
    que se llaman como `q`, resumidas, para los filtros y la selección
    múltiple; `clearable` y `running` las cuentan todas, sin buscar."""
    todas = jobs.test_briefs(q)
    ids = [t["id"] for t in todas
           if filter not in jobs.TEST_GROUPS or t["group"] == filter]
    return {"tests": jobs.list_tests(limit, ids), "all": todas, "total": len(ids),
            "blocked": jobs.tests_blocked(),
            **jobs.tests_counts(None if q.strip() else todas)}


class TestBulk(BaseModel):
    action: str
    ids: list[int]
    worker: str | None = None


@app.post("/api/tests/bulk")
def test_bulk(body: TestBulk):
    """Cancelar, borrar, convertir completamente, repetir, cambiar de máquina
    o de puesto muchas pruebas a la vez."""
    if not body.ids:
        raise HTTPException(400, jobs._T("sin pruebas seleccionadas", "no tests selected"))
    try:
        hechas, errores = jobs.bulk_tests(body.action, body.ids, body.worker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"done": hechas, "errors": errores}


@app.post("/api/tests/clear")
def test_clear():
    """Borra todas las pruebas que no estén en marcha (vídeos, trozos y filas)."""
    return jobs.delete_all_tests()


@app.delete("/api/tests/{test_id}")
def test_delete(test_id: int):
    ok, removed, err = jobs.delete_test(test_id)
    if err:
        raise HTTPException(409, err)
    return {"ok": ok, "removed": removed}


@app.post("/api/tests/{test_id}/full")
def test_full(test_id: int):
    """Encola la conversión completa y borra la prueba."""
    try:
        return jobs.full_test(test_id)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


_VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
                ".mov": "video/quicktime"}


@app.get("/api/tests/{test_id}/video")
def test_video(test_id: int):
    """Vídeo de una prueba, para el reproductor de la web (admite Range)."""
    job = jobs.get_job(test_id)
    if not job or (job.get("kind") or "") != "test" or job.get("tune_id"):
        raise HTTPException(404, jobs._T("no existe esa prueba", "no such test"))
    f = jobs.output_file(job)
    if not f:
        raise HTTPException(404, jobs._T("el vídeo de la prueba ya no está",
                                         "the test video is gone"))
    ext = os.path.splitext(f)[1].lower()
    return FileResponse(f, media_type=_VIDEO_TYPES.get(ext, "video/x-matroska"),
                        headers={"Cache-Control": "no-store"})


def _test_job(test_id):
    job = jobs.get_job(test_id)
    if not job or (job.get("kind") or "") != "test" or job.get("tune_id") \
            or job.get("status") != "done":
        raise HTTPException(404, jobs._T("no existe esa prueba", "no such test"))
    return job


def _with_vcodec(job, st):
    src, _dst = jobs.compat_file(job)
    return dict(st, vcodec=jobs.video_codec(src) if src else "")


@app.get("/api/tests/{test_id}/compat")
def test_compat_status(test_id: int):
    """Estado de la copia MP4 de una prueba (Safari no abre MKV)."""
    job = _test_job(test_id)
    return _with_vcodec(job, jobs.compat_status(job))


@app.post("/api/tests/{test_id}/compat")
def test_compat_start(test_id: int):
    job = _test_job(test_id)
    return _with_vcodec(job, jobs.compat_start(job))


@app.get("/api/tests/{test_id}/compat.mp4")
def test_compat_file(test_id: int):
    _src, dst = jobs.compat_file(_test_job(test_id))
    if not dst or not os.path.exists(dst):
        raise HTTPException(404, jobs._T("la copia para este navegador aún no está",
                                        "the copy for this browser is not ready yet"))
    jobs.compat_touch(dst)
    return FileResponse(dst, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@app.get("/api/jobs/{job_id}/video")
def job_video(job_id: int):
    """Vídeo de un trabajo terminado, para ver el resultado (admite Range)."""
    job = jobs.get_job(job_id)
    if not job or (job.get("kind") or "") == "test" or job.get("status") != "done":
        raise HTTPException(404, jobs._T("no existe ese trabajo terminado",
                                        "no such finished job"))
    f = jobs.playable_file(job)
    if not f:
        raise HTTPException(404, jobs._T("el vídeo convertido ya no está",
                                        "the converted video is gone"))
    ext = os.path.splitext(f)[1].lower()
    return FileResponse(f, media_type=_VIDEO_TYPES.get(ext, "video/x-matroska"),
                        headers={"Cache-Control": "no-store"})


@app.get("/api/jobs/{job_id}/audio-tracks")
def job_audio_tracks(job_id: int):
    """Pistas de audio del vídeo convertido (para elegir cuál oír al verlo)."""
    job = jobs.get_job(job_id)
    if not job or job.get("status") != "done":
        raise HTTPException(404, jobs._T("no existe ese trabajo terminado", "no such finished job"))
    pistas = jobs.video_audio_tracks(job)
    if pistas is None:
        raise HTTPException(404, jobs._T("el vídeo convertido ya no está", "the converted video is gone"))
    return {"tracks": pistas, "video_codec": jobs.video_codec(jobs.playable_file(job))}


def _done_job(job_id):
    job = jobs.get_job(job_id)
    if not job or (job.get("kind") or "") == "test" or job.get("status") != "done":
        raise HTTPException(404, jobs._T("no existe ese trabajo terminado", "no such finished job"))
    return job


@app.get("/api/jobs/{job_id}/compat")
def job_compat_status(job_id: int):
    """Estado de la copia MP4 para navegadores que no abren MKV (Safari)."""
    return jobs.compat_status(_done_job(job_id))


@app.post("/api/jobs/{job_id}/compat")
def job_compat_start(job_id: int):
    """Prepara (una vez) la copia MP4: vídeo tal cual y audio en AAC estéreo."""
    return jobs.compat_start(_done_job(job_id))


@app.get("/api/jobs/{job_id}/compat.mp4")
def job_compat_file(job_id: int):
    _src, dst = jobs.compat_file(_done_job(job_id))
    if not dst or not os.path.exists(dst):
        raise HTTPException(404, jobs._T("la copia para este navegador aún no está",
                                        "the copy for this browser is not ready yet"))
    jobs.compat_touch(dst)
    return FileResponse(dst, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@app.get("/api/jobs/{job_id}/audio")
async def job_audio(job_id: int, track: int = 1, t: float = 0.0):
    """Una pista de audio del vídeo convertido, pasada al vuelo a AAC estéreo
    desde el segundo `t`: el navegador no decodifica AC3, E-AC3, DTS ni TrueHD."""
    job = jobs.get_job(job_id)
    f = jobs.playable_file(job) if job and job.get("status") == "done" else None
    if not f:
        raise HTTPException(404, jobs._T("el vídeo convertido ya no está", "the converted video is gone"))
    if track < 1 or track > 64 or not 0 <= t < 10 * 24 * 3600:
        raise HTTPException(400, jobs._T("pista o segundo no válidos", "invalid track or time"))
    proc = await asyncio.create_subprocess_exec(
        *jobs.audio_preview_cmd(f, track, t),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)

    async def chorro():
        try:
            while True:
                buf = await proc.stdout.read(64 * 1024)
                if not buf:
                    break
                yield buf
        finally:
            # el navegador corta al avanzar o al cerrar: ffmpeg no se queda colgado
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()

    return StreamingResponse(chorro(), media_type="audio/aac",
                             headers={"Cache-Control": "no-store"})


@app.post("/api/jobs/preview")
def job_preview(req: JobRequest):
    """Pistas de audio y subtítulos que tendrá cada salida, antes de encolar."""
    if not req.paths:
        raise HTTPException(400, jobs._T("sin ficheros seleccionados", "no files selected"))
    try:
        return jobs.preview_many(req.paths, req.preset, worker=req.worker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class MoveIn(BaseModel):
    dir: str = "up"


class JobWorkerIn(BaseModel):
    worker: str = ""


@app.post("/api/jobs/{job_id}/move")
def job_move(job_id: int, body: MoveIn):
    ok, err = jobs.move_job(job_id, body.dir)
    if not ok:
        raise HTTPException(400, err)
    return {"ok": True}


@app.post("/api/jobs/{job_id}/worker")
def job_worker(job_id: int, body: JobWorkerIn):
    ok, err = jobs.set_job_worker(job_id, body.worker)
    if not ok:
        raise HTTPException(400, err)
    return {"ok": True}


@app.get("/api/performance")
def performance():
    return {"rows": jobs.performance()}


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: int):
    ok = jobs.cancel(job_id)
    return {"ok": ok}


@app.post("/api/jobs/{job_id}/retry")
def job_retry(job_id: int):
    return {"ok": jobs.retry(job_id)}


class HoldIn(BaseModel):
    mode: str = "drain"


@app.post("/api/queue/pause")
def queue_pause(req: HoldIn):
    """Pausa toda la cola: nada nuevo en ninguna máquina (y, con «freeze»,
    se congela también lo que está en marcha)."""
    try:
        return {"hold": jobs.hold_queue(req.mode)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/queue/resume")
def queue_resume():
    return jobs.release_queue()


@app.post("/api/jobs/{job_id}/pause")
def job_pause(job_id: int):
    ok, err = jobs.pause(job_id)
    if not ok:
        raise HTTPException(409, err or jobs._T("no se pudo pausar", "could not pause"))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/resume")
def job_resume(job_id: int):
    ok, err = jobs.resume(job_id)
    if not ok:
        raise HTTPException(409, err or jobs._T("no se pudo reanudar", "could not resume"))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/ssim")
def job_ssim(job_id: int):
    ok, err = jobs.request_ssim(job_id)
    if not ok:
        raise HTTPException(409, err or jobs._T("no se pudo analizar", "could not analyse"))
    j = jobs.get_job(job_id) or {}
    return {"ok": True, "queued": bool(j.get("ssim_requested")),
            "worker": j.get("worker") or "local"}


class Confirm(BaseModel):
    confirm: bool = False


@app.post("/api/jobs/{job_id}/replace")
def job_replace(job_id: int, body: Confirm):
    if not body.confirm:
        raise HTTPException(400, jobs._T("hace falta confirmación explícita",
                                     "explicit confirmation required"))
    ok, err = jobs.replace_original(job_id)
    if not ok:
        raise HTTPException(409, err or jobs._T("no se pudo sustituir", "could not replace"))
    return {"ok": True}


class TracksIn(BaseModel):
    sel: dict | None = None


@app.get("/api/jobs/{job_id}/tracks")
def job_tracks_get(job_id: int):
    info, err = jobs.job_tracks_info(job_id)
    if err:
        raise HTTPException(404, err)
    return info


@app.post("/api/jobs/{job_id}/tracks")
def job_tracks_set(job_id: int, body: TracksIn):
    """Elige a mano las pistas de un trabajo en cola (sel = null: las del perfil)."""
    sel, err = jobs.set_job_tracks(job_id, body.sel)
    if err:
        raise HTTPException(409, err)
    return {"ok": True, "sel": sel}


class RenameIn(BaseModel):
    name: str


@app.post("/api/jobs/{job_id}/rename")
def job_rename(job_id: int, body: RenameIn):
    """Renombra la conversión: al sustituir, el definitivo se llamará así."""
    job, err = jobs.rename_output(job_id, body.name)
    if err:
        raise HTTPException(409, err)
    return {"ok": True, "out_path": job.get("out_path"), "out_name": job.get("out_name")}


@app.post("/api/jobs/{job_id}/undo-replace")
def job_undo_replace(job_id: int):
    ok, err = jobs.undo_replace(job_id)
    if not ok:
        raise HTTPException(409, err or jobs._T("no se pudo deshacer", "could not undo"))
    return {"ok": True}


@app.get("/api/originals")
def originals_info():
    """Copias de originales que se pueden restaurar: cuántas y cuánto ocupan."""
    return jobs.saved_originals()


@app.post("/api/originals/purge")
def originals_purge(body: Confirm):
    """Borra ya todas las copias de originales, sin esperar a que caduquen."""
    if not body.confirm:
        raise HTTPException(400, jobs._T("hace falta confirmación explícita",
                                     "explicit confirmation required"))
    return jobs.purge_originals()


class BulkIds(BaseModel):
    ids: list[int] = []
    confirm: bool = False
    dry: bool = False
    keep_output: bool = False   # solo quitar de la cola, sin borrar la conversión


@app.post("/api/jobs/bulk-replace")
def job_bulk_replace(body: BulkIds):
    if not body.ids:
        raise HTTPException(400, jobs._T("sin trabajos seleccionados", "no jobs selected"))
    if not body.confirm:
        # comprobación no destructiva: lista exacta de lo que se sustituiría
        ok, errors = jobs.validate_replace(body.ids)
        return {"dry_run": True, "ok": ok, "errors": errors,
                "keep_originals": jobs.keep_originals()}
    started, errors = jobs.replace_many(body.ids)
    if not started:
        detail = errors[0]["error"] if errors else jobs._T("no se pudo sustituir", "could not replace")
        raise HTTPException(409, detail)
    return {"started": started, "errors": errors}


class SelectionIn(BaseModel):
    filter: str | None = None
    ids: list[int] | None = None
    q: str = ""


@app.post("/api/jobs/selection")
def job_selection(body: SelectionIn):
    """Resumen de todos los trabajos de un filtro (o de unos ids): para que
    «Seleccionar todo» marque todos, no solo los cargados, y la barra sepa qué
    acciones admite cada uno."""
    filt = body.filter if body.filter in jobs.JOB_FILTERS else ""
    return {"jobs": jobs.job_briefs(filt, body.ids, body.q)}


class BulkAction(BaseModel):
    action: str
    ids: list[int]
    worker: str | None = None


@app.post("/api/jobs/bulk")
def job_bulk(body: BulkAction):
    """Cancelar, reintentar, pausar, reanudar, analizar calidad, deshacer la
    sustitución o cambiar de máquina, para muchos a la vez."""
    if not body.ids:
        raise HTTPException(400, jobs._T("sin trabajos seleccionados", "no jobs selected"))
    try:
        hechos, errores = jobs.bulk_action(body.action, body.ids, body.worker)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"done": hechos, "errors": errores}


@app.post("/api/jobs/bulk-delete")
def job_bulk_delete(body: BulkIds):
    if not body.ids:
        raise HTTPException(400, jobs._T("sin trabajos seleccionados", "no jobs selected"))
    if body.dry:
        # comprobación no destructiva: qué conversiones se borrarían
        files, skipped = jobs.remove_preview(body.ids)
        return {"dry_run": True, "files": files, "skipped": skipped}
    deleted, skipped, files = jobs.delete_many(body.ids, keep_output=body.keep_output)
    return {"deleted": deleted, "skipped": skipped, "files": files}


@app.get("/api/pending")
def pending(path: str = "", codecs: str = "", q: str = "", scope: str = "pending",
            include_done: bool = False, target: str = "av1", preset: str = "",
            worker: str = "", folders: int = 60, show_converted: bool = False):
    rel = _rel_path(path)
    base = _abs(rel)
    sel = [c for c in (codecs or "").split(",") if c]
    where = ["path LIKE ? ESCAPE '\\'"]
    params = [_esc(base) + "/%"]
    clause, cparams = _codec_clause(sel)
    if clause:
        where.append(clause)
        params.extend(cparams)
    if q:
        where.append("name LIKE ? ESCAPE '\\'")
        params.append("%" + _esc(q) + "%")
    if not include_done and not sel:
        sc = _scope_clause(scope, target)
        if sc:
            where.append(sc)

    conn = db.connect()
    try:
        rows = conn.execute(
            f"SELECT path, dir, vcodec, size, duration, width, height, fps"
            f" FROM files WHERE {' AND '.join(where)}",
            params,
        ).fetchall()
        # lo que ya está en cola (o convirtiendo) y lo ya convertido que espera
        # a que lo sustituyas no está «pendiente»: antes se contaba otra vez, y
        # los totales no bajaban hasta sustituir
        en_cola, convertidos = set(), set()
        for j in conn.execute(
                "SELECT path, status FROM jobs WHERE COALESCE(kind, '') NOT IN ('bench', 'test')"
                " AND (status IN ('queued', 'running')"
                "      OR (status = 'done' AND COALESCE(replaced, 0) = 0))"):
            (en_cola if j["status"] != "done" else convertidos).add(j["path"])
        convertidos -= en_cola
        n_cola = sum(1 for r in rows if r["path"] in en_cola)
        n_conv = sum(1 for r in rows if r["path"] in convertidos)
        if not show_converted:
            rows = [r for r in rows if r["path"] not in en_cola and r["path"] not in convertidos]
        else:
            rows = [r for r in rows if r["path"] not in en_cola]
        est = jobs.estimates(conn, target, preset, worker or None)
        thr_cache = {}

        def thr_for(px):
            key = round(px / 1e6)
            if key not in thr_cache:
                thr_cache[key] = jobs.estimates(conn, target, preset, worker or None, px)["throughput"]
            return thr_cache[key]

        items = [(r, jobs._out_px(preset, r["width"], r["height"], r["fps"]),
                  thr_for(jobs._out_px(preset, r["width"], r["height"], r["fps"]))) for r in rows]
    finally:
        conn.close()

    cap_w, cap_h = jobs._preset_size(preset)
    downscaled = 0
    by_codec, by_folder = {}, {}
    tot_n = tot_size = tot_dur = 0
    tot_sec = 0.0
    tot_sec_known = True
    tot_saving = 0            # solo lo que se puede calcular
    for r, px, thr in items:
        codec = r["vcodec"] or "desconocido"
        size = r["size"] or 0
        dur = r["duration"] or 0
        ratio = jobs.ratio_for(codec, est["target"], est["ratio"], est.get("ratios"))
        if ratio is None:
            saving = None
        else:
            # negativo = la salida pesaría más que el original
            saving = int(size * (1 - ratio)) if ratio < 1 else -int(size * (ratio - 1))
            tot_saving += saving
        if cap_h and r["height"] and r["height"] > cap_h:
            downscaled += 1
        sec = (px * dur / thr) if (thr and dur) else None
        if sec is None:
            tot_sec_known = False
        else:
            tot_sec += sec
        tot_n += 1
        tot_size += size
        tot_dur += dur
        c = by_codec.setdefault(codec, {"codec": codec, "count": 0, "size": 0,
                                        "duration": 0, "sec": 0.0, "sec_known": True,
                                        "saving": 0, "known": 0, "ratio": ratio})
        c["count"] += 1
        c["size"] += size
        c["duration"] += dur
        if sec is None:
            c["sec_known"] = False
        else:
            c["sec"] += sec
        if saving is not None:
            c["saving"] += saving
            c["known"] += 1
        rest = r["path"][len(base) + 1:]
        # los ficheros de esta misma carpeta no llevan nombre: el idioma se
        # decide en la web, no aquí
        propio = "/" not in rest
        top = None if propio else rest.split("/", 1)[0]
        f = by_folder.setdefault(top, {"name": top, "count": 0, "size": 0,
                                       "duration": 0, "sec": 0.0, "sec_known": True,
                                       "saving": 0, "known": 0, "self": propio})
        f["count"] += 1
        f["size"] += size
        f["duration"] += dur
        if sec is None:
            f["sec_known"] = False
        else:
            f["sec"] += sec
        if saving is not None:
            f["saving"] += saving
            f["known"] += 1
    unknown = tot_n - sum(c["known"] for c in by_codec.values())

    recompress = scope in ("other", "recompress") or (scope == "h265" and est["target"] == "av1")

    # coste eléctrico con los vatios de la máquina elegida (uno solo para todo)
    _kwh = jobs.price_kwh()
    _watts = jobs.watts_map().get(worker or jobs.LOCAL_WORKER)

    # con varias conversiones a la vez en esa máquina, el reloj es la suma de
    # lo que tarda cada una entre las que van en paralelo
    _slots = jobs.worker_slots(worker or jobs.LOCAL_WORKER)

    def enrich(d):
        a_la_vez = max(1, min(_slots, d.get("count") or 1))
        d["hours"] = (round(d["sec"] / 3600 / a_la_vez, 1)
                      if d.get("sec_known") and d.get("sec") else None)
        # ahorro: se suma lo que está medido y se dice cuántos ficheros quedan
        # fuera. Antes, un solo codec sin ratio (p. ej. mpeg4) dejaba la carpeta
        # y el total en «sin datos» aunque el resto sí estuviera medido.
        d["saving"] = d["saving"] if d["known"] else None
        d["unknown"] = d["count"] - d["known"]
        d["partial"] = bool(d["saving"] is not None and d["unknown"])
        d["cost"] = (jobs.cost_for(d.get("sec"), worker or jobs.LOCAL_WORKER, _watts, _kwh)
                     if d.get("sec_known") else None)
        return d

    return {
        "path": rel,
        "scope": scope,
        "target": est["target"],
        "watts": _watts,
        "price_kwh": _kwh,
        "recompress": recompress,
        "est_samples": est["samples"],
        "est_by_preset": est["preset"],
        "est_by_worker": est["worker"],
        "est_speed": round(est["speed"], 2) if est["speed"] else None,
        "est_fps": (round(est["throughput"] / (1920 * 1080), 1)
                    if est.get("throughput") else None),
        "est_worker": worker or "local",
        "ratio": est["ratio"],
        "unknown": unknown,
        "downscaled": downscaled,
        "cap": f"{int(cap_w)}x{int(cap_h)}" if (cap_w and cap_h) else None,
        "total": enrich({"count": tot_n, "size": tot_size, "duration": tot_dur,
                         "sec": tot_sec, "sec_known": tot_sec_known,
                         "saving": tot_saving, "known": tot_n - unknown}),
        "by_codec": [enrich(c) for c in sorted(by_codec.values(), key=lambda x: -x["size"])],
        "by_folder": [enrich(f) for f in sorted(by_folder.values(), key=lambda x: -x["size"])][:max(1, min(folders, 5000))],
        "folders_total": len(by_folder),
        # lo que no se cuenta por estar ya en marcha o hecho, y los huecos de la máquina
        "in_queue": n_cola,
        "converted": n_conv,
        "slots": _slots,
        "estimate": est,
        "labels": CODEC_LABELS,
    }


class BenchIn(BaseModel):
    worker: str = ""
    preset: str = ""
    # codec de origen que se mide: h264 (clips fijos) y/o h265 (de la biblioteca)
    codecs: list[str] = []


@app.post("/api/benchmark")
def benchmark(req: BenchIn):
    """Lanza la prueba: vuelve en seguida y prepara los clips en un hilo.

    El avance (descarga y corte) se consulta en /api/benchmark/status.
    """
    try:
        ids = jobs.start_benchmark(req.worker, req.preset, req.codecs)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, jobs._T(f"no se pudo preparar el vídeo de prueba: {e}",
                                         f"could not prepare the test video: {e}")) from e
    return {"started": True, "job_ids": ids}


class BenchCancel(BaseModel):
    worker: str = ""


@app.post("/api/benchmark/cancel")
def benchmark_cancel(req: BenchCancel):
    return {"canceled": jobs.cancel_benchmark(req.worker)}


@app.post("/api/jobs/replace/stop")
def job_replace_stop():
    """Para el lote de sustitución (o de deshacer) al terminar el fichero en curso."""
    return {"ok": jobs.stop_replace()}


@app.get("/api/benchmark/status")
def benchmark_status():
    return {"items": jobs.bench_status(), "preparing": jobs.bench_preparing()}


@app.get("/api/jellyfin")
def jellyfin_info():
    # una sola evaluación: sesiones de Jellyfin y, si están configurados, de Emby y Plex
    st = jobs._evaluate_jellyfin()
    sessions, busy, why, method = st["sessions"], st["busy"], st["why"], st["method"]
    return {
        "configured": bool(jobs.jf_url() and jobs.jf_key()),
        "emby_configured": bool(jobs.emby_url() and jobs.emby_key()),
        "plex_configured": bool(jobs.px_url() and jobs.px_token()),
        "url": jobs.jf_url() or None,
        "method": method,
        "sessions": sessions,
        "transcoding": busy,
        "reason": why,
    }


@app.post("/api/notify/test")
def notify_test():
    res = jobs.notify_check()
    if not res.get("sent"):
        raise HTTPException(409, res.get("detail") or res.get("error")
                             or jobs._T("no se pudo enviar", "could not send"))
    return res


@app.get("/api/system")
def system_status():
    return {
        "jobs": jobs.status(),
        "output_root": jobs.OUTPUT_ROOT,
        "originals_dir": jobs.ORIGINALS_NAME,
        "keep_originals": jobs.keep_originals(),
        "library_rw": os.path.isdir(jobs.LIBRARY_RW),
        "notify": bool(jobs.tg_token() and jobs.tg_chat()),
    }


@app.delete("/api/jobs/{job_id}")
def job_delete(job_id: int, keep_output: bool = False):
    # keep_output=true: solo se quita de la cola; si no, se borra la conversión
    ok, removed, err = jobs.delete(job_id, keep_output=keep_output)
    if err:
        raise HTTPException(409, err)
    return {"ok": ok, "removed": [removed] if removed else []}


@app.post("/api/scan")
def scan(force: bool = False):
    started = scanner.scan(force=force)
    return {"started": started, "status": scanner.status()}


@app.get("/api/export")
def export(path: str = "", codecs: str = "", q: str = "", recursive: bool = True,
           hide_converted: bool = False):
    """CSV de lo que enseña la tabla: con «Ficheros de subcarpetas» desmarcado,
    solo esta carpeta (antes exportaba siempre el subárbol entero). Sin el
    parámetro, como siempre."""
    rel = _rel_path(path)
    base = _abs(rel)
    sel = [c for c in (codecs or "").split(",") if c]
    wsql, params = _files_where(base, sel, q, recursive, hide_converted)

    conn = db.connect()
    rows = conn.execute(
        f"SELECT * FROM files WHERE {wsql} ORDER BY dir, name", params
    ).fetchall()
    conn.close()

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\n")
    w.writerow(["ruta", "nombre", "codec", "perfil", "resolucion", "bits",
                "hdr", "fps", "audio", "duracion_s", "bitrate_kbps",
                "tamano_bytes", "modificado", "creado"])
    for r in rows:
        w.writerow([
            r["path"][len(ROOT) + 1:], r["name"], r["vcodec"], r["vprofile"],
            f'{r["width"]}x{r["height"]}' if r["width"] else "",
            r["bit_depth"], r["hdr"], r["fps"],
            " ".join(json.loads(r["acodecs"] or "[]")), r["duration"],
            round(r["bitrate"] / 1000) if r["bitrate"] else "",
            r["size"],
            __import__("datetime").datetime.fromtimestamp(r["mtime"]).strftime("%Y-%m-%d %H:%M") if r["mtime"] else "",
            __import__("datetime").datetime.fromtimestamp(r["ctime"]).strftime("%Y-%m-%d %H:%M") if r["ctime"] else "",
        ])
    name = (rel.replace("/", "_") or "biblioteca") + "_codecs.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/")
def index():
    """Sirve el HTML con un sello de versión en los estáticos (evita caché vieja)."""
    html_path = os.path.join(STATIC_DIR, "index.html")
    try:
        stamp = str(int(max(
            os.path.getmtime(os.path.join(STATIC_DIR, f)) for f in os.listdir(STATIC_DIR)
        )))
    except (OSError, ValueError):
        stamp = "1"
    with open(html_path, encoding="utf-8") as fh:
        html = fh.read().replace("__V__", stamp).replace("__VERSION__", version.__version__)
    return Response(html, media_type="text/html",
                    headers={"Cache-Control": "no-store, must-revalidate"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
