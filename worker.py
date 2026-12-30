"""Agente de conversión para una segunda máquina.

Pide trabajos al servidor de Codec Forge y ejecuta HandBrakeCLI en esta máquina.
No abre puertos: todo son peticiones salientes al servidor. La biblioteca y la
carpeta de salida tienen que estar montadas en las mismas rutas que allí
(/media, /output); el presets.json se lo descarga él del servidor.

Variables:
  WORKER_SERVER   http://servidor:8099        (obligatoria)
  WORKER_NAME     nombre visible en la web     (por defecto, el hostname)
  LOGS_DIR        /data/logs
  WORKER_POLL     segundos entre sondeos (10)
"""
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SERVER = os.environ.get("WORKER_SERVER", "").rstrip("/")
NAME = os.environ.get("WORKER_NAME", "") or socket.gethostname()
# dentro de un contenedor gethostname() es el id: se puede fijar el nombre real
HOST = os.environ.get("WORKER_HOST", "") or socket.gethostname()
POLL = float(os.environ.get("WORKER_POLL", "10"))
LOGS = os.environ.get("LOGS_DIR", "/data/logs")
# el servidor manda "--preset-import-file <ruta suya>"; el agente se descarga el
# presets.json efectivo (GUI + importados) y reescribe esa ruta a una local
PRESETS_LOCAL = os.environ.get("PRESETS_FILE", "/data/presets.json")
# dueño de la salida (igual que en el servidor) para que Jellyfin pueda leerla
FILE_UID = int(os.environ.get("FILE_UID", "0") or 0)
FILE_GID = int(os.environ.get("FILE_GID", "0") or 0)
# 3: codificadores; 4: varios a la vez; 5: reencola al pararse; 6: hasta 16 a
# la vez, perfiles por la ruta de agentes y entrega del resultado con reintentos;
# 7: pide una prueba extra si el servidor permite «pruebas mientras codifica»
VERSION = "7"
# versión propia del agente (independiente de la versión de la app; tags
# worker-v1.5.6). VERSION es el nivel de protocolo, no la versión comercial.
WORKER_VERSION = "1.5.6"
# si el servidor define WORKER_TOKEN, hay que mandarlo en cada petición
TOKEN = os.environ.get("WORKER_TOKEN", "").strip()

RE_PROGRESS = re.compile(r"([\d.]+)\s*%")
RE_FPS = re.compile(r"([\d.]+)\s*fps")
RE_ETA = re.compile(r"ETA\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)s")


def ssim_pct(v):
    """SSIM (0–1) como porcentaje, igual que en la web: 0.9832 → «98,32 %»."""
    return f"{float(v) * 100:.2f}".replace(".", ",") + " %"


def ssim_pct_g(v):
    return f"{round(float(v) * 100, 3):g}".replace(".", ",") + " %"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def _headers():
    h = {"User-Agent": "codec-forge-worker"}
    if TOKEN:
        h["X-Worker-Token"] = TOKEN
    return h


def post(path, payload, timeout=30):
    data = json.dumps(payload).encode()
    h = _headers()
    h["Content-Type"] = "application/json"
    req = urllib.request.Request(SERVER + path, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return json.loads(body or b"{}")


def get(path, params=None, timeout=30):
    """GET al servidor (para pedir tareas de análisis)."""
    url = SERVER + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=_headers())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


class PresetsError(Exception):
    """No hay perfiles con los que convertir: el trabajo no se arranca."""


def fetch_presets():
    """Descarga el presets.json efectivo del servidor (incluye importados).

    Por la ruta de los agentes (con su token): la de la web exige sesión
    cuando el acceso con contraseña está activado. Si el servidor es antiguo
    y no la tiene, se prueba la de siempre. Devuelve la ruta local o None.
    """
    os.makedirs(os.path.dirname(PRESETS_LOCAL) or ".", exist_ok=True)
    tmp = "%s.%d.tmp" % (PRESETS_LOCAL, threading.get_ident())
    error = None
    for ruta in ("/api/worker/presets", "/api/presets/file"):
        try:
            req = urllib.request.Request(SERVER + ruta, headers=_headers())
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as fh:
                shutil.copyfileobj(r, fh)
            with open(tmp, "rb") as fh:
                json.load(fh)                    # una página de login no vale
            os.replace(tmp, PRESETS_LOCAL)
            return PRESETS_LOCAL
        except Exception as e:  # noqa: BLE001
            error = e
    try:
        os.remove(tmp)
    except OSError:
        pass
    log("no pude descargar los perfiles:", error)
    return None


