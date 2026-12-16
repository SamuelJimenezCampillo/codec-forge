"""Pruebas del agente (worker.py): reescritura del comando y biblioteca montada."""
import json
import os
import unittest
from unittest import mock

import worker

CMD = ["HandBrakeCLI", "-i", "/media/Peliculas/x.mkv", "-o", "/output/Peliculas/x.mkv",
       "--preset-import-file", "/data/presets-merged.json", "-Z", "AV1 Pelis"]


class TestComando(unittest.TestCase):
    def test_reescribe_la_ruta_de_los_perfiles(self):
        with mock.patch.object(worker, "fetch_presets", return_value="/tmp/presets.json"):
            out = worker.local_cmd(list(CMD))
        self.assertEqual(out[out.index("--preset-import-file") + 1], "/tmp/presets.json")
        self.assertEqual(out[0], "HandBrakeCLI")
        self.assertEqual(len(out), len(CMD))

    def test_sin_perfiles_no_se_arranca_el_trabajo(self):
        # antes se lanzaba con la ruta del servidor y fallaba toda la cola
        with mock.patch.object(worker, "fetch_presets", return_value=None), \
             mock.patch.object(worker, "PRESETS_LOCAL", "/tmp/no-existe-presets.json"):
            with self.assertRaises(worker.PresetsError):
                worker.local_cmd(list(CMD))
            # un comando sin fichero de perfiles no lo necesita
            self.assertEqual(worker.local_cmd(["HandBrakeCLI", "-i", "a"]), ["HandBrakeCLI", "-i", "a"])

    def test_sin_conexion_valen_los_perfiles_de_la_ultima_descarga(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".json") as fh, \
             mock.patch.object(worker, "fetch_presets", return_value=None), \
             mock.patch.object(worker, "PRESETS_LOCAL", fh.name):
            out = worker.local_cmd(list(CMD))
        self.assertEqual(out[out.index("--preset-import-file") + 1], fh.name)

    def test_solo_la_opcion_del_perfil(self):
        cmd = ["HandBrakeCLI", "--preset-import-file", "viejo.json", "-i", "a",
               "--preset-import-file", "otro.json"]
        with mock.patch.object(worker, "fetch_presets", return_value="nuevo.json"):
            out = worker.local_cmd(cmd)
        self.assertEqual(out, ["HandBrakeCLI", "--preset-import-file", "nuevo.json",
                               "-i", "a", "--preset-import-file", "nuevo.json"])

    def test_nice_conserva_el_comando(self):
        out = worker.nice(list(CMD))
        self.assertEqual(out[-len(CMD):], CMD)
        self.assertIn("nice", out)


class TestComandoRecibido(unittest.TestCase):
    """El agente no ejecuta cualquier cosa que le mande el servidor."""

    def test_acepta_lo_normal(self):
        self.assertTrue(worker.check_cmd(list(CMD)))

    def test_rechaza_otro_ejecutable(self):
        for malo in (["sh", "-c", "rm -rf /"], ["/bin/bash", "-c", "id"], []):
            with self.assertRaises(ValueError):
                worker.check_cmd(malo)

    def test_rechaza_rutas_fuera_de_sitio(self):
        with self.assertRaises(ValueError):
            worker.check_cmd(["HandBrakeCLI", "-i", "/etc/shadow", "-o", "/output/x.mkv"])

    def test_rechaza_punto_punto(self):
        with self.assertRaises(ValueError):
            worker.check_cmd(["HandBrakeCLI", "-i", "/media/../../etc/passwd", "-o", "/output/x"])

    def test_acepta_rutas_de_la_biblioteca_y_salida(self):
        self.assertTrue(worker.check_cmd(
            ["HandBrakeCLI", "-i", "/media/a/b.mkv", "-o", "/output/a/b.mkv",
             "--preset-import-file", "/data/presets.json", "-Z", "AV1 anime"]))

    def test_rechaza_rutas_escondidas_en_opciones_o_relativas(self):
        for malo in (["HandBrakeCLI", "--output=/etc/x", "-i", "/media/a.mkv"],
                     ["HandBrakeCLI", "-o", "../../etc/x", "-i", "/media/a.mkv"],
                     ["HandBrakeCLI", "--output=../x", "-i", "/media/a.mkv"]):
            with self.assertRaises(ValueError):
                worker.check_cmd(malo)

    def test_la_salida_tiene_que_estar_en_output(self):
        self.assertEqual(worker.check_out_path("/output/a/b.mkv"), "/output/a/b.mkv")
        for malo in ("/etc/x", "", None, "/output/../etc/x", "output/a.mkv"):
            with self.assertRaises(ValueError):
                worker.check_out_path(malo)


