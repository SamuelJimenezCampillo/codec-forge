"""Pruebas de la lógica que no toca ficheros de vídeo reales.

    python3 -m unittest -v tests.test_core
"""
import os
import time
import unittest
from unittest import mock

from app import auth, db, jobs, scanner, settings
from tests.base import LIB, PRESET, Base


class TestTelegramEnAjustes(Base):
    """Token, chat y URL pública se pueden poner desde la web (manda sobre el entorno)."""

    def test_ajustes_mandan_y_el_entorno_es_el_valor_inicial(self):
        with mock.patch.object(jobs, "TG_TOKEN", "del-env"), mock.patch.object(jobs, "TG_CHAT", "1"), \
             mock.patch.object(jobs, "BASE_URL", "http://env"):
            self.assertEqual((jobs.tg_token(), jobs.tg_chat(), jobs.base_url()), ("del-env", "1", "http://env"))
            settings.update({"telegram_token": "web", "telegram_chat": "-1002", "public_url": "http://web:8099/"})
            self.assertEqual((jobs.tg_token(), jobs.tg_chat(), jobs.base_url()), ("web", "-1002", "http://web:8099"))

    def test_validacion(self):
        settings.update({"telegram_chat": "no es un chat", "public_url": "ftp://x"})
        self.assertEqual((settings.get("telegram_chat"), settings.get("public_url")), ("", ""))
        settings.update({"telegram_chat": "@mi_canal"})
        self.assertEqual(settings.get("telegram_chat"), "@mi_canal")

    def test_el_token_no_sale_al_navegador_y_arranca_el_bot(self):
        from fastapi.testclient import TestClient
        from app import bot
        from app.main import app
        c = TestClient(app)
        with mock.patch.object(bot, "start") as arranque:
            r = c.put("/api/settings", json={"values": {"telegram_token": "123:SECRETO", "telegram_chat": "42"}})
        self.assertEqual(r.status_code, 200)
        arranque.assert_called_once()
        d = r.json()["settings"]
        self.assertEqual(d["telegram_token"], "")
        self.assertTrue(d["telegram_token_set"])
        self.assertNotIn("SECRETO", c.get("/api/settings").text)
        self.assertEqual(jobs.tg_token(), "123:SECRETO")
        c.put("/api/settings", json={"values": {"telegram_token": "__clear__"}})
        self.assertEqual(settings.get("telegram_token"), "")


class TestSettings(Base):
    def test_defaults_y_validacion(self):
        self.assertFalse(settings.get("auth_enabled"))
        self.assertEqual(settings.get("retention_days"), 0)
        self.assertEqual(settings.DEFAULTS["originals_keep_days"], 0)   # las copias no caducan solas
        settings.update({"retention_days": "9999"})       # se convierte a int
        self.assertEqual(settings.get("retention_days"), 9999)
        settings.update({"retention_days": -5})
        self.assertEqual(settings.get("retention_days"), 0)

    def test_valor_no_permitido_se_ignora(self):
        settings.update({"audio_fallback": "all"})
        settings.update({"audio_fallback": "inventado"})
        self.assertEqual(settings.get("audio_fallback"), "all")

    def test_clave_desconocida_no_se_guarda(self):
        settings.update({"inventado": "x"})
        self.assertNotIn("inventado", settings.get_all())

    def test_valores_no_numericos_no_rompen(self):
        settings.update({"retention_days": 7})
        settings.update({"retention_days": "no es un número"})
        self.assertEqual(settings.get("retention_days"), 7)
        settings.update({"ssim_min": 0.9})
        settings.update({"ssim_min": "malo"})
        self.assertEqual(settings.get("ssim_min"), 0.9)

    def test_banda_de_similitud_se_recorta(self):
        settings.update({"ssim_min": 4})
        self.assertEqual(settings.get("ssim_min"), 1.0)
        settings.update({"ssim_min": -2})
        self.assertEqual(settings.get("ssim_min"), 0.0)

    def test_valores_por_defecto_del_afinado(self):
        self.assertAlmostEqual(settings.DEFAULTS["tune_target"], 0.98)
        self.assertAlmostEqual(settings.DEFAULTS["tune_margin"], 0.005)
        settings.update({"tune_target": "0,97", "tune_margin": 0.002})
        self.assertAlmostEqual(settings.get("tune_target"), 0.97)
        self.assertAlmostEqual(settings.get("tune_margin"), 0.002)
        settings.update({"tune_target": 0.2, "tune_margin": 2})
        self.assertAlmostEqual(settings.get("tune_target"), 0.5)
        self.assertAlmostEqual(settings.get("tune_margin"), 0.05)

    def test_urls_de_prueba_solo_http(self):
        settings.update({"bench_urls": "https://a/v.mp4\nftp://b/v.mp4\n  \nhttps://c/v.mp4"})
        self.assertEqual(settings.get("bench_urls"), "https://a/v.mp4\nhttps://c/v.mp4")
        settings.update({"bench_urls": "ninguna válida"})       # no borra las buenas
        self.assertEqual(settings.get("bench_urls"), "https://a/v.mp4\nhttps://c/v.mp4")

    def test_idiomas_de_audio(self):
        settings.update({"audio_langs": " spa, ENG ; jpn "})
        self.assertEqual(settings.audio_langs(), ["spa", "eng", "jpn"])
        settings.update({"audio_langs": ""})
        self.assertEqual(settings.audio_langs(), [])

    def test_avisos_de_maquina_se_pueden_desactivar(self):
        self.assertTrue(settings.get("notify_workers"))
        settings.update({"notify_workers": False})
        self.assertFalse(settings.get("notify_workers"))
        settings.update({"notify_workers": "true"})     # se acepta como booleano
        self.assertTrue(settings.get("notify_workers"))

    def test_json_corrupto_no_rompe(self):
        conn = db.connect()
        db.set_meta(conn, settings.KEY, "no es json")
        conn.commit()
        conn.close()
        # idioma por defecto: automático (lo resuelve el navegador)
        self.assertEqual(settings.get("lang"), "")
        # y los valores por defecto son los seguros: el original se guarda en
        # _Originales (se puede deshacer) y la calidad se mide sola
        self.assertIs(settings.get("keep_originals"), True)
        self.assertIs(settings.get("ssim_auto"), True)


