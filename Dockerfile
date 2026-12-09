FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg handbrake-cli \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
# agente para convertir en otra máquina (python3 /app/worker.py)
COPY worker.py ./worker.py
COPY static ./static
# relanza la app si se reinicia para actualizar código; las conversiones van en
# su propia sesión, así que un reinicio no las corta
COPY run.sh ./run.sh

EXPOSE 8080
CMD ["/bin/sh", "/app/run.sh"]