class TestToken(unittest.TestCase):
    def test_la_cabecera_lleva_el_token_si_esta_definido(self):
        with mock.patch.object(worker, "TOKEN", "secreto"):
            self.assertEqual(worker._headers().get("X-Worker-Token"), "secreto")
        with mock.patch.object(worker, "TOKEN", ""):
            self.assertNotIn("X-Worker-Token", worker._headers())


class TestBiblioteca(unittest.TestCase):
    def test_vacia_no_esta_lista(self):
        with mock.patch("os.listdir", return_value=[]):
            self.assertFalse(worker.library_ready())

    def test_con_ficheros_esta_lista(self):
        with mock.patch("os.listdir", return_value=["Peliculas"]):
            self.assertTrue(worker.library_ready())

    def test_sin_montaje_no_esta_lista(self):
        with mock.patch("os.listdir", side_effect=OSError("no existe")):
            self.assertFalse(worker.library_ready())


class TestEta(unittest.TestCase):
    def test_lee_el_eta_de_handbrake(self):
        self.assertEqual(worker.parse_eta("ETA 01h23m45s"), 5025)
        self.assertEqual(worker.parse_eta("ETA 00h00m07s"), 7)

    def test_sin_eta(self):
        self.assertIsNone(worker.parse_eta("Encoding: task 1 of 1, 3.21 %"))


