"""Comandos del bot de Telegram.

De momento uno: /status (o /estado, /cola), que contesta con el estado de la
cola —qué se está convirtiendo, por dónde va, qué queda en espera y cuánto
falta— usando los mismos datos que la web.

El bot solo escucha en el chat configurado (TELEGRAM_CHAT_ID); cualquier otro
chat se ignora sin contestar.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import jobs

API = "https://api.telegram.org/bot%s/%s"
_OFFSET = {"v": None}
_ARRANCADO = {"v": False}
_lock = threading.Lock()
_MAX_FILAS = 15


def _log(*a):
    print("[bot]", *a, flush=True)


def _api(metodo, params=None, timeout=40):
    tok = (jobs.TG_TOKEN or "").strip()
    url = API % (tok, metodo)
    data = urllib.parse.urlencode(params or {}).encode()
    with urllib.request.urlopen(url, data=data, timeout=timeout) as fh:
        return json.loads(fh.read() or b"{}")


def _esc(txt):
    return (str(txt or "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _T(es, en):
    return jobs._T(es, en)


def _dur(seg):
    """Segundos → «45 min», «2 h 10 min», «3 d 4 h». None si no se sabe."""
    if seg is None:
        return None
    try:
        seg = int(max(0, float(seg)))
    except (TypeError, ValueError):
        return None
    if seg < 60:
        return "%d s" % seg
    minutos = seg // 60
    if minutos < 60:
        return _T("%d min", "%d min") % minutos
    horas, minutos = divmod(minutos, 60)
    if horas < 24:
        if not minutos:
            return _T("%d h", "%d h") % horas
        return _T("%d h %02d min", "%d h %02d min") % (horas, minutos)
    dias, horas = divmod(horas, 24)
    return _T("%d d %d h", "%d d %d h") % (dias, horas)


def _restante(job):
    """Segundos que le quedan a un trabajo en marcha, o None si no se sabe."""
    if job.get("eta"):
        try:
            return float(job["eta"])
        except (TypeError, ValueError):
            pass
    est, pct = job.get("est_seconds"), job.get("progress")
    if est and pct is not None:
        return float(est) * max(0.0, 1.0 - float(pct) / 100.0)
    return None


def status_text(listado=None, estado=None):
    """Mensaje HTML de /status a partir de jobs.list_jobs() y jobs.status()."""
    lista = jobs.list_jobs() if listado is None else listado
    st = jobs.status() if estado is None else (estado or {})
    en_marcha = [j for j in lista if j.get("status") == "running"]
    en_espera = [j for j in lista if j.get("status") == "queued"]

    lineas = [_T("📋 <b>Estado de la cola</b>", "📋 <b>Queue status</b>")]

    if st.get("pause_manual"):
        lineas.append(_T("⏸ En pausa a mano", "⏸ Paused manually"))
    elif st.get("suspended") or st.get("jellyfin_transcoding"):
        lineas.append(_T("⏸ En pausa: Jellyfin está transcodificando",
                         "⏸ Paused: Jellyfin is transcoding"))

    if not en_marcha and not en_espera:
        lineas.append("")
        lineas.append(_T("No hay nada en la cola.", "The queue is empty."))
        return "\n".join(lineas)

    total = 0.0          # segundos que quedan, sumando lo que se sabe
    faltan_datos = False

    for j in en_marcha:
        rest = _restante(j)
        if rest is None:
            faltan_datos = True
        else:
            total += rest
        piezas = []
        pct = j.get("progress")
        if pct is not None:
            piezas.append("%.0f %%" % float(pct))
        if rest is not None:
            piezas.append(_T("faltan ≈%s", "≈%s left") % _dur(rest))
        if j.get("fps"):
            piezas.append("%.1f fps" % float(j["fps"]))
        piezas.append(_esc(j.get("worker") or "local"))
        lineas.append("")
        lineas.append(_T("▶️ Convirtiendo: <b>%s</b>", "▶️ Encoding: <b>%s</b>")
                      % _esc(j.get("name") or "?"))
        lineas.append("   " + " · ".join(piezas))

    if en_espera:
        filas = []
        for n, j in enumerate(en_espera, start=1):
            est = j.get("est_seconds")
            if est:
                total += float(est)
            else:
                faltan_datos = True
            if n <= _MAX_FILAS:
                dur = _dur(est)
                filas.append("%d. %s%s" % (n, _esc(j.get("name") or "?"),
                                           (" — ≈" + dur) if dur else ""))
        lineas.append("")
        lineas.append(_T("🕓 En espera: <b>%d</b>", "🕓 Waiting: <b>%d</b>")
                      % len(en_espera))
        lineas.extend(filas)
        if len(en_espera) > _MAX_FILAS:
            lineas.append(_T("… y %d más", "… and %d more")
                          % (len(en_espera) - _MAX_FILAS))

    lineas.append("")
    if not faltan_datos:
        lineas.append(_T("Queda ≈<b>%s</b> en total", "≈<b>%s</b> left overall")
                      % _dur(total))
    else:
        lineas.append(_T("Queda ≈<b>%s</b> y algo sin datos medidos",
                         "≈<b>%s</b> left plus some without data") % _dur(total))
    return "\n".join(lineas)


def _comandos():
    """Lista que Telegram usa para el autocompletado y el menú."""
    return [
        {"command": "status",
         "description": jobs._T("Estado de la cola: qué convierte y cuánto queda",
                                "Queue status: what is encoding and what is left")},
        {"command": "ayuda",
         "description": jobs._T("Qué comandos tiene el bot",
                                "Which commands the bot has")},
    ]


def registrar_comandos():
    """Publica la lista en Telegram (setMyCommands). Sin ella, el cliente no
    autocompleta ni enseña el menú de comandos."""
    try:
        _api("setMyCommands", {"commands": json.dumps(_comandos())}, timeout=15)
        return True
    except Exception as e:  # noqa: BLE001
        _log("no pude registrar los comandos:", type(e).__name__)
        return False


def _ayuda():
    return _T(
        "<b>Codec Forge</b>\n\nComandos:\n"
        "/status — estado de la cola: qué convierte, por dónde va y qué queda",
        "<b>Codec Forge</b>\n\nCommands:\n"
        "/status — queue status: what is encoding, how far along and what is left")


def _atiende(update):
    """Procesa un update. Solo contesta al chat configurado."""
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    if str(chat.get("id") or "") != str(jobs.TG_CHAT or ""):
        return
    texto = (msg.get("text") or "").strip()
    if not texto.startswith("/"):
        return
    cmd = texto.split()[0][1:].split("@")[0].lower()
    if cmd in ("status", "estado", "cola"):
        jobs.notify(status_text())
    elif cmd in ("start", "help", "ayuda"):
        jobs.notify(_ayuda())


def _loop():
    backoff = 5
    # la primera vez se tira lo que hubiera sin leer: un /status de hace días
    # no interesa y no se debe contestar a mensajes viejos
    try:
        resp = _api("getUpdates", {"offset": -1, "timeout": 0})
        for up in resp.get("result") or []:
            _OFFSET["v"] = up["update_id"] + 1
    except Exception:  # noqa: BLE001
        pass
    registrar_comandos()
    _log("escuchando comandos (/status)")
    while True:
        try:
            params = {"timeout": 30, "allowed_updates": json.dumps(["message"])}
            if _OFFSET["v"] is not None:
                params["offset"] = _OFFSET["v"]
            resp = _api("getUpdates", params, timeout=45)
            backoff = 5
            for up in resp.get("result") or []:
                _OFFSET["v"] = up["update_id"] + 1
                try:
                    _atiende(up)
                except Exception as e:  # noqa: BLE001
                    _log("fallo atendiendo un mensaje:", e)
        except urllib.error.HTTPError as e:
            # 409 = otra instancia escuchando el mismo bot
            _log("getUpdates HTTP %s" % e.code)
            time.sleep(60 if e.code == 409 else backoff)
        except Exception as e:  # noqa: BLE001
            _log("sin conexión con Telegram:", type(e).__name__)
            time.sleep(backoff)
            backoff = min(60, backoff * 2)


def start():
    """Arranca el hilo de comandos una sola vez. False si no hay bot."""
    if not (jobs.TG_TOKEN and jobs.TG_CHAT):
        return False
    with _lock:
        if _ARRANCADO["v"]:
            return False
        _ARRANCADO["v"] = True
    hilo = threading.Thread(target=_loop, name="bot-telegram", daemon=True)
    hilo.start()
    return True