def local_cmd(cmd, local_file=None):
    """Cambia la ruta del fichero de perfiles por la local del contenedor."""
    lleva = "--preset-import-file" in cmd
    if local_file:
        if not os.path.exists(local_file):
            raise PresetsError("no existe el perfil temporal para el reintento")
        local = local_file
    else:
        local = fetch_presets()
    if not local and lleva:
        if os.path.exists(PRESETS_LOCAL):
            # sin conexión un momento: valen los de la última descarga
            log("uso los perfiles de la última descarga")
            local = PRESETS_LOCAL
        else:
            # sin perfiles el comando falla seguro (y con él, en segundos,
            # toda la cola de esta máquina): mejor no arrancarlo
            raise PresetsError("no pude descargar los perfiles del servidor")
    if not local:
        return cmd
    out, skip = [], False
    for arg in cmd:
        if skip:
            out.append(local)
            skip = False
            continue
        out.append(arg)
        if arg == "--preset-import-file":
            skip = True
    return out


def _find_quality_node(node, preset_name):
    """Busca el nodo del perfil por nombre y devuelve su nodo si tiene calidad."""
    if not isinstance(node, dict):
        return None
    if (node.get("PresetName") == preset_name
            and isinstance(node.get("VideoQualitySlider"), (int, float))):
        return node
    for child in node.get("ChildrenArray") or []:
        got = _find_quality_node(child, preset_name)
        if got is not None:
            return got
    return None


def _lower_preset_file(preset_name, drop):
    """Crea un JSON temporal con el mismo perfil y el RF/ICQ bajado.

    Devuelve (calidad_anterior, calidad_nueva, ruta_temporal) o None. El
    fichero temporal lo borra quien llama al terminar el reintento.
    """
    if not preset_name:
        return None
    try:
        with open(PRESETS_LOCAL, "r", encoding="utf-8") as fh:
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
        nodo = _find_quality_node(raiz, preset_name)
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
    base = os.path.dirname(PRESETS_LOCAL) or "/data"
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        pass
    ruta = os.path.join(base, ".retry-%d-%d.json" % (
        int(time.time() * 1000), threading.get_ident()))
    try:
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    except OSError:
        return None
    return antes, despues, ruta


# el agente ejecuta lo que le manda el servidor: se comprueba antes de lanzarlo
EXE_OK = ("HandBrakeCLI", "HandBrakeCLI.exe")
RUTAS_OK = ("/media", "/output", "/data", "/tmp")
SALIDA_ROOT = "/output"


def check_out_path(path):
    """La salida de un trabajo tiene que estar dentro de OUTPUT_ROOT."""
    if not path or not isinstance(path, str):
        raise ValueError("ruta de salida vacía")
    if "\x00" in path or ".." in path.replace("\\", "/").split("/"):
        raise ValueError("ruta de salida con '..': %r" % path)
    norm = os.path.normpath(path)
    if not (norm == SALIDA_ROOT or norm.startswith(SALIDA_ROOT + "/")):
        raise ValueError("salida fuera de lo permitido: %r" % path)
    return norm


def _args_rama(arg):
    """Valores que pueden ser una ruta: el argumento entero y, si es --opt=valor, el valor."""
    vals = [arg]
    if arg.startswith("-") and "=" in arg:
        vals.append(arg.split("=", 1)[1])
    return vals


def check_cmd(cmd):
    """Comprueba el comando recibido. Devuelve True o lanza ValueError.

    No es una sandbox: evita que un servidor falso (o un intermediario) haga
    que el agente ejecute otra cosa que no sea HandBrake sobre la biblioteca o
    la carpeta de salida.
    """
    if not cmd or not isinstance(cmd, list):
        raise ValueError("comando vacío")
    if os.path.basename(str(cmd[0])) not in EXE_OK:
        raise ValueError("el comando no es HandBrakeCLI: %r" % (cmd[0],))
    for arg in cmd[1:]:
        arg = str(arg)
        for val in _args_rama(arg):
            if not val:
                continue
            if val.startswith("/"):
                if ".." in val.split("/"):
                    raise ValueError("ruta con '..': %r" % val)
                norm = os.path.normpath(val)
                if not any(norm == r or norm.startswith(r + "/") for r in RUTAS_OK):
                    raise ValueError("ruta fuera de lo permitido: %r" % val)
            else:
                partes = val.replace("\\", "/").split("/")
                if ".." in partes:
                    raise ValueError("ruta con '..': %r" % val)
    return True


def nice(cmd):
    pre = []
    if shutil.which("ionice"):
        pre += ["ionice", "-c", "3"]
    if shutil.which("nice"):
        pre = ["nice", "-n", "19"] + pre
    return pre + cmd


