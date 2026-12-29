import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", "/data/library.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    path        TEXT PRIMARY KEY,
    dir         TEXT NOT NULL,
    name        TEXT NOT NULL,
    ext         TEXT,
    size        INTEGER,
    mtime       REAL,
    ctime       REAL,
    duration    REAL,
    bitrate     INTEGER,
    container   TEXT,
    vcodec      TEXT,
    vcodec_raw  TEXT,
    vprofile    TEXT,
    pix_fmt     TEXT,
    bit_depth   INTEGER,
    width       INTEGER,
    height      INTEGER,
    hdr         TEXT,
    fps         REAL,
    acodecs     TEXT,
    acount      INTEGER,
    audios      TEXT,       -- pistas de audio con idioma/codec/canales/bitrate (JSON)
    subs        TEXT,       -- pistas de subtítulo con idioma/codec/forzada (JSON)
    probe_ok    INTEGER DEFAULT 0,
    probe_error TEXT,
    scanned_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_files_dir    ON files(dir);
CREATE INDEX IF NOT EXISTS idx_files_vcodec ON files(vcodec);
CREATE INDEX IF NOT EXISTS idx_files_name   ON files(name);

CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    path        TEXT NOT NULL,
    rel         TEXT NOT NULL,
    name        TEXT NOT NULL,
    size        INTEGER,
    preset      TEXT,
    preset_full TEXT,
    out_path    TEXT,
    out_size    INTEGER,
    status      TEXT DEFAULT 'queued',
    progress    REAL DEFAULT 0,
    fps         REAL,
    eta         INTEGER,
    message     TEXT,
    log         TEXT,
    created     REAL,
    started     REAL,
    finished    REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

-- Muestras de conversiones terminadas: sobreviven al borrado del historial y
-- permiten estimar por perfil y por codec de destino.
CREATE TABLE IF NOT EXISTS stats (
    job_id      INTEGER PRIMARY KEY,
    preset_full TEXT,
    preset_name TEXT,
    src         TEXT,
    target      TEXT,
    in_size     INTEGER,
    out_size    INTEGER,
    duration    REAL,
    seconds     REAL,
    finished    REAL
);

-- Sesiones de «afinar perfil»: buscan el RF que da un SSIM objetivo.
CREATE TABLE IF NOT EXISTS tunes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    preset_full TEXT,
    preset_name TEXT,
    path        TEXT,
    name        TEXT,
    worker      TEXT,
    target      REAL,
    margin      REAL,
    quality     REAL,       -- RF en la iteración actual
    iteration   INTEGER DEFAULT 0,
    status      TEXT DEFAULT 'running',   -- running | done | failed | canceled
    ssim        REAL,       -- mejor/media SSIM final
    result_full TEXT,       -- perfil resultante (puede ser una copia editada)
    result_name TEXT,
    result_quality REAL,
    message     TEXT,
    history     TEXT,       -- JSON: [{quality, ssim, parts:[...]}]
    clips       TEXT,       -- JSON: [{at, src, duration}]
    result_preset_name TEXT,  -- si se afina guardando en una copia con otro nombre
    created     REAL,
    finished    REAL
);

