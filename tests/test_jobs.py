"""Cola, cierre de trabajos y sustitución del original (con ficheros de verdad,
pero en directorios temporales: nunca toca la biblioteca)."""
import errno
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from app import jobs, scanner, settings
from tests.base import LIB, OUT, PRESET, Base


class TestCola(Base):
    def test_orden_por_prioridad(self):
        a = self.add_job("a.mkv")
        b = self.add_job("b.mkv")
        c = self.add_job("c.mkv")
        conn = self.conn
        self.assertEqual(jobs._next_queued(conn)["id"], a)
        conn.execute("UPDATE jobs SET priority = -1 WHERE id = ?", (c,))
        conn.commit()
        self.assertEqual(jobs._next_queued(conn)["id"], c)
        self.assertEqual(jobs._next_queued(conn)["id"], c)   # no cambia nada

    def test_claim_respeta_prioridad(self):
        a = self.add_job("a.mkv")
        b = self.add_job("b.mkv")
        with mock.patch.object(jobs, "_build_cmd",
                               return_value=(["true"], "/tmp/salida.mkv", "")):
            self.assertEqual(jobs.claim("local")["job_id"], a)
            self.assertEqual(jobs.claim("local")["job_id"], b)
            self.assertIsNone(jobs.claim("local"))

    def test_claim_excluye_pruebas_y_respeta_ssim_min_cero(self):
        settings.update({"ssim_midcheck": True, "ssim_min": 0})
        a = self.add_job("a.mkv", kind="test")
        b = self.add_job("b.mkv")
        with mock.patch.object(jobs, "_build_cmd",
                               return_value=(["true"], "/tmp/salida.mkv", "")):
            ra = jobs.claim("local")
            rb = jobs.claim("local")
        self.assertEqual(ra["job_id"], a)
        self.assertFalse(ra["ssim_midcheck"])
        self.assertEqual(ra["kind"], "test")
        self.assertEqual(rb["job_id"], b)
        self.assertTrue(rb["ssim_midcheck"])
        self.assertEqual(rb["ssim_min"], 0.0)

    def test_mover_en_la_cola(self):
        a = self.add_job("a.mkv")
        b = self.add_job("b.mkv")
        c = self.add_job("c.mkv")
        self.assertTrue(jobs.move_job(c, "up")[0])
        self.assertEqual(jobs._next_queued(self.conn)["id"], a)
        self.assertEqual(
            [r["id"] for r in self.conn.execute(
                "SELECT id FROM jobs ORDER BY COALESCE(priority, id), id")], [a, c, b])
        ok, err = jobs.move_job(a, "up")                 # ya está el primero
        self.assertFalse(ok)
        self.assertIn("extremo", err)

    def test_mover_solo_en_cola(self):
        jid = self.add_job("a.mkv", status="running")
        ok, err = jobs.move_job(jid, "up")
        self.assertFalse(ok)
        self.assertIn("cola", err)

    def test_cambiar_de_maquina(self):
        jobs.touch_worker("pcsamuel")            # la máquina tiene que existir
        jid = self.add_job("a.mkv", worker="local")
        self.assertTrue(jobs.set_job_worker(jid, "pcsamuel")[0])
        self.assertEqual(self.job(jid)["worker"], "pcsamuel")
        ok, err = jobs.set_job_worker(jid, "inexistente")
        self.assertFalse(ok)
        self.assertIn("desconocida", err)
        self.conn.execute("UPDATE jobs SET status = 'running' WHERE id = ?", (jid,))
        self.conn.commit()
        ok, err = jobs.set_job_worker(jid, "local")
        self.assertFalse(ok)
        self.assertIn("cola", err)

    def test_cancelar_no_borra_el_original(self):
        src = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"original")
        jid = self.add_job("a.mkv")
        self.assertTrue(jobs.cancel(jid))
        self.assertEqual(self.job(jid)["status"], "canceled")
        self.assertTrue(os.path.exists(src))

    def test_encolar_dos_veces_no_duplica(self):
        src = self.write(os.path.join(LIB, "Peliculas", "b.mkv"), b"x")
        first, _ = jobs.enqueue([src], PRESET, "otra")
        second, _ = jobs.enqueue([src], PRESET, "otra")
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])


class TestCierre(Base):
    def close(self, job_id, **kw):
        job = self.job(job_id)
        args = dict(rc=0, out_path=os.path.join(OUT, "Peliculas", "x.mkv"),
                    note="", log_lines=["linea"], canceled=False,
                    jf_interrupt=False, pausado=0.0)
        args.update(kw)
        conn = jobs.db.connect()
        jobs._close_job(conn, job, args["rc"], args["out_path"], args["note"],
                        args["log_lines"], args["canceled"], args["jf_interrupt"],
                        args["pausado"])
        self.assertRaises(sqlite3.ProgrammingError, conn.execute, "SELECT 1")

    def test_terminado_y_verificado(self):
        src = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A" * 10)
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="running")
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "códec", "ok": True}]):
            self.close(jid, out_path=out)
        job = self.job(jid)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["out_size"], 7)
        self.assertEqual(job["verify_ok"], 1)
        self.assertIn("verificado", job["message"])
        self.assertTrue(os.path.exists(src))

    def test_terminado_sin_verificar(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="running")
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "códec", "ok": False, "detail": "h264"}]):
            self.close(jid, out_path=out)
        job = self.job(jid)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["verify_ok"], 0)
        self.assertIn("revisar", job["message"])

    def test_prueba_de_velocidad_no_deja_basura(self):
        out = self.write(os.path.join(OUT, "bench", "x.mkv"), b"B" * 7)
        jid = self.add_job("bench.mkv", status="running", kind="bench")
        self.close(jid, out_path=out)
        job = self.job(jid)
        self.assertEqual(job["status"], "done")
        self.assertIsNone(job["out_path"])
        self.assertFalse(os.path.exists(out))

    def test_cancelado_borra_el_parcial(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="running")
        self.close(jid, rc=-15, out_path=out, canceled=True)
        job = self.job(jid)
        self.assertEqual(job["status"], "canceled")
        self.assertFalse(os.path.exists(out))

    def test_error(self):
        jid = self.add_job("a.mkv", status="running")
        self.close(jid, rc=1, out_path=None)
        job = self.job(jid)
        self.assertEqual(job["status"], "error")
        self.assertIn("código 1", job["message"])


class TestQuitar(Base):
    """Quitar un trabajo terminado se lleva también su conversión."""

    def done_job(self, name="a.mkv", **extra):
        src = self.write(os.path.join(LIB, "Peliculas", name), b"A" * 10)
        out = self.write(os.path.join(OUT, "Peliculas", name), b"B" * 7)
        jid = self.add_job(name, status="done", out_path=out, out_size=7,
                           verify_ok=1, **extra)
        return jid, src, out

    def test_quitar_borra_la_conversion(self):
        jid, src, out = self.done_job()
        ok, removed, err = jobs.delete(jid)
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertEqual(removed, os.path.realpath(out))
        self.assertFalse(os.path.exists(out))
        self.assertTrue(os.path.exists(src))          # el original no se toca
        self.assertIsNone(self.job(jid))

    def test_quitar_limpia_la_carpeta_que_deja_vacia(self):
        out = self.write(os.path.join(OUT, "Peliculas", "2001", "x.mkv"), b"B" * 7)
        jid = self.add_job("x.mkv", status="done", out_path=out, out_size=7)
        jobs.delete(jid)
        self.assertFalse(os.path.exists(os.path.dirname(out)))
        self.assertTrue(os.path.isdir(OUT))           # la raíz de salida se queda

    def test_quitar_no_toca_ficheros_de_la_biblioteca(self):
        # una ruta de salida que apunta a la biblioteca no se borra nunca
        src = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A" * 10)
        jid = self.add_job("a.mkv", status="done", out_path=src, out_size=10)
        ok, removed, err = jobs.delete(jid)
        self.assertTrue(ok)
        self.assertIsNone(removed)
        self.assertTrue(os.path.exists(src))
        self.assertIsNone(self.job(jid))

    def test_quitar_en_cola_no_toca_nada(self):
        out = self.write(os.path.join(OUT, "Peliculas", "a.mkv"), b"B" * 7)
        jid = self.add_job("a.mkv", status="queued", out_path=out)
        ok, removed, err = jobs.delete(jid)
        self.assertFalse(ok)
        self.assertIsNone(removed)
        self.assertIn("cola", err)
        self.assertTrue(os.path.exists(out))
        self.assertIsNotNone(self.job(jid))

    def test_sustituido_o_sin_conversion_no_falla(self):
        jid = self.add_job("a.mkv", status="done")
        self.assertEqual(jobs.delete(jid), (True, None, None))
        jid = self.add_job("b.mkv", status="done", out_path=os.path.join(OUT, "Peliculas", "b.mkv"))
        self.assertEqual(jobs.delete(jid), (True, None, None))

    def test_dry_run_lista_y_no_borra(self):
        jid, src, out = self.done_job()
        files, skipped = jobs.remove_preview([jid])
        self.assertEqual(files, [{"id": jid, "name": "a.mkv",
                                  "file": os.path.realpath(out),
                                  "rel": "Peliculas/a.mkv", "size": 7}])
        self.assertEqual(skipped, [])
        self.assertTrue(os.path.exists(out))
        self.assertIsNotNone(self.job(jid))

    def test_lote_borra_las_conversiones_y_omite_lo_que_corre(self):
        j1, _, o1 = self.done_job("a.mkv")
        j2, _, o2 = self.done_job("b.mkv")
        running = self.add_job("c.mkv", status="running",
                               out_path=self.write(os.path.join(OUT, "Peliculas", "c.mkv"), b"C"))
        deleted, skipped, files = jobs.delete_many([j1, j2, running])
        self.assertEqual(deleted, [j1, j2])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["id"], running)
        self.assertEqual(sorted(files), sorted([os.path.realpath(o1), os.path.realpath(o2)]))
        self.assertFalse(os.path.exists(o1))
        self.assertFalse(os.path.exists(o2))
        self.assertTrue(os.path.exists(self.job(running)["out_path"]))
        self.assertIsNotNone(self.job(running))


    def test_quitar_de_la_cola_conserva_la_conversion(self):
        jid, src, out = self.done_job()
        self.addCleanup(os.remove, out)               # se queda: no ensuciar otras pruebas
        ok, removed, err = jobs.delete(jid, keep_output=True)
        self.assertEqual((ok, removed, err), (True, None, None))
        self.assertTrue(os.path.exists(out))          # la conversión se queda
        self.assertTrue(os.path.exists(src))
        self.assertIsNone(self.job(jid))

    def test_quitar_de_la_cola_en_marcha_sigue_sin_poderse(self):
        jid = self.add_job("a.mkv", status="running")
        ok, removed, err = jobs.delete(jid, keep_output=True)
        self.assertFalse(ok)
        self.assertIsNotNone(self.job(jid))

    def test_lote_quitar_de_la_cola_no_borra_nada(self):
        j1, _, o1 = self.done_job("a.mkv")
        j2, _, o2 = self.done_job("b.mkv")
        self.addCleanup(os.remove, o1)
        self.addCleanup(os.remove, o2)
        deleted, skipped, files = jobs.delete_many([j1, j2], keep_output=True)
        self.assertEqual(deleted, [j1, j2])
        self.assertEqual((skipped, files), ([], []))
        self.assertTrue(os.path.exists(o1))
        self.assertTrue(os.path.exists(o2))
        self.assertIsNone(self.job(j1))
        self.assertIsNone(self.job(j2))

class TestPausaLocal(Base):
    """La pausa de un trabajo local tiene que sobrevivir a un reinicio."""

    def child(self):
        import subprocess
        p = subprocess.Popen(["sleep", "30"], start_new_session=True)
        # las limpiezas van al revés de como se añaden: primero kill, luego wait.
        # Al revés, si la prueba fallaba con el proceso congelado (SIGSTOP), el
        # wait no volvía nunca y colgaba toda la batería
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    @unittest.skipUnless(os.path.isdir("/proc/self"), "lee el estado del proceso en /proc (Linux)")
    def test_pausar_y_reanudar_guardan_la_bandera(self):
        self._pausar_y_reanudar()

    def tag(self, jid, pid):
        with jobs._lock:
            jobs._local[jid] = {"pid": pid, "suspended": False, "manual": False,
                                "paused": None, "stop": False}

        def limpiar():
            with jobs._lock:
                jobs._local.pop(jid, None)
        self.addCleanup(limpiar)

    def _pausar_y_reanudar(self):
        p = self.child()
        jid = self.add_job("a.mkv", status="running", pid=p.pid)
        self.tag(jid, p.pid)
        ok, err = jobs.pause(jid)
        self.assertTrue(ok, err)
        time.sleep(0.3)
        job = self.job(jid)
        self.assertEqual(job["pause_manual"], 1)      # para saberlo tras reiniciar
        self.assertTrue(job["pause_since"])
        self.assertTrue(jobs._pid_suspended(p.pid))
        ok, err = jobs.resume(jid)
        self.assertTrue(ok, err)
        time.sleep(0.3)
        self.assertEqual(self.job(jid)["pause_manual"], 0)
        self.assertEqual(self.job(jid)["pause_requested"], 0)
        self.assertFalse(jobs._pid_suspended(p.pid))

    def test_el_texto_de_una_pausa_recuperada_distingue_el_motivo(self):
        self.assertIsNone(jobs._recover_pause_text({"pause_manual": 1}, False))
        self.assertEqual(jobs._recover_pause_text({"pause_manual": 1}, True), "pausa manual")
        # sin la bandera la congeló Jellyfin: se reanudará sola
        self.assertEqual(jobs._recover_pause_text({"pause_manual": 0}, True),
                         "pausado por Jellyfin")
        self.assertEqual(jobs._recover_pause_text({}, True), "pausado por Jellyfin")


class TestRendimiento(Base):
    """La tabla de Ajustes: una fila por perfil y resolución, no mezclados."""

    def add_stat(self, job_id, preset_full, segundos, etiqueta=None, entrada=(1280, 720)):
        self.conn.execute(
            "INSERT INTO stats (job_id, preset_full, preset_name, in_size, out_size,"
            " duration, seconds, finished, worker, width, height, fps, label,"
            " in_width, in_height)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, preset_full, preset_full.split("/")[-1], 1000, 500, 30.0, segundos,
             time.time(), "pcsamuel", 1220, 544, 24.0, etiqueta,
             entrada[0], entrada[1]))
        self.conn.commit()

    def test_guarda_los_segundos_aunque_la_fila_venga_sin_ellos(self):
        # claim lee la fila antes de escribir "started": si la muestra se
        # quedara sin segundos, no habría velocidad ni estimaciones nunca
        jid = self.add_job("Local.mkv", status="running")
        self.conn.execute("UPDATE jobs SET started = ?, finished = ? WHERE id = ?",
                          (time.time() - 120, time.time(), jid))
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()
        sin_tiempos = dict(row, started=None, finished=None, out_size=1000)
        jobs._record_stat(self.conn, sin_tiempos)
        st = self.conn.execute("SELECT seconds FROM stats WHERE job_id = ?", (jid,)).fetchone()
        self.assertIsNotNone(st["seconds"])
        self.assertGreater(st["seconds"], 100)

    def test_separa_por_perfil(self):
        self.add_stat(1, "My Presets/AV1 Pelis", 30.0, "720p")
        self.add_stat(2, "Importados/AV1 One Piece", 60.0, "720p")
        rows = jobs.performance()
        self.assertEqual(len(rows), 2)
        self.assertEqual(sorted(r["preset"] for r in rows), ["AV1 One Piece", "AV1 Pelis"])
        pelis = [r for r in rows if r["preset"] == "AV1 Pelis"][0]
        self.assertEqual(pelis["fps"], 24.0)          # 30 s de vídeo en 30 s
        self.assertEqual(pelis["label"], "720p")
        self.assertEqual((pelis["in_width"], pelis["in_height"]), (1280, 720))
        self.assertEqual((pelis["width"], pelis["height"]), (1220, 544))

    def test_una_sola_muestra_no_se_promedia_con_otra_resolucion(self):
        self.add_stat(3, "My Presets/AV1 Pelis", 30.0, "720p")
        self.conn.execute("UPDATE stats SET width = 1794, height = 816 WHERE job_id = 3")
        self.conn.commit()
        rows = jobs.performance()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["width"], rows[0]["height"]), (1794, 816))


class TestAvisosDeMaquina(Base):
    """El vigilante avisa de la caída y también de la vuelta."""

    def marcar(self, nombre, segundos):
        self.conn.execute(
            "INSERT INTO workers (name, host, last_seen, version) VALUES (?,?,?,?)"
            " ON CONFLICT(name) DO UPDATE SET last_seen = excluded.last_seen",
            (nombre, "", time.time() - segundos, "2"))
        self.conn.commit()

    def test_avisa_caida_y_vuelta_una_sola_vez(self):
        ahora = time.time()
        self.marcar("pcsamuel", 700)                 # 11 min sin señales
        avisados = {}
        avisos = jobs._avisos_maquinas(self.conn, avisados, ahora)
        self.assertEqual(len(avisos), 1)
        self.assertIn("sin conexión", avisos[0])
        self.assertIn("pcsamuel", avisados)

        # sigue caída: no repite el aviso
        avisos = jobs._avisos_maquinas(self.conn, avisados, ahora + 60)
        self.assertEqual(avisos, [])

        # vuelve
        self.marcar("pcsamuel", 0)
        avisos = jobs._avisos_maquinas(self.conn, avisados, ahora + 180)
        self.assertEqual(len(avisos), 1)
        self.assertIn("vuelve a estar conectado", avisos[0])
        self.assertEqual(avisados, {})

        # ya está arriba: nada más
        avisos = jobs._avisos_maquinas(self.conn, avisados, ahora + 240)
        self.assertEqual(avisos, [])

    def test_una_caida_corta_no_avisa_nada(self):
        self.marcar("local", 60)
        avisados = {}
        self.assertEqual(jobs._avisos_maquinas(self.conn, avisados, time.time()), [])
        self.assertEqual(avisados, {})


class TestCalidad(Base):
    """El análisis de calidad lo hace la máquina que convirtió el fichero."""

    def setUp(self):
        super().setUp()
        self.orig = self.write(os.path.join(LIB, "Peliculas", "Q.mkv"), b"A" * 100)
        self.out = self.write(os.path.join(OUT, "Peliculas", "Q.mkv"), b"B" * 100)

    def add_done(self, worker, **kw):
        return self.add_job("Q.mkv", status="done", worker=worker,
                            out_path=self.out, **kw)

    def test_trabajo_de_otra_maquina_queda_en_su_cola(self):
        jid = self.add_done("pcsamuel")
        with mock.patch.object(jobs, "compute_ssim") as falso:
            ok, err = jobs.request_ssim(jid)
            self.assertTrue(ok, err)
            falso.assert_not_called()          # no se analiza aquí
        self.assertEqual(self.job(jid)["ssim_requested"], 1)
        tareas = jobs.pending_ssim("pcsamuel")
        self.assertEqual([t["id"] for t in tareas], [jid])
        self.assertEqual(jobs.pending_ssim("otra"), [])

    def test_se_analiza_aunque_tenga_trabajo_en_cola(self):
        # el agente pide el análisis al terminar cada trabajo: si se esperase a
        # que la cola estuviera vacía, con 6 episodios encolados no se analiza
        # nunca (le pasó a Samuel)
        jid = self.add_done("pcsamuel")
        self.assertTrue(jobs.request_ssim(jid)[0])
        self.add_job("otra.mkv", status="queued", worker="pcsamuel")
        self.assertEqual([t["id"] for t in jobs.pending_ssim("pcsamuel")], [jid])

    def test_guardar_resultado_limpia_la_peticion(self):
        jid = self.add_done("pcsamuel")
        jobs.request_ssim(jid)
        jobs.save_ssim(jid, 0.9812)
        job = self.job(jid)
        self.assertAlmostEqual(job["ssim"], 0.9812)
        self.assertEqual(job["ssim_requested"], 0)
        self.assertEqual(job["ssim_frags"], "")
        self.assertIsNotNone(job["ssim_at"])

    def test_guardar_resultado_guarda_el_detalle_de_los_tramos(self):
        jid = self.add_done("pcsamuel")
        frags = [{"i": 1, "t": 357.0, "dur": 12.0, "ssim": 0.99},
                 {"i": 2, "t": 1077.0, "dur": 12.0, "ssim": 0.98},
                 {"i": 3, "t": 1797.0, "dur": 12.0, "ssim": 0.97}]
        jobs.save_ssim(jid, 0.98, frags=frags)
        job = self.job(jid)
        self.assertEqual(json.loads(job["ssim_frags"]), frags)
        # un error limpia el detalle anterior
        jobs.save_ssim(jid, None, "falló")
        self.assertEqual(self.job(jid)["ssim_frags"], "")

    def test_sin_detalle_del_agente_se_mide_aqui(self):
        jid = self.add_done("pcsamuel")
        frags = [{"i": 1, "t": 357.0, "dur": 12.0, "ssim": 0.99},
                 {"i": 2, "t": 1077.0, "dur": 12.0, "ssim": 0.98}]
        with mock.patch.object(jobs.os.path, "isfile", return_value=True), \
                mock.patch.object(jobs, "compute_ssim_detail",
                                  return_value=(0.985, frags)) as cs:
            jobs.save_ssim(jid, 0.985)
        for _ in range(100):                 # el detalle se mide en segundo plano
            if self.job(jid)["ssim_frags"]:
                break
            time.sleep(0.02)
        self.assertEqual(cs.call_count, 1)
        self.assertEqual(json.loads(self.job(jid)["ssim_frags"]), frags)

    def test_guardar_error_lo_deja_escrito(self):
        jid = self.add_done("pcsamuel")
        jobs.request_ssim(jid)
        jobs.save_ssim(jid, None, "ffmpeg: falló")
        job = self.job(jid)
        self.assertIn("SSIM: ffmpeg", job["message"])
        self.assertEqual(job["ssim_requested"], 0)

    def test_local_en_marcha_queda_en_cola(self):
        jid = self.add_done("local")
        with mock.patch.dict(jobs._local, {7: {"pid": 1}}):       # este servidor convierte
            ok, err = jobs.request_ssim(jid)
        self.assertTrue(ok, err)
        self.assertEqual(self.job(jid)["ssim_requested"], 1)

    def test_sin_fichero_no_se_puede(self):
        jid = self.add_done("pcsamuel")
        os.remove(self.out)
        ok, err = jobs.request_ssim(jid)
        self.assertFalse(ok)
        self.assertIn("disco", err)

    def test_ssim_bien_quita_el_error_de_un_intento_anterior(self):
        jid = self.add_done("local", verify_ok=1)
        self.conn.execute("UPDATE jobs SET message = 'SSIM: RuntimeError: x' WHERE id = ?", (jid,))
        self.conn.commit()
        jobs.save_ssim(jid, 0.9712)
        self.assertEqual(self.job(jid)["message"], "completado y verificado")

    def test_ssim_sin_original_lo_dice_sin_llamar_a_ffmpeg(self):
        # esperando turno la biblioteca movió el original: no buscarlo con
        # ffmpeg (daba «No such file or directory»)
        jid = self.add_done("local")
        self.conn.execute("UPDATE jobs SET ssim_requested = 1 WHERE id = ?", (jid,))
        self.conn.commit()
        os.remove(self.orig)
        with mock.patch.object(jobs, "compute_ssim_detail") as falso:
            jobs._ssim_job(self.job(jid))
        falso.assert_not_called()
        job = self.job(jid)
        self.assertIsNone(job["ssim"])
        self.assertIn("original", job["message"])
        self.assertEqual(job["ssim_requested"], 0)

    def test_ssim_pendiente_se_hace_entre_trabajos(self):
        # con una conversión a la vez la cola llena dejaba el análisis esperando
        # para siempre; el bucle lo hace cuando queda un hueco de verdad
        jid = self.add_done("local")
        self.conn.execute("UPDATE jobs SET ssim_requested = 1 WHERE id = ?", (jid,))
        self.conn.commit()
        with mock.patch.object(jobs, "compute_ssim_detail",
                               return_value=(0.9812, [])) as cs, \
                mock.patch.object(jobs, "_fill_ssim_frags"):
            self.assertTrue(jobs._ssim_tick(bloqueante=True))
        cs.assert_called_once()
        self.assertAlmostEqual(self.job(jid)["ssim"], 0.9812)
        self.assertFalse(jobs._ssim_tick(bloqueante=True))   # ya no queda nada

    def test_ssim_no_se_lanza_si_este_servidor_convierte(self):
        jid = self.add_done("local")
        self.conn.execute("UPDATE jobs SET ssim_requested = 1 WHERE id = ?", (jid,))
        self.conn.commit()
        with mock.patch.dict(jobs._local, {7: {"pid": 1}}), \
                mock.patch.object(jobs, "compute_ssim_detail") as falso:
            self.assertFalse(jobs._ssim_tick(bloqueante=True))
        falso.assert_not_called()
        self.assertEqual(self.job(jid)["ssim_requested"], 1)

    def test_original_que_ya_no_esta_se_para_antes_de_handbrake(self):
        # si la biblioteca movió el fichero, HandBrake salía con código 2
        # («No title found»); ahora se dice qué pasó y no se llega a lanzarlo
        jid = self.add_job("movida.mkv")
        with mock.patch.object(jobs, "_run") as corre:
            r = jobs.claim("local")
        self.assertIsInstance(r, dict)
        self.assertIn("error", r)
        corre.assert_not_called()
        job = self.job(jid)
        self.assertEqual(job["status"], "error")
        self.assertIn("ya no existe", job["message"])

    def test_original_presente_se_construye_el_comando(self):
        self.write(self.orig, b"Q")
        jid = self.add_job("Q.mkv")
        with mock.patch.object(jobs, "_audio_plan", return_value=([], "")):
            cmd, _out, _note = jobs._build_cmd(self.job(jid))
        self.assertIn(self.orig, cmd)


class TestOriginalesMontada(unittest.TestCase):
    """¿La carpeta de copias está en un volumen o dentro del contenedor?"""

    RAIZ = [("/", "overlay"), ("/proc", "proc")]

    def _perdida(self, montajes, ruta="/library/_Originales", contenedor=True):
        with mock.patch.object(jobs, "_mounts", return_value=self.RAIZ + montajes), \
             mock.patch.object(jobs, "_in_container", return_value=contenedor), \
             mock.patch.object(jobs.os.path, "realpath", side_effect=lambda p: p):
            return jobs._lost_with_container(ruta)

    def test_solo_subcarpetas(self):
        self.assertTrue(self._perdida([("/library/Pelis", "btrfs"), ("/library/Series 2", "btrfs")]))

    def test_nombre_parecido_no_cuenta(self):
        self.assertTrue(self._perdida([("/library/_Originales2", "btrfs")]))

    def test_biblioteca_entera(self):
        self.assertFalse(self._perdida([("/library", "ext4")]))

    def test_originales_aparte(self):
        self.assertFalse(self._perdida([("/library/Pelis", "btrfs"),
                                        ("/library/_Originales", "btrfs")]))

    def test_en_memoria(self):
        self.assertTrue(self._perdida([("/library/_Originales", "tmpfs")]))

    def test_fuera_de_un_contenedor(self):
        self.assertFalse(self._perdida([], contenedor=False))

    def test_lee_mountinfo_con_espacios(self):
        texto = ("22 1 0:20 / / rw - overlay overlay rw\n"
                 "30 22 0:41 /v /library/BIBLIO\\040SSD rw,relatime shared:1 - btrfs /dev/x rw\n")
        with mock.patch("builtins.open", mock.mock_open(read_data=texto)):
            self.assertEqual(jobs._mounts(), [("/", "overlay"), ("/library/BIBLIO SSD", "btrfs")])


