# Cambios

<!-- En cada versión, la cita (>) de debajo del título es el resumen que sale
     en el cartel al actualizar; las viñetas de después son el detalle completo
     que se ve en este fichero. -->

## Sin publicar

> - **Vídeos en Safari**: ya no se quedan en negro, y se ve cómo va la copia o por qué falla.
> - **Pruebas sin esperar**: de serie pausan la conversión en marcha; si ya tenías ajustes guardados, actívalo con «Ajustes de pruebas».
> - **Cancelar pruebas**: también las que aún se están preparando.
> - **Pausar cola**: para también las pruebas y se avisa en su pestaña.
> - **Móvil**: se ven todos los botones al seleccionar trabajos.

- **Vídeos en negro en Safari** (Cola y Prueba): el servidor solo guardaba 3 copias
  MP4 y la pestaña Prueba las pedía todas a la vez, así que se borraban unas a otras
  antes de verlas. Ahora se guardan hasta 2 GB, cada una se prepara al pulsar
  **▶ Ver vídeo** y no se borra la que se está viendo. Encima del vídeo se dice
  siempre qué pasa: el porcentaje y lo que queda mientras se prepara, si está
  cargando, o por qué ha fallado, con **Reintentar**. Mientras se prepara, la
  conversión de este servidor se congela y sigue sola al acabar.
- **Cancelar pruebas antes de que empiecen**: al pedir muchas, las que aún se están
  preparando no se podían marcar ni cancelar, y al recargar ni se veían. Ahora salen
  en la lista desde el principio, «Seleccionar todo» las incluye y siguen marcadas
  cuando pasan a la cola.
- **Las pruebas van siempre antes que la cola**, también si has subido un trabajo al
  principio, y se hacen aunque hayas pausado a mano la conversión en marcha (que
  sigue en pausa al terminar). **Pausar cola** las para también: las que están en
  cola dicen que esperan por eso, y la pestaña Prueba enseña el aviso de la pausa.
- **«tarea 1/1» fuera del progreso**: la tarea de HandBrake solo se enseña cuando
  hay más de una (conversiones en dos pasadas).
- **Las pruebas no esperan a la conversión en marcha**: de serie, la pausan, se
  hacen y la reanudan, y no empieza otra mientras tanto. Se cambia en Ajustes →
  Conversión.
  - ⚠️ **Al actualizar** se respetan los ajustes guardados: si alguna vez guardaste
    Ajustes, marca «Poder ejecutar pruebas mientras codificas» y «Pausar la
    conversión actual mientras se ejecuta una prueba».
  - La pestaña Prueba lleva un botón **Ajustes de pruebas** que abre esas dos
    casillas, y si una prueba está esperando por tenerlas desmarcadas, lo dice.
- **«Se reanuda sola» en una pausa a mano**: el aviso de la Cola lo decía aunque la
  pausa la hubieras puesto tú. Ahora solo sale si se va a reanudar sola (Jellyfin,
  Emby, Plex o una prueba). `/status` del bot también dice que la cola está en
  pausa a mano.
- **Botones que faltaban en el móvil**: al seleccionar trabajos en la Cola o en
  Prueba, las acciones que no cabían quedaban fuera de la pantalla; ahora se ven
  todas en dos columnas. El menú «⋯» de cada tarjeta ya no se sale por la izquierda.

## 1.7.1 — 2026-12-30

> - **Copias de `_Originales`**: ahora pueden caducar por días, pero por defecto no (`0`).
> - **SSIM**: arreglado en `.mpg`, `.ts` y vídeos entrelazados; actualiza también los agentes.
> - **Entrelazados**: se desentrelazan solos si el perfil no trae filtro.
> - **Cola**: filtros Sin sustituir / Sustituidos, extensión real, botón Renombrar y pruebas seguidas.
> - **Novedades al actualizar**: este cartel con el resumen de cada versión.

- **Novedades al actualizar**: al actualizar, un cartel enseña lo nuevo de
  cada versión y lo ya visto no vuelve a salir.
- **Copias de `_Originales` ahora pueden caducar**: por defecto no caducan
  (`0`): se guardan siempre. Si quieres que caduquen, pon días en Ajustes →
  Conversión → «Borrar esas copias a los (días)». Al lado, **Borrar copias ahora**
  las borra todas al momento, con confirmación. Borrada la copia, esa sustitución
  ya no se puede deshacer.
  - No se borra la copia si la conversión ya no está en la biblioteca, ni ningún
    fichero de `_Originales` que no sea la copia de un trabajo de la Cola.
- **SSIM desalineado**: en originales `.mpg` y `.ts` (su reloj no empieza en cero)
  se comparaban fotogramas distintos, y en cualquier otro el redondeo de tiempos
  del MKV podía coger el fotograma anterior: la calidad salía más baja de lo real
  (en las pruebas, 91,9 % en vez de 99,9 %). Lo ya medido no se recalcula solo:
  vuelve a analizar su calidad, y repite los perfiles afinados con esa medida.
- **Los vídeos entrelazados se desentrelazan solos** (1080i, DVD, `.mpg`…): si el
  original está marcado como entrelazado y el perfil no lleva filtro, se añade
  Decomb con detección solo a esa conversión, y se dice antes de encolar y en el
  mensaje del trabajo. Si el perfil ya lleva Decomb, Yadif o Bwdif, manda el
  perfil. Lo ya escaneado se completa solo, sin reescanear la biblioteca.
- **SSIM de vídeos entrelazados**: se mide también contra el original
  desentrelazado y vale el mayor. Antes, una conversión bien desentrelazada
  perdía varios puntos y podía no pasar los umbrales. Hay que **actualizar también
  los agentes** (`worker.py`) para que lo midan igual.
- **Filtros en la Cola**: **Sin sustituir** (terminados cuyo original sigue en su
  sitio) y **Sustituidos**.
- **Extensión en la Cola**: cuando la conversión sale con otra extensión
  («Peli.mpg» → «Peli.mkv»), la tarjeta, el reproductor y el aviso de Telegram
  enseñan el nombre del fichero nuevo; antes seguían con el del original.
- **Renombrar más a mano**: cada trabajo de la Cola lleva un botón **Renombrar**
  junto al nombre (el doble toque sigue valiendo) y ya no hay que esperar a que
  termine: en cola o convirtiéndose se apunta el nombre y se le pone al fichero
  al acabar.