class TestEscaneo(Base):
    def test_no_escanea_la_carpeta_de_originales(self):
        import tempfile
        base = tempfile.mkdtemp(prefix="scan-")
        os.makedirs(os.path.join(base, "_Originales", "x"), exist_ok=True)
        open(os.path.join(base, "a.mkv"), "wb").close()
        open(os.path.join(base, "_Originales", "x", "b.mkv"), "wb").close()
        with mock.patch.object(scanner, "ROOT", base):
            rutas = list(scanner._walk())
        self.assertTrue(any(p.endswith("a.mkv") for p in rutas))
        self.assertFalse(any("_Originales" in p for p in rutas))

    def _arbol(self, carpetas):
        import shutil
        import tempfile
        base = tempfile.mkdtemp(prefix="scan-")
        self.addCleanup(shutil.rmtree, base, True)
        for c in carpetas:
            os.makedirs(os.path.join(base, c), exist_ok=True)
            open(os.path.join(base, c, "v.mkv"), "wb").close()
        with mock.patch.object(scanner, "ROOT", base):
            return {os.path.relpath(os.path.dirname(p), base) for p in scanner._walk()}

    def test_no_escanea_instantaneas_ni_papeleras_de_los_nas(self):
        # un #snapshot de Synology es la biblioteca repetida por cada copia
        vistas = self._arbol([
            "Peliculas", "Peliculas/#snapshot/GMT+01-2026.12.01",
            "#snapshot/GMT+01-2026.12.01/Peliculas", "@Recently-Snapshot/x",
            ".zfs/snapshot/auto", ".snapshots/1/snapshot", "~snapshot/hourly.0",
            "#recycle", "@eaDir", "$RECYCLE.BIN"])
        self.assertEqual(vistas, {"Peliculas"})

    def test_no_escanea_la_carpeta_de_salida_de_handbrake(self):
        vistas = self._arbol(["Peliculas", "HandBrake/Convertidos/Peliculas",
                              "Otra/convertidos"])
        self.assertEqual(vistas, {"Peliculas"})

    def test_carpetas_propias_por_nombre_o_por_ruta(self):
        settings.update({"scan_skip": "extras, Series/Viejas/ ;"})
        vistas = self._arbol(["Peliculas", "Peliculas/A/Extras", "Series/Viejas/T1",
                              "Series/Nuevas", "Otra/Series/Viejas"])
        # el nombre sin importar mayúsculas ni nivel; la ruta, solo desde la raíz
        self.assertEqual(vistas, {"Peliculas", "Series/Nuevas", "Otra/Series/Viejas"})
        self.assertEqual(settings.scan_skip(), ["extras", "Series/Viejas"])