class TestSustitucion(Base):
    def setUp(self):
        super().setUp()
        self.orig = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"A" * 2048)
        self.out = self.write(os.path.join(OUT, "Peliculas", "Peli.mkv"), b"B" * 1024)
        self.jid = self.add_job("Peli.mkv", status="done", out_path=self.out,
                                verify_ok=1, size=2048)

    def run_replace(self, jid):
        ids, errors = jobs.replace_many([jid])
        self.assertTrue(ids, errors)
        for _ in range(600):                      # la sustitución va en un hilo
            if jobs._state.get("replacing") is None:
                break
            time.sleep(0.05)
        self.assertIsNone(jobs._state.get("replacing"), "no terminó la sustitución")

    def _limpia(self, *rutas):
        for r in rutas:
            self.addCleanup(lambda r=r: os.path.exists(r) and os.unlink(r))

    def _otros_montajes(self):
        """Los renombrados entre salida, biblioteca y _Originales dan EXDEV."""
        zonas = (OUT, os.path.join(LIB, jobs.ORIGINALS_NAME), LIB)
        zona = lambda p: next(z for z in zonas if str(p).startswith(z + os.sep))
        def cruza(real):
            def f(a, b, *r, **k):
                if zona(a) != zona(b):
                    raise OSError(errno.EXDEV, "otro montaje")
                return real(a, b, *r, **k)
            return f
        for n in ("replace", "rename"):
            p = mock.patch.object(os, n, side_effect=cruza(getattr(os, n)))
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def _modo(ruta):
        return os.stat(ruta).st_mode & 0o777

    def _hereda_permisos(self, mismo_montaje=False):
        """Carpeta de salida con ACL (modo visible 000, aquí 600): el fichero
        resultante tiene que quedar con el modo legible del original."""
        os.chmod(self.orig, 0o664)
        os.chmod(self.out, 0o600)
        if not mismo_montaje:
            self._otros_montajes()
        real = jobs._file_mode
        with mock.patch.object(jobs, "_file_mode", side_effect=lambda p: (
                None if p.startswith(OUT) else real(p))):
            self.run_replace(self.jid)
        self.assertTrue(self.job(self.jid)["replaced"], self.job(self.jid)["message"])
        self.assertEqual(self.digest(self.orig), b"B" * 1024)
        self.assertEqual(self._modo(self.orig), 0o664)

    def test_salida_sin_permisos_hereda_los_del_original(self):
        settings.update({"keep_originals": True})
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)
        self._hereda_permisos()

    def test_sin_copia_hereda_los_permisos_del_original(self):
        self._hereda_permisos()

    def test_renombrar_hereda_los_permisos_con_copia(self):
        settings.update({"keep_originals": True})
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)
        self._hereda_permisos(mismo_montaje=True)

    def test_renombrar_hereda_los_permisos_sin_copia(self):
        self._hereda_permisos(mismo_montaje=True)

    def test_renombrar_con_original_ilegible_deja_la_salida_en_644(self):
        # ACL en la biblioteca: ni el original ni la salida enseñan modo útil;
        # el rename no crea fichero nuevo y antes se quedaba el 000 de la salida
        os.chmod(self.orig, 0o600)
        os.chmod(self.out, 0o600)
        real = jobs._file_mode
        with mock.patch.object(jobs, "_file_mode", side_effect=lambda p: (
                None if p.startswith(LIB) or p.startswith(OUT) else real(p))):
            self.run_replace(self.jid)
        self.assertTrue(self.job(self.jid)["replaced"], self.job(self.jid)["message"])
        self.assertEqual(self._modo(self.orig), 0o644)

    def test_nunca_se_copia_un_modo_ilegible(self):
        src = self.write(os.path.join(OUT, "a.bin"), b"x")
        dst = self.write(os.path.join(OUT, "b.bin"), b"x")
        self._limpia(src, dst)
        os.chmod(dst, 0o644)
        os.utime(src, (1000, 1000))
        os.chmod(src, 0)
        self.assertIsNone(jobs._file_mode(src))
        jobs._copy_meta(src, dst)
        self.assertEqual(self._modo(dst), 0o644)
        self.assertEqual(int(os.stat(dst).st_mtime), 1000)
        jobs._copy_meta(src, dst, 0o600)
        self.assertEqual(self._modo(dst), 0o600)

    def test_deshacer_entre_montajes_conserva_los_permisos(self):
        settings.update({"keep_originals": True})
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)
        os.chmod(self.orig, 0o664)
        self._otros_montajes()
        self.run_replace(self.jid)
        ok, err = jobs.undo_replace(self.jid)
        self.assertTrue(ok, err)
        self.assertEqual(self.digest(self.orig), b"A" * 2048)
        self.assertEqual(self._modo(self.orig), 0o664)
        self.assertTrue(self._modo(self.out) & 0o400)

    def test_renombrar_mueve_la_salida_y_lo_apunta(self):
        nuevo = os.path.join(OUT, "Peliculas", "Peli (2024).mkv")
        self._limpia(nuevo)
        job, err = jobs.rename_output(self.jid, "  Peli (2024).mkv ")
        self.assertIsNone(err)
        self.assertEqual(job["out_name"], "Peli (2024)")      # sin la extensión
        self.assertEqual(job["out_path"], nuevo)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(self.digest(nuevo), b"B" * 1024)
        # volver al nombre del original lo deja como siempre
        job, err = jobs.rename_output(self.jid, "Peli")
        self.assertIsNone(err)
        self.assertIsNone(job["out_name"])
        self.assertTrue(os.path.exists(self.out))

    def test_renombrar_en_cola_o_convirtiendo_se_aplica_al_terminar(self):
        for estado in ("queued", "running"):
            out = self.write(os.path.join(OUT, "Peliculas", f"Act-{estado}.mkv"), b"NUEVO")
            jid = self.add_job(f"Act-{estado}.mpg", status=estado,
                               out_path=out if estado == "running" else None)
            job, err = jobs.rename_output(jid, f"Elegido {estado}.mkv")
            self.assertIsNone(err)
            self.assertEqual(job["out_name"], f"Elegido {estado}")
            self.assertTrue(os.path.exists(out))            # HandBrake lo está escribiendo
            viejo = dict(self.job(jid), out_name=None)      # el que tenía el vigilante al empezar
            with mock.patch.object(jobs, "verify_output", return_value=[{"ok": True}]), \
                 mock.patch.object(jobs, "request_ssim"), \
                 mock.patch.object(jobs, "_notify_done_msg", return_value=None), \
                 mock.patch.object(jobs.scanner, "scan", lambda **k: None):
                jobs._close_job(jobs.db.connect(), viejo, 0, out, "", [], False, False, 0)
            j = self.job(jid)
            nuevo = os.path.join(OUT, "Peliculas", f"Elegido {estado}.mkv")
            self.addCleanup(os.remove, nuevo)
            self.assertEqual((j["status"], j["out_path"]), ("done", nuevo))
            self.assertTrue(os.path.exists(nuevo))
            self.assertFalse(os.path.exists(out))

    def test_nombre_elegido_ocupado_no_pisa_al_terminar(self):
        out = self.write(os.path.join(OUT, "Peliculas", "Libre.mkv"), b"A")
        otro = self.write(os.path.join(OUT, "Peliculas", "Pillado.mkv"), b"B")
        self.addCleanup(lambda: [os.remove(p) for p in (out, otro)])
        self.assertEqual(jobs._apply_out_name(out, "Pillado"), out)
        with open(otro, "rb") as fh:
            self.assertEqual(fh.read(), b"B")

    def test_renombrar_quita_cualquier_extension_de_video(self):
        nuevo = os.path.join(OUT, "Peliculas", "Nueva.mkv")
        self._limpia(nuevo)
        job, err = jobs.rename_output(self.jid, "Nueva.avi")
        self.assertIsNone(err)
        self.assertEqual(job["out_name"], "Nueva")          # sin «.avi»
        self.assertEqual(job["out_path"], nuevo)
        # un punto que no es extensión de vídeo sigue siendo del nombre
        v2 = os.path.join(OUT, "Peliculas", "Peli.v2.mkv")
        self._limpia(v2)
        job, err = jobs.rename_output(self.jid, "Peli.v2")
        self.assertIsNone(err)
        self.assertEqual(job["out_name"], "Peli.v2")
        self.assertEqual(job["out_path"], v2)

    def test_renombrar_rechaza_nombres_malos_y_choques(self):
        for malo in ("", "   ", "../Fuera", "a/b", ".oculto", "x" * 300):
            job, err = jobs.rename_output(self.jid, malo)
            self.assertIsNone(job, malo)
            self.assertTrue(err, malo)
        otro = self.write(os.path.join(LIB, "Peliculas", "Ocupado.mkv"), b"Z")
        self._limpia(otro)
        job, err = jobs.rename_output(self.jid, "Ocupado")
        self.assertIsNone(job)
        self.assertIn("Ocupado.mkv", err)
        self.assertTrue(os.path.exists(self.out))
        self.assertEqual(self.digest(otro), b"Z")

    def test_renombrar_no_vale_con_error_ni_sustituido(self):
        jid = self.add_job("Cola.mkv", status="error")
        self.assertIsNone(jobs.rename_output(jid, "Nada")[0])
        self.conn.execute("UPDATE jobs SET replaced = 1 WHERE id = ?", (self.jid,))
        self.conn.commit()
        self.assertIsNone(jobs.rename_output(self.jid, "Nada")[0])

    def test_sustituir_renombrado_borra_el_original(self):
        settings.update({"keep_originals": False})
        jobs.rename_output(self.jid, "Peli Buena")
        final = os.path.join(LIB, "Peliculas", "Peli Buena.mkv")
        self._limpia(final)
        self.run_replace(self.jid)
        self.assertFalse(os.path.exists(self.orig), "el original se borra")
        self.assertEqual(self.digest(final), b"B" * 1024)
        self.assertFalse(os.path.exists(os.path.join(OUT, "Peliculas", "Peli Buena.mkv")))
        self.assertTrue(self.job(self.jid)["replaced"])

    def test_sustituir_renombrado_con_copia_y_deshacer(self):
        settings.update({"keep_originals": True})
        jobs.rename_output(self.jid, "Peli Buena")
        final = os.path.join(LIB, "Peliculas", "Peli Buena.mkv")
        salida = os.path.join(OUT, "Peliculas", "Peli Buena.mkv")
        self._limpia(final, salida)
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)
        self.run_replace(self.jid)
        self.assertFalse(os.path.exists(self.orig))
        self.assertEqual(self.digest(final), b"B" * 1024)
        ok, err = jobs.undo_replace(self.jid)
        self.assertTrue(ok, err)
        self.assertEqual(self.digest(self.orig), b"A" * 2048)
        self.assertFalse(os.path.exists(final))
        self.assertEqual(self.digest(salida), b"B" * 1024)
        self.assertEqual(jobs.validate_replace([self.jid])[1], [])   # se puede repetir

    def test_sin_originales_montada_no_se_toca_nada(self):
        settings.update({"keep_originals": True})
        self.lost_mock.return_value = True
        ok, err = jobs.replace_original(self.jid)
        self.assertFalse(ok)
        self.assertIn("no está montada", err)
        self.assertEqual(self.digest(self.orig), b"A" * 2048)
        self.assertFalse(self.job(self.jid)["replaced"])
        self.assertFalse(os.path.exists(os.path.join(LIB, jobs.ORIGINALS_NAME)))
        self.assertIn("no está montada", jobs.status()["originals_problem"])

    def test_sin_copia_no_hace_falta_originales(self):
        settings.update({"keep_originals": False})
        self.lost_mock.return_value = True
        self.assertIsNone(jobs.originals_problem())
        self.assertEqual(jobs.validate_replace([self.jid])[1], [])

    def test_ver_video_de_un_renombrado_ya_sustituido(self):
        settings.update({"keep_originals": False})
        jobs.rename_output(self.jid, "Peli Buena")
        final = os.path.join(LIB, "Peliculas", "Peli Buena.mkv")
        self._limpia(final)
        self.run_replace(self.jid)
        self.assertEqual(jobs.playable_file(self.job(self.jid)), os.path.realpath(final))

    def test_sustituir_no_pisa_otro_fichero_de_la_biblioteca(self):
        jobs.rename_output(self.jid, "Peli Buena")
        self._limpia(os.path.join(OUT, "Peliculas", "Peli Buena.mkv"))
        # aparece después de renombrar: se comprueba otra vez al sustituir
        otro = self.write(os.path.join(LIB, "Peliculas", "Peli Buena.mkv"), b"Z")
        self._limpia(otro)
        ids, errors = jobs.replace_many([self.jid])
        self.assertEqual(ids, [])
        self.assertIn("Peli Buena.mkv", errors[0]["error"])
        self.assertEqual(self.digest(otro), b"Z")
        self.assertEqual(self.digest(self.orig), b"A" * 2048)

    def test_dry_run_no_toca_nada(self):
        antes = (self.digest(self.orig), self.digest(self.out))
        items, errors = jobs.validate_replace([self.jid])
        self.assertEqual(errors, [])
        self.assertEqual(items[0]["path"], self.orig)
        self.assertEqual((self.digest(self.orig), self.digest(self.out)), antes)
        self.assertIsNone(self.job(self.jid)["replaced"])

    def test_autosustituye_al_llegar_un_ssim_que_pasa(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98,
                         "keep_originals": False})
        self.conn.execute("UPDATE jobs SET auto_replace_pending = 1 WHERE id = ?", (self.jid,))
        self.conn.commit()
        jobs.save_ssim(self.jid, 0.99)
        for _ in range(600):
            if jobs._state.get("replacing") is None:
                break
            time.sleep(0.05)
        self.assertIsNone(jobs._state.get("replacing"), "no terminó la autosustitución")
        self.assertEqual(self.digest(self.orig), b"B" * 1024)
        self.assertIsNotNone(self.job(self.jid)["replaced"])

    def test_no_autosustituye_si_el_ssim_no_llega_al_minimo(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98,
                         "keep_originals": False})
        self.conn.execute("UPDATE jobs SET auto_replace_pending = 1 WHERE id = ?", (self.jid,))
        self.conn.commit()
        jobs.save_ssim(self.jid, 0.97)
        time.sleep(0.3)
        self.assertEqual(self.digest(self.orig), b"A" * 2048)
        self.assertIsNone(self.job(self.jid)["replaced"])

    def test_sustituir_borrando_el_original(self):
        settings.update({"keep_originals": False})
        self.run_replace(self.jid)
        self.assertEqual(self.digest(self.orig), b"B" * 1024)
        self.assertFalse(os.path.exists(self.out))
        self.assertFalse(os.path.exists(os.path.join(LIB, jobs.ORIGINALS_NAME)))
        self.assertIsNotNone(self.job(self.jid)["replaced"])
        ok, err = jobs.replace_many([self.jid])[0], None       # ya no se repite
        self.assertFalse(ok)

    def test_deshacer_devuelve_la_conversion_a_su_sitio(self):
        """Tras sustituir un .mp4 por un .mkv, deshacer tiene que devolver la
        conversión a SU ruta (.mkv en convertidos): si vuelve con el nombre del
        original, el trabajo se queda sin fichero y no se puede volver a
        sustituir."""
        orig = os.path.join(LIB, "Peliculas", "Otra.mp4")
        en_biblioteca = self.write(os.path.join(LIB, "Peliculas", "Otra.mkv"), b"C" * 1024)
        os.makedirs(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas"), exist_ok=True)
        self.write(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas", "Otra.mp4"),
                   b"O" * 4096)
        out = os.path.join(OUT, "Peliculas", "Otra.mkv")
        jid = self.add_job("Otra.mp4", status="done", out_path=out, verify_ok=1,
                           size=4096, replaced=1)
        settings.update({"keep_originals": True})

        arreglados = []
        with mock.patch.object(jobs, "_fix_owner", lambda p: arreglados.append(p)):
            ok, err = jobs.undo_replace(jid)
        self.assertTrue(ok, err)
        # el fichero que vuelve a convertidos tiene que quedar con el dueño
        # configurado: /library y /output son montajes distintos y shutil.move
        # lo dejaba con el dueño del proceso (root)
        self.assertIn(out, arreglados)
        self.assertTrue(os.path.exists(out), "la conversión debe volver a convertidos/Otra.mkv")
        self.assertEqual(self.digest(out), b"C" * 1024)
        self.assertEqual(self.digest(orig), b"O" * 4096)
        self.assertFalse(os.path.exists(en_biblioteca))
        self.assertFalse(self.job(jid)["replaced"])
        self.assertEqual(jobs.validate_replace([jid])[1], [])   # se puede repetir
        self.assertFalse(os.path.exists(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas")))
        shutil.rmtree(os.path.join(LIB, jobs.ORIGINALS_NAME), ignore_errors=True)

    def test_deshacer_reescanea_la_biblioteca(self):
        """Al deshacer, la caché tiene que reflejarlo ya (no esperar al escaneo)."""
        settings.update({"keep_originals": True})
        # estado tras sustituir: el original (.mp4) está en _Originales y en la
        # biblioteca queda la conversión, con el nombre del original y .mkv
        en_biblioteca = self.write(os.path.join(LIB, "Peliculas", "Re.mkv"), b"C" * 1024)
        os.makedirs(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas"), exist_ok=True)
        self.write(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas", "Re.mp4"), b"A" * 2048)
        jid = self.add_job("Re.mp4", status="done", out_path=os.path.join(OUT, "Peliculas", "Re.mkv"),
                           verify_ok=1, size=2048, replaced=1)
        llamadas = []
        with mock.patch.object(jobs.scanner, "scan", lambda **k: llamadas.append(k)):
            ok, err = jobs.undo_replace(jid)
        self.assertTrue(ok, err)
        self.assertEqual(len(llamadas), 1, "debe reescanear al deshacer")
        self.assertFalse(os.path.exists(en_biblioteca))
        shutil.rmtree(os.path.join(LIB, jobs.ORIGINALS_NAME), ignore_errors=True)

    def test_sustituir_guardando_original_y_deshacer(self):
        settings.update({"keep_originals": True})
        self.run_replace(self.jid)
        backup = os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas", "Peli.mkv")
        self.assertEqual(self.digest(self.orig), b"B" * 1024)
        self.assertEqual(self.digest(backup), b"A" * 2048)

        ok, err = jobs.undo_replace(self.jid)
        self.assertTrue(ok, err)
        self.assertEqual(self.digest(self.orig), b"A" * 2048)
        self.assertEqual(self.digest(self.out), b"B" * 1024)
        self.assertFalse(self.job(self.jid)["replaced"])

    def test_al_sustituir_avisa_a_jellyfin_y_plex(self):
        avisos = []
        with mock.patch.object(jobs, "_media_refresh_async", lambda rels: avisos.append(rels)):
            self.run_replace(self.jid)
            self._espera_avisos(avisos)
        self.assertEqual(avisos, [["Peliculas/Peli.mkv"]])

    def _espera_avisos(self, avisos, n=1, segundos=5):
        # run_replace espera a que se suelte _state["replacing"], que pasa antes
        # de scanner.scan + _media_refresh_async: el aviso llega un poco después
        fin = time.time() + segundos
        while len(avisos) < n and time.time() < fin:
            time.sleep(0.02)
        return avisos

    def test_una_sustitucion_fallida_no_avisa(self):
        os.remove(self.out)                        # desaparece justo antes
        self.write(self.out, b"B")                 # validación OK…
        avisos = []
        with mock.patch.object(jobs, "_media_refresh_async", lambda rels: avisos.append(rels)), \
             mock.patch.object(jobs, "_fix_owner", side_effect=OSError("disco lleno")):
            self.run_replace(self.jid)
            self._espera_avisos(avisos)
        self.assertEqual(avisos, [[]])             # se llama, pero sin rutas

    def test_al_deshacer_tambien_avisa(self):
        settings.update({"keep_originals": True})
        self.run_replace(self.jid)
        avisos = []
        with mock.patch.object(jobs, "_media_refresh_async", lambda rels: avisos.append(rels)):
            ok, err = jobs.undo_replace(self.jid)
        self.assertTrue(ok, err)
        self.assertEqual(avisos, [["Peliculas/Peli.mkv"]])
        shutil.rmtree(os.path.join(LIB, jobs.ORIGINALS_NAME), ignore_errors=True)

    def test_no_sustituye_sin_verificacion(self):
        self.conn.execute("UPDATE jobs SET verify_ok = 0 WHERE id = ?", (self.jid,))
        self.conn.commit()
        items, errors = jobs.validate_replace([self.jid])
        self.assertEqual(items, [])
        self.assertIn("verificación", errors[0]["error"])

    def test_no_sustituye_si_falta_la_conversion(self):
        os.remove(self.out)
        items, errors = jobs.validate_replace([self.jid])
        self.assertEqual(items, [])
        self.assertIn("disco", errors[0]["error"])


class TestCosteElectrico(Base):
    """Consumo por máquina × precio del kWh: cifras reales, nada inventado."""

    def test_formula(self):
        # 1 h a 100 W con la luz a 0,20 €/kWh = 0,1 kWh = 0,02 €
        self.assertAlmostEqual(jobs.cost_for(3600, "local", 100, 0.20), 0.02, places=6)

    def test_sin_datos_no_se_inventa(self):
        self.assertIsNone(jobs.cost_for(3600, "local", None, 0.20))   # sin vatios
        self.assertIsNone(jobs.cost_for(3600, "local", 100, 0))       # sin precio
        self.assertIsNone(jobs.cost_for(0, "local", 100, 0.20))       # sin tiempo

    def test_parsea_los_vatios_por_maquina(self):
        w = jobs.watts_map("local=45\npcsamuel = 350,5\nbasura\nsin= x\n=30\ncero=0")
        self.assertEqual(w["local"], 45.0)
        self.assertEqual(w["pcsamuel"], 350.5)     # admite coma decimal
        for malo in ("basura", "sin", "cero", ""):
            self.assertNotIn(malo, w)

    def test_los_ajustes_validan_y_limpian(self):
        st = settings.update({"price_kwh": "0,21",
                              "worker_watts": "local=45\npcsamuel=abc\ntv=100"})
        self.assertAlmostEqual(st["price_kwh"], 0.21, places=4)
        # la línea mala se descarta, las buenas se quedan
        self.assertEqual(jobs.watts_map(st["worker_watts"]),
                         {"local": 45.0, "tv": 100.0})

    def test_la_cola_lleva_el_coste_de_lo_terminado(self):
        settings.update({"price_kwh": 0.20, "worker_watts": "local=100\npcsamuel=300"})
        self.add_job("hecho.mkv", status="done", started=1000.0, finished=4600.0)
        rows = jobs.list_jobs()
        self.assertAlmostEqual(rows[0]["cost"], 0.02, places=6)
        self.assertEqual(rows[0]["watts"], 100)

    def test_sin_medidas_no_hay_coste_estimado(self):
        settings.update({"price_kwh": 0.20, "worker_watts": "local=100"})
        self.add_job("cola.mkv")                     # sin muestras en stats
        row = jobs.list_jobs()[0]
        self.assertIsNone(row["est_cost"])
        self.assertIsNone(row["cost"])               # ni empezó


class TestPrevisualizarPistas(Base):
    """Antes de encolar se sabe qué audio y subtítulos tendrá la salida."""

    AUDIO = [
        {"n": 1, "lang": "eng", "channels": 6, "codec": "truehd", "br": 3000},
        {"n": 2, "lang": "spa", "channels": 6, "codec": "ac3", "br": 640},
    ]
    SUBS = [
        {"n": 1, "lang": "spa", "codec": "subrip", "forced": False},
        {"n": 2, "lang": "eng", "codec": "hdmv_pgs_subtitle", "forced": False},
    ]

    def perfil(self, **extra):
        base = {"full": "X", "format": "av_mkv", "audio_langs": ["spa"],
                "audio_list": ["copy"], "audio_copy_mask": [], "audio_fallback": "av_aac",
                "audio_behavior": "first", "audio_encoder": "copy",
                "sub_langs": [], "sub_behavior": "none", "sub_burn": "none"}
        base.update(extra)
        return base

    def prever(self, perfil, audio=None, subs=None):
        settings.update({"audio_langs": ""})        # manda el perfil
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=perfil), \
             mock.patch.object(jobs, "_audio_tracks", return_value=self.AUDIO if audio is None else audio), \
             mock.patch.object(jobs, "_sub_tracks", return_value=self.SUBS if subs is None else subs):
            return jobs.preview_tracks(os.path.join(LIB, "Peliculas", "a.mkv"), "X")

    def test_perfil_normal_copia_el_idioma_elegido(self):
        r = self.prever(self.perfil())
        self.assertEqual(r["audio_in"], 2)
        self.assertEqual([(a["lang"], a["how"]) for a in r["audio_out"]], [("spa", "copia ac3")])
        self.assertEqual(r["warnings"], [])

    def test_audiolist_vacia_avisa_de_que_no_habra_audio(self):
        r = self.prever(self.perfil(audio_list=[]))
        self.assertEqual(r["audio_out"], [])
        self.assertIn("NO tendrá audio", r["warnings"][0])
        self.assertTrue(any("AudioList" in w for w in r["warnings"]))

    def test_passthru_sin_fallback_recodifica_a_aac(self):
        # comprobado con HandBrake 1.9: con «none» no quita la pista, la pasa a AAC
        r = self.prever(self.perfil(audio_list=["copy:aac"], audio_fallback="none"))
        self.assertEqual([a["how"] for a in r["audio_out"]], ["av_aac"])
        self.assertEqual(r["warnings"], [])

    def test_las_pistas_secundarias_solo_llevan_el_primer_codec(self):
        # AudioSecondaryEncoderMode (por defecto): la 1.ª elegida, todos; el resto, el primero
        r = self.prever(self.perfil(audio_langs=[], audio_behavior="all", audio_list=["copy", "av_aac"]))
        self.assertEqual([(a["lang"], a["how"]) for a in r["audio_out"]],
                         [("eng", "copia truehd"), ("eng", "av_aac"), ("spa", "copia ac3")])
        r = self.prever(self.perfil(audio_langs=[], audio_behavior="all", audio_list=["copy", "av_aac"],
                                    audio_secondary_first=False))
        self.assertEqual(len(r["audio_out"]), 4)

    def test_lista_de_idiomas_de_la_app_ignora_ninguna_del_perfil(self):
        settings.update({"audio_langs": "spa", "audio_prefer_lightest": False})
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil(audio_behavior="none")), \
             mock.patch.object(jobs, "_audio_tracks", return_value=self.AUDIO), \
             mock.patch.object(jobs, "_sub_tracks", return_value=[]):
            r = jobs.preview_tracks(os.path.join(LIB, "Peliculas", "a.mkv"), "X")
        self.assertEqual([a["lang"] for a in r["audio_out"]], ["spa"])

    def test_passthru_con_fallback_recodifica(self):
        r = self.prever(self.perfil(audio_list=["copy:aac"], audio_fallback="av_aac"))
        self.assertEqual([a["how"] for a in r["audio_out"]], ["av_aac"])
        self.assertEqual(r["warnings"], [])

    def test_seleccion_none_deja_sin_audio(self):
        # sin idiomas ni en el perfil ni en Ajustes: la app no pasa lista y manda «ninguna»
        r = self.prever(self.perfil(audio_behavior="none", audio_langs=[]))
        self.assertEqual(r["audio_out"], [])
        self.assertIn("NO tendrá audio", r["warnings"][0])

    def test_sin_coincidencia_manda_el_ajuste_de_la_app(self):
        # Ajustes → Audio «si no hay ninguno de esos idiomas» = todas
        r = self.prever(self.perfil(audio_langs=["jpn"]))
        self.assertEqual([a["lang"] for a in r["audio_out"]], ["eng", "spa"])

    def test_deu_y_ger_son_el_mismo_idioma(self):
        aleman = [{"n": 1, "lang": "eng", "channels": 2, "codec": "aac", "br": 128},
                  {"n": 2, "lang": "ger", "channels": 2, "codec": "aac", "br": 128}]
        settings.update({"audio_langs": "deu", "audio_prefer_lightest": False})
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil()), \
             mock.patch.object(jobs, "_audio_tracks", return_value=aleman), \
             mock.patch.object(jobs, "_sub_tracks", return_value=[]):
            r = jobs.preview_tracks(os.path.join(LIB, "Peliculas", "a.mkv"), "X")
            args, _ = jobs._audio_plan(os.path.join(LIB, "Peliculas", "a.mkv"), "X")
        self.assertEqual([a["lang"] for a in r["audio_out"]], ["ger"])
        self.assertEqual(args, ["--audio-lang-list", "ger"])

    def test_regla_de_handbrake_sin_coincidencia(self):
        self.assertEqual(jobs._hb_select(self.AUDIO, ["jpn"], "first", True), self.AUDIO[:1])
        self.assertEqual(jobs._hb_select(self.SUBS, ["jpn"], "all", False), [])

    def test_todas_y_dos_codificadores(self):
        r = self.prever(self.perfil(audio_langs=[], audio_behavior="all",
                                    audio_list=["copy", "av_aac"]))
        self.assertEqual(len(r["audio_out"]), 3)          # 1.ª pista x2 + la otra x1

    def test_los_cuatro_modos_de_audio_eligen_la_pista_esperada(self):
        tracks = [
            {"n": 1, "lang": "eng", "channels": 6, "codec": "truehd", "br": 3000},
            {"n": 2, "lang": "spa", "channels": 6, "codec": "ac3", "br": 640},
            {"n": 3, "lang": "spa", "channels": 2, "codec": "aac", "br": 128},
            {"n": 4, "lang": "eng", "channels": 2, "codec": "aac", "br": 128},
        ]
        settings.update({"audio_langs": "", "audio_prefer_lightest": True})

        def plan(**extra):
            perfil = self.perfil(audio_langs=["spa"], audio_tracks_explicit=True)
            perfil.update(extra)
            with mock.patch.object(jobs, "_preset_audio_cfg", return_value=perfil), \
                 mock.patch.object(jobs, "_audio_tracks", return_value=tracks):
                return jobs._audio_plan(os.path.join(LIB, "Peliculas", "a.mkv"), "X")

        args, note = plan(audio_tracks="first")
        self.assertEqual(args, ["--audio-lang-list", "spa"])
        args, note = plan(audio_tracks="first_small")
        self.assertEqual(args[:2], ["--audio", "3"])
        self.assertIn("más ligero", note)
        args, note = plan(audio_tracks="first_big")
        self.assertEqual(args, ["--audio-lang-list", "spa"])
        args, note = plan(audio_tracks="all")
        self.assertEqual(args[:2], ["--audio", "2,3"])
        self.assertIn("todas las pistas", note)

    def test_perfil_antiguo_sigue_usando_el_ajuste_global(self):
        tracks = [
            {"n": 1, "lang": "spa", "channels": 2, "codec": "aac", "br": 640},
            {"n": 2, "lang": "spa", "channels": 2, "codec": "aac", "br": 128},
        ]
        for prefiere, esperado in ((True, "2"), (False, None)):
            settings.update({"audio_langs": "", "audio_prefer_lightest": prefiere})
            perfil = self.perfil(audio_langs=["spa"], audio_behavior="first")
            with self.subTest(prefiere=prefiere), \
                 mock.patch.object(jobs, "_preset_audio_cfg", return_value=perfil), \
                 mock.patch.object(jobs, "_audio_tracks", return_value=tracks):
                args, _ = jobs._audio_plan(os.path.join(LIB, "Peliculas", "a.mkv"), "X")
            if esperado:
                self.assertEqual(args[:2], ["--audio", esperado])
            else:
                self.assertEqual(args, ["--audio-lang-list", "spa"])

    def test_sin_audio_en_el_original_no_avisa(self):
        r = self.prever(self.perfil(audio_list=[]), audio=[], subs=[])
        self.assertEqual((r["audio_in"], r["audio_out"], r["warnings"]), (0, [], []))

    def test_subtitulos_por_defecto_no_se_conservan(self):
        r = self.prever(self.perfil())
        self.assertEqual((r["subs_in"], r["subs_out"]), (2, []))

    def test_subtitulos_todos_y_quemado(self):
        r = self.prever(self.perfil(sub_behavior="all", sub_burn="first"))
        self.assertEqual([(t["lang"], t["how"]) for t in r["subs_out"]],
                         [("spa", "quemado"), ("eng", "copia")])

    def test_mp4_pierde_los_subtitulos_de_imagen(self):
        r = self.prever(self.perfil(format="av_mp4", sub_behavior="all"))
        self.assertEqual([t["lang"] for t in r["subs_out"]], ["spa"])
        self.assertTrue(any("MP4" in w for w in r["warnings"]))

    def test_ajustes_de_subtitulos_mandan_sobre_el_perfil(self):
        settings.update({"sub_langs": "eng"})      # perfil: ninguno
        r = self.prever(self.perfil())
        self.assertEqual([t["lang"] for t in r["subs_out"]], ["eng"])

    def test_ajustes_quitar_subtitulos(self):
        settings.update({"sub_mode": "none"})
        r = self.prever(self.perfil(sub_behavior="all"))
        self.assertEqual(r["subs_out"], [])

    def test_ajustes_todas_sin_idiomas(self):
        settings.update({"sub_mode": "all"})
        r = self.prever(self.perfil())
        self.assertEqual([t["lang"] for t in r["subs_out"]], ["spa", "eng"])

    def test_argumentos_de_subtitulos_para_handbrake(self):
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil()):
            self.assertEqual(jobs._sub_args("X"), [])                       # manda el perfil
            settings.update({"sub_langs": "es, eng", "sub_mode": ""})
            self.assertEqual(jobs._sub_args("X"),
                             ["--subtitle-lang-list", "spa,eng", "--all-subtitles"])
            settings.update({"sub_mode": "first"})
            self.assertEqual(jobs._sub_args("X"),
                             ["--subtitle-lang-list", "spa,eng", "--first-subtitle"])
            settings.update({"sub_langs": "", "sub_mode": "all"})
            self.assertEqual(jobs._sub_args("X"),
                             ["--subtitle-lang-list", "any", "--all-subtitles"])
            settings.update({"sub_mode": "none"})
            self.assertEqual(jobs._sub_args("X"), ["--subtitle", "none"])

    def test_el_comando_lleva_los_subtitulos(self):
        settings.update({"sub_langs": "spa"})
        job = {"rel": "Peliculas/a.mkv", "path": os.path.join(LIB, "Peliculas", "a.mkv"),
               "preset": PRESET, "preset_full": PRESET}
        with mock.patch.object(jobs, "_audio_plan", return_value=([], "")):
            cmd, _out, _note = jobs._build_cmd(job)
        self.assertIn("--subtitle-lang-list", cmd)
        self.assertEqual(cmd[cmd.index("--subtitle-lang-list") + 1], "spa")

    def test_modo_no_permitido_se_ignora(self):
        settings.update({"sub_mode": "raro"})
        self.assertEqual(settings.get("sub_mode"), "")

    def test_api_previsualiza_sin_encolar(self):
        from fastapi.testclient import TestClient
        from app.main import app
        path = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A")
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil(audio_list=[])), \
             mock.patch.object(jobs, "_audio_tracks", return_value=self.AUDIO), \
             mock.patch.object(jobs, "_sub_tracks", return_value=[]):
            r = TestClient(app).post("/api/jobs/preview", json={"paths": [path], "preset": PRESET})
        self.assertEqual(r.status_code, 200)
        item = r.json()["items"][0]
        self.assertEqual(item["name"], "a.mkv")
        self.assertIn("NO tendrá audio", item["warnings"][0])
        self.assertEqual(jobs.list_jobs(), [])             # no se ha encolado nada

    def test_comprueba_todos_y_agrupa_los_que_salen_igual(self):
        # antes solo se miraban los 10 primeros: el 25 podía quedarse sin audio
        rutas = [self.write(os.path.join(LIB, "Peliculas", f"m{i:02d}.mkv"), b"A")
                 for i in range(25)]
        for r in rutas:
            self.addCleanup(os.remove, r)
        sin_es = [{"n": 1, "lang": "eng", "channels": 2, "codec": "aac", "br": 128}]

        def pistas(path):
            return sin_es if path.endswith("m24.mkv") else self.AUDIO
        antes = settings.get("audio_fallback")
        self.addCleanup(settings.update, {"audio_fallback": antes})
        settings.update({"audio_langs": "", "audio_fallback": "none"})
        with mock.patch.object(jobs, "_preset_audio_cfg",
                               return_value=self.perfil(audio_behavior="none")), \
             mock.patch.object(jobs, "_audio_tracks", side_effect=pistas), \
             mock.patch.object(jobs, "_sub_tracks", return_value=[]):
            pv = jobs.preview_many(rutas, PRESET)
        self.assertEqual(len(pv["items"]), 25)
        self.assertEqual(pv["unchecked"], 0)
        claves = {}
        for it in pv["items"]:
            claves.setdefault(it["key"], []).append(it["name"])
        self.assertEqual(len(claves), 2)
        raro = [v for v in claves.values() if len(v) == 1][0]
        self.assertEqual(raro, ["m24.mkv"])
        it = next(i for i in pv["items"] if i["name"] == "m24.mkv")
        self.assertEqual(it["audio_out"], [])

    def test_la_clave_no_depende_del_fichero(self):
        a = {"name": "a.mkv", "audio_in": 3, "subs_in": 1,
             "audio_out": [{"lang": "spa", "codec": "ac3", "channels": 6, "how": "copia ac3"}],
             "subs_out": [{"lang": "spa", "codec": "subrip", "how": "copia"}], "warnings": []}
        b = dict(a, name="b.mkv", audio_in=2, subs_in=4)
        self.assertEqual(jobs.preview_key(a), jobs.preview_key(b))
        recodifica = [{"lang": "spa", "codec": "dts", "channels": 6, "how": "opus"}]
        self.assertEqual(jobs.preview_key(dict(a, audio_out=recodifica)),
                         jobs.preview_key(dict(b, audio_out=[dict(recodifica[0], codec="ac3")])))
        c = dict(a, subs_out=[])
        self.assertNotEqual(jobs.preview_key(a), jobs.preview_key(c))

    def test_pasado_el_maximo_por_peticion_lo_dice(self):
        rutas = [self.write(os.path.join(LIB, "Peliculas", f"n{i}.mkv"), b"A") for i in range(5)]
        for r in rutas:
            self.addCleanup(os.remove, r)
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil()), \
             mock.patch.object(jobs, "_audio_tracks", return_value=self.AUDIO), \
             mock.patch.object(jobs, "_sub_tracks", return_value=[]):
            pv = jobs.preview_many(rutas, PRESET, limit=3)
        self.assertEqual((len(pv["items"]), pv["unchecked"]), (3, 2))

    def test_los_mensajes_salen_en_el_idioma_de_la_peticion(self):
        # los hilos heredan el idioma del navegador (contextvar)
        self.addCleanup(settings.update, {"lang": settings.get("lang")})
        settings.update({"lang": ""})
        path = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A")
        jobs.set_request_lang("en-US")
        try:
            with mock.patch.object(jobs, "_preset_audio_cfg", return_value=self.perfil(audio_list=[])), \
                 mock.patch.object(jobs, "_audio_tracks", return_value=self.AUDIO), \
                 mock.patch.object(jobs, "_sub_tracks", return_value=[]):
                pv = jobs.preview_many([path], PRESET)
        finally:
            jobs.set_request_lang("")
        self.assertIn("NO audio", pv["items"][0]["warnings"][0])

    def test_lectura_de_pistas_en_cache_hasta_que_cambia_el_fichero(self):
        path = self.write(os.path.join(LIB, "Peliculas", "c.mkv"), b"A")
        self.addCleanup(os.remove, path)
        lect = mock.Mock(return_value=[{"n": 1, "lang": "spa"}])
        jobs._TRACKS_CACHE.clear()
        self.assertEqual(jobs._tracks_cached("a", path, lect), [{"n": 1, "lang": "spa"}])
        jobs._tracks_cached("a", path, lect)[0]["lang"] = "xxx"   # una copia: no ensucia
        self.assertEqual(jobs._tracks_cached("a", path, lect)[0]["lang"], "spa")
        self.assertEqual(lect.call_count, 1)
        with open(path, "ab") as f:
            f.write(b"B")
        jobs._tracks_cached("a", path, lect)
        self.assertEqual(lect.call_count, 2)


class TestPlex(Base):
    """Plex se vigila igual que Jellyfin: solo cuenta la transcodificación real."""

    SESIONES = {"MediaContainer": {"size": 3, "Metadata": [
        {"title": "Dune", "type": "movie", "viewOffset": 1000,
         "User": {"title": "ana"}, "Player": {"title": "Salón", "product": "Plex for LG", "state": "playing"},
         "TranscodeSession": {"videoDecision": "transcode", "audioDecision": "copy",
                              "videoCodec": "h264", "audioCodec": "eac3",
                              "transcodeHwEncoding": "vaapi"}},
        {"title": "Ep. 1", "grandparentTitle": "Serie", "type": "episode",
         "User": {"title": "luis"}, "Player": {"title": "Móvil", "state": "paused"},
         "TranscodeSession": {"videoDecision": "copy", "audioDecision": "transcode"}},
        {"title": "Directo", "type": "movie", "User": {"title": "eva"},
         "Player": {"title": "TV", "state": "playing"}},
    ]}}

    def respuesta(self, data):
        import io
        cuerpo = io.BytesIO(json.dumps(data).encode())
        cuerpo.__enter__ = lambda *a: cuerpo
        cuerpo.__exit__ = lambda *a: False
        return mock.patch("urllib.request.urlopen", return_value=cuerpo)

    def test_sin_configurar_no_consulta(self):
        self.assertIsNone(jobs.plex_sessions())
        self.assertEqual(jobs.media_names(), "Jellyfin")

    def test_lee_las_sesiones(self):
        settings.update({"plex_url": "http://plex:32400/", "plex_token": "t"})
        with self.respuesta(self.SESIONES) as m:
            ses = jobs.plex_sessions()
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "http://plex:32400/status/sessions")
        self.assertEqual(req.get_header("X-plex-token"), "t")
        self.assertEqual([s["user"] for s in ses], ["ana", "luis", "eva"])
        self.assertTrue(ses[0]["video_transcode"])
        self.assertEqual(ses[0]["hw"], "vaapi")
        self.assertFalse(ses[1]["video_transcode"])
        self.assertTrue(ses[1]["audio_transcode"])
        self.assertTrue(ses[1]["paused"])
        self.assertFalse(ses[2]["transcoding"])          # direct play
        self.assertEqual(jobs.media_names(), "Plex")     # sin API de Jellyfin

    def test_una_transcodificacion_de_plex_pausa(self):
        settings.update({"plex_url": "http://plex:32400", "plex_token": "t"})
        with self.respuesta(self.SESIONES), \
             mock.patch.object(jobs, "jellyfin_transcoding", return_value=(False, None)):
            st = jobs._evaluate_jellyfin()
        self.assertTrue(st["busy"])
        self.assertIn("Plex: ana", st["why"])
        self.assertEqual(st["method"], "proc+plex")
        self.assertEqual(len(st["sessions"]), 3)

    def test_solo_audio_o_directo_no_pausa(self):
        settings.update({"plex_url": "http://plex:32400", "plex_token": "t",
                         "jellyfin_pause_audio": False})
        data = {"MediaContainer": {"Metadata": self.SESIONES["MediaContainer"]["Metadata"][1:]}}
        with self.respuesta(data), \
             mock.patch.object(jobs, "jellyfin_transcoding", return_value=(False, None)):
            st = jobs._evaluate_jellyfin()
        self.assertFalse(st["busy"])

    def test_si_plex_falla_no_rompe_nada(self):
        settings.update({"plex_url": "http://plex:32400", "plex_token": "t"})
        with mock.patch("urllib.request.urlopen", side_effect=OSError("caído")):
            self.assertIsNone(jobs.plex_sessions())


class TestEmby(Base):
    """Emby se vigila igual que Jellyfin y Plex, por su propia API."""

    SESIONES = [
        {"UserName": "ana", "DeviceName": "Salón", "Client": "Emby for LG",
         "NowPlayingItem": {"Name": "Dune", "Type": "Movie"},
         "PlayState": {"PositionTicks": 10, "IsPaused": False, "PlayMethod": "Transcode"},
         "TranscodingInfo": {"IsVideoDirect": False, "IsAudioDirect": True, "VideoCodec": "h264",
                             "AudioCodec": "aac", "VideoEncoderIsHardware": True,
                             "VideoEncoderHwAccel": "VAAPI"}},
        {"UserName": "luis", "DeviceName": "Móvil", "NowPlayingItem": {"Name": "Ep. 1"},
         "TranscodingInfo": {"IsVideoDirect": True, "IsAudioDirect": False}},
        {"UserName": "eva", "DeviceName": "TV", "NowPlayingItem": {"Name": "Heat"}},
        {"UserName": "sin nada", "DeviceName": "Web"},
    ]

    def respuesta(self, data):
        import io
        cuerpo = io.BytesIO(json.dumps(data).encode())
        cuerpo.__enter__ = lambda *a: cuerpo
        cuerpo.__exit__ = lambda *a: False
        return mock.patch("urllib.request.urlopen", return_value=cuerpo)

    def sin_proc(self):
        return mock.patch.object(jobs, "jellyfin_transcoding", return_value=(False, None))

    def test_sin_configurar_no_consulta(self):
        with mock.patch("urllib.request.urlopen") as m:
            self.assertIsNone(jobs.emby_sessions())
        m.assert_not_called()

    def test_lee_las_sesiones(self):
        # con barra final o con el /emby puesto, la misma dirección
        for url in ("http://emby:8096", "http://emby:8096/", "http://emby:8096/emby/"):
            settings.update({"emby_url": url, "emby_key": "k"})
            with self.respuesta(self.SESIONES) as m:
                ses = jobs.emby_sessions()
            req = m.call_args[0][0]
            self.assertEqual(req.full_url, "http://emby:8096/emby/Sessions")
            self.assertEqual(req.get_header("X-emby-token"), "k")
        self.assertEqual([s["user"] for s in ses], ["ana", "luis", "eva"])
        self.assertEqual({s["server"] for s in ses}, {"Emby"})
        self.assertTrue(ses[0]["video_transcode"])
        self.assertEqual(ses[0]["hw"], "VAAPI")
        self.assertFalse(ses[1]["video_transcode"])
        self.assertTrue(ses[1]["audio_transcode"])
        self.assertFalse(ses[2]["transcoding"])

    def test_una_transcodificacion_de_emby_pausa(self):
        settings.update({"emby_url": "http://emby:8096", "emby_key": "k"})
        with self.respuesta(self.SESIONES), self.sin_proc():
            st = jobs._evaluate_jellyfin()
        self.assertTrue(st["busy"])
        self.assertIn("Emby: ana", st["why"])
        self.assertEqual(st["method"], "proc+emby")

    def test_solo_audio_pausa_si_se_pide(self):
        settings.update({"emby_url": "http://emby:8096", "emby_key": "k",
                         "jellyfin_pause_audio": False})
        self.addCleanup(settings.update, {"jellyfin_pause_audio": False})
        with self.respuesta(self.SESIONES[1:]), self.sin_proc():
            self.assertFalse(jobs._evaluate_jellyfin()["busy"])
        settings.update({"jellyfin_pause_audio": True})
        with self.respuesta(self.SESIONES[1:]), self.sin_proc():
            self.assertTrue(jobs._evaluate_jellyfin()["busy"])

    def test_si_emby_falla_no_rompe_nada(self):
        settings.update({"emby_url": "http://emby:8096", "emby_key": "k"})
        with mock.patch("urllib.request.urlopen", side_effect=OSError("caído")), self.sin_proc():
            st = jobs._evaluate_jellyfin()
        self.assertEqual((st["busy"], st["method"]), (False, "proc"))

    def test_pregunta_a_los_tres_a_la_vez(self):
        import threading
        # cada consulta espera a las otras dos: en serie, la barrera caducaría
        juntas = threading.Barrier(3, timeout=5)

        def servidor(usuario, video):
            def sesiones():
                juntas.wait()
                return [{"user": usuario, "device": "TV", "title": "X", "server": usuario,
                         "video_transcode": video, "audio_transcode": False}]
            return sesiones
        with mock.patch.object(jobs, "jellyfin_sessions", servidor("Jellyfin", False)), \
             mock.patch.object(jobs, "emby_sessions", servidor("Emby", False)), \
             mock.patch.object(jobs, "plex_sessions", servidor("Plex", True)):
            st = jobs._evaluate_jellyfin()
        self.assertEqual([s["user"] for s in st["sessions"]], ["Jellyfin", "Emby", "Plex"])
        self.assertEqual((st["busy"], st["method"]), (True, "api+emby+plex"))
        self.assertIn("Plex: ", st["why"])

    def test_nombres_de_los_servidores_vigilados(self):
        emby = {"emby_url": "http://emby:8096", "emby_key": "k"}
        settings.update(emby)
        self.assertEqual(jobs.media_names(), "Emby")
        settings.update({"plex_url": "http://plex", "plex_token": "t"})
        self.assertEqual(jobs.media_names(), "Emby/Plex")
        settings.update({"jellyfin_url": "http://jf", "jellyfin_key": "k"})
        self.assertEqual(jobs.media_names(), "Jellyfin/Emby/Plex")


