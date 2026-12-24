"""Tiempo que lleva compartiéndose cada fichero de la biblioteca.

Se pregunta a qBittorrent o Transmission (su API web), se traduce la ruta del
torrent a la ruta de la biblioteca y se guarda una foto en memoria para no
consultar al cliente en cada carga de la web.

La foto se cachea unos segundos; si falla, se recuerda el error otros tantos
para no castigar al cliente con un reintento por cada petición.
"""
import base64
import http.cookiejar
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import settings

ROOT = os.environ.get("LIBRARY_ROOT", "/media").rstrip("/")
TIMEOUT = 6
TTL_OK = 30
TTL_ERR = 15

_lock = threading.Lock()
_cache = {"at": 0.0, "sig": None, "ttl": 0, "data": None}
CLIENTS = (("qbittorrent", "qb"), ("transmission", "tr"))
NAMES = {"qbittorrent": "qBittorrent", "transmission": "Transmission"}


def config():
    s = settings.get_all()
    try:
        min_days = int(s.get("min_seed_days") or 0)
    except (TypeError, ValueError):
        min_days = 7
    clients = []
    for cid, pre in CLIENTS:
        url = (s.get(pre + "_url") or "").strip()
        if not url:
            continue
        clients.append({
            "id": cid,
            "url": url,
            "user": (s.get(pre + "_user") or "").strip(),
            "password": s.get(pre + "_pass") or "",
            "path": (s.get(pre + "_path") or "").strip().rstrip("/"),
        })
    return {"clients": clients, "min_days": max(0, min_days)}


def _sig(cfg):
    return (tuple((c["id"], c["url"], c["user"], c["password"], c["path"])
                  for c in cfg["clients"]), cfg["min_days"])


def _data(cfg, ok=False, error=None, entries=None, torrents=0, clients=None):
    return {
        "configured": bool(cfg["clients"]),
        "ok": ok,
        "error": error,
        "min_days": cfg["min_days"],
        "at": time.time(),
        "entries": entries or [],
        "torrents": torrents,
        "clients": clients or [],
    }


def snapshot(force=False):
    """Foto actual: {configured, ok, error, min_days, entries, torrents, at}.

    Cada entrada es {path, seconds, name, hash} con path ya en la biblioteca;
    path puede ser un fichero o una carpeta (entonces vale para lo que cuelgue).

    Pasada la caducidad se refresca en segundo plano y se devuelve la foto
    anterior: la biblioteca no espera a que el cliente de torrents conteste.
    La primera vez (o si cambian los ajustes) sí se espera, porque no hay foto.
    """
    cfg = config()
    if not cfg["clients"]:
        return _data(cfg)
    sig, now = _sig(cfg), time.time()
    c = _cache
    tengo = c["data"] is not None and c["sig"] == sig
    caducada = not tengo or (now - c["at"]) >= c["ttl"]
    if force or not tengo:
        return _refresh(cfg, sig)
    if caducada:
        # _refresh() espera a la suya antes de mirar la foto: si ya se está
        # refrescando, los hilos que sobren salen en cuanto cogen el turno
        threading.Thread(target=_refresh, args=(cfg, sig), daemon=True).start()
    return c["data"]


