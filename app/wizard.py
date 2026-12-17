"""Asistente «Crear perfil para estos ficheros» de la Biblioteca.

Propone un perfil a partir de los ficheros elegidos, sin tener que afinar:

- el codificador, entre los que tiene la máquina donde se va a convertir;
- el RF/ICQ, sacado del historial propio (SSIM medido en conversiones
  anteriores con ese codificador) o, si no hay, de una tabla de valores
  típicos por codificador, resolución y objetivo de calidad;
- el audio, según lo que traen los ficheros;
- y los perfiles que ya existen y servirían igual, para no crear duplicados.

Afinar sigue siendo opcional: el asistente puede lanzar el afinado de siempre
(`jobs.start_tune`) sobre un fichero representativo de la selección.
"""
import json
import os
import re
from collections import Counter

from . import db, jobs

# objetivo de calidad visual (SSIM) de cada opción del asistente
GOALS = {"quality": 0.99, "balanced": 0.98, "saving": 0.96}

# preferencia de codificador por formato: el primero que tenga la máquina.
# Los de software primero (mejor calidad por MB); los de hardware, después.
ENCODER_PREF = {
    "av1": ["svt_av1", "qsv_av1", "nvenc_av1", "vce_av1"],
    "hevc": ["x265", "qsv_h265", "nvenc_h265", "vce_h265", "vt_h265"],
}

# valor típico para «equilibrado» (≈98 %) en 1080p, sin historial
TYPICAL_Q = {
    "svt_av1": 32, "qsv_av1": 27, "nvenc_av1": 30, "vce_av1": 120,
    "x265": 22, "qsv_h265": 24, "nvenc_h265": 26, "vce_h265": 26, "vt_h265": 60,
}
# cuánto se mueve el valor al cambiar de objetivo o de resolución (en la
# escala de cada codificador; VideoToolbox va al revés: más = mejor)
GOAL_STEP = {"vt_h265": -10, "vce_av1": 25}
DEFAULT_STEP = 4
# cambio de SSIM por cada punto de RF/ICQ (negativo: más RF = menos calidad)
SLOPE = {"svt_av1": -0.0018, "vce_av1": -0.0002, "vt_h265": 0.0006}
DEFAULT_SLOPE = -0.0025

MIN_POINTS_FIT = 4          # conversiones medidas para ajustar una recta


def _base(encoder):
    """Nombre del codificador sin la variante de 10 bits."""
    return (encoder or "").lower().replace("_10bit", "")


def _height_bucket(h):
    h = int(h or 0)
    if h >= 1800:
        return 2160
    if h >= 900:
        return 1080
    if h >= 600:
        return 720
    return 480 if h else 0


# carpetas que no dicen nada del contenido: se usa la de arriba
_GENERIC_DIR = re.compile(r"^(t|s|temporada|season|series?|disco?|disc|cd|dvd)[\s._-]*\d+$|^\d+$", re.I)


def _folder_name(path):
    """Nombre de carpeta que describe la selección («Serie X», no «T1»)."""
    partes = [p for p in (path or "").split(os.sep) if p]
    for parte in reversed(partes):
        if not _GENERIC_DIR.match(parte.strip()):
            return parte
    return partes[-1] if partes else ""