class TestRefrescoMultimedia(Base):
    """Tras sustituir se pide a Jellyfin/Plex que reescaneen solo esa carpeta."""

    def respuestas(self, *cuerpos):
        import io
        lista = []
        for c in cuerpos:
            b = io.BytesIO(json.dumps(c).encode())
            b.__enter__ = lambda *a, b=b: b
            b.__exit__ = lambda *a: False
            lista.append(b)
        return mock.patch("urllib.request.urlopen", side_effect=lista)

    def test_sin_configurar_no_hace_nada(self):
        with mock.patch("urllib.request.urlopen") as m:
            res = jobs.media_refresh(["Peliculas/a.mkv"])
        self.assertEqual(res, {"jellyfin": (None, "sin API"), "plex": (None, "sin API")})
        m.assert_not_called()

    def test_desactivado_no_hace_nada(self):
        settings.update({"media_refresh": False, "jellyfin_url": "http://jf", "jellyfin_key": "k"})
        with mock.patch("urllib.request.urlopen") as m:
            self.assertEqual(jobs.media_refresh(["Peliculas/a.mkv"]), {})
        m.assert_not_called()

    def test_jellyfin_recibe_la_carpeta_con_su_ruta(self):
        settings.update({"jellyfin_url": "http://jf:8096", "jellyfin_key": "k",
                         "jellyfin_path": "/data/media/"})
        with self.respuestas({}) as m:
            ok, detalle = jobs.jellyfin_refresh(["Peliculas/2001/a.mkv", "Peliculas/2001/b.mkv"])
        self.assertTrue(ok, detalle)
        req = m.call_args[0][0]
        self.assertEqual(req.full_url, "http://jf:8096/Library/Media/Updated")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(json.loads(req.data),
                         {"Updates": [{"Path": "/data/media/Peliculas/2001", "UpdateType": "Modified"}]})

    def test_sin_ruta_propia_usa_la_de_aqui(self):
        self.assertEqual(jobs._media_dir("", "Peliculas/a.mkv"), f"{LIB}/Peliculas")
        self.assertEqual(jobs._media_dir("/x", "a.mkv"), "/x")

    def test_plex_escanea_la_carpeta_en_su_seccion(self):
        settings.update({"plex_url": "http://plex:32400", "plex_token": "t",
                         "plex_path": "/media"})
        secciones = {"MediaContainer": {"Directory": [
            {"key": "1", "Location": [{"path": "/media/Series"}]},
            {"key": "2", "Location": [{"path": "/media/Peliculas"}]},
        ]}}
        with self.respuestas(secciones, {}) as m:
            ok, detalle = jobs.plex_refresh(["Peliculas/Dune (2021)/Dune.mkv"])
        self.assertTrue(ok, detalle)
        url = m.call_args_list[1][0][0].full_url
        self.assertEqual(url, "http://plex:32400/library/sections/2/refresh"
                              "?path=%2Fmedia%2FPeliculas%2FDune+%282021%29")

    def test_plex_sin_seccion_lo_dice(self):
        settings.update({"plex_url": "http://plex:32400", "plex_token": "t", "plex_path": "/otra"})
        secciones = {"MediaContainer": {"Directory": [{"key": "1", "Location": [{"path": "/media"}]}]}}
        with self.respuestas(secciones):
            ok, detalle = jobs.plex_refresh(["Peliculas/a.mkv"])
        self.assertFalse(ok)
        self.assertIn("ninguna sección", detalle)

    def test_un_servidor_caido_no_rompe_nada(self):
        settings.update({"jellyfin_url": "http://jf", "jellyfin_key": "k"})
        with mock.patch("urllib.request.urlopen", side_effect=OSError("caído")):
            res = jobs.media_refresh(["Peliculas/a.mkv"])
        self.assertFalse(res["jellyfin"][0])


class TestPausaJellyfinRemota(Base):
    """Los encodes de otras máquinas se pausan sin tocar el agente."""

    def setUp(self):
        super().setUp()
        ahora = time.time()
        self.remoto = self.add_job("remoto.mkv", status="running", worker="pcsamuel",
                                   started=ahora - 600)
        self.local = self.add_job("aqui.mkv", status="running", worker="local",
                                  started=ahora - 600)

    def test_pausa_solo_las_remotas_y_avisa_una_vez(self):
        avisos = jobs._jellyfin_auto(self.conn, True, "Ana ve «X»", "suspend")
        self.assertEqual(len(avisos), 1)
        self.assertIn("pcsamuel", avisos[0])
        r = self.job(self.remoto)
        self.assertEqual(r["pause_requested"], 1)
        self.assertEqual(r["pause_auto"], 1)
        self.assertEqual(r["pause_manual"], 0)
        self.assertIsNotNone(r["pause_since"])
        self.assertIn("Jellyfin transcodificando", r["message"])
        # la de este servidor la congela _pause_monitor, no esta bandera
        self.assertFalse(self.job(self.local)["pause_requested"])
        # no repite el aviso en cada vuelta
        self.assertEqual(jobs._jellyfin_auto(self.conn, True, "x", "suspend"), [])

    def test_reanuda_y_cuenta_la_pausa(self):
        jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        self.conn.execute("UPDATE jobs SET pause_since = ? WHERE id = ?",
                          (time.time() - 120, self.remoto))
        self.conn.commit()
        avisos = jobs._jellyfin_auto(self.conn, False, None, "suspend")
        self.assertEqual(len(avisos), 1)
        r = self.job(self.remoto)
        self.assertEqual(r["pause_requested"], 0)
        self.assertEqual(r["pause_auto"], 0)
        self.assertIsNone(r["pause_since"])
        self.assertGreaterEqual(r["paused_sec"], 120)

    def test_la_pausa_manual_no_se_reanuda_sola(self):
        jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        # el usuario pulsa Pausar mientras dura la de Jellyfin
        self.conn.execute("UPDATE jobs SET pause_manual = 1 WHERE id = ?", (self.remoto,))
        self.conn.commit()
        jobs._jellyfin_auto(self.conn, False, None, "suspend")
        r = self.job(self.remoto)
        self.assertEqual(r["pause_requested"], 1)     # sigue en pausa
        self.assertIsNotNone(r["pause_since"])        # no se cerró la pausa

    def test_modo_requeue_marca_la_cancelacion(self):
        jobs._jellyfin_auto(self.conn, True, "x", "requeue")
        r = self.job(self.remoto)
        self.assertEqual(r["cancel_requested"], 1)
        self.assertEqual(r["requeue_after_jf"], 1)
        self.assertEqual(r["pause_requested"], 0)
        self.assertEqual(jobs._jellyfin_auto(self.conn, True, "x", "requeue"), [])
        self.assertFalse(self.job(self.local)["cancel_requested"])

    def test_claim_no_entrega_nada_mientras_transcodifica(self):
        self.add_job("esperando.mkv", status="queued", worker="pcsamuel")
        with mock.patch.object(jobs, "jf_pause", return_value=True), \
             mock.patch.object(jobs, "jellyfin_state",
                               return_value={"busy": True, "why": "x"}):
            self.assertIsNone(jobs.claim("pcsamuel"))
        with mock.patch.object(jobs, "jf_pause", return_value=True), \
             mock.patch.object(jobs, "jellyfin_state",
                               return_value={"busy": False, "why": None}), \
             mock.patch.object(jobs, "_build_cmd",
                               return_value=(["true"], "/tmp/salida.mkv", "")):
            self.assertIsNotNone(jobs.claim("pcsamuel"))

    def test_solo_se_pausan_las_maquinas_elegidas(self):
        otro = self.add_job("otro.mkv", status="running", worker="nas",
                            started=time.time() - 600)
        settings.update({"pause_nodes": "nas"})
        avisos = jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        self.assertEqual(len(avisos), 1)
        self.assertIn("nas", avisos[0])
        self.assertEqual(self.job(otro)["pause_requested"], 1)
        self.assertFalse(self.job(self.remoto)["pause_requested"])   # sigue convirtiendo

    def test_quitar_una_maquina_de_la_lista_la_reanuda(self):
        jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        self.assertEqual(self.job(self.remoto)["pause_requested"], 1)
        settings.update({"pause_nodes": "nas"})
        jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        self.assertEqual(self.job(self.remoto)["pause_requested"], 0)

    def test_claim_entrega_a_las_maquinas_no_elegidas(self):
        self.add_job("esperando.mkv", status="queued", worker="pcsamuel")
        settings.update({"pause_nodes": "nas, local"})
        self.assertTrue(jobs.pause_hits("local"))
        self.assertTrue(jobs.pause_hits("nas"))
        self.assertFalse(jobs.pause_hits("pcsamuel"))
        with mock.patch.object(jobs, "jf_pause", return_value=True), \
             mock.patch.object(jobs, "jellyfin_state",
                               return_value={"busy": True, "why": "x"}), \
             mock.patch.object(jobs, "_build_cmd",
                               return_value=(["true"], "/tmp/salida.mkv", "")):
            self.assertIsNotNone(jobs.claim("pcsamuel"))

    def test_sin_lista_se_pausan_todas(self):
        self.assertEqual(jobs.pause_nodes(), [])
        self.assertTrue(jobs.pause_hits("cualquiera"))
        self.assertTrue(jobs.pause_hits(None))         # None = este servidor

    def test_los_segundos_en_pausa_se_suman(self):
        self.assertEqual(jobs._sum_paused({"paused_sec": 30, "pause_since": None}), 30)
        self.assertAlmostEqual(
            jobs._sum_paused({"paused_sec": 30, "pause_since": 100}, now=160), 90)


class TestEditarPerfil(Base):
    """Cambiar CRF y velocidad de un perfil sin tocar el presets.json de la GUI."""

    def setUp(self):
        super().setUp()
        jobs._clear_imported()          # cada prueba parte sin importados

    def tearDown(self):
        jobs._clear_imported()
        super().tearDown()

    def preset(self, full):
        for p in jobs.load_presets():
            if p["full"] == full:
                return p
        return None

    def test_editar_uno_de_la_gui_crea_copia(self):
        res, err = jobs.edit_preset("AV1 Prueba", quality=28, speed="6")
        self.assertIsNone(err)
        self.assertEqual(res["full"], "Importados/AV1 Prueba (editado)")
        copia = self.preset("Importados/AV1 Prueba (editado)")
        self.assertEqual(copia["quality"], 28)
        self.assertEqual(copia["speed"], "6")
        self.assertTrue(copia["imported"])
        # el original no se toca
        self.assertEqual(self.preset("AV1 Prueba")["quality"], 30)

    def test_editar_un_importado_no_duplica(self):
        jobs.edit_preset("AV1 Prueba", quality=28, speed="6")
        res, err = jobs.edit_preset("Importados/AV1 Prueba (editado)", quality=26)
        self.assertIsNone(err)
        self.assertEqual(res["full"], "Importados/AV1 Prueba (editado)")
        copia = self.preset("Importados/AV1 Prueba (editado)")
        self.assertEqual(copia["quality"], 26)
        self.assertEqual(copia["speed"], "6")          # la velocidad se conserva
        nombres = [p["name"] for p in jobs.load_presets()]
        self.assertEqual(nombres.count("AV1 Prueba (editado)"), 1)

    def test_velocidad_invalida_para_el_codificador(self):
        _, err = jobs.edit_preset("AV1 Prueba", speed="ultrafast")  # SVT-AV1: 0-13
        self.assertIn("velocidad", err)
        self.assertFalse([p for p in jobs.load_presets() if p["imported"]])
        # x265 sí admite nombres
        res, err = jobs.edit_preset("H265 Prueba", speed="slow")
        self.assertIsNone(err)
        self.assertEqual(res["speed"], "slow")

    def test_crf_fuera_de_rango(self):
        _, err = jobs.edit_preset("AV1 Prueba", quality=80)
        self.assertIn("63", err)

    def test_rango_de_crf_por_codificador(self):
        self.assertEqual(jobs.quality_range("svt_av1_10bit"), (0.0, 63.0))
        self.assertEqual(jobs.quality_range("x265"), (0.0, 51.0))
        self.assertEqual(jobs.quality_range("h264_nvenc"), (0.0, 51.0))
        self.assertEqual(jobs.quality_range("vp9"), (0.0, 63.0))
        # x265 no llega a 60; SVT-AV1 sí
        _, err = jobs.edit_preset("H265 Prueba", quality=60)
        self.assertIn("51", err)
        res, err = jobs.edit_preset("AV1 Prueba", quality=60)
        self.assertIsNone(err)
        self.assertEqual(res["quality"], 60)
        # negativos, decimales fuera de rango, texto y NaN se rechazan
        for malo in (-1, 63.5, "abc", "nan", float("inf")):
            _, err = jobs.edit_preset("AV1 Prueba", quality=malo)
            self.assertIsNotNone(err, f"aceptó {malo!r}")
        # y con coma decimal se acepta lo válido
        res, err = jobs.edit_preset("AV1 Prueba", quality="34,5")
        self.assertIsNone(err)
        self.assertEqual(res["quality"], 34.5)

    def test_perfil_inexistente(self):
        _, err = jobs.edit_preset("No Existe", quality=30)
        self.assertIn("no existe", err)

    def test_no_se_puede_llamar_igual_que_uno_de_la_gui(self):
        res, err = jobs.edit_preset("H265 Prueba", quality=22, name="AV1 Prueba")
        self.assertIsNone(err)
        self.assertNotEqual(res["name"], "AV1 Prueba")

    def _stat(self, preset_full, job_id):
        self.conn.execute(
            "INSERT INTO stats (job_id, preset_full, preset_name, src, target, in_size,"
            " out_size, duration, seconds, finished, width, height, fps, label)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, preset_full, "x", "h264", "av1", 1000, 550, 60.0, 30.0,
             time.time(), 1920, 1080, 24.0, "1080p"))
        self.conn.commit()

    def test_dice_cuantas_muestras_habia_para_poder_preguntar(self):
        jobs.edit_preset("AV1 Prueba", quality=30)        # crea la copia
        self._stat("Importados/AV1 Prueba (editado)", 1)
        res, err = jobs.edit_preset("Importados/AV1 Prueba (editado)", quality=28)
        self.assertIsNone(err)
        self.assertEqual(res["samples"], 1)               # medidas de antes del cambio
        # una copia nueva de la GUI no arrastra medidas
        res, _ = jobs.edit_preset("H265 Prueba", quality=22)
        self.assertEqual(res["samples"], 0)

    def test_borrar_muestras_solo_de_ese_perfil(self):
        self._stat("My Presets/AV1 Prueba", 1)
        self._stat("Importados/Otro", 2)
        self.assertEqual(jobs.clear_preset_stats("My Presets/AV1 Prueba"), 1)
        self.assertEqual(jobs.count_preset_stats("My Presets/AV1 Prueba"), 0)
        self.assertEqual(jobs.count_preset_stats("Importados/Otro"), 1)
        self.assertEqual(jobs.clear_preset_stats(""), 0)


AYUDA_HB = """
   -e, --encoder <string>  Select video encoder:
                               svt_av1
                               svt_av1_10bit
                               x264
                               x265
                               qsv_h265
                               VP9
       --encoder-preset <string>
"""


class TestRutasFueraDeLaBiblioteca(Base):
    """Una ruta con «..» que empieza por /media no puede salirse de la biblioteca."""

    MALAS = ["{lib}/../../../../etc/passwd", "{lib}/Peliculas/../../fuera.mkv", "{lib}/..",
             "{lib}", "/etc/passwd", "{lib}x/peli.mkv", "{lib}/a\0b.mkv"]

    def test_library_path(self):
        for mala in self.MALAS:
            with self.subTest(ruta=mala):
                self.assertIsNone(jobs.library_path(mala.format(lib=LIB)))
        self.assertEqual(jobs.library_path(f"{LIB}/Peliculas/./a.mkv"), f"{LIB}/Peliculas/a.mkv")
        self.assertEqual(jobs.library_path(f"{LIB}/Series/x/../a.mkv"), f"{LIB}/Series/a.mkv")

    def test_no_se_encolan(self):
        ids, _ = jobs.enqueue([m.format(lib=LIB) for m in self.MALAS], PRESET)
        self.assertEqual(ids, [])
        self.assertEqual(jobs.list_jobs(), [])

    def test_se_encola_la_ruta_normalizada(self):
        ids, _ = jobs.enqueue([f"{LIB}/Peliculas/./x/../a.mkv"], PRESET)
        self.assertEqual(jobs.get_job(ids[0])["path"], f"{LIB}/Peliculas/a.mkv")

    def test_un_trabajo_con_ruta_mala_ya_en_la_base_no_escribe_fuera(self):
        # segunda barrera: si una ruta así llegó a la base (de antes del arreglo)
        jid = self.add_job("x.mkv", status="done", path=f"{LIB}/../../etc/passwd",
                           rel="../../etc/passwd", verify_ok=1,
                           out_path=self.write(os.path.join(OUT, "x.mkv"), b"B"))
        with self.assertRaises(ValueError):
            jobs._unique_output("../../etc/passwd", ".mkv")
        items, errors = jobs.validate_replace([jid])
        self.assertEqual(items, [])
        self.assertIn("fuera de la biblioteca", errors[0]["error"])
        self.conn.execute("UPDATE jobs SET replaced = 1 WHERE id = ?", (jid,))
        self.conn.commit()
        settings.update({"keep_originals": True})
        ok, err = jobs.undo_replace(jid)
        self.assertFalse(ok)
        self.assertIn("fuera de la biblioteca", err)


