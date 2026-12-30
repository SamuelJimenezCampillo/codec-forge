"""Filtros de la API, alcances de pendientes y control de acceso."""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import auth, db, jobs, main, settings
from tests.base import LIB, OUT, PRESET, Base

URL = "http://testserver"


class TestRutas(unittest.TestCase):
    def test_normaliza(self):
        self.assertEqual(main._rel_path(" /Peliculas/x.mkv/ "), "Peliculas/x.mkv")
        self.assertEqual(main._rel_path(""), "")
        self.assertEqual(main._rel_path("Peliculas//x.mkv"), "Peliculas/x.mkv")

    def test_rechaza_salir_de_la_biblioteca(self):
        for mala in ("../etc/passwd", "Peliculas/../../etc", ".."):
            with self.assertRaises(HTTPException) as ctx:
                main._rel_path(mala)
            self.assertEqual(ctx.exception.status_code, 400)


class TestAlcances(Base):
    def setUp(self):
        super().setUp()
        ahora = time.time()
        for i, codec in enumerate(("av1", "h265", "h264", "av1", "h265")):
            self.conn.execute(
                "INSERT INTO files (path, name, dir, size, duration, vcodec, mtime, ctime)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"{LIB}/Peliculas/f{i}.mkv", f"f{i}.mkv", "Peliculas", 100, 60.0,
                 codec, ahora, ahora))
        self.conn.commit()

    def codes(self, clause):
        rows = self.conn.execute(
            f"SELECT vcodec FROM files WHERE {clause}").fetchall()
        return sorted(r["vcodec"] for r in rows)

    def test_alcance_otros(self):
        self.assertEqual(self.codes(main._scope_clause("other", "av1")), ["h265", "h265"])
        self.assertEqual(self.codes(main._scope_clause("other", "h265")), ["av1", "av1"])

    def test_alcance_todo_no_repite_el_destino(self):
        self.assertEqual(self.codes(main._scope_clause("all", "av1")),
                         ["h264", "h265", "h265"])
        self.assertEqual(self.codes(main._scope_clause("all", "h265")),
                         ["av1", "av1", "h264"])

    def test_alcance_pendiente_por_defecto(self):
        self.assertEqual(self.codes(main._scope_clause("pending", "av1")), ["h264"])


class TestSeleccionarTodo(Base):
    """«Seleccionar todo» no puede quedarse en los 300 que carga la lista."""

    def setUp(self):
        super().setUp()
        ahora = time.time()
        base = f"{LIB}/Series"
        filas = [(f"{base}/e{i:04d}.mkv", f"e{i:04d}.mkv", base, 10 + i,
                  "h264" if i % 5 else "av1") for i in range(1225)]
        filas.append((f"{base}/T1/x.mkv", "x.mkv", f"{base}/T1", 7, "h264"))
        self.conn.executemany(
            "INSERT INTO files (path, name, dir, size, duration, vcodec, mtime, ctime)"
            " VALUES (?,?,?,?,60.0,?,?,?)",
            [f + (ahora, ahora) for f in filas])
        self.conn.commit()
        self.client = TestClient(main.app)

    def test_devuelve_todos_aunque_la_lista_pagine(self):
        lista = self.client.get("/api/browse", params={"path": "Series"}).json()
        self.assertEqual(len(lista["files"]), 300)
        self.assertEqual(lista["total"], 1225)
        todos = self.client.get("/api/browse/paths", params={"path": "Series"}).json()["files"]
        self.assertEqual(len(todos), 1225)
        self.assertEqual({f["path"] for f in todos} >= {f["path"] for f in lista["files"]}, True)
        self.assertEqual(sum(f["size"] for f in todos), sum(10 + i for i in range(1225)))

    def test_respeta_los_filtros_de_la_vista(self):
        def n(**p):
            return len(self.client.get("/api/browse/paths",
                                       params={"path": "Series", **p}).json()["files"])
        self.assertEqual(n(codecs="av1"), 245)
        self.assertEqual(n(q="e000"), 10)
        self.assertEqual(n(recursive="1"), 1226)
        self.assertEqual(n(codecs="h264", recursive="1"), 981)

    def test_no_sale_de_la_biblioteca(self):
        r = self.client.get("/api/browse/paths", params={"path": "../etc"})
        self.assertEqual(r.status_code, 400)

