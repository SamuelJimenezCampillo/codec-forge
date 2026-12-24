"""Tiempo compartido en torrents: cruce de rutas, mínimo de días y clientes."""
import json
import os
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from fastapi.testclient import TestClient

from app import main, settings, torrents
from tests.base import Base

R = torrents.ROOT


def _serve(handler_fn):
    """Levanta un HTTP de mentira en un puerto libre y devuelve (url, cierre)."""
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            handler_fn(self, "GET")

        def do_POST(self):
            handler_fn(self, "POST")

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def stop():
        srv.shutdown()
        srv.server_close()

    return f"http://127.0.0.1:{srv.server_address[1]}", stop


class TestCruce(unittest.TestCase):
    def test_ruta_del_cliente_a_la_biblioteca(self):
        self.assertEqual(torrents._to_library("/biblioteca/Pelis/x.mkv", "/biblioteca"), torrents.ROOT + "/Pelis/x.mkv")
        self.assertIsNone(torrents._to_library("/biblioteca", "/biblioteca"))
        self.assertIsNone(torrents._to_library(torrents.ROOT + "/../etc/passwd", ""))
        self.assertIsNone(torrents._to_library("/otra/Pelis/x.mkv", "/biblioteca"))
        # sin ruta en el cliente, las rutas se toman tal cual
        self.assertEqual(torrents._to_library(torrents.ROOT + "/Pelis/x.mkv", ""), torrents.ROOT + "/Pelis/x.mkv")

    def test_anota_fichero_y_carpeta_y_gana_el_que_menos_lleva(self):
        data = {"entries": [
            {"path": R + "/Pelis/A", "seconds": 100, "name": "A", "hash": "1", "dir": True},
            {"path": R + "/Pelis/A/x.mkv", "seconds": 50, "name": "A2", "hash": "2"},
            {"path": R + "/Pelis/B/y.mkv", "seconds": 999, "name": "B", "hash": "3"},
        ]}
        r = torrents.annotate([R + "/Pelis/A/x.mkv", R + "/Pelis/A/sub/z.srt",
                               R + "/Pelis/B/y.mkv", R + "/Pelis/C/w.mkv"], data)
        self.assertEqual(r[R + "/Pelis/A/x.mkv"]["seconds"], 50)
        self.assertEqual(r[R + "/Pelis/A/sub/z.srt"]["seconds"], 100)
        self.assertEqual(r[R + "/Pelis/B/y.mkv"]["seconds"], 999)
        self.assertNotIn(R + "/Pelis/C/w.mkv", r)

    def test_url_ipv6_con_credenciales(self):
        limpia, u, c = settings._partir_url("http://usuario:clave@[::1]:9092")
        self.assertEqual(limpia, "http://[::1]:9092")
        self.assertEqual(u, "usuario")
        self.assertEqual(c, "clave")

    def test_below_min(self):
        items = {"/a": {"seconds": 3 * 86400, "name": "A", "hash": ""},
                 "/b": {"seconds": 8 * 86400, "name": "B", "hash": ""}}
        bajo = torrents.below_min(items, 7)
        self.assertEqual([x["path"] for x in bajo], ["/a"])
        self.assertEqual(torrents.below_min(items, 0), [])

    def test_borrar_cache_al_cambiar_ajustes(self):
        settings.update({"qb_url": "", "tr_url": ""})
        self.assertFalse(torrents.snapshot(force=True)["configured"])


