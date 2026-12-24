"""Resumen de lo conseguido (`/api/summary`)."""
import os
import time
import unittest

from app import insights, jobs
from tests.base import LIB, OUT, Base


class TestResumen(Base):
    def add(self, status="done", ssim=None, worker="local", started=None, finished=None):
        self.conn.execute(
            "INSERT INTO jobs (path, rel, name, size, status, worker, ssim, started, finished)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (f"{LIB}/Peliculas/p.mkv", "Peliculas/p.mkv", "p.mkv", 1000, status, worker,
             ssim, started, finished))
        self.conn.commit()
        return self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def stat(self, job_id, in_size=1000, out_size=300, seconds=60, worker="local",
             label=None, finished=None):
        self.conn.execute(
            "INSERT INTO stats (job_id, preset_name, in_size, out_size, seconds, worker,"
            " label, finished) VALUES (?,?,?,?,?,?,?,?)",
            (job_id, "AV1 Pelis", in_size, out_size, seconds, worker, label, finished or time.time()))
        self.conn.commit()

    def test_cuenta_solo_las_conversiones_de_verdad(self):
        self.add(ssim=0.98)
        self.add(ssim=0.96)
        self.stat(1, in_size=1000, out_size=300, seconds=60)
        self.stat(2, in_size=2000, out_size=600, seconds=50)
        self.stat(3, in_size=40, out_size=20, seconds=1, label="1080p")   # medición de perfil
        self.add(status="error")
        t = insights.summary()["totals"]
        self.assertEqual(t["jobs"], 2)
        self.assertEqual(t["in_bytes"], 3000)
        self.assertEqual(t["out_bytes"], 900)
        self.assertEqual(t["saved_bytes"], 2100)
        self.assertEqual(t["reduction_pct"], 70.0)
        self.assertEqual(t["seconds"], 110)
        self.assertEqual(t["ssim_n"], 2)
        self.assertAlmostEqual(t["ssim_avg"], 0.97, places=4)

    def test_sin_conversiones_no_inventa_porcentaje(self):
        t = insights.summary()["totals"]
        self.assertEqual(t["jobs"], 0)
        self.assertIsNone(t["reduction_pct"])
        self.assertIsNone(t["ssim_avg"])
        self.assertIsNone(t["cost"])

    def test_coste_con_los_vatios_de_su_maquina(self):
        from app import settings
        settings.update({"price_kwh": 0.2, "worker_watts": "local=100\npcsamuel=300"})
        self.stat(1, seconds=3600, worker="pcsamuel")
        t = insights.summary()["totals"]
        self.assertAlmostEqual(t["cost"], 0.06, places=3)   # 1 h * 300 W * 0,2 €/kWh

    def test_eta_de_la_cola(self):
        ahora = time.time()
        self.add(status="running", started=ahora - 400)
        self.conn.execute("UPDATE jobs SET eta=600, progress=40 WHERE status='running'")
        self.add(status="queued")            # sin estimación: no se inventa
        self.conn.commit()
        d = insights.summary()
        self.assertEqual(d["queue"]["running"], 1)
        self.assertEqual(d["queue"]["queued"], 1)
        self.assertEqual(d["queue"]["sin_estimar"], 1)
        self.assertAlmostEqual(d["queue"]["eta_seconds"], 600, delta=5)
        self.assertEqual(len(d["running"]), 1)
        self.assertEqual(d["running"][0]["eta"], 600)

    def test_dos_a_la_vez_acortan_el_tiempo(self):
        from app import settings
        ahora = time.time()
        self.add(status="running", started=ahora - 400)
        self.conn.execute("UPDATE jobs SET eta=600, progress=40 WHERE status='running'")
        self.conn.commit()
        uno = insights.summary()["queue"]["eta_seconds"]
        settings.update({"worker_slots": "local=2"})
        dos = insights.summary()["queue"]["eta_seconds"]
        self.assertLess(dos, uno)
        self.assertAlmostEqual(dos, uno / 2, delta=5)

    def test_ultimo_terminado(self):
        ahora = time.time()
        self.stat(1, finished=ahora - 100)
        self.stat(2, finished=ahora)
        d = insights.summary()
        self.assertEqual(d["last"]["finished"], ahora)

    def test_la_cola_entera_aunque_el_listado_venga_cortado(self):
        from unittest import mock
        for _ in range(3):
            self.add(status="queued")
        with mock.patch.object(jobs, "list_jobs", return_value=[]):
            q = insights.cola()["queue"]
        self.assertEqual(q["queued"], 3)
        self.assertEqual(q["sin_estimar"], 3)
        self.assertIsNone(q["eta_seconds"])