class TestAcceso(Base):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def activar(self):
        settings.update({"auth_enabled": True})
        settings.update(auth.set_password("Samuel", "secreto123"))

    def test_sin_contrasena_no_pide_nada(self):
        settings.update({"auth_enabled": True})           # sin usuario ni clave
        self.assertEqual(self.client.get("/api/jobs").status_code, 200)

    def test_api_protegida_y_login(self):
        self.activar()
        self.assertEqual(self.client.get("/api/jobs").status_code, 401)
        self.assertEqual(self.client.get("/api/settings").status_code, 401)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.client.get("/static/app.js").status_code, 200)
        # el worker no tiene navegador: queda fuera del control de acceso
        self.assertNotEqual(self.client.post("/api/worker/claim",
                                             json={"worker": "local"}).status_code, 401)

        self.assertEqual(self.client.post("/api/login", json={
            "user": "Samuel", "password": "mala"}).status_code, 401)
        ok = self.client.post("/api/login", json={
            "user": "samuel", "password": "secreto123"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get("/api/jobs").status_code, 200)

    def test_raiz_manda_al_login(self):
        self.activar()
        r = self.client.get("/", follow_redirects=False)
        self.assertEqual(r.status_code, 303)
        self.assertEqual(r.headers["location"], "/login")


class TestVersion(Base):
    def test_la_version_esta_declarada_y_se_sirve(self):
        from app import version
        self.assertRegex(version.__version__, r"^\d+\.\d+\.\d+$")
        r = TestClient(main.app).get("/api/version")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["version"], version.__version__)

    def test_el_html_lleva_la_version_y_el_sello(self):
        r = TestClient(main.app).get("/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("__VERSION__", r.text)
        self.assertNotIn("__V__", r.text)


class TestTokenDeAgente(Base):
    """Con WORKER_TOKEN, la API de los agentes pide la cabecera."""

    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def test_sin_token_configurado_pasa(self):
        os.environ.pop("WORKER_TOKEN", None)
        self.assertEqual(self.client.get("/api/worker/tasks?worker=local").status_code, 200)

    def test_con_token_configurado_exige_la_cabecera(self):
        os.environ["WORKER_TOKEN"] = "secreto-123"
        try:
            self.assertEqual(self.client.get("/api/worker/tasks?worker=local").status_code, 401)
            self.assertEqual(self.client.post("/api/worker/heartbeat",
                                              json={"worker": "x", "version": "2"}).status_code, 401)
            r = self.client.get("/api/worker/tasks?worker=local",
                                headers={"X-Worker-Token": "secreto-123"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.client.get("/api/worker/tasks?worker=local",
                                             headers={"X-Worker-Token": "otro"}).status_code, 401)
        finally:
            os.environ.pop("WORKER_TOKEN", None)

    def test_el_token_tambien_se_lee_de_un_fichero(self):
        import tempfile
        ruta = os.path.join(tempfile.mkdtemp(prefix="tok-"), "worker_token")
        with open(ruta, "w") as fh:
            fh.write("desde-fichero\n")
        os.environ.pop("WORKER_TOKEN", None)
        with mock.patch.object(auth, "TOKEN_FILE", ruta):
            self.assertEqual(self.client.get("/api/worker/tasks?worker=local").status_code, 401)
            self.assertEqual(self.client.get("/api/worker/tasks?worker=local",
                                             headers={"X-Worker-Token": "desde-fichero"}).status_code, 200)

    def test_el_token_no_afecta_al_resto(self):
        os.environ["WORKER_TOKEN"] = "secreto-123"
        try:
            self.assertEqual(self.client.get("/api/jobs").status_code, 200)
            # /api/workers es la lista de máquinas para la web: no lleva token
            self.assertEqual(self.client.get("/api/workers").status_code, 200)
        finally:
            os.environ.pop("WORKER_TOKEN", None)


class TestLimiteDeIntentos(Base):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        main.LOGIN_FALLOS.clear()
        self.activar()

    def activar(self):
        settings.update({"auth_enabled": True})
        settings.update(auth.set_password("Samuel", "secreto123"))

    def test_bloquea_tras_cinco_fallos(self):
        for _ in range(5):
            r = self.client.post("/api/login", json={"user": "samuel", "password": "mala"})
            self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/login", json={"user": "samuel", "password": "mala"})
        self.assertEqual(r.status_code, 429)
        # ni con la buena, mientras dure el castigo
        r = self.client.post("/api/login", json={"user": "samuel", "password": "secreto123"})
        self.assertEqual(r.status_code, 429)

    def test_un_acierto_limpia_el_contador(self):
        for _ in range(4):
            self.client.post("/api/login", json={"user": "samuel", "password": "mala"})
        r = self.client.post("/api/login", json={"user": "samuel", "password": "secreto123"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(main.LOGIN_FALLOS, {})


class TestColaApi(Base):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def test_mover_inexistente(self):
        r = self.client.post("/api/jobs/9999/move", json={"dir": "up"})
        self.assertEqual(r.status_code, 400)

    def test_cambiar_maquina_inexistente(self):
        r = self.client.post("/api/jobs/9999/worker", json={"worker": "local"})
        self.assertEqual(r.status_code, 400)

    def test_encolado_por_lotes_ya_no_existe(self):
        self.assertNotEqual(self.client.post("/api/jobs/bulk", json={}).status_code, 200)

    def test_listar_y_rendimiento(self):
        self.add_job("a.mkv")
        r = self.client.get("/api/jobs")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["jobs"]), 1)
        self.assertEqual(self.client.get("/api/performance").status_code, 200)

    def test_quitar_dice_que_fichero_borra_y_lo_borra(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="done", out_path=out, out_size=7)
        r = self.client.post("/api/jobs/bulk-delete", json={"ids": [jid], "dry": True})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["dry_run"])
        self.assertEqual([f["id"] for f in d["files"]], [jid])
        self.assertTrue(os.path.exists(out))          # el dry-run no toca nada
        r = self.client.delete(f"/api/jobs/{jid}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["removed"], [os.path.realpath(out)])
        self.assertFalse(os.path.exists(out))

    def test_quitar_de_la_cola_sin_borrar_la_conversion(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="done", out_path=out, out_size=7)
        self.addCleanup(os.remove, out)
        r = self.client.delete(f"/api/jobs/{jid}?keep_output=true")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["removed"], [])
        self.assertTrue(os.path.exists(out))
        self.assertIsNone(self.job(jid))

    def test_lote_quitar_de_la_cola_sin_borrar(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="done", out_path=out, out_size=7)
        self.addCleanup(os.remove, out)
        r = self.client.post("/api/jobs/bulk-delete", json={"ids": [jid], "keep_output": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["deleted"], [jid])
        self.assertEqual(r.json()["files"], [])
        self.assertTrue(os.path.exists(out))

    def test_encolar_con_puntos_no_se_sale_de_la_biblioteca(self):
        r = self.client.post("/api/jobs", json={"paths": [f"{LIB}/../../etc/passwd"], "preset": PRESET})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["created"], 0)
        r = self.client.post("/api/jobs/preview", json={"paths": [f"{LIB}/../../etc/passwd"], "preset": PRESET})
        self.assertEqual(r.json()["items"], [])

    def test_quitar_un_trabajo_en_marcha_da_conflicto(self):
        jid = self.add_job("a.mkv", status="running")
        r = self.client.delete(f"/api/jobs/{jid}")
        self.assertEqual(r.status_code, 409)
        self.assertIsNotNone(self.job(jid))


class TestAhorroParcial(Base):
    """Un codec sin ratio medido no puede esconder el ahorro del resto."""

    def setUp(self):
        super().setUp()
        ahora = time.time()
        for i, codec in enumerate(("h264", "h264", "mpeg4")):
            self.conn.execute(
                "INSERT INTO files (path, name, dir, size, duration, vcodec,"
                " width, height, fps, mtime, ctime) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (f"{LIB}/Peliculas/f{i}.mkv", f"f{i}.mkv", "Peliculas", 1000, 60.0,
                 codec, 1920, 1080, 24.0, ahora, ahora))
        self.conn.execute(
            "INSERT INTO stats (job_id, preset_full, preset_name, src, target, in_size,"
            " out_size, duration, seconds, finished, worker, width, height, fps, label)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (1, "My Presets/" + PRESET, PRESET, "h264", "av1", 1000, 550,
             60.0, 30.0, ahora, "local", 1920, 1080, 24.0, "1080p"))
        self.conn.commit()

    @staticmethod
    def pendientes():
        return main.pending(path="", codecs="", q="", scope="pending",
                            include_done=False, target="av1", preset="", worker="")

    def test_se_suma_lo_medido_y_se_cuentan_los_que_faltan(self):
        d = self.pendientes()
        self.assertEqual(d["total"]["count"], 3)
        self.assertEqual(d["total"]["unknown"], 1)
        self.assertIsNotNone(d["total"]["saving"])
        self.assertTrue(d["total"]["partial"])
        carpeta = [f for f in d["by_folder"] if f["name"] == "Peliculas"][0]
        self.assertEqual(carpeta["count"], 3)
        self.assertEqual(carpeta["known"], 2)
        self.assertIsNotNone(carpeta["saving"])
        self.assertTrue(carpeta["partial"])

    def test_sin_ningun_ratio_sigue_diciendo_sin_datos(self):
        self.conn.execute("UPDATE files SET vcodec = 'mpeg4'")
        self.conn.commit()
        d = self.pendientes()
        self.assertIsNone(d["total"]["saving"])
        self.assertFalse(d["total"]["partial"])
        carpeta = [f for f in d["by_folder"] if f["name"] == "Peliculas"][0]
        self.assertIsNone(carpeta["saving"])
        self.assertFalse(carpeta["partial"])



