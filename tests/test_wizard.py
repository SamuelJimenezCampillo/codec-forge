"""Asistente «Crear perfil para estos ficheros»: propuesta sin afinar."""
import os
from unittest import mock

from fastapi.testclient import TestClient

from app import jobs, main, wizard
from tests.base import LIB, Base

URL = "http://testserver"


class TestAsistentePerfil(Base):
    def setUp(self):
        super().setUp()
        jobs._clear_imported()
        self.addCleanup(jobs._clear_imported)
        # la máquina tiene SVT (con 10 bits) y QSV (sin 10 bits)
        p = mock.patch.object(jobs, "machine_encoders",
                              return_value=["svt_av1", "svt_av1_10bit", "qsv_av1", "x265"])
        p.start()
        self.addCleanup(p.stop)

    def medir(self, preset_full, ssims, height=1080):
        """Conversiones terminadas y medidas con ese perfil."""
        for i, s in enumerate(ssims):
            jid = self.add_job(f"M{i}.mkv", status="done", preset_full=preset_full, ssim=s)
            self.conn.execute("INSERT INTO stats (job_id, preset_full, height) VALUES (?,?,?)",
                              (jid, preset_full, height))
        self.conn.commit()

    def test_codificadores_de_la_maquina_por_preferencia(self):
        ops = wizard.encoder_options("local", "av1")
        self.assertEqual([o["encoder"] for o in ops], ["svt_av1", "qsv_av1"])
        self.assertTrue(ops[0]["ten_bit"])
        self.assertFalse(ops[1]["ten_bit"])          # la máquina no tiene qsv_av1_10bit
        self.assertTrue(ops[1]["hardware"])

    def test_sin_historial_usa_el_valor_tipico(self):
        q = wizard.suggest_quality("svt_av1", 0.98, 1080)
        self.assertEqual((q["quality"], q["basis"], q["samples"]), (32, "typical", 0))
        self.assertEqual(wizard.suggest_quality("svt_av1", 0.99, 1080)["quality"], 28)
        self.assertEqual(wizard.suggest_quality("svt_av1", 0.96, 1080)["quality"], 36)
        self.assertLess(wizard.suggest_quality("svt_av1", 0.98, 720)["quality"], 32)

    def test_con_un_solo_rf_parte_de_lo_medido(self):
        # «AV1 Prueba» (RF 30) ha dado 98,5 %: para 98 % se puede subir el RF
        self.medir("AV1 Prueba", [0.985] * 6)
        q = wizard.suggest_quality("svt_av1", 0.98, 1080)
        self.assertEqual(q["basis"], "history_one")
        self.assertEqual(q["samples"], 6)
        self.assertGreater(q["quality"], 30)

    def test_con_varios_rf_ajusta_una_recta(self):
        self.medir("AV1 Prueba", [0.985] * 3)                 # RF 30
        with mock.patch.object(jobs, "load_presets", return_value=[
                {"full": "AV1 Prueba", "encoder": "svt_av1", "quality": 30, "quality_type": 2},
                {"full": "Otro", "encoder": "svt_av1", "quality": 40, "quality_type": 2}]):
            self.medir("Otro", [0.965] * 3)                    # RF 40
            q = wizard.suggest_quality("svt_av1", 0.98, 1080)
        self.assertEqual(q["basis"], "history")
        self.assertEqual(q["quality"], 32)                     # 98,5 → 96,5 en 10 RF: 98 % en 32,5

    def test_la_propuesta_avisa_de_perfiles_parecidos(self):
        ruta = os.path.join(LIB, "Cursos", "a.mp4")
        self.conn.execute("INSERT INTO files (path, name, dir, size, height, vcodec, audios)"
                          " VALUES (?,?,?,?,?,?,?)",
                          (ruta, "a.mp4", os.path.dirname(ruta), 100, 1080, "h264",
                           '[{"lang": "und", "codec": "aac", "channels": 2}]'))
        self.conn.commit()
        d = wizard.propose([ruta], "local", "av1", "balanced")
        self.assertEqual(d["encoder"]["encoder"], "svt_av1")
        self.assertEqual(d["quality"]["quality"], 32)
        self.assertEqual(d["selection"]["sample"], ruta)
        self.assertEqual(d["audio_hint"], "stereo")
        self.assertTrue(d["name"].startswith("Cursos — AV1 98"))
        self.assertIn("AV1 Prueba", [p["full"] for p in d["similar"]])   # RF 30, a 2 de 32

    def test_crear_el_perfil(self):
        res, err = wizard.create({"name": "Cursos — AV1 98 %", "encoder": "svt_av1",
                                  "ten_bit": True, "quality": 33, "resolution": "1080",
                                  "audio": "opus_stereo"})
        self.assertIsNone(err)
        p = next(x for x in jobs.load_presets() if x["full"] == res["full"])
        self.assertEqual(res["full"], "Importados/Cursos — AV1 98 %")
        self.assertEqual((p["encoder"], p["quality"], p["height"]), ("svt_av1_10bit", 33, 1080))
        self.assertEqual(p["audio_encoder"], "opus")
        # el mismo nombre otra vez: error, no se pisa
        self.assertIsNotNone(wizard.create({"name": "Cursos — AV1 98 %", "encoder": "svt_av1",
                                            "quality": 33})[1])

    def test_api(self):
        c = TestClient(main.app, base_url=URL)
        self.assertEqual(c.post("/api/presets/wizard", json={"paths": []}).status_code, 400)
        r = c.post("/api/presets/wizard/create", json={"fields": {"name": "X", "encoder": "nada"}})
        self.assertEqual(r.status_code, 400)

    def test_nombre_de_carpeta_con_sentido(self):
        self.assertEqual(wizard._folder_name("/media/Series/Serie X/T1"), "Serie X")
        self.assertEqual(wizard._folder_name("/media/Series/Lost/Temporada 2"), "Lost")
        self.assertEqual(wizard._folder_name("/media/Series/Lost/Season.03"), "Lost")
        self.assertEqual(wizard._folder_name("/media/Cursos/Python"), "Python")