class TestAvisosPorTipo(Base):
    def test_el_aviso_de_maquina_respeta_su_casilla(self):
        sent = []
        with mock.patch.object(jobs, "notify", lambda t: sent.append(t)):
            settings.update({"notify_workers": True})
            jobs.notify_event("workers", "caída")
            settings.update({"notify_workers": False})
            jobs.notify_event("workers", "vuelta")
        self.assertEqual(sent, ["caída"])

    def test_los_demas_avisos_no_dependen_de_esa_casilla(self):
        sent = []
        with mock.patch.object(jobs, "notify", lambda t: sent.append(t)):
            settings.update({"notify_workers": False, "notify_error": True})
            jobs.notify_event("error", "error de conversión")
        self.assertEqual(sent, ["error de conversión"])


class TestAuth(Base):
    def setUp(self):
        super().setUp()
        settings.update({"auth_user": "", "auth_pass": "", "auth_secret": ""})

    def test_password_hash(self):
        settings.update(auth.set_password("Samuel", "secreto123"))
        self.assertTrue(auth.check("samuel", "secreto123"))     # sin distinguir mayúsculas
        self.assertFalse(auth.check("Samuel", "otra"))
        self.assertFalse(auth.check("otro", "secreto123"))

    def test_cookie(self):
        settings.update(auth.set_password("Samuel", "secreto123"))
        c = auth.issued()
        self.assertTrue(auth.valid(c))
        self.assertFalse(auth.valid(c[:-1] + ("0" if c[-1] != "0" else "1")))
        self.assertFalse(auth.valid("basura"))

    def test_enabled_solo_con_usuario_y_clave(self):
        settings.update({"auth_enabled": True})
        self.assertFalse(auth.enabled())                        # sin contraseña no pide nada
        settings.update(auth.set_password("Samuel", "secreto123"))
        self.assertTrue(auth.enabled())