class TestCodificadoresPorMaquina(Base):
    """Cada máquina dice qué codificadores tiene y la app no le da lo que no puede hacer."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(jobs, "local_encoders", return_value=["svt_av1", "x264", "x265"])
        p.start()
        self.addCleanup(p.stop)
        self.conn.execute("DELETE FROM workers")       # cada prueba con sus máquinas
        self.conn.commit()

    def test_lee_la_ayuda_de_handbrake(self):
        self.assertEqual(jobs.parse_encoders(AYUDA_HB),
                         ["svt_av1", "svt_av1_10bit", "x264", "x265", "qsv_h265", "vp9"])
        self.assertIsNone(jobs.parse_encoders("HandBrake 1.9.2\n"))

    def test_guarda_los_de_cada_agente(self):
        jobs.touch_worker("pc-salon", encoders=["X265", "qsv_h265"])
        self.assertEqual(jobs.machine_encoders("pc-salon"), ["qsv_h265", "x265"])
        jobs.touch_worker("pc-salon")                     # un latido sin la lista no la borra
        self.assertEqual(jobs.machine_encoders("pc-salon"), ["qsv_h265", "x265"])
        jobs.touch_worker("viejo", version="2")           # agente antiguo: no se sabe
        self.assertIsNone(jobs.machine_encoders("viejo"))
        self.assertEqual(jobs.machines_with("x265"), ["local", "pc-salon"])

    def test_problema_con_un_perfil_que_la_maquina_no_puede(self):
        jobs.touch_worker("pc-salon", encoders=["svt_av1", "x265"])
        jobs.touch_worker("nas", encoders=["x264"])
        jobs.touch_worker("viejo", version="2")
        self.assertIsNone(jobs.encoder_problem("pc-salon", PRESET))       # svt_av1: sí
        problema = jobs.encoder_problem("nas", PRESET)
        self.assertIn("nas no tiene el codificador svt_av1", problema)
        self.assertIn("este servidor, pc-salon", problema)
        self.assertIsNone(jobs.encoder_problem("viejo", PRESET))          # desconocido: se intenta

    def test_no_deja_encolar_ni_cambiar_a_una_maquina_que_no_puede(self):
        jobs.touch_worker("nas", encoders=["x264"])
        path = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A")
        with self.assertRaises(ValueError) as e:
            jobs.enqueue([path], PRESET, "nas")
        self.assertIn("svt_av1", str(e.exception))
        jid = self.add_job("b.mkv", preset_full=PRESET)    # en cola en este servidor
        ok, err = jobs.set_job_worker(jid, "nas")
        self.assertFalse(ok)
        self.assertIn("nas no tiene", err)

    def test_el_reparto_se_salta_lo_que_no_puede_y_explica_por_que(self):
        jobs.touch_worker("nas", encoders=["x265"])
        imposible = self.add_job("av1.mkv", worker="nas", preset_full=PRESET)  # svt_av1
        posible = self.add_job("h265.mkv", worker="nas", preset="H265 Prueba",
                               preset_full="H265 Prueba")
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")):
            res = jobs.claim("nas")
        self.assertEqual(res["job_id"], posible)
        self.assertEqual(self.job(imposible)["status"], "queued")
        self.assertIn("no tiene el codificador svt_av1", self.job(imposible)["message"])
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")):
            self.assertIsNone(jobs.claim("nas"))            # el otro sigue esperando

    def test_previsualizacion_avisa_de_la_maquina(self):
        jobs.touch_worker("nas", encoders=["x264"])
        path = self.write(os.path.join(LIB, "Peliculas", "a.mkv"), b"A")
        with mock.patch.object(jobs, "preview_tracks", return_value={"audio_out": []}):
            pv = jobs.preview_many([path], PRESET, worker="nas")
        self.assertIn("nas no tiene", pv["machine_problem"])

    def test_probar_en_un_servidor_sin_el_codificador_lo_dice(self):
        jobs.touch_worker("pc-salon", encoders=["qsv_h265"])
        with mock.patch.object(jobs, "build_preset", return_value=({"VideoEncoder": "qsv_h265", "PresetName": "x"}, None)), \
             mock.patch("subprocess.run") as run:
            r = jobs.test_preset("AV1 Prueba", {})
        run.assert_not_called()
        self.assertFalse(r["ok"])
        self.assertIn("pc-salon", r["detail"])


class TestCrearPerfil(Base):
    """Crear perfiles desde la web: se parte de uno que funciona y se cambia lo pedido."""

    CAMPOS = {"name": "Mi AV1", "encoder": "svt_av1", "ten_bit": True, "quality": 32,
              "speed": "6", "resolution": "1080", "format": "av_mkv",
              "audio_langs": "spa, en", "audio_tracks": "first", "audio_encoder": "copy",
              "audio_fallback": "opus", "audio_bitrate": 128, "audio_mixdown": "stereo",
              "sub_langs": "spa", "sub_tracks": "all", "sub_burn": "foreign"}

    def setUp(self):
        super().setUp()
        jobs._clear_imported()

    def tearDown(self):
        jobs._clear_imported()
        super().tearDown()

    def campos(self, **cambios):
        c = dict(self.CAMPOS)
        c.update(cambios)
        return c

    def test_construye_el_perfil_de_handbrake(self):
        p, err = jobs.build_preset("AV1 Prueba", self.campos())
        self.assertIsNone(err)
        self.assertEqual(p["PresetName"], "Mi AV1")
        self.assertEqual(p["VideoEncoder"], "svt_av1_10bit")
        self.assertEqual((p["VideoQualityType"], p["VideoQualitySlider"], p["VideoPreset"]), (2, 32.0, "6"))
        self.assertEqual((p["PictureWidth"], p["PictureHeight"]), (1920, 1080))
        self.assertFalse(p["PictureAllowUpscaling"])
        self.assertEqual(p["AudioLanguageList"], ["spa", "eng"])     # «en» → eng
        self.assertEqual(p["AudioList"][0]["AudioEncoder"], "copy")
        self.assertEqual(p["AudioEncoderFallback"], "opus")
        self.assertIn("copy:truehd", p["AudioCopyMask"])
        self.assertEqual((p["SubtitleLanguageList"], p["SubtitleTrackSelectionBehavior"],
                          p["SubtitleBurnBehavior"]), (["spa"], "all", "foreign"))

    def test_modos_de_audio_propios_del_perfil(self):
        import json
        for modo, behavior in (("first", "first"), ("first_small", "first"),
                               ("first_big", "first"), ("all", "all")):
            with self.subTest(modo=modo):
                p, err = jobs.build_preset("AV1 Prueba", self.campos(audio_tracks=modo))
                self.assertIsNone(err)
                self.assertEqual(p["AudioTrackSelectionMode"], modo)
                self.assertEqual(p["AudioTrackSelectionBehavior"], behavior)
        res, err = jobs.create_preset("AV1 Prueba", self.campos(name="Audio Ligero", audio_tracks="first_small"))
        self.assertIsNone(err)
        guardado = next(x for x in jobs.load_presets() if x["full"] == res["full"])
        self.assertEqual(guardado["audio_tracks"], "first_small")
        self.assertTrue(guardado["audio_tracks_explicit"])
        # HandBrake nunca ve la clave propia
        with open(jobs.presets_path(), encoding="utf-8") as fh:
            self.assertNotIn("AudioTrackSelectionMode", fh.read())
        self.assertEqual(jobs._preset_node(res["full"])["AudioTrackSelectionMode"], "first_small")

    def test_hereda_lo_que_no_se_toca(self):
        p, err = jobs.build_preset("AV1 Prueba", {"name": "Solo nombre", "audio_encoder": "av_aac",
                                                  "audio_bitrate": 160})
        self.assertIsNone(err)
        self.assertEqual((p["VideoEncoder"], p["VideoQualitySlider"]), ("svt_av1", 30))
        self.assertEqual(p["FileFormat"], "av_mkv")

    def test_cambiar_de_familia_limpia_lo_que_no_vale(self):
        p, err = jobs.build_preset("AV1 Prueba", {"name": "x", "encoder": "x265", "quality": 22,
                                                  "audio_encoder": "opus", "audio_bitrate": 128})
        self.assertIsNone(err)
        self.assertEqual(p["VideoEncoder"], "x265")
        self.assertEqual((p["VideoProfile"], p["VideoLevel"], p["VideoTune"]), ("auto", "auto", ""))
        self.assertIn(p["VideoPreset"], jobs.speed_choices("x265"))   # no el «6» de SVT

    def test_mp4_no_intenta_copiar_truehd_ni_dts(self):
        p, _ = jobs.build_preset("AV1 Prueba", self.campos(format="av_mp4"))
        self.assertNotIn("copy:truehd", p["AudioCopyMask"])
        self.assertNotIn("copy:dts", p["AudioCopyMask"])

    def test_rechaza_lo_que_haria_fallar_o_perder_audio(self):
        casos = [
            ({"name": ""}, "nombre"),
            ({"encoder": "loquesea"}, "codificador"),
            ({"encoder": "x264", "ten_bit": True}, "10 bits"),
            ({"quality": 80}, "va de 0 a 63"),
            ({"speed": "veryslow"}, "velocidad"),
            ({"audio_fallback": "none"}, "reserva"),
            ({"audio_encoder": "av_aac", "audio_bitrate": 5}, "bitrate"),
            ({"audio_langs": "español"}, "idioma"),
            ({"resolution": "999"}, "resolución"),
        ]
        for cambios, texto in casos:
            with self.subTest(cambios=cambios):
                p, err = jobs.build_preset("AV1 Prueba", self.campos(**cambios))
                self.assertIsNone(p)
                self.assertIn(texto, err)

    def test_un_base_sin_audio_no_pasa_si_no_se_arregla(self):
        # el perfil de prueba no tiene AudioList: copiarlo tal cual dejaría sin audio
        p, err = jobs.build_preset("AV1 Prueba", {"name": "Sin tocar audio"})
        self.assertIsNone(p)
        self.assertIn("códec de audio", err)

    def test_crear_lo_guarda_en_importados(self):
        res, err = jobs.create_preset("AV1 Prueba", self.campos())
        self.assertIsNone(err)
        self.assertEqual(res["full"], "Importados/Mi AV1")
        p = next(x for x in jobs.load_presets() if x["full"] == "Importados/Mi AV1")
        self.assertEqual(p["encoder"], "svt_av1_10bit")
        self.assertEqual(p["audio_langs"], ["spa", "eng"])
        # el de la GUI no cambia
        gui = next(x for x in jobs.load_presets() if x["full"] == "AV1 Prueba")
        self.assertEqual(gui["quality"], 30)

    def test_no_pisa_otro_perfil_sin_permiso(self):
        jobs.create_preset("AV1 Prueba", self.campos())
        res, err = jobs.create_preset("AV1 Prueba", self.campos(quality=40))
        self.assertIsNone(res)
        self.assertIn("ya hay", err)
        res, err = jobs.create_preset("AV1 Prueba", self.campos(quality=40, overwrite=True))
        self.assertIsNone(err)
        res, err = jobs.create_preset("AV1 Prueba", self.campos(name="H265 Prueba"))
        self.assertIn("HandBrake", err)

    def test_editar_perfil_importado_lo_sustituye_en_su_sitio(self):
        jobs.create_preset("AV1 Prueba", self.campos())
        res, err = jobs.replace_preset("Importados/Mi AV1",
                                       self.campos(name="Mi AV1 v2", quality=26))
        self.assertIsNone(err)
        self.assertTrue(res["replaced"])
        self.assertEqual(res["full"], "Importados/Mi AV1 v2")
        nombres = [p["name"] for p in jobs.load_presets()]
        self.assertNotIn("Mi AV1", nombres)
        self.assertIn("Mi AV1 v2", nombres)
        nuevo = next(p for p in jobs.load_presets() if p["full"] == res["full"])
        self.assertEqual(nuevo["quality"], 26)

    def test_editar_perfil_renombrado_actualiza_la_cola(self):
        jobs.create_preset("AV1 Prueba", self.campos())
        jid = self.add_job("x.mkv", status="queued", preset="Mi AV1",
                           preset_full="Importados/Mi AV1")
        res, err = jobs.replace_preset("Importados/Mi AV1",
                                       self.campos(name="Mi AV1 v2"))
        self.assertIsNone(err)
        j = self.job(jid)
        self.assertEqual(j["preset"], "Mi AV1 v2")
        self.assertEqual(j["preset_full"], "Importados/Mi AV1 v2")

    def test_editar_un_perfil_de_la_gui_crea_copia_editado(self):
        res, err = jobs.replace_preset("AV1 Prueba", self.campos(name=""))
        self.assertIsNone(err)
        self.assertFalse(res["replaced"])
        self.assertEqual(res["full"], "Importados/AV1 Prueba (editado)")
        # el de la GUI no cambia
        gui = next(p for p in jobs.load_presets() if p["full"] == "AV1 Prueba")
        self.assertEqual(gui["quality"], 30)

    def test_editar_no_choca_con_otro_importado(self):
        jobs.create_preset("AV1 Prueba", self.campos(name="Otro"))
        jobs.create_preset("AV1 Prueba", self.campos())
        _, err = jobs.replace_preset("Importados/Mi AV1", self.campos(name="Otro"))
        self.assertIn("ya hay", err)
        self.assertIn("Mi AV1", [p["name"] for p in jobs.load_presets()])

    def test_api_editar_perfil(self):
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        c.post("/api/presets/create", json={"base": "AV1 Prueba", "fields": self.campos()})
        r = c.post("/api/presets/update", json={"full": "Importados/Mi AV1",
                                                "fields": self.campos(quality=28)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["replaced"])
        r = c.post("/api/presets/update", json={"full": "No/Existe",
                                                "fields": self.campos()})
        self.assertEqual(r.status_code, 400)

    def test_probar_sin_handbrake_lo_dice(self):
        with mock.patch.object(jobs, "HANDBRAKE", "/no/existe/HandBrakeCLI"):
            r = jobs.test_preset("AV1 Prueba", self.campos())
        if "ffmpeg" in r["detail"]:
            self.skipTest("sin ffmpeg en esta máquina")
        self.assertFalse(r["ok"])
        self.assertIn("HandBrakeCLI", r["detail"])

    def test_probar_sin_ffmpeg_lo_dice(self):
        # el runner de GitHub no trae ffmpeg: antes reventaba con FileNotFoundError
        with mock.patch.object(jobs.subprocess, "run", side_effect=FileNotFoundError("ffmpeg")):
            r = jobs.test_preset("AV1 Prueba", self.campos())
        self.assertFalse(r["ok"])
        self.assertIn("ffmpeg", r["detail"])

    def test_probar_un_perfil_invalido_no_lanza_nada(self):
        with mock.patch("subprocess.run") as run:
            r = jobs.test_preset("AV1 Prueba", self.campos(quality=99))
        run.assert_not_called()
        self.assertFalse(r["ok"])

    def test_api(self):
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        opts = c.get("/api/presets/creator").json()
        self.assertIn("svt_av1", [e["encoder"] for e in opts["encoders"]])
        r = c.post("/api/presets/create", json={"base": "AV1 Prueba", "fields": self.campos()})
        self.assertEqual(r.status_code, 200, r.text)
        r = c.post("/api/presets/create", json={"base": "AV1 Prueba", "fields": self.campos(audio_fallback="none")})
        self.assertEqual(r.status_code, 400)


class TestCodecDelPerfil(Base):
    """El codec de salida se saca del codificador del perfil, no de su nombre."""

    def test_target_sale_del_codificador(self):
        # un perfil de GPU llamado «prueba grafica» no dice su codec en el nombre
        with mock.patch.object(jobs, "load_presets", return_value=[
                {"full": "Importados/prueba grafica", "encoder": "nvenc_av1"}]):
            self.assertEqual(jobs._preset_target("Importados/prueba grafica"), "av1")
        with mock.patch.object(jobs, "load_presets", return_value=[]):
            # sin el perfil a mano se sigue mirando el nombre (lo de siempre)
            self.assertIsNone(jobs._preset_target("prueba grafica"))
            self.assertEqual(jobs._preset_target("My Presets/AV1 Pelis"), "av1")


class TestAvisoConComprobaciones(Base):
    """El aviso de fin lleva la misma lista de comprobaciones que la web."""

    CHECKS = [
        {"key": "file", "label": "Fichero generado", "ok": True, "detail": "1,2 GB"},
        {"key": "probe", "label": "ffprobe", "ok": True, "detail": "cabecera legible"},
        {"key": "vstream", "label": "Pista de vídeo", "ok": True, "detail": "av1 1920x1080"},
        {"key": "codec", "label": "Codec esperado (av1)", "ok": True, "detail": "av1"},
        {"key": "duration", "label": "Duración", "ok": False, "detail": "45 min → 44 min"},
    ]

    def test_todas_las_lineas_y_el_recuento(self):
        jid = self.add_job("Peli.mkv", status="done", size=2048)
        txt = jobs._done_message(self.job(jid), 1024, False, self.CHECKS)
        self.assertIn("Conversión terminada, revisar", txt)
        self.assertIn("· revisar (4/5)", txt)
        self.assertIn("✓ Fichero generado — 1,2 GB", txt)
        self.assertIn("✓ ffprobe — cabecera legible", txt)
        self.assertIn("✓ Pista de vídeo — av1 1920x1080", txt)
        self.assertIn("✗ Duración — 45 min → 44 min", txt)
        # el codec ya va en la etiqueta: no se repite como detalle
        self.assertIn("✓ Codec esperado (av1)", txt)
        self.assertNotIn("Codec esperado (av1) — ", txt)

    def test_verificado_a_secas_cuando_todo_pasa(self):
        jid = self.add_job("Otra.mkv", status="done", size=2048)
        txt = jobs._done_message(self.job(jid), 1024, True, self.CHECKS[:2])
        self.assertIn("· verificado (2/2)", txt)

    def test_nombre_escapado(self):
        jid = self.add_job("Río & <cosas>.mkv", status="done", size=2048)
        txt = jobs._done_message(self.job(jid), 1024, True, [])
        self.assertIn("Río &amp; &lt;cosas&gt;.mkv", txt)
        self.assertNotIn("<cosas>", txt)


class TestIdiomaDelServidor(Base):
    """Con el idioma en automático, los mensajes siguen al navegador."""

    def test_accept_language_cuando_ajustes_esta_en_automatico(self):
        settings.update({"lang": ""})
        jobs.set_request_lang("en-GB,en;q=0.9,es;q=0.8")
        self.assertEqual(jobs._T("hola", "hello"), "hello")
        jobs.set_request_lang("es-ES,es;q=0.9,en;q=0.5")
        self.assertEqual(jobs._T("hola", "hello"), "hola")
        jobs.set_request_lang("")
        self.assertEqual(jobs._T("hola", "hello"), "hola")     # sin cabecera, español

    def test_el_idioma_fijo_de_ajustes_manda(self):
        settings.update({"lang": "es"})
        jobs.set_request_lang("en-US")
        self.assertEqual(jobs._T("hola", "hello"), "hola")
        settings.update({"lang": "en"})
        jobs.set_request_lang("es-ES")
        self.assertEqual(jobs._T("hola", "hello"), "hello")

    def test_los_errores_de_la_prueba_salen_traducidos(self):
        settings.update({"lang": ""})
        jobs.set_request_lang("en-US")
        jobs._BENCH_PREP["v"] = {"phase": "download", "finished": False}
        try:
            with mock.patch.object(jobs, "load_presets",
                                   return_value=[{"full": PRESET, "name": "x"}]):
                with self.assertRaises(ValueError) as ctx:
                    jobs.start_benchmark("local", PRESET, ["h264"])
        finally:
            jobs._BENCH_PREP["v"] = None
            jobs.set_request_lang("")
        self.assertIn("already running", str(ctx.exception))


class TestPreparadoEnSegundoPlano(Base):
    """La prueba de velocidad vuelve en seguida y va contando lo que descarga."""

    def test_vuelve_ya_y_ensena_el_avance(self):
        clip = self.write(os.path.join(OUT, ".benchmark", "clip.mp4"), b"x" * 4096)
        sigue = threading.Event()
        llamadas = []

        def lento(url, urls=None, progress=None):
            llamadas.append(url)
            if progress:
                progress(5_000_000, 20_000_000)
            sigue.wait(3)
            return clip

        with mock.patch.object(jobs, "ensure_bench_clip", lento), \
             mock.patch.object(jobs, "_probe_duration", lambda p: 30.0), \
             mock.patch.object(jobs, "bench_urls",
                               lambda codec="h264": ["http://x/a-720p.mp4",
                                                     "http://x/b-1080p.mp4"]):
            ids = jobs.start_benchmark("local", PRESET, ["h264"])
            self.assertEqual(ids, [])                    # no espera a descargar
            for _ in range(40):                          # deja que arranque el hilo
                if (jobs.bench_preparing() or {}).get("phase") == "download":
                    break
                time.sleep(0.05)
            prep = jobs.bench_preparing()
            self.assertIsNotNone(prep)
            self.assertFalse(prep.get("finished"))
            self.assertEqual(prep.get("phase"), "download")
            self.assertEqual(prep.get("bytes"), 5_000_000)
            self.assertEqual(prep.get("total"), 2)
            self.assertEqual(prep.get("index"), 1)
            self.assertEqual(prep.get("label"), "720p")
            sigue.set()
            for _ in range(80):
                if (jobs.bench_preparing() or {}).get("finished"):
                    break
                time.sleep(0.05)
        fin = jobs.bench_preparing()
        self.assertTrue(fin.get("finished"), fin)
        self.assertEqual(fin.get("phase"), "done")
        self.assertEqual(len(fin.get("ids") or []), 2)
        self.assertEqual(len(llamadas), 2)
        jobs._BENCH_PREP["v"] = None


class TestSsimEnElAviso(Base):
    """La calidad entra en el mismo mensaje de «conversión terminada»."""

    def test_linea_de_calidad_y_umbral(self):
        settings.update({"ssim_min": 0.95})
        self.assertIn("Calidad visual (SSIM) 98,71 %", jobs._linea_ssim(0.9871))
        self.assertNotIn("⚠", jobs._linea_ssim(0.9871))
        bajo = jobs._linea_ssim(0.9)
        self.assertIn("90,00 %", bajo)
        self.assertIn("umbral 95 %", bajo)
        self.assertEqual(jobs._linea_ssim(None), "")

    def test_al_guardar_el_ssim_se_edita_el_aviso(self):
        settings.update({"ssim_min": 0.95})
        jid = self.add_job("Peli.mkv", status="done", out_size=1024,
                           verify_ok=1, verify="[]", tg_msg_id=555,
                           started=time.time() - 120, finished=time.time())
        enviados = []
        with mock.patch.object(jobs, "edit_msg",
                               lambda mid, txt: enviados.append((mid, txt)) or (True, None)):
            jobs.save_ssim(jid, 0.9871)
        self.assertEqual(len(enviados), 1)
        mid, texto = enviados[0]
        self.assertEqual(mid, 555)
        self.assertIn("Conversión terminada", texto)
        self.assertIn("Peli.mkv", texto)
        self.assertIn("Calidad visual (SSIM) 98,71 %", texto)

    def test_sin_mensaje_guardado_no_se_edita_nada(self):
        jid = self.add_job("Otra.mkv", status="done", out_size=1024)
        with mock.patch.object(jobs, "edit_msg", lambda mid, txt: enviados.append(1)):
            enviados = []
            jobs.save_ssim(jid, 0.99)
        self.assertEqual(enviados, [])
        self.assertAlmostEqual(self.job(jid)["ssim"], 0.99, places=4)

    def test_el_aviso_de_fin_guarda_su_id(self):
        settings.update({"notify_done": True})
        jid = self.add_job("Tercera.mkv", status="done")
        with mock.patch.object(jobs, "notify_msg", lambda txt: (777, None)):
            self.assertEqual(jobs._notify_done_msg(self.job(jid), "hola"), 777)
        settings.update({"notify_done": False})
        with mock.patch.object(jobs, "notify_msg", lambda txt: (888, None)):
            self.assertIsNone(jobs._notify_done_msg(self.job(jid), "hola"))


class TestTiempoDeLosRemotos(Base):
    """El reloj de un trabajo remoto empieza cuando convierte, no al reclamarlo."""

    def test_started_se_marca_con_el_primer_progreso(self):
        job = self.add_job("remoto.mkv", status="queued", worker="pcsamuel")
        with mock.patch.object(jobs, "_build_cmd",
                               return_value=(["true"], "/tmp/o.mkv", "")):
            res = jobs.claim("pcsamuel")
        self.assertEqual(res["job_id"], job)
        # reclamado no es lo mismo que convertiendo: aún no hay tiempo
        self.assertIsNone(self.job(job)["started"])
        self.assertIsNotNone(self.job(job)["claimed_at"])
        jobs.worker_progress(job, pct=1.5)
        primero = self.job(job)["started"]
        self.assertIsNotNone(primero)
        time.sleep(0.05)
        jobs.worker_progress(job, pct=2.0)
        self.assertAlmostEqual(self.job(job)["started"], primero, places=3)


class TestPruebasDeVelocidad(Base):
    """H.264 y H.265 se miden igual: sus URLs, tres resoluciones por codec."""

    def _stat(self, job_id, preset_full, src, in_size=1000, out_size=550):
        self.conn.execute(
            "INSERT INTO stats (job_id, preset_full, preset_name, src, target, in_size,"
            " out_size, duration, seconds, finished, worker, width, height, fps, label)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, preset_full, "x", src, "av1", in_size, out_size, 60.0, 30.0,
             time.time(), "local", 1920, 1080, 24.0, "1080p"))
        self.conn.commit()

    def test_no_permite_dos_pruebas_a_la_vez(self):
        with mock.patch.object(jobs, "load_presets",
                               return_value=[{"full": PRESET, "name": "AV1 Prueba"}]):
            jobs._BENCH_PREP["v"] = {"phase": "download", "finished": False}
            try:
                with self.assertRaises(ValueError):
                    jobs.start_benchmark("local", PRESET, ["h264"])
            finally:
                jobs._BENCH_PREP["v"] = None
            # y con un trabajo de prueba en la cola, tampoco
            self.add_job("prueba.mkv", status="queued", kind="bench")
            with self.assertRaises(ValueError):
                jobs.start_benchmark("local", PRESET, ["h264"])

    def test_cada_codec_usa_su_lista_de_urls(self):
        h264, h265 = jobs.bench_urls("h264"), jobs.bench_urls("h265")
        self.assertEqual(len(h264), 3)
        self.assertEqual(len(h265), 3)
        self.assertNotEqual(h264, h265)
        # los dos primeros son HEVC de test-videos.co.uk; el 4K, el del espejo
        # de Jellyfin (su ruta no lleva «h265», lleva «HEVC»)
        self.assertTrue(all("h265" in u for u in h265[:2]))
        self.assertIn("HEVC", h265[2])
        # vacío en los ajustes = las de fábrica, no una lista vacía
        settings.update({"bench_urls_h265": ""})
        self.assertEqual(jobs.bench_urls("h265"), h265)

    def test_tres_pruebas_por_codec_y_borra_las_anteriores(self):
        clip = self.write(os.path.join(OUT, ".benchmark", "clip.mp4"), b"0" * 5000)
        viejo = self.add_job("viejo.mkv", status="done", kind="bench", worker="pcsamuel")
        # muestra vieja de la MISMA máquina y perfil: se reemplaza
        self.conn.execute("INSERT INTO stats (job_id, preset_full, src, target, in_size,"
                          " out_size, duration, seconds, finished, worker, label)"
                          " VALUES (?, ?, 'h264', 'av1', 1, 1, 1, 1, 1, 'pcsamuel', '720p')",
                          (viejo, PRESET))
        # y otra de otra máquina: se conserva
        self.conn.execute("INSERT INTO stats (job_id, preset_full, src, target, in_size,"
                          " out_size, duration, seconds, finished, worker, label)"
                          " VALUES (999, ?, 'h264', 'av1', 1, 1, 1, 1, 1, 'nas', '720p')",
                          (PRESET,))
        self.conn.commit()
        with mock.patch.object(jobs, "load_presets",
                               return_value=[{"full": PRESET, "name": "AV1 Prueba"}]), \
             mock.patch.object(jobs, "ensure_bench_clip", return_value=clip), \
             mock.patch.object(jobs, "_probe_duration", return_value=10.0):
            ids = jobs.start_benchmark("pcsamuel", PRESET, ["h264", "h265"], wait=True)
        self.assertEqual(len(ids), 6)                       # 3 resoluciones × 2 codecs
        filas = [dict(r) for r in self.conn.execute(
            "SELECT * FROM jobs WHERE kind = 'bench' AND worker = 'pcsamuel'")]
        self.assertEqual({f["worker"] for f in filas}, {"pcsamuel"})
        self.assertEqual({f["name"].rsplit("(", 1)[-1].rstrip(")") for f in filas},
                         {"H.264", "H.265"})
        self.assertEqual({f["rel"].rsplit("-", 1)[-1] for f in filas},
                         {"720p", "1080p", "4K"})
        self.assertEqual(len([f for f in filas if "H.265" in f["name"]]), 3)
        # las pruebas anteriores y sus medidas no se acumulan
        self.assertIsNone(self.conn.execute(
            "SELECT * FROM jobs WHERE kind = 'bench' AND id = ?", (viejo,)).fetchone())
        self.assertIsNone(self.conn.execute(
            "SELECT * FROM stats WHERE job_id = ?", (viejo,)).fetchone())
        self.assertIsNotNone(self.conn.execute(
            "SELECT * FROM stats WHERE job_id = 999").fetchone())

    def test_la_tabla_de_rendimiento_separa_por_codec(self):
        self._stat(1, "My Presets/" + PRESET, "h264", 1000, 550)
        self._stat(2, "My Presets/" + PRESET, "h265", 1000, 750)
        filas = [f for f in jobs.performance() if f["preset_full"] == "My Presets/" + PRESET]
        self.assertEqual(len(filas), 2)          # una por codec, no mezcladas
        self.assertEqual({f["src"] for f in filas}, {"h264", "h265"})
        self.assertAlmostEqual(min(f["ratio"] for f in filas), 0.55, places=3)

    def test_el_ratio_se_mide_por_codec_de_origen(self):
        self._stat(1, "My Presets/" + PRESET, "h264", 1000, 550)     # 0,55
        self._stat(2, "My Presets/" + PRESET, "h265", 1000, 750)     # 0,75
        est = jobs.estimates(self.conn, "av1", "My Presets/" + PRESET, "local")
        self.assertAlmostEqual(est["ratios"]["h264"], 0.55, places=3)
        self.assertAlmostEqual(est["ratios"]["h265"], 0.75, places=3)
        # manda la medida de ese codec, no el valor fijo de PAIR_RATIO (0,70)
        self.assertAlmostEqual(jobs.ratio_for("h265", "av1", est["ratio"], est["ratios"]),
                               0.75, places=3)
        # sin medida de su codec y sin par en la tabla, no se inventa
        self.assertIsNone(jobs.ratio_for("mpeg4", "av1", est["ratio"], est["ratios"]))


class TestSsimMuestreo(unittest.TestCase):
    """compute_ssim mide tramos repartidos, no solo el arranque.

    Antes comparaba los primeros 60 s: en una película con logos y rótulos al
    principio salía un número malísimo (0,9493 en «La Odisea») aunque el resto
    estuviera a 0,973–0,9955. Y bajaba el 10-bit a 8-bit para medir.
    """

    def analizar(self, duracion, pix_fmt="yuv420p10le", valores=None):
        datos = {"format": {"duration": str(duracion)},
                 "streams": [{"codec_type": "video", "width": 1920,
                              "height": 1080, "pix_fmt": pix_fmt}]}
        llamadas = []
        vals = list(valores or [0.97])

        def falso_run(cmd, **kw):
            llamadas.append(cmd)
            v = vals[min(len(llamadas) - 1, len(vals) - 1)]
            out = mock.Mock(stderr=f"SSIM Y:0.9 All:{v:.4f} (12.0)\n", returncode=0)
            return out

        with mock.patch.object(jobs, "_probe", return_value=datos), \
             mock.patch.object(jobs.subprocess, "run", side_effect=falso_run):
            res = jobs.compute_ssim("orig.mkv", "out.mkv")
        return res, llamadas

    def tramos(self, llamadas):
        """[(inicio, duracion)] tal como se pasan a ffmpeg (-ss/-t)."""
        salida = []
        for cmd in llamadas:
            ss = float(cmd[cmd.index("-ss") + 1])
            t = float(cmd[cmd.index("-t") + 1])
            salida.append((ss, t))
        return salida

    def test_cinco_tramos_repartidos_por_toda_la_pelicula(self):
        _, llamadas = self.analizar(3600)
        self.assertEqual(len(llamadas), 5)
        self.assertEqual(self.tramos(llamadas),
                         [(354.0, 12.0), (1074.0, 12.0), (1794.0, 12.0),
                          (2514.0, 12.0), (3234.0, 12.0)])
        # los dos ficheros se buscan igual: misma ventana en original y salida
        for cmd in llamadas:
            self.assertEqual(cmd.count("-ss"), 2)
            self.assertEqual(cmd.count("-t"), 2)
            ss = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-ss"]
            self.assertEqual(ss[0], ss[1])

    def test_media_de_las_ventanas(self):
        res, _ = self.analizar(3600, valores=[0.90, 0.94, 0.96, 0.98, 1.0])
        self.assertAlmostEqual(res, 0.956, places=6)

    def test_pelicula_corta_se_compara_entera(self):
        _, llamadas = self.analizar(30)
        self.assertEqual(self.tramos(llamadas), [(0.0, 30.0)])

    def test_10bit_no_se_baja_a_8bit(self):
        _, llamadas = self.analizar(3600, pix_fmt="yuv420p10le")
        self.assertIn("format=yuv420p10le", llamadas[0][llamadas[0].index("-lavfi") + 1])
        _, llamadas = self.analizar(3600, pix_fmt="yuv420p")
        self.assertIn("format=yuv420p[", llamadas[0][llamadas[0].index("-lavfi") + 1])

    def test_salida_recortada_se_encaja_con_bandas_no_se_estira(self):
        """HandBrake quita el letterbox: la salida se encaja y centra, no se estira."""
        src = {"format": {"duration": "3600"},
               "streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                            "pix_fmt": "yuv420p", "start_time": "0.000000"}]}
        out = {"format": {"duration": "3600"},
               "streams": [{"codec_type": "video", "width": 1920, "height": 804,
                            "pix_fmt": "yuv420p", "start_time": "0.000000"}]}
        llamadas = []
        def falso_run(cmd, **kw):
            llamadas.append(cmd)
            return mock.Mock(stderr="SSIM Y:0.9 All:0.98 (12.0)\n", returncode=0)
        with mock.patch.object(jobs, "_probe", side_effect=[src, out]), \
             mock.patch.object(jobs.subprocess, "run", side_effect=falso_run):
            jobs.compute_ssim("orig.mkv", "out.mkv")
        lav = llamadas[0][llamadas[0].index("-lavfi") + 1]
        self.assertIn("force_original_aspect_ratio=decrease", lav)
        self.assertIn("pad=1920:1080", lav)
        self.assertNotIn("bicubic,format=yuv420p[b]", lav)

    def test_desfase_de_inicio_no_se_come_la_ventana(self):
        """Un start_time > 0 en el original se suma al seek de cada ventana."""
        src = {"format": {"duration": "3600"},
               "streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                            "pix_fmt": "yuv420p", "start_time": "0.083000"}]}
        out = {"format": {"duration": "3600"},
               "streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                            "pix_fmt": "yuv420p", "start_time": "0.000000"}]}
        llamadas = []
        def falso_run(cmd, **kw):
            llamadas.append(cmd)
            return mock.Mock(stderr="SSIM Y:0.9 All:0.98 (12.0)\n", returncode=0)
        with mock.patch.object(jobs, "_probe", side_effect=[src, out]), \
             mock.patch.object(jobs.subprocess, "run", side_effect=falso_run):
            jobs.compute_ssim("orig.mkv", "out.mkv")
        cmd = llamadas[0]
        ss = [float(cmd[i + 1]) for i, a in enumerate(cmd) if a == "-ss"]
        self.assertAlmostEqual(ss[0], ss[1] + 0.083, places=3)

    def test_el_inicio_del_fichero_no_se_cuenta_dos_veces(self):
        """-ss ya cuenta desde el inicio del fichero (.mpg, .ts): solo se suma lo
        que el vídeo empiece después. Igual en el servidor y en el agente."""
        import worker
        d = {"format": {"duration": "3600", "start_time": "1.400000"},
             "streams": [{"codec_type": "video", "width": 720, "height": 576,
                          "pix_fmt": "yuv420p", "start_time": "1.480000"}]}
        self.assertAlmostEqual(jobs._video_offset(d, d["streams"][0]), 0.08)
        for mod in (jobs, worker):
            with mock.patch.object(mod.subprocess, "run",
                                   return_value=mock.Mock(stdout=json.dumps(d))):
                self.assertAlmostEqual(mod._ssim_info("x.ts")["off"], 0.08)

    def test_sin_ventana_util_avisa(self):
        with mock.patch.object(jobs, "_probe", return_value={
                "format": {"duration": "3600"},
                "streams": [{"codec_type": "video", "width": 1920, "height": 1080,
                             "pix_fmt": "yuv420p"}]}), \
             mock.patch.object(jobs.subprocess, "run",
                               return_value=mock.Mock(stderr="error raro", returncode=1)):
            with self.assertRaises(RuntimeError) as ctx:
                jobs.compute_ssim("orig.mkv", "out.mkv")
        self.assertIn("SSIM no disponible", str(ctx.exception))

    def test_ssim_final_salta_cabecera_y_creditos(self):
        datos = {"format": {"duration": "1000"},
                 "streams": [{"codec_type": "video", "width": 1920,
                              "height": 1080, "pix_fmt": "yuv420p"}]}
        llamadas = []

        def falso_run(cmd, **kw):
            llamadas.append(cmd)
            return mock.Mock(stderr="SSIM Y:0.9 All:0.99 (12.0)\n", returncode=0)

        with mock.patch.object(jobs, "_probe", return_value=datos), \
             mock.patch.object(jobs.subprocess, "run", side_effect=falso_run):
            _, frags = jobs.compute_ssim_detail(
                "orig.mkv", "out.mkv", skip_start=90, skip_end=90)
        self.assertEqual(len(frags), 5)
        self.assertGreaterEqual(frags[0]["t"], 90.0)
        self.assertLessEqual(frags[-1]["t"] + frags[-1]["dur"], 910.01)

    def test_remux_solo_mapea_subtitulos_de_texto(self):
        salida = {"streams": [
            {"index": 2, "codec_name": "subrip"},
            {"index": 3, "codec_name": "hdmv_pgs_subtitle"},
            {"index": 4, "codec_name": "ass"},
        ]}
        with mock.patch.object(jobs.subprocess, "run",
                               return_value=mock.Mock(stdout=json.dumps(salida),
                                                       returncode=0)):
            self.assertEqual(jobs._remux_text_subs("x.mkv"), [2, 4])


class TestBorrarPerfil(Base):
    """Borrar un perfil concreto de «Importados» sin tocar los de la GUI."""

    def setUp(self):
        super().setUp()
        jobs._clear_imported()
        jobs.restore_hidden_presets()

    def tearDown(self):
        jobs._clear_imported()
        jobs.restore_hidden_presets()
        super().tearDown()

    def nombres(self):
        return [p["full"] for p in jobs.load_presets()]

    def test_borra_solo_ese_importado(self):
        jobs.edit_preset("AV1 Prueba", quality=28)        # Importados/AV1 Prueba (editado)
        ok, err = jobs.delete_preset("Importados/AV1 Prueba (editado)")
        self.assertTrue(ok)
        self.assertIsNone(err)
        self.assertNotIn("Importados/AV1 Prueba (editado)", self.nombres())
        self.assertIn("AV1 Prueba", self.nombres())       # el de la GUI sigue

    def test_los_demas_importados_se_quedan(self):
        jobs.edit_preset("AV1 Prueba", quality=28)
        jobs.edit_preset("H265 Prueba", quality=22)
        ok, _ = jobs.delete_preset("Importados/AV1 Prueba (editado)")
        self.assertTrue(ok)
        quedan = self.nombres()
        self.assertNotIn("Importados/AV1 Prueba (editado)", quedan)
        self.assertIn("Importados/H265 Prueba (editado)", quedan)

    def visibles(self):
        return [p["full"] for p in jobs.visible_presets()]

    def test_los_de_la_gui_se_quitan_de_la_lista_sin_tocar_el_fichero(self):
        with open(jobs.PRESETS_FILE, "rb") as fh:
            antes = fh.read()
        ok, err = jobs.delete_preset("AV1 Prueba")
        self.assertTrue(ok, err)
        self.assertNotIn("AV1 Prueba", self.visibles())
        self.assertIn("AV1 Prueba", self.nombres())         # HandBrake lo sigue viendo
        with open(jobs.PRESETS_FILE, "rb") as fh:
            self.assertEqual(fh.read(), antes)
        self.assertEqual(jobs.restore_hidden_presets(), 1)
        self.assertIn("AV1 Prueba", self.visibles())

    def test_no_quita_el_ultimo_ni_uno_en_cola(self):
        self.add_job("peli.mkv", status="queued", preset_full="H265 Prueba")
        ok, err = jobs.delete_preset("H265 Prueba")
        self.assertFalse(ok)
        self.assertIn("en cola", err)
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        self.assertTrue(jobs.delete_preset("H265 Prueba")[0])
        ok, err = jobs.delete_preset("AV1 Prueba")
        self.assertFalse(ok)
        self.assertIn("único", err)
        self.assertEqual(self.visibles(), ["AV1 Prueba"])

    def test_quitar_el_perfil_por_defecto_lo_desmarca(self):
        settings.update({"default_preset": "AV1 Prueba"})
        self.assertTrue(jobs.delete_preset("AV1 Prueba")[0])
        self.assertEqual(settings.get("default_preset"), "")

    def test_no_borra_si_esta_en_cola_o_en_marcha(self):
        jobs.edit_preset("AV1 Prueba", quality=28)
        self.add_job("peli.mkv", status="queued", preset_full="Importados/AV1 Prueba (editado)")
        ok, err = jobs.delete_preset("Importados/AV1 Prueba (editado)")
        self.assertFalse(ok)
        self.assertIn("en cola", err)
        self.assertIn("Importados/AV1 Prueba (editado)", self.nombres())

    def test_un_trabajo_terminado_no_lo_impide(self):
        jobs.edit_preset("AV1 Prueba", quality=28)
        self.add_job("peli.mkv", status="done", preset_full="Importados/AV1 Prueba (editado)")
        ok, err = jobs.delete_preset("Importados/AV1 Prueba (editado)")
        self.assertTrue(ok, err)

    def test_borrar_con_force_cancela_lo_en_cola_y_borra(self):
        jobs.edit_preset("AV1 Prueba", quality=28)
        jid = self.add_job("peli.mkv", status="queued",
                           preset_full="Importados/AV1 Prueba (editado)")
        fin = self.add_job("fin.mkv", status="done",
                           preset_full="Importados/AV1 Prueba (editado)")
        ok, err = jobs.delete_preset("Importados/AV1 Prueba (editado)", force=True)
        self.assertTrue(ok, err)
        self.assertNotIn("Importados/AV1 Prueba (editado)", self.nombres())
        cola = self.job(jid)
        self.assertEqual(cola["status"], "canceled")   # no queda huérfano
        self.assertEqual(self.job(fin)["status"], "done")  # el historial se queda

    def test_borrar_con_force_tambien_con_perfil_de_la_gui(self):
        jid = self.add_job("peli.mkv", status="queued", preset_full="H265 Prueba")
        ok, err = jobs.delete_preset("H265 Prueba", force=True)
        self.assertTrue(ok, err)
        self.assertNotIn("H265 Prueba", self.visibles())
        self.assertEqual(self.job(jid)["status"], "canceled")

    def test_borrar_con_force_deja_cerrar_el_remoto_en_marcha(self):
        # el remoto en marcha NO se marca cancelado a hueso: se le pide que
        # pare y su cierre pasa por _close_job (si no, no se borra su salida)
        jobs.edit_preset("AV1 Prueba", quality=28)
        full = "Importados/AV1 Prueba (editado)"
        en_marcha = self.add_job("peli.mkv", status="running", worker="pcsamuel",
                                 preset_full=full)
        en_cola = self.add_job("otra.mkv", status="queued", worker="pcsamuel",
                               preset_full=full)
        ok, err = jobs.delete_preset(full, force=True)
        self.assertTrue(ok, err)
        j = self.job(en_marcha)
        self.assertEqual((j["status"], j["cancel_requested"]), ("running", 1))
        self.assertEqual(self.job(en_cola)["status"], "canceled")

    def test_el_uso_cuenta_lo_activo_y_lo_terminado(self):
        jobs.edit_preset("AV1 Prueba", quality=28)
        full = "Importados/AV1 Prueba (editado)"
        self.add_job("a.mkv", status="queued", preset_full=full)
        self.add_job("b.mkv", status="done", preset_full=full)
        uso = jobs.preset_usage(full)
        self.assertEqual(uso["activos"], 1)
        self.assertEqual(uso["terminados"], 1)
        self.assertEqual([(n["name"], n["status"], n["tune"]) for n in uso["nombres"]],
                         [("a.mkv", "queued", False)])

    def test_importado_que_no_existe(self):
        ok, err = jobs.delete_preset("Importados/No existe")
        self.assertFalse(ok)
        self.assertIn("no existe", err)


class TestVariasALaVez(Base):
    """Un agente puede convertir varios trabajos en paralelo; el servidor, uno."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM workers")
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        settings.update({"worker_slots": ""})
        self.addCleanup(settings.update, {"worker_slots": ""})

    def test_ajuste_por_maquina(self):
        settings.update({"worker_slots": "nas=2\nlocal=4\npc=99\nmalo=x\nuno=1"})
        # «local» es este servidor; 99 se ajusta al tope, 1 sobra
        self.assertEqual(settings.get("worker_slots"), "nas=2\nlocal=4\npc=16")
        self.assertEqual(jobs.worker_slots("nas"), 2)
        self.assertEqual(jobs.worker_slots("local"), 4)
        self.assertEqual(jobs.worker_slots(None), 4)
        self.assertEqual(jobs.worker_slots("local", raw=""), 1)
        self.assertEqual(jobs.worker_slots("otro"), 1)
        self.assertEqual(jobs.worker_slots("pc", raw="pc=50"), jobs.SLOTS_MAX)

    def test_claim_entrega_hasta_llenar_los_huecos(self):
        settings.update({"worker_slots": "nas=2"})
        jobs.touch_worker("nas", encoders=["svt_av1"])
        ids = [self.add_job(f"p{i}.mkv", worker="nas") for i in range(3)]
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")):
            a, b, c = jobs.claim("nas"), jobs.claim("nas"), jobs.claim("nas")
        self.assertEqual([a["job_id"], b["job_id"]], ids[:2])
        self.assertIsNone(c)                                 # los dos huecos ocupados
        self.assertEqual(self.job(ids[2])["status"], "queued")

    def test_con_un_hueco_no_cambia_nada(self):
        # el agente solo pide con el hueco libre; el servidor no pone tope (uno
        # que se reinició puede seguir aunque su trabajo perdido aún conste)
        jobs.touch_worker("nas", encoders=["svt_av1"])
        self.add_job("perdido.mkv", status="running", worker="nas", started=time.time())
        self.add_job("a.mkv", worker="nas")
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")):
            self.assertIsNotNone(jobs.claim("nas"))

    def test_latido_con_la_lista_marca_solo_los_que_ya_no_lleva(self):
        viejo = time.time() - 600
        vivo = self.add_job("a.mkv", status="running", worker="nas", started=viejo)
        muerto = self.add_job("b.mkv", status="running", worker="nas", started=viejo)
        jobs.touch_worker("nas", version="4", job_ids=[vivo])
        self.assertEqual(self.job(vivo)["status"], "running")
        self.assertEqual(self.job(muerto)["status"], "queued")       # vuelve a la cola
        self.assertIn("se reinició", self.job(muerto)["message"])

    def test_agente_antiguo_sigue_igual(self):
        viejo = time.time() - 600
        jid = self.add_job("a.mkv", status="running", worker="nas", started=viejo)
        jobs.touch_worker("nas", version="3", job_id=jid, reports_jobs=True)
        self.assertEqual(self.job(jid)["status"], "running")
        jobs.touch_worker("nas", version="3", job_id=None, reports_jobs=True)
        self.assertEqual(self.job(jid)["status"], "queued")

    def test_la_api_dice_cuantos_huecos_tiene(self):
        from fastapi.testclient import TestClient
        from app.main import app
        settings.update({"worker_slots": "nas=3"})
        c = TestClient(app)
        r = c.post("/api/worker/heartbeat", json={"worker": "nas", "version": "4", "job_ids": []})
        self.assertEqual(r.json()["slots"], 3)
        r = c.post("/api/worker/claim", json={"worker": "nas", "version": "4"})
        self.assertEqual(r.json(), {"job": None, "slots": 3, "test_slot": False})
        st = {w["name"]: w for w in jobs.workers_status()}
        self.assertEqual((st["nas"]["slots"], st["local"]["slots"]), (3, 1))

    def test_jellyfin_pausa_todos_los_de_la_maquina_elegida(self):
        settings.update({"worker_slots": "nas=2", "pause_nodes": "nas"})
        self.addCleanup(settings.update, {"pause_nodes": ""})
        a = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        b = self.add_job("b.mkv", status="running", worker="nas", started=time.time())
        otro = self.add_job("c.mkv", status="running", worker="pc", started=time.time())
        self.add_job("d.mkv", worker="nas")
        avisos = jobs._jellyfin_auto(self.conn, True, "x", "suspend")
        self.assertEqual(len(avisos), 2)
        self.assertEqual([self.job(j)["pause_requested"] for j in (a, b, otro)], [1, 1, 0])
        # y mientras dure no se le entrega otro aunque tenga hueco
        with mock.patch.object(jobs, "jf_pause", return_value=True), \
             mock.patch.object(jobs, "jellyfin_state", return_value={"busy": True}):
            self.assertIsNone(jobs.claim("nas"))
        jobs._jellyfin_auto(self.conn, False, None, "suspend")
        self.assertEqual([self.job(j)["pause_requested"] for j in (a, b)], [0, 0])

    def test_el_coste_se_reparte_entre_los_huecos(self):
        settings.update({"worker_slots": "nas=2", "price_kwh": 0.2, "worker_watts": "nas=100"})
        self.addCleanup(settings.update, {"price_kwh": 0, "worker_watts": ""})
        self.assertAlmostEqual(jobs.cost_for(3600, "nas"), 0.01)    # 100 W / 2 · 1 h · 0,20


class TestColaPorPaginas(Base):
    """La cola se pide por páginas, pero los chips cuentan todos los trabajos."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        for i in range(450):
            self.add_job(f"q{i:03d}.mkv", worker="nadie")
        self.add_job("r.mkv", status="running", worker="nadie")
        for i in range(30):
            self.add_job(f"d{i}.mkv", status="done", verify_ok=1 if i < 25 else 0)
        self.add_job("e.mkv", status="error")
        self.add_job("b.mkv", kind="bench", status="done")      # las pruebas de velocidad no cuentan

    def test_filtros_sustituidos_y_sin_sustituir(self):
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        si = self.add_job("si.mkv", status="done", replaced=1)
        no = self.add_job("no.mkv", status="done")
        self.add_job("cola.mkv")
        self.add_job("error.mkv", status="error")
        c = jobs.job_counts()
        self.assertEqual((c["replaced"], c["unreplaced"], c["done"]), (1, 1, 2))
        self.assertEqual([j["id"] for j in jobs.list_jobs(50, "replaced")], [si])
        self.assertEqual([j["id"] for j in jobs.list_jobs(50, "unreplaced")], [no])

    def test_cuenta_todos_aunque_devuelva_una_pagina(self):
        from fastapi.testclient import TestClient
        from app.main import app
        d = TestClient(app).get("/api/jobs").json()
        self.assertEqual(len(d["jobs"]), 200)
        self.assertEqual(d["counts"], {"": 482, "running": 1, "queued": 450, "done": 30,
                                       "unreplaced": 30, "replaced": 0,
                                       "review": 5, "error": 1, "canceled": 0, "paused": 0})
        self.assertEqual(d["total"], 482)
        self.assertEqual(d["jobs"][0]["status"], "running")      # el orden de siempre

    def test_filtro_y_pagina_siguiente(self):
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        d = c.get("/api/jobs", params={"filter": "queued", "limit": 400}).json()
        self.assertEqual((len(d["jobs"]), d["total"]), (400, 450))
        self.assertTrue(all(j["status"] == "queued" for j in d["jobs"]))
        self.assertEqual(d["jobs"][0]["name"], "q000.mkv")      # en el orden en que saldrán
        d = c.get("/api/jobs", params={"filter": "review"}).json()
        self.assertEqual(sorted(j["name"] for j in d["jobs"]), [f"d{i}.mkv" for i in range(25, 30)])
        d = c.get("/api/jobs", params={"filter": "raro", "limit": 999999}).json()
        self.assertEqual((d["filter"], d["limit"], d["total"]), ("", 5000, 482))


class TestPausaGeneral(Base):
    """«Pausar cola»: nada nuevo en ninguna máquina, guardado aunque se reinicie."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        self.addCleanup(jobs._save_hold, None)

    def test_sin_pausa_no_hay_estado(self):
        self.assertIsNone(jobs.queue_hold())
        self.assertIsNone(jobs.status()["hold"])

    def test_dejar_terminar_no_entrega_nada_ni_toca_lo_que_corre(self):
        corre = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        self.add_job("b.mkv", worker="nas")
        jobs.hold_queue("drain")
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")):
            self.assertIsNone(jobs.claim("nas"))
        self.assertEqual(self.job(corre)["pause_requested"] or 0, 0)   # sigue convirtiendo
        self.assertEqual(jobs.status()["hold"]["mode"], "drain")
        jobs.release_queue()
        with mock.patch.object(jobs, "_build_cmd", return_value=(["true"], "/tmp/x.mkv", "")), \
             mock.patch.object(jobs, "start_worker"):
            self.assertIsNotNone(jobs.claim("nas"))

    def test_congelar_y_reanudar_todo_lo_pausado(self):
        a = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        b = self.add_job("b.mkv", status="running", worker="pc", started=time.time())
        tuyo = self.add_job("c.mkv", status="running", worker="pc", started=time.time(),
                            pause_requested=1, pause_manual=1)          # pausado antes, a mano
        jellyfin = self.add_job("d.mkv", status="running", worker="pc", started=time.time(),
                                pause_requested=1, pause_auto=1)            # lo pausó Jellyfin
        hold = jobs.hold_queue("freeze")
        self.assertEqual(sorted(hold["frozen"]), [a, b])
        self.assertEqual([self.job(j)["pause_requested"] for j in (a, b)], [1, 1])
        with mock.patch.object(jobs, "start_worker"):
            r = jobs.release_queue()
        # «Reanudar cola» reanuda también lo pausado a mano; lo de Jellyfin
        # sigue esperando a que termine
        self.assertEqual(r, {"resumed": 3, "waiting": 0, "failed": []})
        self.assertEqual([self.job(j)["pause_requested"] for j in (a, b, tuyo, jellyfin)], [0, 0, 0, 1])
        self.assertIsNone(jobs.queue_hold())

    def test_se_congela_mientras_se_prepara_un_video_para_verlo(self):
        jid = self.add_job("a.mkv", status="running", worker="local")
        self.addCleanup(jobs._local.clear)
        self.addCleanup(jobs._compat.clear)
        jobs._local[jid] = {"pid": 1, "suspended": False, "manual": False, "paused": None}
        jobs._compat["/p/x.mp4"] = {"state": "running"}
        vistos = []

        def vuelta(_s):
            vistos.append((self.job(jid)["message"], jobs.status()["paused_auto"]))
            if len(vistos) == 1:
                jobs._local[jid]["manual"] = True       # lo pausa el usuario mientras tanto
            elif len(vistos) == 2:
                jobs._compat["/p/x.mp4"]["state"] = "done"
            elif len(vistos) == 3:
                jobs._local[jid]["manual"] = False
        with mock.patch.object(jobs, "_pid_alive", side_effect=[True] * 4 + [False]), \
             mock.patch.object(jobs, "_signal_group", return_value=True) as senal, \
             mock.patch.object(jobs.time, "sleep", vuelta), \
             mock.patch.object(jobs, "notify_event"):
            jobs._pause_monitor(1, jid)
        self.assertEqual(vistos, [("⏸ pausado mientras se prepara un vídeo para verlo", True),
                                  ("⏸ pausado por ti", False), ("⏸ pausado por ti", False),
                                  ("▶ reanudado", False)])
        self.assertEqual(senal.call_args.args[1], jobs.signal.SIGCONT)

    def test_solo_dice_que_se_reanuda_sola_si_es_verdad(self):
        self.addCleanup(jobs._local.clear)
        self.addCleanup(jobs._set, paused=None)
        casos = [(False, False, True), (True, True, False), (True, False, False)]
        for m1, m2, sola in casos:           # ¿a mano cada una? -> ¿se reanuda sola?
            jobs._local.update({i: {"suspended": True, "manual": m, "paused": "x"}
                                for i, m in ((1, m1), (2, m2))})
            self.assertIs(jobs.status()["paused_auto"], sola)
        jobs._local.clear()
        self.assertIs(jobs.status()["paused_auto"], False)           # nada en pausa
        jobs._set(paused="Plex transcodificando — x")
        self.assertIs(jobs.status()["paused_auto"], True)
        jobs.hold_queue("drain")
        self.assertIs(jobs.status()["paused_auto"], False)           # la paró el usuario

    def test_se_guarda_en_la_base(self):
        jobs.hold_queue("drain")
        from app import db
        conn = db.connect()
        try:
            self.assertIn('"drain"', db.get_meta(conn, jobs.HOLD_KEY))
        finally:
            conn.close()

    def test_reanudar_no_cuenta_como_fallo_lo_que_ya_no_corre(self):
        corriendo = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        terminado = self.add_job("b.mkv", status="running", worker="nas", started=time.time())
        hold = jobs.hold_queue("freeze")
        self.assertEqual(sorted(hold["frozen"]), [corriendo, terminado])
        self.conn.execute("UPDATE jobs SET status='done' WHERE id=?", (terminado,))
        self.conn.commit()
        with mock.patch.object(jobs, "start_worker"):
            r = jobs.release_queue()
        self.assertEqual(r, {"resumed": 1, "waiting": 0, "failed": []})
        self.assertEqual(self.job(corriendo)["pause_requested"], 0)

    def test_modo_raro(self):
        with self.assertRaises(ValueError):
            jobs.hold_queue("tirar")

    def test_api(self):
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        self.assertEqual(c.post("/api/queue/pause", json={"mode": "x"}).status_code, 400)
        self.assertEqual(c.post("/api/queue/pause", json={}).json()["hold"]["mode"], "drain")
        self.assertEqual(c.get("/api/jobs").json()["system"]["hold"]["mode"], "drain")
        with mock.patch.object(jobs, "start_worker"):
            self.assertEqual(c.post("/api/queue/resume").json()["resumed"], 0)
        self.assertIsNone(c.get("/api/jobs").json()["system"]["hold"])