class TestPruebasApi(Base):
    """Endpoints de la prueba de conversión."""

    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)

    def test_crear_sin_ficheros_o_perfil_desconocido(self):
        r = self.client.post("/api/tests", json={"paths": [], "preset": PRESET})
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/tests", json={"paths": ["/x.mkv"], "preset": "no existe"})
        self.assertEqual(r.status_code, 400)

    def test_listar_solo_pruebas(self):
        self.add_job("normal.mkv")                       # trabajo de cola normal
        out = self.write(os.path.join(OUT, "pruebas", "p - prueba.mkv"), b"T" * 7)
        jid = self.add_job("p.mkv", status="done", kind="test", out_path=out,
                           out_size=7, preset_full=PRESET, verify_ok=1)
        r = self.client.get("/api/tests")
        self.assertEqual(r.status_code, 200)
        tests = r.json()["tests"]
        self.assertEqual([t["id"] for t in tests], [jid])
        self.assertTrue(tests[0]["video"])
        # y no aparece en la cola
        cola = self.client.get("/api/jobs").json()["jobs"]
        self.assertEqual([j["name"] for j in cola], ["normal.mkv"])

    def test_video_de_la_prueba_y_range(self):
        datos = b"0123456789" * 1000
        out = self.write(os.path.join(OUT, "pruebas", "p - prueba.mkv"), datos)
        jid = self.add_job("p.mkv", status="done", kind="test", out_path=out,
                           out_size=len(datos), preset_full=PRESET, verify_ok=1)
        r = self.client.get(f"/api/tests/{jid}/video")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, datos)
        self.assertEqual(r.headers["content-type"], "video/x-matroska")
        r2 = self.client.get(f"/api/tests/{jid}/video", headers={"Range": "bytes=10-19"})
        self.assertEqual(r2.status_code, 206)
        self.assertEqual(r2.content, datos[10:20])

    def test_video_de_un_trabajo_normal_no_existe(self):
        jid = self.add_job("normal.mkv", status="done")
        self.assertEqual(self.client.get(f"/api/tests/{jid}/video").status_code, 404)

    def test_borrar_prueba(self):
        out = self.write(os.path.join(OUT, "pruebas", "p - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("p.mkv", status="done", kind="test", out_path=out,
                           out_size=7, test_src=clip, preset_full=PRESET, verify_ok=1)
        r = self.client.delete(f"/api/tests/{jid}")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(clip))
        self.assertIsNone(self.job(jid))

    def test_convertir_completamente_por_api(self):
        src = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 100)
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="done", kind="test", out_path=out,
                           out_size=7, test_src=clip, verify_ok=1,
                           preset_full=PRESET, worker="otro")
        r = self.client.post(f"/api/tests/{jid}/full")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertTrue(d["test_deleted"])
        nuevo = self.job(d["job_id"])
        self.assertEqual(nuevo["path"], src)
        self.assertIsNone(self.job(jid))
        self.assertFalse(os.path.exists(out))

    def test_la_interfaz_trae_la_pestana_y_el_boton(self):
        html = self.client.get("/").text
        self.assertIn('id="tab-tests"', html)
        self.assertIn('id="testconv"', html)
        self.assertIn('id="view-tests"', html)

    def test_ajustes_de_prueba_mientras_convierte(self):
        r = self.client.put("/api/settings", json={"values": {
            "tests_while_encoding": True, "pause_encode_on_test": True}})
        self.assertEqual(r.status_code, 200)
        st = self.client.get("/api/settings").json()["settings"]
        self.assertTrue(st["tests_while_encoding"])
        self.assertTrue(st["pause_encode_on_test"])
        defaults = self.client.get("/api/settings").json()["defaults"]
        self.assertFalse(defaults["tests_while_encoding"])
        self.assertFalse(defaults["pause_encode_on_test"])

    def test_guardar_ajustes_trae_originals_problem(self):
        # la web repinta Ajustes con lo que devuelve el PUT: si faltara el
        # campo, el aviso de _Originales se quedaría como estaba hasta recargar
        with mock.patch.object(jobs, "originals_problem", return_value="falta _Originales"):
            r = self.client.put("/api/settings", json={"values": {"keep_originals": True}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["settings"]["originals_problem"], "falta _Originales")

    def test_ajustes_no_filtran_ningun_secreto_en_defaults(self):
        """Cualquier default con pinta de secreto (clave, token, contraseña o
        secreto) que venga del entorno debe salir vacío al navegador."""
        from app import settings as st_mod
        secretos = [k for k in st_mod.DEFAULTS
                    if any(t in k.lower() for t in ("key", "token", "pass", "secret"))]
        self.assertIn("emby_key", secretos)
        self.assertIn("jellyfin_key", secretos)
        viejos = {k: st_mod.DEFAULTS[k] for k in secretos}
        for k in secretos:
            st_mod.DEFAULTS[k] = "SECRETO_" + k.upper()
        try:
            r = self.client.get("/api/settings").json()
            for k in secretos:
                self.assertEqual(r["defaults"][k], "", k)
                self.assertEqual(r["settings"][k], "", k)
        finally:
            st_mod.DEFAULTS.update(viejos)

    def test_ajustes_de_autosustituir(self):
        r = self.client.put("/api/settings", json={"values": {
            "ssim_auto": True, "auto_replace": True, "auto_replace_ssim": "0,975"}})
        self.assertEqual(r.status_code, 200)
        st = self.client.get("/api/settings").json()["settings"]
        self.assertTrue(st["auto_replace"])
        self.assertAlmostEqual(st["auto_replace_ssim"], 0.975)
        defaults = self.client.get("/api/settings").json()["defaults"]
        self.assertFalse(defaults["auto_replace"])
        self.assertAlmostEqual(defaults["auto_replace_ssim"], 0.98)
        # fuera de rango se ajusta y avisa
        r = self.client.put("/api/settings", json={"values": {"auto_replace_ssim": 5}})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["settings"]["auto_replace_ssim"], 1.0)
        self.assertTrue(r.json()["notes"])

    def test_no_deja_autosustituir_sin_analizar_ssim(self):
        r = self.client.put("/api/settings", json={"values": {
            "ssim_auto": True, "auto_replace": True}})
        self.assertTrue(r.json()["settings"]["auto_replace"])
        # apagar el SSIM apaga la autosustitución y lo dice
        r = self.client.put("/api/settings", json={"values": {"ssim_auto": False}})
        st = r.json()["settings"]
        self.assertFalse(st["auto_replace"])
        self.assertTrue(any(n["key"] == "auto_replace" for n in r.json()["notes"]))
        # y no se puede activar con el SSIM apagado
        r = self.client.put("/api/settings", json={"values": {
            "ssim_auto": False, "auto_replace": True}})
        self.assertFalse(r.json()["settings"]["auto_replace"])
        self.assertTrue(r.json()["notes"])


