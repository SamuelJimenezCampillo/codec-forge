"""Etiquetas OCI de las imágenes (Dockerfile y workflow).

No construye nada: comprueba que las etiquetas siguen ahí y que la versión que
anuncia la imagen sale de un único sitio (app/version.py, vía el tag).
"""
import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLAVES = (
    "org.opencontainers.image.title",
    "org.opencontainers.image.version",
    "org.opencontainers.image.source",
    "org.opencontainers.image.url",
    "org.opencontainers.image.licenses",
    "org.opencontainers.image.description",
    "org.opencontainers.image.documentation",
    "org.opencontainers.image.authors",
    "org.opencontainers.image.base.name",
    "org.opencontainers.image.created",
    "org.opencontainers.image.revision",
)


def leer(*partes):
    with open(os.path.join(RAIZ, *partes), encoding="utf-8") as fh:
        return fh.read()


class TestEtiquetasOCI(unittest.TestCase):
    def test_los_dos_dockerfile_llevan_las_etiquetas_oci(self):
        for fichero in ("Dockerfile", "Dockerfile.worker"):
            texto = leer(fichero)
            for clave in CLAVES:
                self.assertIn(clave, texto, f"{fichero}: falta {clave}")
            # un solo bloque LABEL no basta: la versión tiene que venir del ARG
            self.assertRegex(texto, r"ARG VERSION=", f"{fichero}: falta ARG VERSION")

    def test_la_version_de_la_imagen_se_puede_pisar_al_construir(self):
        for fichero in ("Dockerfile", "Dockerfile.worker"):
            texto = leer(fichero)
            self.assertIn('org.opencontainers.image.version="${VERSION}"', texto)

    def test_el_workflow_pasa_los_valores_y_no_repite_las_etiquetas(self):
        yml = leer(".github", "workflows", "docker.yml")
        for clave in ("VERSION=", "BUILD_DATE=", "VCS_REF="):
            self.assertIn(f"build-args:", yml)
            self.assertIn(clave, yml)
        # las etiquetas viven en el Dockerfile: si vuelven al yml, se separan
        self.assertNotIn("org.opencontainers.image.title", yml)
        # la versión del tag se compara con app/version.py
        self.assertIn("app/version.py", yml)
        self.assertIn("no coincide con app/version.py", yml)

    def test_el_sed_del_workflow_saca_la_version_de_version_py(self):
        """El workflow lee la versión con sed; que el formato le siga sirviendo."""
        linea = [l for l in leer("app", "version.py").splitlines()
                 if l.startswith("__version__")][0]
        m = re.match(r'^__version__ = "(.*)"$', linea)
        self.assertIsNotNone(m, linea)
        assert m is not None          # para el analizador, no para el test
        self.assertRegex(m.group(1), r"^\d+\.\d+\.\d+$")

    def test_el_agente_tiene_version_propia_y_tags_separados(self):
        """La imagen del agente se versiona aparte: worker-vX.Y.Z y WORKER_VERSION."""
        yml = leer(".github", "workflows", "docker.yml")
        self.assertIn("worker-v*", yml)
        self.assertIn("WORKER_VERSION", yml)
        self.assertIn("WORKER_VERSION =", yml)
        self.assertIn("no coincide con worker.py (WORKER_VERSION", yml)
        # la versión del agente sale de worker.py, no de app/version.py
        self.assertIn('s/^WORKER_VERSION =', yml)
        linea = [l for l in leer("worker.py").splitlines()
                 if l.startswith("WORKER_VERSION")][0]
        m = re.match(r'^WORKER_VERSION = "(.*)"$', linea)
        self.assertIsNotNone(m, linea)
        assert m is not None
        self.assertRegex(m.group(1), r"^\d+\.\d+\.\d+$")

    def test_el_compose_del_agente_usa_su_propio_tag(self):
        texto = leer("docker-compose.worker.image.yml")
        self.assertIn("codec-forge-worker:${WORKER_TAG:-latest}", texto)
        self.assertNotIn("codec-forge-worker:${TAG", texto)

    def test_los_compose_de_construccion_pasan_la_version(self):
        """Los compose que construyen la imagen (no los que bajan la publicada)."""
        for fichero in ("docker-compose.example.yml", "docker-compose.quickstart.yml"):
            texto = leer(fichero)
            self.assertIn("VERSION: ${VERSION:-dev}", texto, fichero)


if __name__ == "__main__":
    unittest.main()