class TestPararElContenedor(Base):
    """docker stop / actualización: lo que iba a medias se corta, se borra y vuelve a la cola."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        import tempfile
        self.flag = os.path.join(tempfile.mkdtemp(prefix="stop-"), "stop-app")
        p = mock.patch.object(jobs, "STOP_FLAG", self.flag)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(jobs._set, shutting=False)
        self.addCleanup(jobs._local.clear)

    def salida(self, name):
        path = os.path.join(OUT, "Peliculas", name)
        self.write(path, b"a medias")
        return path

    def test_reencolar_borra_la_salida_y_limpia(self):
        out = self.salida("a.mkv")
        jid = self.add_job("a.mkv", status="running", out_path=out, progress=63.0, pid=123)
        self.assertTrue(jobs._requeue_interrupted(self.conn, self.job(jid), "prueba"))
        j = self.job(jid)
        self.assertEqual((j["status"], j["progress"], j["out_path"], j["pid"]), ("queued", 0.0, None, None))
        self.assertIn("reencolado: prueba", j["message"])
        self.assertFalse(os.path.exists(out))

    def test_solo_los_cortes_de_golpe_cuentan_para_el_tope(self):
        jid = self.add_job("a.mkv", status="running")
        for _ in range(5):                   # parar para actualizar: no cuenta
            self.conn.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
            jobs._requeue_interrupted(self.conn, self.job(jid), "parado")
        self.assertEqual(self.job(jid)["status"], "queued")
        for i in range(jobs.INTERRUPT_MAX):
            self.conn.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
            jobs._requeue_interrupted(self.conn, self.job(jid), "de golpe", count=True)
        self.assertEqual(self.job(jid)["status"], "error")
        self.assertIn("3 veces", self.job(jid)["message"])

    def test_reiniciar_solo_la_app_no_corta_nada(self):
        jid = self.add_job("a.mkv", status="running")
        jobs._local[jid] = {"pid": 999999}
        self.assertFalse(jobs.on_shutdown())
        self.assertEqual(self.job(jid)["status"], "running")

    @unittest.skipUnless(hasattr(os, "killpg"), "señales POSIX")
    def test_parar_el_contenedor_corta_handbrake_y_reencola(self):
        import subprocess
        proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        out = self.salida("b.mkv")
        jid = self.add_job("b.mkv", status="running", out_path=out, pid=proc.pid)
        jobs._local[jid] = {"pid": proc.pid}
        open(self.flag, "w").close()
        self.assertTrue(jobs.on_shutdown())
        proc.wait(5)
        self.assertIsNotNone(proc.returncode)            # HandBrake cortado
        self.assertEqual(self.job(jid)["status"], "queued")
        self.assertIn("el contenedor se paró", self.job(jid)["message"])
        self.assertFalse(os.path.exists(out))

    def test_al_arrancar_lo_cortado_de_golpe_vuelve_a_la_cola(self):
        out = self.salida("c.mkv")
        jid = self.add_job("c.mkv", status="running", out_path=out, pid=None)
        with mock.patch.object(jobs, "_find_pid", return_value=None):
            jobs._recover()
        j = self.job(jid)
        self.assertEqual((j["status"], j["interrupted"]), ("queued", 1))
        self.assertIn("se cortó a medias", j["message"])
        self.assertFalse(os.path.exists(out))

    def test_un_agente_que_se_para_lo_devuelve_a_la_cola(self):
        from fastapi.testclient import TestClient
        from app.main import app
        out = self.salida("d.mkv")
        jid = self.add_job("d.mkv", status="running", worker="nas", out_path=out)
        r = TestClient(app).post(f"/api/worker/{jid}/finish",
                                 json={"worker": "nas", "rc": 143, "requeue": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.job(jid)["status"], "queued")
        self.assertIn("nas se paró", self.job(jid)["message"])
        self.assertFalse(os.path.exists(out))

    def test_reintentar_reinicia_la_cuenta_de_cortes(self):
        jid = self.add_job("e.mkv", status="error", interrupted=2)
        with mock.patch.object(jobs, "start_worker"):
            self.assertTrue(jobs.retry(jid))
        self.assertEqual(self.job(jid)["interrupted"], 0)


class TestAccionesEnBloque(Base):
    """La barra de selección hace lo mismo que el botón de cada tarjeta, para
    todos los seleccionados aunque no estén cargados en la lista."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()

    def test_seleccion_de_todo_un_filtro_aunque_pase_de_200(self):
        for i in range(250):
            self.add_job(f"d{i}.mkv", status="done", verify_ok=1, out_path=f"/output/d{i}.mkv")
        self.add_job("e.mkv", status="error")
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        d = c.post("/api/jobs/selection", json={"filter": "done"}).json()["jobs"]
        self.assertEqual(len(d), 250)
        self.assertEqual(set(d[0]), {"id", "name", "out_name", "status", "worker", "verify_ok", "replaced",
                                     "out_path", "ssim", "ssim_requested", "paused", "has_backup"})
        self.assertTrue(all(b["status"] == "done" and b["out_path"] for b in d))
        uno = c.post("/api/jobs/selection", json={"ids": [d[0]["id"], 999999]}).json()["jobs"]
        self.assertEqual([b["id"] for b in uno], [d[0]["id"]])       # los que ya no existen, fuera

    def test_reintentar_solo_lo_fallido_o_cancelado(self):
        e = self.add_job("e.mkv", status="error", message="x")
        c = self.add_job("c.mkv", status="canceled")
        d = self.add_job("d.mkv", status="done", verify_ok=1)
        with mock.patch.object(jobs, "start_worker"):
            hechos, errores = jobs.bulk_action("retry", [e, c, d])
        self.assertEqual(sorted(hechos), [e, c])
        self.assertEqual([x["id"] for x in errores], [d])
        self.assertEqual([self.job(j)["status"] for j in (e, c, d)], ["queued", "queued", "done"])
        self.assertFalse(jobs.retry(d))                  # la ruta suelta también lo comprueba

    def test_cancelar_pausar_y_reanudar_en_agentes(self):
        q = self.add_job("q.mkv", worker="nas")
        r1 = self.add_job("r1.mkv", status="running", worker="nas", started=time.time())
        r2 = self.add_job("r2.mkv", status="running", worker="nas", started=time.time())
        hechos, _ = jobs.bulk_action("pause", [r1, r2, q])
        self.assertEqual(sorted(hechos), [r1, r2])
        self.assertEqual([self.job(j)["pause_requested"] for j in (r1, r2)], [1, 1])
        hechos, _ = jobs.bulk_action("resume", [r1, r2])
        self.assertEqual([self.job(j)["pause_requested"] for j in (r1, r2)], [0, 0])
        hechos, errores = jobs.bulk_action("cancel", [q, r1])
        self.assertEqual(sorted(hechos), [q, r1])
        self.assertEqual(self.job(q)["status"], "canceled")
        self.assertEqual(self.job(r1)["cancel_requested"], 1)

    def test_cambiar_de_maquina_solo_lo_que_esta_en_cola(self):
        jobs.touch_worker("nas", encoders=["svt_av1"])
        q = self.add_job("q.mkv", worker="local")
        r = self.add_job("r.mkv", status="running")
        hechos, errores = jobs.bulk_action("worker", [q, r], worker="nas")
        self.assertEqual(hechos, [q])
        self.assertEqual(self.job(q)["worker"], "nas")
        self.assertEqual(errores[0]["id"], r)

    def test_accion_desconocida_y_api(self):
        with self.assertRaises(ValueError):
            jobs.bulk_action("borrar_todo", [1])
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        self.assertEqual(c.post("/api/jobs/bulk", json={"action": "x", "ids": [1]}).status_code, 400)
        self.assertEqual(c.post("/api/jobs/bulk", json={"action": "retry", "ids": []}).status_code, 400)
        e = self.add_job("e.mkv", status="error")
        with mock.patch.object(jobs, "start_worker"):
            d = c.post("/api/jobs/bulk", json={"action": "retry", "ids": [e]}).json()
        self.assertEqual(d, {"done": [e], "errors": []})

    def test_filtro_de_pausados(self):
        a = self.add_job("a.mkv", status="running", worker="nas", pause_requested=1)
        b = self.add_job("b.mkv", status="running", pause_manual=1)      # este servidor, a mano
        self.add_job("c.mkv", status="running", worker="nas")
        self.assertEqual(jobs.job_counts()["paused"], 2)
        self.assertEqual(sorted(j["id"] for j in jobs.list_jobs(50, "paused")), [a, b])

    def test_reanudar_cola_reanuda_tambien_lo_pausado_a_mano(self):
        self.addCleanup(jobs._save_hold, None)
        a_mano = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        jobs.pause(a_mano)
        jobs.hold_queue("drain")
        with mock.patch.object(jobs, "start_worker"):
            r = jobs.release_queue()
        self.assertEqual(r["resumed"], 1)
        self.assertEqual(self.job(a_mano)["pause_requested"], 0)

    def test_reintentar_un_a_revisar_borra_la_conversion_mala(self):
        out = os.path.join(OUT, "Peliculas", "mala.mkv")
        self.write(out, b"cortada")
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        mal = self.add_job("mala.mkv", status="done", verify_ok=0, out_path=out, ssim=0.9,
                           verify='[{"key":"duration","ok":false}]')
        bien = self.add_job("bien.mkv", status="done", verify_ok=1, out_path=out)
        sust = self.add_job("s.mkv", status="done", verify_ok=0, replaced=1)
        with mock.patch.object(jobs, "start_worker"):
            hechos, errores = jobs.bulk_action("retry", [mal, bien, sust])
        self.assertEqual(hechos, [mal])
        self.assertEqual(sorted(e["id"] for e in errores), [bien, sust])
        j = self.job(mal)
        self.assertEqual((j["status"], j["out_path"], j["verify_ok"], j["ssim"]), ("queued", None, None, None))
        self.assertFalse(os.path.exists(out))

    def test_al_principio_y_al_final(self):
        ids = [self.add_job(f"q{i}.mkv") for i in range(5)]
        hecho = self.add_job("h.mkv", status="done")
        movidos, errores = jobs.bulk_action("top", [ids[3], ids[4], hecho])
        self.assertEqual(movidos, [ids[3], ids[4]])
        self.assertEqual([e["id"] for e in errores], [hecho])
        orden = [j["id"] for j in jobs.list_jobs(50, "queued")]
        self.assertEqual(orden, [ids[3], ids[4], ids[0], ids[1], ids[2]])
        jobs.bulk_action("bottom", [ids[3]])
        orden = [j["id"] for j in jobs.list_jobs(50, "queued")]
        self.assertEqual(orden, [ids[4], ids[0], ids[1], ids[2], ids[3]])

    def test_el_bot_cuenta_toda_la_cola(self):
        from app import bot
        for i in range(260):
            self.add_job(f"q{i}.mkv", worker="nadie")
        txt = bot.status_text(estado={})
        self.assertIn("260", txt)


class TestAvisosAgrupados(Base):
    """Con una cola larga, Telegram no recibe un mensaje por conversión."""

    def setUp(self):
        super().setUp()
        self.sent = []
        for nombre, fn in (("notify", lambda t, **k: (self.sent.append(t), (True, None))[1]),
                           ("notify_msg", lambda t, **k: (self.sent.append(t), (len(self.sent), None))[1])):
            p = mock.patch.object(jobs, nombre, fn)
            p.start()
            self.addCleanup(p.stop)

    def fin(self, i, ok=True):
        job = {"id": i, "name": f"p{i}.mkv", "size": 1000}
        return jobs._notify_done_msg(job, f"✅ fin {i}", {"name": job["name"], "ok": ok,
                                                         "src": 1000, "out": 400})

    def test_los_tres_primeros_salen_y_el_resto_va_en_un_resumen(self):
        mids = [self.fin(i, ok=(i != 7)) for i in range(10)]
        self.assertEqual(self.sent, ["✅ fin 0", "✅ fin 1", "✅ fin 2"])
        self.assertEqual(mids[:3], [1, 2, 3])
        self.assertEqual(mids[3:], [None] * 7)           # sin mensaje propio que editar
        self.assertEqual(jobs.notify_flush(now=time.time() + 60), 0)      # aún no toca
        self.assertEqual(jobs.notify_flush(now=time.time() + 601), 1)
        resumen = self.sent[-1]
        self.assertIn("7 conversiones terminadas", resumen)
        self.assertIn("6 verificadas · 1 a revisar", resumen)
        self.assertIn("p7.mkv", resumen)
        self.assertIn("(60%)", resumen)
        self.assertEqual(len(self.sent), 4)              # 10 conversiones, 4 mensajes

    def test_mientras_hay_resumen_pendiente_no_sale_ninguno_suelto(self):
        for i in range(5):
            self.fin(i)
        ahora = time.time()
        with mock.patch.object(jobs.time, "time", return_value=ahora + 700):
            self.fin(99)                  # la ventana de los 3 primeros ya pasó…
        self.assertEqual(len(self.sent), 3)              # …pero hay resumen esperando
        jobs.notify_flush(force=True)
        self.assertIn("3 conversiones terminadas", self.sent[-1])

    def test_uno_solo_guardado_sale_tal_cual(self):
        for i in range(4):
            self.fin(i)
        jobs.notify_flush(force=True)
        self.assertEqual(self.sent[-1], "✅ fin 3")

    def test_con_cero_minutos_uno_por_conversion(self):
        settings.update({"notify_group_minutes": 0})
        for i in range(8):
            self.fin(i)
        self.assertEqual(len(self.sent), 8)

    def test_errores_en_cadena(self):
        for i in range(20):
            jobs.notify_event("error", f"❌ error {i}", {"name": f"e{i}.mkv", "why": "código 3"})
        self.assertEqual(len(self.sent), 3)
        jobs.notify_flush(force=True)
        self.assertIn("17 conversiones con error", self.sent[-1])
        self.assertIn("e3.mkv", self.sent[-1])
        self.assertIn("… y 12 más", self.sent[-1])

    def test_cada_tipo_lleva_su_cuenta_y_las_maquinas_no_se_agrupan(self):
        for i in range(5):
            self.fin(i)
        jobs.notify_event("error", "❌ uno", {"name": "x"})
        for i in range(6):
            jobs.notify_event("workers", f"⚠️ nas caído {i}")
        self.assertEqual(len(self.sent), 3 + 1 + 6)

    def test_pausas_con_su_casilla_y_agrupadas(self):
        for i in range(8):
            jobs.notify_event("pause", "⏸ <b>Conversión pausada</b>\nx" if i % 2 == 0
                              else "▶️ <b>Conversión reanudada</b>")
        self.assertEqual(len(self.sent), 3)
        jobs.notify_flush(force=True)
        self.assertIn("5 pausas y reanudaciones", self.sent[-1])
        self.assertIn("×", self.sent[-1])                 # las repetidas, contadas
        settings.update({"notify_pause": False})
        jobs.notify_event("pause", "⏸ otra")
        jobs.notify_flush(force=True)
        self.assertEqual(len(self.sent), 4)

    def test_balance_al_vaciarse_la_cola(self):
        a = self.add_job("a.mkv", status="done", verify_ok=1, size=1000, out_size=400)
        b = self.add_job("b.mkv", status="done", verify_ok=0, size=1000, out_size=600)
        c = self.add_job("c.mkv", status="error")
        cola = self.add_job("q.mkv", status="queued")
        jobs._queue_run_note(a)
        jobs._queue_run_note(b)
        self.assertEqual(self.sent, [])                   # aún queda uno en cola
        self.conn.execute("UPDATE jobs SET status='error' WHERE id=?", (cola,))
        self.conn.commit()
        jobs._queue_run_note(c)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Cola terminada", self.sent[0])
        self.assertIn("3 conversiones", self.sent[0])
        self.assertIn("1 verificadas · 1 a revisar · 1 con error", self.sent[0])
        self.assertIn("(50%)", self.sent[0])
        jobs._queue_run_note(c)                           # la cuenta empieza de cero
        self.assertEqual(len(self.sent), 1)

    def test_una_sola_conversion_no_manda_balance(self):
        a = self.add_job("a.mkv", status="done", verify_ok=1, size=1000, out_size=400)
        jobs._queue_run_note(a)
        self.assertEqual(self.sent, [])

    def test_telegram_pide_esperar_y_se_reintenta_una_vez(self):
        import io
        import urllib.error
        llamadas, esperas = [], []
        # `sleep` es global: los hilos que dejan otras pruebas también lo usan,
        # así que solo cuentan las esperas de este
        este, dormir = threading.get_ident(), time.sleep

        def sleep(s):
            if threading.get_ident() == este:
                esperas.append(s)
            else:
                dormir(s)

        def urlopen(url, data=None, timeout=0):
            llamadas.append(url)
            if len(llamadas) == 1:
                raise urllib.error.HTTPError(url, 429, "Too Many", {}, io.BytesIO(
                    b'{"ok":false,"description":"Too Many Requests","parameters":{"retry_after":2}}'))
            return io.BytesIO(b'{"ok":true,"result":{"message_id":5}}')
        settings.update({"telegram_token": "123:abc", "telegram_chat": "111"})
        with mock.patch("urllib.request.urlopen", side_effect=urlopen), \
             mock.patch.object(jobs.time, "sleep", sleep):
            res, err = jobs._tg_call("sendMessage", {"text": "x"})
        self.assertEqual((res, err), ({"message_id": 5}, None))
        self.assertEqual(len(llamadas), 2)
        self.assertEqual(esperas, [2.5])


class TestNoPerderDatos(Base):
    """Casos que perdían el original, la caché o dejaban ficheros huérfanos."""

    def setUp(self):
        super().setUp()
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)

    def test_dos_trabajos_del_mismo_fichero_no_se_sustituyen_juntos(self):
        settings.update({"keep_originals": True})
        self.write(os.path.join(LIB, "Peliculas", "Dup.mkv"), b"ORIGINAL")
        a = self.add_job("Dup.mkv", status="done", verify_ok=1, size=8,
                         out_path=self.write(os.path.join(OUT, "Peliculas", "Dup.mkv"), b"C1"))
        b = self.add_job("Dup.mkv", status="done", verify_ok=1, size=8,
                         out_path=self.write(os.path.join(OUT, "Peliculas", "Dup (1).mkv"), b"C2"))
        self.addCleanup(lambda: [os.path.exists(p) and os.remove(p) for p in (
            os.path.join(LIB, "Peliculas", "Dup.mkv"), os.path.join(OUT, "Peliculas", "Dup.mkv"),
            os.path.join(OUT, "Peliculas", "Dup (1).mkv"))])
        ok, errores = jobs.validate_replace([a, b])
        self.assertEqual([o["id"] for o in ok], [a])
        self.assertEqual(errores[0]["id"], b)
        self.assertIn("mismo fichero", errores[0]["error"])

    def test_la_copia_en_originales_no_se_pisa_nunca(self):
        settings.update({"keep_originals": True})
        src = self.write(os.path.join(LIB, "Peliculas", "Pisa.mkv"), b"CONVERSION-1")
        out = self.write(os.path.join(OUT, "Peliculas", "Pisa.mkv"), b"CONVERSION-2")
        jid = self.add_job("Pisa.mkv", status="done", verify_ok=1, size=12, out_path=out)
        self.addCleanup(lambda: os.path.exists(src) and os.remove(src))
        item, err = jobs._prepare_replace(jid)
        self.assertIsNone(err)
        # entre preparar y mover, otra sustitución dejó ahí el original de verdad
        self.write(item["backup"], b"ORIGINAL-DE-VERDAD")
        with mock.patch.object(jobs.scanner, "scan", lambda **k: None), \
             mock.patch.object(jobs, "notify_event", lambda *a, **k: None):
            ok, err = jobs._replace_one(item, notify_item=False)
        self.assertTrue(ok, err)
        d = os.path.dirname(item["backup"])
        with open(item["backup"], "rb") as fh:
            self.assertEqual(fh.read(), b"ORIGINAL-DE-VERDAD")
        with open(os.path.join(d, "Pisa (1).mkv"), "rb") as fh:
            self.assertEqual(fh.read(), b"CONVERSION-1")

    def test_reintentar_un_error_borra_el_trozo_que_dejo(self):
        out = self.write(os.path.join(OUT, "Peliculas", "trozo.mkv"), b"a medias")
        self.addCleanup(lambda: os.path.exists(out) and os.remove(out))
        jid = self.add_job("trozo.mkv", status="error", out_path=out)
        with mock.patch.object(jobs, "start_worker"):
            self.assertTrue(jobs.retry(jid))
        self.assertFalse(os.path.exists(out))
        self.assertIsNone(self.job(jid)["out_path"])


class TestEscaneoSinMontaje(Base):
    """Con la biblioteca sin montar, un escaneo no puede vaciar la caché."""

    def escanear(self, base):
        with mock.patch.object(scanner, "ROOT", base):
            scanner.state["running"] = False
            scanner.scan(force=False)
            limite = time.time() + 20          # el escaneo va en su hilo
            while scanner.state["running"] and time.time() < limite:
                time.sleep(0.02)
        return scanner.state.get("error")

    def filas(self):
        return {r["path"] for r in self.conn.execute("SELECT path FROM files")}

    def meter(self, path):
        self.conn.execute("INSERT INTO files (path, name, dir, size, mtime, ctime, vcodec, probe_ok)"
                          " VALUES (?,?,?,?,?,?,?,1)",
                          (path, os.path.basename(path), os.path.dirname(path), 5, 1.0, 1.0, "h264"))
        self.conn.commit()

    def test_raiz_vacia_conserva_todo(self):
        base = tempfile.mkdtemp(prefix="nomontada-")
        self.addCleanup(shutil.rmtree, base, True)
        self.meter(f"{base}/Peliculas/a.mkv")
        err = self.escanear(base)
        self.assertEqual(self.filas(), {f"{base}/Peliculas/a.mkv"})
        self.assertIn("sin montar", err)

    def test_un_montaje_caido_no_borra_lo_suyo_pero_lo_borrado_de_verdad_si(self):
        base = tempfile.mkdtemp(prefix="medio-")
        self.addCleanup(shutil.rmtree, base, True)
        os.makedirs(f"{base}/SSD")                       # montaje caído: carpeta vacía
        os.makedirs(f"{base}/HDD/Peliculas")
        open(f"{base}/HDD/Peliculas/sigue.mkv", "wb").close()
        self.meter(f"{base}/SSD/Series/x.mkv")
        self.meter(f"{base}/HDD/Peliculas/sigue.mkv")
        self.meter(f"{base}/HDD/Peliculas/borrado.mkv")
        self.escanear(base)
        self.assertEqual(self.filas(), {f"{base}/SSD/Series/x.mkv", f"{base}/HDD/Peliculas/sigue.mkv"})


