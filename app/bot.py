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
    tok = jobs.tg_token()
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
    # en marcha y en cola, todos (la lista general se corta en 200)
    lista = (jobs.list_jobs(5000, "running") + jobs.list_jobs(5000, "queued")
             if listado is None else listado)
    st = jobs.status() if estado is None else (estado or {})
    en_marcha = [j for j in lista if j.get("status") == "running"]
    en_espera = [j for j in lista if j.get("status") == "queued"]

    lineas = [_T("📋 <b>Estado de la cola</b>", "📋 <b>Queue status</b>")]

    if st.get("hold") or st.get("pause_manual"):
        lineas.append(_T("⏸ En pausa a mano", "⏸ Paused manually"))
    elif st.get("suspended") or st.get("jellyfin_transcoding"):
        quien = st.get("media_names") or "Jellyfin"
        lineas.append(_T(f"⏸ En pausa: {quien} está transcodificando",
                         f"⏸ Paused: {quien} is transcoding"))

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
        {"command": "sustituir",
         "description": jobs._T("Sustituir originales por sus conversiones",
                                "Replace originals with their conversions")},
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


# ------------------------------------------------------- /sustituir
_POR_PAGINA = 5
_SEL = {"ids": set(), "page": 1}


def _candidatos():
    """Trabajos terminados, verificados y sin sustituir (los de la web)."""
    try:
        lista = jobs.list_jobs(5000, "done")
    except Exception:  # noqa: BLE001
        return []
    return [j for j in lista
            if j.get("status") == "done" and j.get("verify_ok") == 1
            and not j.get("replaced")]


