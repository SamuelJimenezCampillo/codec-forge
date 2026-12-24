"""Resumen de lo ya conseguido («Inicio») y avisos de la biblioteca."""
import os
import time

from . import db, jobs, settings as cfg


def _reloj(job, ahora):
    """Segundos de reloj que lleva/llevó el trabajo (sin inventar nada)."""
    inicio = job.get("started")
    if not inicio:
        return None
    fin = job.get("finished") or (ahora if job.get("status") == "running" else None)
    if not fin or fin < inicio:
        return None
    return fin - inicio


def _restante(job, ahora):
    """Lo que le queda al trabajo en marcha: su `eta` o lo que diga el avance."""
    if job.get("eta") is not None:
        return max(0.0, float(job["eta"]))
    seg = _reloj(job, ahora)
    pct = float(job.get("progress") or 0)
    if seg and pct > 0:
        return max(0.0, seg * (100.0 - pct) / pct)
    return 0.0


def summary():
    """Cifras de lo terminado (medidas, no estimadas) y estado de la cola."""
    ahora = time.time()
    conn = db.connect()
    # el historial de verdad está en `stats`: sobrevive a borrar trabajos y no
    # incluye las mediciones de perfil (esas llevan `label`)
    rows = [dict(r) for r in conn.execute(
        "SELECT job_id, worker, in_size, out_size, seconds, finished"
        " FROM stats WHERE label IS NULL AND in_size > 0 AND out_size > 0").fetchall()]
    ssims = [r[0] for r in conn.execute(
        "SELECT ssim FROM jobs WHERE ssim IS NOT NULL AND status = 'done'"
        " AND COALESCE(kind, '') NOT IN ('bench', 'test')").fetchall()]
    conn.close()

    n = len(rows)
    dentro = sum(r["in_size"] or 0 for r in rows)
    fuera = sum(r["out_size"] or 0 for r in rows)
    segundos = sum(r["seconds"] or 0 for r in rows)
    coste = 0.0
    hay_coste = False
    st = cfg.get_all()
    kwh = float(st.get("price_kwh") or 0) or None
    watts = jobs.watts_map(st.get("worker_watts") or "")
    for r in rows:
        c = jobs.cost_for(r.get("seconds"), r.get("worker") or jobs.LOCAL_WORKER,
                          watts.get(r.get("worker") or jobs.LOCAL_WORKER), kwh)
        if c is not None:
            coste += c
            hay_coste = True

    totales = {
        "jobs": n,
        "in_bytes": dentro,
        "out_bytes": fuera,
        "saved_bytes": max(0, dentro - fuera),
        "reduction_pct": round((1 - fuera / dentro) * 100, 1) if dentro else None,
        "seconds": int(segundos),
        "cost": coste if hay_coste else None,
        "price_kwh": kwh,
        "ssim_avg": round(sum(ssims) / len(ssims), 4) if ssims else None,
        "ssim_n": len(ssims),
    }

    # la cola, con las mismas estimaciones que enseña la pestaña Cola
    cola = jobs.list_jobs(limit=500, logs=set())
    en_marcha = [j for j in cola if j.get("status") == "running"]
    esperando = [j for j in cola if j.get("status") == "queued"]

    por = {}

    def _maquina(nombre):
        return por.setdefault(nombre, {"worker": nombre, "running": 0, "queued": 0,
                                       "remaining": 0.0, "sin_estimar": 0,
                                       "slots": jobs.worker_slots(nombre)})

    for j in en_marcha:
        d = _maquina(j.get("worker") or jobs.LOCAL_WORKER)
        d["running"] += 1
        d["remaining"] += _restante(j, ahora)
    for j in esperando:
        d = _maquina(j.get("worker") or jobs.LOCAL_WORKER)
        d["queued"] += 1
        if j.get("est_seconds"):
            d["remaining"] += float(j["est_seconds"])
        else:
            d["sin_estimar"] += 1

    # máquinas conocidas aunque no tengan nada entre manos
    for nombre in list(watts):
        _maquina(nombre)
    for ln in str(st.get("worker_slots") or "").splitlines():
        if "=" in ln and ln.partition("=")[0].strip():
            _maquina(ln.partition("=")[0].strip())
    _maquina(jobs.LOCAL_WORKER)

    maquinas = []
    for d in por.values():
        d["remaining"] = int(d["remaining"])
        d["finish_at"] = (ahora + d["remaining"] / max(1, d["slots"])) if d["remaining"] else None
        maquinas.append(d)
    maquinas.sort(key=lambda d: (d["worker"] != jobs.LOCAL_WORKER, d["worker"]))

    con_cola = [m for m in maquinas if m["finish_at"]]
    fin = max((m["finish_at"] for m in con_cola), default=None)
    ultimo = max(rows, key=lambda r: r.get("finished") or 0) if rows else None
    nombre_ultimo = None
    if ultimo:
        fila = db.connect().execute("SELECT name FROM jobs WHERE id = ?",
                                    (ultimo["job_id"],)).fetchone()
        nombre_ultimo = fila[0] if fila else None

    return {
        "totals": totales,
        "workers": maquinas,
        "running": [{"id": j.get("id"), "name": j.get("name"),
                     "worker": j.get("worker") or jobs.LOCAL_WORKER,
                     "progress": round(float(j.get("progress") or 0), 1),
                     "eta": int(_restante(j, ahora)),
                     "elapsed": int(_reloj(j, ahora) or 0),
                     "ssim": j.get("ssim")} for j in en_marcha],
        "queue": {
            "running": len(en_marcha),
            "queued": len(esperando),
            "eta_seconds": int(max(0.0, fin - ahora)) if fin else None,
            "finish_at": fin,
            "sin_estimar": sum(m["sin_estimar"] for m in maquinas),
        },
        "last": ({"id": ultimo["job_id"], "name": nombre_ultimo,
                  "finished": ultimo.get("finished")} if ultimo else None),
        "at": ahora,
    }