class TestEstimaciones(Base):
    def test_sin_datos_no_se_inventa(self):
        est = jobs.estimates(self.conn, "av1", PRESET, "local")
        self.assertIsNone(est["speed"])
        self.assertIsNone(est["ratio"])
        self.assertFalse(est["measured"])
        self.assertIsNone(jobs.ratio_for("h265", "av1", None))

    def test_una_sola_muestra_ya_estima(self):
        self.conn.execute(
            "INSERT INTO stats (job_id,preset_full,preset_name,src,target,in_size,out_size,"
            "duration,seconds,finished,worker) VALUES (1,?,?,?,?,?,?,?,?,?,?)",
            (PRESET, "AV1 Prueba", "h264", "av1", 1000, 500, 3600, 900, time.time(), "local"))
        self.conn.commit()
        est = jobs.estimates(self.conn, "av1", PRESET, "local")
        self.assertAlmostEqual(est["speed"], 4.0, places=3)
        self.assertAlmostEqual(est["ratio"], 0.5, places=3)
        self.assertEqual(est["samples"], 1)

    def test_velocidad_por_maquina(self):
        for i, (w, seg) in enumerate([("local", 900), ("pcsamuel", 180)], start=1):
            self.conn.execute(
                "INSERT INTO stats (job_id,preset_full,preset_name,src,target,in_size,out_size,"
                "duration,seconds,finished,worker) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (i, PRESET, "AV1 Prueba", "h264", "av1", 1000, 500, 3600, seg, time.time(), w))
        self.conn.commit()
        rapido = jobs.estimates(self.conn, "av1", PRESET, "pcsamuel")
        lento = jobs.estimates(self.conn, "av1", PRESET, "local")
        self.assertGreater(rapido["speed"], lento["speed"])
        self.assertTrue(rapido["worker"])

    def test_la_gpu_no_se_mezcla_con_la_cpu_de_la_misma_maquina(self):
        """nvenc_av1 y svt_av1 en el mismo PC van a velocidades incomparables."""
        ahora = time.time()
        muestras = [("Importados/prueba grafica", 60), (PRESET, 3600)]
        for i, (preset, seg) in enumerate(muestras, start=1):
            self.conn.execute(
                "INSERT INTO stats (job_id,preset_full,preset_name,src,target,in_size,out_size,"
                "duration,seconds,finished,worker,width,height,fps)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (i, preset, preset.split("/")[-1], "h264", "av1", 1000, 700, 3600, seg,
                 ahora, "pcsamuel", 1920, 1080, 24.0))
        self.conn.commit()
        gpu = jobs.estimates(self.conn, "av1", "Importados/prueba grafica", "pcsamuel")
        cpu = jobs.estimates(self.conn, "av1", PRESET, "pcsamuel")
        self.assertAlmostEqual(gpu["speed"], 60.0, places=3)      # 3600 s en 60 s
        self.assertAlmostEqual(cpu["speed"], 1.0, places=3)
        # un perfil nuevo sin muestras sigue tirando de su máquina
        nuevo = jobs.estimates(self.conn, "av1", "Otro/perfil", "pcsamuel")
        self.assertIsNotNone(nuevo["speed"])

    def test_un_4k_tarda_mas_que_un_1080p(self):
        """La velocidad se mide por píxeles: 4K = 4 veces los píxeles de 1080p."""
        ahora = time.time()
        for i, (w, h, dur) in enumerate([(1920, 1080, 3600), (3840, 2160, 3600)], start=1):
            nombre = f"{w}p.mkv"
            self.conn.execute(
                "INSERT INTO files (path,name,dir,size,duration,vcodec,width,height,fps,mtime,ctime)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (f"{LIB}/Peliculas/{nombre}", nombre, f"{LIB}/Peliculas", 10_000, dur, "h264",
                 w, h, 24.0, ahora, ahora))
            self.conn.execute(
                "INSERT INTO jobs (path,rel,name,size,duration,preset_full,status,created,worker)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (f"{LIB}/Peliculas/{nombre}", f"Peliculas/{nombre}", nombre, 10_000, dur,
                 PRESET, "queued", ahora, "local"))
        # una muestra a 1080p: 4× tiempo real (píxeles/s = 1920*1080*24*4)
        self.conn.execute(
            "INSERT INTO stats (job_id,preset_full,preset_name,src,target,in_size,out_size,"
            "duration,seconds,finished,worker,width,height,fps)"
            " VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (PRESET, "AV1 Prueba", "h264", "av1", 1000, 500, 3600, 900, time.time(), "local",
             1920, 1080, 24.0))
        self.conn.commit()
        jobs_ = {j["name"]: j for j in jobs.list_jobs()}
        hd, uhd = jobs_["1920p.mkv"], jobs_["3840p.mkv"]
        self.assertIsNotNone(hd["est_seconds"])
        self.assertAlmostEqual(uhd["est_seconds"] / hd["est_seconds"], 4.0, delta=0.05)
        self.assertAlmostEqual(hd["est_seconds"], 900, delta=1)

    def test_ratio_por_codec_de_origen(self):
        self.assertEqual(jobs.ratio_for("h264", "av1", 0.5), 0.5)
        self.assertEqual(jobs.ratio_for("h265", "av1", 0.5), 0.70)
        self.assertEqual(jobs.ratio_for("av1", "hevc", 0.5), 1.05)
        self.assertLess(jobs.estimated_saving("av1", "hevc", 0.5), 0)      # AV1→H.265 engorda


