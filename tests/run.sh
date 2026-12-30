#!/bin/sh
# Lanza todas las pruebas. No tocan la biblioteca ni convierten nada: usan una
# base, unos perfiles y unos ficheros temporales (ver tests/__init__.py).
set -e
cd "$(dirname "$0")/.."
exec python3 -m unittest -v tests.test_core tests.test_jobs tests.test_api tests.test_worker \
     tests.test_bot tests.test_imagen tests.test_wizard tests.test_insights tests.test_torrents tests.test_whatsnew "$@"