- **Varias pruebas seguidas**: se puede lanzar otra prueba de conversión mientras
  la anterior prepara sus fragmentos. El botón ya no se bloquea y lo que se marque
  entretanto no se pierde; los fragmentos se cortan de uno en uno.

## 1.7.0 — 2026-12-28

> - **Sustituir sin `_Originales` montada**: ya no se sustituye y se explica qué montar.
> - **Permisos al sustituir y renombrar**: hereda los del original; arreglado el `000` con ACL.
> - **Ajustes, Telegram y pruebas**: arreglos menores.

- **Sustituir sin `_Originales` montada**: si «Guardar copia del original» está
  activado y `/library/_Originales` no está en ningún volumen (pasa al montar
  solo subcarpetas de la biblioteca), la copia quedaba dentro del contenedor y
  se perdía al recrearlo. Ahora no se sustituye (web, lote, Telegram ni
  automático) y se explica qué montar.
- **Permisos al sustituir**: cuando la salida y la biblioteca están en montajes
  distintos, la conversión se quedaba con los permisos de la carpeta de salida.
  Si esa carpeta usa ACL (Synology), el fichero podía acabar en la biblioteca
  con permisos `000` y Plex o Jellyfin no lo veían. Ahora hereda los del original
  y nunca se copia un modo ilegible, tampoco al deshacer.
- **Permisos también al renombrar**: la herencia de permisos del original se
  aplica igual cuando la salida y la biblioteca están en el mismo sistema de
  ficheros y la conversión se mueve en vez de copiarse. Si ni el original ni la
  salida enseñan permisos útiles (ACL), queda en `0644` en vez de `000`; un
  `chmod` fallido se anota en el log sin tumbar la sustitución.
- **Ajustes y Telegram**: guardar los ajustes devuelve ya el aviso de
  `_Originales`, así el recuadro de Ajustes se refresca sin recargar; en
  Telegram el texto no manda pulsar «Sustituir» cuando ese botón está oculto.
- **Pruebas**: la del SSIM que quedaba entre trabajos ya no lanza el hilo de
  tramos en segundo plano (hacía la suite intermitente con carga).

## 1.6.4 — 2026-12-26

- **Sistema de diseño**: tokens centralizados de color, tipografía, espaciado,
  radios, sombras y capas en `static/style.css` (los once temas solo cambian
  variables) y documento de referencia `DESIGN.md`. Los componentes pasan a usar
  roles semánticos (`--on-accent`, `--border-soft`, `--violet`, `--shadow`,
  `--scrim`) en lugar de colores sueltos.
- **Móvil y tableta**: cero desbordamiento horizontal en las siete vistas a
  390, 768 y 1440 px (antes la página medía hasta 662 px en móvil). La tabla de
  Pendientes oculta columnas secundarias en pantallas estrechas, la cabecera se
  reparte en dos filas en tableta y la barra de selección ya no tapa la lista.
- **Accesibilidad**: foco visible, contraste medido en tema oscuro y claro
  (≥4.5 en texto normal en todos los temas claros)
  e iconos de control por máscara SVG en vez de emoji.
- **Auditoría visual** reutilizable: `scripts/design_audit.py` recorre las siete
  vistas en tres anchos por CDP, guarda capturas y `auditoria.json`, y avisa de
  desbordes; `SKILL.md` resume el flujo para futuros cambios de interfaz.
- **Documentación**: capturas nuevas de las siete vistas, sin datos reales, cada
  una junto a su explicación, y README completo en inglés (`README.en.md`) con
  enlace entre ambos idiomas.

## 1.6.3 — 2026-12-24

- **Seguridad (revisión independiente)**: cambiar la URL de un cliente torrent
  borra su contraseña guardada si no se vuelve a escribir, para que no se pueda
  mandar a otro host; las URLs con usuario o contraseña dentro se rechazan y no
  se enseñan en Ajustes; no se siguen redirecciones al consultar a los clientes
  (evita reenviar credenciales); las rutas que llegan del cliente no pueden salir
  de la biblioteca.
- **Caché**: un solo hilo de refresco a la vez (antes, con dos clientes lentos,
  cada petición lanzaba el suyo) y la foto en memoria se sustituye de una vez.
- **Ordenar por Compartido sin clientes configurados** pagina en SQL en vez de
  leer la tabla entera.
- Límite de 2000 rutas por petición en `/api/seed/check`.
- La migración de ajustes antiguos cubre también Transmission.

## 1.6.2 — 2026-12-24

- **Tiempo compartido en torrents**: conecta Codec Forge con qBittorrent,
  Transmission o **los dos a la vez** (solo lectura: consulta su API web) y la
  Biblioteca enseña cuánto lleva compartiendo cada fichero en una columna
  **Compartido**, ordenable. Lo que va dentro de una carpeta compartida cuenta
  con el tiempo de su torrent; si un fichero está en los dos clientes se toma el
  tiempo menor.
- **Aviso al convertir o sustituir**: si alguno de los ficheros aún no llega al
  mínimo de días compartiendo (7 por defecto, configurable; 0 = no avisar), se
  pide confirmación antes de encolarlo, con la lista de los que no llegan.
- **Ajustes → Torrents**: un bloque por cliente (URL, usuario, contraseña y la
  ruta con la que ve la biblioteca, `/biblioteca` → `/media`) y botón **Probar
  conexión** que dice el resultado de cada uno. Las contraseñas no salen al
  navegador. Si un cliente no responde, la Biblioteca sigue funcionando con los
  datos del otro.

## 1.6.1 — 2026-12-24

- **Seguridad**: `GET /api/settings` devolvía en `defaults` las claves de API que
  llegan por entorno (`JELLYFIN_API_KEY`, `EMBY_API_KEY`, `PLEX_TOKEN`), además
  del token de Telegram y los de acceso. Ahora los defaults salen siempre con
  los secretos vacíos. Prueba nueva que lo cubre para cualquier campo con pinta
  de clave, token, contraseña o secreto.
- Traducción al inglés de «pausado por ti (X también transcodifica)»: ya no
  muestra `undefined`.

## 1.6.0 — 2026-12-24

- **Inicio**: nueva pestaña con lo ya conseguido (espacio liberado, tiempo de
  conversión y luz), la cola de un vistazo y un aviso vivo de lo que se está
  convirtiendo —incluido si está **en pausa y por qué** (Jellyfin, Emby, Plex,
  pausa manual o prueba)—. Se refresca cada 5 s mientras convierte.