# ------------------------------------------------------------ la selección
def selection_summary(paths):
    """Qué hay en los ficheros elegidos (según la caché del escaneo)."""
    rutas = [p for p in (jobs.library_path(x) for x in paths or []) if p]
    if not rutas:
        return {"count": 0}
    conn = db.connect()
    try:
        filas = []
        for i in range(0, len(rutas), 500):
            trozo = rutas[i:i + 500]
            filas += [dict(r) for r in conn.execute(
                "SELECT path, width, height, fps, vcodec, size, duration, audios FROM files"
                f" WHERE path IN ({','.join('?' * len(trozo))})", trozo)]
    finally:
        conn.close()
    alturas = Counter(_height_bucket(f.get("height")) for f in filas)
    codecs = Counter((f.get("vcodec") or "?") for f in filas)
    canales, idiomas, acodecs = Counter(), Counter(), Counter()
    for f in filas:
        try:
            pistas = json.loads(f.get("audios") or "[]")
        except (TypeError, ValueError):
            pistas = []
        for t in pistas:
            canales[int(t.get("channels") or 0)] += 1
            idiomas[t.get("lang") or "und"] += 1
            acodecs[(t.get("codec") or "?").lower()] += 1
    principal = alturas.most_common(1)[0][0] if alturas else 0
    # fichero representativo para afinar: de la resolución mayoritaria y de
    # tamaño mediano (ni el tráiler de 30 s ni el más pesado)
    candidatos = sorted((f for f in filas if _height_bucket(f.get("height")) == principal),
                        key=lambda f: f.get("size") or 0)
    muestra = candidatos[len(candidatos) // 2]["path"] if candidatos else (rutas[0] if rutas else None)
    comun = os.path.commonpath(rutas) if len(rutas) > 1 else os.path.dirname(rutas[0])
    raiz = os.path.normpath(jobs.LIBRARY_ROOT) if getattr(jobs, "LIBRARY_ROOT", None) else ""
    carpeta = "" if raiz and os.path.normpath(comun) == raiz else _folder_name(comun)
    # píxeles × segundos de vídeo a convertir: con la velocidad medida de la
    # máquina da el tiempo (por resolución de salida, ver estimate())
    pixeles = [(f.get("duration") or 0, f.get("width") or 0, f.get("height") or 0, f.get("fps") or 0)
               for f in filas]
    return {
        "count": len(rutas),
        "known": len(filas),
        "_pixels": pixeles,
        "size": sum(f.get("size") or 0 for f in filas),
        "duration": sum(f.get("duration") or 0 for f in filas),
        "heights": {str(k): v for k, v in alturas.most_common()},
        "main_height": principal,
        "codecs": dict(codecs.most_common()),
        "audio_codecs": dict(acodecs.most_common()),
        "audio_langs": dict(idiomas.most_common()),
        "max_channels": max(canales) if canales else 0,
        "sample": muestra,
        "folder": carpeta,
    }


# ------------------------------------------------------------ codificador
def encoder_options(worker, codec):
    """Codificadores del formato que tiene la máquina, en orden de preferencia.

    Cada uno: {"encoder", "ten_bit", "hardware"}. Si no se sabe qué tiene la
    máquina (agente antiguo), se ofrecen todos.
    """
    tiene = jobs.machine_encoders(worker or jobs.LOCAL_WORKER)
    out = []
    for enc in ENCODER_PREF.get(codec, ENCODER_PREF["av1"]):
        diez = jobs.CREATOR_ENCODERS.get(enc, False) and (tiene is None or f"{enc}_10bit" in tiene)
        if tiene is not None and enc not in tiene and not diez:
            continue
        out.append({"encoder": enc, "ten_bit": bool(diez),
                    "hardware": enc.split("_")[0] in ("qsv", "nvenc", "vce", "vt")})
    return out


# ------------------------------------------------------------ RF/ICQ
def _history(encoder):
    """Conversiones medidas con ese codificador: [(calidad, ssim, altura)]."""
    perfiles = {p["full"]: p for p in jobs.load_presets()}
    conn = db.connect()
    try:
        filas = conn.execute(
            "SELECT j.preset_full, j.ssim, COALESCE(s.height, 0) AS h FROM jobs j"
            " LEFT JOIN stats s ON s.job_id = j.id"
            " WHERE j.status = 'done' AND j.ssim IS NOT NULL"
            " AND COALESCE(j.kind, '') NOT IN ('bench', 'test')").fetchall()
    finally:
        conn.close()
    puntos = []
    for r in filas:
        p = perfiles.get(r["preset_full"])
        if not p or _base(p.get("encoder")) != encoder or p.get("quality") is None:
            continue
        if p.get("quality_type") not in (None, 2):
            continue
        puntos.append((float(p["quality"]), float(r["ssim"]), int(r["h"] or 0)))
    return puntos


def _fit(puntos):
    """Recta ssim = a + b·q por mínimos cuadrados, o None si no se puede."""
    qs = [q for q, _s, _h in puntos]
    if len(puntos) < MIN_POINTS_FIT or len(set(qs)) < 2:
        return None
    n = len(puntos)
    mq = sum(qs) / n
    ms = sum(s for _q, s, _h in puntos) / n
    var = sum((q - mq) ** 2 for q in qs)
    if not var:
        return None
    b = sum((q - mq) * (s - ms) for q, s, _h in puntos) / var
    return ms - b * mq, b


def suggest_quality(encoder, target, height=1080, puntos=None):
    """RF/ICQ propuesto y en qué se basa.

    Devuelve {"quality", "basis": history|history_one|typical, "samples",
    "avg_ssim"}. Con historial de ese codificador se usa: una recta si hay
    varios RF distintos, o el RF usado y la pendiente típica si solo uno.
    """
    lo, hi = jobs.quality_range(encoder)
    slope_def = SLOPE.get(encoder, DEFAULT_SLOPE)
    puntos = _history(encoder) if puntos is None else puntos
    # mejor con la misma resolución, si hay bastantes
    mismos = [p for p in puntos if _height_bucket(p[2]) == _height_bucket(height)]
    if len(mismos) >= MIN_POINTS_FIT:
        puntos = mismos
    basis, q = "typical", None
    recta = _fit(puntos)
    if recta and (recta[1] < 0) == (slope_def < 0):
        a, b = recta
        q, basis = (target - a) / b, "history"
    elif puntos:
        # un solo RF (o datos sin tendencia): se parte del RF más usado
        q0 = Counter(q for q, _s, _h in puntos).most_common(1)[0][0]
        ssims_q0 = [s for q, s, _h in puntos if q == q0]
        q, basis = q0 + (target - sum(ssims_q0) / len(ssims_q0)) / slope_def, "history_one"
    if q is None:
        paso = GOAL_STEP.get(encoder, DEFAULT_STEP)
        q = TYPICAL_Q.get(encoder, 30)
        q += {0.99: -paso, 0.96: paso}.get(round(target, 2), 0)
        # vídeos pequeños aguantan peor un RF alto; los 4K, mejor
        q += {720: -paso / 4, 480: -paso / 2, 2160: paso / 2}.get(_height_bucket(height), 0)
    # nunca lejos del típico: un historial raro no debe proponer disparates
    tipico = TYPICAL_Q.get(encoder, 30)
    margen = 3 * GOAL_STEP.get(encoder, DEFAULT_STEP)
    q = max(lo, min(hi, max(min(q, tipico + abs(margen)), tipico - abs(margen))))
    avg = (sum(s for _q, s, _h in puntos) / len(puntos)) if puntos else None
    return {"quality": round(q), "basis": basis, "samples": len(puntos),
            "avg_ssim": round(avg, 4) if avg is not None else None}


# ------------------------------------------------------------ estimación
RF_HALVES = 6          # puntos de RF/ICQ que reducen el tamaño más o menos a la mitad


def _measured(encoder, target_codec, worker):
    """Lo medido con ese codificador: (ratio de tamaño, RF medio, píxeles/s en
    esa máquina). Cada cosa puede ser None. Si no hay nada del codificador,
    el ratio y la velocidad generales del formato (jobs.estimates)."""
    perfiles = {p["full"]: p for p in jobs.load_presets()}
    conn = db.connect()
    try:
        filas = [dict(r) for r in conn.execute(
            "SELECT preset_full, worker, in_size, out_size, duration, seconds, width, height, fps"
            " FROM stats WHERE target = ?", (target_codec,)).fetchall()]
        general = jobs.estimates(conn, target_codec, None, worker)
    finally:
        conn.close()
    mias = [(f, perfiles[f["preset_full"]]) for f in filas
            if f["preset_full"] in perfiles and _base(perfiles[f["preset_full"]].get("encoder")) == encoder]
    con_tam = [(f, p) for f, p in mias if f["in_size"] and f["out_size"] and p.get("quality") is not None]
    ratio = q_ref = None
    if con_tam:
        ratio = sum(f["out_size"] for f, _p in con_tam) / sum(f["in_size"] for f, _p in con_tam)
        q_ref = sum(float(p["quality"]) for _f, p in con_tam) / len(con_tam)
    en_maquina = [f for f, _p in mias if (f["worker"] or jobs.LOCAL_WORKER) == (worker or jobs.LOCAL_WORKER)
                  and f["duration"] and f["seconds"]]
    rate = None
    if en_maquina:
        px = sum(jobs._px_rate(f["width"], f["height"], f["fps"]) * f["duration"] for f in en_maquina)
        seg = sum(f["seconds"] for f in en_maquina)
        rate = px / seg if seg else None
    if rate is None:
        rate = general.get("throughput")
    if ratio is None and general.get("ratio"):
        # sin perfiles del codificador medidos: el ratio general del formato,
        # referido a un RF típico para que los objetivos no den todos lo mismo
        ratio, q_ref = general["ratio"], float(TYPICAL_Q.get(encoder) or 0) or None
    return ratio, q_ref, rate


def estimate(sel, encoder, quality, measured, resolution=""):
    """Tamaño (bytes) y tiempo (s) estimados para la selección, o None."""
    ratio, q_ref, rate = measured
    tam = seg = None
    if ratio and sel.get("size"):
        if q_ref is not None:
            # más RF = fichero más pequeño (VideoToolbox va al revés)
            sentido = 1 if GOAL_STEP.get(encoder, DEFAULT_STEP) > 0 else -1
            escala = abs(GOAL_STEP.get(encoder, DEFAULT_STEP)) / DEFAULT_STEP
            ratio = ratio * 2 ** (-sentido * (float(quality) - q_ref) / (RF_HALVES * escala))
        tam = int(sel["size"] * min(ratio, 1.5))
    if rate:
        tope = int(jobs.CREATOR_RESOLUTIONS[resolution][1]) if resolution in jobs.CREATOR_RESOLUTIONS else 0
        px = 0.0
        for dur, w, h, fps in sel.get("_pixels") or []:
            f = (tope / h) ** 2 if tope and h and h > tope else 1.0
            px += jobs._px_rate(w, h, fps) * dur * f
        seg = int(px / rate) if px else None
    return tam, seg


def pick_machine(worker, codec):
    """La máquina en la que convertir: la elegida si tiene algún codificador
    del formato; si no, la primera conectada que lo tenga. (máquina, aviso)."""
    worker = worker or jobs.LOCAL_WORKER
    if encoder_options(worker, codec):
        return worker, None
    for w in jobs.workers_status():
        nombre = w.get("name")
        if nombre and nombre != worker and w.get("online") and encoder_options(nombre, codec):
            quien = jobs._server_name() if nombre == jobs.LOCAL_WORKER else nombre
            return nombre, jobs._T(f"Se convertirá en {quien}: la máquina elegida no tiene codificador de ese formato.",
                                   f"It will run on {quien}: the chosen machine has no encoder for that format.")
    return worker, None


# ------------------------------------------------------------ parecidos
def similar_presets(encoder, quality, resolution, folder="", height=0):
    """Perfiles que ya existen y servirían igual, para no crear duplicados.

    Primero los hechos para esta carpeta (su nombre la lleva) con el mismo
    codificador, aunque su RF sea otro: suelen estar afinados para ella.
    Después, los del mismo codificador con un RF parecido. En los dos casos,
    con la misma resolución de salida: la que daría el perfil (su tope, o la
    del original si no tiene) tiene que ser la misma que se pide. Con
    «mantener» (resolution="") eso excluye los perfiles capados por debajo de
    la resolución de los ficheros: ofrecer uno de 1080p para un 4K sería
    recortar sin avisar.
    """
    alto = int(jobs.CREATOR_RESOLUTIONS[resolution][1]) if resolution in jobs.CREATOR_RESOLUTIONS else None
    height = int(height or 0)
    carpeta = (folder or "").strip().lower()
    propios, parecidos = [], []
    for p in jobs.visible_presets():
        if _base(p.get("encoder")) != encoder or p.get("quality") is None:
            continue
        if p.get("quality_type") not in (None, 2):
            continue
        tope = int(p.get("height") or 0) or None
        if height:
            # altura de salida real: HandBrake nunca agranda
            sale = min(height, tope) if tope else height
            quiere = min(height, alto) if alto else height
            if sale != quiere:
                continue
        elif alto and tope and tope != alto:
            continue
        item = {"full": p["full"], "name": p["name"], "quality": p["quality"],
                "encoder": p.get("encoder")}
        if carpeta and carpeta in (p.get("name") or "").lower():
            item["for_folder"] = True
            propios.append(item)
        elif abs(float(p["quality"]) - float(quality)) <= 2:
            parecidos.append(item)
    return (propios + parecidos)[:3]


# ------------------------------------------------------------ propuesta
def propose(paths, worker=jobs.LOCAL_WORKER, codec="av1", goal="balanced",
            encoder=None, resolution=""):
    """Todo lo que el asistente enseña de partida para esa selección."""
    codec = codec if codec in ENCODER_PREF else "av1"
    goal = goal if goal in GOALS else "balanced"
    sel = selection_summary(paths)
    worker, aviso_maquina = pick_machine(worker, codec)
    opciones = encoder_options(worker, codec)
    if not opciones:
        return {"selection": {k: v for k, v in sel.items() if not k.startswith("_")},
                "encoders": [], "error": jobs._T(
            "esa máquina no tiene ningún codificador de ese formato",
            "that machine has no encoder for that format")}
    elegido = next((o for o in opciones if o["encoder"] == encoder), opciones[0])
    alto = int(jobs.CREATOR_RESOLUTIONS[resolution][1]) if resolution in jobs.CREATOR_RESOLUTIONS else 0
    altura = min(alto or sel.get("main_height") or 1080, sel.get("main_height") or alto or 1080)
    target = GOALS[goal]
    puntos = _history(elegido["encoder"])
    medido = _measured(elegido["encoder"], codec, worker)
    objetivos = []
    for g, t in GOALS.items():
        q = suggest_quality(elegido["encoder"], t, altura, puntos)
        tam, seg = estimate(sel, elegido["encoder"], q["quality"], medido, resolution)
        objetivos.append({"goal": g, "target": t, "quality": q["quality"],
                          "size": tam, "seconds": seg})
    calidad = suggest_quality(elegido["encoder"], target, altura, puntos)
    estereo = sel.get("max_channels", 0) <= 2
    alto_max = max((h for _d, _w, h, _f in sel.get("_pixels") or []), default=0)
    nombre_fmt = "AV1" if codec == "av1" else "H.265"
    sel = {k: v for k, v in sel.items() if not k.startswith("_")}
    return {
        "selection": sel,
        "worker": worker, "machine_note": aviso_maquina,
        "goals": objetivos,
        "codec": codec, "goal": goal, "target": target,
        "encoders": opciones, "encoder": elegido,
        "quality": calidad,
        "quality_name": jobs.quality_name(elegido["encoder"]),
        "quality_range": list(jobs.quality_range(elegido["encoder"])),
        "resolution": resolution,
        "audio": "copy",
        "audio_hint": "stereo" if estereo else "multichannel",
        "name": f"{(sel.get('folder') or '').strip() or nombre_fmt} — {nombre_fmt} {round(target * 100)} %"[:80],
        "similar": similar_presets(elegido["encoder"], calidad["quality"], resolution,
                                   sel.get("folder", ""), alto_max),
    }


def _base_preset(encoder):
    """Perfil del que partir: uno de la misma familia si hay; si no, el primero."""
    perfiles = jobs.visible_presets() or jobs.load_presets()
    for p in perfiles:
        if jobs.enc_family(p.get("encoder")) == jobs.enc_family(encoder):
            return p["full"]
    return perfiles[0]["full"] if perfiles else None


def create(fields):
    """Crea el perfil del asistente en «Importados». (resultado, error)."""
    f = dict(fields or {})
    enc = _base(f.get("encoder"))
    if enc not in jobs.CREATOR_ENCODERS:
        return None, jobs._T("codificador no admitido", "unsupported encoder")
    base = _base_preset(enc)
    if not base:
        return None, jobs._T("no hay ningún perfil del que partir", "there is no profile to start from")
    lo, hi = jobs.quality_range(enc)
    raw = f.get("quality")
    try:
        q = float(raw) if isinstance(raw, (int, float, str)) and not isinstance(raw, bool) else None
    except ValueError:
        q = None
    if q is None:
        return None, jobs._T("calidad no válida", "invalid quality")
    if not lo <= q <= hi:
        return None, jobs._T("calidad fuera de rango", "quality out of range")
    campos = {
        "name": f.get("name"),
        "encoder": enc,
        "ten_bit": bool(f.get("ten_bit")),
        "quality": int(q) if q.is_integer() else q,
        "format": "av_mkv",
        # «mantener» = sin bajar de 4K (HandBrake no agranda nunca)
        "resolution": f.get("resolution") or "2160",
    }
    if f.get("audio") == "opus_stereo":
        campos.update(audio_encoder="opus", audio_fallback="opus",
                      audio_mixdown="stereo", audio_bitrate=128)
    else:
        campos.update(audio_encoder="copy", audio_fallback="opus")
    return jobs.create_preset(base, campos)