CREATE TABLE IF NOT EXISTS workers (
    name       TEXT PRIMARY KEY,
    host       TEXT,
    last_seen  REAL,
    version    TEXT,
    note       TEXT
);
"""

# columnas añadidas después de la v1 (migración suave)
MIGRATIONS = [
    ("jobs", "verify", "TEXT"),
    ("jobs", "verify_ok", "INTEGER"),
    ("jobs", "ssim", "REAL"),
    ("jobs", "ssim_at", "REAL"),
    # SSIM medido en cada tramo, en JSON: [{"i", "t", "dur", "ssim"}]
    ("jobs", "ssim_frags", "TEXT DEFAULT ''"),
    ("jobs", "replaced", "INTEGER"),
    ("stats", "worker", "TEXT"),
    ("jobs", "kind", "TEXT"),
    ("jobs", "priority", "INTEGER"),
    ("stats", "width", "INTEGER"),
    ("stats", "height", "INTEGER"),
    ("stats", "fps", "REAL"),
    ("jobs", "replaced_at", "REAL"),
    ("jobs", "duration", "REAL"),
    ("jobs", "paused_sec", "REAL"),
    ("jobs", "pid", "INTEGER"),
    ("jobs", "pause_requested", "INTEGER DEFAULT 0"),
    ("jobs", "worker", "TEXT"),
    ("jobs", "claimed_at", "REAL"),
    ("jobs", "cmd", "TEXT"),
    ("jobs", "cancel_requested", "INTEGER"),
    ("stats", "label", "TEXT"),
    ("stats", "in_width", "INTEGER"),
    ("stats", "in_height", "INTEGER"),
    ("jobs", "ssim_requested", "INTEGER"),
    # pausa por Jellyfin en máquinas remotas: el servidor escribe la bandera y
    # el agente congela su HandBrake al verla en el reporte de progreso
    ("jobs", "pause_manual", "INTEGER DEFAULT 0"),
    ("jobs", "pause_auto", "INTEGER DEFAULT 0"),
    ("jobs", "pause_since", "REAL"),
    ("jobs", "requeue_after_jf", "INTEGER DEFAULT 0"),
    # id del mensaje de Telegram del aviso de fin, para editarlo y añadir el
    # SSIM cuando termina el análisis
    ("jobs", "tg_msg_id", "INTEGER"),
    # codificadores de vídeo que ofrece el HandBrake de cada máquina (JSON)
    ("workers", "encoders", "TEXT"),
    ("jobs", "interrupted", "INTEGER"),
    ("jobs", "backup_path", "TEXT"),
    # nombre (sin extensión) que el usuario dio a la conversión desde la cola:
    # al sustituir, el fichero definitivo de la biblioteca se llama así
    ("jobs", "out_name", "TEXT"),
    # pistas elegidas a mano al encolar (JSON): mandan sobre las del perfil
    ("jobs", "track_sel", "TEXT"),
    ("jobs", "finish_rc", "INTEGER"),
    # prueba de conversión: montaje de 3 fragmentos de 20 s que se codifica y de dónde se sacó
    ("jobs", "test_src", "TEXT"),
    ("jobs", "test_at", "REAL"),
    # prueba hija con el fragmento de 10 s de más movimiento (SSIM aparte)
    ("jobs", "parent_test", "INTEGER DEFAULT 0"),
    # conversión pausada automáticamente mientras se ejecuta una prueba
    ("jobs", "pause_test", "INTEGER DEFAULT 0"),
    # autosustitución pendiente de conocer el SSIM de una conversión terminada
    ("jobs", "auto_replace_pending", "INTEGER DEFAULT 0"),
    # afinado de perfil: trabajo de prueba que pertenece a una sesión y el RF
    # con el que se lanzó (sustituye al del perfil solo en ese trabajo)
    ("jobs", "tune_id", "INTEGER"),
    ("jobs", "tune_q", "REAL"),
    ("jobs", "tune_part", "INTEGER"),
    ("jobs", "tune_iter", "INTEGER"),
    # prueba independiente que valida el RF antes de guardarlo en el perfil
    ("jobs", "verify_tune", "INTEGER"),
    ("tunes", "verify_job", "INTEGER"),
    ("tunes", "result_preset_name", "TEXT"),
    ("jobs", "est_size", "INTEGER"),
    ("jobs", "est_seconds", "REAL"),
    # pistas completas de audio/subtítulos de la biblioteca (JSON)
    ("files", "audios", "TEXT"),
    ("files", "subs", "TEXT"),
    # orden de los campos según ffprobe (progressive, tt, bb, tb, bt; vacío si
    # no lo dice). NULL = fila anterior a la columna: se mira cuando hace falta
    ("files", "field_order", "TEXT"),
]


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = connect()
    conn.executescript(SCHEMA)
    for table, col, typ in MIGRATIONS:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
    conn.commit()
    conn.close()


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT v FROM meta WHERE k = ?", (key,)).fetchone()
    return row["v"] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(k, v) VALUES(?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v",
        (key, str(value)),
    )
