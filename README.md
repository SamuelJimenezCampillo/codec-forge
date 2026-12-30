# Codec Forge

**Idioma:** Español · [English](README.en.md)

Web local para auditar los codecs de la biblioteca de Jellyfin y convertirla a
AV1/H.265 con HandBrake: cola de conversiones, verificación de cada salida,
sustitución del original y cálculo de ahorro.

- Escanea la biblioteca con `ffprobe` y cachea en SQLite (`./data/library.db`).
- La UI lee de la caché, así que navegar es instantáneo aunque el NAS sea NFS.
- Rescaneo incremental al arrancar y cada N horas (configurable en Ajustes).
- Si le conectas qBittorrent, Transmission o los dos a la vez, la Biblioteca
  enseña cuánto lleva compartiéndose cada fichero y avisa antes de convertir o
  sustituir uno que aún no ha llegado al mínimo de días (7 por defecto).

## Índice

- [Puesta en marcha](#puesta-en-marcha)
  - [Lo rápido (sin editar ficheros)](#lo-rapido-sin-editar-ficheros)
  - [Sin clonar nada (imagen publicada)](#sin-clonar-nada-imagen-publicada)
  - [Con rutas propias](#con-rutas-propias)
- [Ejemplos de docker-compose](#ejemplos-de-docker-compose)
  - [1. El mínimo](#1-el-minimo)
  - [2. Con avisos, Jellyfin y token de agentes](#2-con-avisos-jellyfin-y-token-de-agentes)
  - [3. Con un .env al lado (sin repetir valores)](#3-con-un-env-al-lado-sin-repetir-valores)
  - [4. Agente en otra máquina](#4-agente-en-otra-maquina)
  - [5. Con GPU](#5-con-gpu)
- [Ajustes (en la web) e idiomas](#ajustes-e-idiomas)
- [Qué muestra](#que-muestra)
- [Inicio: lo conseguido y la cola](#inicio)
- [Variables de entorno](#variables-de-entorno)
- [Conversión a AV1 / H.265 con HandBrake](#conversion-av1-h265)
- [Importar perfiles de HandBrake](#importar-perfiles-de-handbrake)
  - [Crear un perfil sin salir de la app](#crear-un-perfil)
  - [Cambiar el CRF y la velocidad de un perfil](#cambiar-el-crf-y-la-velocidad-de-un-perfil)
- [Verificación de cada conversión](#verificacion-de-cada-conversion)
  - [Probar antes de convertir (tres fragmentos de 20 s)](#probar-conversion)
  - [Afinar el RF de un perfil (SSIM objetivo)](#afinar-perfil)
- [Sustituir el original (con tu aprobación)](#sustituir-el-original)
  - [Sustituir varios a la vez](#sustituir-varios-a-la-vez)
- [Vista «Pendientes»](#vista-pendientes)
  - [Navegación](#navegacion)
  - [Alcances](#alcances)
  - [Estimaciones](#estimaciones)
  - [Prueba de velocidad a 720p, 1080p y 4K](#prueba-de-velocidad)
- [Pausa automática si Jellyfin transcodifica](#pausa-automatica-jellyfin)
- [Bot de Telegram (avisos y comandos)](#bot-de-telegram)
  - [Comando /status](#comando-status)
  - [Comando /sustituir](#comando-sustituir)
- [Convertir en otra máquina (agente)](#convertir-en-otra-maquina)
- [Copia de seguridad y actualización](#copia-de-seguridad)
- [Seguridad](#seguridad)
- [Problemas frecuentes](#problemas-frecuentes)
- [Pruebas](#pruebas)
- [Licencia](#licencia)
- [Notas](#notas)

## Puesta en marcha <a id="puesta-en-marcha"></a>

Requisitos: Docker con Compose y una biblioteca de vídeo en el host (local o NFS
montado). HandBrake y ffprobe van dentro de la imagen: no hay que instalar nada
más.

### Lo rápido (sin editar ficheros) <a id="lo-rapido-sin-editar-ficheros"></a>

    git clone https://github.com/SamuelJimenezCampillo/codec-forge.git codec-forge
    cd codec-forge
    ln -s /ruta/a/tu/biblioteca ./biblioteca      # o cópiala ahí
    mkdir -p convertidos data
    cp -r ~/.config/ghb ./presets                 # carpeta con presets.json
    docker compose -f docker-compose.quickstart.yml up -d --build

Abrir `http://IP-DEL-SERVIDOR:8099`. Todo lo demás —idioma, audio, Jellyfin,
avisos de Telegram, acceso con contraseña— se configura en **Ajustes** y se
guarda en `./data`.

### Sin clonar nada (imagen publicada) <a id="sin-clonar-nada-imagen-publicada"></a>

Si no quieres el código en tu equipo, basta con un fichero:

    mkdir codec-forge && cd codec-forge
    curl -O https://raw.githubusercontent.com/SamuelJimenezCampillo/codec-forge/main/docker-compose.image.yml
    mv docker-compose.image.yml docker-compose.yml
    mkdir -p convertidos data
    ln -s /ruta/a/tu/biblioteca ./biblioteca
    cp -r ~/.config/ghb ./presets
    docker compose up -d

La imagen (`ghcr.io/samueljimenezcampillo/codec-forge`) se publica en cada
versión para `amd64` y `arm64`. Por defecto baja `latest`; para fijar una
versión, `TAG=1.7.1 docker compose up -d`.

### Etiquetas de la imagen <a id="etiquetas-de-la-imagen"></a>

Las dos imágenes (la app y el agente, `ghcr.io/samueljimenezcampillo/codec-forge-worker`)
llevan las **etiquetas OCI** estándar —`org.opencontainers.image.version`,
`revision`, `created`, `source`, `licenses`…—, las mismas que usan Watchtower,
Diun, Portainer o Docker Desktop para decir qué versión tienes y si hay una
nueva. Se ven sin arrancar el contenedor:

    docker inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' codec-forge

La versión la pone el workflow desde el tag (`v1.7.1` → `1.7.1`) y **falla el
build si no coincide con `app/version.py`**, así que la etiqueta no puede decir
una cosa y el código otra. Al construir a mano, `VERSION=1.7.1 docker compose
build` (o `docker build --build-arg VERSION=1.7.1 .`); sin nada, la imagen se
identifica como `dev`.

**El agente se versiona por separado.** La app usa tags `vX.Y.Z` (solo construye
`codec-forge`) y el agente usa tags `worker-vX.Y.Z` (solo construye
`codec-forge-worker`); cada workflow comprueba su propia fuente, `app/version.py`
o `WORKER_VERSION` en `worker.py`. Así una versión de la app no obliga a
actualizar los agentes si `worker.py` no ha cambiado, y el agente puede sacar
versión propia cuando cambie. La versión actual del agente es
`worker-v1.5.6`, independiente de la versión de la app. `VERSION`
en `worker.py` sigue siendo el nivel de protocolo con el servidor, no la versión
comercial. Para fijar la imagen del agente: `WORKER_TAG=1.5.6 docker compose -f
docker-compose.worker.image.yml up -d`.

### Con rutas propias <a id="con-rutas-propias"></a>

    cp docker-compose.example.yml docker-compose.yml
    cp .env.example .env          # ajusta LIBRARY_PATH, OUTPUT_PATH, PRESETS_DIR…
    docker compose up -d --build

Abrir en el navegador: `http://IP-DEL-SERVIDOR:8099` (o el `PORT` que pongas).

Las conversiones se escriben en `OUTPUT_PATH` y, al sustituir un original, la
conversión ocupa su sitio en la biblioteca. El `presets.json` de la GUI de
HandBrake se monta **en solo lectura** en `/presets`.

Si prefieres escribir el compose tú, abajo están los ejemplos completos:
[Ejemplos de docker-compose](#ejemplos-de-docker-compose).

## Ejemplos de docker-compose <a id="ejemplos-de-docker-compose"></a>

El fichero oficial ya está hecho (`docker-compose.image.yml`), pero esto es lo
mismo escrito a mano, por si prefieres adaptarlo o saber qué hace cada línea.
Se guarda como `docker-compose.yml` y se arranca con `docker compose up -d`.

### 1. El mínimo <a id="1-el-minimo"></a>

    services:
      codec-forge:
        image: ghcr.io/samueljimenezcampillo/codec-forge:1.1.0
        container_name: codec-forge
        restart: unless-stopped
        ports:
          - "8099:8080"
        environment:
          - TZ=Europe/Madrid
          - FILE_UID=1000          # el número que da id -u
          - FILE_GID=1000          # el número que da id -g
        volumes:
          - /ruta/a/tu/biblioteca:/media:ro     # leer: escanear y convertir
          - /ruta/a/tu/biblioteca:/library      # escribir: sustituir
          - /ruta/a/convertidos:/output
          - /ruta/a/handbrake/ghb:/presets:ro   # carpeta con presets.json
          - ./data:/data

Dos cosas que se atragantan si no se saben:

- **La biblioteca va montada dos veces.** `/media` en solo lectura (escanear y
  convertir) y `/library` con escritura, que solo se toca cuando apruebas
  sustituir un original. Sin el segundo montaje la app funciona, pero no puede
  sustituir.
- **Si montas las carpetas por separado** (`/library/Pelis`, `/library/Series`…),
  monta también una para las copias: `/ruta/a/originales:/library/_Originales`.
  Sin ella las copias quedarían dentro del contenedor y se perderían al
  recrearlo, así que la app se niega a sustituir y lo explica.
- **`FILE_UID`/`FILE_GID`**: si no los pones, los ficheros generados salen como
  `root` y Jellyfin puede no poder escribir al lado. Se sacan con `id -u` y
  `id -g` en el equipo.

Telegram, Jellyfin, Emby, Plex, el escaneo y el resto de opciones se configuran
después en la web (**Ajustes**): no hace falta tocar el compose para eso.

### 2. Con avisos, Jellyfin y token de agentes <a id="2-con-avisos-jellyfin-y-token-de-agentes"></a>

Si prefieres dejar fijados en el compose los avisos y Jellyfin (valen como valor
inicial; lo que pongas en Ajustes manda), estas son las líneas opcionales:

    services:
      codec-forge:
        image: ghcr.io/samueljimenezcampillo/codec-forge:1.1.0
        container_name: codec-forge
        restart: unless-stopped
        ports:
          - "8099:8080"
        environment:
          - TZ=Europe/Madrid
          - FILE_UID=1000
          - FILE_GID=1000
          # avisos por Telegram
          - TELEGRAM_BOT_TOKEN=123456:ABC...
          - TELEGRAM_CHAT_ID=123456789
          - PUBLIC_URL=http://192.168.1.10:8099
          # pausa si Jellyfin está transcodificando
          - JELLYFIN_URL=http://192.168.1.10:8096
          - JELLYFIN_API_KEY=xxxxxxxxxxxxxxxx
          # cerrar la API de los agentes (el mismo valor en cada agente)
          - WORKER_TOKEN=una-cadena-larga-al-azar
        volumes:
          - /ruta/a/tu/biblioteca:/media:ro
          - /ruta/a/tu/biblioteca:/library
          - /ruta/a/convertidos:/output
          - /ruta/a/handbrake/ghb:/presets:ro
          - ./data:/data

Si no pones `WORKER_TOKEN`, la API de los agentes queda abierta a la red local
(como antes de la 1.0).

### 3. Con un `.env` al lado (sin repetir valores) <a id="3-con-un-env-al-lado-sin-repetir-valores"></a>

`docker-compose.yml`:

    services:
      codec-forge:
        image: ghcr.io/samueljimenezcampillo/codec-forge:${TAG:-latest}
        container_name: codec-forge
        restart: unless-stopped
        ports:
          - "${PORT:-8099}:8080"
        env_file: .env
        volumes:
          - ${LIBRARY_PATH}:/media:ro
          - ${LIBRARY_PATH}:/library
          - ${OUTPUT_PATH}:/output
          - ${PRESETS_DIR}:/presets:ro
          - ./data:/data

`.env`:

    TAG=1.7.1
    PORT=8099
    LIBRARY_PATH=/volume1/Biblioteca
    OUTPUT_PATH=/volume1/Biblioteca/HandBrake/Convertidos
    PRESETS_DIR=/volume1/docker/handbrake/ghb
    TZ=Europe/Madrid
    FILE_UID=1026
    FILE_GID=100
    WORKER_TOKEN=

Con `env_file` los valores llegan tal cual al contenedor y las rutas del host se
interpolan en los volúmenes.

### 4. Agente en otra máquina <a id="4-agente-en-otra-maquina"></a>

Va aparte y no abre puertos: pide trabajo al servidor.

    services:
      worker:
        image: ghcr.io/samueljimenezcampillo/codec-forge-worker:${WORKER_TAG:-latest}
        container_name: codec-forge-worker
        restart: unless-stopped
        environment:
          - WORKER_SERVER=http://192.168.1.10:8099
          - WORKER_NAME=mi-pc
          - WORKER_HOST=Mi PC
          - WORKER_TOKEN=una-cadena-larga-al-azar   # el mismo del servidor
          - TZ=Europe/Madrid
          - WORKER_POLL=10
          - PRESETS_FILE=/data/presets.json
        volumes:
          - /ruta/a/la/biblioteca:/media:ro
          - /ruta/a/convertidos:/output
          - ./worker-data:/data

Las rutas de dentro tienen que ser las mismas que en el servidor (`/media` y
`/output`), porque el comando de HandBrake que llega usa esas rutas. El agente se
descarga el `presets.json` efectivo del servidor.

### 5. Con GPU <a id="5-con-gpu"></a>

El perfil de HandBrake tiene que usar el codificador por hardware (NVENC o QSV);
además hay que pasarle el dispositivo al contenedor:

    services:
      codec-forge:
        # … lo de arriba …
        gpus: all                      # NVIDIA, con nvidia-container-toolkit
        # devices:
        #   - /dev/dri:/dev/dri        # Intel QSV
        # group_add:
        #   - "video"                  # Intel, para poder usar /dev/dri
        #   - "render"

En el agente se pone igual, en su servicio.

Por defecto **todo va con procesador** (x264, x265 y SVT-AV1). La imagen trae
HandBrake 1.9.2 compilado con NVENC y QSV, pero sin ningún dispositivo dentro,
así que los codificadores por hardware no aparecen hasta que se le pasan.

| Aceleración | ¿Funciona con la imagen tal cual? | Qué hace falta |
|---|---|---|
| CPU (x264, x265, SVT-AV1) | Sí | nada |
| NVIDIA NVENC | Soporte compilado, pero sin dispositivo | `gpus: all` + `nvidia-container-toolkit` en el host |
| Intel QSV | Sí en amd64 (driver iHD y oneVPL incluidos) | `devices: /dev/dri` + `group_add: ["video", "render"]` |
| AMD VCN | Soporte compilado (`vce_*`) | `devices: /dev/dri` + driver Mesa |

Para NVIDIA el dispositivo va con el contenedor, no basta montar `/dev/dri` ni
las librerías a mano: hace falta `nvidia-container-toolkit` en el host (el
driver de WSL también lo pide; se instala dentro de la distro) y **reiniciar el
demonio de Docker una vez** para que registre el runtime. Después:

    docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu22.04 nvidia-smi

Si eso muestra la tarjeta, `gpus: all` en el servicio ya sirve. Los nombres de
codificador de HandBrake son `nvenc_h264`, `nvenc_h265` y `nvenc_av1` (los
perfiles de la GUI «Hardware/H.26x NVENC» ya los usan).

En **WSL (Windows)** hay dos trampas más, comprobadas con una RTX 5070:

1. Hace falta registrar el runtime la primera vez:

        nvidia-ctk runtime configure --runtime=docker
        systemctl restart docker

   Si no, `gpus: all` falla con `could not select device driver "" with
   capabilities: [[gpu]]`.
2. Con `gpus: all` el `nvidia-smi` funciona dentro del contenedor, pero
   HandBrake no encontraba `libnvidia-encode.so.1` (la librería de NVENC vive
   en `/usr/lib/wsl/lib` y el toolkit no la inyecta). Se monta y se apunta
   `LD_LIBRARY_PATH` ahí:

        environment:
          - LD_LIBRARY_PATH=/usr/lib/wsl/lib
        volumes:
          - /usr/lib/wsl/lib:/usr/lib/wsl/lib:ro

3. Los perfiles NVENC de AV1 no aceptan `VideoProfile` distinto de `auto`
   (`Error setting option profile to value main`). Los perfiles que trae la GUI
   ya vienen con `auto`; uno hecho a mano, que lo lleve.

Medido en un equipo con RTX 5070, 30 s de 1080p:

| Encoder | Tiempo | Tamaño |
|---|---|---|
| SVT-AV1 (CPU q32) | 40 s | 15,6 MB |
| AV1 NVENC (p5, cq32) | 3 s | 23,2 MB |
| x265 (CPU q24) | 34 s | 23,1 MB |
| H.265 NVENC (p5, cq28) | 2 s | 18,7 MB |

Es **12-17 veces más rápido**, pero AV1 por GPU da ficheros bastante más grandes
a igual ajuste. Si el objetivo es ahorrar espacio, el CPU sigue comprimiendo
mejor; la GPU compensa para pasar rápido o para el material que importa menos.

Con la misma RTX 5070 y un perfil propio `nvenc_av1` (CQ 32, `medium`), medido
con las pruebas de velocidad (clips de 30 s):

| Prueba | Velocidad | Tamaño vs. original |
|---|---|---|
| 720p → 1220×544 | 358 fps | 80 % |
| 1080p → 1794×816 | 287 fps | 73 % |
| 4K → 1080p | 298 fps | 56 % |

El mismo PC con SVT-AV1 por CPU va a ~22 fps a 1080p y deja el fichero en ~34 %.
La cuenta es la de siempre: la GPU acaba antes, la CPU ahorra más disco.

Para Intel, las imágenes amd64 (la del servidor y la del agente) ya traen el
driver VA-API iHD (`intel-media-va-driver-non-free`, de Debian «non-free») y el
runtime oneVPL (`libmfx-gen1.2`), que es lo que HandBrake necesita para QSV,
incluido AV1 en Arc y en las iGPU recientes. En el compose basta con
`devices: ["/dev/dri:/dev/dri"]` y `group_add: ["video", "render"]`. Se comprueba
dentro del contenedor:

    vainfo                          # debe salir «Intel iHD driver»
    HandBrakeCLI --help | grep qsv  # qsv_h264, qsv_h265, qsv_av1…

Si `group_add` por nombre no funciona (el grupo `render` del host tiene otro
número), se pone el GID: `stat -c %g /dev/dri/renderD128`. En arm64 no hay
driver de Intel, así que esas imágenes siguen igual.

En cualquiera de los dos casos el **perfil de HandBrake** tiene que ser de los de
hardware (`Hardware/… NVENC` o `Hardware/… QSV`): con un perfil por software el
dispositivo da igual, se sigue usando el procesador.

## Ajustes (en la web) e idiomas <a id="ajustes-e-idiomas"></a>

La pestaña **Ajustes** guarda en la base de datos todo lo que no viene del perfil
de HandBrake, sin tocar el compose:

- **Idioma de la interfaz**: español o inglés (la estructura admite más idiomas
  añadiendo un diccionario en `static/app.js`).
- **Audio**: idiomas preferidos en orden (`spa,eng,…`, códigos ISO 639-2 o vacío
  para usar los del perfil), qué hacer si no hay ninguna pista en esos idiomas
  (todas las del fichero / solo la primera, que suele ser el audio original /
  ninguna) y si se prefiere la pista más ligera entre las del mismo idioma.
- **Subtítulos**: idiomas a conservar (`spa,eng`, vacío = los del perfil) y qué
  pistas: todas las de esos idiomas, solo la primera de cada uno o ninguna. Con
  idiomas puestos mandan sobre el perfil aunque este no conserve subtítulos. Los
  subtítulos quemados siguen dependiendo del perfil. Antes de encolar se
  comprueban todos los ficheros marcados: el aviso resume las pistas de audio y
  subtítulos que tendrá la mayoría y enseña aparte los que salen distinto (y,
  arriba del todo, los que se quedarían sin audio).
- **Conversión**: perfil por defecto y guardar copia del original al sustituir.
- **Calidad**: analizar SSIM automáticamente al terminar y umbral para avisar.
- **Estimaciones**: precio de la luz (€/kWh) y vatios de cada máquina, para
  estimar lo que cuesta convertir (en la cola, en Pendientes y en la tabla de
  rendimiento). Los vatios van una línea por máquina, `maquina=vatios`:
  `local=40`, `pcsamuel=300`, `synology=20`. El coste es
  `segundos / 3600 × vatios / 1000 × €/kWh`: cuenta el tiempo de reloj (pausas
  incluidas) y es lo que gasta la conversión, no el equipo entero encendido.
  Sin precio o sin vatios de esa máquina no se enseña coste: no se inventa.
  Los vatios son los del equipo entero (medidos en la pared o con
  `nvidia-smi`/`power.draw` si el perfil usa GPU), no los de una carga.
- **Jellyfin / Emby / Plex**: URL y clave de API (la clave no se devuelve al navegador),
  pausar si transcodifica vídeo o también audio, y si al pausar se congela
  HandBrake o se devuelve a la cola.
- **Torrents (tiempo compartido)**: un bloque para qBittorrent y otro para
  Transmission (se pueden usar los dos a la vez; deja la URL en blanco para no
  usar uno), cada uno con URL, usuario y contraseña (las contraseñas no se
  devuelven al navegador) y la ruta con la que ve la biblioteca (`/biblioteca` si
  aquí es `/media`). Solo se lee su API: la Biblioteca añade la columna
  **Compartido** (cuánto lleva sembrando cada fichero, ordenable; los que comparte
  una carpeta cuentan para lo que cuelga de ella; si está en los dos clientes se
  toma el tiempo menor) y, con un mínimo de días (7 por defecto; 0 = no avisar),
  al convertir o sustituir avisa de los que aún no llegan y pide confirmación. Si
  un cliente no responde, la Biblioteca sigue funcionando con los datos del otro.
- **Biblioteca**: cada cuántas horas rescanear, hilos de `ffprobe`, escanear al
  arrancar y carpetas que no se escanean (un nombre, como `Extras`, se salta esté
  donde esté; una ruta, como `Series/Viejas`, solo esa). Las instantáneas y
  papeleras de los NAS se saltan siempre, sin tener que taparlas en el compose:
  `#snapshot` (Synology), `@Recently-Snapshot` (QNAP), `.zfs` (TrueNAS, Unraid
  con ZFS), `.snapshots` (btrfs/snapper), `.snapshot` y `~snapshot` (NetApp),
  `#recycle`, `@Recycle`, `@eaDir`… y cualquier carpeta que empiece por punto.
- **Avisos e histórico**: qué eventos mandan mensaje (terminado / error /
  sustitución / máquinas / pausas por Jellyfin, Emby o Plex / cola vacía) y días de
  retención (0 = siempre). Con una cola larga los avisos **se agrupan**: los 3
  primeros de cada tipo salen normales y, si siguen llegando, el resto va en un
  resumen cada «Agrupar avisos» minutos (10 por defecto; 0 = siempre uno por
  conversión): cuántas terminaron, cuántas hay que revisar, lo ahorrado y lo
  que queda en cola. Sin eso, 1500 conversiones son 1500 mensajes y Telegram
  corta a partir de unos 20 por minuto. Cuando la cola se vacía llega un
  balance de todo lo convertido. La retención borra **solo**
  las filas cuyo original se sustituyó; los trabajos sin sustituir (errores,
  cancelados, conversiones sueltas) se conservan siempre.
- **Sin datos no hay estimación**: con una sola conversión medida ya se
  estiman tiempo y peso (marcado «1 muestra», y el detalle al pasar el ratón);
  si no hay ninguna, en Pendientes y en la cola sale «sin datos» en vez de una
  cifra inventada.
- Las medidas de tamaño y velocidad de cada conversión se guardan en la tabla
  `stats`, aparte del historial y **por perfil, máquina y codec de origen**, así
  que borrar trabajos no degrada las estimaciones. La velocidad depende de la
  máquina **y** del codificador: primero se usan las muestras de ese perfil en
  esa máquina y, si no hay, las de la máquina (una GPU y el SVT-AV1 de la CPU
  del mismo PC van a velocidades que no se parecen). El tamaño depende del
  perfil. Con una sola muestra ya se estima.
- **Apariencia**: tema oscuro o claro.

Los ajustes se aplican al instante en los trabajos nuevos; los que ya están en
cola conservan el comando con el que se crearon.

## Qué muestra <a id="que-muestra"></a>

Biblioteca, con el codec, la resolución y el tamaño de cada fichero:

![Biblioteca](docs/screenshots/biblioteca.png)

Y sus carpetas, como mucho en dos filas con un botón encima para verlas todas:

![Carpetas](docs/screenshots/carpetas.png)

- Navegación por carpetas (clic en las tarjetas), breadcrumb para volver. La
  rejilla de carpetas muestra como mucho **dos filas**, con un botón encima para
  desplegarlas todas (y plegarlas); el enlace directo `?v=lib` abre Biblioteca.
- Filtro por codec (chips con nº de archivos y GB) — multi-selección.
- Tabla ordenable: nombre, codec, resolución, bits, HDR/DV, audio, tamaño,
  fecha de modificación y de creación. Clic en una fila = detalle (perfil,
  pix_fmt, fps, bitrate, ruta completa).
- Buscador por nombre (solo en la biblioteca) y exportación a CSV de la vista
  actual.
- **Ficheros de subcarpetas**: casilla de la cabecera que añade a la tabla los
  ficheros que hay dentro de las subcarpetas, no solo los de la carpeta actual;
  las carpetas siguen ahí para entrar. Solo aparece en la pestaña Biblioteca:
  en las demás no sirve de nada y se oculta (igual que el buscador).
- La carpeta `HandBrake` (y `Convertidos`) donde la app deja las conversiones
  no se escanea ni sale en Biblioteca: no es parte de la biblioteca.
- **Ocultar convertidos sin sustituir**: casilla en la fila de chips de
  Biblioteca y en los alcances de Pendientes. Esconde los ficheros que ya tienen
  una conversión terminada cuyo original todavía no se ha sustituido (los
  recuenta y ajusta totales, carpetas y CSV). En Biblioteca viene desmarcada;
  en Pendientes viene marcada (esos ficheros ya no se contaban entre los
  pendientes) y al desmarcarla vuelven a la lista como pendientes.

## Inicio: lo conseguido y la cola <a id="inicio"></a>

La pestaña **Inicio** resume, con cifras medidas de las conversiones terminadas:

- **Espacio liberado**, **conversiones terminadas**, **tiempo de conversión** y
  su coste aproximado en luz (con tu precio y los vatios de cada máquina).
- **Queda en la cola**: tiempo total restante y hora estimada de fin, calculados
  en el servidor sobre la cola entera. Lo mismo sale en la cabecera de Cola
  («Quedan 2 h 13 min · termina las 09:20»).
- **Aviso de lo que se está convirtiendo ahora**, arriba del todo: nombres,
  porcentaje y hora prevista de fin; se refresca cada 5 s mientras hay
  conversiones. Si un trabajo está **en pausa**, lo dice y explica el motivo
  (Jellyfin, Emby, Plex, pausa manual o una prueba en marcha), tanto en el
  aviso como en «Ahora mismo» y en la fila de su máquina.
- **Originales movidos**: si un trabajo en espera apunta a un original que ya no
  está en su ruta, avisa con la ruta nueva encontrada (solo dentro de la
  biblioteca) y permite repuntarlo; si el trabajo estaba en error o cancelado,
  lo reencola.

Así se ve el Inicio, con lo conseguido, lo que está en marcha y lo que queda en
la cola:

![Inicio](docs/screenshots/inicio.png)

## Variables de entorno <a id="variables-de-entorno"></a>

| Variable | Default | Descripción |
|---|---|---|
| `LIBRARY_ROOT` | `/media` | Ruta de la biblioteca dentro del contenedor |
| `DB_PATH` | `/data/library.db` | SQLite de la caché |
| `SCAN_WORKERS` | `6` | ffprobe en paralelo (subir en NFS rápido) |
| `SCAN_ON_START` | `1` | Escanear al arrancar |
| `SCAN_SKIP` | — | Carpetas que no se escanean, separadas por comas (también en Ajustes) |
| `SCAN_INTERVAL_HOURS` | `6` | Rescaneo periódico (0 = off) |
| `OUTPUT_ROOT` | `/output` | Carpeta de las conversiones |
| `LIBRARY_RW` | `/library` | Vista con escritura de la biblioteca (solo al sustituir) |
| `PRESETS_FILE` | `/presets/presets.json` | `presets.json` de la GUI de HandBrake |
| `KEEP_ORIGINALS` | `1` | `1` = al sustituir guarda copia en `_Originales` (se puede deshacer); `0` = borra el original |
| `FILE_UID` / `FILE_GID` | `0` | Dueño de los ficheros generados |
| `JELLYFIN_URL` / `JELLYFIN_API_KEY` | — | API para pausar si Jellyfin transcodifica |
| `EMBY_URL` / `EMBY_API_KEY` | — | API para pausar si Emby transcodifica |
| `PLEX_URL` / `PLEX_TOKEN` | — | API para pausar si Plex transcodifica (`X-Plex-Token`) |
| `MEDIA_REFRESH` | `1` | Tras sustituir o deshacer, pide a Jellyfin/Plex que reescaneen esa carpeta |
| `JELLYFIN_LIBRARY_PATH` / `PLEX_LIBRARY_PATH` | — | Carpeta de la biblioteca tal y como la ve cada servidor, si la monta en otra ruta. Vacío = la misma que aquí |
| `PAUSE_NODES` | — | Máquinas que se pausan al transcodificar Jellyfin/Emby/Plex, separadas por comas (`local` = este servidor). Vacío = todas |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | — | Avisos de conversiones (también en Ajustes, que manda) |
| `PUBLIC_URL` | — | Base para los enlaces de los avisos (también en Ajustes) |

## Conversión a AV1 / H.265 con HandBrake <a id="conversion-av1-h265"></a>

En la tabla, marca ficheros con el checkbox (o todos los de la vista con la
casilla de la cabecera), elige un perfil en la barra inferior y pulsa
**Convertir**. Los trabajos van a la pestaña **Cola**, que muestra progreso, fps,
ETA y log. Arriba tiene filtros por estado, como los de códec de Biblioteca:
convirtiendo, pausados, en cola, terminados, a revisar (terminados con la
verificación en ⚠), con error y cancelados. El filtro se recuerda. Los números cuentan
todos los trabajos; la lista se carga de 200 en 200 al ir bajando.

Cola con el progreso real de cada trabajo, el tiempo restante y la hora
estimada de fin:

![Cola](docs/screenshots/cola.png)

**Al parar o actualizar el contenedor** no hace falta pausar nada: con la
orden de parar de Docker (`docker stop`, Watchtower, DCB…) el servidor y los
agentes cortan lo que estén convirtiendo, borran el fichero a medias y lo
devuelven a la cola, que se vuelve a hacer entero al arrancar. Si se corta de
golpe (un apagón, `docker kill`), al arrancar se reencola igual; si a un mismo
trabajo le pasa tres veces seguidas, se queda en error para revisarlo, por si
es ese fichero el que tumba el contenedor.

**Pausar cola** (arriba a la derecha) para todo: no empieza nada nuevo en
ninguna máquina, ni en este servidor ni en los agentes, tampoco las
[pruebas de conversión](#probar-conversion). Pregunta qué hacer con lo que está
convirtiendo:

- **Dejar terminar**: acaba y no se empieza nada más. Es lo que conviene antes de
  actualizar: cuando el aviso dice que no queda nada convirtiendo, se actualiza
  sin perder nada.
- **Congelar también**: lo que está en marcha se congela y al reanudar sigue
  donde iba. Libera la máquina en el acto, pero si se reinicia el contenedor
  mientras tanto, esos trabajos se pierden.

La pausa se guarda en la base de datos: tras actualizar y reiniciar, nada
arranca hasta pulsar **Reanudar cola**. Encolar sigue funcionando mientras
tanto. Al reanudar se reanuda todo lo que está en pausa, lo que congeló ella y
lo que pausaste a mano; lo pausado por Jellyfin/Plex sigue esperando a que
terminen de transcodificar.

- Perfiles: se leen de `presets.json` de la GUI de HandBrake (todos los built-in
  + los tuyos, "Mis perfiles" primero). Se ejecutan con el mismo `HandBrakeCLI
  1.9.2` y el mismo JSON, así que el resultado es idéntico al de la GUI.
- Salida: `HandBrake/Convertidos/<misma ruta que el original>.mkv` (o `.mp4` si
  el perfil es MP4). Nunca sobrescribe: si existe, añade ` (1)`, ` (2)`…
- Por defecto cada máquina convierte **un trabajo a la vez** (HandBrake ya
  satura los núcleos); se puede subir, también en este servidor (ver
  [Varias conversiones a la vez](#varias-a-la-vez)).
- Lo nuevo va siempre al final de la cola. Lo que ya está en cola o
  convirtiendo no se encola dos veces, y lo ya convertido con ese mismo perfil
  y sin sustituir tampoco: el aviso dice cuántos se han dejado fuera y por qué.
- Al terminar, el fichero se reindexa y aparece en la biblioteca.
- Audio sin etiqueta de idioma (`und`): se pasa `--audio-lang-list any` para que
  el filtro eng/spa del perfil no deje la salida muda.
- Si el contenedor se para o se reinicia a mitad, el trabajo vuelve a la cola
  y se hace entero al arrancar (el fichero parcial se borra). Lo mismo si un
  agente se cae o deja de responder. A la tercera vez seguida queda en error.
- **Reintentar** sirve para lo fallido, lo cancelado y lo terminado «a
  revisar»: borra lo que dejó el intento anterior y lo convierte de nuevo.

## Importar perfiles de HandBrake <a id="importar-perfiles-de-handbrake"></a>

Botón **Perfiles** en la cabecera: lista los perfiles disponibles, permite
descargar el `presets.json` efectivo e importar otro exportado desde la GUI de
HandBrake (acepta el export entero, un perfil suelto o una lista). Se puede
elegir el fichero o **arrastrarlo** al panel —o a cualquier parte de la app, que
abre el panel y lo importa—.

- Los importados se guardan en `data/presets-import.json` y salen en el grupo
  **Mis perfiles**, detrás de los tuyos y marcados «(importado)» en el panel de
  perfiles. En el `presets.json` fusionado cuelgan de una carpeta `Importados`.
  El `presets.json` de HandBrake no se toca (sigue montado en solo lectura, así
  la GUI y la app no se pisan).
- Al convertir, la app fusiona GUI + importados en `data/presets-merged.json` y
  es ese fichero el que recibe HandBrakeCLI con `--preset-import-file`, así que
  el resultado es idéntico al de la GUI.
- Si un perfil importado se llama igual que uno de la GUI se guarda como
  «nombre (importado)»: HandBrake busca por nombre y cogería el primero.
- Importar otra vez un perfil con el mismo nombre lo actualiza; los que no
  traen nombre o codificador se omiten y se avisa.
- **Quitar los importados** borra solo los importados.

### Crear un perfil sin salir de la app <a id="crear-un-perfil"></a>

En **Perfiles → Nuevo perfil…** (o **Duplicar** en cualquier fila) se crea un
perfil sin pasar por la GUI de HandBrake. Siempre se parte de uno que ya
funciona y solo se cambia lo del formulario; el resto (filtros, opciones
avanzadas del codificador, capítulos…) se copia tal cual. Se guarda en
**Importados**.

- **Vídeo**: codificador (SVT-AV1, x265, x264, NVENC, QSV, VCE, VideoToolbox),
  10 bits, calidad (con la escala de cada codificador), velocidad, resolución
  máxima (nunca agranda) y contenedor (MKV/MP4).
- **Audio**: idiomas, primera pista o todas, códec (copiar, AAC, Opus, AC3,
  E-AC3), códec de reserva si no se puede copiar, bitrate y mezcla. Usa un único
  códec para todas las pistas.
- **Subtítulos**: idiomas, ninguna/primera/todas y si se queman (solo forzados o
  la primera).
- No deja guardar un perfil que se quedaría sin audio (sin códec o sin elegir
  ninguna pista).
- **Probar** convierte 5 s de un vídeo sintético (audio 5.1 en español, estéreo
  en inglés y un subtítulo) con HandBrake en este servidor, sin guardar nada, y
  dice qué pistas salen. Un codificador de tarjeta que este servidor no tenga
  falla aquí aunque funcione en otra máquina.

### Un perfil a medida desde la Biblioteca <a id="asistente-perfil"></a>

En **Biblioteca**, con ficheros marcados, el botón **Nuevo perfil…** abre un
asistente que mira lo seleccionado (resoluciones, códecs, audio y tamaño) y
propone un perfil para esos ficheros:

- Si ya tienes uno que sirve lo enseña primero (**Solo elegirlo** o **Usar y
  convertir**), dando prioridad al creado para esa carpeta y evitando los que
  recortarían la resolución de los elegidos.
- Si no, se elige cuánto ahorrar (**Máxima calidad 99 %**, **Equilibrado 98 %**
  recomendado, **Máximo ahorro 96 %**) y el formato (**AV1** u **H.265**), con
  una estimación de tamaño y tiempo si hay medidas.
- **Más opciones** deja fijar máquina, codificador (10 bits si existe),
  resolución máxima, audio (copiar u Opus estéreo), CRF, nombre y **Afinar el
  CRF**: si se marca, antes de convertir se prueban varios CRF con HandBrake
  sobre trozos del fichero y el perfil se queda con el que acierta la calidad
  pedida. El afinado sigue aunque se cierre la ventana; arriba se ve su
  progreso y al terminar se actualiza el perfil y avisa con el RF nuevo.
- **Crear y convertir** encola la conversión de lo seleccionado; **Solo crear**
  guarda el perfil en **Importados** sin encolar nada.

### Cambiar el CRF y la velocidad de un perfil <a id="cambiar-el-crf-y-la-velocidad-de-un-perfil"></a>

Cada fila del panel tiene **Editar**, que abre el editor del perfil con
la **calidad (CRF)**, la **velocidad** y el **nombre**. Al guardar queda
aplicado para las próximas conversiones.

Dentro de ese editor está el botón **Editar perfil completo…**: abre el
formulario de creación con ese perfil ya cargado para cambiar cualquier opción
(codificador, calidad, resolución, audio, subtítulos…). En un perfil
**importado** los cambios se guardan en ese mismo perfil (y se puede renombrar);
en uno de la **GUI**, que es de solo lectura, se guarda una copia en
**Importados** con «(editado)» en el nombre.

- En un perfil **importado** se modifica ese mismo (en su sitio), así que los
  trabajos en cola con ese perfil usan ya el valor nuevo.
- En un perfil de la **GUI** no se puede escribir (`presets.json` es de solo
  lectura): al guardar se crea una copia en **Importados** llamada
  «perfil (editado)», y esa es la que se elige al convertir. El original queda
  intacto.
- La velocidad es el `VideoPreset` de HandBrake, y los valores dependen del
  codificador: **SVT-AV1** 0–13 (0 = más lento y mejor calidad por bit, 13 =
  más rápido), **x264/x265** de `ultrafast` a `placebo`, hardware (NVENC/QSV)
  de `fastest` a `slowest`. En la lista solo se ofrecen los válidos; uno
  incorrecto se rechaza con el motivo.
- La **calidad** cambia de nombre y de escala según el codificador, y el
  formulario lo refleja: **CRF** en SVT-AV1, x264/x265 y VP8/VP9 (0–63 o
  0–51); **CQ** (constant quality) en NVENC y **ICQ** en QSV, ambos 0–51;
  **VideoToolbox** 0–100; y el **VCN AV1 de AMD**, que va de 0 a 255 (su
  perfil de fábrica usa 120). El formulario no admite un valor fuera de rango
  y tampoco lo deja vacío (vacío no se interpreta como 0, que sería pérdida
  cero); el servidor lo vuelve a comprobar y el error dice el rango de ese
  codificador.
- Los perfiles con **encoder de tarjeta** (NVENC, QSV, VCE, VideoToolbox) se
  editan igual; solo hay que tener en cuenta que solo convierten en una máquina
  que tenga esa GPU (el agente en Docker necesita `gpus: all` y
  `nvidia-container-toolkit` en el host).
- Si el perfil va por **bitrate** (no por CRF), el campo de calidad se
  deshabilita y solo se pueden cambiar velocidad y nombre.
- El nombre nuevo no puede coincidir con uno de la GUI (HandBrake busca por
  nombre): si coincide se guarda como «nombre (importado)», y si ya existe otro
  importado se numera.
- **Si el perfil ya tenía medidas** (conversiones hechas antes del cambio), al
  guardar la app pregunta: **Borrar esas muestras** o **Conservarlas**. Solo
  borra las de ese perfil (tiempos, tamaños y resoluciones de `stats`); el
  historial de trabajos y los ficheros no se tocan. Si se conservan, las
  estimaciones de tiempo y peso seguirán saliendo pero mezclarán los ajustes
  antiguos y los nuevos.

## Verificación de cada conversión <a id="verificacion-de-cada-conversion"></a>

Al terminar, el job se comprueba solo y muestra **✓ verificado** o **⚠ revisar**
(clic para ver el detalle):

- Fichero generado y legible por ffprobe
- Codec de salida = el del perfil (av1 / hevc / h264)
- Duración igual a la del original (±3 s o 1 %)
- Audio: si el original tenía pistas, la salida también
- **Decodifica sin errores** (15 s decodificados con `ffmpeg -v error`)
- Ahorro de espacio real (avisa si la salida pesa más)

La misma lista, con su ✓ o ✗ y el detalle de cada una, va en el aviso de
Telegram y en el encabezado el recuento (`· verificado (7/7)` o
`· revisar (5/7)`), así que desde el móvil se ve lo mismo que en la web.

Además, botón **Analizar calidad**: calcula **SSIM** entre el original y la salida
(cinco tramos de 12 s repartidos por la duración, escalados a la misma resolución
y en la profundidad de color del original). 1.0 = idéntico; por debajo de
~0.95 conviene revisar el perfil.

El análisis lo hace **la máquina que hizo la conversión**: si el trabajo salió de
otro equipo, su agente lo analiza en cuanto está libre (y avisa del resultado por
el mismo canal). En este servidor, si hay una conversión en curso el análisis
queda en cola y se hace al terminar, en vez de rechazarse. Los agentes necesitan
`ffmpeg` (ya va en `Dockerfile.worker`).

### Probar antes de convertir (tres fragmentos de 20 s) <a id="probar-conversion"></a>

En Biblioteca, el botón **Probar conversión** (al lado de Convertir) coge **tres
fragmentos de 20 s** repartidos por el vídeo (inicio, centro y final) y los une
sin pérdida en un montaje de 60 s con un único `ffmpeg` (para que las marcas de
tiempo sean continuas). Lo convierte con el perfil y la máquina elegidos y le
pasa las mismas comprobaciones que a una conversión real, incluido el SSIM. El
resultado se guarda en `Convertidos/pruebas/` con un nombre propio
(`… - prueba · #id.mkv`) y aparece en la pestaña **Prueba**, al lado de Cola,
con un reproductor para verlo y escucharlo.

La pestaña **Prueba**, con filtros por resultado, buscador y selección múltiple
para repetir, mover o convertir varias a la vez:

![Prueba](docs/screenshots/pruebas.png)

- Se hace al momento: pasa delante de lo que haya en cola, pausa la conversión en
  marcha en su máquina y la reanuda al terminar. Si esa conversión ya estaba en
  pausa, la prueba se hace igual y ella sigue en pausa; con la cola entera en
  pausa, espera a que la reanudes. No sale en la
  Cola, no cuenta en las estimaciones y no manda avisos de Telegram.
- En **Ajustes → Conversión** (o con el botón **Ajustes de pruebas** de la
  pestaña) hay dos casillas, marcadas de serie, para decidir qué pasa si la
  máquina está convirtiendo:
  - **Poder ejecutar pruebas mientras codificas**: lanza la prueba aunque la
    máquina esté ocupada, con un hueco extra y de una en una por máquina. Sin
    marcar, la prueba espera a que termine la conversión en marcha.
  - **Pausar la conversión actual mientras se ejecuta una prueba**: congela el
    encode en marcha mientras dura la prueba y lo reanuda solo al terminar; tampoco
    empieza otro. Si
    se deja sin marcar, encode y prueba siguen en paralelo y se reparten la CPU.
  La pausa no pisa una pausa manual ni la de Jellyfin/Plex. En máquinas
  remotas, el hueco extra necesita el agente en la versión 7 o superior; un
  agente viejo sigue esperando a quedar libre.
- **Convertir completamente** encola la conversión del fichero entero con el
  mismo perfil y máquina, y borra la prueba.
- **En bloque**: marca varias (o «Seleccionar todo»), y con la barra inferior
  cancélalas, bórralas, conviértelas enteras, repítelas, cámbialas de máquina o
  muévelas de puesto. Los filtros por resultado (verificadas, a revisar, con
  error…) cuentan todas las pruebas, no solo las cargadas.
- **Borrar prueba** elimina el vídeo de prueba y el trozo temporal.
- **Filtros y buscador**: convirtiendo, en cola, verificadas, a revisar, con
  error y canceladas, cada uno con cuántas hay, y búsqueda por nombre (también
  en la Cola). La lista va cargando más al bajar.
- **Repetir** vuelve a lanzar una prueba con error, cancelada o a revisar con el
  mismo perfil y la misma máquina. Los fragmentos se cortan en segundo plano y la
  prueba anterior se borra cuando la nueva está en cola; si no se puede, se queda
  y dice por qué.
- **Varias a la vez**: marca las casillas (o *Seleccionar todo*, que alcanza a
  todas las del filtro y la búsqueda aunque no estén cargadas en la lista) y la
  barra ofrece cancelar, borrar, repetir, convertir completamente, mover al
  principio o al final de las pruebas en cola y cambiar de máquina. Por ejemplo,
  filtrar por *Canceladas* y borrarlas, o por *Verificadas* y convertirlas
  enteras. Cada botón dice a cuántas afecta.
- El trozo se guarda en `Convertidos/pruebas/.fuente-…` mientras dura la prueba
  y se borra al terminar (o al medir el SSIM, si la prueba corrió en un agente).
- La verificación enseña las pistas de audio y subtítulos que conserva el
  original (idioma con nombre, y si son «original» o «convertida»), el ahorro
  frente a la parte proporcional del original y una estimación de tamaño y
  tiempo del vídeo completo. La tarjeta aparece al instante mientras se cortan
  los fragmentos.

### Afinar el RF de un perfil (SSIM objetivo) <a id="afinar-perfil"></a>

En **Perfiles**, cada perfil tiene un botón **Afinar perfil**. Se elige un vídeo
de la biblioteca, la máquina, un **SSIM objetivo** (por defecto 98 %) y un
**margen** (por defecto ±0,5 %). La app corta tres fragmentos de 10 s en huecos
distintos de los que usa la prueba (para no medir dos veces las mismas
escenas), los convierte con el perfil (un trabajo de prueba por fragmento) y
calcula la media del SSIM.

- Si la media está fuera del objetivo, sube o baja el RF/ICQ y repite. El salto
  es de **2** cuando el SSIM está cerca del objetivo y de **5** cuando está
  lejos; si ya hay medidas a ambos lados del objetivo, prueba entre ellas para
  no pasarse. Como máximo 12 iteraciones.
- Cuando la media queda dentro del objetivo ± margen, **no guarda todavía**:
  lanza una prueba independiente de 3×20 s en otros puntos del vídeo. Solo
  guarda ese RF en el perfil si esa prueba también queda dentro; si no, sigue
  afinando. Si el perfil es de sistema, HandBrake lo guarda como copia en
  *Importados* con «(editado)», igual que Editar.
- Si no converge, o la prueba independiente no confirma y ya no hay más RF que
  probar, **no cambia el perfil** y muestra el SSIM obtenido.
- Usa exactamente la cola y las pausas de **Probar conversión**: es un trabajo
  de prueba más por máquina; si hay una prueba o un afinado en marcha, lo
  demás espera. Los fragmentos temporales se borran al terminar.
- El progreso aparece en el propio panel de Perfiles (iteración, RF que se está
  probando, SSIM de cada fragmento, historial y botón para cancelar).

## Sustituir el original (con tu aprobación) <a id="sustituir-el-original"></a>

### Autosustituir tras convertir <a id="autosustituir"></a>

En **Ajustes → Calidad** se puede activar **«Sustituir el original automáticamente
tras convertir»** y fijar el **SSIM mínimo para sustituir** (50–100 %; por defecto
98 %). Una conversión se sustituye sola solo si se cumplen las dos cosas:

- Han pasado **todas** las comprobaciones (las 10: codec, duración, audio,
  decodificación, marcas de tiempo, ahorro…). Si falla alguna, no se sustituye.
- El **SSIM** medido entre el original y la conversión es **igual o mayor** que
  el mínimo. Si es menor, no se sustituye y se queda en la Cola para revisarla.

La autosustitución **necesita «Analizar SSIM tras cada conversión» activado**:
sin él la casilla no se puede marcar (y en el servidor, apagar el SSIM apaga
también la autosustitución). Solo afecta a las conversiones terminadas desde
que se activó (analizar a mano una conversión antigua no la sustituye). Si hay otra sustitución en curso, espera y reintenta;
y todo lo demás de sustituir (copia en `_Originales` según `keep_originals`,
avisos, reescaneo de Jellyfin/Plex) funciona igual que con el botón manual.


Solo aparece en trabajos **terminados y verificados**. Al pulsarlo:

1. Con «Guardar copia del original» (`KEEP_ORIGINALS=1`, por defecto), el
   original se mueve a `_Originales/<misma ruta>` (respaldo). Con `0` el
   original se **borra** al sustituir. En `_Originales` nunca se pisa nada: si
   ya hay un fichero con ese nombre, la copia se guarda como ` (1)`, ` (2)`…
2. La conversión ocupa el lugar del original (mismo nombre y extensión).
3. Si ese trabajo guardó respaldo, el botón cambia a **Deshacer sustitución**,
   que lo revierte todo (aunque después hayas desmarcado «Guardar copia»).
4. La copia se guarda **para siempre** por defecto. Si quieres que caduque,
   pon días en Ajustes → Conversión → «Borrar esas copias a los (días)» (se
   cuentan desde que se sustituyó cada vídeo; `0` = guardarla siempre) y desde
   que se borra ya no se puede deshacer. **Borrar copias ahora**, al lado, las
   borra todas sin esperar. No se toca la copia si la conversión ya no está en la
   biblioteca, ni lo que haya en `_Originales` que no sea de un trabajo de la Cola.

Si un mismo fichero tiene dos conversiones terminadas, en un lote solo se
sustituye con una: la otra se rechaza diciendo por qué.

Nada se sustituye automáticamente: es siempre un clic tuyo con confirmación.
También se puede hacer desde el móvil con el comando `/sustituir` del bot (ver
«Bot de Telegram»), con el mismo paso de confirmación.

**Jellyfin y Plex se enteran solos.** Si están configurados (Ajustes →
Jellyfin / Emby / Plex), al terminar la sustitución (o al deshacerla) se les pide que
reescaneen solo la carpeta de ese fichero: Jellyfin con `/Library/Media/Updated`
y Plex con un escaneo parcial de su sección. Así el fichero nuevo aparece al
momento en vez de esperar al escaneo programado. Si el contenedor de Jellyfin o
Plex monta la biblioteca en otra ruta (p. ej. `/data/media` en vez de
`/media`), indícala en *Biblioteca vista por Jellyfin/Plex*. Se puede
desactivar con la casilla o con `MEDIA_REFRESH=0`.

**El «visto» de Jellyfin se conserva.** Si al sustituir cambia la extensión del
fichero (p. ej. `.avi` o `.mp4` → `.mkv`), Jellyfin ve un ítem nuevo (otro id) y
pierde lo que cada usuario tenía visto o a medias. Antes de mover nada, Codec
Forge apunta el estado de todos los usuarios en el ítem antiguo (`Played`,
`PlayCount`, posición de reproducción y favorito) y, cuando Jellyfin indexa la
ruta nueva, se lo devuelve a cada uno por la API (`POST
/UserItems/{id}/UserData`). Con la misma ruta Jellyfin conserva el ítem y no hay
nada que hacer; se comprueba igualmente y solo se reescribe lo que se haya
quedado vacío. Va en segundo plano: no frena la sustitución. No pasa nada si un
usuario no tenía datos o si Jellyfin ya los había reenganchado por TMDb/IMDb.

### Sustituir varios a la vez <a id="sustituir-varios-a-la-vez"></a>

En la cola, cada tarjeta tiene una casilla. Al marcar una o varias aparece la
barra de selección con las mismas acciones que cada tarjeta, para todos los
marcados a la vez: sustituir, quitar de la cola, borrar la conversión,
reintentar (también los «a revisar»: se borra la conversión mala y se vuelve a
convertir), pausar, reanudar, cancelar, analizar calidad, deshacer la
sustitución, llevar al principio o al final de la cola y cambiar de máquina.
Cada botón dice a cuántos afecta y solo aparecen los que admite alguno de los
marcados. Con un filtro puesto (por ejemplo «Pausados» o «Con error»),
**Seleccionar todo** marca todos los de ese filtro, también los que aún no se
han cargado en la lista.
Arriba de la lista hay un **Seleccionar todo** alineado con esas casillas, que
marca o desmarca todas de una vez (solo las que deja ver el filtro: con «Con
error» puesto, se quitan de golpe todas las fallidas sin tocar el resto).

- **Sustituir en lote** hace primero una comprobación no destructiva: muestra
  la lista exacta de ficheros que se sustituirían (y los que se omiten y por
  qué) antes de pedir confirmación. Luego los sustituye de uno en uno.
- Mientras dura, aparece una **barra de progreso** fija arriba de la cola (y en
  la tarjeta) con el trabajo actual, el porcentaje con un decimal, los bytes
  copiados, la velocidad (MB/s) y el tiempo restante. La copia se hace en
  bloques de 8 MiB, así que la barra avanza de verdad (antes la app parecía
  colgada porque `shutil.copy` no informaba).
- Si la conversión y la biblioteca están en el mismo sistema de ficheros, la
  sustitución es un `rename` instantáneo. Aquí están en dos *bind mounts*
  distintos del mismo NFS, así que Linux devuelve `EXDEV` y se copia a unos
  50 MB/s (una película de 3,7 GB tarda ~75 s, con su barra).
- Mientras un trabajo está **en cola** se puede **subir o bajar** un puesto en
  la lista (el orden es uno solo para todas las máquinas; cada una coge los
  suyos siguiéndolo) y **cambiar de máquina** con el desplegable de su tarjeta.
  En cuanto empieza, ambas cosas desaparecen.
- **Quitar de la cola** (en la tarjeta o en lote) solo saca el trabajo de la
  lista: no borra ningún fichero. **Borrar convertido** borra además su
  conversión de la carpeta de salida, enseñando antes la lista exacta de lo que
  desaparece y su tamaño. Ninguno de los dos toca la biblioteca ni quita
  trabajos en cola o convirtiendo.
- Un lote de sustituciones (o de deshacer) se puede **parar** desde su barra:
  termina el fichero que tiene entre manos y deja los demás como estaban.
  Mientras dura no se puede quitar de la cola lo que espera turno en él.

## Vista «Pendientes» <a id="vista-pendientes"></a>

Pendientes **solo informa**: dice qué falta por convertir, cuánto pesa y qué se
ahorraría. Para convertir se usa la biblioteca (seleccionar ficheros o
carpetas y pulsar Convertir). No hay botones de encolar aquí.

Lo que ya está en cola o convirtiendo, y lo ya convertido que espera a que lo
sustituyas, **no cuenta como pendiente**: se dice aparte cuántos son. Las horas
tienen en cuenta las conversiones a la vez de la máquina elegida.

Vista «Pendientes»: qué falta por convertir, cuánto tarda y cuánto se ahorra,
antes de encolar nada:

![Pendientes](docs/screenshots/pendientes.png)

Arriba hay tres selectores:

- **Formato**: destino de la conversión, **AV1** o **H.265**. Al cambiarlo se
  recalculan los números y la lista de perfiles se filtra sola a los de ese
  codec (un perfil AV1 no sirve para H.265).
- **Perfil**: con cuál se estima el tamaño de salida (el ratio depende de los
  ajustes del perfil).
- **Máquina**: dónde se supone que correrá; la velocidad estimada es la de esa
  máquina, que no tiene por qué parecerse a la de otra.

Debajo de la descripción aparece una **comparativa** con las dos estimaciones
para el mismo conjunto de ficheros (archivos, horas y ahorro con AV1 y con
H.265), para decidir sin ir cambiando el selector.

### Navegación <a id="navegacion"></a>

La tabla lista las carpetas del nivel actual. Se entra pinchando en el nombre y
se sube con las migas de pan de arriba (`‹ subir · Todo › Series › …`). En una
carpeta sin subcarpetas se muestra una fila «(esta carpeta)» con sus totales.
La ruta es la misma que la de la biblioteca, así que al volver estarás ahí.

### Alcances <a id="alcances"></a>

- **H.264 y otros → destino**: lo que no está en AV1/H.265 (el objetivo principal).
- **H.265 → AV1**: recompresión de lo que ya es el otro codec moderno; ahorra
  bastante menos que desde H.264. Solo aparece cuando el destino es AV1:
  recompresión AV1 → H.265 **no se ofrece** porque engorda el fichero.
- **Todo (sin destino)**: todo lo que no está ya en el codec de destino.

Cada fila muestra archivos, GB, horas estimadas y GB de ahorro.

### Estimaciones <a id="estimaciones"></a>

Salen de tus conversiones reales: la **velocidad** se mide por máquina y perfil
(si ese perfil aún no tiene muestras en esa máquina, se usan las de la máquina;
una GPU y la CPU no se mezclan) y el **ratio de tamaño** por perfil. La
velocidad se mide en **píxeles por segundo**,
no en duración: un 4K tiene 4 veces más píxeles que un 1080p, así que tarda
unas 4 veces más con el mismo perfil (y un 720p, la mitad). Por eso las
estimaciones de la cola ya tienen en cuenta la resolución de cada fichero. Con una sola conversión medida ya se estima (la
línea lo marca como «1 muestra»); si todavía no hay ninguna, en vez de una
cifra inventada pone **«sin datos»**, y al pasar el ratón por el texto (en la
línea y en las celdas de Tiempo y Ahorro) se explica el motivo.

El ahorro se suma fichero a fichero, y cada codec de origen tiene su proporción
(h264, h265 y av1 están medidos; uno antiguo como **MPEG-4/XviD** no lo está).
Por eso una carpeta puede enseñar una cifra y debajo **cuántos ficheros entran
en ella** (`119/130`): los que no tienen ratio no se estiman a ojo, y la línea
de resumen añade «faltan N sin ratio medido». El asterisco de la comparativa
AV1/H.265 avisa de lo mismo. «Sin datos» queda solo para cuando no hay ninguna
medida.

Si en Ajustes hay precio de la luz y vatios para esa máquina, la estimación
lleva también el **coste eléctrico** (`≈0,03 €`): en la columna de Pendientes,
en la línea de resumen y en cada tarjeta de la cola. Es el gasto del rato de
conversión, no el de tener el equipo encendido.

Cada trabajo en cola que aún no ha empezado muestra su tiempo y peso estimados
en la tarjeta de la cola, con el mismo criterio.

La tabla **Rendimiento medido** (misma sección) muestra solo la combinación
elegida arriba —máquina **y** perfil—: **origen** (H.264/H.265), resolución de
entrada y de salida, fps reales, porcentaje que ocupa la salida, número de
muestras y cuándo fue la última. Se ven **cuatro filas** con la cabecera fija y
el resto se desliza dentro de la tabla, así caben todas las medidas guardadas
sin alargar la página. Al
pulsar **Probar ahora** aparece una barra por resolución (720p, 1080p, 4K) con su
estado —en cola, esperando a que la máquina acabe otro trabajo, convirtiendo con
su porcentaje, o hecha con los fps y el tamaño— para que se vea que está
trabajando aunque tarde.

**Ajustes → Estimaciones**: rendimiento medido de cada máquina, con la prueba
usada y la resolución real de entrada y salida:

![Estimaciones](docs/screenshots/estimaciones.png)

### Prueba de velocidad a 720p, 1080p y 4K <a id="prueba-de-velocidad"></a>

Para no esperar a que termine una conversión larga, en **Ajustes → Estimaciones**
hay un botón que mide una máquina al momento: convierte el mismo clip **en las
tres resoluciones** y deja una muestra de cada una.

- **Vídeos**: dos listas, una por codec, cada una con una URL por línea (720p,
  1080p, 4K). H.264 trae por defecto Sintel (Blender, CC BY 3.0) en 720p y 1080p
  y Big Buck Bunny 4K (CC BY); H.265 trae Big Buck Bunny en 720p y 1080p
  (test-videos.co.uk) y un 4K HEVC HDR10 del espejo de Jellyfin (CC BY-SA).
  Los dos codecs se comportan igual: se descargan y se cortan a 30 s. Solo se
  aceptan `http(s)` directos; vacío = los de fábrica.
- De cada vídeo se descarga **solo un trozo de 30 s** usando `ffmpeg -c copy`
  (sin recodificar, así que no gasta CPU): son ~5, 10 y 35 MB en total y tarda
  unos 25 s la primera vez. Se guardan en `.benchmark/` dentro de la carpeta de
  salida y no se vuelven a descargar.
- **Codec de origen: dos casillas, H.264 y H.265.** Cada una lanza **tres
  pruebas** (720p, 1080p y 4K) con la lista de vídeos de su codec, y cada
  muestra queda etiquetada con su origen: así el ratio H.265→destino sale
  medido y no de una constante (un H.265 ya comprimido ahorra mucho menos que un
  H.264). Cada pasada **reemplaza** las muestras de esa máquina y ese perfil (no
  se acumulan filas repetidas) y deja intactas las de las demás.
- El clip de 4K es 4K a 60 fps, así que las estimaciones para 4K a 24 fps salen
  un poco conservadoras (más tiempo del real).
- La salida de cada prueba se borra al terminar; solo queda la muestra medida.
- Las estimaciones usan las medidas de la resolución más parecida al fichero
  (720p, 1080p o 4K), no una media única.
- **Mide cada perfil por separado**, sobre todo si uno usa la gráfica y otro el
  procesador: la misma máquina puede ir a 358 fps con NVENC y a 22 fps con
  SVT-AV1, y las dos cifras son correctas. La tabla de rendimiento enseña solo
  la combinación de máquina y perfil elegida.
- Ocupa la máquina: si está convirtiendo, las pruebas esperan su turno.

## Pausa automática si Jellyfin transcodifica <a id="pausa-automatica-jellyfin"></a>

Vale también para **Plex**: con `PLEX_URL` + `PLEX_TOKEN` (o en Ajustes →
Jellyfin / Emby / Plex) se consulta `/status/sessions` y se pausa igual que con
Jellyfin, solo si una sesión transcodifica de verdad (`videoDecision=transcode`;
con `JELLYFIN_PAUSE_ON_AUDIO=1`, también `audioDecision=transcode`). Direct play
y direct stream no pausan.

Y para **Emby**: con `EMBY_URL` + `EMBY_API_KEY` (o en Ajustes; la clave se crea
en el panel de Emby → Avanzado → Claves de API) se consulta `/emby/Sessions` con
el mismo criterio que la API de Jellyfin. Emby necesita la API: el método
`/proc` de abajo solo reconoce el `ffmpeg` de Jellyfin. De momento solo sirve
para la pausa: al sustituir un original no se le pide que reescanee ni se
conserva su «visto».

Se pueden vigilar los tres servidores a la vez.

Para Jellyfin hay dos modos, en este orden:

1. **API de Jellyfin** (recomendado, requiere `JELLYFIN_URL` + `JELLYFIN_API_KEY` en
   `.env`): consulta `/Sessions` y pausa solo si hay una sesión con
   `TranscodingInfo` de **vídeo** (`IsVideoDirect=false`) — es decir, reproducción
   que realmente gasta CPU. Direct play, remux y transcodes de solo audio no
   pausan la cola (`JELLYFIN_PAUSE_ON_AUDIO=1` para incluirlos). El aviso dice
   quién está viendo qué.
   Ojo: este Jellyfin no acepta `X-Emby-Token` ni `?api_key=`; hay que enviar
   `Authorization: MediaBrowser Token="<clave>"`.
2. **`/proc`** (sin API): busca un `ffmpeg` de Jellyfin con más de 8 s de vida.
   Funciona sin configurar nada, pero es un proxy: también cuenta ffmpeg de
   escaneos de biblioteca o miniaturas.

En ambos casos HandBrake corre con `nice 19` + `ionice idle`, así que Jellyfin
tiene prioridad.

**Vale para todas las máquinas.** El servidor es el único que consulta Jellyfin;
basta con que llegue a su URL (o, sin API, con que él mismo esté en el equipo de
Jellyfin, porque el método `/proc` solo ve sus propios procesos). A las máquinas
que convierten no hay que configurarles nada: cuando Jellyfin transcodifica, el
servidor marca el trabajo como pausado y el agente congela su HandBrake
(`SIGSTOP`) en el siguiente reporte de progreso; al terminar, lo descongela. En
el modo «devolver a la cola», el agente cancela y el trabajo vuelve a la cola
sin perder la plaza. Mientras Jellyfin está transcodificando no se entrega
trabajo nuevo a ninguna máquina: espera a que termine.

**Pausar solo una máquina.** Si Jellyfin, Emby o Plex corren en otro equipo que el
servidor (por ejemplo, en el mismo PC que uno de los agentes), en Ajustes →
Jellyfin / Emby / Plex → *Máquinas que se pausan* marca solo esa máquina (o usa
`PAUSE_NODES=nombre-del-agente`). Entonces solo se pausa ella y el resto sigue
convirtiendo; las demás tampoco dejan de recibir trabajo. Sin ninguna marcada se
pausan todas, como antes.

**Control manual:** cada trabajo en curso tiene botón **Pausar / Reanudar**. La
pausa manual usa el mismo mecanismo (`SIGSTOP`), así que tampoco pierde progreso.
Si Jellyfin está transcodificando no deja reanudar (el aviso lo explica); en
cuanto termine, se reanuda solo. Cancelar funciona también en pausa.

## Bot de Telegram (avisos y comandos) <a id="bot-de-telegram"></a>

El bot hace dos cosas: **manda avisos** de lo que pasa y **contesta a dos
comandos** en el chat: `/status` (estado de la cola) y `/sustituir` (poner las
conversiones en el sitio del original, con selección y confirmación). Están
registrados en Telegram, así que se autocompletan al escribir «/».

Cada conversión terminada muestra en su tarjeta **dos tiempos**: el de reloj
(de principio a fin) y el **efectivo** (descontando las pausas por Jellyfin o
manuales), con el múltiplo respecto a la duración del vídeo:

`⏱ reloj 13 h 05 min · efectivo 11 h 40 min · 6,60× la duración · 1 h 25 min en pausa`

Los trabajos en curso muestran cuánto llevan. El aviso de Telegram lleva las
mismas cifras. Las conversiones anteriores a esta versión no tienen pausas
registradas, así que ahí ambos tiempos coinciden.

Cada conversión terminada (o fallida) manda un mensaje con el ahorro, la lista
de comprobaciones (✓/✗ y el detalle de cada una, igual que en la web) y un
enlace a la cola. Sale por el bot que configures, al chat que indiques. El
token del bot y el chat se ponen en **Ajustes → Avisos e histórico** (el token
no vuelve nunca al navegador) y el bot empieza a escuchar al guardar, sin
reiniciar; también valen `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` en el `.env`
como valor inicial. Ahí mismo está **Probar aviso**: manda un
mensaje de prueba para validar token y destino, y el texto de al lado dice si el
bot está configurado o falta algo.

Si tienes activado **analizar la calidad (SSIM) automáticamente**, cuando
termina el análisis el mismo mensaje de «conversión terminada» se **edita** para
añadir al final la línea de calidad: `🎚️ Calidad visual (SSIM) 98,71 %`, o
`⚠️ Calidad visual (SSIM) 90,00 %, por debajo del umbral 95 %` si no llega al mínimo de
Ajustes. No llega un segundo mensaje: se reescribe el que ya tenías, así que no
se duplica el aviso.

### Comando `/status` <a id="comando-status"></a>

Escribe **`/status`** (o `/estado`, o `/cola`) en el chat y contesta con el
estado de la cola:

- qué se está convirtiendo, con su **porcentaje**, los fps, la máquina y el
  tiempo que le queda;
- cuántos trabajos **en espera** hay, con el nombre y el tiempo estimado de cada
  uno (hasta 15; si hay más, «… y N más»);
- el **total que queda**, sumando lo que se sabe. Si algún trabajo no tiene
  medidas todavía lo dice en vez de inventar la cifra;
- si la cola está **en pausa** (a mano o porque Jellyfin está transcodificando).

### Comando `/sustituir` <a id="comando-sustituir"></a>

Para dejar las conversiones en el sitio del original desde el móvil, sin abrir la
web. Escribe **`/sustituir`** y sale la lista de trabajos **terminados,
verificados y sin sustituir**, de **5 en 5**:

- cada fichero es un botón `⬜ 1. nombre` (el nombre sale **una sola vez**, ahí,
  no repetido en el texto); al pulsarlo se marca (`✅`) o se desmarca, y el
  mensaje se repinta con el recuento;
- `◀` y `▶` cambian de página;
- con algo marcado aparece **✅ Sustituir N**, que **no sustituye todavía**:
  primero enseña la lista exacta de ficheros que se tocarán (y los que se
  omitirán y por qué) y avisa si hay copia en `_Originales` o si el original se
  va a borrar. Solo el botón **✅ Sí, sustituir N** lo hace, y entonces se
  encolan en serie y te llega el aviso de cada una.
- **✖ Cerrar** quita los botones.

La selección vive en la memoria del bot (se pierde al reiniciar el contenedor) y
es independiente de la que tengas en la web.

Solo contesta al chat de `TELEGRAM_CHAT_ID`: un mensaje o un botón de otro chat se
ignora.
El bot no abre puertos, pregunta él a Telegram (`getUpdates`), y al arrancar se
salta los mensajes viejos que hubiera sin leer. `/start` y `/ayuda` explican lo
poco que hay (y `setMyCommands` deja la lista en Telegram para el autocompletado
y el botón de menú; si acabas de actualizar, cierra y abre el chat para que el
cliente la refresque).

## Convertir en otra máquina (agente) <a id="convertir-en-otra-maquina"></a>

El servidor puede repartir trabajos a otras máquinas que tengan la biblioteca
montada. El agente no abre puertos: pide trabajo cada `WORKER_POLL` segundos.

    cp .env.example .env       # ajusta WORKER_SERVER/WORKER_NAME abajo
    docker compose -f docker-compose.worker.yml up -d --build

Si en esa máquina no quieres el código, igual que el servidor: solo el fichero y
la imagen publicada.

    curl -O https://raw.githubusercontent.com/SamuelJimenezCampillo/codec-forge/main/docker-compose.worker.image.yml
    mv docker-compose.worker.image.yml docker-compose.yml
    WORKER_SERVER=http://192.168.1.10:8099 WORKER_NAME=mi-pc \
    LIBRARY_PATH=/ruta/a/la/biblioteca OUTPUT_PATH=/ruta/a/convertidos \
    docker compose up -d

La imagen del agente tiene su **versión propia** (`WORKER_TAG=1.5.6`, o
`latest` por defecto), independiente de la de la app: las versiones del agente
se publican con tags `worker-vX.Y.Z` y solo se construyen cuando cambia
`worker.py`. El agente no necesita actualizarse en cada versión de la app.

Variables del agente (`docker-compose.worker.yml`):

| Variable | Descripción |
|---|---|
| `WORKER_SERVER` | URL del servidor, p. ej. `http://192.168.1.10:8099` |
| `WORKER_NAME` | Nombre visible en la web (por defecto, el hostname) |
| `WORKER_POLL` | Segundos entre sondeos |
| `LOGS_DIR` | Carpeta de logs dentro del contenedor (`/data/logs`) |
| `WORKER_TAG` | Versión de la imagen del agente (solo `docker-compose.worker.image.yml`; por defecto `latest`) |

La biblioteca y la carpeta de salida deben estar montadas **en las mismas rutas
que en el servidor** (`/media` y `/output`), porque los comandos de HandBrake
que llegan usan esas rutas. El agente se descarga el `presets.json` efectivo
(GUI + importados) y reescribe esa ruta en el comando.

`WORKER_HOST` sirve para que en la web salga el nombre de la máquina (dentro
del contenedor el hostname es el id). `TZ` ajusta la hora de los logs.

En Windows, Docker dentro de WSL2. Recomendado: dar permiso **NFS** al PC en
el NAS y montar así (no depende de credenciales ni de la sesión de Windows):

    mount -t nfs NAS:/volume1/Biblioteca /mnt/biblioteca

Tres detalles que cuestan tiempo si no se saben:

- El montaje va en una unidad de systemd con `Before=docker.service`
  (`Type=oneshot`, `RemainAfterExit=yes`) para que el contenedor arranque ya con
  la biblioteca montada.
- **WSL2 se apaga solo al quedarse sin sesiones**, y con él el worker: hace falta
  una tarea programada al iniciar sesión que mantenga una sesión viva
  (`wsl.exe -d Ubuntu -u root -e tail -f /dev/null`).
- El agente no pide trabajo si `/media` está vacío (evita marcar en error
  trabajos por una biblioteca sin montar).

Para perfiles por GPU (NVENC/QSV) hace falta pasar el dispositivo al contenedor
(`gpus: all` con NVIDIA, o `/dev/dri` con Intel).

### Varias conversiones a la vez <a id="varias-a-la-vez"></a>

Cada máquina puede convertir varios trabajos en paralelo: **Ajustes →
Conversión → Conversiones a la vez**, un número para este servidor y otro por
agente (de 1 a 16; por defecto 1). Cada conversión va con su HandBrake, su
progreso, su pausa y su cancelación, igual que si fuera sola. Con una GPU (QSV,
NVENC) o un procesador con muchos núcleos suele compensar 2 o más: cada una va
algo más lenta, pero salen más por hora. Si la máquina va justa, mejor 1.

- **Este servidor** lleva el estado de cada conversión por separado: pausar o
  cancelar una no toca a las demás, la pausa por Jellyfin/Plex las congela
  todas, al reiniciar la app se reenganchan todas y al parar el contenedor
  vuelven todas a la cola.
- En los agentes hace falta la versión 4 o posterior (hasta 8 a la vez; 16
  desde la 6): los antiguos siguen funcionando, de uno en uno.
- Las velocidades medidas son por trabajo: con 2 a la vez cada uno sale más
  lento, y así lo verás en las estimaciones. El coste eléctrico de cada trabajo
  reparte el consumo de la máquina entre sus huecos.
- El análisis de calidad (SSIM) se hace con la máquina libre si convierte de
  uno en uno; con varios huecos va aparte (si no, con cola continua no llegaría
  nunca).

### Si el servidor o un agente se reinician <a id="reinicios"></a>

- **El servidor se para o se actualiza** mientras los agentes convierten: los
  agentes siguen. Al volver, el servidor espera a que den señales antes de dar
  a nadie por perdido, y un agente que termina un trabajo durante la parada
  insiste en entregar el resultado (hasta media hora) en vez de perderlo.
- **Un agente se para** (`docker stop`, una actualización): corta lo que
  convierte, borra lo que iba a medias y lo devuelve a la cola. Si se cae de
  golpe o deja de responder más de 3 minutos, el servidor reencola sus
  trabajos (antes quedaban en error).
- **Con «pedir usuario y contraseña» activado** los agentes siguen funcionando:
  bajan los perfiles por su propia ruta (`/api/worker/presets`), protegida por
  `WORKER_TOKEN` si lo hay. Hace falta el agente versión 6; uno anterior no
  puede bajar los perfiles con el acceso activado.
- **Cancelar y pausar** llegan al agente en unos 10 segundos aunque HandBrake
  no esté escribiendo progreso (el análisis inicial, el multiplexado final).

### Qué codificadores tiene cada máquina <a id="codificadores-por-maquina"></a>

Cada máquina dice qué codificadores de vídeo ofrece su HandBrake (los de
`HandBrakeCLI --help`: sin la tarjeta o su driver, QSV, NVENC o VCE ni
aparecen). Con eso:

- **No se puede encolar** un perfil en una máquina que no tiene su codificador
  (un perfil QSV en un equipo sin Intel QuickSync): el aviso dice qué máquinas
  sí lo tienen. Lo mismo al cambiar la máquina de un trabajo en cola.
- **Al repartir**, una máquina no coge un trabajo que no puede hacer: se queda en
  cola con el motivo en vez de fallar en el acto con un «error 3» de HandBrake.
- Si aun así falla (un driver roto), el error dice qué codificador falta.
- En el **creador de perfiles** cada codificador indica en qué máquinas está, y
  **Probar** avisa si este servidor no lo tiene en vez de intentarlo.

Los agentes anteriores a esta versión no informan de sus codificadores: se les
deja intentarlo, como antes. La lista se refresca cada hora (cambiar de tarjeta o
de driver no exige reiniciar).

## Copia de seguridad y actualización <a id="copia-de-seguridad"></a>

Todo el estado vive en `data/` (la base `library.db` con la biblioteca escaneada,
ajustes, cola y medidas) y en `presets/` (los perfiles que importaste). Copia esas
dos carpetas y ya está; las salidas están en `convertidos/`.

Para actualizar: copia `data/`, baja la versión nueva y `docker compose up -d
--build`. Las migraciones de la base se aplican solas al arrancar. Si tienes
conversiones en marcha, `up -d` las corta: espera a que la cola esté vacía o
reinicia solo la app (ver «Convertir en otra máquina»).

## Seguridad <a id="seguridad"></a>

Por defecto la app **no pide acceso**: está pensada para una red de confianza.
En **Ajustes → Acceso** puedes activar usuario y contraseña (guarda la clave con
PBKDF2 y una cookie firmada; los agentes quedan fuera para que sigan trabajando).
El login admite 5 fallos por IP y luego espera 5 minutos.

La API de los agentes (`/api/worker/*`) se puede cerrar con un token: define
`WORKER_TOKEN` en el `.env` (o déjalo en `data/worker_token`, que se puede cambiar
sin recrear el contenedor) y pon el mismo valor en cada agente
(`docker-compose.worker.yml`). Sin la cabecera `X-Worker-Token` responde 401, así
que nadie en la red puede dar por terminado un trabajo ni falsear un resultado.
Si no defines nada, funciona como siempre. El agente, además, rechaza cualquier
comando que no sea `HandBrakeCLI` sobre rutas de `/media`, `/output`, `/data` o
`/tmp`.

Aun así, para exponerla fuera de tu LAN es mejor un proxy con autenticación o una
VPN, y no publiques el puerto directamente en Internet. El `.env` contiene el
token del bot: no lo subas al repositorio (ya está en `.gitignore`).

## Problemas frecuentes <a id="problemas-frecuentes"></a>

**El agente no aparece o la cola no avanza.** Mira `docker logs
codec-forge-worker` en esa máquina. Casi siempre es una de estas: `/media` está
vacío o sin montar (el agente no pide trabajo si no ve la biblioteca),
`WORKER_SERVER` no apunta al servidor, o el token no coincide con el del
servidor (la API responde 401 y el agente no reclama nada).

**No salen mis perfiles de HandBrake.** El `presets.json` de la GUI va montado
en `/presets` en solo lectura. Suele estar en `~/.config/ghb/presets.json`
(Linux), `%APPDATA%\HandBrake\presets.json` (Windows) o dentro del perfil de
Snap/Flatpak. Tras copiarlo, pulsa **Recargar** en Perfiles.

**Los tiempos y el ahorro dicen «sin datos».** No hay ninguna conversión medida
todavía. Lanza la prueba de velocidad en **Ajustes → Estimaciones** (720p, 1080p
y 4K por máquina) o espera a que termine la primera conversión.

**El perfil de GPU no convierte.** Tres fallos distintos, por orden:

- `could not select device driver "" with capabilities: [[gpu]]`: el demonio de
  Docker no tiene el runtime. `nvidia-ctk runtime configure --runtime=docker` y
  reinicia docker (una vez).
- `Cannot load libnvidia-encode.so.1`: el contenedor ve la tarjeta (`nvidia-smi`
  funciona) pero no la librería de NVENC. En **WSL** vive en `/usr/lib/wsl/lib`:
  móntala y apunta `LD_LIBRARY_PATH` ahí (ver «Con GPU»).
- `Unable to parse option value "main"`: el perfil NVENC de AV1 lleva
  `VideoProfile` distinto de `auto`. Los de la GUI ya vienen bien; uno hecho a
  mano, edítalo.
- `work result = 3` en un equipo sin esa GPU: el perfil NVENC/QSV solo corre en
  una máquina con esa tarjeta y, en Docker, con el dispositivo pasado.

**La conversión pesa más que el original.** El perfil no encaja con ese
contenido: un CRF muy bajo en material ya comprimido puede crecer. Mira el
ratio medido del perfil en la tabla de rendimiento y sube el CRF.

**Jellyfin no ve los cambios o no puede escribir.** La biblioteca tiene que
estar montada en la **misma ruta** en el servidor y en los agentes (`/media`),
y los ficheros generados salen con el dueño de `FILE_UID`/`FILE_GID`: si tu
usuario no es el 1000, defínelos con `id -u` y `id -g`.

**Error de permisos al sustituir el original.** La carpeta de la biblioteca se
monta en `/library` con escritura; comprueba que el montaje no es `:ro` y que
el usuario del contenedor puede escribir ahí.

**No deja sustituir: «/library/_Originales no está montada».** Has montado
solo subcarpetas de la biblioteca y la copia del original se perdería al recrear
el contenedor. Añade `/ruta/a/originales:/library/_Originales` a los volúmenes.

**La app no arranca y `docker logs` no dice nada.** Al arrancar imprime una
línea con la versión de Python; si no aparece, el contenedor se está cayendo
antes (mira `docker logs` sin filtros y que `./data` exista y sea escribible).

**401 en la API de los agentes.** Tienes token en el servidor
(`WORKER_TOKEN` o `data/worker_token`) y no en el agente, o con otro valor.
Pon el mismo en los dos y reinicia el agente.

**No llegan los avisos de Telegram.** El bot tiene que haber recibido un
`/start` de ese chat; comprueba `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` y usa
**Probar aviso** en **Ajustes → Avisos e histórico** para descartar.

**En Windows, el agente se para solo.** WSL2 apaga la máquina virtual al
quedarse sin sesiones: hace falta la tarea que mantiene una viva (ver
«Convertir en otra máquina»).

## Pruebas <a id="pruebas"></a>

```sh
./tests/run.sh
```

No tocan tu biblioteca ni convierten nada: crean una base, unos perfiles y unos
ficheros de vídeo falsos en un directorio temporal. Cubren ajustes, control de
acceso, estimaciones (por máquina, perfil, resolución y codec de origen, con el
reloj y el ahorro parcial incluidos), edición y validación de perfiles, cola
(orden, mover, cambiar de máquina, cancelar), cierre de trabajos (terminado /
prueba / cancelado / error), quitar de la cola con el borrado de su conversión,
las pruebas de velocidad por codec, la sustitución
del original con su deshacer, los filtros de la API, el agente y el comando
`/status` del bot (texto, escapado, pausa, chat ajeno) y la calidad en el aviso
de fin (línea, umbral, edición del mensaje y la lista de comprobaciones) y el
flujo de `/sustituir` (paginación de 5, marcado, confirmación con la lista y
chat ajeno), el asistente de perfil desde la Biblioteca (resolución de los
parecidos, selección de más de 500 ficheros, signo de VideoToolbox y API
completa). Ahora mismo son **665 pruebas**. La CI las pasa sin root y sin
`/data`: todo lo que escriben va a una carpeta temporal.
En cada push, GitHub Actions las ejecuta y publica la cobertura. La rama
`main` está protegida: solo se entra por pull request y con la comprobación
`tests` en verde (no se puede mergear con pruebas fallando).

## Licencia <a id="licencia"></a>

MIT. Ver `LICENSE`.

## Notas <a id="notas"></a>

- El escaneo y la navegación usan `/media` montado `:ro`. La única escritura
  posible en la biblioteca es la sustitución aprobada (`/library`), que deja
  copia en `_Originales` si tienes «guardar originales» activado.
- Los `.iso` (imágenes de Blu-ray) se excluyen: ffprobe no puede leerlos.
- Archivos sin pista de vídeo salen como "Sin pista de vídeo".
- Los ficheros generados y los sustituidos los crea el contenedor como root: los
  deja con el dueño de `FILE_UID`/`FILE_GID` (por defecto 1000:1000). Si tu
  usuario no es el 1000 —en un NAS suele no serlo—, defínelos con `id -u`/`id -g`
  o Jellyfin puede no poder escribir junto a ellos.
- La primera vez no hay medidas, así que los tiempos y el ahorro salen como «sin
  datos»: se rellenan solos con la primera conversión o lanzando la prueba de
  velocidad en **Ajustes → Estimaciones** (720p, 1080p y 4K por máquina).
- El idioma por defecto es el del navegador; se puede fijar en español o inglés
  en **Ajustes → Idioma**, o volver a «Automático».
- El rescan manual (botón) solo analiza ficheros nuevos o modificados
  (compara tamaño + mtime). Para reprocesar todo, `POST /api/scan?force=true`.