# ---------------------------------------------------------------------------
# Originales movidos o borrados (la biblioteca se ha reorganizado debajo)
# ---------------------------------------------------------------------------

def _candidatos(conn, job):
    """Dónde puede estar ahora el original: por nombre y, si no, por tamaño."""
    ruta = job.get("path") or ""
    base = os.path.basename(ruta)
    opciones = []
    if base:
        for (p,) in conn.execute("SELECT path FROM files WHERE name = ?", (base,)):
            if p != ruta and os.path.isfile(p) and p not in opciones:
                opciones.append(p)
    if not opciones and job.get("size"):
        dur = job.get("duration") or 0
        for (p,) in conn.execute(
                "SELECT path FROM files WHERE size = ? AND COALESCE(duration, 0) BETWEEN ? AND ?",
                (job["size"], dur - 2, dur + 2)):
            if p != ruta and os.path.isfile(p) and p not in opciones:
                opciones.append(p)
        # por tamaño a secas solo vale si no hay duda
        if len(opciones) > 1:
            opciones = opciones[:5]
    return opciones[:5]


def faltan():
    """Trabajos en espera cuyo original ya no está, con la ruta nueva si se encuentra."""
    conn = db.connect()
    filas = [dict(r) for r in conn.execute(
        "SELECT id, name, path, rel, status, size, duration, worker, message, ssim_requested"
        " FROM jobs WHERE COALESCE(kind, '') NOT IN ('bench', 'test')"
        " AND (status IN ('queued', 'paused', 'running', 'error')"
        "      OR (status = 'done' AND ssim_requested = 1))"
        " ORDER BY id").fetchall()]
    avisos = []
    for r in filas:
        if not r["path"] or os.path.exists(r["path"]):
            continue
        avisos.append({"id": r["id"], "name": r["name"], "path": r["path"],
                       "rel": r.get("rel"), "status": r["status"],
                       "opciones": _candidatos(conn, r)})
    conn.close()
    return avisos


def reanudar(job_id, ruta):
    """Repunta un trabajo a la ruta nueva del original (dentro de la biblioteca)."""
    if not ruta or not os.path.isfile(ruta):
        raise ValueError("el fichero nuevo no existe")
    ruta = os.path.realpath(ruta)
    if not jobs._inside(jobs.LIBRARY_ROOT, ruta):
        raise ValueError("la ruta está fuera de la biblioteca")
    conn = db.connect()
    fila = conn.execute("SELECT id, status, message FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if not fila:
        conn.close()
        raise KeyError(job_id)
    rel = ruta[len(jobs.LIBRARY_ROOT):].lstrip(os.sep)
    dato = conn.execute("SELECT size, duration FROM files WHERE path = ?", (ruta,)).fetchone()
    cambios = "path = ?, rel = ?"
    args = [ruta, rel]
    if dato:
        cambios += ", size = ?, duration = ?"
        args += [dato[0], dato[1]]
    msg = fila["message"] or ""
    if "ya no existe" in msg or "no longer exists" in msg or msg.startswith("SSIM:"):
        cambios += ", message = NULL"
        if fila["status"] == "done":
            cambios += ", ssim_requested = 1"
    args.append(job_id)
    conn.execute(f"UPDATE jobs SET {cambios} WHERE id = ?", args)
    conn.commit()
    conn.close()
    return {"ok": True, "id": job_id, "path": ruta, "rel": rel}