def detect_encoders():
    """Codificadores de vídeo que ofrece el HandBrakeCLI de esta máquina (de su --help).

    Sin la tarjeta o su driver, QSV/NVENC/VCE no aparecen. None si no se pudo mirar.
    """
    for exe in EXE_OK:
        try:
            r = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        out, dentro = [], False
        for linea in ((r.stdout or "") + (r.stderr or "")).splitlines():
            t = linea.strip()
            if t.startswith("-e, --encoder"):
                dentro = True
                continue
            if dentro:
                if t.startswith("-") or not t:
                    break
                out.append(t.split()[0].lower())
        if out:
            return out
    return None


ENCODERS = {"list": None, "t": 0.0}


def encoders():
    """Lista cacheada una hora (cambiar de tarjeta o de driver no exige reiniciar)."""
    if ENCODERS["list"] is None or time.time() - ENCODERS["t"] > 3600:
        ENCODERS.update(list=detect_encoders(), t=time.time())
    return ENCODERS["list"]


# trabajos que se están convirtiendo ahora mismo; el servidor lo usa para
# detectar que el agente se reinició a mitad y el trabajo quedó muerto
RUNNING = set()
RUNNING_LOCK = threading.Lock()
# procesos de HandBrake en marcha (para cortarlos si se para el contenedor)
PROCS = {}
STOPPING = {"on": False}
# cuántos a la vez: lo decide el servidor (Ajustes → Conversiones a la vez)
SLOTS = {"n": 1}
# el servidor permite una prueba extra estando lleno (agentes 7+, ajuste
# «Poder ejecutar pruebas mientras codificas»)
TEST_SLOT = {"on": False}


def running_ids():
    with RUNNING_LOCK:
        return sorted(RUNNING)


def _slots_from(ans):
    try:
        SLOTS["n"] = max(1, min(16, int(ans.get("slots") or 1)))
    except (TypeError, ValueError, AttributeError):
        pass
    # servidor antiguo sin la clave: no hay hueco extra para pruebas
    TEST_SLOT["on"] = bool(ans.get("test_slot"))


def heartbeat_loop():
    while True:
        try:
            ids = running_ids()
            ans = post("/api/worker/heartbeat",
                       {"worker": NAME, "host": HOST, "version": VERSION,
                        "job_id": ids[0] if ids else None, "job_ids": ids,
                        "encoders": encoders()},
                       timeout=15)
            _slots_from(ans)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(20)