def _pagina(total, pagina, tam=_POR_PAGINA):
    """(página válida, número de páginas) sin salirse de rango."""
    paginas = max(1, (total + tam - 1) // tam)
    try:
        pagina = int(pagina)
    except (TypeError, ValueError):
        pagina = 1
    return max(1, min(pagina, paginas)), paginas


def _corto(texto, limite=30):
    t = str(texto or "")
    return t if len(t) <= limite else t[:limite - 1] + "…"


def _vista_sustituir(candidatos=None, pagina=None, marcados=None):
    """Texto y teclado de la lista de terminados, de 5 en 5."""
    cands = _candidatos() if candidatos is None else candidatos
    marcados = set(_SEL["ids"] if marcados is None else marcados)
    pag, paginas = _pagina(len(cands), _SEL["page"] if pagina is None else pagina)
    _SEL["page"] = pag
    trozo = cands[(pag - 1) * _POR_PAGINA: pag * _POR_PAGINA]

    lineas = [_T("🧹 <b>Sustituir originales</b>", "🧹 <b>Replace originals</b>")]
    if not cands:
        lineas.append("")
        lineas.append(_T("No hay conversiones terminadas y verificadas sin sustituir.",
                         "No finished, verified conversions left to replace."))
        return "\n".join(lineas), {"inline_keyboard": []}

    lineas.append(_T("Terminadas y verificadas sin sustituir: <b>%d</b>.",
                     "Finished and verified, not yet replaced: <b>%d</b>.")
                  % len(cands))
    problema = jobs.originals_problem()
    lineas.append(
        _T("Marca las que quieras y pulsa «Sustituir»." if not problema else
           "Marca las que quieras: «Sustituir» no está disponible hasta resolver el aviso.",
           "Tick the ones you want and press “Replace”." if not problema else
           "Tick the ones you want: “Replace” is unavailable until the warning is fixed."))
    if problema:
        lineas.append("")
        lineas.append("⚠️ %s" % _esc(problema))
    if marcados:
        lineas.append(_T("<b>%d marcada(s)</b>", "<b>%d ticked</b>") % len(marcados))
    teclado = []
    # el nombre va solo en su botón: repetirlo también en el texto no aportaba
    # nada y hacía la lista el doble de larga
    for n, j in enumerate(trozo, start=(pag - 1) * _POR_PAGINA + 1):
        marca = "✅" if j["id"] in marcados else "⬜"
        teclado.append([{
            "text": "%s %d. %s" % (marca, n, _corto(j.get("name"), 44)),
            "callback_data": "rs:t:%d" % j["id"],
        }])
    lineas.append("")
    lineas.append(_T("Página %d/%d", "Page %d/%d") % (pag, paginas))
    nav = []
    if pag > 1:
        nav.append({"text": "◀", "callback_data": "rs:p:%d" % (pag - 1)})
    nav.append({"text": "%d/%d" % (pag, paginas), "callback_data": "rs:nada"})
    if pag < paginas:
        nav.append({"text": "▶", "callback_data": "rs:p:%d" % (pag + 1)})
    teclado.append(nav)
    if marcados and not problema:
        teclado.append([{
            "text": _T("✅ Sustituir %d", "✅ Replace %d") % len(marcados),
            "callback_data": "rs:go",
        }])
    teclado.append([{"text": _T("✖ Cerrar", "✖ Close"), "callback_data": "rs:x"}])
    return "\n".join(lineas), {"inline_keyboard": teclado}


def _vista_confirmar(marcados=None):
    """Paso no destructivo: la lista exacta de ficheros que se tocarían."""
    ids = sorted(_SEL["ids"] if marcados is None else marcados)
    items, errores = jobs.validate_replace(ids) if ids else ([], [])
    copia = jobs.keep_originals()
    lineas = [_T("⚠️ <b>Confirmar sustitución</b>", "⚠️ <b>Confirm replace</b>"), ""]
    if not items:
        lineas.append(_T("Ninguno de los marcados se puede sustituir ahora.",
                         "None of the ticked ones can be replaced now."))
    else:
        lineas.append(_T("Se sustituirán <b>%d</b> ficheros:", "Replacing <b>%d</b> files:")
                      % len(items))
        for it in items:
            lineas.append("• %s" % _esc(_corto(it.get("name"), 60)))
        lineas.append("")
        lineas.append(_T("Con copia del original en <code>%s</code>.",
                         "Copy of the original kept in <code>%s</code>.") % jobs.ORIGINALS_NAME
                      if copia else
                      _T("⚠️ <b>Sin copia</b>: el original se borra al sustituir.",
                         "⚠️ <b>No backup</b>: the original is deleted when replaced."))
    problema = jobs.originals_problem()
    if problema:
        # el mismo motivo para todos: una vez y entero, no cortado por fichero
        lineas.append("")
        lineas.append("⚠️ %s" % _esc(problema))
    elif errores:
        lineas.append("")
        lineas.append(_T("No se tocarán %d:", "Skipping %d:") % len(errores))
        for e in errores[:5]:
            lineas.append("• %s" % _esc(str(e.get("error"))[:80]))
    botones = []
    if items:
        botones.append([{"text": _T("✅ Sí, sustituir %d", "✅ Yes, replace %d") % len(items),
                         "callback_data": "rs:ok"}])
    botones.append([{"text": _T("✖ Cancelar", "✖ Cancel"), "callback_data": "rs:no"}])
    return "\n".join(lineas), {"inline_keyboard": botones}


def _pintar(mid, texto, teclado=None):
    ok, err = jobs.edit_msg(mid, texto, reply_markup=teclado)
    if not ok:
        _log("no pude editar el mensaje:", err)


def _atiende_callback(cb):
    """Botones de /sustituir (toggle, páginas, confirmar, ejecutar)."""
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    if str(chat.get("id") or "") != jobs.tg_chat():
        return
    data = cb.get("data") or ""
    mid = msg.get("message_id")
    _api("answerCallbackQuery", {"callback_query_id": cb.get("id")}, timeout=10)

    if data.startswith("rs:t:"):
        try:
            jid = int(data.split(":")[2])
        except (IndexError, ValueError):
            return
        if jid in _SEL["ids"]:
            _SEL["ids"].discard(jid)
        else:
            _SEL["ids"].add(jid)
        _pintar(mid, *_vista_sustituir())
    elif data.startswith("rs:p:"):
        try:
            _SEL["page"] = int(data.split(":")[2])
        except (IndexError, ValueError):
            return
        _pintar(mid, *_vista_sustituir())
    elif data == "rs:go":
        _pintar(mid, *_vista_confirmar())
    elif data == "rs:no":
        _SEL["ids"].clear()
        _pintar(mid, *_vista_sustituir())
    elif data == "rs:x":
        _SEL["ids"].clear()
        _pintar(mid, _T("Lista cerrada. Escribe /sustituir para volver a abrirla.",
                        "List closed. Type /sustituir to open it again."),
                {"inline_keyboard": []})
    elif data == "rs:ok":
        ids = sorted(_SEL["ids"])
        _SEL["ids"].clear()
        if not ids:
            _pintar(mid, *_vista_sustituir())
            return
        empezados, errores = jobs.replace_many(ids)
        texto = (_T("🔁 Sustituyendo <b>%d</b> fichero(s); te aviso al terminar.",
                    "🔁 Replacing <b>%d</b> file(s); I'll tell you when done.")
                 % len(empezados))
        if errores:
            texto += "\n" + _T("No se pudieron %d:", "Could not start %d:") % len(errores)
            for e in errores[:5]:
                texto += "\n• " + _esc(str(e.get("error"))[:80])
        _pintar(mid, texto, {"inline_keyboard": []})


def _ayuda():
    return _T(
        "<b>Codec Forge</b>\n\nComandos:\n"
        "/status — estado de la cola: qué convierte, por dónde va y qué queda\n"
        "/sustituir — poner las conversiones terminadas en el sitio del original",
        "<b>Codec Forge</b>\n\nCommands:\n"
        "/status — queue status: what is encoding, how far along and what is left\n"
        "/sustituir — put finished conversions in place of the original")


def _atiende(update):
    """Procesa un update. Solo contesta al chat configurado."""
    if update.get("callback_query"):
        _atiende_callback(update["callback_query"])
        return
    msg = update.get("message") or update.get("edited_message") or {}
    chat = msg.get("chat") or {}
    if str(chat.get("id") or "") != jobs.tg_chat():
        return
    texto = (msg.get("text") or "").strip()
    if not texto.startswith("/"):
        return
    cmd = texto.split()[0][1:].split("@")[0].lower()
    if cmd in ("status", "estado", "cola"):
        jobs.notify(status_text())
    elif cmd in ("sustituir", "replace"):
        _SEL["ids"].clear()
        _SEL["page"] = 1
        texto, teclado = _vista_sustituir()
        mid, err = jobs.notify_msg(texto, reply_markup=teclado)
        if err:
            _log("no pude abrir /sustituir:", err)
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
    token_visto = jobs.tg_token()
    while True:
        tok = jobs.tg_token()
        if not tok:
            time.sleep(15)                # se quitó el token en Ajustes: esperar
            continue
        if tok != token_visto:
            token_visto = tok             # otro bot: su offset no vale
            _OFFSET["v"] = None
        try:
            params = {"timeout": 30,
                      "allowed_updates": json.dumps(["message", "callback_query"])}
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
    """Arranca el hilo de comandos una sola vez. False si no hay bot.

    Se llama al arrancar y al guardar Ajustes: así un token puesto desde la web
    funciona sin reiniciar el contenedor.
    """
    if not (jobs.tg_token() and jobs.tg_chat()):
        return False
    with _lock:
        if _ARRANCADO["v"]:
            return False
        _ARRANCADO["v"] = True
    hilo = threading.Thread(target=_loop, name="bot-telegram", daemon=True)
    hilo.start()
    return True