class TestClientes(unittest.TestCase):
    def setUp(self):
        settings.update({"qb_url": "", "qb_user": "", "qb_pass": "", "qb_path": "",
                         "tr_url": "", "tr_user": "", "tr_pass": "", "tr_path": "",
                         "min_seed_days": 7})

    def tearDown(self):
        settings.update({"qb_url": "", "qb_user": "", "qb_pass": "", "qb_path": "",
                         "tr_url": "", "tr_user": "", "tr_pass": "", "tr_path": ""})

    def test_qbittorrent(self):
        vistos = {"login": None, "info": 0}
        # la carpeta existe en la biblioteca: su torrent vale para lo que cuelga
        os.makedirs(torrents.ROOT + "/Pelis/Peli", exist_ok=True)

        def h(req, metodo):
            if req.path == "/api/v2/auth/login":
                n = int(req.headers.get("Content-Length") or 0)
                vistos["login"] = urllib.parse.parse_qs(req.rfile.read(n).decode())
                body = b"Ok."
                req.send_response(200)
                req.send_header("Set-Cookie", "SID=abc; HttpOnly; path=/")
            else:
                vistos["info"] += 1
                body = json.dumps([
                    {"name": "Peli", "hash": "h1", "content_path": "/biblioteca/Pelis/Peli",
                     "progress": 1, "seeding_time": 3600},
                    {"name": "Medio", "hash": "h2", "content_path": "/biblioteca/Pelis/Medio.mkv",
                     "progress": 0.5, "seeding_time": 999999},
                    {"name": "Suelto", "hash": "h3", "save_path": "/biblioteca/Otros",
                     "content_path": "/biblioteca/Otros/s.mkv", "progress": 1, "seeding_time": 0},
                ]).encode()
                req.send_response(200)
            req.send_header("Content-Type", "application/json")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        url, stop = _serve(h)
        try:
            settings.update({"qb_url": url, "qb_user": "yo", "qb_pass": "clave",
                             "qb_path": "/biblioteca"})
            d = torrents.snapshot(force=True)
            self.assertTrue(d["ok"], d["error"])
            self.assertEqual(vistos["login"], {"username": ["yo"], "password": ["clave"]})
            self.assertEqual(vistos["info"], 1)
            self.assertEqual(d["torrents"], 2)
            rutas = {e["path"]: e["seconds"] for e in d["entries"]}
            self.assertEqual(rutas, {R + "/Pelis/Peli": 3600, R + "/Otros/s.mkv": 0})
            hijos = torrents.annotate([R + "/Pelis/Peli/c1.mkv"], d)
            self.assertEqual(hijos[R + "/Pelis/Peli/c1.mkv"]["seconds"], 3600)
        finally:
            stop()

    def test_transmission_pide_session_id(self):
        def h(req, metodo):
            if req.headers.get("X-Transmission-Session-Id") != "sid-7":
                req.send_response(409)
                req.send_header("X-Transmission-Session-Id", "sid-7")
                req.end_headers()
                return
            n = int(req.headers.get("Content-Length") or 0)
            cuerpo = json.loads(req.rfile.read(n))
            self.assertEqual(cuerpo["method"], "torrent-get")
            body = json.dumps({"result": "success", "arguments": {"torrents": [
                {"name": "Serie", "hashString": "t1", "downloadDir": "/biblioteca/Series",
                 "percentDone": 1, "secondsSeeding": 7200,
                 "files": [{"name": "T1/c1.mkv"}, {"name": "T1/c2.mkv"}]},
                {"name": "A medias", "hashString": "t2", "downloadDir": "/biblioteca/Series",
                 "percentDone": 0.2, "secondsSeeding": 1, "files": [{"name": "x.mkv"}]},
            ]}}).encode()
            req.send_response(200)
            req.send_header("Content-Type", "application/json")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        url, stop = _serve(h)
        try:
            settings.update({"tr_url": url, "tr_path": "/biblioteca"})
            d = torrents.snapshot(force=True)
            self.assertTrue(d["ok"], d["error"])
            rutas = {e["path"]: e["seconds"] for e in d["entries"]}
            self.assertEqual(rutas, {R + "/Series/T1/c1.mkv": 7200,
                                     R + "/Series/T1/c2.mkv": 7200})
        finally:
            stop()

    def test_error_del_cliente_no_rompe(self):
        settings.update({"qb_url": "http://127.0.0.1:9"})
        d = torrents.snapshot(force=True)
        self.assertFalse(d["ok"])
        self.assertTrue(d["error"])
        self.assertEqual(d["entries"], [])

    def test_los_dos_a_la_vez_toma_el_que_menos_lleva(self):
        def h_qb(req, metodo):
            body = json.dumps([
                {"name": "Peli", "hash": "q1", "content_path": "/biblioteca/Pelis/Peli.mkv",
                 "progress": 1, "seeding_time": 8 * 86400},
            ]).encode()
            req.send_response(200)
            req.send_header("Content-Type", "application/json")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        def h_tr(req, metodo):
            n = int(req.headers.get("Content-Length") or 0)
            if n:
                req.rfile.read(n)
            if req.headers.get("X-Transmission-Session-Id") != "sid":
                req.send_response(409)
                req.send_header("X-Transmission-Session-Id", "sid")
                req.end_headers()
                return
            body = json.dumps({"result": "success", "arguments": {"torrents": [
                {"name": "Peli", "hashString": "t1", "downloadDir": "/biblioteca/Pelis",
                 "percentDone": 1, "secondsSeeding": 2 * 86400,
                 "files": [{"name": "Peli.mkv"}]},
            ]}}).encode()
            req.send_response(200)
            req.send_header("Content-Type", "application/json")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        url_qb, stop_qb = _serve(h_qb)
        url_tr, stop_tr = _serve(h_tr)
        try:
            os.makedirs(torrents.ROOT + "/Pelis", exist_ok=True)
            settings.update({"qb_url": url_qb, "qb_path": "/biblioteca",
                             "tr_url": url_tr, "tr_path": "/biblioteca"})
            d = torrents.snapshot(force=True)
            self.assertTrue(d["ok"], d["error"])
            self.assertEqual(len(d["clients"]), 2)
            self.assertTrue(all(c["ok"] for c in d["clients"]))
            self.assertEqual(d["torrents"], 2)
            # el mismo fichero en los dos: gana el tiempo menor (2 días)
            r = torrents.annotate([R + "/Pelis/Peli.mkv"], d)
            self.assertEqual(r[R + "/Pelis/Peli.mkv"]["seconds"], 2 * 86400)
        finally:
            stop_qb()
            stop_tr()

    def test_no_sigue_redirecciones(self):
        hits = {"destino": 0}

        def h_destino(req, metodo):
            hits["destino"] += 1
            req.send_response(200)
            req.end_headers()

        url2, stop2 = _serve(h_destino)
        destino = url2 + "/api/v2/torrents/info"

        def h(req, metodo):
            req.send_response(302)
            req.send_header("Location", destino)
            req.end_headers()

        url1, stop1 = _serve(h)
        try:
            settings.update({"qb_url": url1, "qb_path": "/biblioteca"})
            d = torrents.snapshot(force=True)
            self.assertFalse(d["ok"])
            self.assertEqual(hits["destino"], 0)
        finally:
            stop1()
            stop2()

    def test_uno_caido_y_el_otro_vale(self):
        def h_qb(req, metodo):
            body = json.dumps([
                {"name": "Peli", "hash": "q1", "content_path": "/biblioteca/Pelis/Peli.mkv",
                 "progress": 1, "seeding_time": 30 * 86400},
            ]).encode()
            req.send_response(200)
            req.send_header("Content-Type", "application/json")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        url_qb, stop_qb = _serve(h_qb)
        try:
            settings.update({"qb_url": url_qb, "qb_path": "/biblioteca",
                             "tr_url": "http://127.0.0.1:9", "tr_path": "/biblioteca"})
            d = torrents.snapshot(force=True)
            self.assertTrue(d["ok"])
            self.assertIn("Transmission", d["error"])
            estados = {c["id"]: c for c in d["clients"]}
            self.assertTrue(estados["qbittorrent"]["ok"])
            self.assertFalse(estados["transmission"]["ok"])
            # los datos del que sí responde siguen valiendo
            self.assertEqual(len(d["entries"]), 1)
        finally:
            stop_qb()