def parse_eta(text):
    m = RE_ETA.search(text)
    if not m:
        return None
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def _midcheck_ssim(src, tmp, si, total, pct, skip_start=0.0, skip_end=0.0):
    """SSIM de la salida parcial, con mediana de varias ventanas.

    Se salta la cabecera y la cola (créditos) y se reparten ventanas
    uniformemente entre ese margen y un poco antes del hito actual, para
    que un tramo puntual con texto no arrastre el resultado.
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
    """Índices de subtítulos de texto que MP4 puede llevar como mov_text.

    Los PGS/VobSub (imagen) no se pueden convertir a mov_text: si se mapean,
    ffmpeg aborta el remux y se pierde un encode que ya había terminado. Se
    omiten a propósito; el resto de subtítulos (srt/ass) se conserva.
    """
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
    """Pasa el MKV temporal al formato final sin recodificar el vídeo.

    Nunca escribe directamente sobre la salida definitiva: si ffmpeg falla o
    se agota el tiempo, el MP4 a medias no sustituye a un fichero bueno. Si un
    subtítulo no se puede convertir, se reintenta sin subtítulos antes de
    rendirse.
    """
    if not tmp or not os.path.isfile(tmp):
        log("remux: no existe el MKV temporal %s" % tmp)
        return False
    if salida.lower().endswith(".mkv"):
        try:
            os.replace(tmp, salida)
            return True
        except OSError as e:
            log("remux falló al mover el MKV:", e)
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
    ultimo = ""
    for cmd in intentos:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        except subprocess.TimeoutExpired:
            ultimo = "timeout"
            log("remux: ffmpeg agotó el tiempo")
            continue
        except Exception as e:  # noqa: BLE001
            ultimo = str(e)
            continue
        if r.returncode == 0 and os.path.isfile(final):
            try:
                os.replace(final, salida)
                return True
            except OSError as e:
                ultimo = str(e)
                continue
        ultimo = (r.stderr or "")[-300:]
    try:
        if os.path.exists(final):
            os.remove(final)
    except OSError:
        pass
    log("remux falló:", ultimo)
    return False


def run_job(job):
    jid = job["job_id"]
    os.makedirs(LOGS, exist_ok=True)
    log_path = os.path.join(LOGS, "job-%d.log" % jid)
    exit_path = os.path.join(LOGS, "job-%d.exit" % jid)
    script = os.path.join(LOGS, "job-%d.sh" % jid)
    for p in (log_path, exit_path):
        try:
            os.remove(p)
        except OSError:
            pass

    salida = check_out_path(job.get("out_path"))
    out_dir = os.path.dirname(salida)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cmd = local_cmd(list(job.get("cmd") or []), local_file=job.get("_preset_file"))
    ya_reintentado = bool(job.get("_ssim_retried"))
    mid = (bool(job.get("ssim_midcheck"))
           and (job.get("kind") or "") not in ("test", "bench")
           and not ya_reintentado)
    retry_enabled = bool(job.get("ssim_retry")) and mid
    retry_step = float(job.get("ssim_retry_step") or 5)
    complete_low = bool(job.get("ssim_complete"))
    retry_requested = False
    tmp = src = None
    si = {}
    if mid:
        src = job.get("path")
        try:
            if not src:
                src = cmd[cmd.index("-i") + 1]
        except (ValueError, IndexError):
            src = None
        si = _ssim_info(src) if src else {}
        tmp = os.path.splitext(salida)[0] + ".mid.mkv"
        try:
            i = cmd.index("-o")
            cmd[i + 1] = tmp
            check_out_path(tmp)
            if "--format" in cmd:
                cmd[cmd.index("--format") + 1] = "av_mkv"
            elif "-f" in cmd:
                cmd[cmd.index("-f") + 1] = "av_mkv"
            else:
                cmd.extend(["--format", "av_mkv"])
        except (ValueError, IndexError):
            mid, tmp = False, None
        if not (si.get("w") and si.get("h") and si.get("dur", 0) > 2):
            mid, tmp = False, None
        if mid:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
    check_cmd(cmd)                      # si no es HandBrake sobre /media y
    with open(script, "w", encoding="utf-8") as fh:   # /output, no se ejecuta
        fh.write("#!/bin/sh\n")
        fh.write(shlex.join(nice(cmd)) + "\n")
        fh.write("echo $? > %s\n" % shlex.quote(exit_path))

    log("trabajo %d: %s" % (jid, job.get("name", "")))
    with open(log_path, "wb") as logf:
        proc = subprocess.Popen(["/bin/sh", script], stdout=logf,
                                stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    PROCS[jid] = proc

    def kill():
        for sig in (signal.SIGTERM, signal.SIGCONT):
            try:
                os.killpg(proc.pid, sig)
            except OSError:
                pass
        threading.Timer(8, _hard_kill, args=(proc.pid,)).start()

    pos, buf = 0, ""
    last_post = 0.0
    rc = None
    last_pct = 0.0
    paused = False
    pendientes = [25.0, 50.0] if mid else []
    ssim_min = float(job.get("ssim_min")
                     if job.get("ssim_min") is not None else 0.95)
    ssim_skip_start = float(job.get("ssim_skip_start") if job.get("ssim_skip_start") is not None else 90)
    ssim_skip_end = float(job.get("ssim_skip_end") if job.get("ssim_skip_end") is not None else 90)
    mid_fail = ""
    remux_ok = True

    def suspend(sig):
        try:
            os.killpg(proc.pid, sig)
            return True
        except OSError:
            return False

    while True:
        # en pausa: el proceso está congelado, solo se vigila al servidor
        if paused:
            try:
                ans = post("/api/worker/%d/progress" % jid, {
                    "worker": NAME, "pct": last_pct, "message": "⏸ en pausa"})
                if ans.get("cancel"):
                    log("cancelado por el servidor")
                    kill()
                    paused = False
                elif not ans.get("pause"):
                    suspend(signal.SIGCONT)
                    paused = False
                    log("reanudado")
            except Exception:  # noqa: BLE001
                pass
            if os.path.exists(exit_path) or proc.poll() is not None:
                break
            time.sleep(3)
            continue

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
                    m = RE_PROGRESS.search(line)
                    if not (m and "Encoding:" in line):
                        continue
                    if time.time() - last_post < 3:
                        continue
                    last_post = time.time()
                    last_pct = float(m.group(1))
                    fps = RE_FPS.search(line)
                    try:
                        ans = post("/api/worker/%d/progress" % jid, {
                            "worker": NAME, "pct": float(m.group(1)),
                            "fps": float(fps.group(1)) if fps else None,
                            "eta": parse_eta(line), "message": line[:200]})
                        if ans.get("cancel"):
                            log("cancelado por el servidor")
                            kill()
                        elif ans.get("pause"):
                            if suspend(signal.SIGSTOP):
                                paused = True
                                log("pausado por el servidor")
                    except Exception as e:  # noqa: BLE001
                        log("no pude reportar progreso:", e)
                    if pendientes and last_pct >= pendientes[0]:
                        pct_m = pendientes.pop(0)
                        val = None
                        try:
                            if suspend(signal.SIGSTOP):
                                time.sleep(0.8)
                            try:
                                val = _midcheck_ssim(src, tmp, si, si["dur"], pct_m,
                                                     ssim_skip_start, ssim_skip_end)
                            finally:
                                suspend(signal.SIGCONT)
                        except Exception as e:  # noqa: BLE001
                            log("no pude comprobar SSIM al %g%%: %s" % (pct_m, e))
                        if val is not None:
                            log("SSIM al %g%%: %s (umbral %s)" % (pct_m, ssim_pct(val), ssim_pct_g(ssim_min)))
                            try:
                                post("/api/worker/%d/progress" % jid, {
                                    "worker": NAME, "pct": last_pct,
                                    "message": "SSIM al %g%%: %s" % (pct_m, ssim_pct(val))})
                            except Exception:  # noqa: BLE001
                                pass
                            if val < ssim_min:
                                aviso = ("SSIM al %g%% %s por debajo del umbral %s"
                                         % (pct_m, ssim_pct(val), ssim_pct_g(ssim_min)))
                                if retry_enabled and not ya_reintentado:
                                    retry_requested = True
                                    log(aviso + "; reintentando con RF/ICQ menor")
                                    try:
                                        post("/api/worker/%d/progress" % jid, {
                                            "worker": NAME, "pct": last_pct,
                                            "message": aviso + "; reintentando con RF/ICQ menor"})
                                    except Exception:  # noqa: BLE001
                                        pass
                                    kill()
                                    pendientes = []
                                elif complete_low:
                                    log(aviso + "; se continúa por la opción de completar")
                                    try:
                                        post("/api/worker/%d/progress" % jid, {
                                            "worker": NAME, "pct": last_pct,
                                            "message": aviso + "; continúo la conversión"})
                                    except Exception:  # noqa: BLE001
                                        pass
                                else:
                                    mid_fail = aviso + "; conversión detenida"
                                    log(mid_fail)
                                    kill()
                                    pendientes = []
                else:
                    buf += ch
                    if len(buf) > 4000:
                        buf = buf[-2000:]

        if os.path.exists(exit_path):
            try:
                with open(exit_path, "r", encoding="utf-8", errors="replace") as fh:
                    rc = int(fh.read().strip() or -1)
            except (OSError, ValueError):
                rc = -1
            break
        if proc.poll() is not None:
            rc = proc.returncode if proc.returncode is not None else -1
            break
        # mientras HandBrake no escribe progreso (el escaneo inicial, el
        # multiplexado final, un cuelgue) también se pregunta al servidor: si
        # no, «Cancelar» y «Pausar» no llegaban hasta la siguiente línea
        if time.time() - last_post > 10:
            last_post = time.time()
            try:
                ans = post("/api/worker/%d/progress" % jid, {"worker": NAME}, timeout=15)
                if ans.get("cancel"):
                    log("cancelado por el servidor")
                    kill()
                elif ans.get("pause") and suspend(signal.SIGSTOP):
                    paused = True
                    log("pausado por el servidor")
            except Exception:  # noqa: BLE001
                pass
        time.sleep(0.5)

    if mid_fail or retry_requested:
        rc = 1
    if not mid_fail and not retry_requested and mid and tmp and rc == 0:
        t_remux = time.time()
        remux_ok = _remux_mkv(tmp, salida)
        log("remux MKV a %s: %s (%.1f s)" % (
            os.path.basename(salida), "ok" if remux_ok else "falló",
            time.time() - t_remux))
        if not remux_ok:
            rc = 1
            mid_fail = "falló el remux del MKV temporal a %s" % os.path.basename(salida)
    if mid and tmp:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass

    if FILE_UID and job.get("out_path"):
        try:
            check_out_path(job["out_path"])
            os.chown(job["out_path"], FILE_UID, FILE_GID)
            d = os.path.dirname(job["out_path"])
            for _ in range(6):
                if d in ("/", "") or not d.startswith("/output"):
                    break
                os.chown(d, FILE_UID, FILE_GID)
                d = os.path.dirname(d)
        except OSError as e:
            log("no pude ajustar el propietario:", e)

    PROCS.pop(jid, None)
    if STOPPING["on"]:
        # se para el contenedor: la salida a medias no sirve; el servidor lo
        # devuelve a la cola para hacerlo entero
        try:
            if job.get("out_path"):
                check_out_path(job["out_path"])
                if os.path.exists(job["out_path"]):
                    os.remove(job["out_path"])
        except (OSError, ValueError):
            pass
        try:
            post("/api/worker/%d/finish" % jid,
                 {"worker": NAME, "rc": rc, "log": "", "requeue": True}, timeout=5)
            log("trabajo %d cortado y devuelto a la cola" % jid)
        except Exception as e:  # noqa: BLE001
            log("no pude devolver a la cola el trabajo %d: %s" % (jid, e))
        return
    if retry_requested and not mid_fail:
        ruta_retry = None
        try:
            info = _lower_preset_file(job.get("preset"), retry_step)
            if info is None:
                mid_fail = ("no se pudo crear el perfil temporal con el RF/ICQ menor; "
                            "conversión detenida")
                log(mid_fail)
            else:
                antes, despues, ruta_retry = info
                log("reintento con un perfil temporal: RF/ICQ de %g a %g" % (antes, despues))
                nuevo = dict(job)
                nuevo["_ssim_retried"] = True
                nuevo["_preset_file"] = ruta_retry
                nuevo["_retry_from"] = antes
                nuevo["_retry_to"] = despues
                run_job(nuevo)
                return
        finally:
            if ruta_retry:
                try:
                    if os.path.exists(ruta_retry):
                        os.remove(ruta_retry)
                except OSError:
                    pass
        if mid_fail:
            rc = 1
    if job.get("_retry_from") is not None and job.get("_retry_to") is not None:
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("\nRF/ICQ bajado de %g a %g (reintento)\n"
                         % (float(job["_retry_from"]), float(job["_retry_to"])))
        except OSError:
            pass
    if mid_fail:
        rc = 1
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("\n" + mid_fail + "\n")
        except OSError:
            pass
    tail = ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            tail = "".join(fh.readlines()[-30:])
    except OSError:
        pass
    deliver(jid, rc, tail)


FINISH_TRIES = 120          # × 15 s = media hora de servidor caído


def deliver(jid, rc, tail, wait=15):
    """Entrega el resultado al servidor, insistiendo: si justo se está
    actualizando (o tarda en verificar por NFS), una conversión de horas no
    puede perderse por un único intento. Mientras tanto el trabajo sigue en
    los latidos, así que el servidor no lo da por perdido."""
    for intento in range(FINISH_TRIES):
        try:
            post("/api/worker/%d/finish" % jid,
                 {"worker": NAME, "rc": rc, "log": tail}, timeout=300)
            log("trabajo %d terminado (código %s)" % (jid, rc))
            return True
        except urllib.error.HTTPError as e:
            if e.code == 404:                    # el trabajo ya no existe: nada que entregar
                log("el trabajo %d ya no está en el servidor" % jid)
                return False
            log("no pude entregar el resultado del trabajo %d (%s); reintento" % (jid, e))
        except Exception as e:  # noqa: BLE001
            if intento == 0:
                log("no pude entregar el resultado del trabajo %d (%s); reintento" % (jid, e))
        if STOPPING["on"]:
            # el agente se para: un último intento rápido (el servidor puede
            # haber vuelto ya) antes de dejarlo
            try:
                post("/api/worker/%d/finish" % jid,
                     {"worker": NAME, "rc": rc, "log": tail}, timeout=5)
                log("trabajo %d entregado al pararse" % jid)
                return True
            except Exception:  # noqa: BLE001
                break
        # en trozos cortos, para enterarse pronto de que el agente se para
        for _ in range(int(wait)):
            if STOPPING["on"]:
                break
            time.sleep(1)
    log("no pude entregar el resultado del trabajo %d" % jid)
    return False


def _hard_kill(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def _ssim_info(path):
    """Ancho, alto, duración, 10 bits y retraso inicial del primer vídeo."""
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


def _ssim_ventana(src, out, w, h, fmt, ini, dur, out_w=None, out_h=None,
                  src_off=0.0, out_off=0.0, ent=False):
    """SSIM de un tramo, buscando cada fichero con su propio retraso.

    Si la salida viene recortada (bandas negras), estirarla a w×h desalinea
    la imagen y hunde el SSIM: se escala conservando aspecto y se centra.
    Tiene que coincidir con `_ssim_ventana` de app/jobs.py.
    """
    out_w = int(out_w or w)
    out_h = int(out_h or h)
    busca_s = ["-ss", f"{max(0.0, ini + src_off):.3f}",
               "-t", f"{dur:.3f}"]
    busca_o = ["-ss", f"{max(0.0, ini + out_off):.3f}",
               "-t", f"{dur:.3f}"]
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


def run_ssim_detail(task):
    """SSIM entre original y conversión: media y detalle de los 5 tramos.

    Igual que `compute_ssim_detail` del servidor, incluyendo recortes de bandas
    negras y desfases de start_time. Medir solo los primeros 60 s da falsos
    positivos y bajar el 10-bit a 8-bit penaliza el número sin motivo.
    """
    src, out = task.get("path"), task.get("out_path")
    si = _ssim_info(src)
    if not (si["w"] and si["h"]):
        raise RuntimeError("no pude leer la resolución del original")
    w, h, total = si["w"], si["h"], si["dur"]
    oi = _ssim_info(out)
    out_w, out_h = oi["w"] or w, oi["h"] or h
    fmt = "yuv420p10le" if si["diez"] else "yuv420p"
    n, presupuesto = 5, 60.0
    ss = max(0.0, float(task.get("ssim_skip_start") or 0))
    se = max(0.0, float(task.get("ssim_skip_end") or 0))
    ini_util = max(0.0, min(ss, total * 0.45)) if total > 0 else 0.0
    fin_util = total - se
    if total > 0 and fin_util <= ini_util + 1.0:
        ini_util, fin_util = 0.0, total
    disponible = max(0.0, fin_util - ini_util)
    if total <= 0 or disponible <= presupuesto:
        tramos = [(ini_util, disponible if disponible > 0 else presupuesto)]
    else:
        trozo = presupuesto / n
        tramos = []
        for i in range(n):
            centro = ini_util + disponible * (i + 0.5) / n
            ini = min(max(ini_util, centro - trozo / 2), fin_util - trozo)
            tramos.append((ini, trozo))
    valores = [_ssim_ventana(src, out, w, h, fmt, ini, dur,
                             out_w, out_h, si["off"], oi["off"],
                             ent=bool(si.get("ent")))
               for ini, dur in tramos]
    frags = [{"i": i + 1, "t": round(float(ini), 2), "dur": round(float(dur), 2),
              "ssim": round(float(val), 6)}
             for i, ((ini, dur), val) in enumerate(zip(tramos, valores))]
    return sum(valores) / len(valores), frags


def run_ssim(task):
    """Compatibilidad: devuelve solo la media."""
    media, _ = run_ssim_detail(task)
    return media


def do_tasks():
    """Análisis de calidad que el servidor le tiene asignados a esta máquina.

    Se hacen entre trabajo y trabajo. Se encadenan mientras queden y no se pase
    del tope: con 6 episodios en cola, de uno por hueco tardarían horas.
    """
    limite = time.time() + 120
    while time.time() < limite:
        try:
            ans = get("/api/worker/tasks", {"worker": NAME})
        except Exception:  # noqa: BLE001
            return
        tareas = ans.get("tasks") or []
        if not tareas:
            return
        t = tareas[0]
        jid = t.get("id")
        log("analizando la calidad del trabajo %d" % jid)
        try:
            val, frags = run_ssim_detail(t)
            post("/api/worker/%d/ssim" % jid,
                 {"worker": NAME, "ssim": val, "frags": frags})
            log("calidad del trabajo %d: SSIM %s" % (jid, ssim_pct(val)))
        except Exception as e:  # noqa: BLE001
            log("no pude analizar el trabajo %d: %s" % (jid, e))
            try:
                post("/api/worker/%d/ssim" % jid,
                     {"worker": NAME, "error": "%s: %s" % (type(e).__name__, e)})
            except Exception:  # noqa: BLE001
                return                           # sin servidor: en otra vuelta


TASKS = {"thread": None}


def tasks_in_background():
    """Con varias conversiones a la vez la máquina no queda libre nunca
    mientras haya cola: el análisis de calidad va en su hilo, de uno en uno."""
    t = TASKS["thread"]
    if t is not None and t.is_alive():
        return
    t = threading.Thread(target=do_tasks, daemon=True, name="calidad")
    TASKS["thread"] = t
    t.start()


def library_ready():
    try:
        return bool(os.listdir("/media"))
    except OSError:
        return False


def stop(signum=None, frame=None):
    """docker stop / actualización (SIGTERM): se corta lo que está convirtiendo,
    se borra la salida a medias y se devuelve a la cola. Cabe en los 10 s que
    da Docker antes de matarlo todo."""
    if STOPPING["on"]:
        return
    STOPPING["on"] = True
    log("parando: corto %d trabajo(s) y los devuelvo a la cola" % len(PROCS))
    for proc in list(PROCS.values()):
        for sig in (signal.SIGCONT, signal.SIGTERM):   # congelado no atiende a SIGTERM
            try:
                os.killpg(proc.pid, sig)
            except OSError:
                pass
    limite = time.time() + 4
    while any(p.poll() is None for p in list(PROCS.values())) and time.time() < limite:
        time.sleep(0.2)
    for proc in list(PROCS.values()):
        if proc.poll() is None:
            _hard_kill(proc.pid)
    # un solo plazo para todos los hilos (no 4 s por cada uno: con varios
    # trabajos a la vez se pasaría de los 10 s que da Docker y el aviso al
    # servidor se perdería por un SIGKILL)
    limite = time.time() + 4
    for t in [t for t in threading.enumerate() if t.name.startswith("job-")]:
        t.join(max(0.0, limite - time.time()))   # cada hilo avisa y termina
    sys.exit(0)


def main():
    if not SERVER:
        sys.exit("falta WORKER_SERVER")
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log("agente '%s' (%s) conectado a %s" % (NAME, HOST, SERVER))
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    warned = 0.0
    extra_ask = 0.0
    while True:
        # sin biblioteca montada no se pide trabajo: el comando fallaría y el
        # trabajo quedaría marcado como error sin motivo
        if not library_ready():
            if time.time() - warned > 120:
                warned = time.time()
                log("biblioteca sin montar en /media; no pido trabajo")
            time.sleep(POLL)
            continue
        if STOPPING["on"]:
            time.sleep(1)
            continue
        # el análisis de calidad: con un hueco, entre trabajo y trabajo (como
        # siempre); con varios, en su hilo, porque si no esperaría a vaciar la cola
        if SLOTS["n"] > 1:
            tasks_in_background()
        elif not running_ids():
            do_tasks()
        if len(running_ids()) >= SLOTS["n"]:
            # lleno: si el servidor da hueco extra, pedirlo (una prueba, o un
            # trabajo normal si la prueba en curso ocupa el hueco sobrante)
            if TEST_SLOT["on"] and time.time() - extra_ask >= max(POLL, 5):
                extra_ask = time.time()
                try:
                    ans = post("/api/worker/claim",
                               {"worker": NAME, "host": HOST, "version": VERSION,
                                "encoders": encoders(), "extra": True})
                except Exception as e:  # noqa: BLE001
                    log("sin conexión con el servidor:", e)
                    time.sleep(POLL)
                    continue
                _slots_from(ans)
                job = ans.get("job")
                if job and not job.get("error"):
                    with RUNNING_LOCK:
                        RUNNING.add(job.get("job_id"))
                    threading.Thread(target=_run_slot, args=(job,), daemon=True,
                                     name="job-%s" % job.get("job_id")).start()
                    continue
            time.sleep(2)
            continue
        try:
            ans = post("/api/worker/claim",
                       {"worker": NAME, "host": HOST, "version": VERSION,
                        "encoders": encoders()})
        except Exception as e:  # noqa: BLE001
            log("sin conexión con el servidor:", e)
            time.sleep(POLL)
            continue
        _slots_from(ans)
        job = ans.get("job")
        if not job or job.get("error"):
            time.sleep(POLL)
            continue
        with RUNNING_LOCK:
            RUNNING.add(job.get("job_id"))
        # cada trabajo en su hilo; si queda hueco se pide otro en la vuelta
        # siguiente, sin esperar
        threading.Thread(target=_run_slot, args=(job,), daemon=True,
                         name="job-%s" % job.get("job_id")).start()


def _run_slot(job):
    try:
        run_job(job)
    except PresetsError as e:
        # no es culpa del trabajo: se devuelve a la cola y se espera antes de
        # pedir otro, para no tumbar la cola entera en segundos
        log("trabajo %s: %s; lo devuelvo a la cola" % (job.get("job_id"), e))
        try:
            post("/api/worker/%s/finish" % job.get("job_id"),
                 {"worker": NAME, "rc": -1, "requeue": True,
                  "log": "sin perfiles: %s" % e})
        except Exception:  # noqa: BLE001
            pass
        time.sleep(60)
    except ValueError as e:            # comando rechazado
        log("trabajo %s rechazado: %s" % (job.get("job_id"), e))
        try:
            post("/api/worker/%s/finish" % job.get("job_id"),
                 {"worker": NAME, "rc": -1, "log": "comando rechazado: %s" % e})
        except Exception:  # noqa: BLE001
            pass
    except Exception as e:  # noqa: BLE001
        log("trabajo %s: fallo inesperado: %s" % (job.get("job_id"), e))
        try:                             # que no se quede «convirtiendo» para siempre
            post("/api/worker/%s/finish" % job.get("job_id"),
                 {"worker": NAME, "rc": -1, "log": "fallo del agente: %s" % e})
        except Exception:  # noqa: BLE001
            pass
    finally:
        with RUNNING_LOCK:
            RUNNING.discard(job.get("job_id"))


if __name__ == "__main__":
    main()
