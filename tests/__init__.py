"""Prepara un entorno desechable ANTES de importar la app en los tests."""
import json
import os
import tempfile

D = tempfile.mkdtemp(prefix="codec-forge-test-")
LIB = os.path.join(D, "media")
OUT = os.path.join(D, "out")
os.makedirs(os.path.join(LIB, "Peliculas"), exist_ok=True)
os.makedirs(OUT, exist_ok=True)

PRESETS = os.path.join(D, "presets.json")
with open(PRESETS, "w", encoding="utf-8") as fh:
    json.dump({"PresetList": [
        {"PresetName": "AV1 Prueba", "VideoEncoder": "svt_av1", "VideoQualitySlider": 30,
         "FileFormat": "av_mkv", "AudioLanguageList": ["spa"]},
        {"PresetName": "H265 Prueba", "VideoEncoder": "x265", "VideoQualitySlider": 24,
         "FileFormat": "av_mkv", "AudioLanguageList": ["spa"]},
    ]}, fh)

os.environ.update({
    "DB_PATH": os.path.join(D, "library.db"),
    "LIBRARY_ROOT": LIB,
    "LIBRARY_RW": LIB,
    "OUTPUT_ROOT": OUT,
    "PRESETS_FILE": PRESETS,
    "PRESETS_IMPORT_FILE": os.path.join(D, "import.json"),
    "PRESETS_MERGED_FILE": os.path.join(D, "merged.json"),
    "TELEGRAM_BOT_TOKEN": "",
    "TELEGRAM_CHAT_ID": "",
    "JELLYFIN_URL": "",
    "JELLYFIN_API_KEY": "",
    "SCAN_ON_START": "0",
    "CF_NO_WORKER": "1",        # las pruebas no lanzan HandBrake
    # todo lo que la app escribe va a la carpeta temporal: en la CI no hay
    # /data (y no se es root), así que una prueba que escribiera ahí pasaba en
    # un contenedor y fallaba en GitHub
    "LOGS_DIR": os.path.join(D, "logs"),
    "STOP_FLAG": os.path.join(D, "stop-app"),
})
