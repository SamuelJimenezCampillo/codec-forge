"""Filtros de la API, alcances de pendientes y control de acceso."""
import os
import time
import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import auth, db, jobs, main, settings
from tests.base import LIB, PRESET, Base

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


if __name__ == "__main__":
    unittest.main()
