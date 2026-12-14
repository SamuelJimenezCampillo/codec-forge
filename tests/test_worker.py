"""Pruebas del agente (worker.py): reescritura del comando y biblioteca montada."""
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

    def test_no_cambia_nada_si_no_hay_perfiles(self):
        with mock.patch.object(worker, "fetch_presets", return_value=None):
            self.assertEqual(worker.local_cmd(list(CMD)), CMD)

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