def _refresh(cfg, sig):
    with _lock:
        c = _cache
        # otro hilo puede haber refrescado mientras esperábamos el turno
        if c["data"] is not None and c["sig"] == sig and (time.time() - c["at"]) < 1:
            return c["data"]
        now = time.time()
        entries, states, fails, total = [], [], [], 0
        for cl in cfg["clients"]:
            try:
                raw = _qbittorrent(cl) if cl["id"] == "qbittorrent" else _transmission(cl)
            except Exception as e:  # un cliente caído no debe romper la biblioteca
                code = getattr(e, "code", None)
                reason = (f"HTTP {code}" if code
                          else (getattr(e, "reason", None) or str(e) or e.__class__.__name__))
                fails.append(f"{NAMES.get(cl['id'], cl['id'])}: {reason}")
                states.append({"id": cl["id"], "ok": False, "error": str(reason),
                               "torrents": 0, "entries": 0})
                continue
            n = 0
            for it in raw:
                lib = _to_library(it["path"], cl["path"])
                if not lib:
                    continue
                isdir = it.get("dir")
                if isdir is None:   # qBittorrent no lo dice: se mira en la biblioteca
                    isdir = os.path.isdir(lib)
                entries.append({"path": lib, "seconds": int(it.get("seconds") or 0),
                                "name": it.get("name") or "", "hash": it.get("hash") or "",
                                "dir": bool(isdir)})
                n += 1
            total += len(raw)
            states.append({"id": cl["id"], "ok": True, "error": None,
                           "torrents": len(raw), "entries": n})
        ok = any(st["ok"] for st in states)
        data = _data(cfg, ok=ok, error="; ".join(fails) or None, entries=entries,
                     torrents=total, clients=states)
        ttl = TTL_OK if ok else TTL_ERR
        _cache.update({"at": now, "sig": sig, "ttl": ttl, "data": data})
        return data


def _to_library(path, client_root):
    """Ruta del cliente (p. ej. /biblioteca/Pelis) a la de esta app (/media/Pelis)."""
    path = os.path.normpath(path)
    if not client_root:
        return path
    if path == client_root:
        return ROOT
    if not path.startswith(client_root + "/"):
        return None
    return ROOT + path[len(client_root):]


def _read_json(req, opener=None):
    opener = opener or urllib.request.build_opener()
    with opener.open(req, timeout=TIMEOUT) as fh:
        return json.loads(fh.read().decode("utf-8", "replace"))


# ---------------- qBittorrent ----------------
def _qbittorrent(cfg):
    base = cfg["url"].rstrip("/")
    if base.endswith("/api/v2"):
        base = base[: -len("/api/v2")]
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    if cfg["user"] or cfg["password"]:
        body = urllib.parse.urlencode({"username": cfg["user"], "password": cfg["password"]}).encode()
        req = urllib.request.Request(base + "/api/v2/auth/login", data=body,
                                     headers={"Referer": base + "/", "Origin": base})
        with opener.open(req, timeout=TIMEOUT) as fh:
            res = fh.read().decode("utf-8", "replace").strip().lower()
        if res not in ("ok.", "ok", ""):
            raise RuntimeError("qBittorrent rechazó el usuario o la contraseña")
    req = urllib.request.Request(base + "/api/v2/torrents/info", headers={"Referer": base + "/"})
    arr = _read_json(req, opener)
    out = []
    for t in arr:
        try:
            prog = float(t.get("progress") or 0)
        except (TypeError, ValueError):
            prog = 0
        if prog < 1:  # a medias no se está compartiendo
            continue
        path = t.get("content_path") or ""
        if not path:
            save = (t.get("save_path") or "").rstrip("/")
            path = save + "/" + (t.get("name") or "")
        if not path or path == "/":
            continue
        # dir se decide al traducir la ruta: la del cliente no existe aquí
        out.append({"path": path, "seconds": t.get("seeding_time") or 0,
                    "name": t.get("name") or "", "hash": t.get("hash") or "",
                    "dir": None})
    return out


