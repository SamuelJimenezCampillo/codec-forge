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

    def test_estimacion_de_tamano_y_tiempo(self):
        sel = {"size": 1000, "_pixels": [(100, 1920, 1080, 24)]}
        rate = 1920 * 1080 * 24 * 4                     # 4× tiempo real
        # medido: 40 % del tamaño con RF 30; con RF 36 (6 más) la mitad
        tam, seg = wizard.estimate(sel, "svt_av1", 36, (0.4, 30.0, rate))
        self.assertEqual(tam, 200)
        self.assertEqual(seg, 25)
        # con tope de 720p se convierten menos píxeles: más rápido
        _t, seg720 = wizard.estimate(sel, "svt_av1", 36, (0.4, 30.0, rate), "720")
        self.assertLess(seg720, seg)
        # sin medidas no se inventa nada
        self.assertEqual(wizard.estimate(sel, "svt_av1", 36, (None, None, None)), (None, None))

    def test_los_objetivos_traen_su_estimacion(self):
        ruta = os.path.join(LIB, "Cursos", "b.mp4")
        self.conn.execute("INSERT INTO files (path, name, dir, size, width, height, fps, duration, vcodec)"
                          " VALUES (?,?,?,?,?,?,?,?,?)",
                          (ruta, "b.mp4", os.path.dirname(ruta), 1000, 1920, 1080, 24, 100, "h264"))
        jid = self.add_job("B.mkv", status="done", preset_full="AV1 Prueba", ssim=0.98)
        self.conn.execute("INSERT INTO stats (job_id, preset_full, target, in_size, out_size, duration,"
                          " seconds, width, height, fps, worker) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (jid, "AV1 Prueba", "av1", 1000, 400, 100, 25, 1920, 1080, 24, "local"))
        self.conn.commit()
        d = wizard.propose([ruta], "local", "av1", "balanced")
        self.assertEqual([g["goal"] for g in d["goals"]], ["quality", "balanced", "saving"])
        tam = [g["size"] for g in d["goals"]]
        self.assertTrue(tam[0] > tam[1] > tam[2])         # más calidad, más tamaño
        self.assertTrue(all(g["seconds"] for g in d["goals"]))
        self.assertNotIn("_pixels", d["selection"])

    def test_cambia_a_una_maquina_que_pueda(self):
        tiene = {"local": ["x265"], "ganimedes": ["qsv_av1"]}
        with mock.patch.object(jobs, "machine_encoders", side_effect=lambda w: tiene.get(w or "local")), \
             mock.patch.object(jobs, "workers_status", return_value=[
                 {"name": "local", "online": True}, {"name": "ganimedes", "online": True}]):
            self.assertEqual(wizard.pick_machine("local", "hevc"), ("local", None))
            maquina, aviso = wizard.pick_machine("local", "av1")
        self.assertEqual(maquina, "ganimedes")
        self.assertIn("ganimedes", aviso)

    def test_primero_el_perfil_hecho_para_esa_carpeta(self):
        wizard.create({"name": "Cursos — AV1 98 %", "encoder": "svt_av1", "quality": 44})
        sim = wizard.similar_presets("svt_av1", 32, "", "Cursos")
        self.assertEqual(sim[0]["full"], "Importados/Cursos — AV1 98 %")     # RF 44, pero es suyo
        self.assertTrue(sim[0]["for_folder"])
        self.assertIn("AV1 Prueba", [p["full"] for p in sim])                # RF 30, parecido

    def test_perfil_parecido_con_la_misma_resolucion_de_salida(self):
        # con «mantener», un perfil capado por debajo de los ficheros recortaría
        def p(full, height=None):
            return {"full": full, "encoder": "svt_av1", "quality": 30, "quality_type": 2,
                    "height": height, "name": full}
        perfiles = [p("P/1080", 1080), p("P/2160", 2160), p("P/sin"), p("P/720", 720)]
        with mock.patch.object(jobs, "visible_presets", return_value=perfiles):
            cuatro_k = [x["full"] for x in wizard.similar_presets("svt_av1", 30, "", "", 2160)]
            hd = [x["full"] for x in wizard.similar_presets("svt_av1", 30, "", "", 1080)]
            capado = [x["full"] for x in wizard.similar_presets("svt_av1", 30, "720", "", 1080)]
        self.assertEqual(cuatro_k, ["P/2160", "P/sin"])
        self.assertEqual(hd, ["P/1080", "P/2160", "P/sin"])
        self.assertEqual(capado, ["P/720"])

    def test_vt_h265_sube_la_calidad_al_subir_el_valor(self):
        # en VideoToolbox el número es calidad, no RF: al revés que SVT
        q = {g: wizard.suggest_quality("vt_h265", g, 1080)["quality"] for g in (0.99, 0.98, 0.96)}
        self.assertGreater(q[0.99], q[0.98])
        self.assertGreater(q[0.98], q[0.96])
        sel = {"size": 1000, "_pixels": [(100, 1920, 1080, 24)]}
        params = (0.4, 60.0, 1e9)
        bajo = wizard.estimate(sel, "vt_h265", 62, params)[0]
        alto = wizard.estimate(sel, "vt_h265", 70, params)[0]
        self.assertGreater(alto, bajo)                  # más calidad, más tamaño

    def test_seleccion_de_mas_de_500_ficheros(self):
        paths, rows = [], []
        for i in range(510):
            ruta = os.path.join(LIB, "Cursos", f"f{i:04d}.mp4")
            paths.append(ruta)
            rows.append((ruta, f"f{i:04d}.mp4", os.path.dirname(ruta), 10, 1920, 1080, "h264"))
        self.conn.executemany("INSERT INTO files (path, name, dir, size, width, height, vcodec)"
                              " VALUES (?,?,?,?,?,?,?)", rows)
        self.conn.commit()
        sel = wizard.selection_summary(paths)
        self.assertEqual((sel["count"], sel["known"], len(sel["_pixels"])), (510, 510, 510))
        self.assertEqual(sel["folder"], "Cursos")

    def test_ficheros_en_la_raiz_no_dan_nombre_de_carpeta(self):
        ruta = os.path.join(LIB, "suelto.mp4")
        self.conn.execute("INSERT INTO files (path, name, dir, size, height, vcodec)"
                          " VALUES (?,?,?,?,?,?)",
                          (ruta, "suelto.mp4", LIB, 100, 1080, "h264"))
        self.conn.commit()
        self.assertEqual(wizard.selection_summary([ruta])["folder"], "")

    def test_calidad_obligatoria_y_en_rango(self):
        for mala in (None, "", "abc", 999, True):
            r, err = wizard.create({"name": "X", "encoder": "svt_av1", "quality": mala})
            self.assertIsNone(r, mala)
            self.assertTrue(err, mala)

    def test_api_propuesta_y_creacion(self):
        ruta = os.path.join(LIB, "Cursos", "c.mp4")
        self.conn.execute("INSERT INTO files (path, name, dir, size, width, height, fps, duration, vcodec)"
                          " VALUES (?,?,?,?,?,?,?,?,?)",
                          (ruta, "c.mp4", os.path.dirname(ruta), 1000, 1920, 1080, 24, 100, "h264"))
        self.conn.commit()
        c = TestClient(main.app, base_url=URL)
        r = c.post("/api/presets/wizard", json={"paths": [ruta], "worker": "local",
                                                "codec": "av1", "goal": "balanced"})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        r = c.post("/api/presets/wizard/create", json={"fields": {
            "name": d["name"], "encoder": d["encoder"]["encoder"],
            "ten_bit": d["encoder"]["ten_bit"], "quality": d["quality"]["quality"],
            "resolution": "", "audio": "copy"}})
        self.assertEqual(r.status_code, 200)
        self.assertIn(r.json()["full"], [p["full"] for p in jobs.load_presets()])
