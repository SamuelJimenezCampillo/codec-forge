"""Resumen de lo conseguido (`/api/summary`)."""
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


if __name__ == "__main__":
    unittest.main()
