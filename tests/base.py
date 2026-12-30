"""Base común de las pruebas: base de datos limpia y ayudantes."""
import os
import time
import unittest
from unittest import mock

from app import db, jobs, settings

LIB = os.environ["LIBRARY_ROOT"]
OUT = os.environ["OUTPUT_ROOT"]
PRESET = "AV1 Prueba"


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()

    def setUp(self):
        settings.update({"auth_enabled": False, "auth_user": "", "auth_pass": "",
                         "auth_secret": "", "retention_days": 0,
                         "originals_keep_days": 0,
                         "keep_originals": False, "lang": "es",
                         # coste eléctrico: sin configurar, cada prueba decide
                         "price_kwh": 0, "worker_watts": "", "worker_slots": "",
                         "notify_group_minutes": 10,
                         # Plex y máquinas que se pausan: sin configurar
                         "plex_url": "", "plex_token": "", "pause_nodes": "",
                         "emby_url": "", "emby_key": "",
                         "jellyfin_url": "", "jellyfin_key": "", "media_refresh": True,
                         "jellyfin_path": "", "plex_path": "",
                         "sub_langs": "", "sub_mode": "", "scan_skip": "",
                         "telegram_token": "", "telegram_chat": "", "public_url": "",
                         # listas de vídeos de prueba: las de fábrica ("" = default)
                         "bench_urls": "", "bench_urls_h265": "",
                         # pruebas mientras se convierte: apagado salvo que el test lo active
                         "tests_while_encoding": False, "pause_encode_on_test": False,
                         "auto_replace": False, "auto_replace_ssim": 0.98,
                         "ssim_auto": True, "ssim_min": 0.95,
                         # los avisos no se tocan entre pruebas: cada una parte
                         # del valor por defecto
                         "notify_done": True, "notify_error": True,
                         "notify_replace": True, "notify_workers": True,
                         "notify_pause": True, "notify_queue": True})
        # la biblioteca de prueba es temporal: dentro de un contenedor no está en
        # ningún volumen y la sustitución con copia se negaría
        p = mock.patch.object(jobs, "_lost_with_container", return_value=False)
        self.lost_mock = p.start()
        self.addCleanup(p.stop)
        jobs._notify_reset()             # ni ráfagas ni resúmenes de otra prueba
        self.conn = db.connect()
        db.set_meta(self.conn, jobs.RUN_KEY, "")
        self.conn.execute("DELETE FROM jobs")
        self.conn.execute("DELETE FROM stats")
        self.conn.execute("DELETE FROM files")
        self.conn.commit()

    def tearDown(self):
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- ayudantes
    def add_job(self, name="Peli.mkv", status="queued", worker="local", **extra):
        """Inserta un trabajo y devuelve su id."""
        fields = {
            "path": os.path.join(LIB, "Peliculas", name),
            "rel": "Peliculas/" + name,
            "name": name, "size": 2048, "duration": 3600.0,
            "preset": PRESET, "preset_full": "My Presets/" + PRESET,
            "status": status, "created": time.time(), "worker": worker,
        }
        fields.update(extra)
        cols = ", ".join(fields)
        marks = ", ".join("?" * len(fields))
        cur = self.conn.execute(f"INSERT INTO jobs ({cols}) VALUES ({marks})",
                                list(fields.values()))
        self.conn.commit()
        return cur.lastrowid

    def job(self, job_id):
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    @staticmethod
    def write(path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    @staticmethod
    def digest(path):
        with open(path, "rb") as fh:
            return fh.read()


__all__ = ["Base", "LIB", "OUT", "PRESET", "jobs"]