class TestCola(Base):
    def _file(self, name, size=1000, dur=3600, codec="h264"):
        path = f"{LIB}/Peliculas/{name}"
        self.conn.execute(
            "INSERT INTO files (path,name,dir,size,duration,vcodec,mtime,ctime)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (path, name, f"{LIB}/Peliculas", size, dur, codec, time.time(), time.time()))
        self.conn.commit()
        return path

    def test_encolar_y_no_duplicar(self):
        p = self._file("a.mkv")
        ids, skipped = jobs.enqueue([p], PRESET, worker="pcsamuel")
        self.assertEqual(len(ids), 1)
        self.assertEqual(skipped, [])
        again, _ = jobs.enqueue([p], PRESET, worker="pcsamuel")
        self.assertEqual(again, [])            # ya está en cola

    def test_fuera_de_la_biblioteca_se_ignora(self):
        ids, _ = jobs.enqueue(["/tmp/peli.mkv"], PRESET, worker="pcsamuel")
        self.assertEqual(ids, [])

    def test_perfil_desconocido(self):
        with self.assertRaises(ValueError):
            jobs.enqueue([f"{LIB}/Peliculas/x.mkv"], "No Existe", worker="pcsamuel")


class TestBenchmark(Base):
    def test_un_ffmpeg_colgado_no_deja_la_prueba_en_marcha(self):
        """Con Popen el timeout hay que mirarlo a mano: si no, un ffmpeg que se
        queda esperando del servidor deja `_BENCH_PREP` sin terminar para
        siempre y no se puede lanzar otra prueba hasta reiniciar."""
        class Colgado:
            returncode = None
            killed = False

            def poll(self):
                return None

            def kill(self):
                self.killed = True
                self.returncode = -9

            def wait(self, timeout=None):
                return self.returncode

        falso = Colgado()
        destino = os.path.join(os.environ["OUTPUT_ROOT"], "clip-colgado.mp4")
        with mock.patch.object(jobs.subprocess, "Popen", lambda *a, **k: falso):
            with self.assertRaises(TimeoutError):
                jobs._fetch_cut("http://x/a.mp4", destino, limit=0.2)
        self.assertTrue(falso.killed, "hay que matar el ffmpeg colgado")
        self.assertFalse(os.path.exists(destino))

    def test_prueba_por_resolucion_sin_entrar_en_la_cola(self):
        clip = os.path.join(os.environ["OUTPUT_ROOT"], "clip-de-prueba.mp4")
        with open(clip, "wb") as fh:
            fh.write(b"0" * 1024)
        orig = (jobs.ensure_bench_clip, jobs._probe_duration, jobs.bench_urls)
        jobs.ensure_bench_clip = lambda url, urls=None, progress=None: clip
        jobs._probe_duration = lambda _p: 52.2
        jobs.bench_urls = lambda codec="h264": ["http://x/a-720p.mp4", "http://x/b-1080p.mp4", "auto"]
        try:
            ids = jobs.start_benchmark("pcsamuel", PRESET, wait=True)
        finally:
            jobs.ensure_bench_clip, jobs._probe_duration, jobs.bench_urls = orig
        self.assertEqual(len(ids), 3)          # una prueba por resolución
        filas = self.conn.execute("SELECT kind, name, status FROM jobs WHERE kind='bench'").fetchall()
        self.assertEqual(len(filas), 3)
        nombres = " ".join(f["name"] for f in filas)
        for etiqueta in ("720p", "1080p", "4K"):
            self.assertIn(etiqueta, nombres)
        # no aparece en la cola de la web
        self.assertFalse(set(ids) & {j["id"] for j in jobs.list_jobs()})
        # una nueva tanda sustituye a la anterior
        jobs.ensure_bench_clip = lambda url, urls=None, progress=None: clip
        jobs._probe_duration = lambda _p: 52.2
        jobs.bench_urls = lambda codec="h264": ["http://x/a-720p.mp4"]
        try:
            ids2 = jobs.start_benchmark("local", PRESET, wait=True)
        finally:
            jobs.ensure_bench_clip, jobs._probe_duration, jobs.bench_urls = orig
        self.assertEqual(len(ids2), 1)
        # cada máquina tiene su tanda: la de local sustituye solo la de local
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM jobs WHERE kind='bench' AND worker='local'").fetchone()[0], 1)
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM jobs WHERE kind='bench' AND worker='pcsamuel'").fetchone()[0], 3)


class TestRetencion(Base):
    def test_solo_borra_los_sustituidos(self):
        now = time.time()
        rows = [("viejo sustituido", 1, now - 40 * 86400),
                ("viejo sin sustituir", None, None),
                ("error viejo", None, None)]
        for i, (name, rep, rep_at) in enumerate(rows, start=1):
            self.conn.execute(
                "INSERT INTO jobs (id,path,rel,name,size,preset_full,status,created,finished,"
                "replaced,replaced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (i, f"/x/{i}", name, name, 1000, PRESET, "done" if rep else "error",
                 now - 60 * 86400, now - 50 * 86400, rep, rep_at))
        self.conn.commit()
        settings.update({"retention_days": 30})
        borrados = jobs.prune_finished()
        self.assertEqual(borrados, 1)
        quedan = {r["name"] for r in self.conn.execute("SELECT name FROM jobs")}
        self.assertEqual(quedan, {"viejo sin sustituir", "error viejo"})


if __name__ == "__main__":
    unittest.main()