class TestAgentesRobustos(Base):
    """Reinicios del servidor, contraseña activada y entregas repetidas."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM workers")
        self.conn.commit()

    def test_los_perfiles_de_los_agentes_no_piden_sesion(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app import auth
        settings.update({"auth_enabled": True})
        settings.update(auth.set_password("yo", "clave1234"))
        c = TestClient(app)
        self.assertEqual(c.get("/api/presets/file").status_code, 401)     # la de la web, sí
        r = c.get("/api/worker/presets")
        self.assertEqual(r.status_code, 200)
        self.assertIn("PresetList", r.text)

    def test_recien_arrancado_no_se_da_a_nadie_por_muerto(self):
        jobs.touch_worker("nas")
        self.conn.execute("UPDATE workers SET last_seen = ? WHERE name='nas'", (time.time() - 3600,))
        self.conn.commit()
        jid = self.add_job("a.mkv", status="running", worker="nas", started=time.time() - 4000)
        jobs._reap_stale(now=jobs._BOOT + 100)             # el servidor acaba de volver
        self.assertEqual(self.job(jid)["status"], "running")
        jobs._reap_stale(now=jobs._BOOT + 10000)           # ya ha tenido tiempo de dar señales
        self.assertEqual(self.job(jid)["status"], "queued")
        self.assertIn("dejó de responder", self.job(jid)["message"])

    def test_entrega_repetida_no_cierra_dos_veces(self):
        jid = self.add_job("a.mkv", status="running", worker="nas")
        cierres = []
        with mock.patch.object(jobs, "_close_job",
                               side_effect=lambda conn, job, *a, **k: (
                                   cierres.append(job["id"]),
                                   jobs._update(conn, job["id"], status="done"))), \
             mock.patch.object(jobs, "_wait_for_output"):
            self.assertEqual(jobs.worker_finish(jid, 0, wait=True), (True, None))
            self.assertEqual(jobs.worker_finish(jid, 0, wait=True), (True, None))    # el agente reintenta
        self.assertEqual(cierres, [jid])

    def test_tope_de_huecos_segun_la_version_del_agente(self):
        settings.update({"worker_slots": "viejo=10\nnuevo=10"})
        self.addCleanup(settings.update, {"worker_slots": ""})
        jobs.touch_worker("viejo", version="5")
        jobs.touch_worker("nuevo", version="6")
        st = {w["name"]: w for w in jobs.workers_status()}
        self.assertEqual((st["viejo"]["slots"], st["viejo"]["slots_set"], st["viejo"]["slots_cap"]), (8, 10, 8))
        self.assertEqual((st["nuevo"]["slots"], st["nuevo"]["slots_cap"]), (10, 16))


class TestCarrerasAlCancelar(Base):
    """Cancelar y arrancar un trabajo compiten: gana el primero y no se pisan."""

    def test_el_bucle_local_no_arranca_lo_que_se_cancelo_mientras_preparaba(self):
        jid = self.add_job("a.mkv")
        job = self.job(jid)

        def preparar(_job):                      # mientras lee las pistas, lo cancelan
            jobs.cancel(jid)
            return ["true"], os.path.join(OUT, "Peliculas", "a.mkv"), ""
        with mock.patch.object(jobs, "_build_cmd", side_effect=preparar), \
             mock.patch.object(jobs.subprocess, "Popen") as popen, \
             mock.patch.object(jobs, "_watch") as watch:
            jobs._run(job)
        popen.assert_not_called()
        watch.assert_not_called()
        self.assertEqual(self.job(jid)["status"], "canceled")

    def test_claim_no_entrega_lo_que_se_cancelo_mientras_preparaba(self):
        self.conn.execute("DELETE FROM workers")
        self.conn.commit()
        jobs.touch_worker("nas", encoders=["svt_av1"])
        jid = self.add_job("a.mkv", worker="nas")

        def preparar(_job):
            jobs.cancel(jid)
            return ["true"], "/tmp/x.mkv", ""
        with mock.patch.object(jobs, "_build_cmd", side_effect=preparar):
            self.assertIsNone(jobs.claim("nas"))
        self.assertEqual(self.job(jid)["status"], "canceled")

    def test_cancelar_lo_que_acaba_de_empezar_en_un_agente(self):
        jid = self.add_job("a.mkv", worker="nas")
        real = jobs._update_if

        def justo_antes(conn, job_id, _was, **fields):
            if fields.get("status") == "canceled":           # el agente lo reclama ahora
                jobs._update(conn, job_id, status="running")
            return real(conn, job_id, _was, **fields)
        with mock.patch.object(jobs, "_update_if", side_effect=justo_antes):
            self.assertTrue(jobs.cancel(jid))
        j = self.job(jid)
        self.assertEqual((j["status"], j["cancel_requested"]), ("running", 1))   # se lo pide al agente


class TestAjustesAvisan(Base):
    """Lo que Ajustes descarta o cambia se devuelve para que la web lo diga."""

    def guardar(self, **values):
        from fastapi.testclient import TestClient
        from app.main import app
        r = TestClient(app).put("/api/settings", json={"values": values})
        return r, {n["key"]: n["text"] for n in (r.json().get("notes") or [])}

    def test_sin_cambios_raros_no_hay_notas(self):
        r, notas = self.guardar(scan_workers=4, ssim_min=0.9, audio_langs="spa, ENG")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(notas, {})
        self.assertEqual(settings.get("audio_langs"), "spa,eng")

    def test_numeros_fuera_de_rango_se_ajustan_y_se_dice(self):
        _r, notas = self.guardar(scan_workers=99, scan_interval_hours=0.5, ssim_min=3,
                                 worker_slots="nas=20", worker_watts="nas=9000")
        self.addCleanup(settings.update, {"scan_workers": 6, "scan_interval_hours": 6,
                                          "ssim_min": 0.95})
        self.assertEqual(settings.get("scan_workers"), 16)
        self.assertEqual(settings.get("scan_interval_hours"), 1)     # no 0, que lo apagaría
        self.assertEqual(settings.get("worker_slots"), "nas=16")
        self.assertEqual(settings.get("worker_watts"), "nas=5000")
        self.assertEqual(set(notas), {"scan_workers", "scan_interval_hours", "ssim_min",
                                      "worker_slots", "worker_watts"})
        self.assertIn("16", notas["worker_slots"])

    def test_textos_que_no_valen_se_dicen(self):
        settings.update({"public_url": "http://antes", "telegram_chat": "111"})
        _r, notas = self.guardar(public_url="midominio.com", telegram_chat="mi grupo",
                                 audio_langs="spa, español, 123", bench_urls="no-es-url\nhttp://a/b.mkv")
        self.assertEqual(settings.get("public_url"), "http://antes")
        self.assertEqual(settings.get("telegram_chat"), "111")
        self.assertEqual(settings.get("audio_langs"), "spa")
        self.assertEqual(set(notas), {"public_url", "telegram_chat", "audio_langs", "bench_urls"})
        self.assertIn("español", notas["audio_langs"])

    def test_cambiar_el_usuario_sin_contrasena_no_apaga_el_acceso(self):
        from app import auth
        settings.update({"auth_enabled": True})
        settings.update(auth.set_password("yo", "clave1234"))
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        c.post("/api/login", json={"user": "yo", "password": "clave1234"})
        r = c.put("/api/settings", json={"values": {"auth_user": "otro"}})
        self.assertEqual(r.status_code, 400)
        self.assertIn("contraseña", r.json()["detail"])
        self.assertTrue(settings.get("auth_enabled"))
        self.assertTrue(auth.check("yo", "clave1234"))
        r = c.put("/api/settings", json={"values": {"auth_user": "otro", "auth_pass": "nueva12345"}})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(auth.check("otro", "nueva12345"))

    def test_perfil_por_defecto_de_ajustes(self):
        from fastapi.testclient import TestClient
        from app.main import app
        c = TestClient(app)
        todos = c.get("/api/presets").json()
        otro = [p["full"] for p in todos["presets"] if p["full"] != todos["default"]]
        if not otro:
            self.skipTest("solo hay un perfil de prueba")
        settings.update({"default_preset": otro[0]})
        self.addCleanup(settings.update, {"default_preset": ""})
        self.assertEqual(c.get("/api/presets").json()["default"], otro[0])
        settings.update({"default_preset": "No/Existe"})
        self.assertEqual(c.get("/api/presets").json()["default"], todos["default"])


class TestColaCoherente(Base):
    """Orden al encolar, duplicados, reanudar con Jellyfin y deshacer."""

    def setUp(self):
        super().setUp()
        self.addCleanup(jobs._save_hold, None)
        self.addCleanup(shutil.rmtree, os.path.join(LIB, jobs.ORIGINALS_NAME), True)

    def encolar(self, *nombres, worker="nadie"):
        rutas = [self.write(os.path.join(LIB, "Peliculas", n), b"A") for n in nombres]
        for r in rutas:
            self.addCleanup(lambda r=r: os.path.exists(r) and os.remove(r))
        with mock.patch.object(jobs, "encoder_problem", return_value=None), \
             mock.patch.object(jobs, "start_worker"):
            return jobs.enqueue(rutas, PRESET, worker=worker)

    def test_lo_nuevo_va_al_final_aunque_se_haya_reordenado(self):
        ids, _ = self.encolar(*[f"o{i}.mkv" for i in range(30)])
        jobs.move_job(ids[5], "up")                  # renumera 0, 10, 20…
        nuevo, _ = self.encolar("nuevo.mkv")
        orden = [j["id"] for j in jobs.list_jobs(100, "queued")]
        self.assertEqual(orden[-1], nuevo[0])
        self.assertEqual(orden[4], ids[5])           # y el movido, donde se dejó

    def test_mover_con_varias_maquinas_sigue_el_orden_que_se_ve(self):
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        a = self.add_job("a.mkv", worker="nas")
        b = self.add_job("b.mkv", worker="pc")
        c = self.add_job("c.mkv", worker="nas")
        d = self.add_job("d.mkv", worker="pc")
        ver = lambda: [j["id"] for j in jobs.list_jobs(50, "queued")]
        self.assertEqual(ver(), [a, b, c, d])
        self.assertTrue(jobs.move_job(c, "up")[0])           # sube un puesto, sobre el de «pc»
        self.assertEqual(ver(), [a, c, b, d])
        self.assertTrue(jobs.move_job(c, "up")[0])           # y otro: ya va antes que a en «nas»
        self.assertEqual(ver(), [c, a, b, d])
        self.assertEqual(jobs._first_doable(self.conn, "nas")["id"], c)
        self.assertEqual(jobs._first_doable(self.conn, "pc")["id"], b)       # «pc» no se ha barajado
        self.assertFalse(jobs.move_job(c, "up")[0])
        self.assertTrue(jobs.move_job(d, "up")[0])
        self.assertEqual(ver(), [c, a, d, b])

    def test_dice_lo_que_no_encola_y_por_que(self):
        ids, sk = self.encolar("a.mkv", "b.mkv")
        self.assertEqual(sk, [])
        self.conn.execute("UPDATE jobs SET status='done', verify_ok=1 WHERE id=?", (ids[1],))
        self.conn.commit()
        ids2, sk = self.encolar("a.mkv", "b.mkv", "c.mkv")
        self.assertEqual(len(ids2), 1)
        self.assertEqual({(os.path.basename(s["path"]), s["reason"]) for s in sk},
                         {("a.mkv", "queued"), ("b.mkv", "done")})
        # ya sustituido: se puede volver a convertir
        self.conn.execute("UPDATE jobs SET replaced=1 WHERE id=?", (ids[1],))
        self.conn.commit()
        ids3, sk = self.encolar("b.mkv")
        self.assertEqual((len(ids3), sk), (1, []))

    def test_reanudar_cola_con_jellyfin_activo_no_deja_nada_pausado_para_siempre(self):
        a = self.add_job("a.mkv", status="running", worker="nas", started=time.time())
        jobs.hold_queue("freeze")
        self.assertEqual(self.job(a)["pause_manual"], 1)
        with mock.patch.object(jobs, "jf_pause", return_value=True), \
             mock.patch.object(jobs, "jf_action", return_value="suspend"), \
             mock.patch.object(jobs, "jellyfin_state", return_value={"busy": True, "why": "x"}), \
             mock.patch.object(jobs, "start_worker"):
            r = jobs.release_queue()
        self.assertEqual(r, {"resumed": 0, "waiting": 1, "failed": []})
        j = self.job(a)
        self.assertEqual((j["pause_manual"], j["pause_auto"], j["pause_requested"]), (0, 1, 1))
        # cuando Jellyfin termina, se reanuda solo
        jobs._jellyfin_auto(self.conn, False, None, "suspend")
        self.assertEqual(self.job(a)["pause_requested"], 0)

    def test_deshacer_depende_de_la_copia_y_no_del_ajuste_de_hoy(self):
        settings.update({"keep_originals": True})
        src = self.write(os.path.join(LIB, "Peliculas", "U.mkv"), b"ORIGINAL")
        out = self.write(os.path.join(OUT, "Peliculas", "U.mkv"), b"CONV")
        self.addCleanup(lambda: [os.path.exists(p) and os.remove(p) for p in (src, out)])
        jid = self.add_job("U.mkv", status="done", verify_ok=1, size=8, out_path=out)
        item, _err = jobs._prepare_replace(jid)
        with mock.patch.object(jobs.scanner, "scan", lambda **k: None), \
             mock.patch.object(jobs, "notify_event", lambda *a, **k: None):
            self.assertTrue(jobs._replace_one(item, notify_item=False)[0])
            self.assertTrue(self.job(jid)["backup_path"])
            self.assertIs(jobs.job_has_backup(self.job(jid)), True)
            settings.update({"keep_originals": False})       # se desmarca después
            ok, err = jobs.undo_replace(jid)
        self.assertTrue(ok, err)
        with open(src, "rb") as fh:
            self.assertEqual(fh.read(), b"ORIGINAL")

    def sustituido(self, nombre, dias, conversion=True):
        """Trabajo sustituido hace `dias` días, con su copia en _Originales."""
        copia = self.write(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas", nombre), b"ORIGINAL")
        nuevo = os.path.join(LIB, "Peliculas", os.path.splitext(nombre)[0] + ".mkv")
        if conversion:
            self.write(nuevo, b"CONV")
            self.addCleanup(lambda: os.path.exists(nuevo) and os.remove(nuevo))
        jid = self.add_job(nombre, status="done", verify_ok=1, replaced=1, backup_path=copia,
                           replaced_at=time.time() - dias * 86400,
                           out_path=os.path.join(OUT, "Peliculas", os.path.basename(nuevo)),
                           message=f"original sustituido (copia en {jobs.ORIGINALS_NAME})")
        return jid, copia, nuevo

    def test_las_copias_caducan_a_los_dias_de_ajustes(self):
        vieja, c_vieja, conv = self.sustituido("Vieja.mpg", 4)
        nueva, c_nueva, _ = self.sustituido("Nueva.mpg", 2)
        ajena = self.write(os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas", "ajena.mkv"), b"X")
        settings.update({"originals_keep_days": 0})
        self.assertIsNone(jobs.purge_expired_originals())          # 0 = para siempre
        self.assertTrue(os.path.exists(c_vieja))
        settings.update({"originals_keep_days": 3})
        r = jobs.purge_expired_originals()
        self.assertEqual((r["deleted"], r["freed"], r["errors"]), (1, 8, []))
        self.assertFalse(os.path.exists(c_vieja))
        self.assertTrue(os.path.exists(conv))                      # la conversión no se toca
        self.assertTrue(os.path.exists(c_nueva) and os.path.exists(ajena))
        self.assertIs(jobs.job_has_backup(self.job(vieja)), False)
        self.assertIs(jobs.job_has_backup(self.job(nueva)), True)
        self.assertIn("se borró el original", jobs.undo_replace(vieja)[1])

    def test_no_se_borra_la_copia_si_falta_la_conversion(self):
        jid, copia, _ = self.sustituido("Unica.mpg", 30, conversion=False)
        self.assertEqual(jobs.purge_originals()["deleted"], 0)
        self.assertTrue(os.path.exists(copia))
        self.assertIs(jobs.job_has_backup(self.job(jid)), True)
        self.assertEqual(jobs.saved_originals(), {"count": 0, "size": 0, "orphan": 1})

    def test_no_se_borra_nada_fuera_de_originales(self):
        jid, _copia, nuevo = self.sustituido("Fuera.mpg", 30)
        self.conn.execute("UPDATE jobs SET backup_path = ? WHERE id = ?", (nuevo, jid))
        self.conn.commit()
        self.assertEqual(jobs.purge_originals()["deleted"], 0)
        self.assertTrue(os.path.exists(nuevo))

    def test_la_retencion_no_deja_copias_sin_dueno(self):
        jid, copia, _ = self.sustituido("Ret.mpg", 5)
        settings.update({"retention_days": 1, "originals_keep_days": 10})
        self.assertEqual(jobs.prune_finished(), 0)
        settings.update({"originals_keep_days": 3})
        jobs.purge_expired_originals()
        self.assertEqual(jobs.prune_finished(), 1)
        self.assertIsNone(self.job(jid))
        self.assertFalse(os.path.exists(copia))

    def test_la_retencion_no_pierde_copias_si_no_caducan(self):
        jid, copia, _ = self.sustituido("Siempre.mpg", 5)
        settings.update({"retention_days": 1, "originals_keep_days": 0})
        self.assertEqual(jobs.prune_finished(), 0)
        self.assertIsNotNone(self.job(jid))
        self.assertEqual(jobs.saved_originals()["count"], 1)
        self.assertEqual(jobs.purge_originals()["deleted"], 1)
        self.assertEqual(jobs.prune_finished(), 1)
        self.assertIsNone(self.job(jid))

    def test_un_enlace_en_originales_no_saca_la_purga_fuera(self):
        fuera = tempfile.mkdtemp(prefix="fuera-")
        self.addCleanup(shutil.rmtree, fuera, True)
        victima = self.write(os.path.join(fuera, "V.mpg"), b"ORIGINAL")
        jid, _copia, _ = self.sustituido("V.mpg", 30)
        carpeta = os.path.join(LIB, jobs.ORIGINALS_NAME, "Peliculas")
        shutil.rmtree(carpeta)
        os.symlink(fuera, carpeta)
        self.addCleanup(lambda: os.path.islink(carpeta) and os.unlink(carpeta))
        self.assertEqual(jobs.saved_originals(), {"count": 0, "size": 0, "orphan": 0})
        self.assertEqual(jobs.purge_originals()["deleted"], 0)
        self.assertTrue(os.path.exists(victima))

    def test_borrar_copias_ahora_pide_confirmacion(self):
        from app.main import app
        from fastapi.testclient import TestClient
        c = TestClient(app)
        _jid, copia, _ = self.sustituido("Ya.mpg", 0)
        self.assertEqual(c.get("/api/originals").json(), {"count": 1, "size": 8, "orphan": 0})
        self.assertEqual(c.post("/api/originals/purge", json={}).status_code, 400)
        self.assertTrue(os.path.exists(copia))
        self.assertEqual(c.post("/api/originals/purge", json={"confirm": True}).json()["deleted"], 1)
        self.assertFalse(os.path.exists(copia))

    def test_sin_copia_lo_dice(self):
        jid = self.add_job("S.mkv", status="done", verify_ok=1, replaced=1,
                           out_path=os.path.join(OUT, "Peliculas", "S.mkv"),
                           message="original sustituido (original borrado)")
        self.write(os.path.join(LIB, "Peliculas", "S.mkv"), b"C")
        self.addCleanup(os.remove, os.path.join(LIB, "Peliculas", "S.mkv"))
        self.assertIs(jobs.job_has_backup(self.job(jid)), False)
        ok, err = jobs.undo_replace(jid)
        self.assertFalse(ok)
        self.assertIn("se borró el original", err)

    def test_la_lista_de_la_web_no_carga_logs_ni_comandos(self):
        a = self.add_job("a.mkv", status="error", log="linea\n" * 30, cmd='["x"]')
        b = self.add_job("b.mkv", status="error", log="otro")
        filas = {j["id"]: j for j in jobs.list_jobs(50, "", logs={b})}
        self.assertEqual(filas[a]["log"], "…")
        self.assertEqual(filas[b]["log"], "otro")
        self.assertNotIn("cmd", filas[a])
        self.assertIn("linea", jobs.list_jobs(50)[1]["log"] + jobs.list_jobs(50)[0]["log"])   # sin `logs`, como siempre

    def test_no_se_quitan_perfiles_importados_que_usa_la_cola(self):
        jobs._clear_imported()
        self.addCleanup(jobs._clear_imported)
        res, err = jobs.import_presets({"PresetName": "Mío", "VideoEncoder": "x265"})
        self.assertIsNone(err)
        self.add_job("p.mkv", preset="Mío", preset_full="Importados/Mío")
        ok, err = jobs.clear_imported()
        self.assertFalse(ok)
        self.assertIn("1 trabajo", err)
        self.assertEqual(len(jobs.imported_nodes()), 1)
        _res, err = jobs.import_presets({"PresetName": "Otro", "VideoEncoder": "x265"}, replace=True)
        self.assertIn("sin perfil", err)


class TestLotes(Base):
    """Lotes de sustituir y deshacer: se pueden parar y no se pisan."""

    def setUp(self):
        super().setUp()
        self.addCleanup(jobs._set, replacing=None)

    def test_parar_un_lote_deja_el_resto_sin_tocar(self):
        ids = [self.add_job(f"l{i}.mkv", status="done", verify_ok=1) for i in range(4)]
        items = [{"job": self.job(i), "backup": None, "src_rw": "/x"} for i in ids]
        hechos = []

        def uno(item, notify_item=True):
            hechos.append(item["job"]["id"])
            if len(hechos) == 2:
                self.assertTrue(jobs.stop_replace())          # «Parar» durante el segundo
            return True, None
        jobs._set(replacing={"ids": ids, "total": 4, "index": 0})
        avisos = []
        with mock.patch.object(jobs, "_replace_one", side_effect=uno), \
             mock.patch.object(jobs.scanner, "scan", lambda **k: None), \
             mock.patch.object(jobs, "_media_refresh_async"), \
             mock.patch.object(jobs, "notify_event", lambda k, t, *a: avisos.append(t)):
            jobs._do_replace_batch(items)
        self.assertEqual(hechos, ids[:2])                     # el segundo se termina; el resto, no
        self.assertIn("2 sin sustituir", avisos[-1])
        self.assertIsNone(jobs.status()["replace"])

    def test_no_se_quita_de_la_cola_lo_que_espera_turno_en_el_lote(self):
        ids = [self.add_job(f"l{i}.mkv", status="done", verify_ok=1) for i in range(3)]
        jobs._set(replacing={"ids": ids, "total": 3, "index": 2})
        borrados, omitidos, _f = jobs.delete_many(ids, keep_output=True)
        self.assertEqual(borrados, [ids[0]])                  # el que ya pasó, sí
        self.assertEqual(sorted(o["id"] for o in omitidos), ids[1:])
        self.assertIn("sustitución en curso", omitidos[0]["error"])

    def test_deshacer_varios_va_en_segundo_plano_y_no_se_lanza_dos_veces(self):
        ids = [self.add_job(f"u{i}.mkv", status="done", verify_ok=1, replaced=1) for i in range(3)]
        suelto = self.add_job("no.mkv", status="done", verify_ok=1)
        llamados, paso = [], threading.Event()

        def deshacer(jid):
            llamados.append(jid)
            paso.wait(5)
            return True, None
        with mock.patch.object(jobs, "undo_replace", side_effect=deshacer):
            hechos, errores = jobs.bulk_action("undo", ids + [suelto])
            self.assertEqual(hechos, ids)
            self.assertEqual([e["id"] for e in errores], [suelto])
            self.assertEqual(jobs.status()["replace"]["mode"], "undo")
            otra, err2 = jobs.bulk_action("undo", ids)        # segundo toque
            self.assertEqual(otra, [])
            self.assertIn("en curso", err2[0]["error"])
            paso.set()
            limite = time.time() + 5
            while jobs.status()["replace"] and time.time() < limite:
                time.sleep(0.02)
        self.assertEqual(llamados, ids)                       # una sola pasada

    def test_la_prueba_de_velocidad_va_delante_y_se_puede_cancelar(self):
        self.conn.execute("DELETE FROM jobs")
        self.conn.execute("DELETE FROM workers")       # sin codificadores declarados por otra prueba
        self.conn.commit()
        cola = [self.add_job(f"q{i}.mkv", worker="nas", priority=10 * (i + 1)) for i in range(3)]
        clip = self.write(os.path.join(OUT, ".benchmark", "c.mp4"), b"x")
        self.addCleanup(shutil.rmtree, os.path.join(OUT, ".benchmark"), True)
        with mock.patch.object(jobs, "_bench_plan", return_value=[("h264", "720p", "http://x/c.mp4")]), \
             mock.patch.object(jobs, "ensure_bench_clip", return_value=clip), \
             mock.patch.object(jobs, "_probe_duration", return_value=10.0), \
             mock.patch.object(jobs, "_prep"):
            ids = jobs._bench_run("nas", PRESET, ["h264"])
        prio = self.job(ids[0])["priority"]
        self.assertLess(prio, 10)                             # antes que toda la cola
        self.assertEqual(jobs._first_doable(self.conn, "nas")["id"], ids[0])
        self.assertEqual(jobs.cancel_benchmark("nas"), ids)
        self.assertEqual(self.job(ids[0])["status"], "canceled")
        self.assertEqual([self.job(i)["status"] for i in cola], ["queued"] * 3)


@unittest.skipUnless(hasattr(os, "killpg"), "señales POSIX")
class TestVariasLocalesALaVez(Base):
    """Este servidor también puede convertir varios a la vez: cada trabajo
    lleva su propio estado (proceso, pausa, cancelación)."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        self.addCleanup(jobs._local.clear)
        self.addCleanup(jobs._set, shutting=False, paused=None)

    def proceso(self):
        import subprocess
        p = subprocess.Popen(["sleep", "30"], start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        return p

    def en_marcha(self, name):
        p = self.proceso()
        jid = self.add_job(name, status="running", pid=p.pid, started=time.time())
        jobs._register_local(self.job(jid), p.pid)
        return jid, p

    def test_dos_trabajos_se_lanzan_y_se_cierran_cada_uno_por_su_lado(self):
        a, b = self.add_job("a.mkv"), self.add_job("b.mkv")
        cierres, listo = [], threading.Event()

        def cerrar(conn, job, rc, *args, **kw):
            cierres.append((job["id"], rc))
            if len(cierres) == 2:
                listo.set()
        with mock.patch.object(jobs, "_build_cmd", side_effect=lambda job: (
                ["sleep", "1"], os.path.join(OUT, "Peliculas", f"{job['id']}.mkv"), "")), \
             mock.patch.object(jobs, "_close_job", side_effect=cerrar), \
             mock.patch.object(jobs, "_nice", side_effect=lambda c: c):
            jobs._run(self.job(a))
            jobs._run(self.job(b))
            self.assertEqual(jobs.local_running(), [a, b])           # las dos a la vez
            st = jobs.status()
            self.assertEqual((st["job_ids"], st["job_id"]), ([a, b], a))
            self.assertEqual([self.job(j)["status"] for j in (a, b)], ["running", "running"])
            self.assertTrue(listo.wait(20), "no terminaron")
            limite = time.time() + 5
            while jobs.local_running() and time.time() < limite:
                time.sleep(0.05)
        self.assertEqual(sorted(cierres), [(a, 0), (b, 0)])
        self.assertEqual(jobs.local_running(), [])                   # los huecos, libres

    def test_pausar_uno_no_toca_al_otro(self):
        a, pa = self.en_marcha("a.mkv")
        b, pb = self.en_marcha("b.mkv")
        ok, err = jobs.pause(a)
        self.assertTrue(ok, err)
        st = jobs.status()
        self.assertEqual(st["local_paused"], [a])
        self.assertIsNone(st["paused"])                 # con b convirtiendo no hay «en pausa» general
        self.assertEqual({j["id"]: j["paused"] for j in jobs.job_briefs(ids=[a, b])}, {a: True, b: False})
        time.sleep(0.3)
        jobs._mark_resumed(b)                           # b nunca estuvo en pausa
        self.assertGreater(jobs._paused_seconds(a), 0.2)
        self.assertEqual(jobs._paused_seconds(b), 0.0)
        jobs.pause(b)
        self.assertEqual(jobs.status()["paused"], "pausa manual")     # ahora sí: todo congelado
        ok, err = jobs.resume(a)
        self.assertTrue(ok, err)
        self.assertEqual(jobs.status()["local_paused"], [b])

    def test_cancelar_uno_no_toca_al_otro(self):
        a, pa = self.en_marcha("a.mkv")
        b, pb = self.en_marcha("b.mkv")
        self.addCleanup(lambda: os.path.exists(jobs._cancel_flag(a)) and os.remove(jobs._cancel_flag(a)))
        self.assertTrue(jobs.cancel(a))
        pa.wait(5)
        self.assertIsNotNone(pa.returncode)
        self.assertIsNone(pb.poll())                    # b sigue vivo
        with jobs._lock:
            self.assertTrue(jobs._local[a]["stop"])
            self.assertFalse(jobs._local[b]["stop"])

    def test_parar_el_contenedor_reencola_todos(self):
        import tempfile
        flag = os.path.join(tempfile.mkdtemp(prefix="stop-"), "stop-app")
        open(flag, "w").close()
        a, pa = self.en_marcha("a.mkv")
        b, pb = self.en_marcha("b.mkv")
        with mock.patch.object(jobs, "STOP_FLAG", flag):
            self.assertTrue(jobs.on_shutdown())
        pa.wait(5), pb.wait(5)
        self.assertEqual([self.job(j)["status"] for j in (a, b)], ["queued", "queued"])

    def test_el_reparto_respeta_los_huecos_de_este_servidor(self):
        settings.update({"worker_slots": "local=2"})
        self.addCleanup(settings.update, {"worker_slots": ""})
        ids = [self.add_job(f"q{i}.mkv") for i in range(4)]
        lanzados = []

        class Basta(Exception):
            pass

        def lanzar(job):
            lanzados.append(job["id"])
            jobs._update(self.conn, job["id"], status="running")
            with jobs._lock:
                jobs._local[job["id"]] = {"pid": None}

        def dormir(_s):
            if len(lanzados) >= 2:
                raise Basta                              # lleno: espera en vez de lanzar otro
        with mock.patch.object(jobs, "_run", side_effect=lanzar), \
             mock.patch.object(jobs, "_reap_stale"), \
             mock.patch.object(jobs.time, "sleep", side_effect=dormir):
            with self.assertRaises(Basta):
                jobs._loop()
        self.assertEqual(lanzados, ids[:2])
        self.assertEqual(jobs.workers_status()[0]["slots"], 2)

    def test_con_varios_huecos_la_calidad_no_espera_a_vaciar_la_cola(self):
        with mock.patch.dict(jobs._local, {7: {"pid": 1}}):
            self.assertTrue(jobs._local_busy_for_ssim())             # con un hueco, se espera
            settings.update({"worker_slots": "local=3"})
            self.addCleanup(settings.update, {"worker_slots": ""})
            self.assertFalse(jobs._local_busy_for_ssim())


class TestCierreEnSegundoPlano(Base):
    """El agente entrega y se le contesta ya; verificar va aparte y, si la app
    se reinicia a mitad, se retoma."""

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM jobs")
        self.conn.execute("DELETE FROM workers")
        self.conn.commit()
        self.addCleanup(jobs._closing.clear)

    def test_la_entrega_no_espera_a_la_verificacion(self):
        jid = self.add_job("a.mkv", status="running", worker="nas", started=time.time() - 700)
        soltar, cerrados = threading.Event(), []

        def cerrar(conn, job, rc, *a, **k):
            soltar.wait(5)                              # una verificación lenta
            cerrados.append((job["id"], rc))
            jobs._update(conn, job["id"], status="done")
        with mock.patch.object(jobs, "_close_job", side_effect=cerrar), \
             mock.patch.object(jobs, "_wait_for_output"):
            t0 = time.time()
            self.assertEqual(jobs.worker_finish(jid, 0, "linea 1\nlinea 2"), (True, None))
            self.assertLess(time.time() - t0, 1.0)      # contesta enseguida
            j = self.job(jid)
            self.assertEqual((j["status"], j["finish_rc"], j["progress"]), ("running", 0, 100.0))
            self.assertIn("comprobando", j["message"])
            # mientras se cierra, el latido del agente (que ya no lo lleva) no lo da por perdido
            jobs.touch_worker("nas", version="6", job_ids=[])
            jobs._reap_stale(now=jobs._BOOT + 99999)
            self.assertEqual(self.job(jid)["status"], "running")
            self.assertEqual(jobs.worker_finish(jid, 0), (True, None))    # entrega repetida
            soltar.set()
            limite = time.time() + 5
            while jid in jobs._closing and time.time() < limite:
                time.sleep(0.02)
        self.assertEqual(cerrados, [(jid, 0)])          # una sola vez
        j = self.job(jid)
        self.assertEqual((j["status"], j["finish_rc"]), ("done", None))

    def test_al_arrancar_se_retoma_lo_entregado_sin_cerrar(self):
        entregado = self.add_job("a.mkv", status="running", worker="nas", finish_rc=0, log="x")
        normal = self.add_job("b.mkv", status="running", worker="nas")
        cerrados = []
        with mock.patch.object(jobs, "_close_job",
                               side_effect=lambda conn, job, rc, *a, **k: (
                                   cerrados.append(job["id"]),
                                   jobs._update(conn, job["id"], status="done"))), \
             mock.patch.object(jobs, "_wait_for_output"):
            self.assertEqual(jobs._resume_closings(), [entregado])
            limite = time.time() + 5
            while jobs._closing and time.time() < limite:
                time.sleep(0.02)
        self.assertEqual(cerrados, [entregado])
        self.assertEqual(self.job(normal)["status"], "running")

    def test_un_error_del_agente_se_cierra_como_error(self):
        jid = self.add_job("a.mkv", status="running", worker="nas")
        with mock.patch.object(jobs, "notify_event"), mock.patch.object(jobs, "_queue_run_note"):
            jobs.worker_finish(jid, 3, "fallo de HandBrake", wait=True)
        j = self.job(jid)
        self.assertEqual((j["status"], j["finish_rc"]), ("error", None))
        self.assertIn("código 3", j["message"])


class TestPendientesSinLoYaHecho(Base):
    """Pendientes no cuenta lo que ya está en cola ni lo convertido sin sustituir."""

    def setUp(self):
        super().setUp()
        ahora = time.time()
        self.rutas = [f"{LIB}/Pend/p{i}.mkv" for i in range(6)]
        self.conn.executemany(
            "INSERT INTO files (path, name, dir, size, duration, vcodec, width, height, fps,"
            " mtime, ctime, probe_ok) VALUES (?,?,?,?,?,?,?,?,?,?,?,1)",
            [(p, os.path.basename(p), f"{LIB}/Pend", 1000, 3600.0, "h264", 1920, 1080, 25.0,
              ahora, ahora) for p in self.rutas])
        self.conn.commit()

    def pedir(self, **extra):
        from fastapi.testclient import TestClient
        from app.main import app
        return TestClient(app).get("/api/pending", params={"path": "Pend", **extra}).json()

    def test_descuenta_lo_que_esta_en_cola_y_lo_convertido(self):
        self.assertEqual(self.pedir()["total"]["count"], 6)
        self.add_job("p0.mkv", path=self.rutas[0])                                  # en cola
        self.add_job("p1.mkv", path=self.rutas[1], status="running")
        self.add_job("p2.mkv", path=self.rutas[2], status="done", verify_ok=1)      # sin sustituir
        self.add_job("p3.mkv", path=self.rutas[3], status="done", verify_ok=1, replaced=1)
        self.add_job("p4.mkv", path=self.rutas[4], status="error")
        d = self.pedir()
        self.assertEqual(d["total"]["count"], 3)          # p3 (ya sustituido), p4 (falló) y p5
        self.assertEqual((d["in_queue"], d["converted"]), (2, 1))

    def test_las_horas_cuentan_las_conversiones_a_la_vez(self):
        est = {"target": "av1", "ratio": 0.5, "ratios": {}, "samples": 3, "preset": True,
               "worker": True, "speed": 1.0, "throughput": 1920 * 1080 * 25.0}
        with mock.patch.object(jobs, "estimates", return_value=est):
            una = self.pedir(worker="nas")["total"]["hours"]
            settings.update({"worker_slots": "nas=3"})
            self.addCleanup(settings.update, {"worker_slots": ""})
            d = self.pedir(worker="nas")
        self.assertEqual(una, 6.0)                        # 6 ficheros de 1 h a velocidad 1×
        self.assertEqual((d["total"]["hours"], d["slots"]), (2.0, 3))


class TestVisionadoAlSustituir(Base):
    """Al sustituir con cambio de extensión Jellyfin ve un ítem nuevo (otro id)
    y se pierde el visto de cada usuario: se apunta antes y se devuelve después."""

    def setUp(self):
        super().setUp()
        settings.update({"jellyfin_url": "http://jf", "jellyfin_key": "k"})
        self.items = [{"Id": "old00000", "Path": "/Videos/Peliculas/Otra.avi"}]
        self.usuarios = [{"Id": "u1"}, {"Id": "u2"}, {"Id": "u3"}]
        self.uds = {
            ("u1", "old00000"): {"Played": True, "PlayCount": 2, "PlaybackPositionTicks": 0,
                                 "IsFavorite": False, "LastPlayedDate": "2026-01-02T03:04:05Z"},
            ("u2", "old00000"): {"Played": False, "PlayCount": 0, "PlaybackPositionTicks": 50000000,
                                 "IsFavorite": True, "LastPlayedDate": None},
            ("u3", "old00000"): {"Played": False, "PlayCount": 0, "PlaybackPositionTicks": 0,
                                 "IsFavorite": False, "LastPlayedDate": None},
        }
        self.posts = []

    def api(self, method, path, body=None, timeout=15):
        if path.startswith("/Items?"):
            return {"Items": self.items}
        if path == "/Users":
            return self.usuarios
        if path.startswith("/Users/"):
            uid, iid = path.split("/")[2], path.split("/")[4]
            return {"UserData": self.uds.get((uid, iid), {})}
        if method == "POST" and path.startswith("/UserItems/"):
            iid = path.split("/")[2]
            uid = path.split("userId=")[1]
            self.posts.append((uid, iid, body))
            self.uds[(uid, iid)] = dict(self.uds.get((uid, iid), {}), **body)
            return {"Played": True}
        return {}

    def test_apunta_solo_los_que_tienen_datos(self):
        with mock.patch.object(jobs, "_jf_api", self.api):
            snap = jobs.jellyfin_watch_snapshot("Peliculas/Otra.avi")
        self.assertEqual(snap["item"], "old00000")
        self.assertEqual(sorted(snap["users"]), ["u1", "u2"])
        self.assertTrue(snap["users"]["u1"]["Played"])
        self.assertEqual(snap["users"]["u2"]["PlaybackPositionTicks"], 50000000)

    def test_devuelve_lo_visto_al_item_nuevo(self):
        with mock.patch.object(jobs, "_jf_api", self.api):
            snap = jobs.jellyfin_watch_snapshot("Peliculas/Otra.avi")
            self.items = [{"Id": "new11111", "Path": "/Videos/Peliculas/Otra.mkv"}]
            r = jobs.jellyfin_restore_watch(snap, "Peliculas/Otra.mkv", wait=5)
        self.assertEqual((r["ok"], r["applied"], r["failed"]), (True, 2, []))
        self.assertEqual(sorted(u for u, _i, _b in self.posts), ["u1", "u2"])
        self.assertEqual(self.uds[("u1", "new11111")]["Played"], True)
        self.assertEqual(self.uds[("u1", "new11111")]["LastPlayedDate"], "2026-01-02T03:04:05Z")
        self.assertEqual(self.uds[("u2", "new11111")]["PlaybackPositionTicks"], 50000000)
        self.assertTrue(self.uds[("u2", "new11111")]["IsFavorite"])

    def test_no_pisa_lo_que_el_item_nuevo_ya_tiene(self):
        with mock.patch.object(jobs, "_jf_api", self.api):
            snap = jobs.jellyfin_watch_snapshot("Peliculas/Otra.avi")
            self.items = [{"Id": "new11111", "Path": "/Videos/Peliculas/Otra.mkv"}]
            self.uds[("u1", "new11111")] = {"Played": True, "PlayCount": 1}
            jobs.jellyfin_restore_watch(snap, "Peliculas/Otra.mkv", wait=5)
        self.assertEqual([u for u, _i, _b in self.posts], ["u2"])

    def test_misma_ruta_conserva_y_no_escribe(self):
        with mock.patch.object(jobs, "_jf_api", self.api):
            snap = jobs.jellyfin_watch_snapshot("Peliculas/Otra.avi")
            r = jobs.jellyfin_restore_watch(snap, "Peliculas/Otra.avi", wait=1)
        self.assertEqual(r["applied"], 0)
        self.assertEqual(self.posts, [])

    def test_sustituir_cambiando_de_extension_apunta_antes_y_devuelve(self):
        self.write(os.path.join(LIB, "Peliculas", "Otra.avi"), b"A" * 2048)
        out = self.write(os.path.join(OUT, "Peliculas", "Otra.mkv"), b"B" * 1024)
        jid = self.add_job("Otra.avi", status="done", out_path=out, verify_ok=1, size=2048)
        self.items = [{"Id": "old00000", "Path": "/Videos/Peliculas/Otra.avi"}]
        visto = []
        with mock.patch.object(jobs, "_jf_api", self.api), \
             mock.patch.object(jobs, "jellyfin_restore_watch",
                               lambda s, r: visto.append((s["item"], r))):
            ids, errors = jobs.replace_many([jid])
            self.assertTrue(ids, errors)
            for _ in range(600):
                if jobs._state.get("replacing") is None:
                    break
                time.sleep(0.05)
            for _ in range(40):
                if visto:
                    break
                time.sleep(0.05)
        self.assertIsNone(jobs._state.get("replacing"))
        self.assertEqual(visto, [("old00000", "Peliculas/Otra.mkv")])




class TestPruebaConversion(Base):
    """Prueba de conversión: 3 fragmentos de 20 s, mismas comprobaciones."""

    def close(self, job_id, **kw):
        job = self.job(job_id)
        args = dict(rc=0, out_path=job.get("out_path"), note="", log_lines=["linea"],
                    canceled=False, jf_interrupt=False, pausado=0.0)
        args.update(kw)
        conn = jobs.db.connect()
        jobs._close_job(conn, job, args["rc"], args["out_path"], args["note"],
                        args["log_lines"], args["canceled"], args["jf_interrupt"],
                        args["pausado"])

    def test_encola_prueba_con_tres_fragmentos_de_20s(self):
        src = self.write(os.path.join(LIB, "Peliculas", "peli.mkv"), b"O" * 100)
        otro = self.add_job("otra.mkv")          # en cola normal, delante
        hecho = {}

        def monta(path, inicios, seconds, ext):
            hecho.update(inicios=inicios, seconds=seconds, ext=ext)
            return self.write(os.path.join(OUT, "pruebas", ".fuente-prueba.mkv"), b"S" * 60)

        with mock.patch.object(jobs, "_probe_duration", side_effect=[3600.0, 60.0]), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta):
            ids, skipped = jobs.start_test([src], "AV1 Prueba", "local")
        self.assertEqual(skipped, [])
        self.assertEqual(len(ids), 1)
        j = self.job(ids[0])
        self.assertEqual(j["kind"], "test")
        self.assertEqual(j["status"], "queued")
        self.assertEqual(j["test_at"], 590.0)             # centro del primer tercio - 10 s
        self.assertEqual(hecho["inicios"], [590.0, 1790.0, 2990.0])
        self.assertEqual(hecho["seconds"], 20.0)
        self.assertTrue(j["test_src"].startswith(os.path.join(OUT, "pruebas")))
        self.assertIsNone(j["out_path"])
        self.assertEqual(j["duration"], 60.0)
        self.assertEqual(j["size"], 60)
        # la prueba pasa delante de lo que ya estaba en cola, pero no sale en la cola
        self.assertEqual(jobs._next_queued(self.conn)["id"], ids[0])
        self.assertNotEqual(jobs._next_queued(self.conn)["id"], otro)
        self.assertNotIn(ids[0], [x["id"] for x in jobs.list_jobs(50)])
        self.assertEqual(jobs.job_counts()[""], 1)
        self.assertEqual(len(jobs.list_tests()), 1)

    def test_las_que_se_preparan_se_ven_y_se_pueden_cancelar(self):
        rutas = [self.write(os.path.join(LIB, "Peliculas", f"ep{n}.mkv"), b"O" * 100) for n in range(4)]
        turno, seguir, res, cortadas = threading.Event(), threading.Event(), {}, []

        def monta(path, inicios, seconds, ext):
            cortadas.append(os.path.basename(path))
            if len(cortadas) == 2:
                turno.set()
                seguir.wait(5)
            return self.write(os.path.join(OUT, "pruebas", f".fuente-{os.path.basename(path)}"), b"S" * 60)

        def lanza():
            res["r"] = jobs.start_test(rutas, "AV1 Prueba", "nas", launch="t1")

        with mock.patch.object(jobs, "_probe_duration", return_value=3600.0), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta), \
                mock.patch.object(jobs, "_add_motion_test", return_value=None):
            self.addCleanup(seguir.set)
            h = threading.Thread(target=lanza)
            h.start()
            self.assertTrue(turno.wait(5))
            # la primera ya está en la cola; las otras, preparándose
            b = jobs.test_briefs()
            self.assertEqual([x["status"] for x in b], ["queued"] + ["preparing"] * 3)
            self.assertEqual({x["group"] for x in b}, {"queued"})
            self.assertTrue(all(x["active"] for x in b))
            prep = [x["id"] for x in b[1:]]
            self.assertTrue(all(i < 0 for i in prep))
            self.assertEqual([(t["name"], t["status"], t.get("cutting")) for t in jobs.list_tests()][1:],
                             [("ep1.mkv", "preparing", True), ("ep2.mkv", "preparing", False),
                              ("ep3.mkv", "preparing", False)])
            self.assertEqual([x["id"] for x in jobs.test_briefs("EP3")], [prep[2]])
            # marcadas las cuatro: la primera, con el id de cuando se preparaba
            hechas, errores = jobs.bulk_tests("cancel", [b[0]["prep"], prep[0], prep[1]])
            self.assertEqual((sorted(hechas), errores), (sorted([b[0]["prep"], prep[0], prep[1]]), []))
            seguir.set()
            h.join(5)
        ids, skipped = res["r"]
        self.assertEqual(cortadas, ["ep0.mkv", "ep1.mkv", "ep3.mkv"])       # la 2 ni se cortó
        self.assertEqual([s["reason"] for s in skipped], ["canceled", "canceled"])
        self.assertEqual([(self.job(i)["name"], self.job(i)["status"]) for i in ids],
                         [("ep0.mkv", "canceled"), ("ep3.mkv", "queued")])
        self.assertEqual(jobs._test_prep, {})
        self.assertFalse(os.path.exists(os.path.join(OUT, "pruebas", ".fuente-ep1.mkv")))

    def test_cancelar_justo_al_pasar_a_la_cola(self):
        ruta = self.write(os.path.join(LIB, "Peliculas", "justo.mkv"), b"O" * 100)
        clip = os.path.join(OUT, "pruebas", ".fuente-justo.mkv")
        with mock.patch.object(jobs, "_probe_duration", return_value=3600.0), \
                mock.patch.object(jobs, "_cut_test_montage",
                                  side_effect=lambda *a: self.write(clip, b"S" * 60)), \
                mock.patch.object(jobs, "_add_motion_test") as mov, \
                mock.patch.object(jobs, "_prep_drop", return_value=False):
            self.addCleanup(jobs._test_prep.clear)
            ids, skipped = jobs.start_test([ruta], "AV1 Prueba", "nas", launch="t2")
        self.assertEqual((ids, [s["reason"] for s in skipped]), ([], ["canceled"]))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        self.assertFalse(os.path.exists(clip))
        mov.assert_not_called()

    def test_lanzar_otra_prueba_mientras_una_se_prepara(self):
        a = self.write(os.path.join(LIB, "Peliculas", "par-a.mkv"), b"O" * 100)
        b = self.write(os.path.join(LIB, "Peliculas", "par-b.mkv"), b"O" * 100)
        cortando, soltar = threading.Event(), threading.Event()
        a_la_vez, activos, res = [], [], {}

        def monta(path, inicios, seconds, ext):
            activos.append(path)
            a_la_vez.append(len(activos))
            cortando.set()
            soltar.wait(5)
            activos.remove(path)
            return self.write(os.path.join(OUT, "pruebas", f".fuente-{os.path.basename(path)}"),
                              b"S" * 60)

        def lanza(clave, ruta):
            res[clave] = jobs.start_test([ruta], "AV1 Prueba", "local")

        with mock.patch.object(jobs, "_probe_duration", return_value=3600.0), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta), \
                mock.patch.object(jobs, "_add_motion_test", return_value=None), \
                mock.patch.object(jobs, "start_worker", lambda: None):
            t1 = threading.Thread(target=lanza, args=("a", a))
            t1.start()
            self.assertTrue(cortando.wait(5))
            t2 = threading.Thread(target=lanza, args=("b", b))
            t2.start()
            # la misma que aún se está cortando no se duplica
            ids, skipped = jobs.start_test([a], "AV1 Prueba", "local")
            self.assertEqual((ids, [s["reason"] for s in skipped]), ([], ["queued"]))
            soltar.set()
            t1.join(5)
            t2.join(5)
        self.assertEqual([len(res[k][0]) for k in ("a", "b")], [1, 1])
        self.assertEqual(max(a_la_vez), 1, "los fragmentos se cortan de uno en uno")
        self.assertEqual(jobs._test_prep, {})

    def test_movimiento_se_prepara_sin_bloquear_la_prueba(self):
        src = self.write(os.path.join(LIB, "Peliculas", "peli-movil2.mkv"), b"O" * 100)
        iniciado, soltar = threading.Event(), threading.Event()

        def lento(*_a, **_k):
            iniciado.set()
            soltar.wait(3)

        def monta(path, inicios, seconds, ext):
            return self.write(os.path.join(OUT, "pruebas", ".fuente-movil2.mkv"),
                              b"S" * 60)

        with mock.patch.object(jobs, "_probe_duration", side_effect=[3600.0, 60.0]), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta), \
                mock.patch.object(jobs, "_add_motion_test", side_effect=lento), \
                mock.patch.object(jobs, "start_worker", lambda: None):
            t0 = time.time()
            ids, skipped = jobs.start_test([src], "AV1 Prueba", "local")
            tardanza = time.time() - t0
        try:
            self.assertEqual(skipped, [])
            self.assertEqual(len(ids), 1)
            self.assertLess(tardanza, 1.5, "start_test esperó al escaneo de movimiento")
            self.assertTrue(iniciado.wait(2), "no se lanzó el escaneo de movimiento")
        finally:
            soltar.set()

    def test_movimiento_timeout_segun_tamano(self):
        with mock.patch.object(jobs.os.path, "getsize",
                               return_value=14 * 1024 ** 3), \
                mock.patch.object(jobs.subprocess, "run",
                                  side_effect=jobs.subprocess.TimeoutExpired("ffprobe", 1)) as run:
            self.assertIsNone(jobs._pick_motion_start("peli-grande.mkv", 6000.0, 10.0))
        self.assertGreaterEqual(run.call_args.kwargs["timeout"], 300.0)

    def test_movimiento_no_deja_hija_huerfana_si_cancelan_el_padre(self):
        from unittest.mock import patch
        src = self.write(os.path.join(LIB, "Peliculas", "peli-movil3.mkv"), b"O" * 100)

        def monta(path, inicios, seconds, ext):
            return self.write(os.path.join(OUT, "pruebas", ".fuente-movil3.mkv"),
                              b"S" * 60)

        with mock.patch.object(jobs, "_probe_duration", side_effect=[3600.0, 60.0]), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta), \
                mock.patch.object(jobs, "_add_motion_test", return_value=None), \
                mock.patch.object(jobs, "start_worker", lambda: None):
            ids, _ = jobs.start_test([src], "AV1 Prueba", "local")
            padre = ids[0]
        jobs.cancel(padre)
        with patch.object(jobs, "_pick_motion_start", return_value=120.0), \
                patch.object(jobs, "_cut_test_clip") as cut:
            self.assertIsNone(jobs._add_motion_test(
                padre, src, "Peliculas/peli-movil3.mkv", "peli-movil3.mkv",
                "AV1 Prueba", "AV1 Prueba", "local", None, 1, 3600.0))
        cut.assert_not_called()
        conn = jobs.db.connect()
        try:
            n = conn.execute("SELECT COUNT(*) FROM jobs WHERE parent_test = ?",
                             (padre,)).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(n, 0)

    def test_video_corto_reparte_sus_tres_trozos_sin_solaparse(self):
        src = self.write(os.path.join(LIB, "Peliculas", "corta.mkv"), b"O" * 100)
        hecho = {}

        def monta(path, inicios, seconds, ext):
            hecho.update(inicios=inicios, seconds=seconds)
            return self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)

        with mock.patch.object(jobs, "_probe_duration", side_effect=[40.0, 40.0]), \
                mock.patch.object(jobs, "_cut_test_montage", side_effect=monta):
            ids, _ = jobs.start_test([src], "AV1 Prueba", "local")
        self.assertEqual(len(hecho["inicios"]), 3)
        self.assertAlmostEqual(hecho["seconds"], 40.0 / 3)  # 20 s no caben tres veces
        self.assertAlmostEqual(hecho["inicios"][0], 0.0)
        self.assertAlmostEqual(hecho["inicios"][1], 40.0 / 3)
        self.assertAlmostEqual(hecho["inicios"][2], 80.0 / 3)
        self.assertAlmostEqual(self.job(ids[0])["test_at"], 0.0)

    def test_build_cmd_codifica_el_trozo_y_guarda_en_pruebas(self):
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-abc.mkv"), b"S" * 10)
        jid = self.add_job("Peli.mkv", kind="test", test_src=clip, preset_full="AV1 Prueba",
                           status="queued")
        job = self.job(jid)
        with mock.patch.object(jobs, "_audio_plan", return_value=(["-a", "none"], "")):
            cmd, out, _note = jobs._build_cmd(job)
        self.assertEqual(cmd[cmd.index("-i") + 1], clip)
        self.assertEqual(out, os.path.join(OUT, "pruebas", f"Peli - prueba · #{jid}.mkv"))
        self.assertEqual(cmd[cmd.index("-o") + 1], out)
        self.assertIn("--crop", cmd)
        self.assertEqual(cmd[cmd.index("--crop") + 1], "0:0:0:0")
        # una conversión normal no cambia
        jid2 = self.add_job("Peli.mkv", status="queued", preset_full="AV1 Prueba")
        with mock.patch.object(jobs, "_audio_plan", return_value=(["-a", "none"], "")):
            cmd2, out2, _ = jobs._build_cmd(self.job(jid2))
        self.assertEqual(cmd2[cmd2.index("-i") + 1], self.job(jid2)["path"])

        self.assertEqual(out2, os.path.join(OUT, "Peliculas", "Peli.mkv"))
        self.assertNotIn("--crop", cmd2)

    def test_los_tres_trozos_de_una_iteracion_no_comparten_salida(self):
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-abc.mkv"), b"S" * 10)
        salidas = []
        for parte in range(3):
            jid = self.add_job("Peli.mkv", kind="test", test_src=clip,
                               preset_full="AV1 Prueba", status="queued")
            self.conn.execute("UPDATE jobs SET tune_id = 9, tune_iter = 2, tune_part = ?"
                              " WHERE id = ?", (parte, jid))
            self.conn.commit()
            with mock.patch.object(jobs, "_audio_plan", return_value=(["-a", "none"], "")):
                _cmd, out, _ = jobs._build_cmd(self.job(jid))
            salidas.append(out)
        self.assertEqual(len(set(salidas)), 3)

    def test_cierre_verifica_contra_el_trozo_y_calcula_ssim(self):
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="running", kind="test", test_src=clip,
                           out_path=out, out_size=7, duration=30.0, size=30,
                           preset_full="AV1 Prueba")
        checks = [{"label": "códec", "ok": True}]
        frags = [{"i": 1, "t": 0.0, "dur": 20.0, "ssim": 0.99},
                 {"i": 2, "t": 20.0, "dur": 20.0, "ssim": 0.985},
                 {"i": 3, "t": 40.0, "dur": 20.0, "ssim": 0.9878}]
        with mock.patch.object(jobs, "verify_output", return_value=checks) as ver, \
                mock.patch.object(jobs, "compute_ssim_detail",
                                  return_value=(0.9876, frags)) as cs, \
                mock.patch.object(jobs, "notify_event") as ne, \
                mock.patch.object(jobs, "_notify_done_msg") as nd, \
                mock.patch.object(jobs, "_record_stat") as rs, \
                mock.patch.object(jobs.scanner, "scan") as sc:
            self.close(jid)
        self.assertEqual(ver.call_args.args[0], clip)     # compara con el trozo
        self.assertEqual(ver.call_args.args[1], out)
        self.assertEqual(cs.call_args.args, (clip, out))
        self.assertEqual(cs.call_args.kwargs, {"partes": 3})
        job = self.job(jid)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["verify_ok"], 1)
        self.assertEqual(job["out_size"], 7)
        self.assertAlmostEqual(job["ssim"], 0.9876)
        self.assertEqual(json.loads(job["ssim_frags"]), frags)
        self.assertIn("prueba", job["message"])
        self.assertTrue(os.path.exists(out))
        self.assertFalse(os.path.exists(clip))            # el trozo ya no hace falta
        self.assertFalse(ne.called)
        self.assertFalse(nd.called)
        self.assertFalse(rs.called)
        self.assertFalse(sc.called)

    def test_prueba_remota_mide_ssim_en_el_servidor(self):
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="running", kind="test", test_src=clip,
                           out_path=out, out_size=7, duration=30.0, size=30,
                           worker="pcsamuel", preset_full="AV1 Prueba")
        frags = [{"i": 1, "t": 0.0, "dur": 20.0, "ssim": 0.975},
                 {"i": 2, "t": 20.0, "dur": 20.0, "ssim": 0.976},
                 {"i": 3, "t": 40.0, "dur": 20.0, "ssim": 0.974}]
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "códec", "ok": True}]), \
                mock.patch.object(jobs, "compute_ssim_detail",
                                  return_value=(0.975, frags)) as cs:
            self.close(jid)
        self.assertEqual(cs.call_args.args, (clip, out))
        job = self.job(jid)
        self.assertAlmostEqual(job["ssim"], 0.975)
        self.assertEqual(json.loads(job["ssim_frags"]), frags)
        self.assertFalse(job["ssim_requested"])
        self.assertFalse(os.path.exists(clip))             # al medir se borra el trozo

    def test_prueba_con_error_borra_el_trozo_y_no_avisa(self):
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="running", kind="test", test_src=clip,
                           duration=30.0, size=30, preset_full="AV1 Prueba")
        with mock.patch.object(jobs, "notify_event") as ne:
            self.close(jid, rc=1, out_path=None)
        job = self.job(jid)
        self.assertEqual(job["status"], "error")
        self.assertFalse(os.path.exists(clip))
        self.assertFalse(ne.called)

    def test_borrar_prueba_quita_video_trozo_y_fila(self):
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="done", kind="test", test_src=clip,
                           out_path=out, out_size=7, verify_ok=1)
        ok, borrados, err = jobs.delete_test(jid)
        self.assertTrue(ok, err)
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(clip))
        self.assertIsNone(self.job(jid))
        self.assertFalse(os.path.exists(os.path.join(OUT, "pruebas")))

    def test_borrar_prueba_en_marcha_no_la_toca(self):
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="running", kind="test", test_src=clip)
        ok, _b, err = jobs.delete_test(jid)
        self.assertFalse(ok)
        self.assertIn("marcha", err)
        self.assertIsNotNone(self.job(jid))
        self.assertTrue(os.path.exists(clip))

    def test_convertir_completamente_encola_y_borra_la_prueba(self):
        src = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 100)
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="done", kind="test", test_src=clip,
                           out_path=out, out_size=7, verify_ok=1,
                           preset_full="AV1 Prueba", worker="otro")
        res = jobs.full_test(jid)
        self.assertTrue(res["ok"])
        self.assertTrue(res["test_deleted"])
        nuevo = self.job(res["job_id"])
        self.assertEqual(nuevo["status"], "queued")
        self.assertEqual(nuevo["path"], src)
        self.assertEqual(nuevo["preset_full"], "AV1 Prueba")
        self.assertNotEqual(nuevo["kind"], "test")
        self.assertIsNone(self.job(jid))
        self.assertFalse(os.path.exists(out))
        self.assertFalse(os.path.exists(clip))

    def test_convertir_completamente_no_borra_si_ya_estaba_encolado(self):
        src = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 100)
        salida = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="done", kind="test", test_src=clip,
                           out_path=salida, out_size=7, verify_ok=1,
                           preset_full="AV1 Prueba", worker="otro")
        jobs.enqueue([src], "AV1 Prueba", "otro")          # ya hay una conversión
        with self.assertRaises(ValueError):
            jobs.full_test(jid)
        self.assertIsNotNone(self.job(jid))
        self.assertTrue(os.path.exists(salida))
        self.assertTrue(os.path.exists(clip))


