#!/bin/sh
# Lanza las pruebas (no tocan la biblioteca: usan una base y un presets.json
# temporales).
set -e
cd "$(dirname "$0")/.."
exec python3 -m unittest -v tests.test_core
