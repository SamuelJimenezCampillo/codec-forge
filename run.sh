#!/bin/sh
# Arranca la app y la relanza si se cae o si se pide un reinicio para actualizar
# el código. HandBrakeCLI se lanza en su propia sesión (setsid), así que reiniciar
# la app NO interrumpe la conversión en curso.
#
# Al parar el contenedor (docker stop, una actualización) Docker manda SIGTERM:
# se deja la marca /data/stop-app y se pasa la señal a la app, que corta lo que
# esté convirtiendo y lo devuelve a la cola. Sin esto, sh (PID 1) ignoraba la
# señal y Docker lo mataba todo a los 10 s, dejando el trabajo en «error».
set -u
mkdir -p /data/logs
rm -f /data/stop-app
pid=""
parar() {
  touch /data/stop-app
  [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null
}
trap parar TERM INT
while [ ! -f /data/stop-app ]; do
  echo "[codec-forge] arrancando en :8080 (Python $(python3 -V 2>&1 | cut -d" " -f2))"
  uvicorn app.main:app --host 0.0.0.0 --port 8080 --log-level warning &
  pid=$!
  echo "$pid" > /data/app.pid
  wait "$pid"
  code=$?
  if [ -f /data/stop-app ]; then
    # la señal corta el primer wait: se espera a que la app acabe de verdad
    wait "$pid" 2>/dev/null
    echo "[run.sh] contenedor parado" >&2
    break
  fi
  echo "[run.sh] la app terminó (código $code); reinicio en 2 s" >&2
  sleep 2
done