class TestSsimAgente(unittest.TestCase):
    """run_ssim del agente mide igual que el servidor: 5 tramos repartidos."""

    def llamadas(self, duracion, pix_fmt="yuv420p10le", valores=None):
        def falso_run(cmd, **kw):
            if cmd[0] == "ffprobe":
                return mock.Mock(stdout=json.dumps({
                    "streams": [{"width": 1920, "height": 1080, "pix_fmt": pix_fmt}],
                    "format": {"duration": str(duracion)}}), stderr="")
            falso_run.cmd.append(cmd)
            v = (valores or [0.97])[min(len(falso_run.cmd) - 1,
                                        len(valores or [0.97]) - 1)]
            return mock.Mock(stderr=f"SSIM Y:0.9 All:{v:.4f} (12.0)\n")

        falso_run.cmd = []
        with mock.patch.object(worker.subprocess, "run", side_effect=falso_run):
            res = worker.run_ssim({"path": "orig.mkv", "out_path": "out.mkv"})
        return res, falso_run.cmd

    def test_cinco_tramos_repartidos(self):
        res, cmds = self.llamadas(3600)
        self.assertEqual(len(cmds), 5)
        ini = [float(c[c.index("-ss") + 1]) for c in cmds]
        self.assertEqual(ini, [354.0, 1074.0, 1794.0, 2514.0, 3234.0])
        self.assertEqual(cmds[0].count("-t"), 2)
        self.assertAlmostEqual(res, 0.97, places=6)

    def test_media_y_formato_del_original(self):
        res, cmds = self.llamadas(3600, valores=[0.90, 0.94, 0.96, 0.98, 1.0])
        self.assertAlmostEqual(res, 0.956, places=6)
        self.assertIn("format=yuv420p10le", cmds[0][cmds[0].index("-lavfi") + 1])

    def test_pelicula_corta_entera(self):
        _, cmds = self.llamadas(30)
        self.assertEqual(len(cmds), 1)
        self.assertEqual(float(cmds[0][cmds[0].index("-ss") + 1]), 0.0)

    def test_mismo_calculo_que_el_servidor_con_recorte_y_desfase(self):
        import app.jobs as jobs
        orig = {"streams": [{"codec_type": "video", "width": 1920,
                             "height": 1080, "pix_fmt": "yuv420p10le",
                             "start_time": "1.5"}],
                "format": {"duration": "3600"}}
        conv = {"streams": [{"codec_type": "video", "width": 1920,
                             "height": 800, "pix_fmt": "yuv420p10le",
                             "start_time": "2.0"}],
                "format": {"duration": "3600"}}
        cmds_srv, cmds_wk = [], []
        with mock.patch.object(jobs, "_probe",
                               side_effect=lambda p: orig if p == "orig.mkv" else conv), \
             mock.patch.object(jobs.subprocess, "run",
                               side_effect=lambda c, **k: (cmds_srv.append(c),
                                                           mock.Mock(stderr="All:0.9812\n"))[1]):
            v_srv, f_srv = jobs.compute_ssim_detail("orig.mkv", "out.mkv")

        def falso_wk(c, **k):
            if c[0] == "ffprobe":
                d = orig if c[-1] == "orig.mkv" else conv
                return mock.Mock(stdout=json.dumps(d), stderr="")
            cmds_wk.append(c)
            return mock.Mock(stderr="All:0.9812\n")

        with mock.patch.object(worker.subprocess, "run", side_effect=falso_wk):
            v_wk, f_wk = worker.run_ssim_detail({"path": "orig.mkv", "out_path": "out.mkv"})
        self.assertEqual(v_srv, v_wk)
        self.assertEqual(f_srv, f_wk)
        self.assertEqual(len(f_srv), 5)
        self.assertEqual(f_srv[0]["t"], 354.0)
        self.assertEqual(f_srv[0]["dur"], 12.0)
        self.assertEqual(cmds_srv, cmds_wk)
        self.assertEqual(len(cmds_wk), 5)
        lavfi = cmds_wk[0][cmds_wk[0].index("-lavfi") + 1]
        self.assertIn("force_original_aspect_ratio=decrease", lavfi)
        self.assertIn("pad=1920:1080", lavfi)
        self.assertEqual(cmds_wk[0][cmds_wk[0].index("-ss") + 1], "355.500")
        self.assertEqual(cmds_wk[0][cmds_wk[0].index("-ss", cmds_wk[0].index("-ss") + 1) + 1],
                         "356.000")