class TestPruebaMientrasConvierte(Base):
    """Ajustes: pruebas mientras se convierte y pausa del encode durante la prueba."""

    def _trabajo_prueba(self, **kw):
        campos = dict(status="queued", kind="test", preset_full="AV1 Prueba",
                      duration=30.0, size=30,
                      test_src=os.path.join(OUT, "pruebas", ".fuente-test.mkv"))
        campos.update(kw)
        return campos

    def test_por_defecto_no_hay_hueco_extra(self):
        self.add_job("encode.mkv", status="running", worker="nas")
        tid = self.add_job("prueba.mkv", worker="nas", **self._trabajo_prueba())
        self.assertIsNone(jobs.claim("nas", extra=True))
        settings.update({"tests_while_encoding": True})
        res = jobs.claim("nas", extra=True)
        self.assertEqual(res["job_id"], tid)

    def test_se_sabe_si_una_prueba_espera_por_el_ajuste(self):
        self.addCleanup(jobs._save_hold, None)
        self.assertFalse(jobs.tests_blocked())
        self.add_job("prueba.mkv", worker="nas", **self._trabajo_prueba())
        self.add_job("otra.mkv", status="running", worker="pc")
        self.assertFalse(jobs.tests_blocked())           # su máquina está libre
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        self.assertTrue(jobs.tests_blocked())
        jobs.hold_queue("drain")
        self.assertFalse(jobs.tests_blocked())           # espera por la pausa, no por el ajuste
        jobs._save_hold(None)
        jobs.pause(enc)
        self.assertFalse(jobs.tests_blocked())           # en pausa no estorba
        jobs.resume(enc)
        settings.update({"tests_while_encoding": True})
        self.assertFalse(jobs.tests_blocked())

    def test_prueba_extra_solo_de_una_en_una(self):
        settings.update({"tests_while_encoding": True})
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        t1 = self.add_job("prueba1.mkv", worker="nas", **self._trabajo_prueba())
        self.add_job("prueba2.mkv", worker="nas", **self._trabajo_prueba())
        self.write(os.path.join(LIB, "Peliculas", "normal.mkv"), b"N")
        self.add_job("normal.mkv", worker="nas")
        res = jobs.claim("nas", extra=True)
        self.assertEqual(res["job_id"], t1)
        # con la prueba en marcha no se da otra prueba
        self.assertIsNone(jobs.claim("nas", extra=True))
        # pero el encode que estaba en marcha terminó: su hueco normal vuelve a usarse
        self.conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (enc,))
        self.conn.commit()
        res2 = jobs.claim("nas", extra=True)
        self.assertEqual(self.job(res2["job_id"])["name"], "normal.mkv")

    def test_con_dos_huecos_no_se_lanzan_dos_pruebas(self):
        settings.update({"tests_while_encoding": True, "worker_slots": "nas=2"})
        self.add_job("prueba1.mkv", worker="nas", **self._trabajo_prueba(status="running"))
        self.add_job("prueba2.mkv", worker="nas", **self._trabajo_prueba())
        self.write(os.path.join(LIB, "Peliculas", "normal.mkv"), b"N")
        nid = self.add_job("normal.mkv", worker="nas")
        res = jobs.claim("nas")
        self.assertEqual(res["job_id"], nid)

    def test_local_pick_prueba_con_encode_en_marcha(self):
        enc = self.add_job("encode.mkv", status="running", worker="local")
        tid = self.add_job("prueba.mkv", worker="local", **self._trabajo_prueba())
        self.assertIsNone(jobs._local_pick(self.conn))
        settings.update({"tests_while_encoding": True})
        self.assertEqual(jobs._local_pick(self.conn)["id"], tid)
        self.conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (enc,))
        self.conn.commit()
        self.assertEqual(jobs._local_pick(self.conn)["id"], tid)

    def test_con_el_encode_en_pausa_entra_la_prueba_pero_no_otro_encode(self):
        for w, pausa in (("local", {"pause_manual": 1}), ("nas", {"pause_requested": 1})):
            self.add_job("encode.mkv", status="running", worker=w, **pausa)
            self.add_job("normal.mkv", worker=w, priority=-50)
            self.assertIsNone(jobs._pick(self.conn, w))     # en pausa ocupa su hueco
            tid = self.add_job("prueba.mkv", worker=w, **self._trabajo_prueba())
            self.assertEqual(jobs._pick(self.conn, w)["id"], tid)

    def test_la_prueba_va_antes_que_la_cola(self):
        self.add_job("normal.mkv", worker="local", priority=-50)     # subido al principio
        tid = self.add_job("prueba.mkv", worker="local", **self._trabajo_prueba())
        self.assertEqual(jobs._local_pick(self.conn)["id"], tid)

    def test_el_agente_lleno_puede_pedir_prueba_si_lo_suyo_esta_en_pausa(self):
        self.assertFalse(jobs.test_slot("nas"))             # libre: ya pide sin el extra
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        self.assertFalse(jobs.test_slot("nas"))
        jobs.pause(enc)
        self.assertTrue(jobs.test_slot("nas"))
        tid = self.add_job("prueba.mkv", worker="nas", **self._trabajo_prueba())
        self.assertEqual(jobs.claim("nas", extra=True)["job_id"], tid)
        self.assertEqual(self.job(enc)["pause_requested"], 1)        # sigue en pausa

    def test_si_la_prueba_pausa_la_conversion_no_empieza_otra(self):
        self.add_job("prueba.mkv", worker="local", **self._trabajo_prueba(status="running"))
        nid = self.add_job("normal.mkv", worker="local")
        self.assertEqual(jobs._local_pick(self.conn)["id"], nid)     # sin el ajuste, a la vez
        settings.update({"pause_encode_on_test": True})
        self.assertIsNone(jobs._local_pick(self.conn))

    def test_con_la_cola_en_pausa_tampoco_se_hacen_pruebas(self):
        self.addCleanup(jobs._save_hold, None)
        settings.update({"tests_while_encoding": True})
        jobs.hold_queue("drain")
        for w in ("local", "nas"):
            tid = self.add_job("prueba.mkv", worker=w, **self._trabajo_prueba())
            self.assertIsNone(jobs._pick(self.conn, w))
        self.assertIsNone(jobs.claim("nas"))
        with mock.patch.object(jobs, "start_worker"):
            jobs.release_queue()
        self.assertEqual(jobs.claim("nas")["job_id"], tid)

    def test_al_dejar_terminar_no_se_espera_a_las_pruebas_en_cola(self):
        self.addCleanup(jobs._save_hold, None)
        settings.update({"pause_encode_on_test": True})
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        self.add_job("prueba2.mkv", worker="nas", **self._trabajo_prueba())
        jobs._pause_for_test("nas")
        jobs._resume_test_pause("nas")
        self.assertEqual(self.job(enc)["pause_requested"], 1)        # la otra sale enseguida
        jobs.hold_queue("drain")
        jobs._resume_test_pause("nas")
        self.assertEqual(self.job(enc)["pause_requested"], 0)        # no va a salir: sigue

    def test_congelar_la_cola_congela_la_prueba_y_lo_que_ella_pausaba(self):
        self.addCleanup(jobs._save_hold, None)
        settings.update({"pause_encode_on_test": True})
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        tid = self.add_job("prueba.mkv", worker="nas", **self._trabajo_prueba(status="running"))
        jobs._pause_for_test("nas")
        self.assertEqual(jobs.hold_queue("freeze")["frozen"], [enc, tid])
        self.assertEqual([self.job(x)["pause_manual"] for x in (enc, tid)], [1, 1])
        with mock.patch.object(jobs, "start_worker"):
            jobs.release_queue()
        self.assertEqual(self.job(tid)["pause_requested"], 0)        # sigue la prueba…
        self.assertEqual((self.job(enc)["pause_requested"], self.job(enc)["pause_test"]), (1, 1))
        self.conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (tid,))
        self.conn.commit()
        jobs._resume_test_pause("nas")
        self.assertEqual(self.job(enc)["pause_requested"], 0)        # …y luego la conversión

    def test_local_pick_serializa_pruebas_y_respeta_hueco_normal(self):
        settings.update({"tests_while_encoding": True})
        self.add_job("prueba1.mkv", worker="local", **self._trabajo_prueba(status="running"))
        self.add_job("prueba2.mkv", worker="local", **self._trabajo_prueba())
        self.assertIsNone(jobs._local_pick(self.conn))
        nid = self.add_job("normal.mkv", worker="local")
        self.assertEqual(jobs._local_pick(self.conn)["id"], nid)

    def test_pausa_y_reanudacion_del_encode_remoto(self):
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        settings.update({"pause_encode_on_test": True})
        jobs._pause_for_test("nas")
        j = self.job(enc)
        self.assertEqual(j["pause_test"], 1)
        self.assertEqual(j["pause_requested"], 1)
        self.conn.execute("UPDATE jobs SET pause_since = ? WHERE id = ?",
                          (time.time() - 10, enc))
        self.conn.commit()
        jobs._resume_test_pause("nas")
        j = self.job(enc)
        self.assertEqual(j["pause_test"], 0)
        self.assertEqual(j["pause_requested"], 0)
        self.assertGreaterEqual(j["paused_sec"], 9)

    def test_pausa_local_sin_pisar_pausa_manual(self):
        enc = self.add_job("encode.mkv", status="running", worker="local")
        manual = self.add_job("manual.mkv", status="running", worker="local",
                              pause_manual=1)
        settings.update({"pause_encode_on_test": True})
        jobs._pause_for_test("local")
        self.assertEqual(self.job(enc)["pause_test"], 1)
        self.assertEqual(self.job(manual)["pause_test"], 0)   # ya estaba en pausa
        jobs._resume_test_pause("local")
        self.assertEqual(self.job(enc)["pause_test"], 0)
        self.assertIsNone(self.job(enc)["pause_since"])

    def test_sin_ajuste_no_se_pausa_nada(self):
        enc = self.add_job("encode.mkv", status="running", worker="local")
        jobs._pause_for_test("local")
        self.assertEqual(self.job(enc)["pause_test"], 0)

    def test_al_empezar_una_prueba_se_pausa_el_encode_en_marcha(self):
        settings.update({"tests_while_encoding": True, "pause_encode_on_test": True})
        enc = self.add_job("encode.mkv", status="running", worker="nas")
        self.add_job("prueba.mkv", worker="nas", **self._trabajo_prueba())
        res = jobs.claim("nas", extra=True)
        self.assertIsNotNone(res)
        j = self.job(enc)
        self.assertEqual(j["pause_test"], 1)
        self.assertEqual(j["pause_requested"], 1)

    def test_al_terminar_la_prueba_se_reanuda_el_encode(self):
        settings.update({"pause_encode_on_test": True})
        enc = self.add_job("encode.mkv", status="running", worker="nas",
                           pause_test=1, pause_requested=1, pause_since=time.time())
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        tid = self.add_job("Peli.mkv", status="running", kind="test", test_src=clip,
                           out_path=out, out_size=7, duration=30.0, size=30,
                           worker="nas", preset_full="AV1 Prueba")
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "códec", "ok": True}]), \
                mock.patch.object(jobs, "compute_ssim", return_value=0.98):
            conn = jobs.db.connect()
            jobs._close_job(conn, self.job(tid), 0, out, "", ["linea"], False, False, 0.0)
        j = self.job(enc)
        self.assertEqual(j["pause_test"], 0)
        self.assertEqual(j["pause_requested"], 0)


class TestAutoSustituir(Base):
    """Autosustituir al terminar: solo con todas las comprobaciones y SSIM >= mínimo."""

    def tearDown(self):
        try:
            os.remove(os.path.join(OUT, "Peliculas", "Peli.mkv"))
        except OSError:
            pass
        super().tearDown()

    def _done(self, **extra):
        out = self.write(os.path.join(OUT, "Peliculas", "Peli.mkv"), b"C" * 8)
        fields = dict(status="done", verify_ok=1, out_path=out, out_size=8,
                      preset_full="AV1 Prueba", auto_replace_pending=1, ssim_requested=0)
        fields.update(extra)
        return self.add_job("Peli.mkv", **fields), out

    def test_sustituye_si_el_ssim_iguala_el_minimo(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98})
        jid, _out = self._done()
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.98)
        rep.assert_called_once_with(jid)
        j = self.job(jid)
        self.assertAlmostEqual(j["ssim"], 0.98)
        self.assertEqual(j["auto_replace_pending"], 0)

    def test_sustituye_si_el_ssim_es_mayor(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98})
        jid, _ = self._done()
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.992)
        rep.assert_called_once_with(jid)

    def test_no_sustituye_si_el_ssim_es_menor(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98})
        jid, _ = self._done()
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.979)
        rep.assert_not_called()
        self.assertEqual(self.job(jid)["auto_replace_pending"], 0)

    def test_no_sustituye_si_fallo_algun_check(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.9})
        jid, _ = self._done(verify_ok=0)
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.999)
        rep.assert_not_called()

    def test_no_sustituye_si_no_estaba_pendiente(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.9})
        jid, _ = self._done(auto_replace_pending=0)
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.999)
        rep.assert_not_called()

    def test_no_sustituye_si_el_ajuste_esta_apagado(self):
        settings.update({"auto_replace": False})
        jid, _ = self._done()
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, 0.999)
        rep.assert_not_called()

    def test_no_sustituye_pruebas_ni_bench(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.5})
        for kind in ("test", "bench"):
            jid, _ = self._done(kind=kind)
            with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
                jobs.save_ssim(jid, 0.999)
            rep.assert_not_called()

    def test_si_el_ssim_falla_no_sustituye(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.5})
        jid, _ = self._done()
        with mock.patch.object(jobs, "replace_original", return_value=(True, None)) as rep:
            jobs.save_ssim(jid, None, "ffmpeg falló")
        rep.assert_not_called()
        self.assertEqual(self.job(jid)["auto_replace_pending"], 0)

    def test_si_hay_otra_sustitucion_reintenta(self):
        jid, _ = self._done()
        with mock.patch.object(jobs, "replace_original",
                               side_effect=[(False, "ya hay una sustitución en curso"),
                                            (True, None)]) as rep, \
                mock.patch.object(jobs.time, "sleep"):
            ok = jobs._auto_replace_retry(jid, intentos=3)
        self.assertTrue(ok)
        self.assertEqual(rep.call_count, 2)

    def test_al_terminar_pide_ssim_y_marca_la_autosustitucion(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98, "ssim_auto": True})
        src = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 10)
        out = self.write(os.path.join(OUT, "Peliculas", "Peli.mkv"), b"C" * 8)
        jid = self.add_job("Peli.mkv", status="running", preset_full="AV1 Prueba")
        conn = jobs.db.connect()
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "x", "ok": True}]), \
                mock.patch.object(jobs, "request_ssim") as rs, \
                mock.patch.object(jobs, "_notify_done_msg", return_value=None):
            jobs._close_job(conn, self.job(jid), 0, out, "", ["l"], False, False, 0.0)
        rs.assert_called_once_with(jid)
        self.assertEqual(self.job(jid)["auto_replace_pending"], 1)

    def test_si_falla_un_check_no_queda_pendiente(self):
        settings.update({"auto_replace": True, "auto_replace_ssim": 0.98, "ssim_auto": True})
        self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 10)
        out = self.write(os.path.join(OUT, "Peliculas", "Peli.mkv"), b"C" * 8)
        jid = self.add_job("Peli.mkv", status="running", preset_full="AV1 Prueba")
        conn = jobs.db.connect()
        with mock.patch.object(jobs, "verify_output",
                               return_value=[{"label": "x", "ok": False}]), \
                mock.patch.object(jobs, "_notify_done_msg", return_value=None):
            jobs._close_job(conn, self.job(jid), 0, out, "", ["l"], False, False, 0.0)
        self.assertEqual(self.job(jid)["auto_replace_pending"], 0)