class TestApiTorrents(Base):
    def setUp(self):
        super().setUp()
        self.client = TestClient(main.app)
        settings.update({"qb_url": "", "qb_user": "", "qb_pass": "", "qb_path": "",
                         "tr_url": "", "tr_user": "", "tr_pass": "", "tr_path": "",
                         "min_seed_days": 7})

    def test_la_contrasena_no_sale_al_navegador(self):
        r = self.client.put("/api/settings", json={"values": {
            "qb_url": "http://192.168.2.34:9092", "qb_path": "/biblioteca",
            "tr_url": "http://192.168.2.34:9091", "tr_path": "/biblioteca",
            "min_seed_days": 7, "qb_pass": "SECRETA", "tr_pass": "OTRA"}})
        self.assertEqual(r.status_code, 200)
        d = self.client.get("/api/settings").json()
        self.assertEqual(d["settings"]["qb_pass"], "")
        self.assertTrue(d["settings"]["qb_pass_set"])
        self.assertEqual(d["settings"]["tr_pass"], "")
        self.assertTrue(d["settings"]["tr_pass_set"])
        self.assertEqual(d["defaults"]["qb_pass"], "")
        self.assertEqual(d["defaults"]["tr_pass"], "")
        self.assertEqual(d["settings"]["min_seed_days"], 7)
        # guardar sin escribir la contraseña no la borra
        self.client.put("/api/settings", json={"values": {"min_seed_days": 10}})
        self.assertEqual(settings.get("qb_pass"), "SECRETA")
        self.assertEqual(settings.get("tr_pass"), "OTRA")
        self.assertEqual(settings.get("min_seed_days"), 10)

    def test_cambiar_url_borra_la_contrasena(self):
        settings.update({"qb_url": "http://a:9092", "qb_pass": "secreta"})
        settings.update({"qb_url": "http://b:9092"})
        self.assertEqual(settings.get("qb_pass"), "")
        # si se escribe a la vez que se cambia la URL, se guarda
        settings.update({"qb_url": "http://c:9092", "qb_pass": "nueva"})
        self.assertEqual(settings.get("qb_pass"), "nueva")
        # una URL con usuario/contraseña no se acepta
        settings.update({"qb_url": "http://yo:clave@host:9092"})
        self.assertEqual(settings.get("qb_url"), "http://c:9092")
        settings.update({"qb_url": "", "qb_pass": ""})

    def test_migracion_de_ajustes_de_un_cliente(self):
        from app import db
        conn = db.connect()
        try:
            db.set_meta(conn, settings.KEY, json.dumps({
                "torrent_client": "transmission", "torrent_url": "http://nas:9091",
                "torrent_user": "yo", "torrent_pass": "clave", "torrent_path": "/biblioteca"}))
            conn.commit()
        finally:
            conn.close()
        try:
            data = settings.get_all()
            self.assertEqual(data["tr_url"], "http://nas:9091")
            self.assertEqual(data["tr_user"], "yo")
            self.assertEqual(data["tr_pass"], "clave")
            self.assertEqual(data["tr_path"], "/biblioteca")
            self.assertEqual(data["qb_url"], "")
        finally:
            self.addCleanup(settings.update, {"tr_url": "", "tr_user": "", "tr_pass": "",
                                               "tr_path": ""})

    def test_url_malformada_no_rompe(self):
        # se guarda a mano (como pudo quedar en la 1.6.2): se descarta al leer
        from app import db
        conn = db.connect()
        try:
            db.set_meta(conn, settings.KEY, json.dumps({
                "qb_url": "http://[bad", "qb_pass": "x"}))
            conn.commit()
        finally:
            conn.close()
        try:
            data = settings.get_all()
            self.assertEqual(data["qb_url"], "")
            r = self.client.get("/api/settings")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["settings"]["qb_url"], "")
            # al guardar tampoco revienta: avisa y conserva el valor anterior
            settings.update({"qb_url": "http://ok:9092"})
            settings.update({"qb_url": "http://[bad"})
            self.assertEqual(settings.get("qb_url"), "http://ok:9092")
        finally:
            settings.update({"qb_url": "", "qb_pass": ""})

    def test_url_con_credenciales_se_pasa_a_los_campos(self):
        from app import db
        conn = db.connect()
        try:
            db.set_meta(conn, settings.KEY, json.dumps({
                "qb_url": "http://yo:clave@nas:9092", "qb_path": "/biblioteca"}))
            conn.commit()
        finally:
            conn.close()
        try:
            data = settings.get_all()
            self.assertEqual(data["qb_url"], "http://nas:9092")
            self.assertEqual(data["qb_user"], "yo")
            self.assertEqual(data["qb_pass"], "clave")
            self.assertEqual(data["qb_path"], "/biblioteca")
        finally:
            settings.update({"qb_url": "", "qb_user": "", "qb_pass": "", "qb_path": ""})

    def test_limite_de_rutas_en_check(self):
        r = self.client.post("/api/seed/check", json={"paths": ["x"] * 2001})
        self.assertEqual(r.status_code, 422)

    def test_status_sin_cliente(self):
        r = self.client.get("/api/seed/status").json()
        self.assertFalse(r["configured"])
        self.assertFalse(r["ok"])

    def test_check_avisa_de_los_que_no_llegan(self):
        datos = {"configured": True, "ok": True, "error": None, "min_days": 7,
                 "entries": [{"path": "/lib/Peli.mkv", "seconds": 2 * 86400,
                              "name": "Peli", "hash": "h"}]}
        with mock.patch.object(torrents, "snapshot", return_value=datos):
            r = self.client.post("/api/seed/check", json={"paths": ["/lib/Peli.mkv", "/lib/Otra.mkv"]})
        p = r.json()
        self.assertEqual(p["total"], 1)
        self.assertEqual(p["below"][0]["path"], "/lib/Peli.mkv")
        # el que no está en ningún torrent no se avisa
        self.assertEqual(p["below"][0]["seconds"], 2 * 86400)

    def test_check_sin_pendientes(self):
        datos = {"configured": True, "ok": True, "error": None, "min_days": 7,
                 "entries": [{"path": "/lib/Peli.mkv", "seconds": 30 * 86400,
                              "name": "Peli", "hash": "h"}]}
        with mock.patch.object(torrents, "snapshot", return_value=datos):
            p = self.client.post("/api/seed/check", json={"paths": ["/lib/Peli.mkv"]}).json()
        self.assertEqual(p["total"], 0)


if __name__ == "__main__":
    unittest.main()
