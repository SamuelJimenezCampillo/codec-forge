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
VERSION = "2"

RE_PROGRESS = re.compile(r"([\d.]+)\s*%")
RE_FPS = re.compile(r"([\d.]+)\s*fps")
RE_ETA = re.compile(r"ETA\s+(?:(\d+)h)?(?:(\d+)m)?(\d+)s")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def post(path, payload, timeout=30):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(SERVER + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
    return json.loads(body or b"{}")


def fetch_presets():
    """Descarga el presets.json efectivo del servidor (incluye importados)."""
    try:
        os.makedirs(os.path.dirname(PRESETS_LOCAL) or ".", exist_ok=True)
        tmp = PRESETS_LOCAL + ".tmp"
        with urllib.request.urlopen(SERVER + "/api/presets/file", timeout=60) as r, \
                open(tmp, "wb") as fh:
            shutil.copyfileobj(r, fh)
        os.replace(tmp, PRESETS_LOCAL)
        return PRESETS_LOCAL
    except Exception as e:  # noqa: BLE001
        log("no pude descargar los perfiles:", e)
        return None


def local_cmd(cmd):
    """Cambia la ruta del fichero de perfiles por la local del contenedor."""
    local = fetch_presets()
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


def nice(cmd):
    pre = []
    if shutil.which("ionice"):
        pre += ["ionice", "-c", "3"]
    if shutil.which("nice"):
        pre = ["nice", "-n", "19"] + pre
    return pre + cmd


# trabajo que se está convirtiendo ahora mismo (None = ninguno); el servidor lo
# usa para detectar que el agente se reinició a mitad y el trabajo quedó muerto
CURRENT = {"job_id": None}


def heartbeat_loop():
    while True:
        try:
            post("/api/worker/heartbeat",
                 {"worker": NAME, "host": HOST, "version": VERSION,
                  "job_id": CURRENT["job_id"]},
                 timeout=15)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(20)


def parse_eta(text):
    m = RE_ETA.search(text)
    if not m:
        return None
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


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

    out_dir = os.path.dirname(job["out_path"])
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    cmd = local_cmd(list(job.get("cmd") or []))
    with open(script, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\n")
        fh.write(shlex.join(nice(cmd)) + "\n")
        fh.write("echo $? > %s\n" % shlex.quote(exit_path))

    log("trabajo %d: %s" % (jid, job.get("name", "")))
    with open(log_path, "wb") as logf:
        proc = subprocess.Popen(["/bin/sh", script], stdout=logf,
                                stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)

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
        time.sleep(0.5)

    if FILE_UID and job.get("out_path"):
        try:
            os.chown(job["out_path"], FILE_UID, FILE_GID)
            d = os.path.dirname(job["out_path"])
            for _ in range(6):
                if d in ("/", "") or not d.startswith("/output"):
                    break
                os.chown(d, FILE_UID, FILE_GID)
                d = os.path.dirname(d)
        except OSError as e:
            log("no pude ajustar el propietario:", e)

    tail = ""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            tail = "".join(fh.readlines()[-30:])
    except OSError:
        pass
    try:
        post("/api/worker/%d/finish" % jid,
             {"worker": NAME, "rc": rc, "log": tail}, timeout=60)
        log("trabajo %d terminado (código %s)" % (jid, rc))
    except Exception as e:  # noqa: BLE001
        log("no pude entregar el resultado del trabajo %d: %s" % (jid, e))


def _hard_kill(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass


def library_ready():
    try:
        return bool(os.listdir("/media"))
    except OSError:
        return False


def main():
    if not SERVER:
        sys.exit("falta WORKER_SERVER")
    log("agente '%s' (%s) conectado a %s" % (NAME, HOST, SERVER))
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    warned = 0.0
    while True:
        # sin biblioteca montada no se pide trabajo: el comando fallaría y el
        # trabajo quedaría marcado como error sin motivo
        if not library_ready():
            if time.time() - warned > 120:
                warned = time.time()
                log("biblioteca sin montar en /media; no pido trabajo")
            time.sleep(POLL)
            continue
        try:
            ans = post("/api/worker/claim",
                       {"worker": NAME, "host": HOST, "version": VERSION})
        except Exception as e:  # noqa: BLE001
            log("sin conexión con el servidor:", e)
            time.sleep(POLL)
            continue
        job = ans.get("job")
        if not job or job.get("error"):
            time.sleep(POLL)
            continue
        CURRENT["job_id"] = job.get("job_id")
        try:
            run_job(job)
        finally:
            CURRENT["job_id"] = None


if __name__ == "__main__":
    main()