class TestRevision150(Base):
    """Regresiones de la revisión antes de la 1.5.0 (pruebas, cola, retención, API)."""

    def test_una_prueba_nunca_se_sustituye(self):
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="done", kind="test", test_src=clip,
                           out_path=out, out_size=7, verify_ok=1, preset_full="AV1 Prueba")
        item, err = jobs._prepare_replace(jid)
        self.assertIsNone(item)
        self.assertIn("pruebas", err)

    def test_prueba_sin_trozo_no_toca_el_original(self):
        src = self.write(os.path.join(LIB, "Peliculas", "Original.mkv"), b"O" * 100)
        out = self.write(os.path.join(OUT, "pruebas", "Original - prueba.mkv"), b"T" * 7)
        jid = self.add_job("Original.mkv", status="running", kind="test", test_src=None,
                           out_path=out, preset_full="AV1 Prueba")
        conn = jobs.db.connect()
        jobs._close_job(conn, self.job(jid), 0, out, "", ["l"], False, False, 0.0)
        self.assertTrue(os.path.exists(src))
        self.assertEqual(self.job(jid)["status"], "error")

    def test_una_prueba_en_cola_no_bloquea_la_conversion_completa(self):
        src = self.write(os.path.join(LIB, "Peliculas", "Peli.mkv"), b"O" * 100)
        self.add_job("Peli.mkv", status="queued", kind="test", preset_full="AV1 Prueba",
                     test_src=os.path.join(OUT, "pruebas", ".fuente-x.mkv"))
        created, skipped = jobs.enqueue([src], "AV1 Prueba", "local")
        self.assertEqual(len(created), 1)
        self.assertEqual(skipped, [])

    def test_prune_conserva_las_que_no_se_sustituyeron(self):
        settings.update({"retention_days": 1})
        viejo = time.time() - 3 * 86400
        queda = self.add_job("sin-sustituir.mkv", status="done", replaced=0, finished=viejo,
                             replaced_at=viejo)
        vieja = self.add_job("sustituida.mkv", status="done", replaced=1, finished=viejo,
                             replaced_at=viejo)
        self.assertEqual(jobs.prune_finished(), 1)
        self.assertIsNotNone(self.job(queda))
        self.assertIsNone(self.job(vieja))

    def test_una_prueba_no_se_reintenta(self):
        out = self.write(os.path.join(OUT, "pruebas", "Peli - prueba.mkv"), b"T" * 7)
        jid = self.add_job("Peli.mkv", status="error", kind="test", out_path=out)
        self.assertFalse(jobs.can_retry(self.job(jid)))
        self.assertFalse(jobs.retry(jid))

    def test_cancelar_prueba_en_cola_borra_su_trozo(self):
        clip = self.write(os.path.join(OUT, "pruebas", ".fuente-x.mkv"), b"S" * 30)
        jid = self.add_job("Peli.mkv", status="queued", kind="test", test_src=clip)
        self.assertTrue(jobs.cancel(jid))
        self.assertFalse(os.path.exists(clip))
        self.assertEqual(self.job(jid)["status"], "canceled")

    def test_los_endpoints_de_agente_exigen_ser_el_dueno(self):
        from fastapi.testclient import TestClient
        from app.main import app
        self.add_job("Peli.mkv", status="running", worker="nas")
        # el id es el siguiente: buscamos el del trabajo de nas
        conn = jobs.db.connect()
        jid = conn.execute("SELECT MAX(id) FROM jobs WHERE worker = 'nas'").fetchone()[0]
        conn.close()
        r = TestClient(app).post(f"/api/worker/{jid}/progress",
                                 json={"worker": "otro", "pct": 10})
        self.assertEqual(r.status_code, 403)
        r = TestClient(app).post(f"/api/worker/{jid}/finish",
                                 json={"worker": "otro", "rc": 0})
        self.assertEqual(r.status_code, 403)

    def test_ajustes_rechazan_nan_y_booleanos_raros(self):
        notas = []
        out = settings._clean({"scan_interval_hours": "nan", "ssim_min": "inf",
                               "auto_replace": "false"}, notas)
        self.assertNotIn("scan_interval_hours", out)
        self.assertNotIn("ssim_min", out)
        self.assertIs(out["auto_replace"], False)

    def test_ssim_min_cero_no_usa_el_umbral_por_defecto(self):
        settings.update({"ssim_min": 0})
        linea = jobs._linea_ssim(0.5)
        self.assertNotIn("por debajo", linea)
        self.assertIn("Calidad visual (SSIM)", linea)

    def test_afinar_saltos_progresivos_de_rf(self):
        # muy lejos del objetivo: salto de 5; cerca: salto de 2; si ya hay
        # muestras a ambos lados, biseca entre ellas
        self.assertEqual(jobs._tune_next([{"quality": 30, "ssim": 0.93}], 0.98, 0.005, 0, 63), 25.0)
        self.assertEqual(jobs._tune_next([{"quality": 30, "ssim": 0.99}], 0.98, 0.005, 0, 63), 32.0)
        self.assertEqual(jobs._tune_next([{"quality": 25, "ssim": 0.97},
                                          {"quality": 30, "ssim": 0.985}], 0.98, 0.005, 0, 63), 27.5)
        # con tres muestras se biseca en el intervalo más estrecho, no en el más ancho
        self.assertEqual(jobs._tune_next([{"quality": 30, "ssim": 0.99},
                                          {"quality": 35, "ssim": 0.988},
                                          {"quality": 37, "ssim": 0.97}], 0.985, 0.003, 0, 63), 36.0)

    def test_aviso_hdr_y_dolby_vision(self):
        def avisos(info, enc):
            with mock.patch.object(jobs, "_hdr_info", return_value=info), \
                    mock.patch.object(jobs, "_preset_node", return_value={"VideoEncoder": enc}):
                return jobs.hdr_warnings("/x.mkv", "P")
        self.assertEqual(avisos((None, None), "x264"), [])                 # SDR
        self.assertIn("8 bits", avisos(("HDR10", None), "svt_av1")[0])     # HDR a 8 bits
        self.assertEqual(avisos(("HDR10", None), "qsv_av1_10bit"), [])     # HDR10 sí pasa
        self.assertEqual(avisos(("DV", 8), "svt_av1_10bit"), [])           # DV pasa
        self.assertIn("HDR10", avisos(("DV", 8), "qsv_av1_10bit")[0])     # DV 8 → HDR10
        self.assertIn("perfil 5", avisos(("DV", 5), "nvenc_h265_10bit")[0])

    def test_solo_desentrelaza_lo_entrelazado_si_el_perfil_no_lo_hace(self):
        def anade(orden, filtro):
            nodo = {"VideoEncoder": "x264"}
            if filtro:
                nodo["PictureDeinterlaceFilter"] = filtro
            with mock.patch.object(jobs, "_field_order", return_value=orden), \
                    mock.patch.object(jobs, "_preset_node", return_value=nodo):
                self.assertEqual(bool(jobs.video_notes("/x.mpg", "P")),
                                 jobs.adds_deinterlace("/x.mpg", "P"))
                return jobs.adds_deinterlace("/x.mpg", "P")
        for orden in ("tt", "bb", "tb", "bt"):
            self.assertTrue(anade(orden, "off"))
        self.assertTrue(anade("tt", None))                 # sin la clave, HandBrake no filtra
        for filtro in ("decomb", "yadif", "bwdif"):
            self.assertFalse(anade("tt", filtro))          # manda el perfil
        self.assertFalse(anade("progressive", "off"))
        self.assertFalse(anade("", "off"))                 # ffprobe no lo dice: no se inventa

    def test_el_filtro_va_en_la_orden_de_handbrake(self):
        src = self.write(os.path.join(LIB, "Peliculas", "ent.mpg"), b"O")
        self.addCleanup(os.remove, src)
        jid = self.add_job("ent.mpg")
        for orden, hay in (("tt", True), ("progressive", False)):
            with mock.patch.object(jobs, "_field_order", return_value=orden), \
                    mock.patch.object(jobs, "_audio_plan", return_value=([], "")):
                cmd, _out, nota = jobs._build_cmd(self.job(jid))
            self.assertEqual("--decomb" in cmd and "--comb-detect" in cmd, hay)
            self.assertEqual("desentrelazado" in nota, hay)

    def test_ssim_de_entrelazado_vale_la_mejor_referencia(self):
        import worker
        salida = mock.Mock(stderr="SSIM Y:0.9 All:0.95 (13)\nSSIM Y:0.9 All:0.986 (18)")
        for mod in (jobs, worker):
            with mock.patch.object(mod.subprocess, "run", return_value=salida) as run:
                self.assertEqual(mod._ssim_ventana("a", "b", 8, 8, "yuv420p", 0, 1, ent=True), 0.986)
            self.assertIn("yadif", " ".join(run.call_args.args[0]))
            with mock.patch.object(mod.subprocess, "run", return_value=salida) as run:
                mod._ssim_ventana("a", "b", 8, 8, "yuv420p", 0, 1)
            self.assertNotIn("yadif", " ".join(run.call_args.args[0]))

    def test_field_order_completa_las_filas_antiguas(self):
        ruta = os.path.join(jobs.LIBRARY_ROOT, "antigua.mpg")
        self.conn.execute("INSERT OR REPLACE INTO files (path, dir, name) VALUES (?, ?, ?)",
                          (ruta, os.path.dirname(ruta), "antigua.mpg"))
        self.conn.commit()
        info = {"streams": [{"codec_type": "video", "field_order": "tt"}]}
        with mock.patch.object(jobs, "_probe", return_value=info) as probe:
            self.assertEqual(jobs._field_order(ruta), "tt")
            self.assertEqual(jobs._field_order(ruta), "tt")
        self.assertEqual(probe.call_count, 1)              # la segunda ya sale de la base

    def test_el_nombre_final_lleva_la_extension_de_la_salida(self):
        job = {"name": "Peli.mpg", "out_path": "/output/Peli.mkv"}
        self.assertEqual(jobs._final_name(job), "Peli.mkv")
        self.assertIn("Peli.mkv", jobs._done_message(job, 10, True, []))
        self.assertEqual(jobs._final_name(dict(job, out_name="Otra")), "Otra.mkv")
        self.assertEqual(jobs._final_name({"name": "Peli.mpg", "out_path": None}), "Peli.mpg")

    def test_hdr_info_usa_el_escaneo_si_no_es_dolby_vision(self):
        ruta = os.path.join(jobs.LIBRARY_ROOT, "hdr.mkv")
        conn = jobs.db.connect()
        try:
            conn.execute("INSERT OR REPLACE INTO files (path, dir, name, hdr) VALUES (?, ?, ?, 'HDR10')",
                         (ruta, os.path.dirname(ruta), "hdr.mkv"))
            conn.commit()
        finally:
            conn.close()
        with mock.patch.object(jobs.subprocess, "run") as run:
            self.assertEqual(jobs._hdr_info(ruta), ("HDR10", None))
        run.assert_not_called()
        dv = {"streams": [{"color_transfer": "smpte2084",
                           "side_data_list": [{"side_data_type": "DOVI configuration record",
                                               "dv_profile": 5}]}]}
        with mock.patch.object(jobs.subprocess, "run",
                               return_value=mock.Mock(stdout=json.dumps(dv))):
            self.assertEqual(jobs._hdr_info("/no/escaneado.mkv"), ("DV", 5))

    def test_afinar_para_si_ocupa_mas_que_el_original(self):
        h = [{"quality": 30, "ssim": 0.93, "size_ratio": 0.6},
             {"quality": 25, "ssim": 0.95, "size_ratio": 1.2}]
        self.assertIsNotNone(jobs._tune_give_up(h, 0.98, 0.005, 0))
        self.assertEqual(jobs._tune_best_not_bigger(h)["quality"], 30)
        # si ya llega al objetivo no se corta aunque ocupe más
        h2 = [{"quality": 25, "ssim": 0.978, "size_ratio": 1.2}]
        self.assertIsNone(jobs._tune_give_up(h2, 0.98, 0.005, 0))

    def test_afinar_para_con_el_mismo_redondeo_que_la_web(self):
        # la web enseña el porcentaje redondeado: 100 % no es engordar y 101 sí
        h = [{"quality": 25, "ssim": 0.95, "size_ratio": 1.004}]
        self.assertIsNone(jobs._tune_give_up(h, 0.98, 0.005, 0))
        self.assertEqual(jobs._tune_pct(1.004), 100)
        self.assertEqual(jobs._tune_best_not_bigger(h)["quality"], 25)
        h = [{"quality": 25, "ssim": 0.95, "size_ratio": 1.006}]
        self.assertEqual(jobs._tune_pct(1.006), 101)
        self.assertIn("(101 %)", jobs._tune_give_up(h, 0.98, 0.005, 0))
        self.assertIsNone(jobs._tune_best_not_bigger(h))  # ninguna cabe: no hay RF que guardar

    def test_afinar_para_en_la_asintota(self):
        # datos reales: el SSIM apenas sube al bajar el RF (dibujos con artefactos)
        h = [{"quality": 40, "ssim": 0.91934}, {"quality": 35, "ssim": 0.93547},
             {"quality": 30, "ssim": 0.94354}]
        self.assertIsNone(jobs._tune_give_up(h[:2], 0.98, 0.005, 0))
        self.assertIsNone(jobs._tune_give_up(h, 0.98, 0.005, 0))
        h.append({"quality": 25, "ssim": 0.94818})
        self.assertIsNotNone(jobs._tune_give_up(h, 0.98, 0.005, 0))
        # curva normal: buen ritmo y objetivo alcanzable, se sigue
        n = [{"quality": 35, "ssim": 0.95}, {"quality": 30, "ssim": 0.965}]
        self.assertIsNone(jobs._tune_give_up(n, 0.98, 0.005, 0))

    def test_afinar_corta_y_guarda_el_rf_que_no_engorda(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli-grande.mkv"), b"V" * 6000)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        conn = jobs.db.connect()
        try:
            conn.execute("INSERT OR REPLACE INTO files (path, dir, name, duration)"
                         " VALUES (?, ?, ?, 600)",
                         (video, os.path.dirname(video), os.path.basename(video)))
            conn.commit()
        finally:
            conn.close()
        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_probe_duration", return_value=10.0), \
                patch.object(jobs, "start_worker", lambda: None), \
                patch.object(jobs, "start_test", return_value=([], [])):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            # cada trozo de 10 s del original son 100 bytes: 60 → cabe, 150 → engorda
            for it, (ssim, out) in enumerate([(0.93, 60), (0.95, 150)], start=1):
                conn = jobs.db.connect()
                conn.execute("UPDATE jobs SET status='done', ssim=?, out_size=?, duration=10"
                             " WHERE tune_id=? AND tune_iter=?", (ssim, out, t["id"], it))
                conn.commit()
                conn.close()
                jobs._tune_advance(t["id"])
            # la prueba final va en un hilo: que termine con start_test simulado
            for hilo in threading.enumerate():
                if hilo.name == f"tune-test-{t['id']}":
                    hilo.join(10)
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            conn.close()
        self.assertEqual(tune["status"], "failed")
        hist = json.loads(tune["history"])
        self.assertEqual([h["size_ratio"] for h in hist], [0.6, 1.5])
        self.assertEqual(tune["result_quality"], hist[0]["quality"])
        self.assertIn("original", tune["message"])

    def test_afinar_lanza_su_prueba_aunque_haya_otra_prueba_en_cola(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli-verif.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje.mkv"), b"M" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            # una prueba manual del mismo vídeo y perfil ya está en cola
            jobs.start_test([video], "AV1 Prueba", "local")
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.98 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_advance(t["id"])
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            ver = conn.execute("SELECT id FROM jobs WHERE verify_tune = ?", (t["id"],)).fetchone()
            conn.close()
        self.assertEqual(tune["status"], "running")
        self.assertIsNotNone(tune["verify_job"])
        self.assertIsNotNone(ver)

    def test_afinar_no_pisa_una_cancelacion(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            ok, _ = jobs.cancel_tune(t["id"])
            self.assertTrue(ok)
            jobs._tune_finish(t["id"], 30.0, 0.98, [], "done", "tarde")
        conn = jobs.db.connect()
        tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
        conn.close()
        self.assertEqual(tune["status"], "canceled")

    def test_afinar_itera_sin_pasarse_y_guarda_el_rf(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje.mkv"), b"M" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            self.assertEqual(t["status"], "running")
            self.assertEqual(len(t["parts"]), 3)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.99 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            conn.close()
            # 0.99 está a 0.01 del objetivo: sube 2 el RF (30 -> 32)
            self.assertEqual(tune["iteration"], 2)
            self.assertEqual(float(tune["quality"]), 32.0)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.979 WHERE tune_id=? AND tune_iter=2",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?",
                                     (t["id"],)).fetchone())
            ver = conn.execute(
                "SELECT id, status, verify_tune, tune_q FROM jobs WHERE kind = 'test'"
                " AND path = ? AND verify_tune = ? ORDER BY id DESC",
                (video, t["id"])).fetchone()
            conn.close()
            # 0.979 está dentro del margen, pero NO se guarda aún: primero la
            # prueba independiente, con fragmentos distintos, debe confirmarlo.
            self.assertEqual(tune["status"], "running")
            self.assertEqual(tune["iteration"], 2)
            self.assertIsNotNone(tune["verify_job"])
            self.assertIsNotNone(ver)
            self.assertEqual(ver["status"], "queued")
            self.assertEqual(ver["verify_tune"], t["id"])
            self.assertEqual(float(ver["tune_q"]), 32.0)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.978 WHERE id=?", (ver["id"],))
            conn.commit()
            conn.close()
            jobs._tune_verify_finish(ver["id"])
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            conn.close()
        self.assertEqual(tune["status"], "done")
        self.assertEqual(float(tune["result_quality"]), 32.0)
        self.assertTrue(tune["result_full"])
        guardado = {p["full"]: p for p in jobs.load_presets()}[tune["result_full"]]
        self.assertEqual(float(guardado["quality"]), 32.0)
        # los trozos se borran al terminar
        self.assertFalse(os.path.exists(os.path.join(jobs.OUTPUT_ROOT, "pruebas", "clip-190.0.mkv")))

    def test_afinar_al_pasar_la_prueba_lanza_el_fragmento_movido(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli-movil.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}-{seconds:.1f}{ext}"), b"C" * 10)

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje-movil.mkv"), b"M" * 10)

        def fake_probe(path):
            return 10.0 if path.endswith("clip-120.0-10.0.mkv") else 600.0

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", side_effect=fake_probe), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.979 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_advance(t["id"])
            conn = jobs.db.connect()
            ver = conn.execute("SELECT id FROM jobs WHERE verify_tune = ?",
                               (t["id"],)).fetchone()
            conn.execute("UPDATE jobs SET status='done', ssim=0.978 WHERE id=?",
                         (ver["id"],))
            conn.commit()
            conn.close()
            with patch.object(jobs, "_pick_motion_start", return_value=120.0):
                jobs._tune_verify_finish(ver["id"])
            conn = jobs.db.connect()
            m = conn.execute("SELECT * FROM jobs WHERE parent_test = ?",
                             (ver["id"],)).fetchone()
            tune = conn.execute("SELECT * FROM tunes WHERE id = ?",
                                (t["id"],)).fetchone()
            conn.close()
        self.assertEqual(tune["status"], "done")
        self.assertIsNotNone(m)
        self.assertEqual(m["status"], "queued")
        self.assertEqual(m["kind"], "test")
        self.assertIsNone(m["verify_tune"])
        self.assertIsNone(m["tune_id"])
        self.assertAlmostEqual(float(m["duration"]), 10.0)
        vis = [t for t in jobs.list_tests(limit=20) if t["id"] == ver["id"]]
        self.assertEqual(len(vis), 1)
        self.assertEqual(vis[0]["motion"]["id"], m["id"])

    def test_afinado_y_prueba_no_comparten_fragmentos(self):
        for dur in (600.0, 1421.9, 3600.0):
            t_largo, t_ini = jobs._test_fragments(dur)
            a_largo, a_ini = jobs._tune_fragments(dur)
            self.assertEqual(len(a_ini), 3)
            for a in a_ini:
                for b in t_ini:
                    self.assertTrue(a + a_largo <= b or b + t_largo <= a,
                                    f"solapan afinado {a} y prueba {b} (duración {dur})")
            # los del afinado tampoco se solapan entre sí
            orden = sorted(a_ini)
            for x, y in zip(orden, orden[1:]):
                self.assertLessEqual(x + a_largo, y)

    def test_afinar_en_segundo_plano_responde_antes_de_cortar(self):
        import threading
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli3.mkv"), b"V" * 10)
        started, release = threading.Event(), threading.Event()

        def fake_prepare(tid, src, ext, worker):
            started.set()
            release.wait(3)

        with patch.object(jobs, "_tune_prepare", side_effect=fake_prepare), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005, background=True)
            self.assertTrue(started.wait(2))
            self.assertEqual(t["status"], "running")
            conn = jobs.db.connect()
            fila = conn.execute("SELECT clips FROM tunes WHERE id=?", (t["id"],)).fetchone()
            n = conn.execute("SELECT COUNT(*) FROM jobs WHERE tune_id=?", (t["id"],)).fetchone()[0]
            conn.close()
            # la petición ya ha vuelto con la sesión creada, sin trozos ni trabajos
            self.assertEqual(fila["clips"], "[]")
            self.assertEqual(n, 0)
            release.set()

    def test_afinar_sigue_si_la_prueba_independiente_no_confirma(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli2.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje.mkv"), b"M" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.99 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()          # 0.99 -> RF 32
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.979 WHERE tune_id=? AND tune_iter=2",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()          # dentro del margen -> lanza la prueba
            conn = jobs.db.connect()
            ver = conn.execute(
                "SELECT id FROM jobs WHERE verify_tune = ? ORDER BY id DESC", (t["id"],)).fetchone()
            conn.execute("UPDATE jobs SET status='done', ssim=0.968 WHERE id=?", (ver["id"],))
            conn.commit()
            conn.close()
            jobs._tune_verify_finish(ver["id"])   # la prueba independiente no confirma
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            conn.close()
        # la medición de la prueba (0.968) sustituye a la del afinado (0.979):
        # biseca entre 30 (0.99) y 32 (0.968) en vez de repetir el 32
        self.assertEqual(tune["status"], "running")
        self.assertEqual(tune["iteration"], 3)
        self.assertEqual(float(tune["quality"]), 31.0)
        self.assertIsNone(tune["verify_job"])

    def test_afinar_no_rebota_si_la_prueba_baja_y_el_afinado_sube(self):
        from unittest.mock import patch
        lib = jobs.LIBRARY_ROOT
        video = self.write(os.path.join(lib, "Peliculas", "peli-rebote.mkv"), b"V" * 10)

        def fake_cut(src, at, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           f"clip-{at:.1f}{ext}"), b"C" * 10)

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje.mkv"), b"M" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.99 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()          # 0.99 -> RF 32
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.979 WHERE tune_id=? AND tune_iter=2",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()          # dentro del margen -> prueba independiente
            conn = jobs.db.connect()
            ver = conn.execute(
                "SELECT id FROM jobs WHERE verify_tune = ? ORDER BY id DESC", (t["id"],)).fetchone()
            conn.execute("UPDATE jobs SET status='done', ssim=0.968 WHERE id=?", (ver["id"],))
            conn.commit()
            conn.close()
            jobs._tune_verify_finish(ver["id"])   # prueba baja -> RF 31
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.987 WHERE tune_id=? AND tune_iter=3",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()          # afinado por encima del rango: debe validar el 31
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            ver2 = conn.execute(
                "SELECT id FROM jobs WHERE verify_tune = ? ORDER BY id DESC", (t["id"],)).fetchone()
            conn.close()
        self.assertEqual(tune["status"], "running")
        self.assertEqual(tune["iteration"], 3)
        self.assertEqual(float(tune["quality"]), 31.0)
        self.assertIsNotNone(tune["verify_job"])
        self.assertEqual(ver2["id"], tune["verify_job"])

    def test_afinar_decide_cuando_validar_tras_prueba_independiente(self):
        # Normal: afinado dentro del margen.
        self.assertTrue(jobs._tune_verify_needed(0.98, 0.98, 0.005, 31,
                                                  [{"quality": 31, "ssim": 0.98}]))
        # Afinado por encima del rango pero prueba previa baja en un RF mayor:
        # hay que validar este RF, no volver a subir el RF.
        hist = [{"quality": 30, "ssim": 0.99},
                {"quality": 32, "ssim": 0.968, "verified": True, "tune_ssim": 0.979},
                {"quality": 31, "ssim": 0.987}]
        self.assertTrue(jobs._tune_verify_needed(0.987, 0.98, 0.005, 31, hist))
        # Sin una prueba previa baja no se valida un afinado tan alto.
        self.assertFalse(jobs._tune_verify_needed(0.987, 0.98, 0.005, 31, hist[:1] + hist[2:]))
        # Caso simétrico: afinado bajo tras una prueba alta en un RF menor.
        hist2 = [{"quality": 27, "ssim": 1.0, "verified": True},
                 {"quality": 32, "ssim": 0.972}]
        self.assertTrue(jobs._tune_verify_needed(0.972, 0.98, 0.005, 32, hist2))
        self.assertFalse(jobs._tune_verify_needed(0.972, 0.98, 0.005, 32, hist2[1:]))

    def test_afinado_interrumpido_en_preparacion_no_queda_colgado(self):
        import threading
        from unittest.mock import patch
        video = self.write(os.path.join(jobs.LIBRARY_ROOT, "Peliculas", "prep.mkv"), b"V" * 10)
        release = threading.Event()

        def fake_prepare(tid, src, ext, worker):
            release.wait(3)

        with patch.object(jobs, "_tune_prepare", side_effect=fake_prepare), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005, background=True)
            with jobs._TUNE_LOCK:
                jobs._TUNE_PREPARING.discard(t["id"])   # como si la app se hubiera reiniciado
            jobs._tune_reconcile()
            conn = jobs.db.connect()
            tune = dict(conn.execute("SELECT * FROM tunes WHERE id=?", (t["id"],)).fetchone())
            conn.close()
            release.set()
        self.assertEqual(tune["status"], "failed")
        self.assertIn("interrump", tune["message"])

    def test_cancelar_afinado_borra_trozos_y_montaje_de_la_validacion(self):
        from unittest.mock import patch
        video = self.write(os.path.join(jobs.LIBRARY_ROOT, "Peliculas", "canc.mkv"), b"V" * 10)
        clips = []

        def fake_cut(src, at, seconds, ext):
            p = self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas", f"clip-{at:.1f}{ext}"),
                           b"C" * 10)
            clips.append(p)
            return p

        def fake_montage(path, inicios, seconds, ext):
            return self.write(os.path.join(jobs.OUTPUT_ROOT, "pruebas",
                                           ".fuente-montaje.mkv"), b"M" * 10)

        with patch.object(jobs, "_cut_test_clip", side_effect=fake_cut), \
                patch.object(jobs, "_cut_test_montage", side_effect=fake_montage), \
                patch.object(jobs, "_probe_duration", return_value=600.0), \
                patch.object(jobs, "start_worker", lambda: None):
            t = jobs.start_tune("AV1 Prueba", video, "local", 0.98, 0.005)
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='done', ssim=0.98 WHERE tune_id=? AND tune_iter=1",
                         (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_reconcile()
            conn = jobs.db.connect()
            ver = conn.execute("SELECT test_src FROM jobs WHERE verify_tune=?", (t["id"],)).fetchone()
            conn.close()
            self.assertIsNotNone(ver)
            montaje = ver["test_src"]
            self.assertTrue(os.path.exists(montaje))
            self.assertTrue(all(os.path.exists(c) for c in clips))
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='running' WHERE tune_id=? AND tune_iter=1"
                         " AND tune_part=0", (t["id"],))
            conn.commit()
            conn.close()
            jobs.cancel_tune(t["id"])
            # el trozo en marcha aún podía estar en uso: se limpia al cerrarse
            self.assertTrue(all(os.path.exists(c) for c in clips))
            conn = jobs.db.connect()
            conn.execute("UPDATE jobs SET status='canceled' WHERE tune_id=? AND tune_iter=1"
                         " AND tune_part=0", (t["id"],))
            conn.commit()
            conn.close()
            jobs._tune_fail(t["id"], "cerrado")
        self.assertFalse(os.path.exists(montaje))
        self.assertTrue(all(not os.path.exists(c) for c in clips))

    def test_corte_afinado_webm_usa_contenedor_mkv(self):
        from unittest.mock import patch
        src = self.write(os.path.join(jobs.LIBRARY_ROOT, "Peliculas", "webm.webm"), b"V" * 10)

        def fake_run(cmd, **kw):
            self.write(cmd[-1], b"C" * 10)
            return mock.Mock(returncode=0, stderr="")

        with patch.object(jobs, "_probe", return_value={
                "streams": [{"codec_type": "video", "pix_fmt": "yuv420p"}]}), \
                patch.object(jobs.subprocess, "run", side_effect=fake_run):
            clip = jobs._cut_test_clip(src, 0.0, 10.0, ".webm")
        self.assertTrue(clip.endswith(".mkv"))
        self.assertTrue(os.path.isfile(clip))

    def test_pistas_simuladas_no_son_tautologicas(self):
        from unittest.mock import patch
        base = os.path.join(jobs.OUTPUT_ROOT, "pruebas", "sim")
        src = self.write(os.path.join(base, "src.mkv"), b"S" * 10)
        out = self.write(os.path.join(base, "out.mkv"), b"O" * 10)
        dref = {"streams": [
            {"codec_type": "audio", "codec_name": "aac", "tags": {"language": "spa"},
             "disposition": {}},
            {"codec_type": "subtitle", "codec_name": "subrip", "tags": {"language": "spa"},
             "disposition": {}},
        ]}
        dsrc = {"format": {"duration": "60"}, "streams": dref["streams"]}
        dout = {"format": {"duration": "60"}, "streams": [
            {"codec_type": "video", "codec_name": "av1", "width": 1920, "height": 1080},
            {"codec_type": "audio", "codec_name": "aac", "tags": {"language": "spa"},
             "disposition": {}},
        ]}
        prev = {
            "audio_out": [{"lang": "spa", "codec": "aac", "how": "copia aac", "channels": 2}],
            "subs_out": [{"lang": "spa", "codec": "subrip", "how": "copia"},
                         {"lang": "spa", "codec": "subrip", "how": "copia"}],
        }

        def probe(p):
            return dref if p == src else (dsrc if p == out else dref)

        def run(prev_x):
            with patch.object(jobs, "_probe", side_effect=probe), \
                    patch.object(jobs, "preview_tracks", return_value=prev_x), \
                    patch.object(jobs, "_decodes_clean", return_value=(True, "")), \
                    patch.object(jobs, "_timestamps_ok", return_value=(True, "")):
                checks = jobs.verify_output(out, out, "AV1 Prueba", tracks_ref=src)
            return {c["key"]: c for c in checks if c.get("key")}

        chk = run(prev)
        self.assertFalse(chk["subs"]["ok"])       # anuncia 2 copias y el original solo tiene 1
        self.assertEqual([(t["lang"], t["codec"]) for t in chk["audio"]["before"]], [("spa", "aac")])
        self.assertEqual([(t["lang"], t["codec"]) for t in chk["subs"]["before"]], [("spa", "subrip")])
        prev_ok = dict(prev, subs_out=prev["subs_out"][:1])
        self.assertTrue(run(prev_ok)["subs"]["ok"])

    def test_pistas_simuladas_de_la_prueba(self):
        prev = {
            "audio_out": [
                {"lang": "spa", "codec": "ac3", "how": "copia ac3", "channels": 6},
                {"lang": "eng", "codec": "aac", "how": "av_aac", "channels": 2},
            ],
            "subs_out": [
                {"lang": "spa", "codec": "subrip", "how": "copia"},
                {"lang": "eng", "codec": "hdmv_pgs_subtitle", "how": "quemado"},
            ],
        }
        dref = {"streams": [
            {"codec_type": "audio", "codec_name": "ac3",
             "tags": {"language": "spa"}, "disposition": {}},
            {"codec_type": "subtitle", "codec_name": "subrip",
             "tags": {"language": "spa"}, "disposition": {"forced": 1}},
            {"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
             "tags": {"language": "eng"}, "disposition": {}},
        ]}
        audio, subs = jobs._simulated_tracks(prev, dref)
        self.assertEqual([(a["lang"], a["codec"], a["src"]) for a in audio],
                         [("spa", "ac3", "orig"), ("eng", "aac", "conv")])
        self.assertTrue(audio[0]["sim"])
        self.assertEqual([(s["lang"], s["src"]) for s in subs],
                         [("spa", "orig"), ("eng", "burn")])
        self.assertTrue(subs[0]["forced"])

    def test_dos_pruebas_del_mismo_video_no_comparten_fichero(self):
        job = {"id": 901, "rel": "Peliculas/a.mkv", "path": os.path.join(LIB, "Peliculas", "a.mkv"),
               "preset": PRESET, "preset_full": PRESET, "kind": "test",
               "test_src": os.path.join(LIB, "Peliculas", "trozo.mkv")}
        with mock.patch.object(jobs, "_audio_plan", return_value=([], "")), \
             mock.patch.object(jobs, "_sub_args", return_value=[]):
            _cmd, out1, _note = jobs._build_cmd(job)
            job2 = dict(job, id=902)
            _cmd, out2, _note = jobs._build_cmd(job2)
        self.assertNotEqual(out1, out2)
        self.assertIn("#901", os.path.basename(out1))
        self.assertIn("#902", os.path.basename(out2))

    def test_estimacion_tamano_y_tiempo_de_la_prueba(self):
        from unittest.mock import patch
        conn = jobs.db.connect()
        try:
            cur = conn.execute(
                "INSERT INTO jobs (path, rel, name, size, duration, preset, preset_full,"
                " status, created, started)"
                " VALUES (?, 'est.mkv', 'est.mkv', 1, 60, 'P', 'P', 'done', 990, 1000)",
                (os.path.join(jobs.LIBRARY_ROOT, "no-existe-est.mkv"),))
            jid = cur.lastrowid
            conn.commit()
            # 100 s de salida para 60 s codificados; 120 s de encode.
            # El original dura 3600 s (60 veces más): 6000 s y 7200 s.
            with patch.object(jobs, "_probe_duration", return_value=3600.0):
                est_size, est_seconds = jobs._test_estimates(
                    conn, {"id": jid, "path": os.path.join(jobs.LIBRARY_ROOT, "no-existe-est.mkv"),
                           "duration": 60}, 100, 1120)
            conn.execute("DELETE FROM jobs WHERE id = ?", (jid,))
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(est_size, 6000)
        self.assertAlmostEqual(est_seconds, 7200.0, places=1)

class TestPistasBiblioteca(Base):
    """La biblioteca guarda todas las pistas de audio y subtítulos con su codec."""

    def test_probe_extrae_idioma_codec_canales_y_bitrate(self):
        import json
        datos = {
            "format": {"format_name": "matroska,webm", "duration": "120.5", "bit_rate": "5000000"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
                 "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "ac3", "channels": 6,
                 "tags": {"language": "spa"}, "bit_rate": "640000"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2,
                 "tags": {"language": "eng", "BPS-eng": "128000"}},
                {"codec_type": "subtitle", "codec_name": "subrip",
                 "tags": {"language": "spa"}, "disposition": {"forced": 1}},
                {"codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                 "tags": {"language": "eng"}, "disposition": {}},
            ],
        }
        r = mock.Mock(returncode=0, stdout=json.dumps(datos), stderr="")
        with mock.patch.object(scanner.subprocess, "run", return_value=r):
            out = scanner._probe("/tmp/pelicula.mkv")
        self.assertEqual(out["probe_ok"], 1)
        self.assertEqual(json.loads(out["audios"]), [
            {"lang": "spa", "codec": "ac3", "channels": 6, "bitrate": 640},
            {"lang": "eng", "codec": "aac", "channels": 2, "bitrate": 128},
        ])
        self.assertEqual(json.loads(out["subs"]), [
            {"lang": "spa", "codec": "subrip", "forced": True},
            {"lang": "eng", "codec": "hdmv_pgs_subtitle", "forced": False},
        ])


if __name__ == "__main__":
    unittest.main()


class TestPistasElegidas(Base):
    """Pistas elegidas a mano al encolar: mandan sobre el perfil en ese trabajo."""

    AUDIO = [
        {"n": 1, "lang": "spa", "channels": 6, "codec": "dts", "profile": "DTS-HD MA",
         "br": 3000, "title": "", "default": True, "comment": False},
        {"n": 2, "lang": "eng", "channels": 6, "codec": "ac3", "profile": "",
         "br": 448, "title": "", "default": False, "comment": False},
        {"n": 3, "lang": "eng", "channels": 2, "codec": "aac", "profile": "",
         "br": 128, "title": "Commentary", "default": False, "comment": True},
    ]
    SUBS = [
        {"n": 1, "lang": "spa", "codec": "subrip", "forced": True, "default": False, "title": ""},
        {"n": 2, "lang": "spa", "codec": "hdmv_pgs_subtitle", "forced": False,
         "default": False, "title": ""},
    ]

    def setUp(self):
        super().setUp()
        self.ruta = os.path.join(LIB, "Peliculas", "Pistas.mkv")
        for nombre, valor in (("_audio_tracks", self.AUDIO), ("_sub_tracks", self.SUBS)):
            p = mock.patch.object(jobs, nombre, side_effect=lambda _p, v=valor: [dict(t) for t in v])
            p.start()
            self.addCleanup(p.stop)

    def limpia(self, sel, preset=PRESET):
        return jobs.clean_selection(sel, self.ruta, preset)

    def test_completa_mezcla_y_bitrate_por_defecto(self):
        sel, err = self.limpia({"audio": [{"n": 1, "enc": "opus"}, {"n": 2, "enc": "copy"}]})
        self.assertIsNone(err)
        self.assertEqual(sel["audio"][0], {"n": 1, "enc": "opus", "br": 256, "mix": "5point1"})
        self.assertEqual(sel["audio"][1], {"n": 2, "enc": "copy", "br": None, "mix": "none"})
        self.assertEqual(sel["subs"], [])

    def test_rechaza_lo_que_no_cabe(self):
        malos = [
            {"audio": [{"n": 9, "enc": "copy"}]},
            {"audio": [{"n": 1, "enc": "wav"}]},
            {"audio": [{"n": 1, "enc": "ac3", "mix": "7point1"}]},
            {"audio": [{"n": 1, "enc": "mp3", "mix": "5point1"}]},
            {"audio": [{"n": 1, "enc": "opus", "br": 5000}]},
            {"subs": [{"n": 1, "burn": True}, {"n": 2, "burn": True}]},
            {"subs": [{"n": 1, "default": True}, {"n": 2, "default": True}]},
            {"subs": [{"n": 1, "forced": True}]},          # SRT: «solo forzados» saldría vacío
        ]
        for m in malos:
            sel, err = self.limpia(m)
            self.assertIsNone(sel, m)
            self.assertTrue(err, m)

    def test_mp4_no_admite_dts_ni_subtitulos_de_imagen(self):
        with mock.patch.object(jobs, "_preset_audio_cfg", return_value={"format": "av_mp4"}):
            self.assertIn("MP4", self.limpia({"audio": [{"n": 1, "enc": "copy"}]})[1])
            self.assertIn("MP4", self.limpia({"subs": [{"n": 2}]})[1])
            # quemado sí vale
            self.assertIsNone(self.limpia({"subs": [{"n": 2, "burn": True}]})[1])

    def test_argumentos_de_handbrake(self):
        sel, _ = self.limpia({
            "audio": [{"n": 2, "enc": "copy"}, {"n": 1, "enc": "eac3", "br": 640, "mix": "5point1"},
                      {"n": 1, "enc": "av_aac", "mix": "stereo"}],
            "subs": [{"n": 1, "default": True}, {"n": 2, "forced": True, "burn": True}]})
        args = jobs._sel_args(sel, self.ruta, PRESET)
        val = lambda op: args[args.index(op) + 1]   # noqa: E731
        self.assertEqual(val("--audio"), "2,1,1")              # el orden manda: la 1.ª es la principal
        self.assertEqual(val("-E"), "copy:ac3,eac3,av_aac")
        self.assertEqual(val("-B"), "0,640,160")
        self.assertEqual(val("--mixdown"), "none,5point1,stereo")
        self.assertEqual(val("--subtitle"), "1,2")
        self.assertIn("--subtitle-burned=2", args)
        self.assertIn("--subtitle-default=1", args)
        self.assertIn("--subtitle-forced=2", args)

    def test_copiar_dts_hd(self):
        sel, _ = self.limpia({"audio": [{"n": 1, "enc": "copy"}]})
        args = jobs._sel_args(sel, self.ruta, PRESET)
        self.assertEqual(args[args.index("-E") + 1], "copy:dtshd")
        self.assertIn("dtshd", args[args.index("--audio-copy-mask") + 1])

    def test_sin_pistas_quita_audio_y_subtitulos(self):
        sel, _ = self.limpia({"audio": [], "subs": []})
        args = jobs._sel_args(sel, self.ruta, PRESET)
        self.assertEqual(args[args.index("--audio") + 1], "none")
        self.assertEqual(args[args.index("--subtitle") + 1], "none")

    def test_subtitulos_se_ordenan_por_pista(self):
        # aunque lleguen al revés (llamada por API), quemar y por defecto
        # apuntan a la pista que toca: el índice es el de la salida ordenada
        sel, err = self.limpia({"subs": [{"n": 2, "forced": True, "burn": True},
                                         {"n": 1, "default": True}]})
        self.assertIsNone(err)
        self.assertEqual([x["n"] for x in sel["subs"]], [1, 2])
        args = jobs._sel_args(sel, self.ruta, PRESET)
        self.assertEqual(args[args.index("--subtitle") + 1], "1,2")
        self.assertIn("--subtitle-burned=2", args)
        self.assertIn("--subtitle-default=1", args)

    def test_se_guarda_al_encolar_y_manda_en_el_comando(self):
        self.write(self.ruta, b"x")
        self.addCleanup(lambda: os.path.exists(self.ruta) and os.unlink(self.ruta))
        with mock.patch.object(jobs, "start_worker"):
            ids, _ = jobs.enqueue([self.ruta], PRESET, sels={
                self.ruta: {"audio": [{"n": 2, "enc": "copy"}], "subs": []}})
        job = self.job(ids[0])
        self.assertEqual(jobs.job_selection(job)["audio"][0]["n"], 2)
        cmd, _out, nota = jobs._build_cmd(job)
        self.assertEqual(cmd[cmd.index("--audio") + 1], "2")
        self.assertNotIn("--audio-lang-list", cmd)
        self.assertIn("a mano", nota)
        # la verificación espera lo elegido, no lo del perfil
        prev = jobs.preview_tracks(self.ruta, PRESET, sel=jobs.job_selection(job))
        self.assertEqual([a["n"] for a in prev["audio_out"]], [2])
        self.assertTrue(prev["manual"])

    def test_seleccion_mala_no_encola_nada(self):
        with self.assertRaises(ValueError):
            jobs.enqueue([self.ruta], PRESET, sels={self.ruta: {"audio": [{"n": 7}]}})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)

    def test_cambiar_pistas_solo_en_cola(self):
        jid = self.add_job("Pistas.mkv", status="queued")
        sel, err = jobs.set_job_tracks(jid, {"audio": [{"n": 1, "enc": "opus"}]})
        self.assertIsNone(err)
        self.assertEqual(jobs.job_selection(self.job(jid))["audio"][0]["enc"], "opus")
        self.assertIsNone(jobs.set_job_tracks(jid, None)[1])              # vuelve al perfil
        self.assertIsNone(self.job(jid)["track_sel"])
        hecho = self.add_job("Otra.mkv", status="done")
        self.assertTrue(jobs.set_job_tracks(hecho, {"audio": []})[1])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe")
                     and (os.path.exists(jobs.HANDBRAKE) or shutil.which(jobs.HANDBRAKE)),
                     "necesita ffmpeg y HandBrakeCLI de verdad")
class TestCodificarDeVerdad(Base):
    """Una conversión real con HandBrakeCLI: los argumentos de las pistas
    elegidas a mano tienen que hacer lo que dicen, no solo estar bien escritos.
    Se salta sola donde no hay HandBrakeCLI (CI, un portátil sin él)."""

    def test_copia_la_pista_elegida_y_descarta_las_demas(self):
        d = tempfile.mkdtemp(prefix="encode-real-", dir=OUT)
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        src = os.path.join(d, "entrada.mkv")
        r = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=64x64:rate=10",
             "-f", "lavfi", "-i", "sine=frequency=440",
             "-f", "lavfi", "-i", "sine=frequency=880",
             "-t", "1",
             "-map", "0:v", "-map", "1:a", "-map", "2:a",
             "-c:v", "libx264", "-preset", "ultrafast",
             "-c:a:0", "aac", "-ac:a:0", "2",
             "-c:a:1", "ac3", "-ac:a:1", "6",
             "-metadata:s:a:0", "language=spa", "-metadata:s:a:1", "language=eng",
             src],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual([t["codec"] for t in jobs._audio_tracks(src)], ["aac", "ac3"])
        sel, err = jobs.clean_selection({"audio": [{"n": 2, "enc": "copy"}], "subs": []},
                                        src, "My Presets/H265 Prueba")
        self.assertIsNone(err)
        out_path = os.path.join(d, "salida.mkv")
        # los presets de prueba son mínimos y HandBrake real no los importa;
        # aquí se pasa el vídeo a pelo y se prueban los args de las pistas
        cmd = ([shutil.which(jobs.HANDBRAKE) or jobs.HANDBRAKE, "-i", src,
                "-o", out_path, "--format", "av_mkv", "-e", "x265", "-q", "24",
                "--encoder-preset", "ultrafast", "--no-markers"]
               + jobs._sel_args(sel, src, "My Presets/H265 Prueba"))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, repr(cmd) + (r.stderr or r.stdout)[-500:])
        self.assertTrue(os.path.exists(out_path))
        salida = scanner._probe(out_path)
        self.assertTrue(salida["probe_ok"])
        pistas = json.loads(salida["audios"])
        self.assertEqual([(t["codec"], t["lang"]) for t in pistas], [("ac3", "eng")])
        self.assertEqual(pistas[0]["channels"], 6)
