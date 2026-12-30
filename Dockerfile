# Nombre de la imagen base una sola vez: se usa en el FROM y en la etiqueta que
# deja escrito sobre qué está construida.
ARG BASE_IMAGE=python:3.12-slim
FROM ${BASE_IMAGE}
ARG BASE_IMAGE

# Versión que anuncia la imagen (etiqueta OCI de abajo). La pasa el workflow
# desde el tag (v1.1.2 → 1.1.2); al construir a mano se puede pisar:
#   docker build --build-arg VERSION=1.1.2 -t codec-forge .
ARG VERSION=dev

# Etiquetas OCI estándar: son las que leen Watchtower, Diun, Portainer o Docker
# Desktop para saber qué versión tienen delante sin abrir la app.
LABEL org.opencontainers.image.title="Codec Forge" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.source="https://github.com/SamuelJimenezCampillo/codec-forge" \
      org.opencontainers.image.url="https://github.com/SamuelJimenezCampillo/codec-forge" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.description="Auditoría de codecs y conversión de la biblioteca con HandBrake (AV1/H.265)" \
      org.opencontainers.image.documentation="https://github.com/SamuelJimenezCampillo/codec-forge#readme" \
      org.opencontainers.image.authors="Samuel Jiménez" \
      org.opencontainers.image.base.name="${BASE_IMAGE}"

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

# Intel QSV (también AV1 por QSV en Arc / iGPU recientes): HandBrake lo trae
# compilado, pero sin el driver VA-API iHD y el runtime oneVPL no aparece ningún
# qsv_*. El driver está en «non-free» y solo existe para amd64; en arm64 se
# instala lo de siempre. Sin /dev/dri en el compose no cambia nada.
ARG TARGETARCH
RUN set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    intel=""; \
    if [ "$arch" = "amd64" ]; then \
      sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources; \
      intel="intel-media-va-driver-non-free libmfx-gen1.2 vainfo"; \
    fi; \
    apt-get update; \
    apt-get install -y --no-install-recommends ffmpeg handbrake-cli $intel; \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
# agente para convertir en otra máquina (python3 /app/worker.py)
COPY worker.py ./worker.py
COPY static ./static
COPY CHANGELOG.md ./CHANGELOG.md
# relanza la app si se reinicia para actualizar código; las conversiones van en
# su propia sesión, así que un reinicio no las corta
COPY run.sh ./run.sh

EXPOSE 8080
CMD ["/bin/sh", "/app/run.sh"]

# Cuándo y desde qué commit se construyó. Van al final a propósito: cambian en
# cada build y cualquier capa detrás de ellos se reconstruiría siempre en vez de
# salir de la caché.
ARG BUILD_DATE
ARG VCS_REF
LABEL org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.revision="${VCS_REF}"
