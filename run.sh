#!/bin/sh
# Arranca la app y la relanza si se cae o si se pide un reinicio para actualizar
# el código. HandBrakeCLI se lanza en su propia sesión (setsid), así que reiniciar
# la app NO interrumpe la conversión en curso.
set -u
mkdir -p /data/logs
rm -f /data/stop-app
while [ ! -f /data/stop-app ]; do
  echo "[codec-forge] arrancando en :8080 (Python $(python3 -V 2>&1 | cut -d" " -f2))"
  uvicorn app.main:app --host 0.0.0.0 --port 8080 --log-level warning &
  pid=$!
  echo "$pid" > /data/app.pid
  wait "$pid"
  code=$?
  echo "[run.sh] la app terminó (código $code); reinicio en 2 s" >&2
  sleep 2
done
