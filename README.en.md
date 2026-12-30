# Codec Forge

**Language:** English · [Español](README.md)

Local web app to audit the Jellyfin library codecs and convert it to AV1/H.265 with HandBrake: conversion queue, verification of each output, replacement of the original and savings calculation.

- Scan the library with `ffprobe` and cache in SQLite (`./data/library.db`).
- The UI reads from the cache, so browsing is instant even if the NAS is NFS.
- Incremental rescan at startup and every N hours (configurable in Settings).
- If you connect qBittorrent, Transmission or both at the same time, the Library shows how long each file has been shared and warns before converting or replacing one that has not yet reached the minimum number of days (7 by default).

## Contents

- [Getting started](#puesta-en-marcha)
  - [The quick way (without editing files)](#lo-rapido-sin-editar-ficheros)
  - [Without cloning anything (published image)](#sin-clonar-nada-imagen-publicada)
  - [With custom paths](#con-rutas-propias)
- [docker-compose examples](#ejemplos-de-docker-compose)
  - [1. The minimum](#1-el-minimo)
  - [2. With alerts, Jellyfin and agent token](#2-con-avisos-jellyfin-y-token-de-agentes)
  - [3. With a `.env` next to it (without repeating values)](#3-con-un-env-al-lado-sin-repetir-valores)
  - [4. Agent on another machine](#4-agente-en-otra-maquina)
  - [5. With GPU](#5-con-gpu)
- [Settings (in the web UI) and languages](#ajustes-e-idiomas)
- [What it shows](#que-muestra)
- [Home: what has been achieved and the queue](#inicio)
- [Environment variables](#variables-de-entorno)
- [Conversion to AV1/H.265 with HandBrake](#conversion-av1-h265)
- [Importing HandBrake profiles](#importar-perfiles-de-handbrake)
  - [Create a profile without leaving the app](#crear-un-perfil)
  - [Changing a profile's CRF and speed](#cambiar-el-crf-y-la-velocidad-de-un-perfil)
- [Verifying every conversion](#verificacion-de-cada-conversion)
  - [Test before converting (three 20 s clips)](#probar-conversion)
  - [Tune the RF of a profile (target SSIM)](#afinar-perfil)
- [Replacing the original (with your approval)](#sustituir-el-original)
  - [Replace several at once](#sustituir-varios-a-la-vez)
- [Pending view](#vista-pendientes)
  - [Navigation](#navegacion)
  - [Scopes](#alcances)
  - [Estimates](#estimaciones)
  - [Test speed at 720p, 1080p and 4K](#prueba-de-velocidad)
- [Auto pause if Jellyfin transcodes](#pausa-automatica-jellyfin)
- [Telegram bot (alerts and commands)](#bot-de-telegram)
  - [Command `/status`](#comando-status)
  - [Command `/sustituir`](#comando-sustituir)
- [Converting on another machine (agent)](#convertir-en-otra-maquina)
- [Backup and upgrade](#copia-de-seguridad)
- [Security](#seguridad)
- [Troubleshooting](#problemas-frecuentes)
- [Tests](#pruebas)
- [License](#licencia)
- [Notes](#notas)

## Getting started <a id="puesta-en-marcha"></a>

Requirements: Docker with Compose and a video library on the host (local or NFS mounted). HandBrake and ffprobe go inside the image: nothing else needs to be installed.

### The quick way (without editing files) <a id="lo-rapido-sin-editar-ficheros"></a>

    git clone https://github.com/SamuelJimenezCampillo/codec-forge.git codec-forge
    cd codec-forge
    ln -s /ruta/a/tu/biblioteca ./biblioteca      # or copy it there
    mkdir -p convertidos data
    cp -r ~/.config/ghb ./presets                 # folder with presets.json
    docker compose -f docker-compose.quickstart.yml up -d --build

Open `http://IP-DEL-SERVIDOR:8099`. Everything else – language, audio, Jellyfin, Telegram alerts, password access – is configured in **Settings** and saved to `./data`.

### Without cloning anything (published image) <a id="sin-clonar-nada-imagen-publicada"></a>

If you don't want the code on your computer, a file is enough:

    mkdir codec-forge && cd codec-forge
    curl -O https://raw.githubusercontent.com/SamuelJimenezCampillo/codec-forge/main/docker-compose.image.yml
    mv docker-compose.image.yml docker-compose.yml
    mkdir -p convertidos data
    ln -s /ruta/a/tu/biblioteca ./biblioteca
    cp -r ~/.config/ghb ./presets
    docker compose up -d

The image (`ghcr.io/samueljimenezcampillo/codec-forge`) is published in each version for `amd64` and `arm64`. By default it pulls `latest`; to set a version, `TAG=1.7.1 docker compose up -d`.

### Image tags <a id="etiquetas-de-la-imagen"></a>

The two images (the app and the agent, `ghcr.io/samueljimenezcampillo/codec-forge-worker`) carry the standard **OCI tags** —`org.opencontainers.image.version`, `revision`, `created`, `source`, `licenses`…—, the same ones used by Watchtower, Diun, Portainer or Docker Desktop to say what version you have and if there is a new one. They are seen without starting the container:

    docker inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' codec-forge

The version is set by the workflow from the tag (`v1.7.1` → `1.7.1`) and **the build fails if it does not match `app/version.py`**, so the tag cannot say one thing and the code another. When building by hand, `VERSION=1.7.1 docker compose build` (or `docker build --build-arg VERSION=1.7.1.`); without anything, the image is identified as `dev`.

**Agent is versioned separately.** The app uses `vX.Y.Z` tags (only builds `codec-forge`) and the agent uses `worker-vX.Y.Z` tags (only builds `codec-forge-worker`); each workflow checks its own source, `app/version.py` or `WORKER_VERSION` in `worker.py`. Thus, a version of the app does not require the agents to update if `worker.py` has not changed, and the agent can release its own version when it changes. The current version of the agent is `worker-v1.5.6`, regardless of the app version. `VERSION` in `worker.py` is still the protocol level with the server, not the commercial version. To set the agent image: `WORKER_TAG=1.5.6 docker compose -f docker-compose.worker.image.yml up -d`.

### With custom paths <a id="con-rutas-propias"></a>

    cp docker-compose.example.yml docker-compose.yml
    cp .env.example .env          # adjust LIBRARY_PATH, OUTPUT_PATH, PRESETS_DIR…
    docker compose up -d --build

Open in the browser: `http://IP-DEL-SERVIDOR:8099` (or the `PORT` you enter).

Conversions are written in `OUTPUT_PATH`, and when you replace an original, the conversion takes its place in the library. The HandBrake GUI `presets.json` mounts **read-only** to `/presets`.

If you prefer to write the compose yourself, below are the complete examples: [Examples from docker-compose](#ejemplos-de-docker-compose).

## docker-compose examples <a id="ejemplos-de-docker-compose"></a>

The official file is already done (`docker-compose.image.yml`), but this is the same thing written by hand, in case you prefer to adapt it or know what each line does. It is saved as `docker-compose.yml` and booted with `docker compose up -d`.

### 1. The minimum <a id="1-el-minimo"></a>

    services:
      codec-forge:
        image: ghcr.io/samueljimenezcampillo/codec-forge:1.1.0
        container_name: codec-forge
        restart: unless-stopped
        ports:
          - "8099:8080"
        environment:
          - TZ=Europe/Madrid
          - FILE_UID=1000          # the number that gives id -u
          - FILE_GID=1000          # the number that gives id -g
        volumes:
          - /ruta/a/tu/biblioteca:/media:ro     # read: scan and convert
          - /ruta/a/tu/biblioteca:/library      # write: replace
          - /ruta/a/convertidos:/output
          - /ruta/a/handbrake/ghb:/presets:ro   # folder with presets.json
          - ./data:/data

Two things that trip you up if you don't know them:

- **The library is mounted twice.** `/media` read-only (scan and convert) and `/library` writable, which is only touched when you approve replacing an original. Without the second mount the app still works, but it cannot replace.
- **If you mount the folders separately** (`/library/Movies`, `/library/Series`…), also mount one for the copies: `/path/to/originals:/library/_Originales`. Without it the copies would stay inside the container and be lost when it is recreated, so the app refuses to replace and explains why.
- **`FILE_UID`/`FILE_GID`**: if you don't put them, the generated files come out as `root` and Jellyfin may not be able to write next to them. Get them with `id -u` and `id -g` on the computer.

Telegram, Jellyfin, Emby, Plex, scanning and the rest of the options are configured later on the web (**Settings**): you do not need to touch the compose for that.

### 2. With alerts, Jellyfin and agent token <a id="2-con-avisos-jellyfin-y-token-de-agentes"></a>

If you prefer to leave the warnings and Jellyfin fixed in the compose (they act as initial values; whatever you set in Settings wins), these are the optional lines:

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
          # Telegram notices
          - TELEGRAM_BOT_TOKEN=123456:ABC...
          - TELEGRAM_CHAT_ID=123456789
          - PUBLIC_URL=http://192.168.1.10:8099
          # pause if Jellyfin is transcoding
          - JELLYFIN_URL=http://192.168.1.10:8096
          - JELLYFIN_API_KEY=xxxxxxxxxxxxxxxx
          # close the agents API (same value on each agent)
          - WORKER_TOKEN=una-cadena-larga-al-azar
        volumes:
          - /ruta/a/tu/biblioteca:/media:ro
          - /ruta/a/tu/biblioteca:/library
          - /ruta/a/convertidos:/output
          - /ruta/a/handbrake/ghb:/presets:ro
          - ./data:/data

If you do not put `WORKER_TOKEN`, the agents API is open to the local network (as before 1.0).

### 3. With a `.env` next to it (without repeating values) <a id="3-con-un-env-al-lado-sin-repetir-valores"></a>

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

With `env_file` the values reach the container as is and the host paths are interpolated into the volumes.

### 4. Agent on another machine <a id="4-agente-en-otra-maquina"></a>

It goes separately and does not open ports: it asks the server for work.

    services:
      worker:
        image: ghcr.io/samueljimenezcampillo/codec-forge-worker:${WORKER_TAG:-latest}
        container_name: codec-forge-worker
        restart: unless-stopped
        environment:
          - WORKER_SERVER=http://192.168.1.10:8099
          - WORKER_NAME=mi-pc
          - WORKER_HOST=Mi PC
          - WORKER_TOKEN=una-cadena-larga-al-azar   # the same as the server
          - TZ=Europe/Madrid
          - WORKER_POLL=10
          - PRESETS_FILE=/data/presets.json
        volumes:
          - /ruta/a/la/biblioteca:/media:ro
          - /ruta/a/convertidos:/output
          - ./worker-data:/data

The paths inside have to be the same as on the server (`/media` and `/output`), because the HandBrake command that arrives uses those paths. The agent downloads the effective `presets.json` from the server.

### 5. With GPU <a id="5-con-gpu"></a>

The HandBrake profile has to use the hardware encoder (NVENC or QSV); You also have to transfer the device to the container:

    services:
      codec-forge:
        # …the above…
        gpus: all                      # NVIDIA, with nvidia-container-toolkit
        # devices:
        #   - /dev/dri:/dev/dri # Intel QSV
        # group_add:
        #   - "video" # Intel, to be able to use /dev/dri
        #   - "render"

The same applies to the agent, in its service.

By default **everything runs on the CPU** (x264, x265 and SVT-AV1). The image shows HandBrake 1.9.2 compiled with NVENC and QSV, but without any devices inside, so the hardware encoders don't appear until they are passed to it.

| Acceleration | Does it work with the image as is? | What is needed |
|---|---|---|
| CPU (x264, x265, SVT-AV1) | Yes | nothing |
| NVIDIA NVENC | Compiled support, but no device | `gpus: all` + `nvidia-container-toolkit` on host |
| Intel QSV | Yes on amd64 (iHD and oneVPL driver included) | `devices: /dev/dri` + `group_add: ["video", "render"]` |
| AMD VCN | Compiled support (`vce_*`) | `devices: /dev/dri` + Mesa driver |

For NVIDIA, the device goes with the container, it is not enough to mount `/dev/dri` or the libraries by hand: you need `nvidia-container-toolkit` on the host (the WSL driver also requests it; it is installed within the distro) and **restart the Docker daemon once** so that it registers the runtime. After:

    docker run --rm --gpus all nvidia/cuda:12.4.0-base-ubuntu22.04 nvidia-smi

If that shows the GPU, `gpus: all` in the service is enough. The HandBrake encoder names are `nvenc_h264`, `nvenc_h265`, and `nvenc_av1` (the “Hardware/H.26x NVENC” GUI profiles already use them).

In **WSL (Windows)** there are two more traps, tested with an RTX 5070:

1. You need to register the runtime the first time:

        nvidia-ctk runtime configure --runtime=docker
        systemctl restart docker

   If not, `gpus: all` fails with `could not select device driver "" with capabilities: [[gpu]]`.
2. With `gpus: all` the `nvidia-smi` works inside the container, but
   HandBrake could not find `libnvidia-encode.so.1` (the NVENC library lives in `/usr/lib/wsl/lib` and the toolkit does not inject it). Mount it and point `LD_LIBRARY_PATH` there:

        environment:
          - LD_LIBRARY_PATH=/usr/lib/wsl/lib
        volumes:
          - /usr/lib/wsl/lib:/usr/lib/wsl/lib:ro

3. AV1 NVENC profiles do not accept `VideoProfile` other than `auto`
   (`Error setting option profile to value main`). The profiles that come with the GUI already use `auto`; if you made one by hand, edit it.

Measured on a computer with RTX 5070, 30 seconds of 1080p:

| Encoder | Time | Size |
|---|---|---|
| SVT-AV1 (q32 CPU) | 40s | 15.6MB |
| AV1 NVENC (p5, cq32) | 3s | 23.2MB |
| x265 (q24 CPU) | 34s | 23.1MB |
| H.265 NVENC (p5, cq28) | 2s | 18.7MB |

It is **12-17 times faster**, but AV1 per GPU gives much larger files at the same setting. If the goal is to save space, the CPU still compresses better; the GPU compensates for fast passing or for material that matters less.

With the same RTX 5070 and its own `nvenc_av1` profile (CQ 32, `medium`), measured with the speed tests (30 s clips):

| Test | Speed | Size vs. original |
|---|---|---|
| 720p → 1220×544 | 358fps | 80% |
| 1080p → 1794×816 | 287fps | 73% |
| 4K → 1080p | 298fps | 56% |

The same PC with SVT-AV1 on the CPU goes ~22 fps at 1080p and leaves the file at ~34%. The account is the same as always: the GPU finishes sooner, the CPU saves more disk.

For Intel, the amd64 images (the server and the agent) already come with the VA-API iHD driver (`intel-media-va-driver-non-free`, from Debian "non-free") and the oneVPL runtime (`libmfx-gen1.2`), which is what HandBrake needs for QSV, including AV1 on Arc and recent iGPUs. In the compose, `devices: ["/dev/dri:/dev/dri"]` and `group_add: ["video", "render"]` are enough. Check it inside the container:

    vainfo                          # "Intel iHD driver" should appear
    HandBrakeCLI --help | grep qsv  # qsv_h264, qsv_h265, qsv_av1…

If `group_add` by name does not work (the host's `render` group has another number), the GID is set: `stat -c %g /dev/dri/renderD128`. In arm64 there is no Intel driver, so those images are unchanged.

In either case the **HandBrake profile** has to be a hardware one (`Hardware/… NVENC` or `Hardware/… QSV`): with a software profile the device does not matter, the processor is still used.

## Settings (in the web UI) and languages <a id="ajustes-e-idiomas"></a>

The **Settings** tab saves everything that does not come from the HandBrake profile to the database, without touching the compose:

- **Interface language**: Spanish or English (the structure supports more languages by adding a dictionary in `static/app.js`).
- **Audio**: preferred languages in order (`spa,eng,…`, ISO 639-2 codes or empty to use those in the profile), what to do if there are no tracks in those languages (all the ones in the file / only the first one, which is usually the original audio / none) and if you prefer the lightest track among those in the same language.
- **Subtitles**: languages to keep (`spa,eng`, empty = those in the profile) and which tracks: all of those languages, only the first of each or none. With languages set, they rule over the profile even if it does not retain subtitles. Burned subtitles still depend on the profile. Before gluing, all marked files are checked: the notice summarizes the audio tracks and subtitles that the majority will have and shows separately those that come out differently (and, at the top, those that would be left without audio).
- **Conversion**: default profile and save a copy of the original when replacing.
- **Quality**: Automatically analyze SSIM upon completion and threshold for warning.
- **Estimates**: price of electricity (€/kWh) and watts of each machine, to estimate what it costs to convert (in the queue, in Pending and in the performance table). Watts go one line per machine, `maquina=vatios`: `local=40`, `pcsamuel=300`, `synology=20`. The cost is `seconds / 3600 × watts / 1000 × €/kWh`: it counts the clock time (including pauses) and is what the conversion uses, not the entire device turned on. Without a price or without the machine's watts, the cost is not shown: nothing is made up. Watts are those of the entire device (measured at the wall or with `nvidia-smi`/`power.draw` if the profile uses GPU), not those of a load.
- **Jellyfin / Emby / Plex**: URL and API key (the key is not returned to the browser), pause if it transcodes video or also audio, and if pausing freezes HandBrake or returns it to the queue.
- **Torrents (time sharing)**: a block for qBittorrent and another for Transmission (both can be used at the same time; leave the URL blank so as not to use one), each with URL, username and password (passwords are not returned to the browser) and the path with which you see the library (`/biblioteca` if here it is `/media`). Only its API is read: the Library adds the **Shared** column (how long each file has been seeding, sortable; those that share a folder count for what hangs on it; if it is in both clients, it takes the least amount of time) and, with a minimum of days (7 by default; 0 = do not warn), when converting or replacing it notifies those that have not yet arrived and asks for confirmation. If one client does not respond, the Library continues working with the other's data.
- **Library**: how often to scan (hours), `ffprobe` threads, scan on boot, and folders not scanned (a name, like `Extras`, is skipped wherever it is; a path, like `Series/Viejas`, just that one). NAS snapshots and trash cans are always skipped, without having to cover them in the compose: `#snapshot` (Synology), `@Recently-Snapshot` (QNAP), `.zfs` (TrueNAS, Unraid with ZFS), `.snapshots` (btrfs/snapper), `.snapshot` and `~snapshot` (NetApp), `#recycle`, `@Recycle`, `@eaDir`… and any folder that begins with a period.
- **Notices and history**: which events send a message (finished / error / replacement / machines / pauses by Jellyfin, Emby or Plex / empty queue) and retention days (0 = always). With a long queue, the notices **are grouped**: the first 3 of each type come out normal and, if they continue to arrive, the rest goes in a summary every "Group notices" minutes (10 by default; 0 = always one per conversion): how many finished, how many need to be reviewed, what was saved and what is left in the queue. Without that, 1500 conversions are 1500 messages and Telegram cuts from about 20 per minute. When the queue empties, a balance of everything converted arrives. Retention deletes **only** the rows whose original was replaced; unreplaced works (errors, cancelled, loose conversions) are always preserved.
- **Without data there is no estimation**: with a single measured conversion, time and weight are already estimated (marked "1 sample", and the detail when passing the mouse); If there is none, in Pending and the queue shows "no data" instead of a made-up figure.
- Size and speed measurements for each conversion are saved in the `stats` table, separate from history and **by profile, machine and source codec**, so deleting jobs does not degrade the estimates. Speed depends on the machine **and** the encoder: first the samples of that profile are used on that machine and, if there are none, those of the machine (a GPU and the SVT-AV1 of the CPU of the same PC go at speeds that are not similar). The size depends on the profile. With a single sample it is already estimated.
- **Appearance**: dark or light theme.

Settings are applied instantly to new jobs; those already in queue retain the command with which they were created.

## What it shows <a id="que-muestra"></a>

Library, with the codec, resolution and size of each file:

![Library](docs/screenshots/biblioteca.png)

And your folders, at most in two rows with a button above to see them all:

![Folders](docs/screenshots/carpetas.png)

- Navigation by folders (click on the cards), breadcrumb to return. The folder grid shows at most **two rows**, with a button above to expand (and fold) them all; `?v=lib` direct link opens Library.
- Filter by codec (chips with number of files and GB) — multi-selection.
- Sortable table: name, codec, resolution, bits, HDR/DV, audio, size, modification and creation date. Click on a row = detail (profile, pix_fmt, fps, bitrate, full path).
- Search by name (library only) and export to CSV of the current view.
- **Files from subfolders**: header box that adds the files inside the subfolders to the table, not just those in the current folder; The folders are still there to enter. It only appears in the Library tab: in the others it is of no use and is hidden (just like the search box).
- The `HandBrake` (and `Convertidos`) folder where the app leaves the conversions is not scanned or output in Library: it is not part of the library.
- **Hide converted files not yet replaced**: Check box in the Library chip row and in the Pending scopes. Hides files that already have a completed conversion whose original has not yet been replaced (counts them and adjusts totals, folders and CSV). In Library it is unchecked; in Pending it is checked (those files were no longer counted among the pending files) and when you uncheck it they return to the list as pending.

## Home: what has been achieved and the queue <a id="inicio"></a>

The **Home** tab summarizes, with measured figures of completed conversions:

- **Space freed**, **conversions completed**, **conversion time** and its approximate cost in electricity (with your price and the watts of each machine).
- **Remaining in queue**: Total remaining time and estimated end time, calculated on the server over the entire queue. The same thing appears in the header of Queue ("2 h 13 min left · ends at 09:20").
- **Notice of what is being converted now**, at the top: names, percentage and expected end time; It refreshes every 5 s while there are conversions. If a job is **paused**, it says so and explains why (Jellyfin, Emby, Plex, manual pause, or a test in progress), both in the notice and in “Right Now” and in the queue on your machine.
- **Moved originals**: If a queued job points to an original that is no longer in its path, it warns with the new path found (within the library only) and allows it to be retraced; If the job was in error or canceled, it requeues it.

This is what the Home looks like, with what has been achieved, what is underway and what is left in the queue:

![Home](docs/screenshots/inicio.png)

## Environment variables <a id="variables-de-entorno"></a>

| Variable | Default | Description |
|---|---|---|
| `LIBRARY_ROOT` | `/media` | Library path inside container |
| `DB_PATH` | `/data/library.db` | SQLite cache |
| `SCAN_WORKERS` | `6` | ffprobe in parallel (fast NFS upload) |
| `SCAN_ON_START` | `1` | Scan on boot |
| `SCAN_SKIP` | — | Folders that are not scanned, separated by commas (also in Settings) |
| `SCAN_INTERVAL_HOURS` | `6` | Periodic scan (0 = off) |
| `OUTPUT_ROOT` | `/output` | Conversions folder |
| `LIBRARY_RW` | `/library` | Library writable view (only when replacing) |
| `PRESETS_FILE` | `/presets/presets.json` | HandBrake GUI `presets.json` |
| `KEEP_ORIGINALS` | `1` | `1` = when replacing saves copy to `_Originales` (can be undone); `0` = delete the original |
| `FILE_UID` / `FILE_GID` | `0` | Owner of the generated files |
| `JELLYFIN_URL` / `JELLYFIN_API_KEY` | — | API to pause if Jellyfin transcodes |
| `EMBY_URL` / `EMBY_API_KEY` | — | API to pause if Emby transcodes |
| `PLEX_URL` / `PLEX_TOKEN` | — | API to pause if Plex transcodes (`X-Plex-Token`) |
| `MEDIA_REFRESH` | `1` | After replacing or undoing, ask Jellyfin/Plex to rescan that folder |
| `JELLYFIN_LIBRARY_PATH` / `PLEX_LIBRARY_PATH` | — | Library folder as seen by each server, if you mount it in another path. Empty = the same as here |
| `PAUSE_NODES` | — | Machines that pause when transcoding Jellyfin/Emby/Plex, separated by commas (`local` = this server). Empty = all |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | — | Conversion notices (also in Settings, which rules) |
| `PUBLIC_URL` | — | Base for links in notices (also in Settings) |

## Conversion to AV1/H.265 with HandBrake <a id="conversion-av1-h265"></a>

In the table, mark files with the checkbox (or all files in the view with the header box), choose a profile in the bottom bar and press **Convert**. Jobs go to the **Queue** tab, which shows progress, fps, ETA and log. Above you have filters by status, like Library's codec ones: converting, paused, queued, finished, to review (finished with verification in ⚠), failed, and canceled. The filter is remembered. The numbers count all the jobs; The list loads 200 by 200 as it goes down.

Queue with the actual progress of each job, the remaining time and the estimated finish time:

![Queue](docs/screenshots/cola.png)

**When stopping or updating the container** there is no need to pause anything: with the stop command from Docker (`docker stop`, Watchtower, DCB...) the server and agents cut what they are converting, delete the file halfway and return it to the queue, which becomes whole again when starting. If it is cut off suddenly (a blackout, `docker kill`), when starting up it re-queues the same; If it happens to the same job three times in a row, the error remains to be reviewed, in case it is that file that knocks down the container.

**Pause queue** (top right) for everything: nothing new starts on any machine, neither on this server nor on the agents, conversion tests included. Ask what to do with what you are converting:

- **Let it finish**: it ends and nothing else is started. This is what is best before updating: when the warning says that there is nothing left converting, it is updated without losing anything.
- **Freeze also**: what is running freezes and when you resume it continues where it was going. It releases the machine immediately, but if the container is restarted in the meantime, those jobs are lost.

The pause is saved in the database: after updating and restarting, nothing starts until you press **Resume Queue**. Enqueueing still works in the meantime. Resume resumes everything that is paused: the pause-all, what it froze, and what you paused by hand; what was paused by Jellyfin/Plex is still waiting for them to finish transcoding.

- Profiles: read from `presets.json` of the HandBrake GUI (all built-in
  + yours, "My profiles" first). They run with the same `HandBrakeCLI 1.9.2` and the same JSON, so the output is identical to the GUI.
- Output: `HandBrake/Convertidos/<misma ruta que el original>.mkv` (or `.mp4` if the profile is MP4). It never overwrites: if it exists, it adds ` (1)`, ` (2)`…
- By default each machine converts **one job at a time** (HandBrake already saturates the cores); It can be raised, also on this server (see [Several conversions at once](#varias-a-la-vez)).
- The new always goes to the end of the queue. What is already queued or converted is not queued twice, and what has already been converted with that same profile and not replaced is neither: the notice says how many have been left out and why.
- When finished, the file is reindexed and appears in the library.
- Audio without language tag (`und`): `--audio-lang-list any` is passed so that the profile's eng/spa filter does not leave the output muted.
- If the container is stopped or restarted midway, the job returns to the queue and becomes entire upon startup (the partial file is deleted). The same if an agent goes down or becomes unresponsive. The third time in a row it is in error.
- **Retry** is used for what failed, what was canceled and what was finished "to review": it deletes what was left by the previous attempt and converts it again.

## Importing HandBrake profiles <a id="importar-perfiles-de-handbrake"></a>

**Profiles** button in the header: lists the available profiles, allows you to download the actual `presets.json` and import another exported one from the HandBrake GUI (accepts the entire export, a single profile or a list). You can choose the file or drag it to the panel—or to any part of the app, which opens the panel and imports it.

- The imported ones are saved in `data/presets-import.json` and appear in the **My profiles** group, behind yours and marked "(imported)" in the profiles panel. In the merged `presets.json` they hang from a `Importados` folder. HandBrake's `presets.json` is left untouched (it's still mounted read-only, so the GUI and app aren't stepped on).
- When converting, the app merges GUI + imported into `data/presets-merged.json` and it is that file that receives HandBrakeCLI with `--preset-import-file`, so the result is identical to that of the GUI.
- If an imported profile has the same name as one in the GUI, it is saved as "name (imported)": HandBrake searches by name and would take the first one.
- Importing a profile with the same name again updates it; Those that do not have a name or code are omitted and notified.
- **Remove imported ones** deletes only the imported ones.

### Create a profile without leaving the app <a id="crear-un-perfil"></a>

In **Profiles → New Profile...** (or **Duplicate** in any row) a profile is created without going through the HandBrake GUI. You always start from one that already works and only change the form; the rest (filters, advanced encoder options, chapters...) is copied as is. It is saved in **Imported**.

- **Video**: encoder (SVT-AV1, x265, x264, NVENC, QSV, VCE, VideoToolbox), 10 bits, quality (scaled by each encoder), speed, maximum resolution (never enlarges) and container (MKV/MP4).
- **Audio**: languages, first track or all, codec (copy, AAC, Opus, AC3, E-AC3), backup codec if cannot be copied, bitrate and mix. Use a single codec for all tracks.
- **Subtitles**: languages, none/first/all and whether they are burned (forced only or first).
- It does not allow you to save a profile that would be left without audio (without codec or without choosing any track).
- **Test** converts 5 seconds of a synthetic video (5.1 audio in Spanish, stereo in English and a subtitle) with HandBrake on this server, without saving anything, and tells which tracks are output. A card encoder that this server does not have fails here even if it works on another machine.

### A custom profile from the Library <a id="asistente-perfil"></a>

In **Library**, with marked files, the **New profile...** button opens a wizard that looks at the selection (resolutions, codecs, audio and size) and proposes a profile for those files:

- If you already have one that works, show it first (**Just choose it** or **Use and convert**), giving priority to the one created for that folder and avoiding those that would cut the resolution of the chosen ones.
- If not, you choose how much to save (**Maximum quality 99%**, **Balanced 98%** recommended, **Maximum savings 96%**) and the format (**AV1** or **H.265**), with an estimate of size and time if there are measurements.
- **More options** allows you to set the machine, encoder (10 bits if it exists), maximum resolution, audio (copy or stereo Opus), CRF, name and **Tune the CRF**: if checked, before converting, several CRFs are tested with HandBrake on pieces of the file and the profile remains with the one that meets the requested quality. Tuning continues even if the window is closed; Above you can see your progress and when finished the profile is updated and notified with the new RF.
- **Create and convert** queues the conversion of the selected; **Create Only** saves the profile to **Imported** without enqueuing anything.

### Changing a profile's CRF and speed <a id="cambiar-el-crf-y-la-velocidad-de-un-perfil"></a>

Each row in the dashboard has **Edit**, which opens the profile editor with the **quality (CRF)**, **speed** and **name**. When you save it is applied for future conversions.

Within that editor is the **Edit full profile...** button: open the creation form with that profile already loaded to change any option (encoder, quality, resolution, audio, subtitles...). In an **imported** profile the changes are saved in that same profile (and can be renamed); in one of the **GUI**, which is read-only, a copy is saved in **Imported** with "(edited)" in the name.

- In an **imported** profile, the same profile is modified (in place), so the jobs queued with that profile already use the new value.
- A **GUI** profile cannot be written to (`presets.json` is read-only): saving creates a copy in **Imported** called “profile (edited)”, and that is the one that is chosen when converting. The original remains intact.
- Speed is HandBrake's `VideoPreset`, and values depend on the encoder: **SVT-AV1** 0–13 (0 = slower and better quality per bit, 13 = faster), **x264/x265** from `ultrafast` to `placebo`, hardware (NVENC/QSV) from `fastest` to `slowest`. Only valid ones are offered in the list; incorrect one is rejected with the reason.
- **quality** changes name and scale depending on the encoder, and the form reflects this: **CRF** in SVT-AV1, x264/x265 and VP8/VP9 (0–63 or 0–51); **CQ** (constant quality) in NVENC and **ICQ** in QSV, both 0–51; **VideoToolbox** 0–100; and AMD's **VCN AV1**, which ranges from 0 to 255 (its factory profile uses 120). The form does not allow a value out of range and does not leave it empty (empty is not interpreted as 0, which would be zero loss); the server checks it again and the error says the range of that encoder.
- Profiles with **card encoder** (NVENC, QSV, VCE, VideoToolbox) are edited the same; just keep in mind that they only convert to a machine that has that GPU (the agent in Docker needs `gpus: all` and `nvidia-container-toolkit` on the host).
- If the profile goes by **bitrate** (not CRF), the quality field is disabled and only speed and name can be changed.
- The new name cannot match one in the GUI (HandBrake searches by name): if it matches, it is saved as "name (imported)", and if another imported name already exists, it is numbered.
- **If the profile already had measurements** (conversions made before the change), when saving the app asks: **Delete those samples** or **Keep them**. Only delete those from that profile (times, sizes and resolutions of `stats`); Job history and files are not touched. If kept, the time and weight estimates will still be output but will mix the old and new settings.

## Verifying every conversion <a id="verificacion-de-cada-conversion"></a>

When finished, the job checks itself and shows **✓ verified** or **⚠ review** (click to see the detail):

- File generated and readable by ffprobe
- Output codec = the one in the profile (av1 / hevc / h264)
- Duration equal to that of the original (±3 s or 1%)
- Audio: if the original had tracks, the output too
- **Decodes without errors** (15s decoded with `ffmpeg -v error`)
- Real space savings (warns if the output weighs more)

The same list, with its ✓ or ✗ and the details of each one, goes in the Telegram notice and in the header the count (`· verificado (7/7)` or `· revisar (5/7)`), so from the mobile you see the same as on the web.

Additionally, **Analyze Quality** button: calculates **SSIM** between the original and the output (five 12 s segments spread over the duration, scaled to the same resolution and color depth of the original). 1.0 = identical; below ~0.95 it is worth reviewing the profile.

The analysis is done by **the machine that made the conversion**: if the work came from another computer, its agent analyzes it as soon as it is free (and notifies the result through the same channel). On this server, if a conversion is in progress the analysis is queued and done upon completion, instead of being rejected. Agents need `ffmpeg` (it is already in `Dockerfile.worker`).

### Test before converting (three 20 s clips) <a id="probar-conversion"></a>

In Library, the **Test Conversion** button (next to Convert) takes **three 20s fragments** spread across the video (start, middle and end) and losslessly stitches them together into a 60s montage with a single `ffmpeg` (so the timestamps are continuous). It converts it with the chosen profile and machine and passes the same checks as a real conversion, including the SSIM. The result is saved in `Convertidos/pruebas/` with a name (`… - prueba · #id.mkv`) and appears in the **Test** tab, next to Queue, with a player to view and listen to it.

The **Test** tab, with filters by result, search and multiple selection to repeat, move or convert several at once:

![Test](docs/screenshots/pruebas.png)

- It runs right away: it passes in front of whatever is in the queue, pauses the conversion in progress on its machine and resumes it when done. If that conversion was already paused, the test runs anyway and it stays paused; if the whole queue is paused, the test waits until you resume it. It does not appear in the Queue, it does not count in the estimates and it does not send Telegram notices.
- In **Settings → Conversion** (or with the **Test settings** button in the tab) there are two boxes, ticked by default, to decide what happens if the machine is converting:
  - **Run tests while converting**: launch the test even if the machine is busy, with an extra slot and one at a time per machine. If unticked, the test waits for the running conversion to finish.
  - **Pause the current conversion while a test runs**: freezes the running encode for the duration of the test and resumes it by itself when it is finished; no other one starts meanwhile. If left unchecked, encoding and testing continue in parallel and share the CPU. The pause does not hit a manual or Jellyfin/Plex pause. On remote machines, the extra slot requires the agent at version 7 or higher; an older agent keeps waiting until it is free.
- **Convert completely** queues the conversion of the entire file with the same profile and machine, and deletes the test.
- **In bulk**: mark several (or "Select all"), and with the lower bar cancel them, delete them, convert them whole, repeat them, change machines or move them. The filters by result (verified, to be reviewed, with error...) count all the tests, not just the uploaded ones.
- **Delete Test** deletes the test video and the temporary clip.
- **Filters and search**: converting, in queue, verified, to review, with error and canceled, each with how many there are, and search by name (also in the Queue). The list loads more as it goes down.
- **Repeat** re-launches a failed, canceled or review test with the same profile and the same machine. Fragments are cut in the background and the old test is deleted when the new one is queued; If you can't, stay and say why.
- **Several at a time**: Check the boxes (or *Select all*, which reaches all of the filter and search even if they are not loaded in the list) and the bar offers to cancel, delete, repeat, convert completely, move to the beginning or end of queued tests and change machines. For example, filter by *Cancelled* and delete them, or by *Verified* and convert them to integers. Each button says how many it affects.
- The chunk is saved in `Convertidos/pruebas/.fuente-…` for the duration of the test and is deleted upon completion (or when measuring the SSIM, if the test was run on an agent).
- The verification shows the audio tracks and subtitles that the original retains (named language, and whether they are "original" or "converted"), the savings against the proportional part of the original and an estimate of the size and time of the entire video. The card appears instantly while the fragments are cut.

### Tune the RF of a profile (target SSIM) <a id="afinar-perfil"></a>

In **Profiles**, each profile has a **Tune Profile** button. A video is chosen from the library, the machine, a **SSIM target** (default 98%) and a **margin** (default ±0.5%). The app cuts three 10-s fragments into different slots than those used by the test (so as not to measure the same scenes twice), converts them with the profile (one test job per fragment) and calculates the average of the SSIM.

- If the average is outside the target, raise or lower the RF/ICQ and repeat. The jump is **2** when the SSIM is close to the target and **5** when it is far away; If there are already measurements on both sides of the objective, try between them so as not to go overboard. At most 12 iterations.
- When the average is within the target ± margin, **does not save yet**: launches a separate 3x20 s test at other points in the video. Only save that RF in the profile if that test is also included; If not, keep tuning. If the profile is a system profile, HandBrake saves it as a copy in *Imported* with “(edited)”, the same as Edit.
- If it does not converge, or the independent test does not confirm and there is no more RF to test, it **does not change the profile** and displays the obtained SSIM.
- It uses exactly the **Test Conversion** queue and pauses: it's one more test job per machine; If there is a test or a tune-up underway, the rest waits. Temporary fragments are deleted when finished.
- The progress appears in the Profiles panel itself (iteration, RF being tested, SSIM of each fragment, history and cancel button).

## Replacing the original (with your approval) <a id="sustituir-el-original"></a>

### Auto replace after converting <a id="autosustituir"></a>

In **Settings → Quality** you can activate **«Replacing the original automatically after converting»** and set the **minimum SSIM to replace** (50–100%; default 98%). A conversion replaces itself only if both things are true:

- They have passed **all** the checks (all 10: codec, duration, audio, decoding, timestamps, saving...). If one fails, it is not replaced.
- The **SSIM** measured between the original and the conversion is **equal to or greater** than the minimum. If it is less, it is not replaced and remains in the Queue to be checked.

Auto-replacement **needs “Analyze SSIM after each conversion” enabled**: without it the box cannot be checked (and on the server, turning off SSIM also turns off auto-replacement). It only affects conversions completed since it was activated (parsing an old conversion by hand does not replace it). If another substitution is in progress, wait and retry; and everything else to replace (copy to `_Originales` according to `keep_originals`, prompts, Jellyfin/Plex rescan) works the same as with the manual button.


It only appears on **completed and verified** jobs. When pressed:

1. With “Save copy of original” (`KEEP_ORIGINALS=1`, default), the
   original is moved to `_Originales/<misma ruta>` (backup). With `0` the original is **erased** when replaced. In `_Originales` nothing is ever stepped on: if there is already a file with that name, the copy is saved as ` (1)`, ` (2)`...
2. The conversion takes the place of the original (same name and extension).
3. If that job was backed up, the button changes to **Undo Replacement**,
   which reverts everything (even if you later unchecked "Save copy").
4. The copy is kept **forever** by default. If you want it to expire, set days in Settings → Conversion → “Delete those copies after (days)” (counted from when each video was replaced; `0` = keep it forever), and once it is deleted it can no longer be undone. **Delete copies now**, next to it, deletes them all right away. A copy is kept if its conversion is no longer in the library, and anything in `_Originales` that does not belong to a job in the Queue is left alone.

If the same file has two completed conversions, in a batch only one is replaced: the other is rejected saying why.

Nothing is replaced automatically: it's always a click from you with confirmation. It can also be done from your mobile with the bot command `/sustituir` (see "Telegram Bot"), with the same confirmation step.

**Jellyfin and Plex find out on their own.** If they are configured (Settings → Jellyfin / Emby / Plex), upon completion of the replacement (or undoing it) they are asked to rescan only the folder of that file: Jellyfin with `/Library/Media/Updated` and Plex with a partial scan of its section. This way the new file appears instantly instead of waiting for the scheduled scan. If the Jellyfin or Plex container mounts the library to another path (e.g. `/data/media` instead of `/media`), set it to *Library as seen by Jellyfin/Plex*. It can be disabled with the checkbox or with `MEDIA_REFRESH=0`.

**Jellyfin's "seen" is preserved.** If the file extension changes when replacing (e.g. `.avi` or `.mp4` → `.mkv`), Jellyfin sees a new item (another id) and loses what each user had seen or half seen. Before moving anything, Codec Forge notes the status of all users on the old item (`Played`, `PlayCount`, play position and favorite) and, when Jellyfin indexes the new path, returns it to each one via the API (`POST /UserItems/{id}/UserData`). With the same route Jellyfin keeps the item and there is nothing to do; It is also checked and only what is left empty is rewritten. It runs in the background: it does not block the replacement. Nothing happens if a user had no data or if Jellyfin had already re-engaged them via TMDb/IMDb.

### Replacing several at once <a id="sustituir-varios-a-la-vez"></a>

In the queue, each card has a space. When you mark one or more, the selection bar appears with the same actions as each card, for all those marked at the same time: replace, remove from the queue, delete the conversion, retry (also those "to review": the bad conversion is deleted and converted again), pause, resume, cancel, analyze quality, undo the substitution, move to the beginning or end of the queue and change machines. Each button says how many it affects and only those that support one of the marked ones appear. With a filter in place (for example "Paused" or "In error"), **Select all** marks all of that filter, also those that have not yet been loaded in the list. At the top of the list there is a **Select all** aligned with those boxes, which checks or unchecks all of them at once (only the ones that the filter shows: with "With error" set, all the failed ones are removed at once without touching the rest).

- **Batch Replace** does a non-destructive check first: it shows the exact list of files that would be replaced (and which ones are skipped and why) before asking for confirmation. Then it replaces them one by one.
- While it lasts, a fixed **progress bar** appears above the queue (and on the card) with the current job, percentage to a decimal, bytes copied, speed (MB/s), and time remaining. The copy is made in blocks of 8 MiB, so the bar really advances (previously the app seemed to hang because `shutil.copy` did not report).
- If the conversion and the library are on the same filesystem, the replacement is an instant `rename`. Here they are on two different *bind mounts* of the same NFS, so Linux returns `EXDEV` and copies at about 50 MB/s (a 3.7 GB movie takes ~75 s, including its progress bar).
- While a job is **in queue** you can **up or down** a position in the list (the order is the same for all the machines; each one takes its own following it) and **change machines** with the drop-down menu on your card. As soon as it starts, both things disappear.
- **Dequeue** (on card or in batch) only removes the job from the list: it does not delete any files. **Delete Converted** also deletes your conversion from the output folder, first showing the exact list of what is disappearing and its size. Neither of them touches the library or removes queued or converting jobs.
- A batch of substitutions (or undoes) can be **stopped** from its bar: it finishes the file at hand and leaves the others as they were. While it lasts, you cannot remove from the queue what is waiting for your turn.

## Pending view <a id="vista-pendientes"></a>

Pending **only informs**: it says what remains to be converted, how much space it takes and what would be saved. To convert, use the library (select files or folders and press Convert). There are no enqueue buttons here.

What is already in queue or converting, and what is already converted that is waiting for you to replace it, **does not count as pending**: it is stated separately how many there are. The hours take into account the conversions at the same time of the chosen machine.

Pending view: what is left to convert, how long does it take and how much is saved, before enqueueing anything:

![Pending](docs/screenshots/pendientes.png)

Above are three selectors:

- **Format**: conversion destination, **AV1** or **H.265**. When you change it, the numbers are recalculated and the list of profiles is filtered only to those of that codec (an AV1 profile does not work for H.265).
- **Profile**: with which the output size is estimated (the ratio depends on the profile settings).
- **Machine**: where it is supposed to run; The estimated speed is that of that machine, which does not have to resemble that of another.

Below the description appears a **comparison** with the two estimates for the same set of files (files, hours and savings with AV1 and with H.265), to decide without changing the selector.

### Navigation <a id="navegacion"></a>

The table lists the folders at the current level. You enter by clicking on the name and go up with the breadcrumbs from above (`‹ subir · Todo › Series › …`). In a folder without subfolders, a row "(this folder)" is displayed with its totals. The route is the same as the one to the library, so when you return you will be there.

### Scopes <a id="alcances"></a>

- **H.264 and others → target**: what is not in AV1/H.265 (the main target).
- **H.265 → AV1**: recompression of what is already the other modern codec; saves considerably less than from H.264. It only appears when the destination is AV1: AV1 recompression → H.265 **not offered** because it makes the file larger.
- **Everything (no destination)**: Everything that is not already in the destination codec.

Each row shows files, GB, estimated hours and GB saved.

### Estimates <a id="estimaciones"></a>

They come out of your actual conversions: **speed** is measured by machine and profile (if that profile doesn't already have samples on that machine, those on the machine are used; a GPU and a CPU don't mix) and **size ratio** by profile. Speed is measured in **pixels per second**, not in duration: 4K has 4 times as many pixels as 1080p, so it takes about 4 times as long with the same profile (and 720p, half as long). That is why the queue estimates already take into account the resolution of each file. With a single measured conversion it is already estimated (the line marks it as "1 sample"); If there is still none, instead of a made-up figure it says **«no data»**, and when you mouse over the text (on the line and in the Time and Savings cells) the reason is explained.

The savings are added file by file, and each source codec has its proportion (h264, h265 and av1 are measured; an old one like **MPEG-4/XviD** is not). That is why a folder can show a figure and below **how many files fit into it** (`119/130`): those that do not have a ratio are not estimated by eye, and the summary line adds "N are missing without a measured ratio." The asterisk in the AV1/H.265 comparison warns of the same. "No data" is only for when there is no measurement.

If in Settings there is an electricity price and watts for that machine, the estimate also includes the **electrical cost** (`≈0,03 €`): in the Pending column, in the summary line and in each card in the queue. It is the expense of the conversion time, not the expense of having the equipment on.

Each queued job that has not yet started displays its estimated time and weight on the queue card, using the same criteria.

The **Measured Performance** table (same section) shows only the combination chosen above—machine **and** profile—: **source** (H.264/H.265), input and output resolution, actual fps, percentage occupied by the output, number of samples and when the last one was. **Four rows** are seen with the fixed header and the rest slides within the table, so all the saved measurements fit without lengthening the page. When you press **Try now**, a bar appears per resolution (720p, 1080p, 4K) with its status – queued, waiting for the machine to finish another job, converting with its percentage, or done with the fps and size – so that it can be seen that it is working even if it takes a while.

**Settings → Estimates**: measured performance of each machine, with the test used and the actual input and output resolution:

![Estimates](docs/screenshots/estimaciones.png)

### Test speed at 720p, 1080p and 4K <a id="prueba-de-velocidad"></a>

To avoid waiting for a long conversion to finish, in **Settings → Estimates** there is a button that measures a machine instantly: converts the same clip **in all three resolutions** and leaves a sample of each one.

- **Videos**: two lists, one per codec, each with one URL per line (720p, 1080p, 4K). H.264 comes by default with Sintel (Blender, CC BY 3.0) in 720p and 1080p and Big Buck Bunny 4K (CC BY); H.265 brings Big Buck Bunny in 720p and 1080p (test-videos.co.uk) and a 4K HEVC HDR10 mirror from Jellyfin (CC BY-SA). The two codecs behave the same: they download and cut off at 30 s. Only direct `http(s)` are accepted; empty = factory ones.
- **Only a 30 s chunk** is downloaded from each video using `ffmpeg -c copy` (without re-encoding, so it doesn't use CPU): they are ~5, 10 and 35 MB in total and it takes about 25 s the first time. They are saved to `.benchmark/` within the output folder and are not downloaded again.
- **Source codec: two boxes, H.264 and H.265.** Each one launches **three tests** (720p, 1080p and 4K) with the list of videos of its codec, and each sample is labeled with its origin: thus the H.265→destination ratio is measured and not a constant (an already compressed H.265 saves much less than an H.264). Each pass **replaces** the samples from that machine and that profile (no repeat rows are accumulated) and leaves the others intact.
- The 4K clip is 4K at 60 fps, so the estimates for 4K at 24 fps come out a little conservative (longer than actual).
- The output of each test is deleted upon completion; only the measured sample remains.
- Estimates use measurements of the file's closest resolution (720p, 1080p, or 4K), not a single average.
- **Measure each profile separately**, especially if one uses the graphics card and the other uses the processor: the same machine can go at 358 fps with NVENC and 22 fps with SVT-AV1, and both figures are correct. The performance table shows only the chosen machine and profile combination.
- Occupy the machine: If you're converting, the tests are waiting their turn.

## Automatic pause if Jellyfin transcodes <a id="pausa-automatica-jellyfin"></a>

Also valid for **Plex**: with `PLEX_URL` + `PLEX_TOKEN` (or in Settings → Jellyfin / Emby / Plex) `/status/sessions` is consulted and paused the same as with Jellyfin, only if a session truly transcodes (`videoDecision=transcode`; with `JELLYFIN_PAUSE_ON_AUDIO=1`, also `audioDecision=transcode`). Direct play and direct stream do not pause.

And for **Emby**: with `EMBY_URL` + `EMBY_API_KEY` (or in Settings; the key is created in the Emby panel → Advanced → API Keys) `/emby/Sessions` is queried with the same criteria as the Jellyfin API. Emby needs the API: The `/proc` method below only recognizes Jellyfin's `ffmpeg`. At the moment it is only useful for pausing: when replacing an original you are not asked to rescan nor are your "seen" preserved.

You can monitor all three servers at the same time.

For Jellyfin there are two modes, in this order:

1. **Jellyfin API** (recommended, requires `JELLYFIN_URL` + `JELLYFIN_API_KEY` on
   `.env`): Queries `/Sessions` and pauses only if there is a session with `TranscodingInfo` for **video** (`IsVideoDirect=false`) — that is, playback that actually uses CPU. Direct play, remux and audio-only transcodes do not pause the queue (`JELLYFIN_PAUSE_ON_AUDIO=1` to include). The notice says who is watching what. Note: this Jellyfin does not accept `X-Emby-Token` or `?api_key=`; you have to send `Authorization: MediaBrowser Token="<clave>"`.
2. **`/proc`** (no API): Look for a Jellyfin `ffmpeg` with 8+ seconds of life.
   It works without configuring anything, but it is a proxy: it also counts ffmpeg from library scans or thumbnails.

In both cases HandBrake runs with `nice 19` + `ionice idle`, so Jellyfin has priority.

**Valid for all machines.** The server is the only one that consults Jellyfin; it is enough for the server to reach its URL (or, without an API, for it to run on the same host as Jellyfin, because the `/proc` method only sees its own processes). The machines that convert do not have to configure anything: when Jellyfin transcodes, the server marks the job as paused and the agent freezes its HandBrake (`SIGSTOP`) in the next progress report; When finished, it defrosts it. In “return to queue” mode, the agent cancels and the job returns to the queue without losing the slot. While Jellyfin is transcoding no new work is delivered to any machine: it waits for it to finish.

**Pause only one machine.** If Jellyfin, Emby or Plex is running on a different computer than the server (for example, on the same PC as one of the agents), in Settings → Jellyfin / Emby / Plex → *Machines being paused* check only that machine (or use `PAUSE_NODES=nombre-del-agente`). Then only that machine pauses and the rest keep converting; the others don't stop receiving work either. Without any marked, they all pause, as before.

**Manual control:** each job in progress has **Pause / Resume** button. Manual pause uses the same mechanism (`SIGSTOP`), so you don't lose progress either. If Jellyfin is transcoding it does not allow resuming (the notice explains it); As soon as it finishes, it resumes itself. Cancel also works while paused.

## Telegram bot (alerts and commands) <a id="bot-de-telegram"></a>

The bot does two things: **sends notifications** about what is happening and **replies to two commands** in the chat: `/status` (queue status) and `/sustituir` (put the conversions in the place of the original, with selection and confirmation). They are registered on Telegram, so they autocomplete when you type "/".

Each completed conversion shows **two times** on its card: the clock time (from start to finish) and the **effective** time (discounting Jellyfin or manual pauses), with the multiple with respect to the duration of the video:

`⏱ reloj 13 h 05 min · efectivo 11 h 40 min · 6,60× la duración · 1 h 25 min en pausa`

The jobs in progress show how long they have been. The Telegram notice carries the same figures. Conversions prior to this version do not have recorded pauses, so both times coincide there.

Each completed (or failed) conversion sends a message with the savings, the checklist (✓/✗ and the details of each one, just like on the web) and a link to the queue. It goes out through the bot you configure, to the chat you indicate. The bot and chat token are set to **Settings → Notices and history** (the token never returns to the browser) and the bot starts listening when saving, without restarting; `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are also valid in the `.env` as initial value. Right there is **Test Notice**: it sends a test message to validate token and destination, and the text next to it says if the bot is configured or something is missing.

If you have **analyze the quality (SSIM) automatically** activated, when the analysis finishes the same "conversion completed" message is **edited** to add the quality line at the end: `🎚️ Calidad visual (SSIM) 98,71 %`, or `⚠️ Calidad visual (SSIM) 90,00 %, por debajo del umbral 95 %` if it does not reach the minimum of Settings. A second message does not arrive: the one you already had is rewritten, so the notice is not duplicated.

### Command `/status` <a id="comando-status"></a>

Type **`/status`** (or `/estado`, or `/cola`) in the chat and reply with the queue status:

- what it is converting, with its **percentage**, the fps, the machine and the time left;
- how many **waiting** jobs there are, with the name and estimated time of each one (up to 15; if there are more, “…and N more”);
- the **total that remains**, adding what is known. If some work does not have measurements, it still says so instead of inventing the figure;
- if the queue is **paused** (by hand or because Jellyfin is transcoding).

### Command `/sustituir` <a id="comando-sustituir"></a>

To leave the conversions on the original site from your mobile, without opening the website. Type **`/sustituir`** and the list of **finished, verified and unreplaced** jobs appears, **5 at a time**:

- each file is a `⬜ 1. nombre` button (the name appears **only once**, there, not repeated in the text); pressing it marks (`✅`) or unchecks it, and the message is repainted with the count;
- `◀` and `▶` turn the page;
- with something checked **✅ Replace N** appears, which **does not replace yet**: first it shows the exact list of files that will be touched (and those that will be skipped and why) and warns if there is a copy in `_Originales` or if the original is going to be deleted. Only the **✅ button Yes, replacing N** does it, and then they are queued in series and you get the notice for each one.
- **✖ Close** removes the buttons.

The selection lives in the bot's memory (it is lost when restarting the container) and is independent of the one you have on the web.

Only reply to `TELEGRAM_CHAT_ID` chat: a message or button from another chat is ignored. The bot does not open ports, it asks Telegram (`getUpdates`), and when it starts it skips any old unread messages. `/start` and `/ayuda` explain how little there is (and `setMyCommands` leaves the list in Telegram for the autocomplete and menu button; if you just updated, close and open the chat for the chat to refresh).

## Converting on another machine (agent) <a id="convertir-en-otra-maquina"></a>

The server can distribute jobs to other machines that have the library mounted. The agent does not open ports: it requests work every `WORKER_POLL` seconds.

    cp .env.example .env       # set WORKER_SERVER/WORKER_NAME below
    docker compose -f docker-compose.worker.yml up -d --build

If you don't want the code on that machine, just like the server: just the file and the published image.

    curl -O https://raw.githubusercontent.com/SamuelJimenezCampillo/codec-forge/main/docker-compose.worker.image.yml
    mv docker-compose.worker.image.yml docker-compose.yml
    WORKER_SERVER=http://192.168.1.10:8099 WORKER_NAME=mi-pc \
    LIBRARY_PATH=/ruta/a/la/biblioteca OUTPUT_PATH=/ruta/a/convertidos \
    docker compose up -d

The agent image has its **own version** (`WORKER_TAG=1.5.6`, or `latest` by default), independent of that of the app: agent versions are published with `worker-vX.Y.Z` tags and are only built when `worker.py` changes. The agent does not need to be updated with each version of the app.

Agent variables (`docker-compose.worker.yml`):

| Variable | Description |
|---|---|
| `WORKER_SERVER` | Server URL, e.g. `http://192.168.1.10:8099` |
| `WORKER_NAME` | Name visible on the web (by default, the hostname) |
| `WORKER_POLL` | Seconds between polls |
| `LOGS_DIR` | Logs folder inside the container (`/data/logs`) |
| `WORKER_TAG` | Agent image version (`docker-compose.worker.image.yml` only; default `latest`) |

The library and output folder must be mounted **at the same paths as on the server** (`/media` and `/output`), because incoming HandBrake commands use those paths. The agent downloads the effective `presets.json` (GUI + imported) and rewrites that path in the command.

`WORKER_HOST` is used to display the machine name on the web (within the container the hostname is the id). `TZ` adjusts the log time.

On Windows, Docker inside WSL2. Recommended: give **NFS** permission to the PC on the NAS and mount like this (does not depend on credentials or the Windows session):

    mount -t nfs NAS:/volume1/Biblioteca /mnt/biblioteca

Three details that cost time if you don't know:

- The mount goes on a systemd unit with `Before=docker.service` (`Type=oneshot`, `RemainAfterExit=yes`) so that the container already starts with the library mounted.
- **WSL2 turns itself off when running out of sessions**, and with it the worker: a scheduled task is needed at login that keeps a session alive (`wsl.exe -d Ubuntu -u root -e tail -f /dev/null`).
- The agent does not request work if `/media` is empty (avoids marking jobs in error due to an unmounted library).

For GPU profiles (NVENC/QSV) it is necessary to transfer the device to the container (`gpus: all` with NVIDIA, or `/dev/dri` with Intel).

### Multiple conversions at once <a id="varias-a-la-vez"></a>

Each machine can convert several jobs in parallel: **Settings → Conversion → Conversions at the same time**, one number for this server and another per agent (1 to 16; default 1). Each conversion goes with its HandBrake, its progress, its pause and its cancellation, just as if it were alone. With a GPU (QSV, NVENC) or a processor with many cores, it usually compensates 2 or more: each one is a little slower, but they output more per hour. If the machine runs tight, 1 is better.

- **This server** keeps the status of each conversion separately: pausing or canceling one does not affect the others, pausing by Jellyfin/Plex freezes them all, restarting the app reconnects them all, and stopping the container all return to the queue.
- The agents require version 4 or later (up to 8 at a time; 16 from 6): the old ones continue to work, one at a time.
- The measured speeds are per job: with 2 at a time each one comes out slower, and you will see it in the estimates. The electrical cost of each job distributes the machine's consumption among its slots.
- The quality analysis (SSIM) is done with the free machine if it converts from one to one; with several gaps it goes separately (otherwise, with a continuous queue it would never arrive).

### If the server or an agent is restarted <a id="reinicios"></a>

- **Server stops or refreshes** while agents convert: Agents continue. Upon returning, the server waits for signals before giving up anyone, and an agent who finishes a job during the stop insists on delivering the result (up to half an hour) instead of losing it.
- **Agent stops** (`docker stop`, an update): Cuts what it converts, deletes what was halfway done, and returns it to the queue. If it crashes suddenly or stops responding for more than 3 minutes, the server requeues its jobs (they were previously in error).
- **With "request username and password" activated** the agents continue to work: they download the profiles through their own route (`/api/worker/presets`), protected by `WORKER_TOKEN` if there is one. Agent version 6 is required; a previous one cannot download profiles with access activated.
- **Cancel and Pause** reach the agent in about 10 seconds even though HandBrake is not writing progress (the initial analysis, the final multiplexing).

### What encoders each machine has <a id="codificadores-por-maquina"></a>

Each machine says which video encoders its HandBrake offers (those of `HandBrakeCLI --help`: without the card or its driver, QSV, NVENC or VCE do not even appear). With that:

- **Cannot queue** a profile on a machine that does not have its encoder (a QSV profile on a machine without Intel QuickSync) - the notice says which machines do have it. The same when changing the machine of a queued job.
- **When distributing**, a machine does not take a job it cannot do: it stays in a queue with the reason instead of failing on the spot with a HandBrake "error 3".
- If it still fails (a broken driver), the error says which encoder is missing.
- In the **profiler** each encoder indicates which machines it is on, and **Test** warns if this server does not have it instead of trying.

Agents before this version do not report their coders: they are left to try, as before. The list is refreshed every hour (changing cards or drivers does not require a reboot).

## Backup and upgrade <a id="copia-de-seguridad"></a>

The entire state lives in `data/` (the base `library.db` with the scanned library, settings, queue and measurements) and in `presets/` (the profiles you imported). Copy those two folders and that's it; the outputs are on `convertidos/`.

To update: copy `data/`, download the new version and `docker compose up -d --build`. Base migrations apply themselves at boot. If you have conversions in progress, `up -d` cuts them off: wait until the queue is empty or restart the app alone (see “Convert on another machine”).

## Security <a id="seguridad"></a>

By default the app **does not ask for access**: it is designed for a trusted network. In **Settings → Access** you can activate username and password (save the password with PBKDF2 and a signed cookie; the agents are left out so they can continue working). The login allows 5 failures per IP and then waits 5 minutes.

The agents API (`/api/worker/*`) can be closed with a token: set `WORKER_TOKEN` to `.env` (or leave it to `data/worker_token`, which can be changed without recreating the container) and put the same value in each agent (`docker-compose.worker.yml`). Without the `X-Worker-Token` header it responds 401, so no one on the network can terminate a job or falsify a result. If you don't define anything, it works as usual. The agent also rejects any command other than `HandBrakeCLI` on routes of `/media`, `/output`, `/data` or `/tmp`.

Still, to expose it outside your LAN it is better to use a proxy with authentication or a VPN, and do not publish the port directly on the Internet. The `.env` contains the bot's token: do not upload it to the repository (it is already in `.gitignore`).

## Troubleshooting <a id="problemas-frecuentes"></a>

**Agent does not appear or the queue does not move.** See `docker logs codec-forge-worker` on that machine. It is almost always one of these: `/media` is empty or unmounted (the agent does not request work if it does not see the library), `WORKER_SERVER` does not point to the server, or the token does not match the one on the server (the API responds 401 and the agent does not claim anything).

**My HandBrake profiles do not appear.** The `presets.json` in the GUI is mounted on `/presets` in read-only mode. This is usually on `~/.config/ghb/presets.json` (Linux), `%APPDATA%\HandBrake\presets.json` (Windows) or within the Snap/Flatpak profile. After copying it, press **Reload** in Profiles.

**Times and savings say “no data.”** There are no measured conversions yet. Launch the speed test on **Settings → Estimates** (720p, 1080p and 4K per machine) or wait for the first conversion to finish.

**GPU profile does not convert.** Three different failures, in order:

- `could not select device driver "" with capabilities: [[gpu]]`: Docker daemon does not have runtime. `nvidia-ctk runtime configure --runtime=docker` and restart docker (once).
- `Cannot load libnvidia-encode.so.1`: The container sees the card (`nvidia-smi` works) but not the NVENC library. In **WSL** it lives on `/usr/lib/wsl/lib`: mount it and point `LD_LIBRARY_PATH` there (see "With GPU").
- `Unable to parse option value "main"`: AV1's NVENC profile carries `VideoProfile` other than `auto`. The GUI ones are already good; a handmade one, edit it.
- `work result = 3` on a machine without that GPU: the NVENC/QSV profile only runs on a machine with that card and, in Docker, with the passed device.

**The conversion weighs more than the original.** The profile does not fit that content: a very low CRF in already compressed material can grow. Look at the profile's measured ratio in the performance table and upload the CRF.

**Jellyfin does not see the changes or cannot write.** The library has to be mounted in the **same path** on the server and in the agents (`/media`), and the generated files come out with the owner of `FILE_UID`/`FILE_GID`: if your user is not 1000, define them with `id -u` and `id -g`.

**Permissions error replacing original.** Library folder is mounted to `/library` writable; checks that the mount is not `:ro` and that the container user can write there.

**It refuses to replace: “/library/_Originales is not mounted”.** You have mounted only subfolders of the library and the copy of the original would be lost when the container is recreated. Add `/path/to/originals:/library/_Originales` to the volumes.

**The app does not start and `docker logs` does not say anything.** When it starts, it prints a line with the Python version; if it doesn't appear, the container is dropping early (look at `docker logs` without filters and that `./data` exists and is writable).

**401 in the agents API.** You have a token on the server (`WORKER_TOKEN` or `data/worker_token`) and not on the agent, or with another value. Put the same in both and restart the agent.

**Notices from Telegram do not arrive.** The bot must have received a `/start` from that chat; checks `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` and uses **Test notice** in **Settings → Notices and history** to discard.

**On Windows, the agent stops itself.** WSL2 shuts down the virtual machine when it runs out of sessions: the task that keeps one alive is needed (see "Convert to another machine").

## Tests <a id="pruebas"></a>

```sh
./tests/run.sh
```

They don't touch your library or convert anything: they create a database, profiles and fake video files in a temporary directory. They cover settings, access control, estimates (per machine, profile, resolution and source codec, with clock and partial saving included), profile editing and validation, queuing (order, move, change machine, cancel), closing jobs (finished / test / canceled / failed), dequeue with dequeue of its conversion, speed tests per codec, replacing the original with its undo, API filters, the agent and the bot's `/status` command (text, escape, pause, external chat) and the quality of the end notification (line, threshold, message editing and checklist) and the flow of `/sustituir` (pagination of 5, dialing, confirmation with the list and external chat), the profile assistant from the Library (resolution of similarities, selection of more than 500 files, VideoToolbox sign and complete API). Right now there are **655 tests**. The CI passes them without root and without `/data`: everything they write goes to a temporary folder. On each push, GitHub Actions executes them and publishes the coverage. The `main` branch is protected: it is only entered by pull request and with the `tests` check in green (it cannot be merged with failing tests).

## License <a id="licencia"></a>

MIT. See `LICENSE`.

## Notes <a id="notas"></a>

- Scanning and navigation use `/media` mounted `:ro`. The only writing possible to the library is the approved replacement (`/library`), which leaves a copy in `_Originales` if you have "save originals" activated.
- `.iso` (Blu-ray images) are excluded: ffprobe cannot read them.
- Files without a video track come out as "No video track."
- The generated and replaced files are created by the container as root: it leaves them with the owner of `FILE_UID`/`FILE_GID` (by default 1000:1000). If your user is not 1000—on a NAS it usually isn't—define them with `id -u`/`id -g` or Jellyfin may not be able to write next to them.
- The first time there are no measurements, so the times and savings come out as "without data": they fill themselves with the first conversion or by launching the speed test in **Settings → Estimates** (720p, 1080p and 4K per machine).
- The default language is that of the browser; It can be set to Spanish or English in **Settings → Language**, or return to “Automatic”.
- The manual rescan (button) only analyzes new or modified files (compares size + mtime). To reprocess everything, `POST /api/scan?force=true`.
