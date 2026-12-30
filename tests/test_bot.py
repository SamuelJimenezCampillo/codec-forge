"""Pruebas del comando /status del bot de Telegram (sin red)."""
from unittest import mock

from app import bot, jobs

from .base import Base


def _cand(i, nombre=None):
    return {"id": i, "name": nombre or ("peli-%02d.mkv" % i), "status": "done",
            "verify_ok": 1, "replaced": None}


class TestSustituir(Base):
    def setUp(self):
        super().setUp()
        bot._SEL["ids"].clear()
        bot._SEL["page"] = 1

    def test_pagina_no_se_sale_de_rango(self):
        self.assertEqual(bot._pagina(0, 1), (1, 1))
        self.assertEqual(bot._pagina(12, 1), (1, 3))
        self.assertEqual(bot._pagina(12, 3), (3, 3))
        self.assertEqual(bot._pagina(12, 9), (3, 3))     # se recorta
        self.assertEqual(bot._pagina(12, "x"), (1, 3))

    def test_cinco_por_pagina_y_botones(self):
        cands = [_cand(i) for i in range(1, 8)]           # 7 → 2 páginas
        texto, teclado = bot._vista_sustituir(cands, 1, set())
        filas = teclado["inline_keyboard"]
        botones = [f for fila in filas for f in fila]
        self.assertEqual(sum(1 for b in botones if b["callback_data"].startswith("rs:t:")), 5)
        self.assertIn("Página 1/2", texto)
        # el nombre sale una sola vez: en el botón, no también en el texto
        self.assertNotIn("peli-01.mkv", texto)
        textos = [b["text"] for b in botones]
        self.assertIn("⬜ 1. peli-01.mkv", textos)
        self.assertNotIn("peli-06.mkv", " ".join(textos))
        self.assertTrue(any(b["callback_data"] == "rs:p:2" for b in botones))
        self.assertFalse(any(b["callback_data"] == "rs:go" for b in botones))  # nada marcado

        texto2, teclado2 = bot._vista_sustituir(cands, 2, set())
        nombres2 = [b["text"] for fila in teclado2["inline_keyboard"] for b in fila]
        self.assertIn("⬜ 7. peli-07.mkv", nombres2)
        self.assertNotIn("peli-01.mkv", " ".join(nombres2))
        self.assertNotIn("peli-01.mkv", texto2)
        botones2 = [f for fila in teclado2["inline_keyboard"] for f in fila]
        self.assertTrue(any(b["callback_data"] == "rs:p:1" for b in botones2))

    def test_marcar_enseña_boton_de_sustituir(self):
        cands = [_cand(1), _cand(2)]
        texto, teclado = bot._vista_sustituir(cands, 1, {1})
        botones = [f for fila in teclado["inline_keyboard"] for f in fila]
        self.assertIn("1 marcada", texto)
        textos = [b["text"] for fila in teclado["inline_keyboard"] for b in fila]
        self.assertIn("✅ 1. peli-01.mkv", textos)
        self.assertIn("⬜ 2. peli-02.mkv", textos)
        self.assertTrue(any(b["callback_data"] == "rs:go" for b in botones))

    def test_sin_candidatos_no_hay_botones(self):
        texto, teclado = bot._vista_sustituir([], 1, set())
        self.assertIn("No hay conversiones terminadas", texto)
        self.assertEqual(teclado["inline_keyboard"], [])

    def test_confirmacion_lista_los_ficheros(self):
        with mock.patch.object(bot.jobs, "validate_replace",
                               return_value=([{"id": 1, "name": "a.mkv", "path": "/m/a.mkv"},
                                              {"id": 2, "name": "b.mkv", "path": "/m/b.mkv"}],
                                             [{"id": 3, "error": "ya está sustituido"}])), \
             mock.patch.object(bot.jobs, "keep_originals", return_value=False):
            texto, teclado = bot._vista_confirmar({1, 2, 3})
        self.assertIn("Se sustituirán <b>2</b>", texto)
        self.assertIn("• a.mkv", texto)
        self.assertIn("• b.mkv", texto)
        self.assertIn("ya está sustituido", texto)
        self.assertIn("Sin copia", texto)
        botones = [f for fila in teclado["inline_keyboard"] for f in fila]
        self.assertTrue(any(b["callback_data"] == "rs:ok" for b in botones))

    def test_sin_originales_montada_se_explica_y_no_se_ofrece(self):
        with mock.patch.object(bot.jobs, "originals_problem", return_value="falta montar <x>"), \
             mock.patch.object(bot.jobs, "validate_replace",
                               return_value=([], [{"id": 1, "error": "falta montar <x>"}])):
            vistas = [bot._vista_sustituir([{"id": 1, "name": "a.mkv"}], 1, {1}),
                      bot._vista_confirmar({1})]
        for texto, teclado in vistas:
            self.assertIn("falta montar &lt;x&gt;", texto)
            datos = [b["callback_data"] for fila in teclado["inline_keyboard"] for b in fila]
            self.assertNotIn("rs:go", datos)
            self.assertNotIn("rs:ok", datos)

    def test_botones_marcan_y_confirman(self):
        pintados, sustituidos = [], []

        def falso_pintar(mid, texto, teclado=None):
            pintados.append(texto)

        with mock.patch.object(bot.jobs, "TG_CHAT", "111"), \
             mock.patch.object(bot, "_api", lambda *a, **k: {}), \
             mock.patch.object(bot, "_pintar", falso_pintar), \
             mock.patch.object(bot, "_candidatos", lambda: [_cand(4), _cand(5)]), \
             mock.patch.object(bot.jobs, "replace_many",
                               lambda ids: (sustituidos.append(ids) or ids, [])):
            cb = {"id": "q1", "message": {"message_id": 9, "chat": {"id": 111}}}
            bot._atiende_callback(dict(cb, data="rs:t:4"))
            self.assertEqual(bot._SEL["ids"], {4})
            bot._atiende_callback(dict(cb, data="rs:t:5"))
            self.assertEqual(bot._SEL["ids"], {4, 5})
            bot._atiende_callback(dict(cb, data="rs:t:4"))     # desmarca
            self.assertEqual(bot._SEL["ids"], {5})
            bot._atiende_callback(dict(cb, data="rs:ok"))
        self.assertEqual(sustituidos, [[5]])
        self.assertEqual(bot._SEL["ids"], set())

    def test_botones_de_otro_chat_se_ignoran(self):
        with mock.patch.object(bot.jobs, "TG_CHAT", "111"), \
             mock.patch.object(bot, "_api", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debería contestar"))):
            bot._atiende_callback({"id": "q", "data": "rs:ok",
                                   "message": {"message_id": 1, "chat": {"id": 222}}})
        self.assertEqual(bot._SEL["ids"], set())


class TestStatus(Base):
    def test_cola_vacia(self):
        txt = bot.status_text([], {})
        self.assertIn("No hay nada en la cola", txt)
        self.assertNotIn("Convirtiendo", txt)

    def test_en_marcha_y_en_espera(self):
        lista = [
            {"status": "running", "name": "Peli.mkv", "progress": 43.2,
             "eta": 3900, "worker": "pcsamuel", "fps": 21.5},
            {"status": "queued", "name": "Otra <serie>.mkv", "est_seconds": 3600,
             "worker": "local"},
            {"status": "queued", "name": "Tercera.mkv", "est_seconds": 600,
             "worker": "local"},
            {"status": "done", "name": "Vieja.mkv"},
        ]
        txt = bot.status_text(lista, {})
        self.assertIn("43 %", txt)                        # porcentaje
        self.assertIn("faltan ≈1 h 05 min", txt)          # lo que le queda
        self.assertIn("21.5 fps", txt)
        self.assertIn("pcsamuel", txt)
        self.assertIn("En espera: <b>2</b>", txt)
        self.assertIn("Otra &lt;serie&gt;.mkv", txt)      # nombre escapado
        self.assertIn("Tercera.mkv — ≈10 min", txt)
        self.assertIn("Queda ≈<b>2 h 15 min</b>", txt)    # 1h05 + 1h + 10min
        self.assertNotIn("Vieja.mkv", txt)                # lo terminado no sale

    def test_sin_medidas_lo_dice(self):
        lista = [{"status": "queued", "name": "A.mkv", "worker": "local"},
                 {"status": "running", "name": "B.mkv", "progress": 10}]
        txt = bot.status_text(lista, {})
        self.assertIn("sin datos medidos", txt)
        self.assertIn("10 %", txt)

    def test_pausa_manual_y_por_jellyfin(self):
        self.assertIn("a mano", bot.status_text([], {"pause_manual": True}))
        self.assertIn("a mano", bot.status_text([], {"hold": {"mode": "drain"},
                                                     "jellyfin_transcoding": True}))
        self.assertIn("Jellyfin", bot.status_text([], {"jellyfin_transcoding": True}))

    def test_lista_larga_se_corta(self):
        lista = [{"status": "queued", "name": "p%d.mkv" % i, "est_seconds": 60,
                  "worker": "local"} for i in range(20)]
        txt = bot.status_text(lista, {})
        self.assertIn("… y 5 más", txt)
        self.assertIn("En espera: <b>20</b>", txt)

    def test_comandos(self):
        enviados = []
        with mock.patch.object(bot.jobs, "notify", lambda t: enviados.append(t)), \
             mock.patch.object(bot.jobs, "TG_CHAT", "111"), \
             mock.patch.object(bot.jobs, "list_jobs", lambda *a, **k: []):
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/status"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/status@codec_bot"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/start"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "hola"}})
            bot._atiende({"message": {"chat": {"id": 222}, "text": "/status"}})
        self.assertEqual(len(enviados), 3)          # status, status@bot y /start
        self.assertIn("Estado de la cola", enviados[0])
        self.assertIn("Codec Forge", enviados[2])   # ayuda