class TestOriginalesPerdidos(Base):
    def add_file(self, ruta, size=2048, duration=3600.0):
        self.write(ruta, b"x" * 10)
        self.conn.execute(
            "INSERT INTO files (path, dir, name, ext, size, duration, probe_ok)"
            " VALUES (?,?,?,?,?,?,1)",
            (ruta, os.path.dirname(ruta), os.path.basename(ruta), ".mkv", size, duration))
        self.conn.commit()

    def test_avisa_solo_si_falta_el_original(self):
        self.add_job("Presente.mkv")
        self.write(f"{LIB}/Peliculas/Presente.mkv", b"x")
        self.add_job("Perdida.mkv")
        faltan = insights.faltan()
        self.assertEqual([j["name"] for j in faltan], ["Perdida.mkv"])
        self.assertEqual(faltan[0]["opciones"], [])

    def test_encuentra_la_ruta_nueva_por_nombre(self):
        self.add_job("Glass (2019).mkv")
        nueva = self.write(f"{LIB}/Peliculas/Glass (2019)/Glass (2019).mkv", b"x")
        self.conn.execute(
            "INSERT INTO files (path, dir, name, ext, size, duration, probe_ok)"
            " VALUES (?,?,?,?,?,?,1)",
            (nueva, os.path.dirname(nueva), "Glass (2019).mkv", ".mkv", 2048, 3600.0))
        self.conn.commit()
        self.assertEqual(insights.faltan()[0]["opciones"], [nueva])

    def test_encuentra_la_ruta_nueva_por_tamano(self):
        self.add_job("otro_nombre.mkv", size=777, duration=1800.0)
        nueva = self.write(f"{LIB}/Peliculas/Carpeta/nuevo_nombre.mkv", b"x")
        self.conn.execute(
            "INSERT INTO files (path, dir, name, ext, size, duration, probe_ok)"
            " VALUES (?,?,?,?,?,?,1)",
            (nueva, os.path.dirname(nueva), "nuevo_nombre.mkv", ".mkv", 777, 1801.0))
        self.conn.commit()
        self.assertEqual(insights.faltan()[0]["opciones"], [nueva])

    def test_no_avisa_de_un_done_normal(self):
        ahora = time.time()
        self.add_job("hecha.mkv", status="done", started=ahora - 10, finished=ahora,
                     ssim_requested=0)
        self.assertEqual(insights.faltan(), [])

    def test_si_avisa_de_un_done_al_que_le_falta_el_ssim(self):
        ahora = time.time()
        self.add_job("hecha.mkv", status="done", started=ahora - 10, finished=ahora,
                     ssim_requested=1)
        self.assertEqual(len(insights.faltan()), 1)

    def test_repuntar_actualiza_ruta_y_datos(self):
        jid = self.add_job("Glass (2019).mkv", status="queued")
        nueva = f"{LIB}/Peliculas/Glass (2019)/Glass (2019).mkv"
        self.add_file(nueva, size=999, duration=7745.0)
        r = insights.reanudar(jid, nueva)
        self.assertEqual(r["rel"], "Peliculas/Glass (2019)/Glass (2019).mkv")
        j = self.job(jid)
        self.assertEqual(j["path"], nueva)
        self.assertEqual(j["rel"], "Peliculas/Glass (2019)/Glass (2019).mkv")
        self.assertEqual(j["size"], 999)
        self.assertEqual(j["duration"], 7745.0)

    def test_no_deja_repuntar_fuera_de_la_biblioteca(self):
        jid = self.add_job("x.mkv")
        fuera = self.write("/tmp/fuera_codec_forge.mkv", b"x")
        with self.assertRaises(ValueError):
            insights.reanudar(jid, fuera)
        self.assertEqual(self.job(jid)["rel"], "Peliculas/x.mkv")

    def test_no_deja_repuntar_a_un_fichero_que_no_existe(self):
        jid = self.add_job("x.mkv")
        with self.assertRaises(ValueError):
            insights.reanudar(jid, f"{LIB}/Peliculas/no_existe.mkv")

    def test_repuntar_un_done_limpia_el_error_y_repite_el_ssim(self):
        jid = self.add_job("x.mkv", status="done", message="SSIM: no such file",
                           ssim_requested=0)
        nueva = f"{LIB}/Peliculas/sub/x.mkv"
        self.add_file(nueva)
        insights.reanudar(jid, nueva)
        j = self.job(jid)
        self.assertIsNone(j["message"])
        self.assertEqual(j["ssim_requested"], 1)

    def test_por_tamano_no_adivina_si_hay_varios(self):
        self.add_job("otro_nombre.mkv", size=777, duration=1800.0)
        self.add_file(f"{LIB}/Peliculas/A/a.mkv", size=777, duration=1801.0)
        self.add_file(f"{LIB}/Peliculas/B/b.mkv", size=777, duration=1800.0)
        self.assertEqual(insights.faltan()[0]["opciones"], [])

    def test_repuntar_actualiza_el_nombre_y_el_tamano(self):
        jid = self.add_job("viejo.mkv", status="queued")
        nueva = f"{LIB}/Peliculas/Carpeta/nuevo_nombre.mkv"
        self.write(nueva, b"x" * 20)          # todavía no está en `files`
        r = insights.reanudar(jid, nueva)
        j = self.job(jid)
        self.assertEqual(j["name"], "nuevo_nombre.mkv")
        self.assertEqual(j["size"], 20)
        self.assertTrue(r["ok"])

    def test_repuntar_un_error_lo_vuelve_a_poner_en_cola(self):
        jid = self.add_job("x.mkv", status="error", message="El original ya no existe")
        nueva = f"{LIB}/Peliculas/sub/x.mkv"
        self.add_file(nueva)
        r = insights.reanudar(jid, nueva)
        j = self.job(jid)
        self.assertEqual(j["status"], "queued")
        self.assertTrue(r["requeued"])

    def test_no_deja_repuntar_un_trabajo_en_marcha(self):
        jid = self.add_job("x.mkv", status="running")
        nueva = f"{LIB}/Peliculas/sub/x.mkv"
        self.add_file(nueva)
        with self.assertRaises(ValueError):
            insights.reanudar(jid, nueva)
        self.assertEqual(self.job(jid)["status"], "running")


class TestHuecosEnElEstado(Base):
    def test_el_estado_lleva_los_huecos_por_maquina(self):
        from app import settings
        settings.update({"worker_slots": "local=2\npcsamuel=3"})
        st = jobs.status()
        self.assertEqual(st["worker_slots"], "local=2\npcsamuel=3")
        self.assertEqual(jobs.worker_slots("local"), 2)


if __name__ == "__main__":
    unittest.main()