class TestFiltroConvertidos(Base):
    """Ocultar ficheros con una conversión terminada y sin sustituir."""

    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        for n in ("a.mkv", "b.mkv"):
            self.conn.execute(
                "INSERT INTO files (path, name, dir, size, duration, vcodec, mtime, ctime)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (os.path.join(LIB, "Peliculas", n), n, os.path.join(LIB, "Peliculas"),
                 100, 60.0, "h264", 1.0, 1.0))
        self.conn.commit()
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"x")
        self.add_job("a.mkv", status="done", out_path=out, out_size=1, verify_ok=1,
                     preset_full=PRESET)

    def test_biblioteca_oculta_el_convertido_sin_sustituir(self):
        r = self.client.get("/api/browse", params={"path": "Peliculas"}).json()
        self.assertEqual([f["name"] for f in r["files"]], ["a.mkv", "b.mkv"])
        self.assertEqual(r["hidden_converted"], 0)
        r = self.client.get("/api/browse", params={"path": "Peliculas",
                                                   "hide_converted": True}).json()
        self.assertEqual([f["name"] for f in r["files"]], ["b.mkv"])
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["total_count"], 1)
        self.assertEqual(r["hidden_converted"], 1)
        r = self.client.get("/api/browse", params={"path": "Peliculas", "q": "a",
                                                   "hide_converted": True}).json()
        self.assertEqual(r["files"], [])
        r = self.client.get("/api/browse/paths", params={"path": "Peliculas",
                                                         "hide_converted": True}).json()
        self.assertEqual([os.path.basename(f["path"]) for f in r["files"]], ["b.mkv"])

    def test_si_se_sustituye_vuelve_a_salir(self):
        self.conn.execute("UPDATE jobs SET replaced = 1 WHERE name = 'a.mkv'")
        self.conn.commit()
        r = self.client.get("/api/browse", params={"path": "Peliculas",
                                                   "hide_converted": True}).json()
        self.assertEqual([f["name"] for f in r["files"]], ["a.mkv", "b.mkv"])

    def test_pendientes_puede_mostrarlos(self):
        base = {"path": "Peliculas", "scope": "all", "target": "av1"}
        oculto = self.client.get("/api/pending", params=base).json()
        self.assertEqual(oculto["total"]["count"], 1)
        self.assertEqual(oculto["converted"], 1)
        visible = self.client.get("/api/pending", params={**base, "show_converted": True}).json()
        self.assertEqual(visible["total"]["count"], 2)
        self.assertEqual(visible["converted"], 1)

if __name__ == "__main__":
    unittest.main()


class TestPistasAlAbrir(Base):
    """Filas de la caché de antes de guardar las pistas: el detalle de la
    biblioteca las pide y se leen en el momento (antes salía «—» en subtítulos)."""

    def setUp(self):
        super().setUp()
        self.ruta = self.write(os.path.join(LIB, "Peliculas", "Vieja.mkv"), b"x" * 10)
        self.addCleanup(lambda: os.path.exists(self.ruta) and os.unlink(self.ruta))
        st = os.stat(self.ruta)
        self.conn.execute(
            "INSERT INTO files (path, name, dir, size, vcodec, mtime, ctime, probe_ok, acodecs)"
            " VALUES (?,?,?,?,?,?,?,1,'[\"aac\"]')",
            (self.ruta, "Vieja.mkv", os.path.dirname(self.ruta), st.st_size, "h264",
             st.st_mtime, st.st_ctime))
        self.conn.commit()
        self.c = TestClient(main.app, base_url=URL)

    def test_la_lista_avisa_de_que_faltan_las_pistas(self):
        d = self.c.get("/api/browse", params={"path": "Peliculas"}).json()
        f = next(x for x in d["files"] if x["name"] == "Vieja.mkv")
        self.assertFalse(f["tracks_ok"])
        # y el escaneo normal también la vuelve a sondear
        self.assertFalse(main.scanner._cached(self.conn, f["size"], f["mtime"], self.ruta))

    def test_leer_pistas_actualiza_la_cache(self):
        sondeo = {"probe_ok": 1, "probe_error": None, "acodecs": '["aac"]', "acount": 1,
                  "audios": '[{"lang": "spa", "codec": "aac", "channels": 2, "bitrate": null}]',
                  "subs": '[{"lang": "eng", "codec": "subrip", "forced": true}]'}
        with mock.patch.object(main.scanner, "_probe", return_value=sondeo):
            r = self.c.post("/api/files/tracks", json={"path": self.ruta})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["subs"][0]["lang"], "eng")
        fila = self.conn.execute("SELECT subs FROM files WHERE path = ?", (self.ruta,)).fetchone()
        self.assertIn("subrip", fila["subs"])

    def test_no_sale_de_la_biblioteca(self):
        r = self.c.post("/api/files/tracks", json={"path": "/etc/passwd"})
        self.assertEqual(r.status_code, 400)


