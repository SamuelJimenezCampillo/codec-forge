"""Aviso de novedades al actualizar: parser del CHANGELOG y lo ya visto."""
import os
import tempfile
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app import db, main, version, whatsnew
from tests.base import Base

CHANGELOG = """# Cambios

## Sin publicar
- **No debe salir**: todavía no está publicado.

## 1.9.0 — 2026-12-30

> - **Resumen**: lo importante en una línea.
> - **Otra**: segunda línea del resumen.

- **Novedad nueva**: algo importante que
  sigue en la línea de abajo.
  - detalle secundario

## Agente 1.5.2 — 2026-12-29
- esto es del agente, no de la app

## 1.8.2 — 2026-12-29
- **Arreglo**: uno.

## 1.8.1 — 2026-12-28
- **Otro**: dos.

## 1.8.0 — 2026-12-27
- **Primero**: tres.
"""


class TestNovedades(Base):
    def setUp(self):
        super().setUp()
        fd, self.ruta = tempfile.mkstemp(suffix=".md")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(CHANGELOG)
        self.addCleanup(os.unlink, self.ruta)
        p = mock.patch.object(whatsnew, "CHANGELOG", self.ruta)
        p.start()
        self.addCleanup(p.stop)
        conn = db.connect()
        conn.execute("DELETE FROM meta WHERE k = ?", (whatsnew.META_KEY,))
        conn.commit()
        conn.close()
        self.client = TestClient(main.app)

    def con_fecha(self, version_actual="1.9.0"):
        p = mock.patch.object(version, "__version__", version_actual)
        p.start()
        self.addCleanup(p.stop)

    def test_parsea_solo_versiones_de_la_app_con_contenido(self):
        rels = whatsnew.releases()
        self.assertEqual([r["version"] for r in rels], ["1.9.0", "1.8.2", "1.8.1", "1.8.0"])
        self.assertEqual(rels[0]["date"], "2026-12-30")
        self.assertEqual(rels[0]["summary"], "- **Resumen**: lo importante en una línea.\n- **Otra**: segunda línea del resumen.")
        self.assertNotIn("Resumen", rels[0]["body"])
        self.assertIn("sigue en la línea de abajo", rels[0]["body"])
        self.assertIn("- detalle secundario", rels[0]["body"])
        self.assertNotIn("No debe salir", "".join(r["body"] for r in rels))
        self.assertNotIn("esto es del agente", "".join(r["body"] for r in rels))

    def test_primera_vez_ensena_solo_la_version_actual(self):
        self.con_fecha("1.9.0")
        self.assertEqual([r["version"] for r in whatsnew.unseen()], ["1.9.0"])
        r = self.client.get("/api/whats-new")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x["version"] for x in r.json()["releases"]], ["1.9.0"])
        self.assertEqual(r.json()["seen"], [])

    def test_marcar_vista_no_la_vuelve_a_ensenar(self):
        self.con_fecha("1.9.0")
        r = self.client.post("/api/whats-new/seen", json={"versions": ["1.9.0"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["seen"], ["1.9.0"])
        self.assertEqual(whatsnew.unseen(), [])
        self.assertEqual(self.client.get("/api/whats-new").json()["releases"], [])

    def test_varias_versiones_de_golpe_una_pagina_por_version(self):
        self.con_fecha("1.9.0")
        whatsnew.mark_seen(["1.8.0"])
        vistas = [r["version"] for r in whatsnew.unseen()]
        self.assertEqual(vistas, ["1.9.0", "1.8.2", "1.8.1"])
        r = self.client.get("/api/whats-new")
        self.assertEqual([x["version"] for x in r.json()["releases"]], vistas)
        # el navegador las apunta todas al cerrar el cartel
        self.client.post("/api/whats-new/seen", json={"versions": vistas})
        self.assertEqual(whatsnew.unseen(), [])
        self.assertEqual(whatsnew.seen_versions(), ["1.8.0", "1.8.1", "1.8.2", "1.9.0"])

    def test_no_ensena_versiones_del_futuro(self):
        self.con_fecha("1.8.1")
        whatsnew.mark_seen(["1.8.0"])
        self.assertEqual([r["version"] for r in whatsnew.unseen()], ["1.8.1"])

    def test_no_resucita_versiones_anteriores_a_la_ultima_vista(self):
        self.con_fecha("1.9.0")
        whatsnew.mark_seen(["1.8.1"])
        self.assertEqual([r["version"] for r in whatsnew.unseen()], ["1.9.0", "1.8.2"])

    def test_todas_sirve_para_el_boton_de_version(self):
        self.con_fecha("1.9.0")
        whatsnew.mark_seen(["1.8.0", "1.8.1", "1.8.2", "1.9.0"])
        r = self.client.get("/api/whats-new?all=1")
        self.assertEqual([x["version"] for x in r.json()["releases"]],
                         ["1.9.0", "1.8.2", "1.8.1", "1.8.0"])
        # consultar no marca nada como visto
        self.assertEqual(whatsnew.unseen(), [])

    def test_la_version_introductoria_sale_tambien_con_la_siguiente(self):
        with mock.patch.object(whatsnew, "REPEAT_WITH_NEXT", {"1.8.2": "1.9.0"}):
            self.con_fecha("1.9.0")
            # quien ya cerró el cartel de la 1.8.2 la vuelve a ver junto a la 1.9.0
            whatsnew.mark_seen(["1.8.2"])
            self.assertEqual([r["version"] for r in whatsnew.unseen()], ["1.9.0", "1.8.2"])
            # y quien no la abrió antes también recibe las dos
            conn = db.connect()
            conn.execute("DELETE FROM meta WHERE k = ?", (whatsnew.META_KEY,))
            conn.commit()
            conn.close()
            self.assertEqual([r["version"] for r in whatsnew.unseen()], ["1.9.0", "1.8.2"])
            # una vez vistas las dos, la siguiente versión ya no las repite
            whatsnew.mark_seen(["1.8.2", "1.9.0"])
            self.assertEqual(whatsnew.unseen(), [])
            with mock.patch.object(version, "__version__", "1.9.1"), \
                 mock.patch.object(whatsnew, "REPEAT_WITH_NEXT", {"1.8.2": "1.9.0"}):
                self.assertEqual(whatsnew.unseen(), [])

    def test_ignora_versiones_mal_formadas(self):
        self.con_fecha("1.9.0")
        whatsnew.mark_seen(["1.9.0", "../../etc", "v1.8.0", None, 7])
        self.assertEqual(whatsnew.seen_versions(), ["1.9.0"])
        self.assertEqual(whatsnew.unseen(), [])

    def test_marcar_ignora_versiones_que_no_son_novedades_conocidas(self):
        self.con_fecha("1.9.0")
        r = self.client.post("/api/whats-new/seen",
                             json={"versions": ["99.0.0", "9" * 5000 + ".0.0", "1.8.99"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["seen"], [])
        self.assertEqual(self.client.get("/api/whats-new").json()["seen"], [])

    def test_meta_vacia_o_corrupta_se_trata_como_primera_vez(self):
        self.con_fecha("1.9.0")
        conn = db.connect()
        try:
            for valor in ("[]", "null", "{roto", '"texto"'):
                db.set_meta(conn, whatsnew.META_KEY, valor)
                conn.commit()
                versiones = [r["version"] for r in whatsnew.unseen()]
                self.assertEqual(versiones, ["1.9.0"], valor)
        finally:
            conn.close()
        r = self.client.post("/api/whats-new/seen", json={})
        self.assertEqual(r.status_code, 200)
        conn = db.connect()
        try:
            self.assertIn(db.get_meta(conn, whatsnew.META_KEY), ("[]", '"texto"', "{roto", "null"))
        finally:
            conn.close()

    def test_changelog_con_utf8_invalido_no_rompe(self):
        with open(self.ruta, "wb") as fh:
            fh.write(b"# Cambios\n\n## 1.9.0 \xff\xfe\n- **Algo**: x\n")
        self.assertEqual(whatsnew.releases(), [])
        r = self.client.get("/api/whats-new")
        self.assertEqual(r.status_code, 200)

    def test_sin_changelog_no_rompe(self):
        with mock.patch.object(whatsnew, "CHANGELOG", "/no/existe/CHANGELOG.md"):
            self.assertEqual(whatsnew.releases(), [])
            self.assertEqual(whatsnew.unseen(), [])
            r = self.client.get("/api/whats-new")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["releases"], [])