- **Originales movidos**: Inicio avisa de los trabajos en espera cuyo original
  ya no está, propone la ruta nueva (solo dentro de la biblioteca) y deja
  repuntarlos; los errores y cancelados se reencolan.
- **ETA de la cola**: tiempo total restante y hora estimada de fin en Inicio y
  en la cabecera de Cola, calculados en servidor sobre la cola entera.
- **Carpetas en dos filas**: la rejilla de carpetas muestra como mucho dos
  filas, con botón para desplegar/plegar encima y enlace directo `?v=lib`.
- **Emby** (PR #35 de @dgongut): la pausa automática y los avisos funcionan
  también con Emby; Jellyfin, Emby y Plex se consultan a la vez para decidir
  la pausa.
- **Pruebas en bloque** (PR #35 de @dgongut): buscar, cargar más, filtrar por
  resultado, repetir, mover de puesto, cambiar de máquina, cancelar, borrar y
  convertir completamente varias pruebas a la vez, con aviso por Telegram que
  cuenta solo las esperas del propio hilo.
- Pruebas: 586 en total.

## 1.5.9 — 2026-12-21

- **Afinado que no engorda** (PR #33 de @dgongut, con los arreglos de la
  revisión): se para si al bajar el RF el trozo ya ocupa más que el original o
  si el SSIM deja de subir; guarda el mejor RF que no engorda y lanza su prueba
  final, y si ninguno cabe no toca el perfil y lo dice. El porcentaje de tamaño
  del historial sale en rojo a partir de 101 % (servidor y web redondean igual)
  y con la burbuja de ayuda de la casa en vez del `title` nativo.
- **Los vídeos de las pruebas se ven en Safari**: si el navegador no abre MKV se
  prepara la misma copia MP4 que en el visor de trabajos (AAC estéreo solo para
  la vista previa) y, si el códec es AV1 y el navegador no lo reproduce, se
  avisa en vez de dejar el vídeo en negro. La copia es ahora una sola función
  para trabajos y pruebas.
- **Aviso de HDR / Dolby Vision al encolar**: si el perfil elegido va a perder
  el HDR (encoder de 8 bits) o el Dolby Vision, se avisa en el panel antes de
  encolar; con Dolby Vision perfil 5 avisa además de los colores verdes y
  morados.
- Pruebas: 535 en total.

## 1.5.8 — 2026-12-19

- **Atrás/Adelante con filtros en la URL** (PR #31 de @incari, con los arreglos
  de la revisión): Biblioteca, Pendientes y Cola recuerdan vista, carpeta y
  filtros al navegar en el historial; al volver se reconstruye la vista, se
  recarga Pendientes si cambia la carpeta o cualquier filtro (formato, alcance,
  perfil, máquina, ocultar convertidos) y los controles (desplegable de
  formato, botones de alcance, perfil) reflejan el estado.
- **Afinados visibles en Perfiles**: se ven todas las sesiones en marcha o,
  si no hay ninguna, la última terminada, con botón fijo arriba a la derecha
  (Ocultar ✕ / Cancelar).
- **Afinador con combobox**: el vídeo se busca en directo al escribir, sin
  Enter ni botón Buscar. «Guardar en copia duplicada» deja el resultado en un
  perfil nuevo con el nombre pedido, sin tocar el original.
- **Borrar perfiles con aviso y lista**: antes de borrar o quitar un perfil se
  consultan los trabajos en cola o en marcha y se enseñan sus nombres, estado
  y máquina; al confirmar se cancelan. Los remotos en marcha se marcan para
  parar y cierran por el camino normal, sin dejar salidas parciales huérfanas.
  Nuevo `GET /api/presets/usage` (incluye `nombres`).
- Pruebas: 528 en total.

## 1.5.7 — 2026-12-17

- **«Nuevo perfil…» en la Biblioteca** (PR #28 de @dgongut, con los arreglos de
  la revisión): con ficheros marcados, un asistente mira lo seleccionado
  (resoluciones, códecs, audio y tamaño) y propone un perfil. Si ya hay uno que
  sirve lo enseña primero (**Solo elegirlo** / **Usar y convertir**); si no,
  se elige cuánto ahorrar (**Máxima calidad 99 %**, **Equilibrado 98 %**
  recomendado, **Máximo ahorro 96 %**) y el formato (**AV1** u **H.265**), con
  estimación de tamaño y tiempo si hay medidas. **Más opciones** deja fijar
  máquina, codificador (10 bits si existe), resolución máxima, audio (copiar u
  Opus estéreo), CRF, nombre y **Afinar el CRF** con barra de progreso que
  nunca retrocede. **Crear y convertir** encola la conversión; **Solo crear**
  guarda el perfil en **Importados**. El afinado sigue en segundo plano si se
  cierra el diálogo, refresca los perfiles y avisa al terminar con el RF nuevo.
- **Arreglos de la revisión**:
  - Los perfiles parecidos comparan la resolución de salida real (tope del
    perfil o la del original): con «Mantener» ya no se ofrece uno que recorte.
  - El diálogo coge el foco al abrir, Escape cierra desde cualquier control y
    el foco vuelve a donde estaba; el botón de cerrar lleva `aria-label`
    traducido.
  - `create()` exige calidad numérica dentro del rango del codificador (un RF
    vacío ya no guarda en silencio el del perfil base); «Solo crear» se
    deshabilita mientras carga la propuesta y sin codificador disponible.
  - La estimación sin medidas del codificador escala por RF con el valor
    típico (los tres objetivos ya no dan el mismo tamaño).
  - Ficheros en la raíz de la biblioteca ya no generan nombre de carpeta.
  - Pruebas del asistente de 12 a 18 (524 en total) y apartado en el README.

## 1.5.6 — 2026-12-16

- **«Ver vídeo» en Safari** (PR #23 de dgongut): Safari no abre MKV, así que
  cuando el navegador no puede con el fichero el servidor prepara una vez una
  copia MP4 con el vídeo tal cual (HEVC con etiqueta `hvc1`) y el audio en AAC
  estéreo, servida con Range y con porcentaje mientras se prepara. Se cambia de
  pista con las pistas de audio del navegador. Si el AV1 no lo puede decodificar
  el equipo, lo dice en vez de quedarse en negro. El aviso del reproductor
  aclara que el audio de la vista previa no es el final. Las copias viven en
  `/data/preview`, máximo 3, caducan a las 12 h y se borran al quitar, sustituir
  o deshacer el trabajo y al arrancar.
- **Borrar todas las pruebas**: botón en la pestaña Prueba, a la derecha del
  título, con confirmación; borra de una vez las terminadas, con error o
  canceladas (vídeos de `Convertidos/pruebas`, trozos y filas) sin tocar las que
  están en marcha ni las del afinado. El recuento del botón y de la confirmación
  viene del servidor (`GET /api/tests` añade `clearable` y `running`), no de la
  lista (limitada a 50), así que no se queda corto con muchas pruebas.
- **Arreglos de revisión**: se olvida el estado de las copias MP4 borradas o
  caducadas y `stderr` de ffmpeg se lee en paralelo mientras se escucha el
  progreso, para que no pueda bloquearse si escribe mucho.

- **CI**: el workflow de la imagen fija `runs-on: ubuntu-24.04` y monta QEMU
  con `qemu-user-static` de apt en vez de `docker/setup-qemu-action`: Docker
  Hub responde 401 (`incorrect username or password`) al `pull` anónimo de
  `tonistiigi/binfmt` desde los runners y el paso de QEMU fallaba.

## 1.5.5 — 2026-12-16

- **Cola y elección de pistas**: al convertir se eligen las pistas de audio
  (copiar, Opus, AAC, E-AC3, AC3, FLAC, MP3, Vorbis, con mezcla y bitrate) y
  subtítulos (copiar, quemar, por defecto, solo forzados en subtítulos de
  imagen), con la barra «Para todos». El servidor arma el comando
  (`jobs.track_sel`) y las pistas se pueden cambiar en la cola con «🎚 Pistas».
- **Renombrar antes de sustituir**: doble toque en el nombre de la conversión;
  nunca pisa otro fichero y el original se borra o va a `_Originales`. Sin
  extensión doble al renombrar («Peli.avi» con salida mkv queda «Peli.mkv»).
- **Ver el vídeo antes de sustituir**: «Ver vídeo» con selector de pista de
  audio y transcodificación al vuelo a AAC estéreo (solo audio, sincronía
  < 0,2 s).
- **Calidad**: el SSIM se muestra en porcentaje (verde ≥ 98 %, ámbar 95–98 %,
  rojo < 95 %) en la web y en los avisos.
- **Biblioteca**: los subtítulos de ficheros escaneados antes de la 1.5.3 ya no
  salen «—»; se guarda su idioma, codec y si son forzados.
- **Perfiles**: se quitan y recuperan los perfiles de fábrica sin tocar
  `presets.json`, y «Perfiles» pasa a ser una pestaña.
- **Interfaz**: 11 temas, favicon propio, tarjetas compactas, menú «⋯» y
  «Detalles», confirmaciones propias, «Ficheros de subcarpetas» junto a los
  filtros, índice lateral y buscador en Ajustes, animación al cambiar de
  pestaña y ajustes generales de texto y contraste.

## Agente 1.5.6 — 2026-12-30

- **SSIM**: en originales `.mpg` y `.ts` (su reloj no empieza en cero) y en
  vídeos entrelazados se mide como en la web: usa el tiempo de inicio del stream
  y compara también contra el original desentrelazado.

## Agente 1.5.5 — 2026-12-16

- **Mensajes**: el SSIM se escribe en porcentaje (98,32 %) igual que en la web,
  también en el umbral y en el aviso de reintento. El cálculo no cambia.

## 1.5.4 — 2026-12-16

- **Pruebas**: la búsqueda del trozo con más movimiento ya no se rinde en
  películas largas. El límite de `ffprobe` se calcula por tamaño del fichero,
  se ejecuta en segundo plano sin bloquear el lanzamiento de la prueba y avisa
  en el log si aun así no puede terminar.

## 1.5.3 — 2026-12-16

- **Biblioteca**: la columna de audio muestra todas las pistas con idioma,
  codec, canales y bitrate, y se añade una columna de subtítulos con idioma,
  codec y si son forzados. Al escanear se guardan todas las pistas del fichero.
- **Antes y después**: las pruebas y las conversiones terminadas muestran en
  sus comprobaciones las pistas de audio y subtítulos del original y las que
  quedan en la salida (o las previstas en una prueba).
- **Perfiles**: el editor de audio ofrece cuatro modos: la primera de cada
  idioma, la primera de menor tamaño, la primera de mayor tamaño y todas las de
  esos idiomas. Los perfiles antiguos mantienen la regla global de Ajustes.
- **Calidad**: se añade el reintento único con RF/ICQ menor y la opción de
  completar aunque el análisis intermedio no dé el resultado querido.

## Agente 1.5.4 — 2026-12-16

- **Comprobación intermedia**: si el perfil lo pide, mide el SSIM de la salida
  parcial al 25 % y al 50 %, saltando la cabecera y los créditos configurados.
- **Reintento único**: si el SSIM intermedio no llega al umbral, repite la
  conversión una vez con un perfil temporal de RF/ICQ menor y lo indica en la
  nota final. La opción «completar aunque el análisis intermedio no dé el
  resultado querido» evita que ese aviso detenga el trabajo.
- **SSIM final por tramos**: devuelve la media y el detalle de los cinco tramos,
  con el mismo cálculo que el servidor (incluido el recorte de bandas negras y
  los desfases de `start_time`).

## Agente 1.5.2 — 2026-12-15

- **Corrección**: el agente mide el SSIM igual que el servidor también cuando
  HandBrake recorta bandas negras o el original y la salida tienen desfases de
  `start_time`. Antes estiraba la salida recortada sobre el original y podía
  dar un SSIM más bajo que el servidor, provocando avisos falsos o impidiendo
  una autosustitución válida. Prueba de paridad entre ambos cálculos. 447 pruebas.

## 1.5.1 — 2026-12-15

Afinar perfiles buscando el RF que cumple un SSIM objetivo, pruebas de
conversión con tres fragmentos repartidos y reproductor para la cola.

- **Afinar perfil**: botón para buscar el RF/ICQ que da el SSIM objetivo
  (± margen, configurables en Ajustes → Calidad; por defecto 0,98 ± 0,005).
  Mide tres fragmentos de 10 s en huecos distintos de los de la prueba, ajusta
  el RF con saltos y bisección (hasta 12 iteraciones) y, antes de guardarlo,
  lanza una prueba independiente de 3×20 s en otros puntos. Solo guarda el RF
  si esa prueba confirma el objetivo; si no, sigue afinando y, si se agotan los
  RF, deja el perfil sin tocar. Ventana inmediata
  con el progreso de cada fragmento y tooltip con el SSIM de cada iteración;
  evita sesiones duplicadas, se puede cancelar y limpia sus trozos.
- **Pruebas de conversión**: tres fragmentos de 20 s (inicio, centro y final)
  unidos sin pérdida en un único ffmpeg con marcas de tiempo continuas. Cada
  prueba tiene un fichero propio (`… - prueba · #id.mkv`), muestra las pistas
  de audio y subtítulos que conservará el original (con el idioma con nombre y
  si son «original» o «convertida») y calcula el ahorro frente a la parte
  proporcional del original, además de estimar tamaño y tiempo del vídeo
  completo. La tarjeta aparece al instante mientras se cortan los fragmentos y
  el refresco de la lista ya no pausa el vídeo de otra prueba.
- **Cola**: reproductor para ver las conversiones terminadas desde la propia
  web.
- **Perfiles y ajustes**: reordenar perfiles con las flechas y nombre de la
  máquina configurable (también en los mensajes del servidor).
- **Versiones separadas**: la app se publica con tags `vX.Y.Z` y el agente con
  tags `worker-vX.Y.Z` (`WORKER_VERSION` en `worker.py`); cada tag construye
  solo su imagen. El agente estrena su propia versión independiente,
  **1.5.1**, sin obligar a actualizar los agentes en cada versión de la app.
- **Corrección**: la prueba del afinado se lanza aunque ya hubiera otra prueba
  del mismo vídeo y perfil en cola; los errores al lanzarla cierran la sesión
  en vez de dejarla esperando; cancelar o reiniciar durante la preparación ya no
  deja sesiones colgadas ni trozos temporales; la prueba comprueba las pistas
  simuladas contra las del original y el corte de los fragmentos funciona en
  fuentes WebM. 447 pruebas.

## 1.5.0 — 2026-12-15

Probar antes de convertir (trozo de 30 s con reproductor), autosustitución
condicionada a verificación y SSIM, colores y animaciones de interfaz, y una
revisión completa del código antes de publicar.

- **Probar conversión**: botón amarillo junto a «Convertir» en Biblioteca.
  Corta un trozo de 30 s de la mitad del vídeo y lo pasa por HandBrake con las
  mismas comprobaciones y SSIM que una conversión real, sin tocar la biblioteca
  ni contar en la cola. El resultado sale en la pestaña **Prueba** con
  reproductor, en `Convertidos/pruebas/`. «Convertir completamente» encola la
  conversión real y borra la prueba; «Borrar prueba» la elimina. En Ajustes →
  Conversión: «Poder ejecutar pruebas mientras codificas» (una prueba extra por
  máquina; agente v7 anuncia el hueco) y «Pausar la conversión actual mientras
  se ejecuta una prueba» (no pisa pausas manuales ni de Jellyfin/Plex).
- **Autosustituir tras convertir**: en Ajustes → Calidad, casilla y SSIM mínimo
  (0,5–1; por defecto 0,98). Solo sustituye si pasan todas las comprobaciones y
  el SSIM es igual o mayor; si no, la conversión se queda en la Cola. Exige
  «Analizar SSIM tras cada conversión» activado: sin él los controles quedan
  bloqueados y el servidor lo valida. Solo afecta a conversiones terminadas con
  el ajuste activo; si hay otra sustitución en curso, reintenta.
- **Biblioteca**: la carpeta `HandBrake`/`Convertidos` ya no se escanea ni sale
  en Biblioteca; filtro para ocultar convertidos sin sustituir; «Editar perfil»
  en el formulario de creación.
- **Perfiles**: un solo botón de edición por fila (**Editar**), con Duplicar en
  azul, Editar en verde y Borrar en rojo; «Editar perfil completo…» dentro del
  editor CRF/velocidad; animaciones al aparecer los formularios de editar y
  duplicar y al desaparecer una fila borrada, sin parpadeo ni salto de scroll al
  repintar; ayuda y textos actualizados.
- **Interfaz**: pestañas (Biblioteca, Pendientes, Cola, Prueba, Ajustes) a la
  izquierda; Ajustes centrado y botón Guardar siempre visible a la derecha;
  botones de Cola (tarjetas y acciones en lote) y de Prueba con color.
- **Revisión completa**: las pruebas de conversión ya no pueden sustituir el
  original ni caer al vídeo completo si falta el trozo; una prueba en cola no
  bloquea la conversión completa del mismo fichero; reintentar/cancelar prueba
  limpia su trozo; si una prueba no arranca se reanuda el encode pausado; los
  endpoints de agente exigen que el trabajo sea de esa máquina; el agente valida
  la ruta de salida y opciones con rutas; se guarda el SSIM solo en rango;
  `prune_finished` conserva las conversiones no sustituidas; ajustes rechazan
  NaN/inf y booleanos ambiguos; escaneo concurrente atómico; frontend: el
  reproductor no se pausa en cada sondeo, Convertir/Probar no permiten doble
  envío, cambiar perfil recalcula Pendientes, los nombres de máquina se escapan
  y borrar perfiles refresca selectores; 426 pruebas.

## 1.4.2 — 2026-12-14

Revisión a fondo de dgongut (PR #13: pérdida de datos, agentes, acciones en
bloque, Ajustes que avisan y avisos agrupados) y el visto de Jellyfin al
sustituir (PR #12).

- **Sustituir en lote**: dos trabajos del mismo fichero ya no pueden pisarse el
  original; `_Originales` no se sobrescribe nunca. El lote se puede parar, y
  «Deshacer» en bloque va en segundo plano con su barra.
- **Escaneo**: con la biblioteca sin montar o vacía no se borra la caché; una
  carpeta de primer nivel vacía o ilegible se conserva. El rescaneo periódico
  ya no depende de «Escanear al arrancar».
- **Agentes v6**: perfiles por `/api/worker/presets` (con el token del agente),
  entrega del resultado con reintentos (hasta media hora), cierre en servidor
  en segundo plano (`jobs.finish_rc`) que se retoma al arrancar, trabajos de
  máquinas caídas o reiniciadas que vuelven a la cola (tope de 3 cortes), y
  hasta 16 conversiones a la vez. El servidor no da por muertos a los agentes
  en los primeros minutos tras arrancar.
- **Varias conversiones también en este servidor** (`worker_slots` admite
  `local=N`); cada una con su estado, su pausa y su cancelación.
- **Cola**: «Seleccionar todo» marca todo el filtro (no solo lo cargado) y la
  barra hace lo mismo que cada tarjeta (cancelar, reintentar, pausar, reanudar,
  analizar calidad, deshacer, mover de máquina, ↑/↓ en bloque); chip
  «Pausados»; «Reanudar cola» reanuda también lo pausado a mano; reintentar los
  «a revisar» borra la conversión mala; lo encolado dice qué no encola y por qué.
- **Web**: el sondeo se recupera de un fallo de red; la cola no lleva logs ni
  comandos salvo los abiertos; confirmaciones antes de cancelar en marcha;
  arreglos de tablet y del creador de perfiles.
- **Ajustes**: avisan de lo que se descartó o ajustó (nombres de campo, no un
  «guardado» a secas); cambiar el usuario sin contraseña da 400; tope de
  conversiones a la vez hasta 16; botón «Quitar» para claves y tokens.
- **Telegram**: los 3 primeros avisos de cada tipo salen como siempre y el
  resto se agrupa en un resumen cada 10 min (`notify_group_minutes`, 0 = como
  antes); aviso con el balance cuando la cola se vacía; reintento con 429.
- **Visto de Jellyfin** (PR #12): al sustituir con cambio de extensión (`.avi` o
  `.mp4` → `.mkv`) Jellyfin crea otro ítem; Codec Forge apunta antes el estado
  de todos los usuarios (visto, contador, posición, favorito) y lo devuelve al
  ítem nuevo por la API.
- 361 pruebas; la CI las pasa sin root y sin `/data`.

## 1.4.1 — 2026-12-14

Cola con todos los números y por páginas, pausa general, progreso al comprobar
pistas y lo que iba a medias vuelve a la cola al parar el contenedor (PR #6 de
dgongut), más los retoques de la #7.

- **La cola cuenta todos los trabajos y carga más al bajar**: `/api/jobs` acepta
  `filter` y `limit` y devuelve `counts` (todos los trabajos de cada filtro) y
  `total`. Los chips, el contador de la pestaña y el sondeo ya no cuentan solo
  los 200 cargados: con 1225 en cola salía «En cola 200». La web filtra en el
  servidor y pide 200 más al asomar el final (scroll infinito), hasta el tope de
  5000 del servidor; al llegar lo dice y deja de pedir. Cambiar de filtro vuelve
  a la primera página y las respuestas viejas se descartan.
- **Botón «Pausar cola»**: no empieza nada nuevo en ninguna máquina (ni el bucle
  del servidor ni `claim` para los agentes) y pregunta qué hacer con lo que está
  convirtiendo: **Dejar terminar** (lo seguro antes de actualizar) o **Congelar
  también** (sigue donde iba al reanudar). La pausa se guarda en `meta`: tras
  reiniciar nada arranca hasta «Reanudar cola», y al reanudar solo se descongela
  lo que congeló ella. API: `POST /api/queue/pause {mode}` y `/api/queue/resume`;
  el estado va en `system.hold`.
- **Barra de progreso al comprobar las pistas**: en vez del aviso flotante, la
  misma barra que el escaneo, encima de la barra de selección: «Comprobando
  pistas de audio y subtítulos · 150/1225». Las tandas bajan de 200 a 50.
- **Al parar el contenedor, lo que iba a medias vuelve a la cola**: con
  `docker stop` (o Watchtower, DCB…) `run.sh` deja `/data/stop-app` y pasa la
  señal a la app, que corta HandBrake, borra la salida a medias y devuelve el
  trabajo a la cola. Reiniciar solo la app (sin la marca) sigue sin cortar nada.
  El agente (versión 5) hace lo mismo y avisa al servidor (`finish` con
  `requeue`). Al arrancar, lo cortado de golpe (apagón, `docker kill`) se
  reencola igual; a la tercera seguida el trabajo pasa a error. Migración:
  `jobs.interrupted`. `retry()` pone esa cuenta a 0.
- `_requeue_interrupted` limpia `out_path` también al pasar a error y
  `release_queue()` no cuenta como fallidos los congelados que ya no corren.

## 1.4.0 — 2026-12-14

Instantáneas de NAS fuera del escaneo, QSV en la imagen, filtros en la cola y
varias conversiones por agente (PR #4 de dgongut).

- **El escaneo salta las instantáneas y papeleras de los NAS**: `#snapshot`
  (Synology), `@Recently-Snapshot` (QNAP), `~snapshot` (NetApp), `$RECYCLE.BIN`,
  `@__thumb`… además de `.zfs`, `.snapshots`, `.snapshot`, `#recycle`… Y en
  Ajustes → Biblioteca, **«Carpetas que no se escanean»** (`SCAN_SKIP`): un
  nombre se salta esté donde esté; una ruta con `/`, solo esa. Se aplica en el
  siguiente escaneo, que quita también lo que ya estaba dentro.
- **Driver Intel VA-API y oneVPL en las imágenes amd64**
  (`intel-media-va-driver-non-free`, `libmfx-gen1.2`, `vainfo`): HandBrake ya
  traía QSV, pero sin driver no aparecía ningún `qsv_*`. En arm64 la imagen
  queda igual; sin `/dev/dri` no cambia nada. Unos 67 MB más.
- **Filtros por estado en la cola**: chips con su número (Convirtiendo, En cola,
  Terminados, A revisar, Con error, Cancelados). «Seleccionar todo» y la barra
  de selección actúan solo sobre lo visible; al cambiar de filtro se sueltan los
  que quedan fuera. El filtro se recuerda.
- **Varias conversiones a la vez en los agentes**: Ajustes → Conversión →
  «Conversiones a la vez», un número por agente (1-8; por defecto 1). El agente
  (versión 4) pide trabajos hasta llenar sus huecos, cada uno en su hilo, y el
  latido manda la lista para detectar los perdidos tras un reinicio. La pausa
  de Jellyfin/Plex pausa todos los trabajos de la máquina elegida. «Este
  servidor» sigue de uno en uno; para más en esa máquina, un agente en ella. El
  coste eléctrico se reparte entre los huecos.
- El perfil que se descarga el agente va a un temporal por hilo (dos trabajos a
  la vez pisaban el mismo `.tmp`).

## 1.3.3 — 2026-12-14

- **«Probar» un perfil ya no revienta si no hay ffmpeg**: `test_preset()` devuelve
  el aviso en vez de lanzar `FileNotFoundError`. El runner de GitHub no trae
  ffmpeg y por eso fallaban las pruebas en cada push desde la 1.3.0.
- Las pruebas de GitHub instalan ffmpeg y ejecutan también `tests.test_bot` y
  `tests.test_imagen` (antes se quedaban fuera: 240 de 258).

## 1.3.2 — 2026-12-14

Dos cosas de carpetas grandes (PR #2 de dgongut).

- **«Seleccionar todo» marca de verdad toda la vista**, no solo los 300 cargados:
  pide todas las rutas con los mismos filtros (carpeta, códecs, búsqueda,
  subcarpetas) y las filas que llegan después con «Cargar más» ya salen
  marcadas. La barra de selección cuenta también el tamaño de los no cargados.
- **La comprobación de pistas antes de encolar mira todos los ficheros**, por
  tandas de 200 y con 6 ffprobe en paralelo. El aviso se agrupa: arriba cuántos
  se quedarían sin audio, luego lo que hace la mayoría y cada combinación
  distinta con unos ejemplos. Antes solo se miraban los 10 primeros.
- Las lecturas de pistas se guardan en caché por ruta, fecha y tamaño.

## 1.3.1 — 2026-12-14

- **Borrar un perfil concreto** de «Importados» desde la ventana de Perfiles
  (botón **Borrar**, con confirmación). Los perfiles de `presets.json` siguen
  siendo de solo lectura. No deja borrar uno que tenga trabajos en cola o en
  marcha (se quedarían sin perfil); al borrarlo se llevan también sus muestras
  de velocidad.

## 1.3.0 — 2026-12-14

Ajustes varios de la cola y de los perfiles, integración con Plex y un SSIM que
mide de verdad. La mayor parte viene de la PR #1 de dgongut, con revisión.

**Cola**
- **Quitar de la cola** ya no borra la conversión: son dos botones (también en la
  selección múltiple). **Borrar convertido** es el que borra, en rojo y tras
  enseñar la lista de ficheros.
- **Previsualización de pistas**: al pulsar Convertir se ve qué audio y
  subtítulos tendrá cada salida y avisa si se quedaría sin audio.
- La verificación compara además las pistas de audio con las previstas.

**Jellyfin y Plex**
- Pausa también si **Plex** transcodifica, y se puede elegir qué máquinas se
  pausan (`PAUSE_NODES`).
- Tras sustituir o deshacer se avisa a Jellyfin/Plex para que reescanee solo esa
  carpeta (`MEDIA_REFRESH`, `JELLYFIN_LIBRARY_PATH`, `PLEX_LIBRARY_PATH`).

**Perfiles y ajustes**
- Crear y duplicar perfiles desde la web, con botón **Probar** (5 s con
  HandBrake real) y sin pasar por la GUI.
- Idiomas y subtítulos en Ajustes; Telegram, URL pública y token/chat desde la
  web (las variables de entorno siguen como valor inicial).
- `deu`/`ger` y el resto de formas ISO 639-2/T y 639-1 ya equivalen; HandBrake
  usa las formas B.

**Varias máquinas**
- Cada máquina informa de los codificadores de su HandBrake: no se encola ni se
  reparte un perfil QSV/NVENC a quien no lo tiene. Los agentes antiguos siguen
  valiendo. El agente nuevo es `VERSION = "3"`.

**Arreglos**
- **Seguridad**: las rutas con `..` ya no salen de la biblioteca al encolar ni
  al sustituir; segunda barrera en la escritura.
- **SSIM**: se mide en cinco tramos repartidos por la duración (60 s en total) y
  en la profundidad de color del original. Antes solo se miraban los primeros
  60 s en 8-bit, y el arranque de una película (logos, rótulos) daba falsos
  avisos de calidad baja: «La Odisea» marcaba 0,9493 cuando el resto estaba
  entre 0,973 y 0,9955. Mide igual el servidor y el agente.
- La batería de pruebas trabaja en macOS y Linux.

## 1.2.0 — 2026-12-14

Etiquetas en las imágenes y dos arreglos.

- **Las imágenes dicen qué versión son.** El servidor y el agente llevan ahora el
  juego completo de etiquetas `org.opencontainers.image.*` (título, versión,
  fuente, licencia, descripción, autor, revisión y fecha de creación), así que
  `docker inspect` y herramientas como Watchtower, Diun o Portainer enseñan la
  versión y el commit en vez de solo el hash. El build falla si el tag no
  coincide con `app/version.py`, para que la etiqueta no pueda mentir.
- **Un reinicio con la conversión congelada por Jellyfin ya no la deja clavada.**
  El motivo de la pausa (Jellyfin o manual) se guarda en la propia conversión, no
  se deduce del estado del proceso: una pausa de Jellyfin se reanuda sola en
  cuanto deja de transcodificar, y el tiempo en pausa sobrevive al reinicio.
- **Ajustes y Pendientes vuelven a cargar.** Un selector mal escrito en el
  cambio de vista lanzaba un error que cortaba el pintado de esas dos pestañas;
  la Biblioteca y la Cola funcionaban, así que parecía que solo fallaban dos.
- El `docker-compose.example.yml` pasa también la versión a la imagen.

## 1.1.2 — 2026-12-11

Arreglo de la cola.

- **Quitar un trabajo terminado borra también su conversión.** Antes solo se
  iba la entrada de la cola y el vídeo convertido se quedaba en la carpeta de
  salida, ocupando sitio y sin forma de encontrarlo desde la app. Ahora, al
  pulsar **Quitar** (o **Quitar N de la cola**), se enseña antes la lista exacta
  de ficheros que se van a borrar con su tamaño, y al confirmar desaparecen el
  trabajo y su conversión (y las carpetas que quedaron vacías). Nunca toca nada
  de la biblioteca: solo se borra dentro de la carpeta de salida. Si un fichero
  no se puede borrar, el trabajo se queda con el error a la vista en vez de
  quedar huérfano.
- Quitar un trabajo que está en cola o convirtiendo responde ahora con un error
  claro («está en cola o convirtiendo») en lugar de un OK que no borraba nada.

## 1.1.1 — 2026-12-11

Arreglos de la 1.1.0.

- La descarga del vídeo de prueba con `ffmpeg` vuelve a tener tope de tiempo: si
  el servidor no contesta, se corta y la prueba no se queda «en marcha» para
  siempre (bloqueaba lanzar otra hasta reiniciar la app).
- Volver a Ajustes mientras se prepara una prueba enseña el avance en vez de
  fallar por dentro, y la casilla «Ficheros de subcarpetas» recupera su
  alineación al volver a Biblioteca.
- Los vídeos de prueba H.264 de fábrica son tres resoluciones (el 4K de Big Buck
  Bunny) si se borra la lista de Ajustes: antes la tercera entrada era una
  cadena muerta.
- Un agente que acaba de reclamar un trabajo no se marca como «se reinició»: el
  margen de 90 s cuenta desde el claim si aún no hay primer reporte de progreso.

## 1.1.0 — 2026-12-11

Mejoras sobre la 1.0: los perfiles se editan desde la web, las estimaciones se
miden por codec de origen y con coste eléctrico, la pausa por Jellyfin alcanza a
las máquinas remotas y el bot de Telegram contesta `/status` y `/sustituir`.

### Perfiles de HandBrake

- **Editar** un perfil desde la web: CRF (o CQ/ICQ) y velocidad, con el nombre
  que HandBrake usa en ese codificador. Los perfiles de la GUI son de solo
  lectura, así que editar uno guarda una copia en «Importados»; un perfil ya
  importado se modifica en su sitio.
- Rangos de calidad y valores de velocidad por familia de codificador (SVT-AV1,
  x264/x265, NVENC, QSV, VCE, VideoToolbox, Media Foundation, VP8/VP9), con el
  rango del formulario y validación en el servidor: rechaza fuera de rango, NaN,
  infinito y el campo vacío (no se guarda un CRF 0).
- Al guardar un perfil que ya tiene medidas se pregunta si borrarlas: solo se
  borran las de ese perfil, el historial y los ficheros no se tocan.

### Estimaciones

- Pruebas de velocidad también con **H.265**: tres clips (720p, 1080p y 4K) por
  cada codec de origen marcado, descargados y cortados a 30 s.
- La preparación de la prueba se ve en la web —qué vídeo va, cuánto lleva
  descargado y la cola— en vez de dejar la pantalla en blanco esperando.
- El ratio se mide **por codec de origen** (H.264, H.265, AV1) y deja de tirar de
  la constante para el H.265 medido.
- Una sola tanda de pruebas por máquina a la vez: dos a la vez se borraban los
  trabajos y dejaban un HandBrake huérfano.
- La velocidad sale de ese perfil en esa máquina antes que de la media de la
  máquina. El reloj de un trabajo remoto empieza con el primer reporte de
  progreso y termina cuando el agente avisa, no cuando el fichero se ve por NFS.
- Tabla «Rendimiento medido»: columna **Origen**, una fila por codec de origen,
  cuatro filas visibles con scroll y cabecera fija.
- **Coste eléctrico**: precio del kWh y vatios por máquina en Ajustes; coste
  estimado de lo encolado y coste real de lo que corre o terminó, por trabajo,
  carpeta y total. Sin precio o sin vatios de esa máquina no se inventa cifra.
- El ahorro de Pendientes **suma lo medido** y dice cuántos ficheros quedan
  fuera (`119/130`, asterisco en la comparativa y motivo en la burbuja): un AVI
  XviD ya no deja la carpeta entera en «sin datos».

### Varias máquinas y Jellyfin

- La pausa automática por Jellyfin alcanza también los encodes de **otras
  máquinas**: el servidor escribe la bandera, el agente congela su HandBrake al
  verla y se reanuda solo al terminar Jellyfin.
- El modo «devolver a la cola» reencola los trabajos remotos con las banderas
  limpias (sin bucle de cancelar/reclamar) y no se entrega trabajo nuevo
  mientras Jellyfin transcode.
- Una pausa manual no se reanuda sola, y no se deja reanudar mientras Jellyfin
  siga transcodificando.

### Avisos y bot de Telegram

- El aviso de fin lleva **la misma lista de comprobaciones que la web**, una por
  línea con ✓/✗ y su detalle.
- La calidad (**SSIM**) se añade al mismo mensaje cuando termina el análisis,
  editándolo, en vez de mandar otro aparte.
- Comandos nuevos del bot: **`/status`** (`/estado`, `/cola`), con lo que se está
  convirtiendo, el progreso, el tiempo que queda y la cola; **`/sustituir`**, con
  selección de 5 en 5, confirmación con la lista exacta de ficheros y ejecución;
  y `/ayuda`. Se registran con `setMyCommands` al arrancar para que el cliente
  los autocomplete.
- «Probar aviso» se muda a **Ajustes → Avisos**, en su fila de Telegram, que dice
  si el bot está configurado o qué falta.

### Interfaz

- «Subcarpetas» pasa a **«Ficheros de subcarpetas»** y solo aparece en Biblioteca.
- «Seleccionar todo» de la cola, en su propia fila y alineado con las casillas de
  las tarjetas; se oculta cuando no hay trabajos.
- Pendientes: columna de coste cuando hay precio y vatios, y aviso de ahorro
  parcial por carpeta.
- Los mensajes de error del servidor salen en el **idioma de la interfaz**
  (`Accept-Language` + `contextvars`), no en el de fábrica.
- README con índice al principio.

### Arreglos

- Deshacer una sustitución devuelve la conversión a **su** ruta de salida: si
  cambiaba la extensión, el trabajo se quedaba sin fichero y ya no se podía
  volver a sustituir.
- El dry-run de la sustitución no crea carpetas en `_Originales` con solo mirar
  la lista.
- Un perfil con codificador de tarjeta (`nvenc_av1`) cuenta para su codec de
  destino: antes la muestra se guardaba sin destino y no estimaba nada.
- La biblioteca se refresca al deshacer una sustitución (antes seguía enseñando
  el fichero sustituido hasta el siguiente escaneo).
- Al deshacer, la conversión vuelve a `Convertidos` con el dueño de
  `FILE_UID`/`FILE_GID`: son dos montajes del mismo NFS y el fichero se quedaba
  de root.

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