class TestReintentoPerfil(unittest.TestCase):
    """El reintento usa un perfil temporal con el RF/ICQ más bajo."""

    def _presets(self, dirpath):
        data = {"PresetList": [{
            "PresetName": "Carpeta", "ChildrenArray": [{
                "PresetName": "AV1 Pelis", "VideoQualitySlider": 30}]}]}
        ruta = os.path.join(dirpath, "presets.json")
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return ruta

    def test_baja_el_rf_y_borra_el_temporal(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = self._presets(d)
            with mock.patch.object(worker, "PRESETS_LOCAL", ruta):
                antes, despues, temporal = worker._lower_preset_file("AV1 Pelis", 5)
                try:
                    self.assertEqual((antes, despues), (30.0, 25.0))
                    self.assertTrue(os.path.exists(temporal))
                    with open(temporal, encoding="utf-8") as fh:
                        fuera = json.load(fh)
                    nodo = fuera["PresetList"][0]["ChildrenArray"][0]
                    self.assertEqual(nodo["VideoQualitySlider"], 25)
                finally:
                    os.remove(temporal)
                self.assertFalse(os.path.exists(temporal))

    def test_no_baja_por_debajo_de_cero(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "presets.json")
            with open(ruta, "w", encoding="utf-8") as fh:
                json.dump({"PresetList": [{"PresetName": "P", "VideoQualitySlider": 3}]}, fh)
            with mock.patch.object(worker, "PRESETS_LOCAL", ruta):
                antes, despues, temporal = worker._lower_preset_file("P", 5)
                try:
                    self.assertEqual((antes, despues), (3.0, 0.0))
                finally:
                    os.remove(temporal)

    def test_sin_calidad_no_hay_reintento(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "presets.json")
            with open(ruta, "w", encoding="utf-8") as fh:
                json.dump({"PresetList": [{"PresetName": "P", "VideoAvgBitrate": 2000}]}, fh)
            with mock.patch.object(worker, "PRESETS_LOCAL", ruta):
                self.assertIsNone(worker._lower_preset_file("P", 5))

    def test_local_cmd_usa_el_temporal(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".json") as fh:
            with mock.patch.object(worker, "fetch_presets", side_effect=AssertionError):
                out = worker.local_cmd(list(CMD), local_file=fh.name)
        self.assertEqual(out[out.index("--preset-import-file") + 1], fh.name)


class TestReintentoRunJob(unittest.TestCase):
    """run_job reintenta una sola vez con el perfil temporal y avisa del RF."""

    def test_reintenta_una_vez_y_deja_la_nota(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            tmp_preset = os.path.join(d, "retry.json")
            with open(tmp_preset, "w", encoding="utf-8") as fh:
                fh.write("{}")
            entregas = []
            job = {
                "job_id": 999, "name": "peli", "out_path": "/tmp/peli.mkv",
                "preset": "AV1 Pelis", "path": "/media/peli.mkv",
                "cmd": ["HandBrakeCLI", "-i", "/media/peli.mkv", "-o", "/tmp/peli.mkv"],
                "ssim_midcheck": True, "ssim_min": 0.95, "ssim_retry": True,
                "ssim_retry_step": 5, "ssim_complete": False,
                "ssim_skip_start": 0, "ssim_skip_end": 0,
            }
            with mock.patch.object(worker, "LOGS", d), \
                 mock.patch.object(worker, "local_cmd", lambda cmd, local_file=None: list(cmd)), \
                 mock.patch.object(worker, "check_cmd", lambda cmd: True), \
                 mock.patch.object(worker, "check_out_path", lambda p: os.path.join(d, "out.mkv")), \
                 mock.patch.object(worker, "_ssim_info", return_value={
                     "w": 1920, "h": 1080, "dur": 3600.0, "diez": False}), \
                 mock.patch.object(worker, "_midcheck_ssim", side_effect=[0.90, 0.99]), \
                 mock.patch.object(worker, "_lower_preset_file",
                                   return_value=(30.0, 25.0, tmp_preset)), \
                 mock.patch.object(worker, "_remux_mkv", return_value=True), \
                 mock.patch.object(worker, "post", return_value={"cancel": False, "pause": False}), \
                 mock.patch.object(worker, "deliver",
                                   side_effect=lambda jid, rc, tail: entregas.append((jid, rc, tail))), \
                 mock.patch.object(worker, "nice", return_value=[
                     "sh", "-c", "i=0; while [ $i -lt 5 ]; do "
                     "echo 'Encoding: task 1 of 1, 30.00 % fps'; sleep 0.8; "
                     "i=$((i+1)); done; exit 0"]):
                worker.run_job(job)
            self.assertEqual(len(entregas), 1)
            self.assertEqual(entregas[0][0], 999)
            self.assertEqual(entregas[0][1], 0)
            self.assertIn("RF/ICQ bajado de 30 a 25", entregas[0][2])
            self.assertFalse(os.path.exists(tmp_preset))


class TestMidcheckExclusiones(unittest.TestCase):
    """Ni pruebas ni el reintento pasan por el SSIM intermedio; el 0 es umbral."""

    def _run(self, extra, val=0.5):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            entregas = []
            job = {
                "job_id": 998, "name": "x", "out_path": "/tmp/x.mkv",
                "preset": "P", "path": "/media/x.mkv",
                "cmd": ["HandBrakeCLI", "-i", "/media/x.mkv", "-o", "/tmp/x.mkv"],
                "ssim_midcheck": True, "ssim_min": 0, "ssim_retry": True,
                "ssim_skip_start": 0, "ssim_skip_end": 0,
            }
            job.update(extra)
            with mock.patch.object(worker, "LOGS", d), \
                 mock.patch.object(worker, "local_cmd", lambda cmd, local_file=None: list(cmd)), \
                 mock.patch.object(worker, "check_cmd", lambda cmd: True), \
                 mock.patch.object(worker, "check_out_path", lambda p: os.path.join(d, "out.mkv")), \
                 mock.patch.object(worker, "_ssim_info", return_value={
                     "w": 1920, "h": 1080, "dur": 3600.0, "diez": False}), \
                 mock.patch.object(worker, "_midcheck_ssim", return_value=val) as mid, \
                 mock.patch.object(worker, "_remux_mkv", return_value=True), \
                 mock.patch.object(worker, "post", return_value={"cancel": False, "pause": False}), \
                 mock.patch.object(worker, "deliver",
                                   side_effect=lambda jid, rc, tail: entregas.append((jid, rc, tail))), \
                 mock.patch.object(worker, "nice", return_value=[
                     "sh", "-c", "i=0; while [ $i -lt 8 ]; do "
                     "echo 'Encoding: task 1 of 1, 30.00 % fps'; sleep 0.5; "
                     "i=$((i+1)); done; exit 0"]):
                worker.run_job(job)
            self.assertEqual(entregas[0][1], 0)
            return mid

    def test_trabajo_test_no_mide(self):
        mid = self._run({"kind": "test"})
        mid.assert_not_called()

    def test_reintento_no_vuelve_a_medir(self):
        mid = self._run({"_ssim_retried": True})
        mid.assert_not_called()

    def test_umbral_cero_no_convierte_en_cero_noventa_y_cinco(self):
        mid = self._run({})
        mid.assert_called()


class TestVariasALaVez(unittest.TestCase):
    """Con más huecos, el agente pide trabajos hasta llenarlos, cada uno en su hilo."""

    def setUp(self):
        worker.RUNNING.clear()
        worker.SLOTS["n"] = 1
        self.addCleanup(worker.RUNNING.clear)

    def test_pide_hasta_llenar_los_huecos(self):
        import threading
        suelta = threading.Event()
        pedidos = []

        def post(path, payload, timeout=30):
            if path == "/api/worker/claim":
                pedidos.append(payload)
                return {"slots": 2, "job": {"job_id": 10 + len(pedidos), "cmd": [], "out_path": "/output/x.mkv"}}
            return {}

        class Basta(Exception):
            pass

        def sleep(_s):
            raise Basta

        with mock.patch.object(worker, "SERVER", "http://srv"), \
             mock.patch.object(worker, "heartbeat_loop", lambda: None), \
             mock.patch.object(worker, "library_ready", return_value=True), \
             mock.patch.object(worker, "do_tasks"), \
             mock.patch.object(worker, "encoders", return_value=None), \
             mock.patch.object(worker, "post", side_effect=post), \
             mock.patch.object(worker, "run_job", side_effect=lambda job: suelta.wait(5)), \
             mock.patch.object(worker.time, "sleep", side_effect=sleep):
            with self.assertRaises(Basta):       # lleno: espera en vez de pedir otro
                worker.main()
            self.assertEqual(len(pedidos), 2)
            self.assertEqual(worker.running_ids(), [11, 12])
            suelta.set()
        for t in [t for t in threading.enumerate() if t.name.startswith("job-")]:
            t.join(5)
        self.assertEqual(worker.running_ids(), [])          # al terminar dejan el hueco

    def test_comando_rechazado_libera_el_hueco_y_avisa(self):
        worker.RUNNING.add(7)
        enviados = []
        with mock.patch.object(worker, "run_job", side_effect=ValueError("no es HandBrake")), \
             mock.patch.object(worker, "post", side_effect=lambda p, d, timeout=30: enviados.append((p, d))):
            worker._run_slot({"job_id": 7})
        self.assertEqual(worker.running_ids(), [])
        self.assertEqual(enviados[0][0], "/api/worker/7/finish")

    def test_el_latido_manda_todos_los_trabajos(self):
        worker.RUNNING.update({3, 5})
        enviado = {}

        class Basta(Exception):
            pass

        def post(path, payload, timeout=30):
            enviado.update(payload)
            return {"slots": 2}
        with mock.patch.object(worker, "post", side_effect=post), \
             mock.patch.object(worker, "encoders", return_value=None), \
             mock.patch.object(worker.time, "sleep", side_effect=Basta):
            with self.assertRaises(Basta):
                worker.heartbeat_loop()
        self.assertEqual((enviado["job_ids"], enviado["job_id"], enviado["version"]), ([3, 5], 3, worker.VERSION))
        self.assertGreaterEqual(int(worker.VERSION), 4)
        self.assertEqual(worker.SLOTS["n"], 2)


class TestPararElContenedor(unittest.TestCase):
    """SIGTERM: el agente corta HandBrake y espera a que cada hilo avise al servidor."""

    def tearDown(self):
        worker.STOPPING["on"] = False
        worker.PROCS.clear()

    @unittest.skipUnless(hasattr(os, "killpg"), "señales POSIX")
    def test_corta_los_procesos_y_sale(self):
        import subprocess
        import threading
        proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        worker.PROCS[1] = proc
        avisado = []
        t = threading.Thread(target=lambda: (proc.wait(), avisado.append(1)), name="job-1")
        t.start()
        with self.assertRaises(SystemExit):
            worker.stop()
        self.assertIsNotNone(proc.returncode)
        self.assertEqual(avisado, [1])              # el hilo terminó antes de salir
        self.assertTrue(worker.STOPPING["on"])


class TestEntregaYPerfiles(unittest.TestCase):
    def test_la_entrega_insiste_hasta_que_el_servidor_contesta(self):
        intentos = []

        def post(path, payload, timeout=30):
            intentos.append(timeout)
            if len(intentos) < 4:
                raise OSError("servidor reiniciándose")
            return {"ok": True}
        with mock.patch.object(worker, "post", side_effect=post), \
             mock.patch.object(worker.time, "sleep"):
            self.assertTrue(worker.deliver(7, 0, "log"))
        self.assertEqual(len(intentos), 4)

    def test_al_pararse_hace_un_ultimo_intento(self):
        intentos = []

        def post(path, payload, timeout=30):
            intentos.append(timeout)
            if len(intentos) == 1:
                worker.STOPPING["on"] = True          # llega el SIGTERM durante la espera
                raise OSError("servidor caído")
            return {"ok": True}
        try:
            with mock.patch.object(worker, "post", side_effect=post), \
                 mock.patch.object(worker.time, "sleep"):
                self.assertTrue(worker.deliver(7, 0, "log"))
        finally:
            worker.STOPPING["on"] = False
        self.assertEqual(intentos, [300, 5])

    def test_si_el_trabajo_ya_no_existe_no_insiste(self):
        import io
        import urllib.error
        err = urllib.error.HTTPError("u", 404, "no", {}, io.BytesIO(b"{}"))
        with mock.patch.object(worker, "post", side_effect=err) as p, \
             mock.patch.object(worker.time, "sleep"):
            self.assertFalse(worker.deliver(7, 0, "log"))
        self.assertEqual(p.call_count, 1)

    def test_los_perfiles_se_piden_por_la_ruta_de_agentes_y_luego_por_la_antigua(self):
        import io
        import tempfile
        pedidas = []

        def urlopen(req, timeout=0):
            pedidas.append((req.full_url, req.headers))
            if req.full_url.endswith("/api/worker/presets"):
                raise OSError("404")                      # servidor antiguo
            return io.BytesIO(b'{"PresetList": []}')
        d = tempfile.mkdtemp()
        with mock.patch.object(worker, "SERVER", "http://srv"), \
             mock.patch.object(worker, "TOKEN", "secreto"), \
             mock.patch.object(worker, "PRESETS_LOCAL", os.path.join(d, "p.json")), \
             mock.patch("urllib.request.urlopen", side_effect=urlopen):
            self.assertEqual(worker.fetch_presets(), os.path.join(d, "p.json"))
        self.assertEqual([u for u, _h in pedidas],
                         ["http://srv/api/worker/presets", "http://srv/api/presets/file"])
        self.assertIn("secreto", str(pedidas[0][1]))      # con el token de agente

    def test_una_pagina_de_login_no_vale_como_perfiles(self):
        import io
        import tempfile
        d = tempfile.mkdtemp()
        with mock.patch.object(worker, "SERVER", "http://srv"), \
             mock.patch.object(worker, "PRESETS_LOCAL", os.path.join(d, "p.json")), \
             mock.patch("urllib.request.urlopen", side_effect=lambda r, timeout=0: io.BytesIO(b"<html>login</html>")):
            self.assertIsNone(worker.fetch_presets())
        self.assertFalse(os.path.exists(os.path.join(d, "p.json")))

    def test_sin_perfiles_el_trabajo_vuelve_a_la_cola(self):
        worker.RUNNING.add(9)
        enviados = []
        with mock.patch.object(worker, "run_job", side_effect=worker.PresetsError("x")), \
             mock.patch.object(worker, "post", side_effect=lambda p, d, timeout=30: enviados.append((p, d))), \
             mock.patch.object(worker.time, "sleep"):
            worker._run_slot({"job_id": 9})
        self.assertEqual(enviados[0][0], "/api/worker/9/finish")
        self.assertTrue(enviados[0][1]["requeue"])
        self.assertEqual(worker.running_ids(), [])



class TestHuecoDePrueba(unittest.TestCase):
    """El agente solo pide hueco extra si el servidor lo anuncia (agentes 7+)."""

    def tearDown(self):
        worker.TEST_SLOT["on"] = False
        worker.SLOTS["n"] = 1

    def test_lee_el_permiso_del_servidor(self):
        worker._slots_from({"slots": 1, "test_slot": True})
        self.assertTrue(worker.TEST_SLOT["on"])
        worker._slots_from({"slots": 1, "test_slot": False})
        self.assertFalse(worker.TEST_SLOT["on"])

    def test_servidor_antiguo_sin_clave_no_activa_el_hueco(self):
        worker.TEST_SLOT["on"] = True
        worker._slots_from({"slots": 1})
        self.assertFalse(worker.TEST_SLOT["on"])

if __name__ == "__main__":
    unittest.main()


class TestCodificadores(unittest.TestCase):
    """El agente informa de lo que su HandBrake puede usar (sin tarjeta, ni QSV ni NVENC)."""

    def test_lee_la_ayuda_de_handbrake(self):
        ayuda = ("   -e, --encoder <string>  Select video encoder:\n"
                 "                               svt_av1\n"
                 "                               nvenc_h265\n"
                 "       --encoder-preset <string>\n")
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=ayuda, stderr="")):
            self.assertEqual(worker.detect_encoders(), ["svt_av1", "nvenc_h265"])

    def test_sin_handbrake_no_inventa(self):
        with mock.patch("subprocess.run", side_effect=OSError("no está")):
            self.assertIsNone(worker.detect_encoders())
