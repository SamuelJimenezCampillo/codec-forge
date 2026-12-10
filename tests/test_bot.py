"""Pruebas del comando /status del bot de Telegram (sin red)."""
from unittest import mock

from app import bot, jobs

from .base import Base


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
             mock.patch.object(bot.jobs, "list_jobs", lambda: []):
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/status"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/status@codec_bot"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "/start"}})
            bot._atiende({"message": {"chat": {"id": 111}, "text": "hola"}})
            bot._atiende({"message": {"chat": {"id": 222}, "text": "/status"}})
        self.assertEqual(len(enviados), 3)          # status, status@bot y /start
        self.assertIn("Estado de la cola", enviados[0])
        self.assertIn("Codec Forge", enviados[2])   # ayuda
