# Cambios

## 1.0.0 — 2026-12-10

Primera versión publicada. Todo lo que hay debajo es lo que entra en la 1.0.

### Biblioteca y escaneo

- Escaneo de una carpeta de vídeo con ffprobe: codec, resolución, bits, HDR,
  audio, tamaño y fecha. Guarda el resultado en SQLite y solo reprocesa los
  ficheros nuevos o modificados (tamaño + fecha).
- Navegación por carpetas con migas de pan, filtro por codec, orden por
  columnas, subcarpetas y exportación a CSV.
- Escaneo periódico configurable y escaneo al arrancar. Los `.iso` se excluyen.

### Conversión con HandBrake

- Conversión a AV1 o H.265 con los perfiles de la GUI de HandBrake, importados
  en solo lectura (`presets.json`) y ampliables desde la web.
- Idiomas de audio preferidos con tres comportamientos si no hay pista en esos
  idiomas (todas, solo la primera o ninguna) y preferencia por la pista ligera.
- Salida verificada tras cada trabajo: fichero, ffprobe, pista de vídeo, codec
  esperado, duración, audio, decodificación y marcas de tiempo.

### Cola

- Trabajos de uno en uno, con progreso real, velocidad, ETA y tiempo efectivo.
- Reordenar arriba/abajo y cambiar de máquina mientras el trabajo espera.
- Selección múltiple, cancelar, pausar y quitar de la cola (sin tocar la
  biblioteca). Retención automática de los terminados.

### Sustituir el original

- Sustitución con confirmación explícita, progreso real y deshacer.
- Por defecto el original se guarda en `_Originales`; opción de borrarlo.
- Al terminar, los ficheros quedan con el dueño de `FILE_UID`/`FILE_GID`.

### Calidad

- Análisis SSIM (primeros 60 s) del original contra la conversión, hecho por la
  máquina que convirtió y en cuanto queda libre.
- SSIM automático al terminar cada conversión, con umbral configurable.

### Estimaciones

- Tiempo y tamaño estimados por máquina, perfil y resolución, a partir de las
  conversiones ya medidas (no de tablas fijas).
- Modelo por píxeles: un 4K no se estima como un 1080p.
- Prueba de velocidad en 720p, 1080p y 4K por máquina, con clips descargables y
  vídeo de muestra configurable.
- Tabla «Rendimiento medido» con resolución de entrada y salida (los perfiles
  recortan bandas negras) y la frase «sin datos» cuando no hay medidas.

### Varias máquinas

- Agentes en contenedor para convertir en otros equipos (Linux, WSL2 en
  Windows, NAS). El agente se descarga el `presets.json` efectivo y no pide
  trabajo si la biblioteca no está montada.
- Avisos por Telegram de terminados, errores, sustituciones y de máquinas que
  se caen o vuelven (cada uno se puede apagar).

### Ajustes e idiomas

- Página de Ajustes en la web: idioma (automático, español o inglés), tema,
  audio, perfil por defecto, escaneo, Jellyfin, SSIM, retención, avisos y acceso.
- Interfaz en español e inglés; por defecto, el idioma del navegador.

### Seguridad

- Acceso opcional con usuario y contraseña (PBKDF2 + cookie firmada), con
  5 intentos fallidos por IP y espera de 5 minutos.
- Token opcional para los agentes (`WORKER_TOKEN` o `data/worker_token`): sin la
  cabecera, la API de los agentes responde 401.
- El agente solo ejecuta `HandBrakeCLI` sobre rutas de `/media`, `/output`,
  `/data` o `/tmp`.
- SQL siempre parametrizado, rutas relativas validadas y todo el HTML escapado.

### Docker y despliegue

- Arranque rápido con `docker-compose.quickstart.yml` (biblioteca, salida,
  presets y datos en cuatro carpetas) y agente con
  `docker-compose.worker.yml`.
- Reiniciar la app no interrumpe la conversión en curso: HandBrake se lanza en
  su propia sesión y la app se reengancha al arrancar.
- Migraciones automáticas de la base de datos.

### Pruebas

- 86 pruebas (`./tests/run.sh`) y CI en GitHub Actions en cada push.