class TestAudioAlVerVideo(Base):
    """«Ver vídeo» con cualquier pista: el servidor la pasa a AAC estéreo."""

    def test_orden_de_ffmpeg(self):
        cmd = jobs.audio_preview_cmd("/output/x.mkv", 2, 12.5)
        self.assertEqual(cmd[cmd.index("-ss") + 1], "12.500")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))          # salto rápido, antes de -i
        self.assertEqual(cmd[cmd.index("-map") + 1], "0:a:1")
        self.assertEqual(cmd[-3:], ["-f", "adts", "pipe:1"])

    def test_pistas_y_si_el_navegador_las_entiende(self):
        out = self.write(os.path.join(OUT, "Peliculas", "Ver.mkv"), b"x")
        self.addCleanup(os.unlink, out)
        jid = self.add_job("Ver.mkv", status="done", out_path=out)
        pistas = [{"n": 1, "lang": "spa", "codec": "eac3", "channels": 6, "br": None},
                  {"n": 2, "lang": "eng", "codec": "aac", "channels": 2, "br": None}]
        c = TestClient(main.app, base_url=URL)
        with mock.patch.object(jobs, "_audio_tracks", return_value=pistas):
            d = c.get(f"/api/jobs/{jid}/audio-tracks").json()["tracks"]
        self.assertEqual([t["browser"] for t in d], [False, True])

    def test_rechaza_pista_o_segundo_raros(self):
        out = self.write(os.path.join(OUT, "Peliculas", "Ver2.mkv"), b"x")
        self.addCleanup(os.unlink, out)
        jid = self.add_job("Ver2.mkv", status="done", out_path=out)
        c = TestClient(main.app, base_url=URL)
        self.assertEqual(c.get(f"/api/jobs/{jid}/audio?track=0").status_code, 400)
        self.assertEqual(c.get(f"/api/jobs/{jid}/audio?track=1&t=-5").status_code, 400)
        self.assertEqual(c.get("/api/jobs/999999/audio").status_code, 404)


class TestTemas(Base):
    def test_acepta_los_temas_y_rechaza_otros(self):
        c = TestClient(main.app, base_url=URL)
        for t in ("auto", "oled", "papel", "contraste"):
            d = c.put("/api/settings", json={"values": {"theme": t}}).json()
            self.assertEqual(d["settings"]["theme"], t)
        d = c.put("/api/settings", json={"values": {"theme": "rosa-chicle"}}).json()
        self.assertEqual(d["settings"]["theme"], "contraste")      # se queda el que había
        settings.update({"theme": "dark"})


class TestCopiaParaSafari(Base):
    """Safari no abre MKV: copia MP4 (vídeo tal cual, audio AAC) bajo demanda."""

    def setUp(self):
        super().setUp()
        self.out = self.write(os.path.join(OUT, "Peliculas", "Safari.mkv"), b"x" * 64)
        self.addCleanup(lambda: os.path.exists(self.out) and os.unlink(self.out))
        self.jid = self.add_job("Safari.mkv", status="done", out_path=self.out, duration=100)
        self.dir = tempfile.mkdtemp()
        p = mock.patch.object(jobs, "PREVIEW_DIR", self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)
        jobs._compat.clear()

    def test_orden_de_ffmpeg(self):
        cmd = jobs.compat_cmd("/o/x.mkv", "/p/x.mp4", "hevc")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertIn("hvc1", cmd)                       # Safari: HEVC en MP4 con hvc1
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")
        self.assertIn("0:a?", cmd)                       # todas las pistas de audio
        self.assertNotIn("hvc1", jobs.compat_cmd("/o/x.mkv", "/p/x.mp4", "av1"))

    def test_estado_y_fichero(self):
        c = TestClient(main.app, base_url=URL)
        self.assertEqual(c.get(f"/api/jobs/{self.jid}/compat").json()["state"], "none")
        self.assertEqual(c.get(f"/api/jobs/{self.jid}/compat.mp4").status_code, 404)
        _src, dst = jobs.compat_file(self.job(self.jid))
        with open(dst, "wb") as fh:
            fh.write(b"mp4")
        self.assertEqual(c.get(f"/api/jobs/{self.jid}/compat").json()["state"], "done")
        r = c.get(f"/api/jobs/{self.jid}/compat.mp4")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "video/mp4"))

    def test_copia_de_una_prueba(self):
        c = TestClient(main.app, base_url=URL)
        out = self.write(os.path.join(OUT, "pruebas", "s - prueba.mkv"), b"y" * 64)
        tid = self.add_job("s.mkv", status="done", kind="test", out_path=out,
                           preset_full=PRESET, verify_ok=1, duration=60)
        with mock.patch.object(jobs, "video_codec", return_value="av1"):
            st = c.get(f"/api/tests/{tid}/compat").json()
        self.assertEqual((st["state"], st["vcodec"]), ("none", "av1"))
        self.assertEqual(c.get(f"/api/tests/{tid}/compat.mp4").status_code, 404)
        _src, dst = jobs.compat_file(self.job(tid))
        with open(dst, "wb") as fh:
            fh.write(b"mp4")
        r = c.get(f"/api/tests/{tid}/compat.mp4")
        self.assertEqual((r.status_code, r.headers["content-type"]), (200, "video/mp4"))
        # un trabajo normal no se sirve por la ruta de las pruebas
        self.assertEqual(c.get(f"/api/tests/{self.jid}/compat").status_code, 404)

    def test_progreso_y_error_de_ffmpeg(self):
        class Proc:
            def __init__(self, *a, **k):
                self.stdout = iter(["out_time_us=50000000\n", "progress=end\n"])
                self.stderr = mock.Mock(read=lambda: "Invalid data found\n")
            def wait(self):
                return 1
        with mock.patch.object(jobs.subprocess, "Popen", Proc), \
             mock.patch.object(jobs, "video_codec", return_value="av1"), \
             mock.patch.object(jobs.threading, "Thread", lambda target, args, **k: mock.Mock(start=lambda: target(*args))):
            st = jobs.compat_start(self.job(self.jid))
        self.assertEqual(st["state"], "error")
        self.assertIn("Invalid data", st["error"])
        self.assertFalse([f for f in os.listdir(self.dir) if f.endswith(".part")])

    def test_solo_se_guardan_las_ultimas(self):
        for i in range(5):
            f = os.path.join(self.dir, f"{i}-1-1.mp4")
            with open(f, "wb") as fh:
                fh.write(b"x")
            os.utime(f, (time.time() - 100 + i,) * 2)
        jobs._compat_cleanup()
        self.assertEqual(len(os.listdir(self.dir)), 5)      # caben: no se borran unas a otras
        with open(os.path.join(self.dir, "0-1-1.mp4"), "rb") as fh:
            antes = os.fstat(fh.fileno()).st_mtime
        jobs.compat_touch(os.path.join(self.dir, "0-1-1.mp4"))        # se está viendo
        self.assertEqual(os.path.getmtime(os.path.join(self.dir, "0-1-1.mp4")), antes)
        with mock.patch.object(jobs, "PREVIEW_BYTES", 2):
            jobs._compat_cleanup()                          # siempre quedan las 3 últimas
        self.assertEqual(sorted(os.listdir(self.dir)), ["0-1-1.mp4", "3-1-1.mp4", "4-1-1.mp4"])

    def test_caducan_y_se_borran_al_quitar_el_trabajo(self):
        viejo = os.path.join(self.dir, "77-1-1.mp4")
        a_medias = os.path.join(self.dir, "78-1-1.mp4.part")
        for f in (viejo, a_medias):
            with open(f, "wb") as fh:
                fh.write(b"x")
        os.utime(viejo, (time.time() - jobs.PREVIEW_TTL - 60,) * 2)
        jobs._compat_cleanup(startup=True)
        self.assertEqual(os.listdir(self.dir), [])
        _src, dst = jobs.compat_file(self.job(self.jid))
        with open(dst, "wb") as fh:
            fh.write(b"x")
        ok, _f, err = jobs.delete(self.jid, keep_output=True)
        self.assertTrue(ok, err)
        self.assertFalse(os.path.exists(dst))

    def test_al_borrar_o_caducar_la_copia_se_olvida_su_estado(self):
        _src, dst = jobs.compat_file(self.job(self.jid))
        with open(dst, "wb") as fh:
            fh.write(b"x")
        jobs._compat[dst] = {"state": "done", "pct": 100, "error": None}
        jobs.compat_forget(self.jid)
        self.assertNotIn(dst, jobs._compat)
        viejo = os.path.join(self.dir, "5-1-1.mp4")
        with open(viejo, "wb") as fh:
            fh.write(b"x")
        os.utime(viejo, (time.time() - jobs.PREVIEW_TTL - 60,) * 2)
        jobs._compat[viejo] = {"state": "done", "pct": 100, "error": None}
        jobs._compat["/p/e.mp4"] = {"state": "error", "pct": 0, "error": "boom"}
        jobs._compat_cleanup()
        self.assertNotIn(viejo, jobs._compat)
        self.assertIn("/p/e.mp4", jobs._compat)          # el error se sigue viendo