# ---------------- Transmission ----------------
def _transmission(cfg):
    url = cfg["url"].rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    if not url.endswith("/transmission/rpc"):
        url += "/transmission/rpc"
    payload = {"method": "torrent-get", "arguments": {
        "fields": ["id", "name", "downloadDir", "percentDone", "secondsSeeding",
                   "files", "hashString", "status"]}}
    data = json.dumps(payload).encode()
    sid = None
    for attempt in range(2):
        headers = {"Content-Type": "application/json"}
        if cfg["user"] or cfg["password"]:
            tok = base64.b64encode(f"{cfg['user']}:{cfg['password']}".encode()).decode()
            headers["Authorization"] = "Basic " + tok
        if sid:
            headers["X-Transmission-Session-Id"] = sid
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            body = _read_json(req)
            break
        except urllib.error.HTTPError as e:
            if e.code == 409 and attempt == 0:
                sid = e.headers.get("X-Transmission-Session-Id")
                if sid:
                    continue
            if e.code == 401:
                raise RuntimeError("Transmission pide usuario y contraseña (o no coinciden)")
            raise
    else:
        raise RuntimeError("Transmission no aceptó la petición")
    if body.get("result") != "success":
        raise RuntimeError(str(body.get("result") or "Transmission devolvió un error"))
    out = []
    for t in body.get("arguments", {}).get("torrents", []) or []:
        try:
            prog = float(t.get("percentDone") or 0)
        except (TypeError, ValueError):
            prog = 0
        if prog < 0.999:
            continue
        d = (t.get("downloadDir") or "").rstrip("/")
        for f in t.get("files") or []:
            name = (f.get("name") or "").lstrip("/")
            if not name:
                continue
            out.append({"path": d + "/" + name, "seconds": t.get("secondsSeeding") or 0,
                        "name": t.get("name") or "", "hash": t.get("hashString") or "",
                        "dir": False})
    return out


# ---------------- cruce con la biblioteca ----------------
def _index(data):
    exact, dirs = {}, {}
    for e in data.get("entries") or []:
        p = e["path"]
        if p in exact:
            if e["seconds"] < exact[p]["seconds"]:
                exact[p] = e
        else:
            exact[p] = e
        # solo las carpetas valen para lo que cuelgue de ellas (un fichero no);
        # ni sus carpetas padre, que pueden ser comunes a otros torrents
        if e.get("dir"):
            if p in dirs:
                if e["seconds"] < dirs[p]["seconds"]:
                    dirs[p] = e
            else:
                dirs[p] = e
    return exact, dirs


def annotate(paths, data=None):
    """{path: {seconds, name, hash}} para los que estén en algún torrent.

    Si varios torrents incluyen el mismo fichero, manda el que menos lleva
    compartiendo (es el que puede impedir sustituirlo sin romper una siembra).
    """
    data = data or snapshot()
    exact, dirs = _index(data)
    out = {}
    for p in paths:
        hit = exact.get(p)
        if hit is None:
            parts = p.split("/")
            for i in range(len(parts) - 1, 0, -1):
                d = "/".join(parts[:i])
                if d in dirs:
                    e = dirs[d]
                    if hit is None or e["seconds"] < hit["seconds"]:
                        hit = e
        if hit is not None:
            out[p] = {"seconds": hit["seconds"], "name": hit["name"], "hash": hit["hash"]}
    return out


def below_min(items, min_days):
    """Filtra los {path: {...}} que no llegan al mínimo de días compartiendo."""
    limite = int(min_days or 0) * 86400
    if limite <= 0:
        return []
    res = []
    for p, v in items.items():
        if v["seconds"] < limite:
            res.append({"path": p, "name": v["name"], "seconds": v["seconds"]})
    res.sort(key=lambda x: x["seconds"])
    return res


def status():
    """Resumen para el botón «Probar» de los ajustes."""
    data = snapshot(force=True)
    return {"configured": data["configured"], "ok": data["ok"], "error": data["error"],
            "min_days": data["min_days"], "torrents": data["torrents"],
            "entries": len(data["entries"]), "clients": data.get("clients", [])}


def check(paths):
    data = snapshot()
    items = annotate(paths, data) if data["configured"] and data["ok"] else {}
    bad = below_min(items, data["min_days"])
    return {"configured": data["configured"], "ok": data["ok"], "error": data["error"],
            "min_days": data["min_days"], "total": len(bad), "below": bad[:30]}