class TestPruebasEnBloque(Base):
    """Selección múltiple en la pestaña Prueba: cancelar, borrar y convertir."""

    def bulk(self, action, ids):
        c = TestClient(main.app, base_url=URL)
        return c.post("/api/tests/bulk", json={"action": action, "ids": ids})

    def test_cancela_las_que_estan_en_marcha_y_salta_las_demas(self):
        cola = self.add_job("P1.mkv", kind="test")
        remota = self.add_job("P2.mkv", status="running", kind="test", worker="nas")
        hecha = self.add_job("P3.mkv", status="done", kind="test")
        conv = self.add_job("P4.mkv")
        d = self.bulk("cancel", [cola, remota, hecha, conv]).json()
        self.assertEqual(sorted(d["done"]), [cola, remota])
        self.assertEqual({e["id"] for e in d["errors"]}, {hecha, conv})
        self.assertEqual(self.job(cola)["status"], "canceled")
        self.assertEqual(self.job(remota)["cancel_requested"], 1)
        self.assertEqual(self.job(conv)["status"], "queued")      # la cola no se toca

    def test_cancela_antes_las_que_esperan(self):
        marcha = self.add_job("P1.mkv", status="running", kind="test", worker="nas")
        cola = self.add_job("P2.mkv", kind="test", worker="nas")
        orden = []
        with mock.patch.object(jobs, "cancel", side_effect=lambda i: orden.append(i) or True):
            self.bulk("cancel", [marcha, cola])
        self.assertEqual(orden, [cola, marcha])

    def test_cancelar_alcanza_a_la_escena_movida_de_una_ya_terminada(self):
        padre = self.add_job("P1.mkv", status="done", kind="test")
        hija = self.add_job("P1.mkv", kind="test", parent_test=padre)
        d = self.bulk("cancel", [padre]).json()
        self.assertEqual((d["done"], d["errors"]), ([padre], []))
        self.assertEqual(self.job(hija)["status"], "canceled")
        self.assertEqual(self.job(padre)["status"], "done")

    def test_borra_solo_las_elegidas_y_nunca_las_que_estan_en_marcha(self):
        vid = self.write(os.path.join(OUT, "pruebas", "b1.mkv"), b"x")
        self.addCleanup(lambda: os.path.exists(vid) and os.unlink(vid))
        una = self.add_job("P1.mkv", status="done", kind="test", out_path=vid)
        otra = self.add_job("P2.mkv", status="error", kind="test")
        marcha = self.add_job("P3.mkv", status="running", kind="test")
        afinado = self.add_job("P4.mkv", status="done", kind="test", tune_id=7)
        d = self.bulk("delete", [una, marcha, afinado]).json()
        self.assertEqual(d["done"], [una])
        self.assertEqual({e["id"] for e in d["errors"]}, {marcha, afinado})
        self.assertFalse(os.path.exists(vid))
        quedan = {r[0] for r in self.conn.execute("SELECT id FROM jobs").fetchall()}
        self.assertEqual(quedan, {otra, marcha, afinado})

    def test_convierte_del_todo_solo_las_que_terminaron_bien(self):
        rutas = [self.write(os.path.join(LIB, "Peliculas", f"B{n}.mkv"), b"x") for n in (1, 2)]
        for r in rutas:
            self.addCleanup(os.remove, r)
        a, b = (self.add_job(os.path.basename(r), status="done", kind="test", worker="nas",
                             preset_full=PRESET) for r in rutas)
        mal = self.add_job("B3.mkv", status="error", kind="test", worker="nas")
        d = self.bulk("full", [b, a, mal]).json()
        self.assertEqual(d["done"], [a, b])
        self.assertEqual([e["id"] for e in d["errors"]], [mal])
        filas = self.conn.execute("SELECT name, preset_full, worker FROM jobs"
                                  " WHERE COALESCE(kind, '') != 'test' ORDER BY priority").fetchall()
        self.assertEqual([tuple(f) for f in filas],
                         [("B1.mkv", PRESET, "nas"), ("B2.mkv", PRESET, "nas")])
        self.assertIsNone(self.job(a))
        self.assertIsNotNone(self.job(mal))

    def test_peticiones_no_validas(self):
        self.assertEqual(self.bulk("cancel", []).status_code, 400)
        self.assertEqual(self.bulk("explotar", [1]).status_code, 400)

    def test_filtra_por_resultado_sin_depender_del_limite(self):
        def add(n, status, **k):
            return self.add_job(f"F{n}.mkv", status=status, kind="test", **k)
        esperado = {
            "ok": [add(1, "done", verify_ok=1), add(2, "done", verify_ok=1)],
            "review": [add(3, "done", verify_ok=0), add(4, "done")],
            "error": [add(5, "error")],
            "canceled": [add(6, "canceled")],
            "running": [add(7, "running")],
            "queued": [add(8, "queued")],
        }
        # terminada, pero con la escena muy movida aún en cola: no está lista
        padre = add(9, "done", verify_ok=1)
        add(9, "queued", parent_test=padre)
        esperado["queued"].append(padre)
        c = TestClient(main.app, base_url=URL)
        for grupo, ids in esperado.items():
            d = c.get(f"/api/tests?filter={grupo}").json()
            self.assertEqual(sorted(t["id"] for t in d["tests"]), ids, grupo)
            self.assertEqual(sorted(t["id"] for t in d["all"] if t["group"] == grupo), ids)
            self.assertEqual(len(d["all"]), 9)            # el resumen, siempre entero
        # las verificadas son las más antiguas: con límite 1 siguen saliendo
        d = c.get("/api/tests?filter=ok&limit=1").json()
        self.assertEqual([t["id"] for t in d["tests"]], [esperado["ok"][1]])
        self.assertEqual(len(c.get("/api/tests?filter=nada").json()["tests"]), 9)

    def test_un_filtro_sin_pruebas_sale_vacio(self):
        self.add_job("F1.mkv", status="done", kind="test")
        d = TestClient(main.app, base_url=URL).get("/api/tests?filter=canceled").json()
        self.assertEqual((d["tests"], len(d["all"])), ([], 1))

    def orden(self):
        """Pruebas en cola (con sus escenas movidas), en el orden en que saldrán."""
        return [r[0] for r in self.conn.execute(
            "SELECT id FROM jobs WHERE status = 'queued' ORDER BY COALESCE(priority, id), id")]

    def test_mover_al_principio_y_al_final_sin_tocar_la_cola(self):
        a = self.add_job("A.mkv", kind="test", priority=-30, worker="nas")
        a2 = self.add_job("A.mkv", kind="test", priority=-29, worker="nas", parent_test=a)
        conv = self.add_job("Conv.mkv", priority=-25, worker="nas")
        b = self.add_job("B.mkv", kind="test", priority=-20, worker="nas")
        c = self.add_job("C.mkv", kind="test", priority=-20, worker="nas")      # empate
        hecha = self.add_job("D.mkv", status="done", kind="test")
        d = self.bulk("bottom", [a, hecha]).json()
        self.assertEqual((d["done"], [e["id"] for e in d["errors"]]), ([a], [hecha]))
        self.assertEqual(self.orden(), [b, c, conv, a, a2])
        self.assertEqual(self.job(conv)["priority"], -25)
        self.bulk("top", [c])
        self.assertEqual([i for i in self.orden() if i != conv], [c, b, a, a2])
        # la lista las enseña en ese mismo orden
        lista = TestClient(main.app, base_url=URL).get("/api/tests").json()["tests"]
        self.assertEqual([t["id"] for t in lista], [c, b, a, hecha])

    def test_cambiar_de_maquina_lleva_tambien_la_escena_movida(self):
        self.conn.execute("INSERT OR REPLACE INTO workers (name) VALUES ('nas2')")
        self.conn.commit()

        def quitar():
            conn = db.connect()
            conn.execute("DELETE FROM workers WHERE name = 'nas2'")
            conn.commit()
            conn.close()
        self.addCleanup(quitar)
        padre = self.add_job("A.mkv", kind="test", worker="nas")
        hija = self.add_job("A.mkv", kind="test", worker="nas", parent_test=padre)
        marcha = self.add_job("B.mkv", status="running", kind="test", worker="nas")
        c = TestClient(main.app, base_url=URL)
        d = c.post("/api/tests/bulk", json={"action": "worker", "ids": [padre, marcha],
                                            "worker": "nas2"}).json()
        self.assertEqual((d["done"], [e["id"] for e in d["errors"]]), ([padre], [marcha]))
        self.assertEqual({self.job(i)["worker"] for i in (padre, hija)}, {"nas2"})
        self.assertEqual(self.job(marcha)["worker"], "nas")
        d = self.bulk("worker", [padre]).json()                # sin decir cuál
        self.assertEqual(d["done"], [])

    def test_buscar_por_nombre(self):
        uno = self.add_job("Dune 100%.mkv", status="done", kind="test")
        self.add_job("Dune 1000.mkv", status="canceled", kind="test")
        self.add_job("Heat.mkv", status="done", kind="test")
        c = TestClient(main.app, base_url=URL)
        d = c.get("/api/tests", params={"q": "dune"}).json()
        self.assertEqual((len(d["tests"]), d["total"], len(d["all"])), (2, 2, 2))
        self.assertEqual(d["clearable"], 3)             # «Borrar todas» sigue contando todas
        d = c.get("/api/tests", params={"q": "100%"}).json()       # el % no es comodín
        self.assertEqual([t["id"] for t in d["tests"]], [uno])
        d = c.get("/api/tests", params={"q": "dune", "filter": "canceled"}).json()
        self.assertEqual((d["total"], len(d["all"])), (1, 2))

    def test_se_pueden_pedir_mas_de_200(self):
        for n in range(205):
            self.add_job(f"T{n}.mkv", status="done", kind="test", out_size=1, est_size=1)
        c = TestClient(main.app, base_url=URL)
        d = c.get("/api/tests").json()
        self.assertEqual((len(d["tests"]), d["total"]), (50, 205))
        self.assertEqual(len(c.get("/api/tests?limit=250").json()["tests"]), 205)

    def test_la_lista_trae_el_resumen_de_todas(self):
        ids = [self.add_job(f"T{n}.mkv", status="done", kind="test") for n in range(3)]
        self.add_job("T0.mkv", status="running", kind="test", parent_test=ids[0])
        self.add_job("Afinado.mkv", status="done", kind="test", tune_id=7)
        d = TestClient(main.app, base_url=URL).get("/api/tests?limit=1").json()
        self.assertEqual(len(d["tests"]), 1)
        self.assertEqual([t["id"] for t in d["all"]], ids[::-1])
        self.assertEqual([t["active"] for t in d["all"]], [False, False, True])


class TestRepetirPruebas(Base):
    """«Repetir»: la nueva se prepara en segundo plano y la vieja no se va
    hasta que la nueva está en cola."""

    def setUp(self):
        super().setUp()
        self.addCleanup(self.esperar)

    def esperar(self):
        fin = time.time() + 5
        while jobs._repeat["running"] and time.time() < fin:
            time.sleep(0.01)
        self.assertFalse(jobs._repeat["running"])

    def repetir(self, ids):
        return TestClient(main.app, base_url=URL).post(
            "/api/tests/bulk", json={"action": "retry", "ids": ids}).json()

    def lanza(self, paths, preset, worker, quality=None):
        nuevo = self.db_job(os.path.basename(paths[0]), preset, worker, quality)
        return [nuevo], []

    def db_job(self, name, preset, worker, quality):
        conn = db.connect()                      # desde el hilo de repetir
        try:
            cur = conn.execute("INSERT INTO jobs (path, rel, name, status, kind, preset_full,"
                               " worker, tune_q, created) VALUES (?,?,?,'queued','test',?,?,?,1)",
                               ("/x/" + name, name, name, preset, worker, quality))
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def test_repite_las_que_fueron_mal_y_salta_las_demas(self):
        mal = [self.add_job("R1.mkv", status="error", kind="test", worker="nas", tune_q=31.0),
               self.add_job("R2.mkv", status="canceled", kind="test", worker="nas"),
               self.add_job("R3.mkv", status="done", verify_ok=0, kind="test", worker="nas")]
        bien = self.add_job("R4.mkv", status="done", verify_ok=1, kind="test", worker="nas")
        cola = self.add_job("R5.mkv", kind="test", worker="nas")
        with mock.patch.object(jobs, "start_test", side_effect=self.lanza) as st:
            d = self.repetir(mal + [bien, cola])
            self.esperar()
        self.assertEqual(d["done"], mal)
        self.assertEqual({e["id"] for e in d["errors"]}, {bien, cola})
        self.assertEqual(st.call_count, 3)
        self.assertEqual([self.job(i) for i in mal], [None] * 3)
        filas = self.conn.execute("SELECT name, worker, tune_q FROM jobs WHERE status = 'queued'"
                                  " AND id != ? ORDER BY id", (cola,)).fetchall()
        self.assertEqual([tuple(f) for f in filas],
                         [("R1.mkv", "nas", 31.0), ("R2.mkv", "nas", None), ("R3.mkv", "nas", None)])

    def test_si_no_se_puede_la_vieja_se_queda_con_el_motivo(self):
        uno = self.add_job("R1.mkv", status="error", kind="test")
        dos = self.add_job("R2.mkv", status="error", kind="test")
        with mock.patch.object(jobs, "start_test", side_effect=[
                ([], [{"reason": "missing"}]), RuntimeError("boom")]):
            self.repetir([uno, dos])
            self.esperar()
        self.assertEqual(self.job(uno)["message"], "no se pudo repetir: el original ya no está")
        self.assertIn("boom", self.job(dos)["message"])
        self.assertEqual(self.job(uno)["status"], "error")
        self.assertEqual(jobs._repeating(), set())       # se puede volver a intentar

    def test_mientras_se_prepara_se_ve_no_se_borra_y_se_puede_cancelar(self):
        import threading
        uno = self.add_job("R1.mkv", status="error", kind="test", worker="nas")
        dos = self.add_job("R2.mkv", status="canceled", kind="test", worker="nas")
        dentro, seguir = threading.Event(), threading.Event()

        def lento(*a, **k):
            dentro.set()
            seguir.wait(5)
            return self.lanza(*a, **k)
        c = TestClient(main.app, base_url=URL)
        with mock.patch.object(jobs, "start_test", side_effect=lento) as st:
            self.addCleanup(seguir.set)
            self.repetir([uno, dos])
            self.assertTrue(dentro.wait(5))
            d = c.get("/api/tests?filter=queued").json()
            self.assertEqual({t["id"]: t["status"] for t in d["tests"]},
                             {uno: "preparing", dos: "preparing"})
            self.assertEqual(d["running"], 2)
            self.assertEqual(c.delete(f"/api/tests/{dos}").status_code, 409)
            d = c.post("/api/tests/clear").json()
            self.assertEqual((d["deleted"], d["running"], d["errors"]), (0, 2, []))
            c.post(f"/api/jobs/{uno}/cancel")               # ya se está cortando
            c.post("/api/tests/bulk", json={"action": "cancel", "ids": [dos]})
            seguir.set()
            self.esperar()
        self.assertEqual(st.call_count, 1)                  # la segunda ni empezó
        self.assertEqual((self.job(uno)["status"], self.job(dos)["status"]), ("error", "canceled"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)


class TestBuscarEnLaCola(Base):
    def test_busca_por_el_nombre_original_o_el_nuevo(self):
        a = self.add_job("Dune.mkv", status="done")
        b = self.add_job("x265.mkv", status="done", out_name="Dune 2")
        self.add_job("Heat.mkv", status="done")
        self.add_job("Dune error.mkv", status="error")
        self.add_job("Dune prueba.mkv", status="done", kind="test")
        c = TestClient(main.app, base_url=URL)
        d = c.get("/api/jobs", params={"q": "dune", "filter": "done", "limit": 1}).json()
        self.assertEqual((len(d["jobs"]), d["total"]), (1, 2))
        self.assertEqual((d["found"][""], d["found"]["error"], d["counts"][""]), (3, 1, 4))
        d = c.post("/api/jobs/selection", json={"filter": "done", "q": "dune"}).json()
        self.assertEqual([j["id"] for j in d["jobs"]], [a, b])


class TestBorrarTodasLasPruebas(Base):
    """«Borrar todas las pruebas»: las terminadas se van; las en marcha y las
    del afinado se quedan."""

    def test_borra_las_terminadas_y_deja_las_demas(self):
        vid = self.write(os.path.join(OUT, "pruebas", "p1.mkv"), b"x")
        self.addCleanup(lambda: os.path.exists(vid) and os.unlink(vid))
        hecha = self.add_job("P1.mkv", status="done", kind="test", out_path=vid)
        error = self.add_job("P2.mkv", status="error", kind="test")
        marcha = self.add_job("P3.mkv", status="running", kind="test")
        afinado = self.add_job("P4.mkv", status="done", kind="test", tune_id=7)
        conv = self.add_job("P5.mkv", status="done")
        c = TestClient(main.app, base_url=URL)
        d = c.post("/api/tests/clear").json()
        self.assertEqual((d["deleted"], d["running"], d["errors"]), (2, 1, []))
        quedan = {r[0] for r in self.conn.execute("SELECT id FROM jobs").fetchall()}
        self.assertEqual(quedan, {marcha, afinado, conv})
        self.assertFalse(os.path.exists(vid))
        self.assertNotIn(hecha, quedan)
        self.assertNotIn(error, quedan)

    def test_el_recuento_no_depende_del_limite_de_la_lista(self):
        for n in range(3):
            self.add_job(f"T{n}.mkv", status="done", kind="test")
        self.add_job("T9.mkv", status="running", kind="test")
        padre = self.add_job("T8.mkv", status="done", kind="test")
        self.add_job("T8-mov.mkv", status="running", kind="test", parent_test=padre)
        self.add_job("Afinado.mkv", status="done", kind="test", tune_id=7)
        self.add_job("Cola.mkv", status="done")
        c = TestClient(main.app, base_url=URL)
        d = c.get("/api/tests?limit=1").json()
        self.assertEqual(len(d["tests"]), 1)
        self.assertEqual((d["clearable"], d["running"]), (3, 2))
