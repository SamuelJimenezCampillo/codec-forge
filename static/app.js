const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
  jobDetails: new Set(),     // tarjetas de la cola con «Detalles» abiertos
  jobMenu: null,             // tarjeta con el menú «⋯» abierto
  path: "",
  codecs: new Set(),
  q: "",
  sort: "name",
  order: "asc",
  offset: 0,
  limit: 300,
  data: null,
  loading: false,
  selected: new Set(),
  selSizes: new Map(),   // tamaño de cada seleccionado, aunque no esté cargado
  allSelView: "",        // vista (filtros) en la que se marcó «todos»
  presets: [],
  preset: null,
  worker: "local",
  workers: [],
  pendingWorker: "",
  pendingScope: "pending",
  pendingTarget: "av1",
  pendingPreset: null,
  recursive: false,
  logOpen: new Set(),
  checksOpen: new Set(),
  jobSel: new Set(),
  // resumen de cada trabajo seleccionado (estado, si tiene salida…), esté
  // cargado en la lista o no: con «Seleccionar todo» pueden ser miles
  jobInfo: new Map(),
  tests: [],         // pruebas de conversión de la pestaña Prueba
  testsAll: [],      // todas ellas resumidas ({id, status, active…}): la lista va limitada
  testSel: new Set(),
  testFilter: "",    // filtro de Prueba por resultado
  testQ: "",         // búsqueda por nombre en Prueba
  testLimit: 50,     // tarjetas pedidas; al llegar al final se piden más
  testsTotal: 0,     // cuántas hay con el filtro y la búsqueda puestos
  // filtros: ocultar ficheros con una conversión terminada sin sustituir
  hideConvertedLib: localStorage.getItem("hideConvertedLib") === "1",
  hideConvertedPending: localStorage.getItem("hideConvertedPending") !== "0",
  jobFilter: localStorage.getItem("jobFilter") || "",   // filtro de la cola por estado
  // la cola se pide por páginas: se carga más al llegar al final (scroll infinito)
  jobLimit: 200,
  jobCounts: null,   // cuántos hay de cada filtro, contando todos (del servidor)
  jobFound: null,    // lo mismo, solo los que se llaman como la búsqueda
  jobQ: "",          // búsqueda por nombre en la cola
  jobTotal: 0,       // cuántos hay con el filtro y la búsqueda puestos
  view: "lib",
  jobs: [],
  system: {},
  settings: {},
};

/* ---------------- idioma (es/en) ---------------- */
// si el acceso está activado y la sesión caduca, cualquier llamada lleva al login
const _rawFetch = window.fetch.bind(window);
window.fetch = async (url, opts) => {
  const r = await _rawFetch(url, opts);
  // un solo 401 no debe meter la página en un bucle de redirecciones
  if (r.status === 401 && !String(url).includes("/api/login") && location.pathname !== "/login") {
    location.href = "/login";
  }
  return r;
};

const I18N = {
  es: {
    "title": "Codec Forge · Biblioteca",
    "tab.home": "Inicio", "tab.library": "Biblioteca", "tab.pending": "Pendientes", "tab.queue": "Cola", "tab.tests": "Prueba", "tab.settings": "Ajustes",
    "home.title": "Lo que llevas conseguido",
    "home.subtitle": "Solo cuentan las conversiones terminadas con su fichero de salida: son cifras medidas, no estimaciones.",
    "home.machines": "Máquinas", "home.now": "Ahora mismo",
    "search": "Buscar por nombre…",
    "recursive": "Ficheros de subcarpetas",
    "recursive.title": "Muestra también los ficheros que hay dentro de las subcarpetas, no solo los de esta carpeta. Las carpetas siguen ahí para entrar.",
    "rescan": "Rescanear", "presets.button": "Perfiles",
    "selectall": "Seleccionar todos los ficheros de esta vista",
    "col.name": "Archivo", "col.codec": "Codec", "col.res": "Resolución", "col.bits": "Bits",
    "col.hdr": "HDR", "col.audio": "Audio", "col.subs": "Subtítulos", "col.size": "Tamaño", "col.mtime": "Modificado", "col.ctime": "Creado",
    "col.seed": "Compartido",
    "seed.tip": "Compartiendo desde hace {t} · torrent «{n}»",
    "seed.tipmin": "Compartiendo desde hace {t} · no llega al mínimo de {d} días · torrent «{n}»",
    "seed.notorrent": "Ningún torrent comparte este fichero.",
    "seed.warntitle": "Aún no has llegado al mínimo",
    "seed.warnhint": "Estos ficheros llevan compartiéndose menos de {d} días. Si los conviertes o sustituyes, dejarás de sembrarlos. ¿Seguro que quieres continuar?",
    "seed.warnhint1": "«{n}» lleva compartiéndose {t}, menos que el mínimo de {d} días. Si lo conviertes o sustituyes, dejarás de sembrarlo. ¿Seguro que quieres continuar?",
    "seed.more": "y {n} más…",
    "seed.days": "d", "seed.hours": "h", "seed.mins": "min",
    "seed.test": "Probar conexión",
    "seed.testing": "Probando…",
    "seed.testone": "{name}: {n} torrent(s), {m} con ruta en la biblioteca",
    "seed.testerrone": "{name}: no se pudo conectar — {e}",
    "seed.testerr": "No se pudo conectar: {e}",
    "seed.testtip": "Prueba los ajustes guardados", "seed.tipnosave": "Guarda antes de probar",
    "seed.notconfigured": "Sin cliente de torrents configurado",
    "seed.errcol": "No se pudo consultar el cliente de torrents: {e}",
    "empty": "No hay ficheros de vídeo que coincidan.", "more": "Cargar más",
    "pending.title": "Pendientes de convertir", "pending.target": "Formato:", "pending.profile": "Perfil:",
    "pending.target.title": "Codec de destino de la conversión", "pending.profile.title": "Perfil de HandBrake que se usará",
    "pending.machine": "Máquina:",
    "pending.machine.title": "Dónde se ejecutará: la velocidad estimada depende de la máquina",
    "pending.enqueueAll": "Encolar todo",
    "queue.title": "Cola de conversión", "queue.subtitle": "Cada máquina convierte tantos a la vez como tenga en Ajustes → Conversiones a la vez (uno, si no has puesto otra cosa).",
    "queue.selectall": "Seleccionar todo", "queue.selectall.title": "Marcar o desmarcar todos los trabajos de la lista",
    "queue.empty": "No hay conversiones en la cola.",
    "lib.profile": "Perfil:", "lib.machine": "Máquina:", "lib.newPreset": "Nuevo perfil…", "lib.newPreset.title": "Crea un perfil pensado para los ficheros marcados, sin salir de la Biblioteca",
    "lib.convert": "Convertir", "lib.clear": "Limpiar",
    "lib.test": "Probar conversión",
    "lib.test.title": "Convierte tres fragmentos de 20 s de distintas partes del vídeo y lo verifica igual que una conversión real; el resultado se guarda en Convertidos/pruebas y se ve en la pestaña Prueba.",
    "tests.title": "Prueba de conversión",
    "tests.clear": "Borrar todas las pruebas",
    "tests.settings": "Ajustes de pruebas",
    "tests.selectall.title": "Marcar o desmarcar todas las pruebas de la lista",
    "tests.subtitle": "Convierte tres fragmentos de 20 s de distintas partes del vídeo con el perfil y la máquina elegidos, hace las mismas comprobaciones que una conversión real y guarda el resultado en Convertidos/pruebas para que lo veas antes de convertir entero.",
    "tests.empty": "No hay pruebas.",
    "tests.motion": "Escena muy movida (10 s)",
    "tests.motion.note": "SSIM de este fragmento aparte: no cuenta en la media de la prueba.",
    "settings.title": "Ajustes",
    "settings.subtitle": "Idioma de la interfaz, audio, valores por defecto y comportamiento del escaneo.",
    "settings.save": "Guardar",
    "presets.title": "Perfiles de HandBrake",
    "presets.help": "Los perfiles propios se leen de presets.json (solo lectura). Puedes importar otros exportados desde la GUI de HandBrake: se guardan aparte y se añaden a la lista al convertir, sin tocar el fichero original. Con «Nuevo perfil…» o Duplicar creas uno sin pasar por HandBrake. El botón «Editar» abre el editor del perfil (calidad y velocidad); desde ahí, «Editar perfil completo…» abre este formulario con todas las opciones. Lo que crees o edites se guarda en «Importados».",
    "presets.import": "Importar presets.json…", "presets.download": "Descargar los actuales",
    "presets.clear": "Quitar los importados", "presets.new": "Nuevo perfil…",
    "presets.drop": "Arrastra aquí el presets.json exportado de HandBrake",
    "presets.dropHint": "o pulsa \"Importar presets.json…\". También vale soltarlo en cualquier sitio de la app.",
    "close": "Cerrar",
    "chk.file": "Fichero generado", "chk.probe": "ffprobe", "chk.vstream": "Pista de vídeo",
    "chk.codec": "Codec esperado", "chk.duration": "Duración", "chk.audio": "Audio", "chk.audio_expected": "Pistas de audio previstas", "chk.subs": "Subtítulos",
    "chk.decode": "Decodifica sin errores", "chk.timestamps": "Marcas de tiempo", "chk.size": "Ahorro de espacio",
  },
  en: {
    "title": "Codec Forge · Library",
    "tab.home": "Home", "tab.library": "Library", "tab.pending": "Pending", "tab.queue": "Queue", "tab.tests": "Test", "tab.settings": "Settings",
    "home.title": "What you’ve achieved",
    "home.subtitle": "Only finished conversions with an output file count: these are measured figures, not estimates.",
    "home.machines": "Machines", "home.now": "Right now",
    "search": "Search by name…",
    "recursive": "Files in subfolders",
    "recursive.title": "Also lists the files inside subfolders, not just this folder’s. The folders are still there to go into.",
    "rescan": "Rescan", "presets.button": "Profiles",
    "selectall": "Select every file in this view",
    "col.name": "File", "col.codec": "Codec", "col.res": "Resolution", "col.bits": "Bits",
    "col.hdr": "HDR", "col.audio": "Audio", "col.subs": "Subtitles", "col.size": "Size", "col.mtime": "Modified", "col.ctime": "Created",
    "col.seed": "Seeding",
    "seed.tip": "Seeding for {t} · torrent “{n}”",
    "seed.tipmin": "Seeding for {t} · below the {d}-day minimum · torrent “{n}”",
    "seed.notorrent": "No torrent shares this file.",
    "seed.warntitle": "You haven't reached the minimum yet",
    "seed.warnhint": "These files have been seeding for less than {d} days. Converting or replacing them will stop seeding them. Are you sure you want to continue?",
    "seed.warnhint1": "“{n}” has been seeding for {t}, less than the {d}-day minimum. Converting or replacing it will stop seeding it. Are you sure you want to continue?",
    "seed.more": "and {n} more…",
    "seed.days": "d", "seed.hours": "h", "seed.mins": "min",
    "seed.test": "Test connection",
    "seed.testing": "Testing…",
    "seed.testone": "{name}: {n} torrent(s), {m} with a path in the library",
    "seed.testerrone": "{name}: could not connect — {e}",
    "seed.testerr": "Could not connect: {e}",
    "seed.testtip": "Tests the saved settings", "seed.tipnosave": "Save before testing",
    "seed.notconfigured": "No torrent client configured",
    "seed.errcol": "Could not query the torrent client: {e}",
    "empty": "No video files match.", "more": "Load more",
    "pending.title": "Pending conversions", "pending.target": "Format:", "pending.profile": "Profile:",
    "pending.target.title": "Target codec", "pending.profile.title": "HandBrake profile to use",
    "pending.machine": "Machine:",
    "pending.machine.title": "Where it will run: the estimated speed depends on the machine",
    "pending.enqueueAll": "Enqueue all",
    "queue.title": "Conversion queue", "queue.subtitle": "Each machine converts as many at once as set in Settings → Jobs at once (one, unless you changed it).",
    "queue.selectall": "Select all", "queue.selectall.title": "Check or uncheck every job in the list",
    "queue.empty": "The queue is empty.",
    "lib.profile": "Profile:", "lib.machine": "Machine:", "lib.newPreset": "New profile…", "lib.newPreset.title": "Creates a profile made for the ticked files, without leaving the Library",
    "lib.convert": "Convert", "lib.clear": "Clear",
    "lib.test": "Try conversion",
    "lib.test.title": "Converts three 20 s clips from different parts of the video and checks them like a real conversion; the result is saved in Convertidos/pruebas and shown in the Test tab.",
    "tests.title": "Conversion test",
    "tests.clear": "Delete all tests",
    "tests.settings": "Test settings",
    "tests.selectall.title": "Check or uncheck every test in the list",
    "tests.subtitle": "Converts three 20 s clips from different parts of the video with the chosen profile and machine, runs the same checks as a real conversion and saves the result in Convertidos/pruebas so you can watch it before converting the whole file.",
    "tests.empty": "No tests yet.",
    "tests.motion": "High-motion scene (10 s)",
    "tests.motion.note": "SSIM for this clip separately: it is not included in the test's average.",
    "settings.title": "Settings",
    "settings.subtitle": "Interface language, audio, defaults and scanning behaviour.",
    "settings.save": "Save",
    "presets.title": "HandBrake profiles",
    "presets.help": "Your presets are read from presets.json (read-only). You can import others exported from the HandBrake GUI: they are kept apart and added to the list when converting, without touching the original file. With “New profile…” or Duplicate you create one without going through HandBrake. The “Edit” button opens the profile editor (quality and speed); from there, “Full profile edit…” opens this form with every option. Whatever you create or edit is saved under «Importados».",
    "presets.import": "Import presets.json…", "presets.download": "Download current file",
    "presets.clear": "Remove imported", "presets.new": "New profile…",
    "presets.drop": "Drop the presets.json exported from HandBrake here",
    "presets.dropHint": "or press \"Import presets.json…\". You can also drop it anywhere in the app.",
    "close": "Close",
    "chk.file": "Output file", "chk.probe": "ffprobe", "chk.vstream": "Video track",
    "chk.codec": "Expected codec", "chk.duration": "Duration", "chk.audio": "Audio", "chk.audio_expected": "Expected audio tracks", "chk.subs": "Subtitles",
    "chk.decode": "Decodes cleanly", "chk.timestamps": "Timestamps", "chk.size": "Space saved",
  },
};

let LANG = "es";
const dict = () => I18N[LANG] || I18N.es;

// Todas las peticiones llevan el idioma que se está viendo: así los mensajes
// que devuelve el servidor (avisos de error) salen en ese idioma y no en el de
// fábrica. Se manda explícito porque el navegador no siempre manda
// Accept-Language en las peticiones de la propia página.
const _fetchOriginal = window.fetch.bind(window);
window.fetch = (url, opts = {}) => {
  const cabeceras = Object.assign({}, opts.headers || {}, { "Accept-Language": LANG });
  return _fetchOriginal(url, Object.assign({}, opts, { headers: cabeceras }));
};
const t = (key, vars) => {
  let s = dict()[key] ?? I18N.es[key] ?? key;
  if (vars) for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, v);
  return s;
};
// texto corto en línea: L("español", "english")
const L = (es, en) => (LANG === "en" ? en : es);

// idioma vacío = el del navegador (para que un amigo que no habla español
// no se encuentre la interfaz en español)
function idiomaDe(st) {
  const v = st && st.lang;
  if (v === "es" || v === "en") return v;
  return String(navigator.language || "es").toLowerCase().startsWith("es") ? "es" : "en";
}

function applyI18n(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => {
    // la pestaña Cola lleva el contador dentro: solo se sustituye el texto
    if (el.id === "tab-queue") {
      const pill = el.querySelector("#queuecount");
      el.textContent = t("tab.queue") + " ";
      if (pill) el.appendChild(pill);
      return;
    }
    el.textContent = t(el.dataset.i18n);
  });
  root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
  root.querySelectorAll("[data-i18n-title]").forEach((el) => {
    el.title = t(el.dataset.i18nTitle);
  });
  root.querySelectorAll("[data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria));
  });
  document.documentElement.lang = LANG;
  document.title = t("title");
}

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function fmtSize(b) {
  if (!b && b !== 0) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, n = b;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(n < 10 && i > 1 ? 2 : 0)} ${u[i]}`;
}
function fmtDate(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  const loc = LANG === "en" ? "en-GB" : "es-ES";
  return d.toLocaleDateString(loc, { year: "numeric", month: "2-digit", day: "2-digit" }) +
    " " + d.toLocaleTimeString(loc, { hour: "2-digit", minute: "2-digit" });
}
function fmtDur(s) {
  if (s == null) return "—";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h) return `${h} h ${String(m).padStart(2, "0")} min`;
  if (m) return `${m} min`;
  return `${Math.round(s)} s`;
}
// euros con dos decimales; por debajo de un céntimo se dice así, no «0,00 €»
function fmtEur(v) {
  if (v == null) return "—";
  if (v > 0 && v < 0.01) return L("<0,01 €", "<€0.01");
  const txt = Number(v).toFixed(2);
  return L(txt.replace(".", ",") + " €", "€" + txt);
}
// los importados cuentan como propios: se agrupan en "Mis perfiles"
const presetGroup = (p) => (p.mine || p.imported ? L("Mis perfiles", "My profiles") : (p.folder || L("Otros", "Others")));

const codecClass = (c) => (c === "av1" ? "av1" : c === "h265" ? "h265" : c === "h264" ? "h264" : "other");
const codecLabel = (c, labels) => (labels && labels[c]) || (c ? c.toUpperCase() : "—");
const dotColor = (c) =>
  c === "av1" ? "var(--av1)" : c === "h265" ? "var(--h265)" : c === "h264" ? "var(--h264)" : "var(--other)";

// `ms`: lo que dura; los avisos con motivos (qué no se pudo hacer y por qué)
// necesitan más de 4 s para leerse
function toast(msg, kind = "", ms = 4000) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast " + kind;
  t.hidden = false;
  clearTimeout(t._t);
  t._t = setTimeout(() => { t.hidden = true; }, ms);
}

// motivos agrupados («3: no está en cola · 1: máquina desconocida»)
function reasonsText(errs, max = 3) {
  const veces = new Map();
  errs.forEach((e) => veces.set(e.error, (veces.get(e.error) || 0) + 1));
  const partes = [...veces.entries()].slice(0, max).map(([m, c]) => `${c}: ${m}`);
  if (veces.size > max) partes.push("…");
  return partes.join(" · ");
}

function params(extra = {}) {
  return new URLSearchParams({
    path: state.path,
    codecs: [...state.codecs].join(","),
    q: state.q,
    sort: state.sort,
    order: state.order,
    offset: state.offset,
    limit: state.limit,
    recursive: state.recursive ? "1" : "0",
    hide_converted: state.hideConvertedLib ? "1" : "0",
    ...extra,
  }).toString();
}

// `keep`: recarga en segundo plano (acabó la cola, un escaneo, una
// sustitución). Tras «Cargar más» hay que volver a pedir todas las filas que
// ya estaban a la vista: pedir solo la última página dejaba la tabla
// empezando en la fila 301.
async function load(append = false, keep = false) {
  // si ya hay una carga en curso, se encola otra en vez de perder el clic
  // (antes, pulsar una carpeta mientras cargaba parecía no hacer nada)
  if (state.loading) { state.reloadPending = keep ? "keep" : true; return; }
  state.loading = true;
  document.body.classList.add("browsing");
  try {
    const todas = keep && !append && state.offset > 0;
    const r = await fetch("/api/browse?" + (todas
      ? params({ offset: 0, limit: Math.min(2000, state.offset + state.limit) })
      : params()));
    if (!r.ok) throw new Error(r.status);
    const d = await r.json();
    state.data = d;
    if (todas) state.offset = Math.max(0, d.files.length - state.limit);
    if (!append) {
      renderCrumbs(d);
      renderChips(d);
      renderFolders(d);
      $("#rows").innerHTML = "";
    }
    renderRows(d, append);
    renderFooter(d);
    syncUrl();
    syncQueueSticky();     // la miga de pan puede cambiar el alto de la cabecera
  } catch (e) {
    console.error(e);
  } finally {
    state.loading = false;
    document.body.classList.remove("browsing");
    if (state.reloadPending) {
      const k = state.reloadPending === "keep";
      state.reloadPending = false;
      load(false, k);
    }
  }
}

function renderCrumbs(d) {
  const el = $("#crumbs");
  el.innerHTML = d.crumbs
    .map((c, i) => {
      const last = i === d.crumbs.length - 1;
      const node = last
        ? `<span class="cur">${esc(c.name)}</span>`
        : `<a href="#" data-path="${esc(c.path)}">${esc(c.name)}</a>`;
      return (i ? '<span class="sep">/</span>' : "") + node;
    })
    .join("");
  el.querySelectorAll("a").forEach((a) =>
    a.addEventListener("click", (e) => { e.preventDefault(); go(a.dataset.path); }));
}

function renderChips(d) {
  const el = $("#chips");
  let html = `<div class="chip chip-all ${state.codecs.size ? "" : "on"}" data-codec="">
      <span class="dot" style="background:#4f9cf9"></span>
      ${L("Todos", "All")} <b>${d.total_count}</b> <small>${fmtSize(d.total_size)}</small></div>`;
  for (const s of d.stats) {
    if (!s.codec) continue;
    const on = state.codecs.has(s.codec) ? "on" : "";
    html += `<div class="chip ${on}" data-codec="${esc(s.codec)}">
      <span class="dot" style="background:${dotColor(s.codec)}"></span>
      ${esc(codecLabel(s.codec, d.labels))} <b>${s.count}</b> <small>${fmtSize(s.size)}</small></div>`;
  }
  // «Ficheros de subcarpetas» junto a los demás filtros de la biblioteca (antes
  // iba escondido en la cabecera)
  html += `<label class="chipfilter chiprec" title="${esc(L(
    "Muestra también los ficheros que hay dentro de las subcarpetas, no solo los de esta carpeta. Las carpetas siguen ahí para entrar.",
    "Also shows the files inside subfolders, not just this folder's. The folders are still there to open."))}">
      <input type="checkbox" id="recursive"${state.recursive ? " checked" : ""}>
      ${L("Ficheros de subcarpetas", "Files in subfolders")}</label>`;
  html += `<label class="chipfilter" title="${esc(L(
    "Oculta los ficheros que ya tienen una conversión terminada cuyo original todavía no se ha sustituido.",
    "Hides files that already have a finished conversion whose original has not been replaced yet."))}">
      <input type="checkbox" id="hideconvlib"${state.hideConvertedLib ? " checked" : ""}>
      ${L("Ocultar convertidos sin sustituir", "Hide converted, not replaced")}</label>`;
  el.innerHTML = html;
  const rb = el.querySelector("#recursive");
  if (rb) rb.addEventListener("change", () => {
    state.recursive = rb.checked;
    state.offset = 0;
    window.scrollTo({ top: 0 });
    pushIfLibChanged();
    load();
  });
  const hc = el.querySelector("#hideconvlib");
  if (hc) hc.addEventListener("change", () => {
    state.hideConvertedLib = hc.checked;
    localStorage.setItem("hideConvertedLib", hc.checked ? "1" : "0");
    state.offset = 0;
    pushIfLibChanged();
    load();
  });
  el.querySelectorAll(".chip").forEach((c) =>
    c.addEventListener("click", () => {
      const codec = c.dataset.codec;
      if (!codec) state.codecs.clear();
      else if (state.codecs.has(codec)) state.codecs.delete(codec);
      else state.codecs.add(codec);
      state.offset = 0;
      pushIfLibChanged();
      load();
    }));
}

function renderFolders(d) {
  const el = $("#folders");
  // cada carpeta empieza con solo las 2 primeras filas de carpetas
  if (state._foldersPath !== d.path) {
    state._foldersPath = d.path;
    state.foldersOpen = false;
  }
  // las carpetas siguen visibles con "Subcarpetas" marcado, para poder navegar
  if (!d.dirs.length) {
    el.innerHTML = "";
    const bar0 = $("#foldersmore");
    if (bar0) bar0.hidden = true;
    return;
  }
  el.innerHTML = d.dirs
    .map((f) => {
      const dots = Object.entries(f.codecs || {})
        .sort((a, b) => b[1] - a[1]).slice(0, 6)
        .map(([c]) => `<i style="background:${dotColor(c)}" title="${esc(c)}"></i>`).join("");
      return `<div class="folder" data-path="${esc((d.path ? d.path + "/" : "") + f.name)}">
        <div style="min-width:0">
          <div class="fname">${esc(f.name)}</div>
          <div class="fmeta">${f.count} ${L("archivos", "files")} · ${fmtSize(f.size)}</div>
        </div>
        <div class="dots">${dots}</div>
      </div>`;
    })
    .join("");
  el.querySelectorAll(".folder").forEach((f) =>
    f.addEventListener("click", () => go(f.dataset.path)));
  applyFoldersLimit();
}

// máscara de dos filas: el resto se despliega con un botón
function applyFoldersLimit() {
  const el = $("#folders"), bar = $("#foldersmore");
  if (!el || !bar) return;
  const items = [...el.children].filter((c) => c.classList.contains("folder"));
  if (!items.length) { bar.hidden = true; return; }
  if (el.offsetParent === null) return;   // vista oculta: se recalcula al mostrarla
  const cols = Math.max(1, getComputedStyle(el).gridTemplateColumns
    .split(/\s+/).filter((x) => x && x !== "none").length);
  const lim = cols * 2;
  const total = items.length;
  if (total <= lim) {
    items.forEach((it) => { it.hidden = false; });
    bar.hidden = true;
    return;
  }
  const abierto = !!state.foldersOpen;
  items.forEach((it, i) => { it.hidden = !abierto && i >= lim; });
  bar.hidden = false;
  if (abierto) {
    bar.innerHTML = `<button class="btn tiny ghost" id="folderscollapse">${esc(L("Ver solo 2 filas", "Show only 2 rows"))}</button>`;
  } else {
    bar.innerHTML = `<button class="btn tiny ghost" id="foldersexpand">${esc(L(`Ver todas las carpetas (${total})`, `Show all folders (${total})`))}</button>
      <span class="dim small">${esc(L(`Se ven 2 filas de ${total} · el resto está desplegable`, `Showing 2 rows of ${total} · the rest is one click away`))}</span>`;
  }
  bar.querySelector("button").onclick = () => {
    state.foldersOpen = !state.foldersOpen;
    applyFoldersLimit();
  };
}

function channelsName(n) {
  return n === 1 ? "mono" : n === 2 ? L("estéreo", "stereo") : n === 6 ? "5.1" : n === 8 ? "7.1"
    : n ? L(`${n} canales`, `${n} channels`) : "";
}

function libTracksHtml(tracks, kind) {
  if (!tracks || !tracks.length) return "—";
  return tracks.map((t) => {
    const q = [];
    if (t.codec) q.push(String(t.codec).toUpperCase());
    if (kind === "audio" && t.channels) q.push(channelsName(t.channels));
    if (kind === "audio" && t.bitrate) q.push(`${Math.round(t.bitrate)} kbps`);
    if (kind === "sub" && t.forced) q.push(L("forzada", "forced"));
    return `<span class="tag ltrack"><b>${esc(langName(t.lang))}</b> · ${esc(q.join(" "))}</span>`;
  }).join(" ");
}

function renderRows(d, append) {
  const tb = $("#rows");
  const labels = d.labels;
  const html = d.files.map((f) => {
    const res = f.width && f.height ? `${f.width}×${f.height}` : "—";
    const bits = f.bit_depth ? `${f.bit_depth}-bit` : "—";
    const hdr = f.hdr ? `<span class="tag ${f.hdr === "DV" ? "dv" : "hdr"}">${esc(f.hdr)}</span>` : "";
    const on = state.selected.has(f.path) ? "checked" : "";
    return `<tr data-idx="${esc(f.path)}" class="${on ? "sel" : ""}">
      <td class="chk"><input type="checkbox" class="pick" data-path="${esc(f.path)}" ${on}></td>
      <td><div class="name"><span title="${esc(f.name)}">${esc(f.name)}</span></div>
        ${state.recursive && f.folder ? `<div class="dim small">${esc(f.folder)}</div>` : ""}</td>
      <td><span class="badge ${codecClass(f.vcodec)}">${esc(codecLabel(f.vcodec, labels))}</span></td>
      <td class="dim">${res}</td>
      <td class="dim">${bits}</td>
      <td>${hdr || '<span class="dim">SDR</span>'}</td>
      <td class="num">${fmtSize(f.size)}</td>
      <td class="dim">${fmtDate(f.mtime)}</td>
      <td class="dim">${fmtDate(f.ctime)}</td>
      <td class="num seedcol${f.seed_below ? " seedwarn" : ""}"${f.seed_seconds == null ? "" :
        ` data-tip="${esc(f.seed_below
          ? t("seed.tipmin", { t: seedDur(f.seed_seconds), d: (d.seed || {}).min_days, n: f.seed_torrent || "?" })
          : t("seed.tip", { t: seedDur(f.seed_seconds), n: f.seed_torrent || "?" }))}"`}>${f.seed_seconds == null
            ? `<span class="dim" title="${esc(t("seed.notorrent"))}">—</span>` : esc(seedDur(f.seed_seconds))}</td>
    </tr>`;
  }).join("");

  // sin cliente de torrents configurado la columna no pinta nada
  const seed = d.seed || {};
  $("#table").classList.toggle("no-seed", !seed.configured);
  const thSeed = document.querySelector('th[data-sort="seed"]');
  if (thSeed) {
    thSeed.dataset.tip = seed.configured && !seed.ok && seed.error
      ? t("seed.errcol", { e: seed.error }) : "";
    thSeed.classList.toggle("seederr", !!(seed.configured && !seed.ok));
  }

  if (append) tb.insertAdjacentHTML("beforeend", html);
  else tb.innerHTML = html;

  tb.querySelectorAll("input.pick").forEach((cb) => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      const p = cb.dataset.path;
      const f = d.files.find((x) => x.path === p);
      if (cb.checked) { state.selected.add(p); state.selSizes.set(p, f?.size || 0); }
      else { state.selected.delete(p); state.selSizes.delete(p); state.allSelView = ""; }
      cb.closest("tr").classList.toggle("sel", cb.checked);
      syncSelectAll();
      renderSelbar();
    });
  });

  tb.querySelectorAll("tr:not(.detail)").forEach((tr) => {
    tr.addEventListener("click", (e) => {
      if (e.target.closest("a") || e.target.tagName === "INPUT") return;
      const prev = tr.nextElementSibling;
      if (prev && prev.classList.contains("detail")) { prev.remove(); return; }
      const f = state.data.files.find((x) => x.path === tr.dataset.idx);
      if (!f) return;
      libDetail(tr, f);
    });
  });

  $("#empty").hidden = d.files.length > 0;
  const shown = append ? state.offset + d.files.length : $$("input.pick").length;
  $("#more").hidden = shown >= d.total;
  syncSelectAll();
  renderSelbar();      // al cambiar de carpeta o filtro, lo marcado puede no estar ya a la vista
}

// Detalle desplegable de un fichero. Si la caché no tiene sus pistas (fila
// escaneada antes de guardarlas), se leen ahora: si no, salía «—» en
// subtítulos aunque el fichero los tuviera.
function libDetail(tr, f) {
  const extra = `codec: <code>${esc(f.vcodec_raw || "—")}</code>${f.vprofile ? " · perfil <code>" + esc(f.vprofile) + "</code>" : ""}` +
    (f.pix_fmt ? ` · pix_fmt <code>${esc(f.pix_fmt)}</code>` : "") +
    (f.fps ? ` · ${f.fps} fps` : "") +
    (f.bitrate ? ` · ${Math.round(f.bitrate / 1000)} kb/s` : "") +
    (f.duration ? ` · ${Math.floor(f.duration / 60)} min` : "") +
    ` · audio x${f.acount}`;
  const audio = (f.audios && f.audios.length)
    ? libTracksHtml(f.audios, "audio")
    : (f.acodecs.length ? f.acodecs.map(a => `<span class="tag">${esc(a)}</span>`).join(" ") : "—");
  const leyendo = f.tracks_ok === false
    ? `<span class="dim">${L("leyendo pistas…", "reading tracks…")}</span>` : null;
  const subs = leyendo || libTracksHtml(f.subs, "sub");
  const old = tr.nextElementSibling;
  if (old && old.classList.contains("detail")) old.remove();
  tr.insertAdjacentHTML("afterend",
    `<tr class="detail"><td colspan="10">
      <div><code>${esc(f.rel)}</code></div>
      <div style="margin-top:4px">${extra}</div>
      <div style="margin-top:5px"><span class="dim">${L("Audio", "Audio")}:</span> ${leyendo || audio}</div>
      <div style="margin-top:3px"><span class="dim">${L("Subtítulos", "Subtitles")}:</span> ${subs}</div>
    </td></tr>`);
  if (f.tracks_ok !== false || f._reading) return;
  f._reading = true;
  fetch("/api/files/tracks", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: f.path }),
  }).then(async (r) => {
    const d = await r.json().catch(() => ({}));
    if (r.ok) Object.assign(f, d, { tracks_ok: true });
    else Object.assign(f, { tracks_ok: true });     // sin datos: se enseña lo que haya
    if (!r.ok) toast(d.detail || L("No se pudieron leer las pistas", "Could not read the tracks"), "bad");
  }).catch(() => { f.tracks_ok = true; }).finally(() => {
    f._reading = false;
    const det = tr.nextElementSibling;
    if (tr.isConnected && det && det.classList.contains("detail")) libDetail(tr, f);
  });
}

function renderFooter(d) {
  const n = d.total;
  const filt = state.codecs.size
    ? L(` · filtrado: ${d.sel_count} archivos, ${fmtSize(d.sel_size)}`,
        ` · filtered: ${d.sel_count} files, ${fmtSize(d.sel_size)}`)
    : "";
  $("#summary").textContent = L(
    `${n} archivo${n === 1 ? "" : "s"} en esta carpeta · ${d.total_count} en el subárbol (${fmtSize(d.total_size)})${filt}`,
    `${n} file${n === 1 ? "" : "s"} in this folder · ${d.total_count} in the subtree (${fmtSize(d.total_size)})${filt}`);
  $("#lastscan").textContent = d.last_scan
    ? L("Último escaneo: ", "Last scan: ") + fmtDate(d.last_scan)
    : L("Sin escaneo todavía", "Not scanned yet");
  $$("#table thead th").forEach((th) => {
    const on = th.dataset.sort === state.sort;
    th.classList.toggle("sorted", on);
    th.classList.toggle("asc", on && state.order !== "desc");
    th.classList.toggle("desc", on && state.order === "desc");
    if (on) th.setAttribute("aria-sort", state.order === "desc" ? "descending" : "ascending");
    else th.removeAttribute("aria-sort");
  });
}

function syncUrl(push = false) {
  const p = new URLSearchParams();
  if (state.path) p.set("p", state.path);
  if (state.codecs.size) p.set("c", [...state.codecs].join(","));
  if (state.recursive) p.set("r", "1");
  if (state.view === "lib") {
    // los filtros de Biblioteca también son navegación: Atrás los deshace
    if (state.q) p.set("q", state.q);
    if (state.sort && state.sort !== "name") p.set("s", state.sort);
    if (state.order && state.order !== "asc") p.set("o", state.order);
    if (state.hideConvertedLib) p.set("h", "1");
  }
  if (state.view && state.view !== "lib") p.set("v", state.view);
  if (state.view === "pending") {
    if (state.pendingScope && state.pendingScope !== "pending") p.set("ps", state.pendingScope);
    if (state.pendingTarget && state.pendingTarget !== "av1") p.set("pt", state.pendingTarget);
    if (state.pendingPreset) p.set("pp", state.pendingPreset);
    if (state.pendingWorker) p.set("pw", state.pendingWorker);
    if (state.hideConvertedPending === false) p.set("ph", "0");
  }
  if (state.view === "queue" && state.jobFilter) p.set("jf", state.jobFilter);
  if (state.view === "queue" && state.jobQ) p.set("jq", state.jobQ);
  if (state.view === "tests" && state.testFilter) p.set("tf", state.testFilter);
  if (state.view === "tests" && state.testQ) p.set("tq", state.testQ);
  const url = p.toString() ? "?" + p.toString() : location.pathname;
  // push solo en la navegación que el usuario pide (carpeta, pestaña o
  // filtro): el botón Atrás/Adelante sale entonces de la historia de esta
  // SPA y no de la web. El resto (refrescos, «Cargar más», sondeos) sigue
  // con replaceState, para no llenar el historial de entradas inútiles.
  if (push) history.pushState({}, "", url);
  else history.replaceState(null, "", url);
}

// clave de los filtros de Biblioteca que van en la URL: si no cambia, no
// merece entrada nueva en el historial (p. ej. repulsar el chip puesto)
const libFilterKey = () => [state.path, state.recursive ? "1" : "0", state.q || "",
  state.sort || "", state.order || "", state.hideConvertedLib ? "1" : "0",
  [...state.codecs].sort().join(",")].join("|");
let _libFilterSeen = libFilterKey();
function pushIfLibChanged() {
  const k = libFilterKey();
  if (k === _libFilterSeen) return;
  _libFilterSeen = k;
  syncUrl(true);
}

function go(path) {
  state.path = path || "";
  state.offset = 0;
  window.scrollTo({ top: 0 });
  _libFilterSeen = libFilterKey();
  syncUrl(true);
  load();
}

/* ---------------- selección ---------------- */
// identifica la vista (carpeta, códecs, búsqueda, subcarpetas) sin paginar
const viewKey = () => params({ offset: 0, limit: 0, sort: "", order: "" });

function syncSelectAll() {
  const boxes = $$("input.pick");
  const all = $("#selectall");
  const checked = boxes.filter((b) => b.checked).length;
  // marcada solo si están todos los de la vista, también los aún no cargados
  const cargados = !state.data || boxes.length >= state.data.total;
  const todos = boxes.length > 0 && checked === boxes.length;
  all.checked = todos && (cargados || state.allSelView === viewKey());
  all.indeterminate = checked > 0 && !all.checked;
}

function markRows(on) {
  $$("input.pick").forEach((cb) => {
    cb.checked = on;
    cb.closest("tr").classList.toggle("sel", on);
  });
}

function renderSelbar() {
  const n = state.selected.size;
  const bar = $("#selbar");
  // en Biblioteca la barra está siempre visible (perfil y máquina a mano);
  // solo se oculta al cambiar de pestaña
  const inLib = state.view === "lib";
  bar.hidden = !inLib;
  document.body.style.paddingBottom = inLib ? "70px" : "";
  $("#convert").disabled = n === 0 || !!state.convertBusy;
  const tb = $("#testconv");
  if (tb) tb.disabled = n === 0;
  if ($("#newpreset")) $("#newpreset").disabled = n === 0;
  $("#clearsel").disabled = n === 0;
  if (n === 0) {
    $("#selcount").textContent = L("Ningún fichero seleccionado", "No files selected");
    return;
  }
  const total = [...state.selected].reduce((acc, p) => acc + (state.selSizes.get(p) || 0), 0);
  // lo marcado en otra carpeta, o con otros filtros, sigue marcado aunque no
  // se vea: se dice, porque «Convertir» lo encola igual
  const aLaVista = new Set($$("input.pick").map((cb) => cb.dataset.path));
  const fuera = state.allSelView === viewKey() ? 0
    : [...state.selected].filter((p) => !aLaVista.has(p)).length;
  const nota = fuera ? L(` · ${fuera} no están en esta lista (otra carpeta o filtro)`,
                         ` · ${fuera} are not in this list (another folder or filter)`) : "";
  $("#selcount").textContent = L(
    `${n} seleccionado${n === 1 ? "" : "s"}${total ? " · " + fmtSize(total) : ""}${nota}`,
    `${n} selected${total ? " · " + fmtSize(total) : ""}${nota}`);
}

$("#selectall").addEventListener("change", async (e) => {
  const all = e.target;
  const on = all.checked;
  all.indeterminate = false;
  // la lista se carga de 300 en 300: se piden todas las rutas de la vista
  // para no quedarse en las que hay en pantalla
  let files = $$("input.pick").map((cb) => ({ path: cb.dataset.path,
    size: state.data?.files.find((f) => f.path === cb.dataset.path)?.size || 0 }));
  if (state.data && state.data.total > files.length) {
    all.disabled = true;
    try {
      const r = await fetch("/api/browse/paths?" + params());
      if (!r.ok) throw new Error(r.status);
      files = (await r.json()).files;
    } catch (err) {
      console.error(err);
      toast(L("No se pudo obtener la lista completa", "Could not get the full list"), "bad");
      syncSelectAll();
      return;
    } finally {
      all.disabled = false;
    }
  }
  files.forEach((f) => {
    if (on) { state.selected.add(f.path); state.selSizes.set(f.path, f.size); }
    else { state.selected.delete(f.path); state.selSizes.delete(f.path); }
  });
  state.allSelView = on ? viewKey() : "";
  markRows(on);
  syncSelectAll();
  renderSelbar();
});

$("#clearsel").addEventListener("click", () => {
  state.selected.clear();
  state.selSizes.clear();
  state.allSelView = "";
  markRows(false);
  syncSelectAll();
  renderSelbar();
});

/* ---------------- presets ---------------- */
async function loadPresets() {
  const r = await fetch("/api/presets");
  const d = await r.json();
  state.presets = d.presets || [];
  // el que tenías elegido se conserva mientras exista; el de por defecto solo
  // al entrar (antes, crear o editar un perfil te lo cambiaba sin avisar)
  if (!state.presets.some((p) => p.full === state.preset)) state.preset = d.default;
  const sel = $("#preset");
  const groups = {};
  for (const p of state.presets) {
    const g = presetGroup(p);
    (groups[g] = groups[g] || []).push(p);
  }
  let html = "";
  for (const [g, items] of Object.entries(groups)) {
    html += `<optgroup label="${esc(g)}">`;
    for (const p of items) {
      const meta = [p.encoder, p.quality != null ? `q${p.quality}` : ""].filter(Boolean).join(" · ");
      html += `<option value="${esc(p.full)}" ${p.full === state.preset ? "selected" : ""}>${esc(p.name)}${meta ? " — " + esc(meta) : ""}</option>`;
    }
    html += "</optgroup>";
  }
  if (!html) html = `<option value="">${L("(sin perfiles)", "(no profiles)")}</option>`;
  html += `<option value="${WIZ_OPTION}">${L("+ Crear perfil para estos ficheros…", "+ Create a profile for these files…")}</option>`;
  sel.innerHTML = html;
  if (!sel.dataset.bound) {
    sel.addEventListener("change", () => {
      if (sel.value === WIZ_OPTION) {
        sel.value = state.preset || "";        // la opción no se queda elegida
        openWizard();
        return;
      }
      state.preset = sel.value;
    });
    sel.dataset.bound = "1";
  }
}

/* ---------------- asistente: perfil para estos ficheros ---------------- */
// Crear un perfil sin salir de la Biblioteca. Propone codificador (de la
// máquina elegida), RF/ICQ (del historial propio o un valor típico, sin
// esperar), resolución, audio y nombre; avisa si ya hay un perfil que sirve.
// Afinar es opcional: usa el motor de «Afinar perfil» con un fichero de la
// selección y enseña el progreso aquí mismo.
const WIZ_OPTION = "__wizard__";
const wiz = { paths: [], d: null, f: {}, dirty: {}, seq: 0, tune: null, timer: null };

const WIZ_GOALS = () => [
  ["quality", L("Máxima calidad", "Best quality"), "99 %"],
  ["balanced", L("Equilibrado", "Balanced"), "98 %"],
  ["saving", L("Máximo ahorro", "Smallest files"), "96 %"],
];
const ENC_LABEL = {
  svt_av1: "SVT-AV1", qsv_av1: "Intel QSV", nvenc_av1: "NVIDIA NVENC", vce_av1: "AMD VCE",
  x265: "x265", qsv_h265: "Intel QSV", nvenc_h265: "NVIDIA NVENC", vce_h265: "AMD VCE", vt_h265: "Apple VideoToolbox",
};

function wizSelectionText(sel) {
  if (!sel || !sel.count) return "";
  const alturas = Object.entries(sel.heights || {}).map(([h, n]) =>
    `${n} ${L("en", "in")} ${h === "0" ? "?" : (h === "480" ? "SD" : h + "p")}`).join(", ");
  const codecs = Object.keys(sel.codecs || {}).map((c) => codecLabel(c, {})).slice(0, 3).join(", ");
  const audio = sel.max_channels > 2
    ? L(`audio hasta ${channelsName(sel.max_channels)}`, `audio up to ${channelsName(sel.max_channels)}`)
    : L("audio estéreo", "stereo audio");
  return `${alturas} · ${codecs} · ${audio}`;
}

function wizBasisText(q, encName) {
  if (!q) return "";
  if (q.basis === "history") {
    return L(`Según ${q.samples} conversiones tuyas medidas con ${encName} (media ${fmtSsim(q.avg_ssim)}).`,
             `From ${q.samples} of your measured conversions with ${encName} (average ${fmtSsim(q.avg_ssim)}).`);
  }
  if (q.basis === "history_one") {
    return L(`Calculado a partir de ${q.samples} conversiones tuyas con ${encName} (media ${fmtSsim(q.avg_ssim)}).`,
             `Worked out from ${q.samples} of your conversions with ${encName} (average ${fmtSsim(q.avg_ssim)}).`);
  }
  return L(`Valor típico: aún no tienes conversiones medidas con ${encName}. Si te quedas corto, la comprobación al 25 % y al 50 % lo detecta.`,
           `Typical value: you have no measured conversions with ${encName} yet. If it falls short, the 25%/50% check catches it.`);
}

async function wizPropose() {
  const seq = ++wiz.seq;
  const f = wiz.f;
  let d;
  try {
    const r = await fetch("/api/presets/wizard", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths: wiz.paths, worker: f.worker, codec: f.codec, goal: f.goal,
                             encoder: f.encoder || null, resolution: f.resolution }),
    });
    d = await r.json();
    if (!r.ok) throw new Error(d.detail || r.status);
  } catch (e) {
    if (seq === wiz.seq) toast(L(`No se pudo preparar la propuesta: ${e.message}`, `Could not prepare the proposal: ${e.message}`), "bad");
    return;
  }
  if (seq !== wiz.seq) return;                  // llegó una respuesta más nueva
  wiz.d = d;
  if (d.worker) f.worker = d.worker;
  if (d.encoder) {
    f.encoder = d.encoder.encoder;
    f.ten_bit = d.encoder.ten_bit;
  }
  // lo que el usuario ha tocado a mano se respeta
  if (!wiz.dirty.quality && d.quality) f.quality = d.quality.quality;
  if (!wiz.dirty.name) f.name = d.name;
  renderWizard();
}

function wizSeg(name, value, options) {
  return `<div class="seg" role="radiogroup">${options.map(([v, txt, sub]) =>
    `<button type="button" class="segb${value === v ? " on" : ""}" data-wseg="${name}" data-v="${esc(v)}" role="radio" aria-checked="${value === v}">${esc(txt)}${sub ? `<small>${esc(sub)}</small>` : ""}</button>`).join("")}</div>`;
}

function wizGoalEstimate(g, sel) {
  const partes = [];
  if (g.size && sel.size) partes.push(`${fmtSize(sel.size)} → ~${fmtSize(g.size)}`);
  if (g.seconds) partes.push(`~${fmtDur(g.seconds)}`);
  return partes.join(" · ");
}

function wizAdvancedSummary(d, f) {
  const enc = `${ENC_LABEL[f.encoder] || f.encoder || ""}${f.ten_bit ? " 10 bits" : ""}`;
  const maq = f.worker === "local" ? localName("este servidor", "this server") : f.worker;
  const res = f.resolution ? L(`máx. ${f.resolution}p`, `max ${f.resolution}p`) : L("misma resolución", "same resolution");
  const audio = f.audio === "opus_stereo" ? L("audio Opus estéreo", "Opus stereo audio") : L("audio copiado", "audio copied");
  return `${enc} · ${d.quality_name || "RF"} ${f.quality}${f.tune ? L(" (se afinará)", " (will be tuned)") : ""} · ${maq} · ${res} · ${audio}`;
}

function renderWizard() {
  const d = wiz.d || {};
  const f = wiz.f;
  const sel = d.selection || {};
  const body = $("#wizbody");
  if (wiz.tune) { renderWizardTune(); return; }
  const encs = d.encoders || [];
  const encName = ENC_LABEL[f.encoder] || f.encoder || "";
  const maquinas = (state.workers && state.workers.length ? state.workers : [{ name: "local" }]);
  const [lo, hi] = d.quality_range || [0, 63];
  const nombres = { quality: L("Máxima calidad", "Best quality"), balanced: L("Equilibrado", "Balanced"),
                    saving: L("Máximo ahorro", "Smallest files") };
  const ayudas = { quality: L("Indistinguible del original", "Indistinguishable from the original"),
                   balanced: L("No se nota la diferencia", "You won't notice the difference"),
                   saving: L("Diferencia fina; ocupa lo mínimo", "Slight difference; smallest size") };
  const similar = (d.similar || [])[0];
  body.innerHTML = `
    <div class="wsel dim small">${esc(wizSelectionText(sel))}${sel.size ? ` · ${fmtSize(sel.size)}` : ""}</div>
    ${similar ? `<div class="wsim">
        <div><b>${similar.for_folder ? L("Ya tienes un perfil hecho para esta carpeta", "You already have a profile made for this folder")
                                      : L("Ya tienes un perfil que sirve", "You already have a profile that fits")}</b>
          <div class="dim small">«${esc(similar.name)}» · ${esc(d.quality_name || "RF")} ${esc(String(similar.quality))}</div></div>
        <div class="wsimbtns"><button type="button" class="btn tiny ghost" data-wuse="${esc(similar.full)}">${L("Solo elegirlo", "Just select it")}</button>
          <button type="button" class="btn tiny" data-wuse="${esc(similar.full)}" data-wgo="1">${L("Usar y convertir", "Use and convert")}</button></div>
      </div>
      <div class="wor dim small"><span>${L("o crea uno nuevo", "or create a new one")}</span></div>` : ""}
    ${d.error ? `<div class="cwarn">${esc(d.error)}</div>` : ""}
    <div class="wq">${L("¿Cuánto quieres ahorrar?", "How much do you want to save?")}</div>
    <div class="wgoals" role="radiogroup">${(d.goals || []).map((g) => `
      <button type="button" class="wgoal${f.goal === g.goal ? " on" : ""}" data-wseg="goal" data-v="${g.goal}" role="radio" aria-checked="${f.goal === g.goal}">
        <span class="wgname"><span>${esc(nombres[g.goal])} <b>${Math.round(g.target * 100)} %</b>${g.goal === "balanced" ? ` <span class="wrec">${L("recomendado", "recommended")}</span>` : ""}</span>
          <small>${esc(ayudas[g.goal])}</small></span>
        <span class="wgest${g.size && sel.size && g.size >= sel.size ? " wbig" : ""}">${esc(wizGoalEstimate(g, sel)) || `<span class="dim">${L("sin datos para estimar", "no data to estimate")}</span>`}
          ${g.size && sel.size && g.size >= sel.size ? `<small>${L("ocuparía más que el original", "would be bigger than the original")}</small>` : ""}</span>
      </button>`).join("")}</div>
    <div class="wrow"><label>${L("Formato", "Format")}</label>${wizSeg("codec", f.codec, [["av1", "AV1", L("ocupa menos", "smaller")], ["hevc", "H.265", L("se ve en más aparatos", "plays on more devices")]])}</div>
    ${d.machine_note ? `<div class="cnote">ℹ ${esc(d.machine_note)}</div>` : ""}
    <details class="wadv"${wiz.adv ? " open" : ""}>
      <summary><span>${L("Más opciones", "More options")}</span><small class="dim">${esc(wizAdvancedSummary(d, f))}</small></summary>
      <div class="wadvbody">
        <div class="wrow"><label for="wizworker">${L("Máquina", "Machine")}</label>
          <select id="wizworker">${maquinas.map((w) => `<option value="${esc(w.name)}"${w.name === f.worker ? " selected" : ""}>${esc(w.name === "local" ? localName("este servidor", "this server") : w.name)}${w.online === false ? L(" (sin conexión)", " (offline)") : ""}</option>`).join("")}</select></div>
        <div class="wrow"><label for="wizenc">${L("Codificador", "Encoder")}</label>
          <select id="wizenc"${encs.length ? "" : " disabled"}>${encs.map((o) =>
            `<option value="${o.encoder}"${o.encoder === f.encoder ? " selected" : ""}>${esc(ENC_LABEL[o.encoder] || o.encoder)}${o.ten_bit ? " · 10 bits" : ""} — ${o.hardware ? L("por hardware, rápido", "hardware, fast") : L("por software, mejor calidad por MB", "software, best quality per MB")}</option>`).join("")}</select></div>
        <div class="wrow"><label>${L("Resolución", "Resolution")}</label>${wizSeg("resolution", f.resolution, [["", L("Mantener", "Keep")], ["1080", L("Máx. 1080p", "Max 1080p")], ["720", L("Máx. 720p", "Max 720p")]])}</div>
        <div class="wrow"><label>${L("Audio", "Audio")}</label><div>${wizSeg("audio", f.audio, [["copy", L("Copiar si se puede", "Copy when possible")], ["opus_stereo", L("Opus estéreo", "Opus stereo")]])}
          <div class="dim small">${f.audio === "opus_stereo"
            ? L("Recodifica todo a Opus estéreo (128 kbps): ideal para cursos y grabaciones.", "Re-encodes everything to stereo Opus (128 kbps): great for courses and recordings.")
            : L("Copia el audio tal cual; lo que el formato no admita pasa a Opus.", "Copies the audio as is; anything the format can't hold becomes Opus.")}</div></div></div>
        <div class="wrow"><label for="wizq">${esc(d.quality_name || "RF")}</label>
          <div><input id="wizq" type="number" step="1" min="${lo}" max="${hi}" value="${esc(String(f.quality ?? ""))}">
            ${wiz.dirty.quality ? ` <button type="button" class="tadd" data-wreset="quality">${L("Volver a lo propuesto", "Back to the suggestion")}</button>` : ""}
            <div class="dim small">${esc(wizBasisText(d.quality, encName))}</div></div></div>
        <div class="wrow"><label for="wizname">${L("Nombre", "Name")}</label><input id="wizname" type="text" maxlength="80" value="${esc(f.name || "")}"></div>
        <label class="wtune"><input type="checkbox" id="wiztune"${f.tune ? " checked" : ""}${sel.sample ? "" : " disabled"}>
          <span>${L(`Afinar el ${d.quality_name || "RF"} antes de convertir`, `Tune the ${d.quality_name || "RF"} before converting`)}
            <span class="dim small wtunehelp">${L(`Prueba varios ${d.quality_name || "RF"} con 3 trozos de «${esc((sel.sample || "").split("/").pop())}» y guarda en el perfil el que da la calidad elegida. Tarda unos minutos.`,
                                              `Tries several ${d.quality_name || "RF"} values on 3 clips of “${esc((sel.sample || "").split("/").pop())}” and saves into the profile the one that gives the chosen quality. Takes a few minutes.`)}</span></span></label>
      </div>
    </details>`;
  const ok = $("#wizok");
  ok.textContent = f.tune ? L("Crear y afinar", "Create and tune") : L("Crear y convertir", "Create and convert");
  ok.disabled = !encs.length;
  $("#wizonly").hidden = !!f.tune;
  $("#wizonly").disabled = !encs.length;
  $("#wizonly").textContent = L("Solo crear", "Just create");
  $("#wizcancel").textContent = L("Cancelar", "Cancel");
  $("#wiznote").textContent = "";
}

// tamaño de los trozos frente a la parte proporcional del original
function tuneSizeTxt(h) {
  if (h.size_ratio == null) return "";
  // mismo redondeo que _tune_pct en el servidor: 101 % o más ya engorda
  const pct = Math.round(h.size_ratio * 100);
  return ` · <span class="${pct > 100 ? "tunebig" : "dim"} tipper" data-tip="${esc(L("Tamaño del fichero que salió con ese RF frente al original", "Size of the file that RF produced vs. the original"))}">${pct} %</span>`;
}

function renderWizardTune() {
  const t = wiz.tune;
  const body = $("#wizbody");
  const hist = (t.history || []).map((h) =>
    `<span class="tunehist${Math.abs(h.ssim - t.target) <= t.margin ? " ok" : ""}">${esc(wiz.d.quality_name || "RF")} ${esc(String(h.quality))} → ${esc(fmtSsim(h.ssim))}${tuneSizeTxt(h)}</span>`).join("");
  const fin = t.status !== "running";
  body.innerHTML = `
    <div class="wtunebox">
      <div><b>${esc(tuneStatusText(t))}</b> · ${L("objetivo", "target")} ${esc(fmtSsim(t.target, null))}</div>
      ${t.status === "running" ? tuneProgressHtml(t) : ""}
      ${hist ? `<div class="tunehistory">${hist}</div>` : ""}
      ${t.status === "done" ? `<div class="cnote">${L(`Guardado en el perfil: ${esc(wiz.d.quality_name || "RF")} <b>${esc(String(t.result_quality))}</b> (${esc(fmtSsim(t.ssim))}).`, `Saved into the profile: ${esc(wiz.d.quality_name || "RF")} <b>${esc(String(t.result_quality))}</b> (${esc(fmtSsim(t.ssim))}).`)}</div>` : ""}
      ${fin && t.status !== "done" ? `<div class="cwarn">${esc(t.message || tuneStatusText(t))}</div>` : ""}
      ${fin ? "" : `<div class="dim small">${L("Puedes cerrar: el RF se guarda en el perfil al terminar (lo ves en Perfiles). Si conviertes antes, se usa el RF propuesto.", "You can close this: the RF is saved into the profile when done (see Perfiles). If you convert before, the suggested RF is used.")}</div>`}
    </div>`;
  $("#wizok").textContent = fin ? L("Convertir ahora", "Convert now") : L("Seguir en segundo plano", "Keep going in the background");
  $("#wizok").disabled = false;
  $("#wizonly").hidden = true;
  $("#wizcancel").textContent = fin ? L("Cerrar", "Close") : L("Cancelar afinado", "Cancel tuning");
  $("#wiznote").textContent = "";
}

async function wizPollTune() {
  clearTimeout(wiz.timer);
  wiz.timer = null;
  if (!wiz.tune) return;
  const visible = !$("#wizmodal").hidden;
  try {
    const d = await (await fetch("/api/tunes?limit=10")).json();
    const t = (d.tunes || []).find((x) => x.id === wiz.tune.id);
    if (t) wiz.tune = t;
    else {
      // ya no está en la lista (reinicio, poda…): dejar de sondear
      wiz.tune = null;
      if (visible) renderWizard();
      return;
    }
  } catch (e) { /* se reintenta */ }
  if (visible) renderWizard();
  if (wiz.tune.status === "running") { wiz.timer = setTimeout(wizPollTune, 2000); return; }
  // terminado (aunque el modal esté cerrado: «seguir en segundo plano»):
  // el RF nuevo al desplegable y aviso si no se está mirando
  await loadPresets();
  if (wiz.tune.status === "done") {
    const rf = `${wiz.d.quality_name || "RF"} ${wiz.tune.result_quality} (${fmtSsim(wiz.tune.ssim)})`;
    toast(visible ? L(`Afinado terminado: ${rf}`, `Tuning finished: ${rf}`)
                  : L(`Afinado terminado en «${wiz.f.name}»: ${rf}`, `Tuning finished for “${wiz.f.name}”: ${rf}`), "ok");
  }
}

function openWizard() {
  const paths = [...state.selected];
  if (!paths.length) {
    toast(L("Marca primero los ficheros para los que quieres el perfil", "First tick the files you want the profile for"), "bad");
    return;
  }
  wiz.paths = paths;
  clearTimeout(wiz.timer);
  wiz.timer = null;
  wiz.d = null;
  wiz.tune = null;
  wiz.dirty = {};
  wiz.adv = false;
  wiz.ret = document.activeElement;
  wiz.f = { goal: "balanced", codec: "av1", worker: state.worker || "local", encoder: null,
            resolution: "", audio: "copy", tune: false };
  $("#wiztitle").textContent = L(`Nuevo perfil para ${paths.length} fichero${paths.length === 1 ? "" : "s"}`,
                                 `New profile for ${paths.length} file${paths.length === 1 ? "" : "s"}`);
  $("#wizbody").innerHTML = `<div class="dim small">${L("Mirando los ficheros…", "Looking at the files…")}</div>`;
  $("#wizok").textContent = L("Crear y elegir", "Create and select");
  $("#wizok").disabled = true;
  $("#wizonly").disabled = true;
  $("#wizcancel").textContent = L("Cancelar", "Cancel");
  $("#wiznote").textContent = "";
  $("#wizmodal").hidden = false;
  $("#wizmodal .modalbox").focus();             // el teclado entra en el diálogo
  wizPropose();
}

function closeWizard() {
  // con un afinado en marcha se sigue escuchando al cerrar: al terminar se
  // refrescan los perfiles y se avisa; si no, se para el sondeo
  if (!(wiz.tune && wiz.tune.status === "running")) {
    clearTimeout(wiz.timer);
    wiz.timer = null;
  }
  const abierto = !$("#wizmodal").hidden;
  $("#wizmodal").hidden = true;
  if (abierto && wiz.ret && document.contains(wiz.ret)) {
    wiz.ret.focus();                            // devuelve el foco a donde estaba
  }
}

// pasa al panel de Convertir con lo elegido (la selección sigue marcada)
function wizConvert() {
  closeWizard();
  $("#convert").click();
}

async function wizCreate(convertir) {
  const f = wiz.f;
  if (!String(f.name || "").trim()) { toast(L("Ponle un nombre al perfil", "Give the profile a name"), "bad"); $("#wizname").focus(); return; }
  const q = String(f.quality ?? "").trim();
  if (!q || !Number.isFinite(Number(q))) {
    toast(L("Pon un RF/ICQ válido", "Enter a valid CRF/ICQ"), "bad");
    wiz.adv = true; renderWizard(); $("#wizq")?.focus(); return;
  }
  const r = await fetch("/api/presets/wizard/create", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fields: { name: f.name.trim(), encoder: f.encoder, ten_bit: f.ten_bit,
                                     quality: f.quality, resolution: f.resolution, audio: f.audio } }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudo crear el perfil", "Could not create the profile"), "bad", 7000); return; }
  // queda elegido, y con la máquina del asistente (la que tiene el codificador)
  state.preset = d.full;
  await loadPresets();
  state.worker = f.worker;
  if ($("#worker")) $("#worker").value = f.worker;
  renderSelbar();
  if (!f.tune) {
    toast(L(`Perfil «${d.name}» creado y elegido`, `Profile “${d.name}” created and selected`), "ok");
    if (convertir) wizConvert(); else closeWizard();
    return;
  }
  try {
    const rt = await fetch("/api/tunes", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset: d.full, path: wiz.d.selection.sample, worker: f.worker,
                             target: wiz.d.target }),
    });
    const dt = await rt.json().catch(() => ({}));
    if (!rt.ok) throw new Error(dt.detail || rt.status);
    wiz.tune = dt.tune;
    renderWizard();
    wizPollTune();
  } catch (e) {
    closeWizard();
    toast(L(`Perfil creado, pero no se pudo afinar: ${e.message}`, `Profile created, but tuning failed: ${e.message}`), "bad", 8000);
  }
}

(() => {
  const body = $("#wizbody");
  body.addEventListener("click", (e) => {
    const seg = e.target.closest("[data-wseg]");
    if (seg) {
      const k = seg.dataset.wseg;
      wiz.f[k] = seg.dataset.v;
      if (k === "audio") { wiz.dirty.audio = true; renderWizard(); return; }
      if (k === "codec") wiz.f.encoder = null;      // el codificador depende del formato
      wizPropose();
      return;
    }
    const use = e.target.closest("[data-wuse]");
    if (use) {
      state.preset = use.dataset.wuse;
      $("#preset").value = state.preset;
      state.worker = wiz.f.worker;
      if ($("#worker")) $("#worker").value = wiz.f.worker;
      if (use.dataset.wgo) { wizConvert(); return; }
      closeWizard();
      toast(L("Perfil elegido", "Profile selected"), "ok");
      return;
    }
    const reset = e.target.closest("[data-wreset]");
    if (reset) { wiz.dirty[reset.dataset.wreset] = false; wizPropose(); }
  });
  body.addEventListener("change", (e) => {
    const id = e.target.id;
    if (id === "wizworker") { wiz.f.worker = e.target.value; wiz.f.encoder = null; wizPropose(); }
    else if (id === "wizenc") { wiz.f.encoder = e.target.value; wiz.dirty.quality = false; wizPropose(); }
    else if (id === "wiztune") { wiz.f.tune = e.target.checked; renderWizard(); }
  });
  body.addEventListener("input", (e) => {
    const id = e.target.id;
    if (id === "wizq") { wiz.f.quality = e.target.value; wiz.dirty.quality = true; }
    else if (id === "wizname") { wiz.f.name = e.target.value; wiz.dirty.name = true; }
  });
  $("#wizclose").addEventListener("click", closeWizard);
  $("#wizcancel").addEventListener("click", async () => {
    if (wiz.tune && wiz.tune.status === "running") {
      await fetch(`/api/tunes/${wiz.tune.id}`, { method: "DELETE" }).catch(() => null);
      toast(L("Afinado cancelado: el perfil se queda con el RF propuesto", "Tuning cancelled: the profile keeps the suggested RF"));
    }
    closeWizard();
  });
  body.addEventListener("toggle", (e) => {
    if (e.target.classList && e.target.classList.contains("wadv")) wiz.adv = e.target.open;
  }, true);
  const crear = async (convertir) => {
    const b = $("#wizok"), o = $("#wizonly");
    b.disabled = o.disabled = true;
    try { await wizCreate(convertir); } finally {
      const hay = !!(wiz.d && (wiz.d.encoders || []).length);
      if (!$("#wizmodal").hidden && !wiz.tune) b.disabled = o.disabled = !hay;
    }
  };
  $("#wizok").addEventListener("click", () => {
    if (wiz.tune) {
      if (wiz.tune.status === "running") closeWizard();   // sigue en segundo plano
      else wizConvert();                                  // afinado: a convertir
      return;
    }
    crear(true);
  });
  $("#wizonly").addEventListener("click", () => crear(false));
  $("#newpreset").addEventListener("click", openWizard);
  // Escape cierra desde cualquier sitio del diálogo (el foco puede estar en
  // un botón que se acaba de repintar); los clics sí van acotados al cuerpo
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#wizmodal").hidden) closeWizard();
  });
})();

/* ---------------- máquinas ---------------- */
async function loadWorkers() {
  let d = {};
  try {
    d = await (await fetch("/api/workers")).json();
  } catch (e) { return; }
  state.workers = d.workers || [];
  fillPendingWorker();
  const sel = $("#worker");
  if (!sel) return;
  const prev = sel.value || state.worker;
  sel.innerHTML = state.workers.map((w) => {
    const st = w.online ? "" : L(" (sin conexión)", " (offline)");
    const cur = "";   // el % vive en la cola y en el tooltip; aquí solo estorba
    const title = (w.running || 0) > 1
      ? L(`Convirtiendo ${w.running} de ${w.slots} a la vez`, `Converting ${w.running} of ${w.slots} at once`)
      : w.current
      ? L(`Convirtiendo ${w.current.name} (${Math.round(w.current.progress || 0)} %)`,
          `Converting ${w.current.name} (${Math.round(w.current.progress || 0)} %)`)
      : (w.online ? L("Sin trabajo ahora mismo", "Idle right now") : L("Sin conexión", "Offline"));
    const label = w.name === "local" ? esc(`${localName("Esta máquina", "This machine")}${cur}`) : `${esc(w.name)}${st}${cur}`;
    return `<option value="${esc(w.name)}" title="${esc(title)}" ${w.name === prev ? "selected" : ""}>${label}</option>`;
  }).join("") || `<option value="local">${esc(localName("Esta máquina", "This machine"))}</option>`;
  state.worker = sel.value || "local";
  if (!sel.dataset.bound) {
    sel.addEventListener("change", () => { state.worker = sel.value; });
    sel.dataset.bound = "1";
  }
}

/* ---------------- convertir ---------------- */
// Antes de encolar se enseña qué pistas de audio y subtítulos tendrá cada
// salida con el perfil elegido: un perfil sin audio se descubría al verificar
// la conversión, horas después.
// Se comprueban TODOS los ficheros, por tandas (el servidor lee cada una
// con varios ffprobe a la vez), y el resultado se agrupa: lo que hace la
// mayoría y, aparte, los que salen distinto. Con 1000 ficheros marcados no
// sirve de nada ver solo los 10 primeros. Tandas pequeñas: la barra avanza
// a menudo.
const PREVIEW_CHUNK = 50;

// barra de progreso encima de la de selección (como la del escaneo)
function previewProgress(done, total) {
  const bar = $("#selprog");
  if (done == null) { bar.hidden = true; return; }
  bar.hidden = false;
  $("#selprog-fill").style.width = (total ? Math.round(done * 100 / total) : 0) + "%";
  $("#selprog-text").textContent = L(
    `Comprobando pistas de audio y subtítulos · ${done}/${total}`,
    `Checking audio and subtitle tracks · ${done}/${total}`);
}

async function tracksPreview(paths) {
  try {
    return await tracksPreviewRun(paths);
  } finally {
    previewProgress(null);
  }
}

async function tracksPreviewRun(paths) {
  const res = { items: [], unchecked: 0, machine_problem: "" };
  for (let i = 0; i < paths.length; i += PREVIEW_CHUNK) {
    previewProgress(i, paths.length);
    const chunk = paths.slice(i, i + PREVIEW_CHUNK);
    try {
      const r = await fetch("/api/jobs/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths: chunk, preset: state.preset, worker: state.worker }),
      });
      if (!r.ok) { if (i === 0) return null; res.unchecked += paths.length - i; break; }
      const d = await r.json();
      if (d.machine_problem) return d;   // la máquina no puede con el perfil: ni seguir
      res.items.push(...(d.items || []));
      res.unchecked += d.unchecked || 0;
      if (d.track_options) res.track_options = d.track_options;
    } catch (e) {
      if (i === 0) return null;          // sin comprobación: se encola como antes
      res.unchecked += paths.length - i;
      break;
    }
  }
  return res;
}

/* ---------------- selector de pistas ---------------- */
// Antes de encolar (y en los trabajos en cola) se eligen las pistas de cada
// fichero y cómo sale cada audio, como en la pestaña de audio de HandBrake.
// Lo marcado de partida es lo que haría el perfil; si no se toca nada, manda
// el perfil (no se guarda selección). Ficheros con las mismas pistas van en
// un mismo grupo y se deciden juntos.
const COPYABLE = { aac: "aac", ac3: "ac3", eac3: "eac3", dts: "dts", truehd: "truehd",
                   mp3: "mp3", mp2: "mp2", flac: "flac", opus: "opus" };
const ENC_NAME = { opus: "Opus", av_aac: "AAC", eac3: "E-AC3", ac3: "AC3", flac24: "FLAC",
                   mp3: "MP3", vorbis: "Vorbis" };
const MIX_CH = { mono: 1, stereo: 2, dpl2: 2, "5point1": 6, "6point1": 7, "7point1": 8 };
const ENC_MAX_CH = { ac3: 6, av_aac: 6, mp3: 2 };
const BR_STEPS = [64, 96, 128, 160, 192, 224, 256, 320, 384, 448, 512, 640, 768, 1024, 1536];

function mixName(m) {
  return { mono: "mono", stereo: L("estéreo", "stereo"), dpl2: "Dolby PL II", "5point1": "5.1",
           "6point1": "6.1", "7point1": "7.1" }[m] || m;
}

function copyTarget(t) {
  if (t.codec === "dts" && /HD|MA|X/i.test(t.profile || "")) return "dtshd";
  return COPYABLE[t.codec] || null;
}

function codecName(t) {
  const c = copyTarget(t);
  return c === "dtshd" ? "DTS-HD" : String(t.codec || "?").toUpperCase();
}

function canCopy(t, opts) {
  const c = copyTarget(t);
  return !!c && !(opts.no_copy_mp4 || []).includes(c);
}

function isCommentary(t) {
  return !!t.comment || /coment|commentar|kommentar/i.test(t.title || "");
}

function defaultMix(enc, ch) {
  const c = Math.min(Number(ch) || 2, ENC_MAX_CH[enc] || 8);
  return c >= 8 ? "7point1" : c >= 6 ? "5point1" : c === 1 ? "mono" : "stereo";
}

function defaultBr(opts, enc, mix) {
  return ((opts.bitrates || {})[enc] || {})[mix] || null;
}

function mixChoices(enc, srcCh) {
  const tope = Math.min(Math.max(2, Number(srcCh) || 2), ENC_MAX_CH[enc] || 8);
  return Object.keys(MIX_CH).filter((m) => MIX_CH[m] <= tope);
}

// lo que haría el perfil, en formato selección
function selFromPlan(item, opts) {
  const audio = (item.audio_out || []).filter((a) => a.n).map((a, i) => {
    const t = (item.audio_src || [])[a.n - 1] || {};
    const enc = a.enc === "copy" ? "copy" : ((opts.encoders || []).includes(a.enc) ? a.enc : "av_aac");
    const mix = enc === "copy" ? "none" : (MIX_CH[a.mix] ? a.mix : defaultMix(enc, t.channels));
    const br = enc === "copy" || enc === "flac24" ? null : (a.br || defaultBr(opts, enc, mix));
    return { n: a.n, enc, mix, br, main: i === 0 };
  });
  const subs = (item.subs_out || []).filter((x) => x.n)
    .map((x) => ({ n: x.n, burn: x.how === "quemado", forced: false, default: false }));
  return { audio, subs };
}

// una selección guardada (la del servidor) al formato del panel
function selFromSaved(sel) {
  return {
    audio: (sel.audio || []).map((a, i) => ({ ...a, main: i === 0 })),
    subs: (sel.subs || []).map((x) => ({ ...x })),
  };
}

// lo que se manda: la principal primero, sin campos del panel
function selFinal(sel) {
  const a = sel.audio.slice();
  const i = a.findIndex((x) => x.main);
  if (i > 0) a.unshift(a.splice(i, 1)[0]);
  return {
    audio: a.map(({ n, enc, br, mix }) => ({ n, enc, br: br || null, mix })),
    subs: sel.subs.slice().sort((x, y) => x.n - y.n)
      .map(({ n, burn, forced, default: d }) => ({ n, burn: !!burn, forced: !!forced, default: !!d })),
  };
}

function selSame(x, y) {
  return JSON.stringify(selFinal(x)) === JSON.stringify(selFinal(y));
}

// El título de la pista no separa grupos («Castellano» y «Español» son lo
// mismo); solo cuenta si la pista es un comentario.
function srcSignature(item) {
  return JSON.stringify([
    (item.audio_src || []).map((t) => [t.lang, t.codec, t.channels, t.profile || "", isCommentary(t)]),
    (item.subs_src || []).map((t) => [t.lang, t.codec, !!t.forced]),
    item.key || ""]);
}

function selSummary(g) {
  const src = g.sample.audio_src || [];
  const ss = g.sample.subs_src || [];
  const a = selFinal(g.sel).audio.map((x, i) => {
    const t = src[x.n - 1] || {};
    const sale = x.enc === "copy" ? L("copia", "copy") : `${ENC_NAME[x.enc] || x.enc} ${mixName(x.mix)}${x.br ? " " + x.br : ""}`;
    return `${i === 0 ? "★ " : ""}${esc(langName(t.lang))} ${esc(codecName(t))} → ${esc(sale)}`;
  });
  const s = selFinal(g.sel).subs.map((x) => {
    const t = ss[x.n - 1] || {};
    const extra = x.burn ? L(" (quemado)", " (burned)") : x.forced ? L(" (solo forzados)", " (forced only)") : "";
    return esc(langName(t.lang) + extra);
  });
  return `${L("Audio", "Audio")}: <b>${a.join(", ") || L("NINGUNO", "NONE")}</b> · `
    + `${L("Subtítulos", "Subtitles")}: <b>${s.join(", ") || L("ninguno", "none")}</b>`;
}

function trackGroupHtml(g, gi, opts) {
  const it = g.sample;
  const src = it.audio_src || [];
  const ss = it.subs_src || [];
  const manual = !selSame(g.sel, g.plan);
  const nombres = g.names.slice(0, 3).join(", ") + (g.names.length > 3 ? L(` y ${g.names.length - 3} más`, ` and ${g.names.length - 3} more`) : "");
  const cab = g.names.length > 1
    ? L(`${g.names.length} ficheros con las mismas pistas`, `${g.names.length} files with the same tracks`) + ` <span class="dim small">(${esc(nombres)})</span>`
    : esc(nombres);
  const audioRows = src.map((t) => {
    const outs = g.sel.audio.map((a, i) => ({ a, i })).filter((o) => o.a.n === t.n);
    const on = outs.length > 0;
    const info = [codecName(t), channelsName(t.channels), t.br ? `${t.br} kbps` : ""].filter(Boolean).join(" · ");
    const outsHtml = outs.map(({ a, i }) => {
      const encOpts = [canCopy(t, opts) ? `<option value="copy"${a.enc === "copy" ? " selected" : ""}>${L("Copiar", "Copy")} (${esc(codecName(t))})</option>` : ""]
        .concat((opts.encoders || []).filter((e) => e !== "copy").map((e) =>
          `<option value="${e}"${a.enc === e ? " selected" : ""}>${ENC_NAME[e] || e}</option>`)).join("");
      const mixes = a.enc === "copy" ? "" : `<select data-tact="mix" data-g="${gi}" data-i="${i}" title="${esc(L("Canales de salida", "Output channels"))}">${
        mixChoices(a.enc, t.channels).map((m) => `<option value="${m}"${a.mix === m ? " selected" : ""}>${mixName(m)}</option>`).join("")}</select>`;
      const brs = (a.enc === "copy" || a.enc === "flac24") ? "" : `<select data-tact="br" data-g="${gi}" data-i="${i}" title="${esc(L("Bitrate", "Bitrate"))}">${
        [...new Set(BR_STEPS.concat(a.br ? [a.br] : []))].sort((x, y) => x - y)
          .map((b) => `<option value="${b}"${Number(a.br) === b ? " selected" : ""}>${b} kbps</option>`).join("")}</select>`;
      return `<div class="tout">
        <button class="tmain${a.main ? " on" : ""}" data-tact="main" data-g="${gi}" data-i="${i}" title="${esc(L("Pista principal: la que suena al reproducir", "Main track: the one that plays by default"))}">★</button>
        <select data-tact="enc" data-g="${gi}" data-i="${i}">${encOpts}</select>${mixes}${brs}
        ${outs.length > 1 ? `<button class="tdel" data-tact="del" data-g="${gi}" data-i="${i}" title="${esc(L("Quitar esta versión", "Remove this version"))}">✕</button>` : ""}
      </div>`;
    }).join("");
    return `<div class="trow${on ? "" : " off"}">
      <input type="checkbox" data-tact="asrc" data-g="${gi}" data-n="${t.n}"${on ? " checked" : ""}>
      <div class="tsrc">#${t.n} · <b>${esc(langName(t.lang))}</b> · ${esc(info)}${t.default ? ` <small>${L("por defecto en el original", "default in the original")}</small>` : ""}
        ${t.title ? `<small class="ttitle">«${esc(t.title)}»</small>` : ""}${isCommentary(t) ? `<small>💬 ${L("comentario", "commentary")}</small>` : ""}</div>
      <div class="touts">${on ? outsHtml + `<button class="tadd" data-tact="add" data-g="${gi}" data-n="${t.n}">+ ${L("otra versión de esta pista", "another version of this track")}</button>` : `<span class="dim small">${L("no sale", "dropped")}</span>`}</div>
    </div>`;
  }).join("") || `<div class="dim small">${L("El fichero no tiene audio.", "The file has no audio.")}</div>`;
  // «solo los forzados» filtra frase a frase: solo existe en subtítulos de imagen
  const esImagen = (t) => (opts.bitmap_subs || []).includes(t.codec);
  const imagenMp4 = (t) => (opts.format || "").endsWith("mp4") && esImagen(t);
  const subRows = ss.map((t) => {
    const x = g.sel.subs.find((y) => y.n === t.n);
    const modo = !x ? "" : x.burn ? "burn" : x.forced ? "forced" : "copy";
    const soloQuemar = imagenMp4(t);
    return `<div class="trow${x ? "" : " off"}">
      <input type="checkbox" data-tact="ssrc" data-g="${gi}" data-n="${t.n}"${x ? " checked" : ""}>
      <div class="tsrc">#${t.n} · <b>${esc(langName(t.lang))}</b> · ${esc(String(t.codec || "?").replace("hdmv_pgs_subtitle", "PGS").replace("subrip", "SRT").toUpperCase())}${t.forced ? ` · ${L("forzados", "forced")}` : ""}
        ${t.title ? `<small class="ttitle">«${esc(t.title)}»</small>` : ""}</div>
      <div class="touts">${x ? `<div class="tout">
        <select data-tact="smode" data-g="${gi}" data-n="${t.n}">
          ${soloQuemar ? "" : `<option value="copy"${modo === "copy" ? " selected" : ""}>${L("Copiar", "Copy")}</option>`}
          ${esImagen(t) && !soloQuemar ? `<option value="forced"${modo === "forced" ? " selected" : ""}>${L("Solo los forzados", "Forced only")}</option>` : ""}
          <option value="burn"${modo === "burn" ? " selected" : ""}>${L("Quemar en la imagen", "Burn into the picture")}</option>
        </select>
        ${x.burn ? "" : `<label class="small"><input type="checkbox" data-tact="sdef" data-g="${gi}" data-n="${t.n}"${x.default ? " checked" : ""}> ${L("activados al reproducir", "on by default")}</label>`}
      </div>` : `<span class="dim small">${soloQuemar ? L("MP4 no admite subtítulos de imagen: solo quemados", "MP4 cannot hold image subtitles: burn only") : L("no sale", "dropped")}</span>`}</div>
    </div>`;
  }).join("") || `<div class="dim small">${L("El fichero no tiene subtítulos.", "The file has no subtitles.")}</div>`;
  const avisos = [];
  if (g.note) avisos.push(g.note);
  if (src.length && !g.sel.audio.length) avisos.push(L("La salida NO tendrá audio.", "The output will have NO audio."));
  if (!manual) (it.warnings || []).forEach((w) => avisos.push(w));
  return `<details class="tgroup${manual ? " manual" : ""}" data-g="${gi}"${g.open ? " open" : ""}>
    <summary><span class="tgname">${cab}${manual ? `<span class="tagsel">${L("elegido a mano", "picked by hand")}</span>` : ""}</span>
      <span class="tgsum">${selSummary(g)}</span></summary>
    <div class="tsec"><h4>${L("Audio", "Audio")}</h4>${audioRows}</div>
    <div class="tsec"><h4>${L("Subtítulos", "Subtitles")}</h4>${subRows}</div>
    ${avisos.map((w) => `<div class="twarn">⚠ ${esc(w)}</div>`).join("")}
    ${manual ? `<div class="tsec"><button class="btn tiny ghost" data-tact="reset" data-g="${gi}">${L("Volver a lo del perfil", "Back to the profile's choice")}</button></div>` : ""}
  </details>`;
}

const tracksUI = { groups: [], opts: {}, done: null, onOk: null, rules: null };

// ¿Copiaría el perfil esta pista? (su AudioCopyMask; vacía = todo lo copiable)
function profileCopies(t, opts) {
  if (!opts.profile_copies || !canCopy(t, opts)) return false;
  const mask = opts.copy_mask || [];
  if (!mask.length) return true;
  const c = copyTarget(t);
  return mask.includes(c) || (c === "dtshd" && mask.includes("dts")) || (c === "dts" && mask.includes("dtshd"));
}

function rulesDefault() {
  return { alang: [], main: "", noComment: true, reenc: "", mix: "src", slang: [], sforced: false };
}

// Aplica las reglas «para todos» a un grupo, partiendo de lo del perfil.
// Devuelve la selección y una nota si hubo que improvisar.
function applyRules(g, r, opts) {
  const src = g.sample.audio_src || [];
  const ss = g.sample.subs_src || [];
  const plan = JSON.parse(JSON.stringify(g.plan));
  let nota = "";
  const salida = (t) => {
    const copia = profileCopies(t, opts);
    const enc = copia ? "copy" : ((opts.encoders || []).includes("opus") ? "opus" : "av_aac");
    const mix = copia ? "none" : defaultMix(enc, t.channels);
    return { n: t.n, enc, mix, br: copia ? null : defaultBr(opts, enc, mix), main: false };
  };
  let audio = plan.audio;
  if (r.alang.length) {
    audio = [];
    r.alang.forEach((lang) => {
      const delPerfil = plan.audio.filter((a) => (src[a.n - 1] || {}).lang === lang);
      if (delPerfil.length) { audio.push(...delPerfil); return; }
      const t = src.find((x) => x.lang === lang && !(r.noComment && isCommentary(x)));
      if (t) audio.push(salida(t));
    });
  }
  if (r.noComment) {
    const sin = audio.filter((a) => !isCommentary(src[a.n - 1] || {}));
    if (sin.length || !audio.length) audio = sin;
  }
  if (!audio.length && src.length) {
    const t = src.find((x) => !isCommentary(x)) || src[0];
    audio = [salida(t)];
    nota = L(`No tiene audio en ${r.alang.map(langName).join(", ")}: se deja la primera pista (${langName(t.lang)}).`,
             `No audio in ${r.alang.map(langName).join(", ")}: keeping the first track (${langName(t.lang)}).`);
  }
  if (r.reenc) {
    audio.forEach((a) => {
      if (a.enc === "copy") return;
      const t = src[a.n - 1] || {};
      a.enc = r.reenc;
      const opciones = mixChoices(a.enc, t.channels);
      a.mix = r.mix !== "src" && opciones.includes(r.mix) ? r.mix : defaultMix(a.enc, t.channels);
      a.br = a.enc === "flac24" ? null : defaultBr(opts, a.enc, a.mix);
    });
  }
  audio.forEach((a) => { a.main = false; });
  const principal = (r.main && audio.find((a) => (src[a.n - 1] || {}).lang === r.main)) || audio[0];
  if (principal) principal.main = true;

  const mp4 = (opts.format || "").endsWith("mp4");
  const imagen = (t) => mp4 && (opts.bitmap_subs || []).includes(t.codec);
  let subs = plan.subs;
  if (r.slang.length) {
    subs = [];
    r.slang.forEach((lang) => {
      ss.filter((t) => t.lang === lang).forEach((t) => {
        const delPerfil = plan.subs.find((x) => x.n === t.n);
        if (delPerfil) subs.push(delPerfil);
        else if (!imagen(t)) subs.push({ n: t.n, burn: false, forced: false, default: false });
      });
    });
  }
  if (r.sforced) {
    // solo los forzados, por idioma: la pista marcada como forzada si la hay;
    // si no, una de imagen (PGS/VobSub) con el filtro de HandBrake, que va
    // frase a frase. En texto (SRT, ASS) no hay frases forzadas: ese idioma
    // se queda sin subtítulos (si no, saldría una pista vacía)
    const idiomas = [...new Set(subs.map((x) => (ss[x.n - 1] || {}).lang))];
    const sinForzados = [];
    subs = idiomas.map((lang) => {
      const deEse = subs.filter((x) => (ss[x.n - 1] || {}).lang === lang);
      const marcada = deEse.find((x) => (ss[x.n - 1] || {}).forced);
      if (marcada) return { ...marcada, forced: false };
      const imagen = deEse.find((x) => (opts.bitmap_subs || []).includes((ss[x.n - 1] || {}).codec));
      if (imagen) return { ...imagen, forced: !imagen.burn };
      sinForzados.push(langName(lang));
      return null;
    }).filter(Boolean);
    if (sinForzados.length) {
      nota = (nota ? nota + " " : "") + L(`Sin subtítulos forzados en ${sinForzados.join(", ")}: se quitan.`,
                                          `No forced subtitles in ${sinForzados.join(", ")}: dropped.`);
    }
  }
  return { sel: { audio, subs }, nota };
}

function langsIn(groups, campo) {
  const cuenta = new Map();
  groups.forEach((g) => {
    const vistos = new Set((g.sample[campo] || []).map((t) => t.lang));
    vistos.forEach((l) => cuenta.set(l, (cuenta.get(l) || 0) + g.names.length));
  });
  return [...cuenta.entries()].sort((x, y) => y[1] - x[1]);
}

function rulesBarHtml() {
  const gs = tracksUI.groups;
  if (gs.length < 2) return "";
  const r = tracksUI.rules || rulesDefault();
  const total = gs.reduce((n, g) => n + g.names.length, 0);
  const chips = (lista, campo) => lista.map(([l, n]) =>
    `<label class="rchip${r[campo].includes(l) ? " on" : ""}"><input type="checkbox" data-rule="${campo}" value="${esc(l)}"${r[campo].includes(l) ? " checked" : ""}>${esc(langName(l))} <small>${n === total ? L("todos", "all") : n}</small></label>`).join("");
  const alangs = langsIn(gs, "audio_src");
  const slangs = langsIn(gs, "subs_src");
  const encs = (tracksUI.opts.encoders || []).filter((e) => e !== "copy");
  const manuales = gs.filter((g) => !selSame(g.sel, g.plan)).length;
  return `<div class="rulesbar">
    <div class="rhead"><b>${L("Para todos", "For all")}</b>
      <span class="dim small">${L(`${gs.length} grupos · ${total} ficheros`, `${gs.length} groups · ${total} files`)}${manuales ? L(` · ${manuales} elegidos a mano`, ` · ${manuales} picked by hand`) : ""}</span>
      <span class="rtools"><button class="tadd" data-rule-act="open">${L("Desplegar todos", "Expand all")}</button> · <button class="tadd" data-rule-act="close">${L("Plegar todos", "Collapse all")}</button></span></div>
    <div class="rline"><span class="rlab">${L("Audio en", "Audio in")}</span>${chips(alangs, "alang")}
      <span class="dim small">${r.alang.length ? "" : L("(sin marcar: los del perfil)", "(none ticked: the profile's)")}</span></div>
    <div class="rline"><span class="rlab">${L("Principal", "Main")}</span>
      <select data-rule="main"><option value="">${L("la primera del fichero", "the file's first")}</option>${alangs.map(([l]) => `<option value="${esc(l)}"${r.main === l ? " selected" : ""}>${esc(langName(l))}</option>`).join("")}</select>
      <label class="small"><input type="checkbox" data-rule="noComment"${r.noComment ? " checked" : ""}> ${L("quitar comentarios", "drop commentary")}</label></div>
    <div class="rline"><span class="rlab">${L("Lo que no se copia", "What isn't copied")}</span>
      <select data-rule="reenc"><option value="">${L("como el perfil", "as the profile")}</option>${encs.map((e) => `<option value="${e}"${r.reenc === e ? " selected" : ""}>${ENC_NAME[e] || e}</option>`).join("")}</select>
      ${r.reenc ? `<select data-rule="mix"><option value="src"${r.mix === "src" ? " selected" : ""}>${L("canales del original", "original channels")}</option>${["7point1", "5point1", "stereo"].map((m) => `<option value="${m}"${r.mix === m ? " selected" : ""}>${mixName(m)}</option>`).join("")}</select>
      <span class="dim small">${L("bitrate según códec y canales", "bitrate by codec and channels")}</span>` : ""}</div>
    <div class="rline"><span class="rlab">${L("Subtítulos en", "Subtitles in")}</span>${chips(slangs, "slang") || `<span class="dim small">${L("ninguno tiene", "none have any")}</span>`}
      <label class="small"><input type="checkbox" data-rule="sforced"${r.sforced ? " checked" : ""}> ${L("solo los forzados", "forced only")}</label></div>
    <div class="rline"><button class="btn tiny" data-rule-act="apply">${L("Aplicar a todos los grupos", "Apply to every group")}</button>
      <button class="btn tiny ghost" data-rule-act="reset">${L("Todos como el perfil", "All as the profile")}</button>
      <span class="dim small">${L("Luego puedes retocar cualquier grupo.", "You can still tweak any group afterwards.")}</span></div>
  </div>`;
}

function renderTracksPanel() {
  $("#tracksbody").innerHTML = rulesBarHtml()
    + tracksUI.groups.map((g, gi) => trackGroupHtml(g, gi, tracksUI.opts)).join("");
}

function rulesInput(el) {
  const r = tracksUI.rules || (tracksUI.rules = rulesDefault());
  const k = el.dataset.rule;
  if (k === "alang" || k === "slang") {
    r[k] = el.checked ? [...new Set(r[k].concat(el.value))] : r[k].filter((x) => x !== el.value);
  } else if (k === "noComment" || k === "sforced") r[k] = el.checked;
  else r[k] = el.value;
  renderTracksPanel();
}

function rulesAction(act) {
  const gs = tracksUI.groups;
  if (act === "open" || act === "close") gs.forEach((g) => { g.open = act === "open"; });
  else if (act === "reset") gs.forEach((g) => { g.sel = JSON.parse(JSON.stringify(g.plan)); g.note = ""; });
  else if (act === "apply") {
    const r = tracksUI.rules || rulesDefault();
    let notas = 0;
    gs.forEach((g) => {
      const res = applyRules(g, r, tracksUI.opts);
      g.sel = res.sel;
      g.note = res.nota;
      if (res.nota) { notas += 1; g.open = true; }
    });
    toast(notas ? L(`Aplicado. ${notas} grupo(s) con aviso: están desplegados.`, `Applied. ${notas} group(s) with a notice are expanded.`)
                : L("Aplicado a todos los grupos", "Applied to every group"), notas ? "" : "ok");
  }
  renderTracksPanel();
}

function tracksAction(el) {
  const g = tracksUI.groups[Number(el.dataset.g)];
  if (!g) return;
  const opts = tracksUI.opts;
  const src = g.sample.audio_src || [];
  const act = el.dataset.tact;
  const n = Number(el.dataset.n);
  const i = Number(el.dataset.i);
  const a = g.sel.audio[i];
  const arreglaMain = () => {
    if (g.sel.audio.length && !g.sel.audio.some((x) => x.main)) g.sel.audio[0].main = true;
  };
  const nueva = (t, preferCopy) => {
    const enc = preferCopy && canCopy(t, opts) ? "copy"
      : ((opts.encoders || []).includes("opus") ? "opus" : "av_aac");
    const mix = enc === "copy" ? "none" : defaultMix(enc, t.channels);
    return { n: t.n, enc, mix, br: enc === "copy" ? null : defaultBr(opts, enc, mix), main: false };
  };
  if (act === "asrc") {
    if (el.checked) g.sel.audio.push(nueva(src[n - 1], true));
    else g.sel.audio = g.sel.audio.filter((x) => x.n !== n);
    arreglaMain();
  } else if (act === "add") {
    g.sel.audio.push({ ...nueva(src[n - 1], false), enc: "av_aac", mix: "stereo",
                       br: defaultBr(opts, "av_aac", "stereo") });
  } else if (act === "del" && a) {
    g.sel.audio.splice(i, 1);
    arreglaMain();
  } else if (act === "main" && a) {
    g.sel.audio.forEach((x) => { x.main = x === a; });
  } else if (act === "enc" && a) {
    const t = src[a.n - 1] || {};
    a.enc = el.value;
    if (a.enc === "copy") { a.mix = "none"; a.br = null; }
    else {
      if (!mixChoices(a.enc, t.channels).includes(a.mix)) a.mix = defaultMix(a.enc, t.channels);
      a.br = a.enc === "flac24" ? null : defaultBr(opts, a.enc, a.mix);
    }
  } else if (act === "mix" && a) {
    a.mix = el.value;
    a.br = a.enc === "flac24" ? null : defaultBr(opts, a.enc, a.mix);
  } else if (act === "br" && a) {
    a.br = Number(el.value) || null;
  } else if (act === "ssrc") {
    const t = (g.sample.subs_src || [])[n - 1] || {};
    const imagenMp4 = (opts.format || "").endsWith("mp4") && (opts.bitmap_subs || []).includes(t.codec);
    if (el.checked) {
      const otraQuemada = g.sel.subs.some((x) => x.burn);
      if (imagenMp4 && otraQuemada) { el.checked = false; toast(L("Solo se puede quemar una pista", "Only one track can be burned in"), "bad"); return; }
      g.sel.subs.push({ n, burn: imagenMp4, forced: false, default: false });
    } else g.sel.subs = g.sel.subs.filter((x) => x.n !== n);
  } else if (act === "smode") {
    const x = g.sel.subs.find((y) => y.n === n);
    if (!x) return;
    if (el.value === "burn") g.sel.subs.forEach((y) => { if (y !== x && y.burn) { y.burn = false; } });
    x.burn = el.value === "burn";
    x.forced = el.value === "forced";
    if (x.burn) x.default = false;
    // una pista de imagen en MP4 que deja de quemarse no cabe: fuera
    g.sel.subs = g.sel.subs.filter((y) => !(y.burn === false && (opts.format || "").endsWith("mp4")
      && (opts.bitmap_subs || []).includes(((g.sample.subs_src || [])[y.n - 1] || {}).codec)));
  } else if (act === "sdef") {
    g.sel.subs.forEach((y) => { y.default = y.n === n ? el.checked : false; });
  } else if (act === "reset") {
    g.sel = JSON.parse(JSON.stringify(g.plan));
  } else return;
  g.note = "";
  renderTracksPanel();
}

// Abre el panel. `groups`: [{names, sample, plan, sel, items}]. `onOk(groups)`
// devuelve un error (texto) para seguir en el panel, o null para cerrarlo.
// Avisos de HDR / Dolby Vision de la previsualización, agrupados por mensaje
// (`clave` = «hdr») o lo que la app hará por su cuenta (`clave` = «info»)
function hdrWarningsHtml(items, clave = "hdr") {
  const porAviso = new Map();
  (items || []).forEach((it) => (it[clave] || []).forEach((w) => {
    if (!porAviso.has(w)) porAviso.set(w, []);
    porAviso.get(w).push(it.name);
  }));
  return [...porAviso.entries()].map(([w, nombres]) => {
    const lista = nombres.slice(0, 5).map(esc).join(", ")
      + (nombres.length > 5 ? L(` y ${nombres.length - 5} más`, ` and ${nombres.length - 5} more`) : "");
    return `<div>${clave === "hdr" ? "⚠" : "ℹ"} <b>${esc(w)}</b><div class="small">${lista}</div></div>`;
  }).join("");
}

function openTracksPanel({ title, help, okLabel, note, groups, opts, onOk, hdr, info }) {
  tracksUI.groups = groups;
  tracksUI.opts = opts || {};
  tracksUI.onOk = onOk;
  tracksUI.rules = null;
  if (groups.length === 1) groups[0].open = true;
  $("#trackstitle").textContent = title;
  $("#trackshelp").textContent = help || "";
  const hdrBox = $("#trackshdr");
  if (hdrBox) { hdrBox.innerHTML = hdr || ""; hdrBox.hidden = !hdr; }
  const infoBox = $("#tracksinfo");
  if (infoBox) { infoBox.innerHTML = info || ""; infoBox.hidden = !info; }
  $("#tracksnote").textContent = note || "";
  $("#tracksok").textContent = okLabel;
  $("#trackscancel").textContent = L("Cancelar", "Cancel");
  renderTracksPanel();
  $("#tracksmodal").hidden = false;
  return new Promise((ok) => { tracksUI.done = ok; });
}

function closeTracksPanel(result) {
  $("#tracksmodal").hidden = true;
  const done = tracksUI.done;
  tracksUI.done = null;
  if (done) done(result);
}

$("#tracksbody").addEventListener("change", (e) => {
  if (e.target.dataset && e.target.dataset.tact) tracksAction(e.target);
  else if (e.target.dataset && e.target.dataset.rule) rulesInput(e.target);
});
$("#tracksbody").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tact]");
  if (b) { e.preventDefault(); tracksAction(b); return; }
  const rb = e.target.closest("button[data-rule-act]");
  if (rb) { e.preventDefault(); rulesAction(rb.dataset.ruleAct); }
});
$("#tracksbody").addEventListener("toggle", (e) => {
  const d = e.target.closest && e.target.closest("details.tgroup");
  if (d) { const g = tracksUI.groups[Number(d.dataset.g)]; if (g) g.open = d.open; }
}, true);
$("#tracksclose").addEventListener("click", () => closeTracksPanel(false));
$("#trackscancel").addEventListener("click", () => closeTracksPanel(false));
$("#tracksok").addEventListener("click", async () => {
  const b = $("#tracksok");
  if (b.disabled) return;
  b.disabled = true;
  try {
    const err = tracksUI.onOk ? await tracksUI.onOk(tracksUI.groups) : null;
    if (err) { toast(err, "bad", 8000); return; }
    closeTracksPanel(true);
  } finally {
    b.disabled = false;
  }
});

// grupos del panel a partir de la comprobación de antes de encolar
function tracksGroupsFromPreview(items, opts) {
  const map = new Map();
  items.forEach((it) => {
    const k = srcSignature(it);
    if (!map.has(k)) map.set(k, { names: [], paths: [], sample: it });
    map.get(k).names.push(it.name);
    map.get(k).paths.push(it.path);
  });
  return [...map.values()].map((g) => {
    g.plan = selFromPlan(g.sample, opts);
    g.sel = JSON.parse(JSON.stringify(g.plan));
    // los comentarios del director, desmarcados de partida (si queda algo)
    const src = g.sample.audio_src || [];
    const sinCom = g.sel.audio.filter((a) => !isCommentary(src[a.n - 1] || {}));
    if (sinCom.length && sinCom.length < g.sel.audio.length) {
      g.sel.audio = sinCom;
      if (!g.sel.audio.some((x) => x.main)) g.sel.audio[0].main = true;
    }
    return g;
  });
}

async function openJobTracks(id) {
  const r = await fetch(`/api/jobs/${id}/tracks`);
  const info = await r.json().catch(() => ({}));
  if (!r.ok) { toast(info.detail || L("No se pudieron leer las pistas", "Could not read the tracks"), "bad"); return; }
  const job = state.jobs.find((x) => String(x.id) === String(id)) || {};
  const opts = info.track_options || {};
  const sample = { ...info.profile, name: job.name || "" };
  const plan = selFromPlan(sample, opts);
  const g = { names: [job.name || ""], paths: [job.path], sample, plan,
              sel: info.sel ? selFromSaved(info.sel) : JSON.parse(JSON.stringify(plan)) };
  await openTracksPanel({
    title: L(`Pistas de «${job.name || ""}»`, `Tracks of “${job.name || ""}”`),
    help: L("Lo marcado de partida es lo que haría el perfil. Se puede cambiar mientras el trabajo siga en cola.",
            "What starts ticked is what the profile would do. You can change it while the job is still queued."),
    okLabel: L("Guardar", "Save"),
    groups: [g], opts,
    onOk: async ([grupo]) => {
      const sel = selSame(grupo.sel, grupo.plan) ? null : selFinal(grupo.sel);
      const rr = await fetch(`/api/jobs/${id}/tracks`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sel }),
      });
      if (!rr.ok) { const d = await rr.json().catch(() => ({})); return d.detail || L("No se pudo guardar", "Could not save"); }
      toast(sel ? L("Pistas guardadas", "Tracks saved") : L("Vuelve a las pistas del perfil", "Back to the profile's tracks"), "ok");
      pollJobs();
      return null;
    },
  });
}

$("#convert").addEventListener("click", async () => {
  if (state.convertBusy) return;
  const paths = [...state.selected];
  if (!paths.length) return;
  if (!state.preset) { toast(L("Elige un perfil de HandBrake", "Choose a HandBrake profile"), "bad"); return; }
  state.convertBusy = true;
  $("#convert").disabled = true;
  try {
    if (!(await seedWarn(paths))) return;
    const pv = await tracksPreview(paths);
    // la máquina elegida no tiene el codificador del perfil: ni se pregunta
    if (pv && pv.machine_problem) { toast(pv.machine_problem, "bad"); return; }
    let d = null;
    const encolar = async (tracks) => {
      const r = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths, preset: state.preset, worker: state.worker, tracks }),
      });
      const res = await r.json().catch(() => ({}));
      if (!r.ok) return res.detail || L("Error al encolar", "Could not enqueue");
      d = res;
      return null;
    };
    if (pv && (pv.items || []).length) {
      // panel de pistas: lo del perfil marcado; lo que se cambie va con el trabajo
      const opts = pv.track_options || {};
      const grupos = tracksGroupsFromPreview(pv.items, opts);
      const perfil = (state.presets.find((p) => p.full === state.preset) || {}).name || state.preset;
      const maquina = state.worker === "local" ? localName("este servidor", "this server") : state.worker;
      const total = paths.length;
      const ok = await openTracksPanel({
        title: L(`Convertir ${total} fichero${total === 1 ? "" : "s"} con «${perfil}» en ${maquina}`,
                 `Convert ${total} file${total === 1 ? "" : "s"} with “${perfil}” on ${maquina}`),
        help: L("Lo marcado es lo que haría el perfil (sin los comentarios del director). Abre un grupo para elegir pistas y cómo sale cada audio: solo se aplica a estas conversiones.",
                "What is ticked is what the profile would do (minus director's commentary). Open a group to pick tracks and how each audio comes out: it only applies to these conversions."),
        note: pv.unchecked ? L(`${pv.unchecked} sin comprobar: irán con el perfil`, `${pv.unchecked} not checked: they use the profile`) : "",
        okLabel: L(`Encolar ${total}`, `Queue ${total}`),
        groups: grupos, opts, hdr: hdrWarningsHtml(pv.items), info: hdrWarningsHtml(pv.items, "info"),
        onOk: (gs) => {
          const tracks = {};
          gs.forEach((g) => {
            if (selSame(g.sel, g.plan)) return;
            const sel = selFinal(g.sel);
            g.paths.forEach((p) => { tracks[p] = sel; });
          });
          return encolar(Object.keys(tracks).length ? tracks : null);
        },
      });
      if (!ok) return;
    } else {
      // si la comprobación falla (sin ffprobe, red…) se encola como antes
      const err = await encolar(null);
      if (err) { toast(err, "bad"); return; }
    }
    let msg = L(`${d.created} conversión(es) añadidas a la cola`, `${d.created} job(s) added to the queue`);
    const sk = d.skipped || [];
    const por = (motivo) => sk.filter((s) => s.reason === motivo).length;
    if (por("queued")) msg += L(` · ${por("queued")} ya estaban en la cola`, ` · ${por("queued")} were already queued`);
    if (por("done")) msg += L(` · ${por("done")} ya están convertidos con este perfil y sin sustituir (sustitúyelos o quítalos de la cola para repetirlos)`,
                              ` · ${por("done")} are already converted with this profile and not replaced (replace or remove them to redo)`);
    if (por("outside")) msg += L(` · ${por("outside")} fuera de la biblioteca`, ` · ${por("outside")} outside the library`);
    toast(msg, d.created ? "ok" : "bad", sk.length ? 10000 : 4000);
    state.selected.clear();
    state.selSizes.clear();
    state.allSelView = "";
    markRows(false);
    syncSelectAll();
    renderSelbar();
    await pollJobs();
    setView("queue");
  } finally {
    state.convertBusy = false;
    renderSelbar();
  }
});


/* ---------------- reproductor de un trabajo terminado ---------------- */
// «Ver vídeo» con cualquier pista de audio. El navegador no decodifica AC3,
// E-AC3, DTS ni TrueHD y, con varias pistas, suena la primera que entiende.
// Si se elige otra, el vídeo va mudo y el audio llega aparte, pasado al vuelo
// a AAC estéreo por el servidor desde el segundo en que está la imagen; al
// avanzar o si se desfasa, se vuelve a pedir desde ahí.
const player = { job: null, turno: null, tracks: [], n: 0, external: false, offset: 0, restarting: false };

function playerTrackLabel(t) {
  const codec = String(t.codec || "?").toUpperCase().replace("EAC3", "E-AC3");
  return `${langName(t.lang)} · ${codec} ${channelsName(t.channels)}${t.title ? ` «${t.title}»` : ""}`;
}

function playerStopAudio() {
  const a = $("#jobaudio");
  a.pause();
  a.removeAttribute("src");
  a.load();
}

function playerStartAudio() {
  const v = $("#jobvideo");
  const a = $("#jobaudio");
  if (!player.external || !player.job) return;
  const seguir = !v.paused;
  player.restarting = true;
  if (seguir) v.pause();
  player.offset = v.currentTime || 0;
  a.src = `/api/jobs/${player.job.id}/audio?track=${player.n}&t=${player.offset.toFixed(2)}`;
  a.volume = v.volume;
  const listo = () => {
    a.removeEventListener("canplay", listo);
    player.restarting = false;
    if (seguir) { v.play().catch(() => {}); a.play().catch(() => {}); }
  };
  a.addEventListener("canplay", listo);
  a.load();
}

// Safari no abre MKV: se ve con una copia MP4 que prepara el servidor (vídeo
// tal cual, audio en AAC). Con ella el audio va dentro y se cambia de pista
// con las pistas nativas del navegador (audioTracks).
const esSafari = /Apple/.test(navigator.vendor || "") && !/CriOS|FxiOS|EdgiOS/.test(navigator.userAgent);

function playerCompatTrack() {
  const v = $("#jobvideo");
  const at = v.audioTracks;
  if (!at || !at.length) return;
  for (let i = 0; i < at.length; i += 1) at[i].enabled = i === player.n - 1;
}

// AV1 en Safari solo con decodificador por hardware (M3/A17 Pro o posterior)
function av1NoTxt() {
  return L("Este navegador no puede reproducir AV1 (Safari solo lo hace en Mac con M3 o posterior y en iPhone 15 Pro o posterior). Ábrelo en Chrome o Firefox.",
           "This browser cannot play AV1 (Safari only does on Macs with M3 or later and iPhone 15 Pro or later). Open it in Chrome or Firefox.");
}

// Aviso encima del vídeo: qué está pasando mientras no hay imagen. Sin él solo
// se ve un rectángulo negro. `tipo` es "cargando" (se quita al llegar la
// imagen), "preparando", "listo" o "error"; `boton` y `alPulsar`, si hay algo
// que pueda hacer el usuario. vMsg(v) lo quita.
function vMsg(v, tipo, { txt = "", sub = "", pct = null, boton = "", alPulsar = null } = {}) {
  const el = v.parentElement && v.parentElement.querySelector(".vmsg");
  if (!el) return;
  el.hidden = !tipo;
  el.dataset.tipo = tipo || "";
  if (!tipo) { el.innerHTML = ""; return; }
  el.innerHTML = (boton ? `<button class="btn" type="button">${esc(boton)}</button>` : "")
    + (txt ? `<div class="vmsgtxt">${esc(txt)}</div>` : "")
    + (pct != null ? `<div class="bar"><div class="bar-fill" style="width:${Math.max(0, Math.min(100, pct))}%"></div></div>` : "")
    + (sub ? `<div class="dim small">${esc(sub)}</div>` : "");
  if (boton && alPulsar) el.querySelector("button").addEventListener("click", alPulsar);
}

const vCargando = (v) => vMsg(v, "cargando", { txt: L("Cargando el vídeo…", "Loading the video…") });

// Reproduce y, si el navegador no deja arrancar solo (Safari, con sonido y
// tras una espera), ofrece el botón en vez de quedarse en negro.
function vPlay(v) {
  v.play().catch((e) => {
    if (e && e.name === "NotAllowedError") {
      vMsg(v, "listo", { boton: L("▶ Reproducir", "▶ Play"), txt: L("El vídeo está listo.", "The video is ready."),
                         alPulsar: () => { vCargando(v); vPlay(v); } });
    }
  });
}

function vError(v, porque, otraVez) {
  vMsg(v, "error", { txt: porque, boton: L("Reintentar", "Retry"), alPulsar: otraVez });
}

function vErrorTxt(v) {
  const e = v.error || {};
  const detalle = `${L("error", "error")} ${e.code || "?"}${e.message ? `: ${e.message}` : ""}`;
  return e.code === 2
    ? L(`Se cortó la conexión con el servidor al cargar el vídeo (${detalle}).`, `The connection to the server dropped while loading the video (${detalle}).`)
    : L(`Este navegador no ha podido abrir el vídeo (${detalle}).`, `This browser could not open the video (${detalle}).`);
}

for (const ev of ["loadeddata", "playing"]) {      // no suben por el DOM: en captura
  document.addEventListener(ev, (e) => {
    const el = e.target instanceof HTMLVideoElement && e.target.parentElement
      && e.target.parentElement.querySelector(".vmsg");
    if (el && !el.hidden && (ev === "playing" || el.dataset.tipo === "cargando")) vMsg(e.target);
  }, true);
}

async function compatPide(base, method) {
  try {
    const r = await fetch(`${base}/compat`, { method });
    const d = await r.json().catch(() => ({}));
    return r.ok ? d : { state: "error", error: d.detail || `HTTP ${r.status}` };
  } catch (e) { return { state: "red", error: String((e && e.message) || e) }; }
}

// Copia MP4 para los navegadores que no abren MKV (Safari), igual para los
// trabajos y para las pruebas: se pide, se espera contando cómo va encima del
// vídeo y se reproduce. `base` es la URL del recurso («/api/jobs/12»,
// «/api/tests/7»), `nota` el texto de debajo, `vivo()` dice si aún tiene
// sentido seguir y `vcodec` es el del vídeo si ya se sabe. Devuelve si se puso.
async function compatPoner(v, base, nota, vivo, vcodec) {
  const otraVez = () => compatPoner(v, base, nota, vivo, vcodec);
  const preparando = (pct, sub) => vMsg(v, "preparando", {
    txt: L(`Preparando el vídeo para este navegador… ${fmtNum(Math.floor(pct))} %`, `Preparing the video for this browser… ${Math.floor(pct)}%`),
    pct, sub: sub || L("Solo la primera vez que lo abres.", "Only the first time you open it.") });
  nota.textContent = "";
  preparando(0);
  let st = await compatPide(base, "GET");
  if (!vivo()) return false;
  const av1 = (vcodec || st.vcodec) === "av1";
  if (av1 && !v.canPlayType('video/mp4; codecs="av01.0.08M.08"')) {
    vMsg(v, "error", { txt: av1NoTxt() });
    return false;
  }
  let t0 = 0, p0 = 0, pedidas = 0, fallos = 0;
  while (vivo() && st.state !== "done" && (st.state !== "error" || !pedidas)) {
    if (st.state === "none" || !pedidas) {     // sin pedir, falló otra vez o se perdió (se reinició el servidor)
      pedidas += 1;
      if (pedidas > 3) break;
      st = await compatPide(base, "POST");
      if (st.state !== "red") continue;
    }
    if (st.state === "red") {
      fallos += 1;
      if (fallos > 5) break;
    } else {
      fallos = 0;
      const pct = Number(st.pct) || 0;
      if (!t0 && pct > 0) { t0 = Date.now(); p0 = pct; }
      const falta = pct - p0 >= 2 ? (Date.now() - t0) / 1000 * (100 - pct) / (pct - p0) : 0;
      preparando(pct, falta >= 5
        ? L(`Quedan unos ${fmtDur(falta)}. Solo la primera vez que lo abres.`, `About ${fmtDur(falta)} left. Only the first time you open it.`) : "");
    }
    await new Promise((ok) => setTimeout(ok, 1000));
    st = await compatPide(base, "GET");
  }
  if (!vivo()) return false;
  if (st.state !== "done") {
    vError(v, L(`No se pudo preparar el vídeo para este navegador: ${st.error || "?"}`,
                `Could not prepare the video for this browser: ${st.error || "?"}`), otraVez);
    return false;
  }
  nota.textContent = L("Copia en MP4 para este navegador: la imagen es idéntica a la del fichero, y el audio va en AAC estéreo solo para la vista previa.",
                       "MP4 copy for this browser: the picture is identical to the file's, and the audio is stereo AAC just for the preview.");
  v.onerror = () => {
    if (!vivo() || !v.getAttribute("src")) return;
    nota.textContent = "";
    vError(v, av1 ? av1NoTxt() : vErrorTxt(v), otraVez);
  };
  vCargando(v);
  v.src = `${base}/compat.mp4`;
  vPlay(v);
  return true;
}

function playerCompat() {
  const v = $("#jobvideo");
  const job = player.job;
  const turno = player.turno;
  if (!job || player.compat) return;
  player.compat = true;
  player.external = false;
  playerStopAudio();
  v.muted = false;
  v.addEventListener("loadedmetadata", () => { if (player.compat) playerCompatTrack(); }, { once: true });
  compatPoner(v, `/api/jobs/${job.id}`, $("#videonote"), () => player.turno === turno, player.vcodec);
}

function playerSetTrack(n) {
  const v = $("#jobvideo");
  player.n = Number(n) || 1;
  if (player.compat) { playerCompatTrack(); return; }
  const nativa = player.tracks.find((t) => t.browser);
  // la que sonaría sola (la primera que entiende el navegador): directa
  player.external = !nativa || nativa.n !== player.n;
  v.muted = player.external;
  $("#videonote").textContent = player.external
    ? L("Audio convertido al vuelo a AAC estéreo solo para esta vista previa: no suena con la calidad del fichero final, que conserva su audio original.",
        "Audio converted on the fly to stereo AAC just for this preview: it does not sound like the final file, which keeps its original audio.")
    : "";
  if (player.external) playerStartAudio();
  else playerStopAudio();
}

// Vídeo de una prueba. Safari no abre MKV y a veces ni da error (se queda en
// negro): ni se intenta, se enseña un botón que prepara la copia MP4 al
// pulsarlo. No se preparan solas: con muchas pruebas en la lista se pedían
// todas a la vez.
function testVideoHtml(t) {
  const copia = esSafari && /\.mkv$/i.test(t.out_path || "");
  return `<div class="vbox"><video class="testvideo" controls playsinline preload="metadata" data-testvideo="${t.id}"${copia ? "" : ` src="/api/tests/${t.id}/video"`}></video>
    <div class="vmsg" data-tipo="listo"${copia ? "" : " hidden"}>${copia ? testVideoBoton(t.id) : ""}</div></div>
    <div class="dim small" data-testvideonote="${t.id}"></div>`;
}

const testVideoBoton = (id) => `<button class="btn" type="button" data-testplay="${id}">${L("▶ Ver vídeo", "▶ Play")}</button>
  <div class="dim small">${L("Este navegador no abre este fichero tal cual: al pulsar se prepara una copia con la misma imagen.",
                             "This browser cannot open this file as is: pressing it prepares a copy with the same picture.")}</div>`;

document.addEventListener("click", (e) => {
  const b = e.target instanceof Element && e.target.closest("[data-testplay]");
  if (!b) return;
  const id = b.dataset.testplay;
  const v = b.closest(".vbox").querySelector("video");
  v.dataset.compat = "1";
  v.load();             // con el clic aún reciente: así Safari deja arrancarlo luego con sonido
  compatPoner(v, `/api/tests/${id}`, document.querySelector(`[data-testvideonote="${id}"]`), () => v.isConnected);
});

// «error» no sube por el DOM: se escucha en captura para todas las pruebas
document.addEventListener("error", (e) => {
  const v = e.target;
  if (!(v instanceof HTMLVideoElement) || !v.dataset.testvideo || v.dataset.compat) return;
  const code = v.error && v.error.code;
  if (code === 3 || code === 4) {
    vMsg(v, "listo");
    v.parentElement.querySelector(".vmsg").innerHTML = testVideoBoton(v.dataset.testvideo);
  } else vError(v, vErrorTxt(v), () => { vCargando(v); v.load(); vPlay(v); });
}, true);

async function openVideo(job) {
  const modal = $("#videomodal");
  if (!modal || !job) return;
  const v = $("#jobvideo");
  const turno = {};                               // cada apertura, la suya
  player.job = job;
  player.turno = turno;
  player.tracks = [];
  player.external = false;
  player.compat = false;
  player.vcodec = "";
  $("#videotitle").textContent = jobNewName(job) || job.name || "";
  $("#videopath").textContent = job.out_path || "";
  $("#videonote").textContent = "";
  $("#videoaudiobox").hidden = true;
  v.muted = false;
  // Safari no abre MKV: ni se intenta, va directo a la copia MP4
  const mkv = /\.mkv$/i.test(job.out_path || "");
  if (!(esSafari && mkv)) v.src = `/api/jobs/${job.id}/video`;
  else v.removeAttribute("src");
  v.onerror = null;
  v.load();             // con el clic aún reciente: así Safari deja arrancarlo luego con sonido
  modal.hidden = false;
  vCargando(v);
  try {
    const d = await (await fetch(`/api/jobs/${job.id}/audio-tracks`)).json();
    player.tracks = d.tracks || [];
    player.vcodec = d.video_codec || "";
  } catch (e) { player.tracks = []; }
  if (player.turno !== turno) return;             // se cerró o se abrió otro
  if (player.tracks.length) {
    const sel = $("#videoaudio");
    sel.innerHTML = player.tracks.map((t) => `<option value="${t.n}">${esc(playerTrackLabel(t))}</option>`).join("");
    $("#videoaudiobox").hidden = false;
    player.n = player.tracks[0].n;
  }
  if (esSafari && mkv) { playerCompat(); return; }
  if (player.tracks.length) playerSetTrack(player.tracks[0].n);   // la principal
  if (player.compat) return;                      // ya falló al abrirlo y va con la copia
  if (player.external) player.restarting = false;
  vPlay(v);
}

function closeVideo() {
  const modal = $("#videomodal");
  if (!modal || modal.hidden) return;
  const v = $("#jobvideo");
  player.job = null;
  player.turno = null;
  player.external = false;
  player.compat = false;
  v.pause();
  v.onerror = null;
  v.removeAttribute("src");
  v.load();
  vMsg(v);
  playerStopAudio();
  modal.hidden = true;
}

(() => {
  const v = $("#jobvideo");
  const a = $("#jobaudio");
  $("#videoaudio").addEventListener("change", (e) => playerSetTrack(e.target.value));
  v.addEventListener("error", () => {
    if (!player.job || player.compat) return;     // con la copia, lo cuenta compatPoner
    const code = v.error && v.error.code;
    if (code === 3 || code === 4) playerCompat();
    else vError(v, vErrorTxt(v), () => { vCargando(v); v.load(); vPlay(v); });
  });
  v.addEventListener("play", () => {
    if (!player.external || player.restarting) return;
    if (!a.getAttribute("src")) playerStartAudio();
    else a.play().catch(() => {});
  });
  v.addEventListener("pause", () => { if (!player.restarting) a.pause(); });
  v.addEventListener("seeked", () => { if (player.external) playerStartAudio(); });
  v.addEventListener("ratechange", () => { a.playbackRate = v.playbackRate; });
  v.addEventListener("timeupdate", () => {
    if (!player.external || player.restarting || a.paused || v.paused) return;
    const desfase = a.currentTime - (v.currentTime - player.offset);
    if (Math.abs(desfase) > 0.35) playerStartAudio();
  });
  v.addEventListener("volumechange", () => {
    if (!player.external) return;
    a.volume = v.volume;
    // el vídeo va mudo: su botón de silencio controla el audio aparte
    if (!v.muted) { a.muted = !a.muted; v.muted = true; }
  });
})();

/* ---------------- confirmaciones ---------------- */
// Sustituye al confirm() del navegador: misma pregunta, con el aspecto de la
// app. askConfirm("texto") o askConfirm({title, text, html, ok, danger}).
// Las peligrosas llevan el botón en rojo y el foco en Cancelar.
const PELIGRO = /BORRAR|DELETED|definitivamente|permanently|no se puede deshacer|cannot be undone/i;

function askConfirm(arg) {
  const o = typeof arg === "string" ? { text: arg } : (arg || {});
  const danger = o.danger != null ? o.danger : PELIGRO.test(o.text || "");
  $("#confirmtitle").textContent = o.title || (danger ? L("¿Seguro?", "Are you sure?") : L("Confirmar", "Confirm"));
  $("#confirmbody").innerHTML = o.html || `<div class="ctext">${esc(o.text || "")}</div>`;
  const yes = $("#confirmyes"), no = $("#confirmno");
  yes.textContent = o.ok || L("Aceptar", "OK");
  no.textContent = o.cancel || L("Cancelar", "Cancel");
  no.hidden = !!o.info;               // solo informa: no hay nada que cancelar
  yes.classList.toggle("danger", !!danger);
  const modal = $("#confirmmodal");
  modal.hidden = false;
  (danger ? no : yes).focus();
  return new Promise((done) => {
    const fin = (v) => {
      modal.hidden = true;
      yes.onclick = no.onclick = modal.onclick = document.onkeydown = null;
      done(v);
    };
    yes.onclick = () => fin(true);
    no.onclick = () => fin(false);
    modal.onclick = (e) => { if (e.target === modal) fin(false); };
    document.onkeydown = (e) => {
      if (e.key === "Escape") { e.preventDefault(); fin(false); }
    };
  });
}

// nombre con el que quedará en la biblioteca al sustituir
function finalLibraryName(job) {
  const ext = jobOutExt(job);
  return job.out_name ? job.out_name + ext : jobStem(job.name) + ext;
}

// si la copia del original no tiene dónde guardarse, se explica y no se sustituye
// (el servidor también se niega). Devuelve true si está bloqueado.
async function replaceBlocked() {
  const motivo = state.system && state.system.originals_problem;
  if (!motivo) return false;
  await askConfirm({
    title: L("No se puede sustituir todavía", "Cannot replace yet"),
    html: `<div class="cwarn">⚠ ${esc(motivo)}</div>
      <div class="cnote">${L("No se ha tocado ningún fichero.", "No file has been touched.")}</div>`,
    danger: false, info: true, ok: L("Entendido", "Got it"),
  });
  return true;
}

// hasta cuándo se puede deshacer, para las preguntas de sustituir
function undoLimitTxt() {
  const n = Number((state.system || {}).originals_keep_days) || 0;
  return n ? L(`se puede deshacer durante ${n} día${n === 1 ? "" : "s"}`, `it can be undone for ${n} day${n === 1 ? "" : "s"}`)
    : L("se puede deshacer", "it can be undone");
}

function replaceConfirmHtml(job, keep) {
  const ahorro = job.size && job.out_size ? Math.round((1 - job.out_size / job.size) * 100) : null;
  const cambiaNombre = finalLibraryName(job) !== job.name;
  return `<div class="cflow">
      <div class="cfile"><small>${L("Original", "Original")}</small><b>${esc(job.name)}</b><span class="dim">${fmtSize(job.size)}</span></div>
      <div class="carrow">→</div>
      <div class="cfile new"><small>${L("Queda en la biblioteca", "Stays in the library")}</small><b>${esc(finalLibraryName(job))}</b>
        <span class="dim">${fmtSize(job.out_size)}${ahorro != null ? ` · <b class="${ahorro >= 0 ? "cgood" : "cbad"}">${ahorro >= 0 ? "−" : "+"}${Math.abs(ahorro)} %</b>` : ""}</span></div>
    </div>
    ${cambiaNombre && job.out_name ? `<div class="cnote">✎ ${L("Con el nombre nuevo que le diste.", "With the new name you gave it.")}</div>` : ""}
    ${keep
      ? `<div class="cnote">${L("El original se mueve a <code>_Originales</code>", "The original is moved to <code>_Originales</code>")}: ${undoLimitTxt()}.</div>`
      : `<div class="cwarn">⚠ ${L("El original se <b>borra para siempre</b>. No se puede deshacer.", "The original is <b>deleted forever</b>. It cannot be undone.")}</div>`}`;
}

/* ---------------- tiempo compartido (torrents) ---------------- */
function seedDur(sec) {
  sec = Math.max(0, Math.round(Number(sec) || 0));
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return L(`${d} d ${h} h`, `${d}d ${h}h`);
  if (h) return L(`${h} h ${m} min`, `${h}h ${m}m`);
  return L(`${m} min`, `${m}min`);
}

// ¿alguno de estos ficheros aún no ha llegado al mínimo de días compartiendo?
// Devuelve la lista (con los nombres) o null si no hay nada que avisar.
async function seedCheck(paths) {
  if (!paths || !paths.length) return null;
  try {
    const r = await fetch("/api/seed/check", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths }),
    });
    if (!r.ok) return null;
    const p = await r.json().catch(() => null);
    return p && p.total ? p : null;
  } catch (e) { return null; }
}

function seedWarnHtml(p) {
  const below = p.below || [];
  const nom = (b) => String(b.path || "").split("/").pop();
  if (p.total === 1 && below.length === 1) {
    const b = below[0];
    return `<div class="cwarn">⚠ ${esc(t("seed.warnhint1", { n: nom(b), t: seedDur(b.seconds), d: p.min_days }))}</div>`;
  }
  const items = below.map((b) => `<li><b>${esc(nom(b))}</b> <span class="dim">· ${esc(L(
    `lleva ${seedDur(b.seconds)}`, `seeding for ${seedDur(b.seconds)}`))}</span></li>`).join("");
  const mas = p.total > below.length
    ? `<div class="dim small">${esc(t("seed.more", { n: p.total - below.length }))}</div>` : "";
  return `<div class="cwarn">⚠ ${esc(t("seed.warnhint", { d: p.min_days }))}</div>
    <ul class="seedlist">${items}</ul>${mas}`;
}

// Aviso antes de convertir: si alguno no llega al mínimo, se pregunta.
async function seedWarn(paths) {
  const p = await seedCheck(paths);
  if (!p) return true;
  return await askConfirm({
    title: t("seed.warntitle"), html: seedWarnHtml(p), danger: true,
    ok: L("Sí, continuar", "Yes, continue"),
  });
}

// Botón «Probar conexión» de Ajustes (con lo guardado).
async function testSeed() {
  const btn = $("#seedtest"), out = $("#seedtestres");
  if (!btn || btn.disabled) return;
  const was = btn.textContent;
  btn.disabled = true;
  btn.textContent = L("Probando…", "Testing…");
  if (out) out.textContent = "";
  try {
    const r = await fetch("/api/seed/status");
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || ("HTTP " + r.status));
    if (!d.configured) { out.textContent = L("Sin cliente de torrents configurado", "No torrent client configured"); return; }
    const partes = (d.clients || []).map((c) => {
      const nombre = c.id === "qbittorrent" ? "qBittorrent" : "Transmission";
      return c.ok ? t("seed.testone", { name: nombre, n: c.torrents || 0, m: c.entries || 0 })
        : t("seed.testerrone", { name: nombre, e: c.error || "?" });
    });
    out.textContent = partes.join(" · ") || (d.ok
      ? t("seed.testone", { name: "torrents", n: d.torrents || 0, m: d.entries || 0 })
      : t("seed.testerr", { e: d.error || "?" }));
  } catch (e) {
    out.textContent = t("seed.testerr", { e: e.message || String(e) });
  } finally {
    btn.disabled = false;
    btn.textContent = was;
  }
}

/* ---------------- prueba de conversión ---------------- */
function fmtMinSeg(s) {
  s = Math.max(0, Math.round(Number(s) || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(ss).padStart(2, "0")}`
           : `${m}:${String(ss).padStart(2, "0")}`;
}

function ssimFrags(x) {
  if (!x) return [];
  if (Array.isArray(x)) return x;
  try { const a = JSON.parse(x); return Array.isArray(a) ? a : []; } catch (e) { return []; }
}
// Lista de tramos para el tooltip. En la cola se etiquetan por porcentaje
// (10 %, 30 %…); en las pruebas, por número de fragmento.
function ssimFragsTip(x, tipo) {
  const fs = ssimFrags(x).filter((f) => f && f.ssim != null);
  if (!fs.length) return "";
  const n = fs.length;
  if (tipo === "queue") {
    return " " + L("Tramos:", "Windows:") + " " + fs.map((f, i) => {
      const pct = Math.round((Number(f.i || (i + 1)) - 0.5) / n * 100);
      return `${pct}%: ${fmtSsim(f.ssim)}`;
    }).join(" · ");
  }
  return " " + L("Fragmentos:", "Fragments:") + " " + fs.map((f, i) =>
    `${Number(f.i || (i + 1))}: ${fmtSsim(f.ssim)}`).join(" · ");
}

function testSig(t) {
  return JSON.stringify([t.status, t.cutting, t.verify_ok, t.ssim, t.ssim_frags, t.ssim_requested, t.verify,
    t.out_path, t.out_size, t.est_size, t.est_seconds, t.message, t.finished,
    t.preset_full, t.worker, t.test_at, t.duration, t.video,
    t.status === "queued" ? state.workers.map((w) => w.name) : null,
    t.motion ? [t.motion.status, t.motion.ssim, t.motion.ssim_frags, t.motion.ssim_requested, t.motion.verify,
      t.motion.out_path, t.motion.message, t.motion.finished, t.motion.video] : null]);
}

function testMotionHtml(m) {
  if (!m) return "";
  const activo = m.status === "queued" || m.status === "running";
  const pct = Math.max(0, Math.min(100, Number(m.progress) || 0));
  const barPct = m.status === "done" ? 100 : pct;
  const pctTxt = m.status === "running"
    ? `${pct.toFixed(1)} %` + (m.fps ? ` ${Math.round(m.fps)} fps` : "") + (m.eta ? ` · ${fmtDur(m.eta)}` : "") : "";
  const msg = m.message ? `<div class="jobmeta dim small"><span>${esc(tmsg(m.message))}</span></div>` : "";
  const ssim = m.ssim != null
    ? qualityBadge(m.ssim, L(
        "Calidad visual (SSIM) de la escena muy movida: se mide aparte y no cuenta en la media de la prueba.",
        "Visual quality (SSIM) of the high-motion scene: measured separately and not included in the test's average.") + ssimFragsTip(m.ssim_frags))
    : (m.ssim_requested ? `<span class="tag">${L("calidad visual: analizando…", "visual quality: analysing…")}</span>` : "");
  const video = (m.status === "done" && m.video && m.out_path)
    ? `${testVideoHtml(m)}` : "";
  return `<div class="motiontest" style="margin-top:12px;padding-top:10px;border-top:1px solid rgba(255,255,255,.12)">
    <div class="jobtop">
      <div class="jobname">${L("Escena muy movida (10 s)", "High-motion scene (10 s)")}</div>
      <span class="st ${m.status}">${statusLabel(m.status)}</span>
    </div>
    <div class="jobmeta dim small">${L("Fragmento de 10 s desde el minuto", "10 s clip from minute")} ${fmtMinSeg(m.test_at)}</div>
    <div class="bar"><div class="bar-fill" style="width:${barPct}%"></div></div>
    <div class="jobmeta dim small">${pctTxt}</div>
    ${msg}
    <div class="jobmeta dim small">${ssim}</div>
    ${video}
    <div class="jobmeta dim small">${L("Calidad visual de este fragmento aparte: no cuenta en la media de la prueba.", "Visual quality of this clip separately: it is not included in the test's average.")}</div>
  </div>`;
}

function testChecksHtml(prueba) {
  let checks = [];
  try { checks = prueba.verify ? JSON.parse(prueba.verify) : []; } catch (e) { checks = []; }
  const okAll = prueba.verify_ok === 1;
  const passed = checks.filter((c) => c.ok).length;
  const ssim = prueba.ssim != null
    ? qualityBadge(prueba.ssim, L(
        "Calidad visual (SSIM): similitud entre el trozo original y el convertido (100 % = idénticos). Por encima del 98 % no se nota; entre el 95 y el 98 % la pérdida es fina; por debajo del 95 % conviene revisar el perfil.",
        "Visual quality (SSIM): similarity between the original chunk and the converted one (100% = identical). Above 98% you won't notice a thing; 95–98% is fine loss; below 95% it is worth reviewing the profile.") + ssimFragsTip(prueba.ssim_frags))
    : (prueba.ssim_requested ? `<span class="tag">${L("calidad visual: analizando…", "visual quality: analysing…")}</span>` : "");
  const rows = checks.map((c) => `<div class="chkrow ${c.ok ? "ok" : "bad"}">
      <span class="cico">${c.ok ? "✓" : "✗"}</span>
      <span class="clabel">${esc(c.key ? t("chk." + c.key) + (c.key === "codec" && c.detail ? ` (${c.detail})` : "") : c.label)}</span>
      <small>${esc(tdetail(c.detail || ""))}${chkTracksHtml(c)}</small></div>`).join("");
  return `<div class="verify ${okAll ? "ok" : "warn"}">
      <span class="vbtn" style="cursor:default">${okAll ? L("✓ verificado", "✓ verified") : L("⚠ revisar", "⚠ check")} ${checks.length ? `(${passed}/${checks.length})` : ""}</span>
      ${ssim}
    </div>
    <div class="checks">${tracksCompareHtml(checks, true)}${rows}</div>`;
}

const testMsg = (t) => (t.status === "preparing"
  ? (t.pending || t.cutting ? L("Preparando los fragmentos de la prueba…", "Preparing the test clips…")
    : L("Esperando a que se preparen las anteriores.", "Waiting for the previous ones to be prepared."))
  : t.status === "queued" && (state.system || {}).hold
    ? L("Esperando: la cola está en pausa.", "Waiting: the queue is paused.") : t.message);

function testCardHtml(t) {
  const maq = (t.worker || "local") === "local" ? esc(localName("este servidor", "this server")) : esc(t.worker);
  const preparando = t.status === "preparing";
  const pct = Math.max(0, Math.min(100, Number(t.progress) || 0));
  const activo = t.status === "queued" || t.status === "running"
    || !!(t.motion && (t.motion.status === "queued" || t.motion.status === "running"));
  const barPct = t.status === "done" ? 100 : (preparando ? 0 : pct);
  const pctTxt = t.status === "running"
    ? `${pct.toFixed(1)} %` + (t.fps ? ` ${Math.round(t.fps)} fps` : "") + (t.eta ? ` · ${fmtDur(t.eta)}` : "")
    : "";
  const msgTxt = testMsg(t);
  const msg = msgTxt ? `<div class="jobmeta dim small" data-testmsg><span>${esc(tmsg(msgTxt))}</span></div>` : `<div class="jobmeta dim small" data-testmsg></div>`;
  const video = (t.status === "done" && t.video && t.out_path)
    ? `${testVideoHtml(t)}
       <div class="dim small">${L("Guardado en", "Saved in")}: <code>${esc(t.out_path)}</code></div>`
    : "";
  const checks = t.status === "done" ? testChecksHtml(t) : "";
  const est = (t.status === "done" && (t.est_size || t.est_seconds))
    ? `<div class="jobmeta dim small" data-testest>${L("Vídeo completo (estimado)", "Full video (estimated)")}: `
      + `<b>${t.est_size ? esc(fmtSize(t.est_size)) : "—"}</b> · `
      + `${t.est_seconds ? esc(fmtDur(t.est_seconds)) : "—"}</div>`
    : "";
  const buttons = [
    (t.status === "done" && !activo)
      ? `<button class="btn tiny" data-tact="full" data-id="${t.id}">${L("Convertir completamente", "Convert full video")}</button>` : "",
    TEST_CAN.retry({ status: t.status, group: testGroup(t) })
      ? `<button class="btn tiny ghost" data-tact="retry" data-id="${t.id}">${L("Repetir", "Repeat")}</button>` : "",
    activo || (preparando && !t.pending) ? `<button class="btn tiny ghost" data-tact="cancel" data-id="${t.id}">${L("Cancelar", "Cancel")}</button>` : "",
    !activo && !preparando ? `<button class="btn tiny ghost danger" data-tact="del" data-id="${t.id}">${L("Borrar prueba", "Delete test")}</button>` : "",
    t.status === "queued" && state.workers.length > 1
      ? `<select data-testworker="${t.id}" title="${L("Cambiar de máquina", "Change machine")}">${workerOptions(t.worker || "local")}</select>` : "",
  ].filter(Boolean).join(" ");
  return `<div class="job testcard ${t.status}" data-id="${t.id}">
    <div class="jobtop">
      ${t.pending ? "" : `<label class="jpick" title="${L("Seleccionar para acciones en lote", "Select for bulk actions")}"><input type="checkbox" data-testpick="${t.id}"${state.testSel.has(t.id) ? " checked" : ""}></label>`}
      <div class="jobname" title="${esc(t.path || t.name)}">${esc(t.name)}</div>
      <span class="st ${t.status}">${statusLabel(t.status)}</span>
    </div>
    <div class="jobmeta dim small">${esc(t.preset_full || t.preset || "")} · 🖥 ${maq}${preparando ? "" : ` · ${L("del minuto", "from minute")} ${fmtMinSeg(t.test_at)}`} · ${Math.round(t.duration || 60)} s${preparando ? "" : ` · ${fmtDate(t.created)}`}</div>
    <div class="bar"><div class="bar-fill" data-testbar style="width:${barPct}%"></div></div>
    <div class="jobmeta dim small" data-testpct>${pctTxt}</div>
    ${msg}
    ${checks}
    ${est}
    ${video}
    ${testMotionHtml(t.motion)}
    <div class="jobactions">${buttons}</div>
  </div>`;
}

// Repinta sin destruir lo que no ha cambiado: el <video> en marcha no se
// recarga cada vez que el sondeo actualiza el progreso.
// por qué no salen las pruebas: la cola en pausa (el mismo aviso que en la
// Cola) o una conversión en marcha que se podría pausar desde Ajustes
function renderTestHold() {
  const el = $("#testhold");
  const hold = !!(state.system || {}).hold;
  const html = hold
    ? `⏸ ${L("Cola en pausa: las pruebas esperan hasta que la reanudes en la pestaña Cola.",
             "Queue paused: tests wait until you resume it in the Queue tab.")}`
    : state.testsBlocked
      ? `<span>${L("Las pruebas en cola esperan a que acabe la conversión en marcha. Si quieres que empiecen ya, puedes activarlo en Ajustes.",
                   "Queued tests wait for the running conversion to finish. If you want them to start right away, you can turn that on in Settings.")}</span>
         <button class="btn tiny" type="button" data-testsettings>${L("Abrir Ajustes", "Open Settings")}</button>` : "";
  el.hidden = !html;
  if (el._html !== html) { el._html = html; el.innerHTML = html; }   // sin repintar el botón en cada sondeo
}

// lleva a las dos casillas de Ajustes que deciden si las pruebas esperan
document.addEventListener("click", (e) => {
  if (!(e.target instanceof Element) || !e.target.closest("[data-testsettings]")) return;
  setView("settings", true);
  const filas = ["#settestswhile", "#settestpause"].map((q) => $(q).closest(".setrow"));
  filas[0].scrollIntoView({ block: "center" });
  filas.forEach((f) => f.classList.add("destacada"));
  $("#settestswhile").focus({ preventScroll: true });
});

function renderTests(list) {
  const box = $("#tests");
  if (!box) return;
  const pendientes = (state.testStarting || []).map((p) => ({
    ...p, pending: true, status: "preparing", progress: 0,
  }));
  if (state.testFilter || state.testQ) {     // al filtrar, al momento con lo cargado
    const ids = new Set(filteredTests().map((t) => t.id));
    list = list.filter((t) => ids.has(t.id) && nameHas(state.testQ, t.name));
  }
  const todo = [...pendientes, ...list];
  const empty = $("#testsempty");
  if (empty) {
    empty.hidden = todo.length > 0;
    empty.textContent = state.testQ
      ? L(`Ninguna prueba se llama «${state.testQ}» con este filtro.`, `No tests named “${state.testQ}” with this filter.`)
      : state.testFilter ? L("No hay pruebas con este filtro.", "No tests match this filter.") : t("tests.empty");
  }
  // Quita primero lo que sobra o ha cambiado de firma. Así, al insertar una
  // tarjeta nueva arriba, las demás no se tienen que mover: mover un <video>
  // en el DOM lo pausa y reinicia (se notaba al refrescar con otra prueba).
  const quiero = new Map(todo.map((t) => [String(t.id), testSig(t)]));
  for (const el of [...box.children]) {
    const id = String(el.dataset.id);
    if (!quiero.has(id) || quiero.get(id) !== el.dataset.sig) el.remove();
  }
  const existentes = new Map([...box.children].map((el) => [String(el.dataset.id), el]));
  const keep = new Set();
  let pos = 0;
  for (const t of todo) {
    const id = String(t.id);
    const sig = testSig(t);
    let el = existentes.get(id);
    if (el && el.dataset.sig === sig) {
      keep.add(el);
      const pick = el.querySelector("[data-testpick]");
      if (pick) pick.checked = state.testSel.has(t.id);
      const bar = el.querySelector("[data-testbar]");
      if (bar) bar.style.width = (t.status === "done" ? 100 : Math.max(0, Math.min(100, Number(t.progress) || 0))) + "%";
      const pctEl = el.querySelector("[data-testpct]");
      if (pctEl) {
        const pct = Math.max(0, Math.min(100, Number(t.progress) || 0));
        pctEl.textContent = t.status === "running"
          ? `${pct.toFixed(1)} %` + (t.fps ? ` ${Math.round(t.fps)} fps` : "") + (t.eta ? ` · ${fmtDur(t.eta)}` : "") : "";
      }
      const msgEl = el.querySelector("[data-testmsg]");
      if (msgEl) msgEl.innerHTML = testMsg(t) ? `<span>${esc(tmsg(testMsg(t)))}</span>` : "";
      // Si lleva un vídeo, nunca se mueve: quitar y reinsertar lo pausa.
      if (box.children[pos] !== el && !el.querySelector("video")) {
        box.insertBefore(el, box.children[pos] || null);
      }
      pos += 1;
      continue;
    }
    const d = document.createElement("div");
    d.innerHTML = testCardHtml(t);
    el = d.firstElementChild;
    el.dataset.sig = sig;
    el.dataset.id = id;
    keep.add(el);
    box.insertBefore(el, box.children[pos] || null);
    pos += 1;
  }
  for (const el of [...box.children]) if (!keep.has(el)) el.remove();
  renderTestsMore(list.length);
}

// scroll infinito, como en la cola
const TEST_PAGE = 50;
const TEST_LIMIT_MAX = 1000;  // el mismo tope que TESTS_MAX en el servidor
function renderTestsMore(shown) {
  const el = $("#testsmore");
  const total = state.testsTotal;
  el.hidden = !shown || shown >= total;
  if (el.hidden) return;
  el.textContent = state.testLimit >= TEST_LIMIT_MAX
    ? L(`Mostrando las primeras ${shown} de ${total}; afina el filtro para ver el resto.`,
        `Showing the first ${shown} of ${total}; narrow the filter to see the rest.`)
    : L(`Mostrando ${shown} de ${total} · cargando más al bajar…`, `Showing ${shown} of ${total} · scroll for more…`);
}
new IntersectionObserver((entries) => {
  if (!entries.some((e) => e.isIntersecting)) return;
  if (pollTests._more || state.view !== "tests") return;
  if (state.tests.length >= state.testsTotal || state.testLimit >= TEST_LIMIT_MAX) return;
  pollTests._more = true;
  state.testLimit = Math.min(TEST_LIMIT_MAX, state.testLimit + TEST_PAGE);
  pollTests().finally(() => { pollTests._more = false; });
}, { rootMargin: "600px" }).observe($("#testsmore"));

async function pollTests() {
  const seq = (pollTests._seq = (pollTests._seq || 0) + 1);
  clearTimeout(pollTests._t);
  if (state.view !== "tests") return;
  let activo = false;
  try {
    const r = await fetch("/api/tests?" + new URLSearchParams({
      filter: state.testFilter, limit: state.testLimit, q: state.testQ }));
    if (!r.ok) throw new Error(r.status);
    const d = await r.json();
    if (seq !== pollTests._seq) return;
    state.tests = d.tests || [];
    state.testsAll = d.all || [];
    // las tarjetas provisionales sobran en cuanto el servidor enseña las suyas
    state.testsAll.forEach((t) => { if (t.launch) testLaunchSeen.add(t.launch); });
    state.testStarting = (state.testStarting || []).filter((p) => !testLaunchSeen.has(p.launch));
    state.testsTotal = d.total ?? state.tests.length;
    state.testsBlocked = !!d.blocked;
    renderTestHold();
    state.testsClear = { clearable: d.clearable || 0, running: d.running || 0 };
    // lo marcado mientras se preparaba sigue marcado al pasar a la cola
    state.testsAll.forEach((t) => { if (t.prep && state.testSel.delete(t.prep)) state.testSel.add(t.id); });
    const vivas = new Set(state.testsAll.map((t) => t.id));
    state.testSel.forEach((id) => { if (!vivas.has(id)) state.testSel.delete(id); });
    renderTests(state.tests);
    renderTestChips();
    renderTestSelBar();
    $("#testsclear").hidden = !state.testsClear.clearable;
    activo = state.testStarting.length > 0
      || state.testsAll.some((t) => t.active);         // aunque el filtro no las enseñe
  } catch (e) {
    // red caída o servidor reiniciándose: se reintenta sin perder la vista
  }
  if (seq !== pollTests._seq) return;
  clearTimeout(pollTests._t);
  pollTests._t = setTimeout(pollTests, activo ? 1500 : 15000);
}

/* ---- filtros de Prueba, como los de la cola ---- */
// `key` es el `group` que da el servidor: cada prueba está en uno solo
const TEST_FILTERS = [
  { key: "", dot: "#4f9cf9", es: "Todas", en: "All" },
  { key: "running", dot: "#4f9cf9", es: "Convirtiendo", en: "Converting" },
  { key: "queued", dot: "#8a94a6", es: "En cola", en: "Queued" },
  { key: "ok", dot: "#3fb950", es: "Verificadas", en: "Verified" },
  { key: "review", dot: "#d29922", es: "A revisar", en: "To check" },
  { key: "error", dot: "#f85149", es: "Con error", en: "Failed" },
  { key: "canceled", dot: "#6e7681", es: "Canceladas", en: "Canceled" },
];
const testFilterKey = (k) => (TEST_FILTERS.some((f) => f.key === k) ? k : "");
// todas las del filtro puesto, estén cargadas en la lista o no
const filteredTests = () => state.testsAll.filter((t) => !state.testFilter || t.group === state.testFilter);

function renderTestChips() {
  const el = $("#testchips");
  el.hidden = !state.testsAll.length && !state.testQ;
  $("#testsearch").hidden = el.hidden;
  el.innerHTML = TEST_FILTERS.map((f) => {
    const n = f.key ? state.testsAll.filter((t) => t.group === f.key).length : state.testsAll.length;
    // los vacíos no estorban, salvo el que está puesto (para poder quitarlo)
    if (f.key && !n && f.key !== state.testFilter) return "";
    return `<div class="chip ${f.key ? "" : "chip-all"} ${f.key === state.testFilter ? "on" : ""}" data-tf="${f.key}">
      <span class="dot" style="background:${f.dot}"></span>${L(f.es, f.en)} <b>${n}</b></div>`;
  }).join("");
}

function setTestFilter(key, q = state.testQ) {
  key = testFilterKey(key);
  if (key === state.testFilter && q === state.testQ) return;
  state.testFilter = key;
  state.testQ = q;
  if ($("#testsearch").value.trim() !== q) $("#testsearch").value = q;
  state.testLimit = TEST_PAGE;  // cada filtro empieza por su primera página
  state.testSel.clear();        // lo marcado con otro filtro ya no se ve: no se arrastra
  renderTests(state.tests);
  renderTestChips();
  renderTestSelBar();
  pollTests();
}

$("#testchips").addEventListener("click", (e) => {
  const c = e.target.closest(".chip");
  if (!c) return;
  // pulsar el que ya está puesto lo quita (como en la cola)
  setTestFilter(c.dataset.tf === state.testFilter ? "" : c.dataset.tf);
  syncUrl(true);
});

let testSearchTimer = null;
$("#testsearch").addEventListener("input", (e) => {
  clearTimeout(testSearchTimer);
  testSearchTimer = setTimeout(() => {
    setTestFilter(state.testFilter, e.target.value.trim());
    syncUrl();
  }, 250);
});

/* ---- selección múltiple en Prueba: como la de la cola ---- */
const TEST_CAN = {
  full: (t) => t.status === "done" && !t.active,
  cancel: (t) => t.active,
  delete: (t) => !t.active,
  retry: (t) => ["error", "canceled", "review"].includes(t.group),
  move: (t) => t.status === "queued",
};
// el filtro de una prueba, tal como lo da el servidor en el resumen
const testGroup = (t) => (state.testsAll.find((x) => x.id === t.id) || {}).group;
const workerOptions = (sel) => (state.workers.length ? state.workers : [{ name: "local" }]).map((w) =>
  `<option value="${esc(w.name)}"${w.name === sel ? " selected" : ""}>${esc(w.name === "local" ? localName("este servidor", "this server") : w.name)}</option>`).join("");
// solo sobre las del filtro: si una marcada cambia de estado y deja de verse, no se toca
const selectedTests = (can) => filteredTests().filter((t) => state.testSel.has(t.id) && (!can || can(t)));

function renderTestSelBar() {
  const total = filteredTests().length, n = selectedTests().length;
  $("#testall").hidden = !total;
  const all = $("#testselectall");
  all.checked = total > 0 && n === total;
  all.indeterminate = n > 0 && n < total;
  $("#testbars").hidden = !n;
  if (state.testBulkBusy) return;            // «Trabajando…» hasta que acabe
  $("#testselcount").textContent = L(`${n} seleccionada${n === 1 ? "" : "s"}`, `${n} selected`);
  $("#tbulkclear").textContent = L("Limpiar selección", "Clear selection");
  const boton = (id, k, una, varias) => {
    const c = selectedTests(TEST_CAN[k]).length;
    $(id).hidden = !c;
    $(id).textContent = c > 1 ? varias(c) : una;
  };
  boton("#tbulkfull", "full", L("Convertir completamente", "Convert full video"),
        (c) => L(`Convertir ${c} completamente`, `Convert ${c} full videos`));
  boton("#tbulkretry", "retry", L("Repetir", "Repeat"), (c) => L(`Repetir ${c}`, `Repeat ${c}`));
  boton("#tbulktop", "move", L("Al principio", "To the front"), (c) => L(`${c} al principio`, `${c} to the front`));
  boton("#tbulkbottom", "move", L("Al final", "To the back"), (c) => L(`${c} al final`, `${c} to the back`));
  const mover = selectedTests(TEST_CAN.move).length;
  $("#tbulkmove").hidden = !mover || state.workers.length < 2;
  const wsel = $("#tbulkworker");
  if (!$("#tbulkmove").hidden && !wsel.matches(":focus")) wsel.innerHTML = workerOptions(wsel.value);
  $("#tbulkworkergo").textContent = mover > 1
    ? L(`Mover ${mover} a esa máquina`, `Move ${mover} to that machine`) : L("Mover a esa máquina", "Move to that machine");
  boton("#tbulkcancel", "cancel", L("Cancelar", "Cancel"), (c) => L(`Cancelar ${c}`, `Cancel ${c}`));
  boton("#tbulkdel", "delete", L("Borrar prueba", "Delete test"), (c) => L(`Borrar ${c} pruebas`, `Delete ${c} tests`));
}

const TEST_DONE = {
  cancel: (n) => L(`${n} cancelada(s)`, `${n} cancelled`),
  delete: (n) => L(`${n} borrada(s)`, `${n} deleted`),
  full: (n) => L(`${n} conversión(es) completa(s) encolada(s)`, `${n} full conversion(s) queued`),
  retry: (n) => L(`Repitiendo ${n}: preparando los fragmentos`, `Repeating ${n}: preparing the clips`),
  worker: (n) => L(`${n} cambiada(s) de máquina`, `${n} moved to another machine`),
  top: (n) => L(`${n} al principio`, `${n} to the front`),
  bottom: (n) => L(`${n} al final`, `${n} to the back`),
};

// `confirmArg`: qué preguntar antes (null = no hace falta); `extra`: más datos
async function runTestBulk(action, confirmArg, extra) {
  if (state.testBulkBusy) return;
  const ids = selectedTests(TEST_CAN[action] || TEST_CAN.move).map((t) => t.id);
  if (!ids.length || (confirmArg && !await askConfirm(confirmArg(ids.length))) || state.testBulkBusy) return;
  state.testBulkBusy = true;
  $("#testselbar").classList.add("busy");
  $("#testselcount").textContent = L("Trabajando…", "Working…");
  try {
    const r = await fetch("/api/tests/bulk", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, ids, ...(extra || {}) }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo", "Could not"), "bad", 8000); return; }
    const n = (d.done || []).length, errs = d.errors || [];
    let msg = TEST_DONE[action](n);
    if (errs.length) msg += L(` · ${errs.length} no se pudieron (siguen marcadas) — `, ` · ${errs.length} could not (still selected) — `) + reasonsText(errs);
    toast(msg, errs.length ? "bad" : "ok", errs.length ? 10000 : 4000);
    // las hechas se desmarcan; lo que no se pudo sigue marcado, para verlo
    (d.done || []).forEach((id) => state.testSel.delete(id));
  } catch (e) {
    toast(L("No se pudo hablar con el servidor: no se sabe si se hizo. Mira la lista antes de repetirlo.",
            "Could not reach the server: it is unknown whether it was done. Check the list before retrying."), "bad", 9000);
  } finally {
    state.testBulkBusy = false;
    $("#testselbar").classList.remove("busy");
    renderTests(state.tests);
    renderTestSelBar();
    pollTests();
  }
}

const repeatConfirm = (n) => ({
  title: n === 1 ? L("¿Repetir la prueba?", "Repeat the test?") : L(`¿Repetir ${n} pruebas?`, `Repeat ${n} tests?`),
  text: L("Con el mismo perfil y la misma máquina. La anterior y su vídeo se borran cuando la nueva está en cola.",
          "With the same profile and machine. The old one and its video are deleted once the new one is queued."),
  ok: n === 1 ? L("Repetir", "Repeat") : L(`Repetir ${n}`, `Repeat ${n}`), danger: false,
});
$("#tbulkretry").addEventListener("click", () => runTestBulk("retry", repeatConfirm));
$("#tbulktop").addEventListener("click", () => runTestBulk("top", null));
$("#tbulkbottom").addEventListener("click", () => runTestBulk("bottom", null));
$("#tbulkworkergo").addEventListener("click", () => runTestBulk("worker", null, { worker: $("#tbulkworker").value }));
$("#tbulkcancel").addEventListener("click", () => runTestBulk("cancel", (n) => ({
  title: n === 1 ? L("¿Cancelar la prueba?", "Cancel the test?") : L(`¿Cancelar ${n} pruebas?`, `Cancel ${n} tests?`),
  text: L("Las que se están convirtiendo se cortan y pierden lo que llevaban.",
          "Those converting stop and lose their progress."),
  ok: n === 1 ? L("Cancelar la prueba", "Cancel the test") : L(`Cancelar ${n} pruebas`, `Cancel ${n} tests`),
  cancel: L("Volver", "Go back"), danger: true,
})));
$("#tbulkdel").addEventListener("click", () => runTestBulk("delete", (n) => ({
  title: n === 1 ? L("¿Borrar la prueba?", "Delete the test?") : L(`¿Borrar ${n} pruebas?`, `Delete ${n} tests?`),
  text: L("Se borran también sus vídeos de Convertidos/pruebas (no se puede deshacer).",
          "Their videos in Convertidos/pruebas are deleted too (cannot be undone)."),
  ok: L(`Borrar ${n}`, `Delete ${n}`), danger: true,
})));
$("#tbulkfull").addEventListener("click", () => runTestBulk("full", (n) => ({
  title: n === 1 ? L("¿Encolar la conversión completa?", "Queue the full conversion?")
                 : L(`¿Encolar ${n} conversiones completas?`, `Queue ${n} full conversions?`),
  text: L("Cada una con el perfil y la máquina de su prueba. Las pruebas encoladas se borran.",
          "Each with its test's profile and machine. The queued tests are deleted."),
  ok: L(`Encolar ${n}`, `Queue ${n}`), danger: false,
})));
$("#tbulkclear").addEventListener("click", () => {
  state.testSel.clear();
  renderTests(state.tests);
  renderTestSelBar();
});
$("#testselectall").addEventListener("change", (e) => {
  state.testSel = new Set(e.target.checked ? filteredTests().map((t) => t.id) : []);
  renderTests(state.tests);
  renderTestSelBar();
});
$("#tests").addEventListener("change", async (e) => {
  const maq = e.target.closest && e.target.closest("[data-testworker]");
  if (maq) {
    await testAction("worker", Number(maq.dataset.testworker), { worker: maq.value });
    return;
  }
  const cb = e.target.closest && e.target.closest("[data-testpick]");
  if (!cb) return;
  const id = Number(cb.dataset.testpick);
  if (cb.checked) state.testSel.add(id); else state.testSel.delete(id);
  renderTestSelBar();
});

// una acción de la tarjeta que va por la misma puerta que las de en bloque
async function testAction(action, id, extra) {
  const r = await fetch("/api/tests/bulk", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, ids: [id], ...(extra || {}) }),
  }).catch(() => null);
  const d = r ? await r.json().catch(() => ({})) : {};
  const err = !r || !r.ok ? d.detail || L("No se pudo", "Could not") : ((d.errors || [])[0] || {}).error;
  toast(err || TEST_DONE[action](1), err ? "bad" : "ok", err ? 8000 : 4000);
  if (err) $$("#tests [data-testworker]").forEach((s) => {     // el desplegable, como estaba
    const t = state.tests.find((x) => String(x.id) === s.dataset.testworker);
    if (t) s.value = t.worker || "local";
  });
  pollTests();
}

$("#testsclear").addEventListener("click", async () => {
  const c = state.testsClear || {};
  const enMarcha = c.running || 0;
  const n = c.clearable || 0;
  if (!n) return;
  if (!await askConfirm({
    title: L("Borrar todas las pruebas", "Delete all tests"),
    text: L(`Se BORRARÁN ${n} prueba${n === 1 ? "" : "s"} con sus vídeos de Convertidos/pruebas (no se puede deshacer).`,
            `${n} test${n === 1 ? "" : "s"} and their videos in Convertidos/pruebas will be DELETED (cannot be undone).`)
      + (enMarcha ? "\n\n" + L(`${enMarcha} en marcha no se tocan.`, `${enMarcha} running are left alone.`) : ""),
    ok: L(`Borrar ${n}`, `Delete ${n}`), danger: true,
  })) return;
  const r = await fetch("/api/tests/clear", { method: "POST" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudieron borrar", "Could not delete them"), "bad"); return; }
  const err = (d.errors || []).length;
  toast(L(`${d.deleted} prueba${d.deleted === 1 ? "" : "s"} borrada${d.deleted === 1 ? "" : "s"}`, `${d.deleted} test${d.deleted === 1 ? "" : "s"} deleted`)
    + (err ? L(` · ${err} con error: ${d.errors[0].error}`, ` · ${err} failed: ${d.errors[0].error}`) : ""), err ? "bad" : "ok", err ? 8000 : 4000);
  pollTests();
});

// Se puede lanzar otra mientras una se prepara: cada tanda lleva sus tarjetas
// provisionales, y la selección se suelta ya para poder marcar los siguientes.
let testLaunchSeq = 0;
const testLaunchSeen = new Set();       // tandas que el servidor ya está preparando
$("#testconv").addEventListener("click", async () => {
  const paths = [...state.selected];
  if (!paths.length) return;
  if (!state.preset) { toast(L("Elige un perfil de HandBrake", "Choose a HandBrake profile"), "bad"); return; }
  const preset = state.preset, worker = state.worker;
  const sizes = new Map(paths.map((p) => [p, state.selSizes.get(p)]));
  const launch = `${Date.now()}-${++testLaunchSeq}`;
  // La tarjeta aparece ya en Prueba; se rellena cuando el servidor corta los
  // fragmentos y encola el trabajo (igual que la ventana del afinado).
  const presetName = ((state.presets || []).find((p) => p.full === preset) || {}).name || preset;
  // que la nueva no quede escondida por un filtro o una búsqueda
  state.testFilter = state.testQ = $("#testsearch").value = "";
  state.testSel.clear();
  state.testStarting = [...paths.map((path, i) => ({
    id: `pend${launch}-${i}`,
    launch,
    name: String(path).split("/").pop(),
    path,
    preset_full: preset,
    preset: presetName,
    worker: worker || "local",
    duration: 60,
  })), ...(state.testStarting || [])];
  state.selected.clear();
  state.selSizes.clear();
  state.allSelView = "";
  markRows(false);
  syncSelectAll();
  renderSelbar();
  setView("tests");
  renderTests(state.tests || []);

  let r = null, d = {};
  try {
    r = await fetch("/api/tests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths, preset, worker, launch }),
    });
    d = await r.json().catch(() => ({}));
  } catch (e) { r = null; }
  state.testStarting = state.testStarting.filter((p) => p.launch !== launch);
  // con muchas, la respuesta tarda y el navegador o un proxy pueden cortarla:
  // el servidor sigue preparándolas y se ven en la lista
  if (testLaunchSeen.has(launch) && (!r || r.status >= 502)) { pollTests(); return; }
  const canceladas = (d.skipped || []).filter((s) => s.reason === "canceled").length;
  if (!r || !r.ok || (!d.created && !canceladas)) {
    // no salió ninguna: vuelven a quedar marcados, sin pisar lo que se haya
    // marcado entretanto ni sacar a nadie de la pestaña en la que esté
    if (!state.selected.size) {
      paths.forEach((p) => { state.selected.add(p); if (sizes.get(p) != null) state.selSizes.set(p, sizes.get(p)); });
    }
    if (state.view === "tests" && !state.testStarting.length) setView("lib");
    $$("input.pick").forEach((cb) => {
      cb.checked = state.selected.has(cb.dataset.path);
      cb.closest("tr").classList.toggle("sel", cb.checked);
    });
    syncSelectAll();
    renderSelbar();
  }
  renderTests(state.tests || []);
  if (!r || !r.ok) {
    toast(d.detail || L("No se pudo lanzar la prueba", "Could not start the test"), "bad");
    return;
  }
  const sk = d.skipped || [];
  if (canceladas && canceladas === sk.length && !d.created) { pollTests(); return; }   // ya se dijo al cancelar
  const avisos = d.warnings || [];
  let msg = L(`${d.created} prueba(s) en marcha: tres fragmentos de 20 s del vídeo`,
             `${d.created} test(s) running: three 20 s clips from the video`);
  const por = {};
  sk.forEach((s) => { por[s.reason] = (por[s.reason] || 0) + 1; });
  if (por.canceled) msg += L(` · ${por.canceled} canceladas antes de empezar`, ` · ${por.canceled} canceled before starting`);
  if (por.outside) msg += L(` · ${por.outside} fuera de la biblioteca`, ` · ${por.outside} outside the library`);
  if (por.queued) msg += L(` · ${por.queued} ya tienen una prueba en marcha`, ` · ${por.queued} already have a test running`);
  if (por.missing) msg += L(` · ${por.missing} no existen`, ` · ${por.missing} do not exist`);
  if (por.probe) msg += L(` · ${por.probe} sin duración legible`, ` · ${por.probe} with unreadable duration`);
  if (por.cut) {
    msg += L(` · ${por.cut} no se pudieron cortar`, ` · ${por.cut} could not be cut`);
    if (!d.created && sk.length === 1 && sk[0].detail) msg += `: ${sk[0].detail}`;
  }
  avisos.forEach((a) => { msg += ` · ⚠ ${a}`; });
  (d.notes || []).forEach((n) => { msg += ` · ${n}`; });
  toast(msg, d.created && !avisos.length ? "ok" : "bad",
        avisos.length ? 12000 : (sk.length || (d.notes || []).length ? 9000 : 5000));
  if (state.view === "tests") pollTests();
});

$("#tests").addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("button[data-tact]");
  if (!b) return;
  const id = b.dataset.id, act = b.dataset.tact;
  const t = (state.tests || []).find((x) => String(x.id) === String(id));
  if (act === "cancel") {
    b.disabled = true;
    try {
      const r = await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
      if (!r.ok) {
        b.disabled = false;
        toast(L("No se pudo cancelar la prueba", "Could not cancel the test"), "bad");
      }
    } catch (e) {
      b.disabled = false;
      toast(L("No se pudo cancelar la prueba", "Could not cancel the test"), "bad");
    }
    pollTests();
    return;
  }
  if (act === "retry") {
    // la terminada «a revisar» tiene un vídeo que se va a borrar: se pregunta
    if (t && t.status === "done" && !await askConfirm(repeatConfirm(1))) return;
    b.disabled = true;
    await testAction("retry", Number(id));
    b.disabled = false;
    return;
  }
  if (act === "del") {
    const donde = t && t.out_path ? `\n\n${t.out_path}` : "";
    if (!await askConfirm(L(`¿Borrar la prueba y su vídeo?${donde}`, `Delete the test and its video?${donde}`))) return;
    b.disabled = true;
    const r = await fetch(`/api/tests/${id}`, { method: "DELETE" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { b.disabled = false; toast(d.detail || L("No se pudo borrar la prueba", "Could not delete the test"), "bad"); return; }
    toast(L("Prueba borrada", "Test deleted"), "ok");
    pollTests();
    return;
  }
  if (act === "full") {
    if (!t) return;
    const maq = (t.worker || "local") === "local" ? localName("este servidor", "this server") : t.worker;
    if (!await askConfirm(L(`¿Encolar la conversión completa de «${t.name}» con el perfil «${t.preset_full}» en ${maq}?\n\nSe borrará la prueba.`,
                   `Queue the full conversion of “${t.name}” with profile “${t.preset_full}” on ${maq}?\n\nThe test will be deleted.`))) return;
    b.disabled = true;
    const r = await fetch(`/api/tests/${id}/full`, { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { b.disabled = false; toast(d.detail || L("No se pudo encolar la conversión", "Could not queue the conversion"), "bad"); return; }
    if (d.warning) toast(d.warning, "bad", 9000);
    else toast(L("Conversión completa encolada", "Full conversion queued"), "ok");
    await pollJobs();
    setView("queue");
  }
});

/* ---------------- cola ---------------- */
const STATUS_LABEL = {
  es: { queued: "en cola", preparing: "preparando", running: "convirtiendo", done: "terminado", error: "error", canceled: "cancelado" },
  en: { queued: "queued", preparing: "preparing", running: "converting", done: "done", error: "error", canceled: "canceled" },
};
const statusLabel = (st) => (STATUS_LABEL[LANG] || STATUS_LABEL.es)[st] || st;

// Lo que va fijo bajo la cabecera (títulos de la tabla, barras de la cola)
// se coloca según lo que la cabecera mide de verdad: en una tablet se parte en
// dos líneas, y con una altura fija quedaba tapado.
function syncQueueSticky() {
  const top = document.querySelector(".top");
  if (top) document.documentElement.style.setProperty("--top-h", top.offsetHeight + "px");
}
window.addEventListener("resize", syncQueueSticky);
window.addEventListener("orientationchange", syncQueueSticky);
if (window.ResizeObserver) {
  new ResizeObserver(syncQueueSticky).observe(document.querySelector(".top"));
}

// los mensajes de estado los escribe el servidor en español; aquí se traducen
// (`SRV`: los servidores multimedia vigilados, «Jellyfin», «Emby/Plex»…)
const SRV = "((?:Jellyfin|Emby|Plex)(?:/(?:Jellyfin|Emby|Plex))*)";
const MSGS = [
  [/^completado y verificado(.*)$/i, (m, rest) => `completed and verified${tmsg(rest)}`],
  [/^ \(prueba\)$/i, () => " (test)"],
  [/^prueba sin salida$/i, () => "test produced no output"],
  [/^completado, revisar(.*)$/i, (m, rest) => `completed, needs review${tmsg(rest)}`],
  [/^arrancando HandBrakeCLI$/i, () => "starting HandBrakeCLI"],
  [/^cancelado por el usuario$/i, () => "cancelled by the user"],
  [/^cancelado antes de empezar$/i, () => "cancelled before starting"],
  [new RegExp(`^reencolado: ${SRV} empezó a transcodificar$`, "i"), (m, s) => `re-queued: ${s} started transcoding`],
  [/^reenganchado tras reiniciar la app$/i, () => "re-attached after restarting the app"],
  [/^interrumpido: el proceso de HandBrake ya no existe$/i, () => "interrupted: the HandBrake process no longer exists"],
  [/^sustituyendo el original…$/i, () => "replacing the original…"],
  [/^sustitución deshecha$/i, () => "replacement undone"],
  [/^▶ reanudado$/i, () => "▶ resumed"],
  [/^⏸ pausado mientras se prepara un vídeo para verlo$/i, () => "⏸ paused while a video is prepared for playback"],
  [/^se está preparando un vídeo para verlo$/i, () => "a video is being prepared for playback"],
  [new RegExp(`^⏸ pausado: ${SRV} transcodificando — (.+)$`, "i"), (m, s, w) => `⏸ paused: ${s} transcoding — ${w}`],
  [/^⏸ pausado por ti$/i, () => "⏸ paused by you"],
  [/^⏸ pausado por ti \(recuperado tras reinicio\)$/i, () => "⏸ paused by you (restored after restart)"],
  [/^⏸ pausa pedida a (.+)$/i, (m, w) => `⏸ pause requested on ${w}`],
  [/^▶ reanudando en (.+)$/i, (m, w) => `▶ resuming on ${w}`],
  [/^en marcha en (.+)$/i, (m, w) => `running on ${w}`],
  [/^la máquina (.+) dejó de responder$/i, (m, w) => `machine ${w} stopped responding`],
  [/^la máquina (.+) se reinició y ya no lo estaba convirtiendo$/i, (m, w) => `machine ${w} restarted and was no longer converting it`],
  [/^HandBrake salió con código (.+)$/i, (m, c) => `HandBrake exited with code ${c}`],
  [/^cancelando en (.+)…$/i, (m, w) => `cancelling on ${w}…`],
  [/^original sustituido \(copia en (.+)\)$/i, (m, d) => `original replaced (backup in ${d})`],
  [/^original sustituido \(original borrado\)$/i, () => "original replaced (original deleted)"],
  [/^error al sustituir: (.+)$/i, (m, e) => `error replacing: ${e}`],
  [/^no se pudo repetir: (.+)$/i, (m, e) => `could not repeat: ${tmsg(e)}`],
  [/^el original está fuera de la biblioteca$/i, () => "the original is outside the library"],
  [/^el original ya no está$/i, () => "the original is gone"],
  [/^ya hay otra igual en marcha$/i, () => "an identical one is already running"],
  [/^no se pudo leer la duración del vídeo$/i, () => "the video duration could not be read"],
  [/^no se pudieron cortar los fragmentos$/i, () => "the clips could not be cut"],
  [/^la nueva está en marcha, pero esta no se pudo borrar: (.+)$/i, (m, e) => `the new one is running, but this one could not be deleted: ${e}`],
  [/^revisar: (.+)$/i, (m, e) => `needs review: ${e}`],
  // --- reencolados, cierres y pausas (mensajes que el servidor guarda en español)
  [/^reencolado: (.+)$/i, (m, w) => `re-queued: ${tmsg(w)}`],
  [/^el contenedor se paró$/i, () => "the container was stopped"],
  [/^se cortó a medias \(la app o el contenedor se cerró\)$/i, () => "cut short (the app or the container went down)"],
  [/^la máquina (.+) se reinició a mitad$/i, (m, w) => `machine ${w} restarted mid-job`],
  [/^(.+) se paró$/i, (m, w) => `${w} was stopped`],
  [/^se interrumpió (\d+) veces seguidas \((.+)\): revísalo$/i, (m, n, w) => `interrupted ${n} times in a row (${tmsg(w)}): check it`],
  [/^comprobando la conversión…$/i, () => "checking the conversion…"],
  [/^prueba de velocidad$/i, () => "speed test"],
  [/^⏸ pausado: (.+) transcodificando; se reanuda solo$/i, (m, s) => `⏸ paused: ${s} is transcoding; it resumes by itself`],
  [/^⏸ pausado por (.+) \(recuperado tras reinicio\)$/i, (m, s) => `⏸ paused by ${s} (restored after restart)`],
  [/^pausado por ti \((.+) también transcodifica\)$/i, (m, s) => `paused by you (${s} is transcoding too)`],
  [/^pausado por (.+)$/i, (m, s) => `paused by ${s}`],
  [/^no se pudo deshacer: (.+)$/i, (m, e) => `could not undo: ${e}`],
  [/^no se pudo cerrar: (.+)$/i, (m, e) => `could not close: ${e}`],
  [/^no se pudo preparar: (.+)$/i, (m, e) => `could not prepare: ${e}`],
  [/^no se pudo arrancar HandBrakeCLI: (.+)$/i, (m, e) => `could not start HandBrakeCLI: ${e}`],
  // --- el cartel de pausa de la cola
  [/^pausa manual$/i, () => "manual pause"],
  [new RegExp(`^${SRV} transcodificando — (.+)$`, "i"), (m, s, w) => `${s} transcoding — ${w}`],
];

// Los detalles de cada comprobación se guardan en español con la conversión
// (son parte del trabajo, no de la interfaz): se traducen al enseñarlos.
const CHECK_DETAILS = [
  [/^no existe la salida$/i, () => "the output does not exist"],
  [/^cabecera legible$/i, () => "readable header"],
  [/^sin vídeo$/i, () => "no video"],
  [/^(.+) → (.+) \(dif\. (.+)s\)$/i, (m, a, b, d) => `${a} → ${b} (diff. ${d} s)`],
  [/^(\d+) pista\(s\) en la salida vs (\d+) en el original$/i, (m, a, b) => `${a} track(s) in the output vs ${b} in the original`],
  [/^el original no tenía audio$/i, () => "the original had no audio"],
  [/^(\d+) de (\d+) previstas$/i, (m, a, b) => `${a} of ${b} expected`],
  [/^(\d+) s decodificados limpios$/i, (m, n) => `${n} s decoded cleanly`],
  [/^timeout al decodificar$/i, () => "timed out while decoding"],
  [/^ffmpeg terminó con código (.+)$/i, (m, c) => `ffmpeg exited with code ${c}`],
  [/^(\d+) paquetes en orden$/i, (m, n) => `${n} packets in order`],
  [/^(\d+) repetidos y (\d+) retrocesos en (\d+) paquetes$/i, (m, a, b, c) => `${a} repeated and ${b} going backwards in ${c} packets`],
  [/^no se pudieron leer las marcas de tiempo$/i, () => "could not read the timestamps"],
  [/^(.+) → (.+) \((\d+)% menos\)$/i, (m, a, b, p) => `${a} → ${b} (${p}% smaller)`],
  [/^(.+) → (.+) \((\d+)% más\)$/i, (m, a, b, p) => `${a} → ${b} (${p}% larger)`],
];

function langName(code) {
  const c = String(code || "").trim().toLowerCase();
  if (!c || c === "und") return L("sin idioma", "undetermined");
  try {
    const dn = new Intl.DisplayNames([LANG === "en" ? "en" : "es"], { type: "language" });
    return dn.of(c) || c;
  } catch (e) {
    return c;
  }
}

function trackChipHtml(t, showSrc) {
  const q = [];
  if (t.codec) q.push(String(t.codec).toUpperCase());
  if (t.channels) q.push(channelsName(t.channels));
  if (t.bitrate) q.push(`${Math.round(t.bitrate / 1000)} kbps`);
  if (t.forced) q.push(L("forzada", "forced"));
  const src = t.src === "burn" ? L("quemada en el vídeo", "burned into video")
    : t.src === "conv" ? L("convertida", "converted") : L("original", "original");
  return `<span class="ckt"><b>${esc(langName(t.lang))}</b> · ${esc(q.join(" "))}`
    + (showSrc && t.src ? ` <span class="ckts ${esc(t.src)}">${esc(src)}</span>` : "") + `</span>`;
}

function chkTracksHtml(c) {
  if (c.before) return "";             // ya se muestra en el bloque antes/después
  if (!c.tracks || !c.tracks.length) return "";
  return `<span class="cktrks">${c.tracks.map((t) => trackChipHtml(t, true)).join("")}</span>`;
}

function tracksCompareHtml(checks, previsto) {
  const defs = [["audio", L("Audio", "Audio")], ["subs", L("Subtítulos", "Subtitles")]];
  const blocks = [];
  for (const [key, label] of defs) {
    const c = (checks || []).find((x) => x.key === key && Array.isArray(x.before));
    if (!c) continue;
    const antes = (c.before || []).map((t) => trackChipHtml(t, false)).join("") || `<span class="dim">${L("ninguno", "none")}</span>`;
    const despues = (c.tracks || []).map((t) => trackChipHtml(t, true)).join("") || `<span class="dim">${L("ninguno", "none")}</span>`;
    const lbl = previsto ? L("Después (previsto)", "After (expected)") : L("Después", "After");
    blocks.push(`<div class="ckcmp">
      <div class="ckcmptitle">${esc(label)}</div>
      <div class="ckcmprow"><span class="ckcmplbl">${L("Antes (original)", "Before (original)")}</span>${antes}</div>
      <div class="ckcmprow"><span class="ckcmplbl">${esc(lbl)}</span>${despues}</div>
    </div>`);
  }
  return blocks.length ? `<div class="ckcmpbox">${blocks.join("")}</div>` : "";
}

// Nombre de esta máquina en la interfaz: el de Ajustes si se ha puesto, o
// «este servidor» / «Esta máquina» como siempre.
function localName(es, en) {
  const n = String((state.settings || {}).server_name || "").trim();
  return n || L(es, en);
}

function tdetail(text) {
  if (!text || LANG !== "en") return text || "";
  for (const [re, fn] of CHECK_DETAILS) {
    const mm = re.exec(text);
    if (mm) return fn(...mm);
  }
  return text;
}

function tmsg(text) {
  if (!text || LANG !== "en") return text || "";
  for (const [re, fn] of MSGS) {
    const mm = re.exec(text);
    if (mm) return fn(...mm);
  }
  return text;
}

function queuedEstimate(j) {
  const parts = [];
  if (j.est_seconds) parts.push(`≈${fmtDur(j.est_seconds)}`);
  if (j.est_size) parts.push(`≈${fmtSize(j.est_size)}`);
  if (j.est_cost != null) parts.push(`≈${fmtEur(j.est_cost)}`);
  const head = L("en espera", "waiting");
  if (!parts.length) return L("en espera · estimación: sin datos", "waiting · estimate: no data");
  return `${head} · ${parts.join(" · ")}`;
}

function queuedEstimateTip(j) {
  const maquina = (j.worker || "local") === "local" ? localName("este servidor", "this server") : j.worker;
  const coste = j.est_cost != null
    ? L(` Coste eléctrico: ${j.watts} W en ${maquina} al precio del kWh de Ajustes. Cuenta el tiempo de reloj, pausas incluidas.`,
        ` Electricity: ${j.watts} W on ${maquina} at the price per kWh set in Settings. It counts wall time, pauses included.`)
    : "";
  if (!j.est_seconds && !j.est_size) {
    return L(`Todavía no hay conversiones medidas para este perfil en ${maquina}.`,
             `No measured conversions for this profile on ${maquina} yet.`);
  }
  return (j.est_worker
    ? L(`Estimado con las conversiones medidas en ${maquina} y el ratio del perfil.`,
        `Estimated from measured conversions on ${maquina} and the profile ratio.`)
    : L("Estimado con la media de todas las máquinas (esta todavía no tiene muestras de este perfil) y el ratio del perfil.",
        "Estimated from the average of all machines (this one has no samples for this profile yet) and the profile ratio.")) + coste;
}

// Dos acciones distintas para un trabajo terminado:
//  · «Quitar de la cola»: solo saca el trabajo de la lista; la conversión se
//    queda en la carpeta de salida.
//  · «Borrar convertido»: borra la conversión y saca el trabajo. Antes de nada
//    se pide al servidor la lista exacta de lo que desaparecería (dry-run) y se
//    enseña en la confirmación, como en las sustituciones.
function hasOutput(j) {
  return !!(j && j.out_path && !j.replaced);
}

// resumen de un trabajo cargado, con la misma forma que manda /api/jobs/selection
function jobBrief(j, sys) {
  const w = j.worker || "local";
  return {
    id: j.id, name: j.name, out_name: j.out_name, status: j.status, worker: w, verify_ok: j.verify_ok,
    replaced: !!j.replaced, out_path: !!j.out_path, ssim: j.ssim != null,
    ssim_requested: !!j.ssim_requested, has_backup: j.has_backup,
    paused: j.status === "running" && (w === "local"
      // este servidor puede llevar varios: los congelados vienen en una lista
      ? !!sys && (Array.isArray(sys.local_paused)
        ? sys.local_paused.map(String).includes(String(j.id))
        : !!(sys.suspended && String(sys.job_id) === String(j.id)))
      : !!j.pause_requested),
  };
}

// qué acciones admite cada uno: las mismas reglas que los botones de la tarjeta
const JOB_CAN = {
  cancel: (j) => j.status === "running" || j.status === "queued",
  pause: (j) => j.status === "running" && !j.paused,
  resume: (j) => j.status === "running" && j.paused,
  // también los terminados «a revisar» (duración cortada, sin audio…)
  retry: (j) => j.status === "error" || j.status === "canceled"
    || (j.status === "done" && j.verify_ok !== 1 && !j.replaced),
  replace: (j) => j.status === "done" && j.verify_ok === 1 && !j.replaced,
  // según tenga copia ESE trabajo (no según el ajuste de hoy); si no se
  // sabe (trabajos antiguos) se ofrece y el servidor contesta
  undo: (j) => j.status === "done" && j.replaced && j.has_backup !== false,
  // lo sustituido ya no tiene la conversión en la carpeta de salida
  ssim: (j) => j.status === "done" && !j.ssim && !j.ssim_requested && j.out_path && !j.replaced,
  worker: (j) => j.status === "queued",
  top: (j) => j.status === "queued",
  bottom: (j) => j.status === "queued",
  dequeue: (j) => j.status !== "running" && j.status !== "queued",
  delout: (j) => j.status !== "running" && j.status !== "queued" && hasOutput(j),
};

function selectedBriefs() {
  return [...state.jobSel].map((id) => state.jobInfo.get(id)).filter(Boolean);
}

async function fetchBriefs(body) {
  const r = await fetch("/api/jobs/selection", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(r.status);
  return (await r.json()).jobs || [];
}

// antes de actuar se pide el estado actual de lo seleccionado: lo que no está
// cargado puede haber cambiado (terminado, empezado…) desde que se marcó
async function refreshSelection() {
  if (!state.jobSel.size) return;
  const ids = [...state.jobSel];
  const fresh = await fetchBriefs({ ids });
  const vivos = new Set(fresh.map((b) => b.id));
  fresh.forEach((b) => state.jobInfo.set(b.id, b));
  ids.forEach((id) => { if (!vivos.has(id)) { state.jobSel.delete(id); state.jobInfo.delete(id); } });
}

function syncJobSelectAll() {
  const marcados = selectedBriefs().filter(jobMatches).length;
  const total = state.jobTotal || visibleJobs().length;
  const all = $("#jobselectall");
  all.checked = total > 0 && marcados >= total;
  all.indeterminate = marcados > 0 && !all.checked;
}

function dequeueConfirmText(jobs) {
  const partes = [];
  if (jobs.length === 1) {
    partes.push(L(`¿Quitar «${jobs[0].name}» de la cola?`, `Remove “${jobs[0].name}” from the queue?`));
  } else {
    partes.push(L(`¿Quitar ${jobs.length} trabajos de la cola?`, `Remove ${jobs.length} jobs from the queue?`));
  }
  const varios = jobs.length > 1;
  const quita = varios ? L("Solo desaparecen de la lista.", "They only disappear from the list.")
                       : L("Solo desaparece de la lista.", "It only disappears from the list.");
  partes.push(jobs.some(hasOutput)
    ? quita + " " + L(`No se borra ningún fichero: ${varios ? "las conversiones se quedan" : "la conversión se queda"} en la carpeta de salida y los originales en la biblioteca.`,
                      `No file is deleted: ${varios ? "the conversions stay" : "the conversion stays"} in the output folder and the originals in the library.`)
    : quita + " " + L("No se toca ningún fichero.", "No file is touched."));
  return partes.join("\n\n");
}
async function removePreview(ids) {
  try {
    const r = await fetch("/api/jobs/bulk-delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids, dry: true }),
    });
    return r.ok ? await r.json() : { files: [], skipped: [] };
  } catch (e) {
    return { files: [], skipped: [] };
  }
}

function removeConfirmText(jobs, pv) {
  const files = pv.files || [];
  const skipped = pv.skipped || [];
  const root = ((state.system && state.system.output_root) || "").replace(/\/+$/, "");
  const una = (f) => {
    // el servidor manda la ruta relativa a la carpeta de salida
    const rel = f.rel || (root && f.file.startsWith(root + "/") ? f.file.slice(root.length + 1) : f.file);
    const size = f.size ? ` · ${fmtSize(f.size)}` : "";
    return `  · ${rel}${size}`;
  };
  const partes = [];
  const n = jobs.length - skipped.length;
  if (n <= 0) {
    partes.push(L("No se puede borrar ninguna conversión de las seleccionadas.", "None of the selected conversions can be deleted."));
  } else if (files.length) {
    partes.push(L(`Se BORRARÁ${files.length === 1 ? "" : "N"} de la carpeta de salida (no se puede deshacer):`,
                  `This will be DELETED from the output folder (cannot be undone):`));
    partes.push(files.slice(0, 8).map(una).join("\n")
      + (files.length > 8 ? `\n  · ${L(`y ${files.length - 8} más`, `and ${files.length - 8} more`)}` : ""));
    partes.push(L("El trabajo sale también de la cola. Los originales de la biblioteca no se tocan.",
                  "The job also leaves the queue. Files in the library are untouched."));
  } else {
    partes.push(L("No hay conversión que borrar: el trabajo solo sale de la cola y no se toca ningún fichero.",
                  "There is no conversion to delete: the job only leaves the queue and no file is touched."));
  }
  if (skipped.length) {
    const why = skipped.slice(0, 3).map((s) => `  · ${s.name || "#" + s.id}: ${s.error}`).join("\n");
    partes.push(L(`${skipped.length} no se puede${skipped.length === 1 ? "" : "n"} borrar:`,
                  `${skipped.length} cannot be deleted:`) + "\n" + why);
  }
  partes.push(L("¿Borrar?", "Delete?"));
  return partes.join("\n\n");
}

/* ---------- pausa general de la cola ---------- */
function renderHold(sys) {
  const btn = $("#holdbtn");
  const on = !!(sys && sys.hold);
  btn.textContent = on ? L("Reanudar cola", "Resume queue") : L("Pausar cola", "Pause queue");
  btn.dataset.paused = on ? "1" : "0";
  btn.classList.toggle("ghost", !on);   // en pausa resalta: lo siguiente es reanudar
  if (on) $("#holdbox").hidden = true;
}

$("#holdbtn").addEventListener("click", async () => {
  if ((state.system || {}).hold) {
    const r = await fetch("/api/queue/resume", { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo reanudar", "Could not resume"), "bad"); return; }
    let msg = L("Cola reanudada", "Queue resumed");
    if (d.resumed) msg += L(` · ${d.resumed} trabajo(s) siguen donde iban`, ` · ${d.resumed} job(s) carry on`);
    if (d.waiting) msg += L(` · ${d.waiting} siguen en pausa porque ${(state.system || {}).media_names || "Jellyfin"} está transcodificando: se reanudan solos al terminar`,
                            ` · ${d.waiting} stay paused because ${(state.system || {}).media_names || "Jellyfin"} is transcoding: they resume by themselves`);
    if ((d.failed || []).length) msg += L(` · ${d.failed.length} no se pudieron reanudar`, ` · ${d.failed.length} could not resume`);
    toast(msg, (d.failed || []).length ? "bad" : "ok", d.waiting || (d.failed || []).length ? 10000 : 4000);
    await pollJobs();
    return;
  }
  const box = $("#holdbox");
  if (!box.hidden) { box.hidden = true; return; }
  const n = jobCount("running");
  box.innerHTML = `
    <div class="hopt"><button class="btn" data-hold="drain">${L("Dejar terminar", "Let them finish")}</button>
      <span class="dim small">${n
        ? L(`Los ${n} que están convirtiendo acaban y no empieza nada más. Lo seguro antes de actualizar: cuando no quede ninguno, actualizas sin perder nada.`,
            `The ${n} converting now finish and nothing else starts. The safe choice before updating: once none are left, update without losing anything.`)
        : L("No empieza nada más. Como ahora no hay nada convirtiendo, ya puedes actualizar.",
            "Nothing else starts. Nothing is converting now, so you can update right away.")}</span></div>
    ${n ? `<div class="hopt"><button class="btn ghost" data-hold="freeze">${L("Congelar también", "Freeze them too")}</button>
      <span class="dim small">${L(
        "Además se congelan los que están convirtiendo y siguen donde iban al reanudar. Libera la máquina ya, pero si reinicias el contenedor mientras tanto esos trabajos se pierden.",
        "Running jobs are frozen too and carry on where they were when resumed. Frees the machine now, but restarting the container meanwhile loses them.")}</span></div>` : ""}
    <div><button class="btn ghost tiny" data-hold="">${L("Cancelar", "Cancel")}</button></div>`;
  box.hidden = false;
});

$("#holdbox").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-hold]");
  if (!b) return;
  $("#holdbox").hidden = true;
  if (!b.dataset.hold) return;
  const r = await fetch("/api/queue/pause", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: b.dataset.hold }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudo pausar", "Could not pause"), "bad"); return; }
  toast(L("Cola en pausa", "Queue paused"), "ok");
  await pollJobs();
});

/* ---------- filtros de la cola, como los chips de códec de Biblioteca ---------- */
const JOB_FILTERS = [
  { key: "", dot: "#4f9cf9", es: "Todos", en: "All", test: () => true },
  { key: "running", dot: "#4f9cf9", es: "Convirtiendo", en: "Converting", test: (j) => j.status === "running" },
  // pausados (a mano o la pausa pedida a un agente): para reanudarlos de golpe
  { key: "paused", dot: "#d29922", es: "Pausados", en: "Paused",
    test: (j) => j.status === "running" && ("paused" in j ? j.paused : !!(j.pause_requested || j.pause_manual || j.pause_auto)) },
  { key: "queued", dot: "#8a94a6", es: "En cola", en: "Queued", test: (j) => j.status === "queued" },
  { key: "done", dot: "#3fb950", es: "Terminados", en: "Done", test: (j) => j.status === "done" },
  // de los terminados: los que esperan a «Sustituir original» y los ya sustituidos
  { key: "unreplaced", dot: "#a371f7", es: "Sin sustituir", en: "Not replaced", test: (j) => j.status === "done" && !j.replaced },
  { key: "replaced", dot: "#39c5cf", es: "Sustituidos", en: "Replaced", test: (j) => j.status === "done" && !!j.replaced },
  // terminados cuya verificación no salió bien del todo (el «⚠ revisar»)
  { key: "review", dot: "#d29922", es: "A revisar", en: "To check", test: (j) => j.status === "done" && j.verify_ok !== 1 },
  { key: "error", dot: "#f85149", es: "Con error", en: "Failed", test: (j) => j.status === "error" },
  { key: "canceled", dot: "#6e7681", es: "Cancelados", en: "Canceled", test: (j) => j.status === "canceled" },
];

function jobFilterDef() {
  return JOB_FILTERS.find((f) => f.key === state.jobFilter) || JOB_FILTERS[0];
}

// trabajos que se ven con el filtro puesto (la selección y «seleccionar
// todo» van solo sobre estos, para no tocar nada que no esté a la vista)
function visibleJobs() {
  return state.jobs.filter(jobMatches);
}

// ¿se llama así? (el nombre del original o el que se le puso en la cola)
const nameHas = (q, ...nombres) => !q || nombres.some((n) => String(n || "").toLowerCase().includes(q.toLowerCase()));
const jobMatches = (j) => jobFilterDef().test(j) && nameHas(state.jobQ, j.name, j.out_name);

const JOB_PAGE = 200;
const JOB_LIMIT_MAX = 5000;   // el mismo tope que /api/jobs en el servidor

function jobsUrl() {
  return "/api/jobs?" + new URLSearchParams({
    filter: state.jobFilter, limit: state.jobLimit, q: state.jobQ,
    logs: [...state.logOpen].join(","),      // el log, solo de las tarjetas abiertas
  });
}

// cuántos hay de cada filtro: los del servidor (todos), o los cargados si no
// los manda (servidor antiguo)
function jobCount(key) {
  if (state.jobCounts && key in state.jobCounts) return state.jobCounts[key];
  const f = JOB_FILTERS.find((x) => x.key === key) || JOB_FILTERS[0];
  return state.jobs.filter(f.test).length;
}

function renderJobChips() {
  const el = $("#jobchips");
  el.hidden = jobCount("") === 0;
  $("#jobsearch").hidden = el.hidden && !state.jobQ;
  if (el.hidden) return;
  const cur = jobFilterDef().key;
  el.innerHTML = JOB_FILTERS.map((f) => {
    const n = state.jobQ && state.jobFound ? state.jobFound[f.key] || 0 : jobCount(f.key);
    // los vacíos no estorban, salvo el que está puesto (para poder quitarlo)
    if (f.key && !n && f.key !== cur) return "";
    return `<div class="chip ${f.key ? "" : "chip-all"} ${f.key === cur ? "on" : ""}" data-jf="${f.key}">
      <span class="dot" style="background:${f.dot}"></span>${L(f.es, f.en)} <b>${n}</b></div>`;
  }).join("");
}

$("#jobchips").addEventListener("click", (e) => {
  const c = e.target.closest(".chip");
  if (!c) return;
  // pulsar el que ya está puesto lo quita (como en Biblioteca)
  state.jobFilter = c.dataset.jf && c.dataset.jf !== state.jobFilter ? c.dataset.jf : "";
  localStorage.setItem("jobFilter", state.jobFilter);
  state.jobLimit = JOB_PAGE;      // cada filtro empieza por su primera página
  syncUrl(true);
  renderJobs();                   // al momento con lo cargado; luego, del servidor
  pollJobs();
});

let jobSearchTimer = null;
$("#jobsearch").addEventListener("input", (e) => {
  clearTimeout(jobSearchTimer);
  jobSearchTimer = setTimeout(() => {
    state.jobQ = e.target.value.trim();
    state.jobLimit = JOB_PAGE;
    syncUrl();
    renderJobs();                 // al momento con lo cargado; luego, del servidor
    pollJobs();
  }, 250);
});

// scroll infinito: al asomar el final de la lista se pide la página siguiente
function renderJobsMore(shown) {
  const el = $("#jobsmore");
  const total = state.jobTotal || shown;
  el.hidden = !shown || shown >= total;
  if (el.hidden) return;
  if (state.jobLimit >= JOB_LIMIT_MAX) {
    // el servidor no da más de 5000: decirlo y parar, no prometer más
    el.textContent = L(`Mostrando los primeros ${shown} de ${total}; afina el filtro para ver el resto.`,
                       `Showing the first ${shown} of ${total}; narrow the filter to see the rest.`);
    return;
  }
  el.textContent = L(`Mostrando ${shown} de ${total} · cargando más al bajar…`,
                     `Showing ${shown} of ${total} · scroll for more…`);
}

const jobsMoreObs = new IntersectionObserver((entries) => {
  if (!entries.some((e) => e.isIntersecting)) return;
  if (pollJobs._more || state.view !== "queue") return;
  if (state.jobs.length >= state.jobTotal || state.jobs.length < state.jobLimit) return;
  if (state.jobLimit >= JOB_LIMIT_MAX) return;   // ya se pidió todo lo que da el servidor
  pollJobs._more = true;
  state.jobLimit = Math.min(JOB_LIMIT_MAX, state.jobLimit + JOB_PAGE);
  pollJobs().finally(() => { pollJobs._more = false; });
}, { rootMargin: "600px" });
jobsMoreObs.observe($("#jobsmore"));

// ¿Se puede renombrar la conversión? Terminada, verificada o no, sin sustituir
// y con el fichero en disco (lo comprueba el servidor otra vez).
function canRenameJob(j) {
  if (j.replaced || ["bench", "test"].includes(j.kind || "")) return false;
  return ["queued", "running"].includes(j.status) || (j.status === "done" && !!j.out_path);
}

function jobOutExt(j) {
  const m = /(\.[^./\\]+)$/.exec(j.out_path || "");
  if (m) return m[1];
  // aún no ha empezado: la del formato de su perfil
  const p = (state.presets || []).find((x) => x.full === j.preset_full);
  return p ? { av_mp4: ".mp4", av_webm: ".webm" }[p.format] || ".mkv" : "";
}

function jobStem(name) {
  return String(name || "").replace(/\.[^./\\]+$/, "");
}

// el fichero que sale: con otro nombre (renombrado) o con otra extensión que
// el original («Peli.mpg» → «Peli.mkv»). null si se llama igual o aún no hay
function jobNewName(j) {
  if (!(j.out_name && j.status === "queued") && (!["running", "done"].includes(j.status) || !jobOutExt(j))) return null;
  const fin = finalLibraryName(j);
  return fin === j.name ? null : fin;
}

// doble toque (o doble clic) en el nombre: un campo para el nombre final
function startJobRename(id) {
  const j = state.jobs.find((x) => String(x.id) === String(id));
  const el = document.querySelector(`.jobname[data-rename="${id}"]`);
  if (!j || !el || !canRenameJob(j)) return;
  state.jobRename = j.id;
  const ext = jobOutExt(j);
  const actual = j.out_name || jobStem(j.name);
  el.classList.add("renaming");
  el.innerHTML = `<input class="jrename" type="text" value="${esc(actual)}" spellcheck="false"
      aria-label="${esc(L("Nombre del fichero final", "Final file name"))}"><span class="dim">${esc(ext)}</span>`;
  const inp = el.querySelector("input");
  inp.focus();
  inp.select();
  let hecho = false;
  const fin = async (guardar) => {
    if (hecho) return;
    hecho = true;
    const nombre = inp.value.trim();
    if (guardar && nombre && nombre !== actual) {
      const r = await fetch(`/api/jobs/${j.id}/rename`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: nombre }),
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        toast(d.detail || L("No se pudo renombrar", "Could not rename"), "bad");
      } else {
        const d = await r.json().catch(() => ({}));
        j.out_path = d.out_path;
        j.out_name = d.out_name;
        toast(j.status === "done"
          ? L("Renombrado: al sustituir, el fichero final se llamará así",
              "Renamed: on replace, the final file will be called this")
          : L("Apuntado: la conversión se llamará así al terminar",
              "Saved: the conversion will get this name when it finishes"), "ok");
      }
    }
    state.jobRename = null;
    renderJobs();
    if (guardar) pollJobs();
  };
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); fin(true); }
    else if (e.key === "Escape") { e.preventDefault(); fin(false); }
  });
  inp.addEventListener("blur", () => fin(true));
}

function renderJobs() {
  // mientras se escribe el nombre nuevo, el refresco de la cola no lo borra
  if (state.jobRename != null && document.querySelector(".jobname.renaming input")) return;
  state.jobRename = null;
  syncQueueSticky();
  const box = $("#jobs");
  const jobs = visibleJobs();
  renderJobChips();
  $("#jobsempty").hidden = jobs.length > 0;
  $("#jobsempty").textContent = jobCount("") && !jobs.length
    ? (state.jobQ ? L(`Ningún trabajo se llama «${state.jobQ}» con este filtro.`, `No jobs named “${state.jobQ}” with this filter.`)
                  : L("Ningún trabajo con este filtro.", "No jobs match this filter."))
    : t("queue.empty");
  $("#joball").hidden = jobs.length === 0;
  renderJobsMore(jobs.length);
  renderQueueBadge();

  // limpia selecciones de trabajos que ya no están en la lista (o que el
  // filtro ha dejado fuera de la vista)
  // los cargados refrescan su resumen; la selección pierde lo que el filtro
  // deja fuera (no lo que simplemente no está cargado)
  state.jobs.forEach((j) => state.jobInfo.set(j.id, jobBrief(j, state.system)));
  [...state.jobSel].forEach((id) => {
    const b = state.jobInfo.get(id);
    if (b && !jobMatches(b)) state.jobSel.delete(id);
  });

  const sys = state.system || {};
  renderQueueEta(state.queue, state.jobs, sys);
  const rep = sys.replace || null;
  renderReplaceBar(rep);
  renderJobSelBar(rep);
  syncJobSelectAll();

  const sessions = sys.sessions || [];
  let banner = "";
  renderHold(sys);
  const hold = sys.hold;
  if (hold) {
    const corriendo = jobCount("running");
    const resto = hold.mode === "freeze"
      ? L(`${(hold.frozen || []).length} congelado(s) donde iban: no reinicies el contenedor o se perderán.`,
          `${(hold.frozen || []).length} frozen where they were: don't restart the container or they'll be lost.`)
      : corriendo
        ? L(`Quedan ${corriendo} convirtiendo; cuando terminen podrás actualizar sin perder nada.`,
            `${corriendo} still converting; once they finish you can update without losing anything.`)
        : L("No queda nada convirtiendo: ya puedes actualizar.", "Nothing is converting: you can update now.");
    banner = `<div class="pausebar">⏸ ${L("Cola en pausa: no empieza nada nuevo en ninguna máquina hasta que la reanudes, tampoco las pruebas.", "Queue paused: nothing new starts on any machine until you resume it, tests included.")} ${resto}</div>`;
  } else if (sys.paused) banner = `<div class="pausebar">⏸ ${L("En pausa", "Paused")} — ${esc(tmsg(sys.paused))}${sys.paused_auto ? L(". Se reanuda sola.", ". It resumes by itself.") : ""}</div>`;
  else if (sys.jellyfin_transcoding) banner = `<div class="pausebar">⏸ ${esc(sys.media_names || "Jellyfin")} ${L("está transcodificando…", "is transcoding…")}</div>`;

  let watch = "";
  if (sessions.length) {
    const rowsHtml = sessions.map((s) => {
      const tag = s.video_transcode ? L("transcodifica vídeo", "video transcode")
        : (s.transcoding ? L("transcodifica audio", "audio transcode") : L("reproducción directa", "direct play"));
      const cls = s.video_transcode ? "hot" : (s.transcoding ? "mid" : "ok");
      const hw = s.hw ? ` · ${esc(s.hw)}` : "";
      return `<div class="watchrow">
        <span class="wdot ${cls}"></span>
        <span class="wname">${s.server === "Emby" || s.server === "Plex" ? `<small class="tag">${s.server}</small> ` : ""}<b>${esc(s.user || s.device)}</b> · ${esc(s.title)}${s.series && s.series !== s.title ? ` <small class="dim">(${esc(s.series)})</small>` : ""}</span>
        <span class="tag ${cls}">${tag}</span>
        <small class="dim">${esc(s.device)}${hw}</small>
      </div>`;
    }).join("");
    watch = `<div class="watchbox">
      <div class="watchead">${esc(sys.media_names || "Jellyfin")} ${L("ahora", "now")} <small class="dim">· ${L("vía", "via")} ${esc(sys.jellyfin_method || "api")}</small></div>
      ${rowsHtml}</div>`;
  }

  // conserva el scroll de los logs abiertos entre refrescos
  const scroll = {};
  box.querySelectorAll(".joblog").forEach((el) => {
    if (!el.hidden) scroll[el.id] = el.scrollTop;
  });

  box.innerHTML = banner + watch + jobs.map((j) => {
    const pct = j.status === "done" ? 100 : (j.progress || 0);
    const isReplacing = rep && String(rep.current) === String(j.id);
    const inBatch = rep && Array.isArray(rep.ids) && rep.ids.map(String).includes(String(j.id));
    const barPct = isReplacing ? (rep.pct || 0) : pct;
    const eta = j.status === "running" && j.eta ? `· ETA ${fmtDur(j.eta)}` : "";
    const fps = j.status === "running" && j.fps ? `· ${j.fps.toFixed(1)} fps` : "";
    // la línea de HandBrake trae además la media y la tarea, que solo dice algo
    // si hay varias (dos pasadas: 1/2, 2/2)
    const hbAvg = (() => {
      const m = /avg\s+([\d.]+)\s*fps/i.exec(j.message || "");
      return m ? Number(m[1]) : null;
    })();
    const hbTask = (() => {
      const m = /Encoding:\s*task\s*(\d+)\s*of\s*(\d+)/i.exec(j.message || "");
      return m && Number(m[2]) > 1 ? `${m[1]}/${m[2]}` : null;
    })();
    // la pausa de Jellyfin solo afecta al trabajo de ESTA máquina: el estado es
    // global, así que sin comparar el id cualquier trabajo remoto parecía pausado
    const isLocalJob = !j.worker || j.worker === "local";
  const offWorkers = new Set((state.workers || []).filter((w) => !w.online).map((w) => w.name));
    // local: el estado de pausa es del proceso; remoto: lo pide el servidor y
    // el agente congela su HandBrake
    const pausedNow = j.status === "running" && (
      isLocalJob
        ? (Array.isArray(sys.local_paused)
        ? sys.local_paused.map(String).includes(String(j.id))
        : !!(sys.suspended && String(sys.job_id) === String(j.id)))
        : !!j.pause_requested);
    const stLabel = pausedNow ? L("pausado", "paused") : statusLabel(j.status);
    const stClass = pausedNow ? "paused" : j.status;
    const out = j.out_path ? `<div class="dim small">${L("salida", "output")}: <code>${esc(j.out_path)}</code></div>` : "";
    const msg = j.message ? `<div class="dim small">${esc(tmsg(j.message))}</div>` : "";
    // tiempo de reloj y tiempo efectivo (descontando pausas)
    let tiempo = "";
    if (j.started && (j.status === "done" || j.status === "error" || j.status === "canceled")) {
      const seg = Math.max(0, (j.finished || Date.now() / 1000) - j.started);
      const pausa = j.paused_sec || 0;
      const efectivo = Math.max(0, seg - pausa);
      const veces = j.duration ? L(` · ${(efectivo / j.duration).toFixed(2)}× la duración`, ` · ${(efectivo / j.duration).toFixed(2)}× the duration`) : "";
      const pausaTxt = pausa >= 60 ? L(` · <b>${fmtDur(pausa)}</b> en pausa`, ` · <b>${fmtDur(pausa)}</b> paused`) : "";
      const luzTxt = j.cost != null ? ` · ≈<b>${fmtEur(j.cost)}</b>` : "";
      tiempo = `<div class="dim small">⏱ ${L("reloj", "wall")} <b>${fmtDur(seg)}</b> · ${L("efectivo", "effective")} <b>${fmtDur(efectivo)}</b>${veces}${pausaTxt}${luzTxt}</div>`;
    } else if (j.status === "running" && j.started) {
      const seg = Math.max(0, Date.now() / 1000 - j.started);
      const luzTxt = j.cost != null ? ` · ≈<b>${fmtEur(j.cost)}</b>` : "";
      tiempo = `<div class="dim small">⏱ ${L("lleva", "running")} <b>${fmtDur(seg)}</b>${pausedNow ? L(" (en pausa)", " (paused)") : ""}${luzTxt}</div>`;
    }
    const canCancel = j.status === "running" || j.status === "queued";
    // ---- primera línea: lo que importa de un vistazo ----
    // ahorro: para lo que existe la app, bien grande
    const ahorro = j.size && j.out_size ? Math.round((1 - j.out_size / j.size) * 100) : null;
    const ahorroHtml = ahorro == null || j.status === "queued" ? "" : `<span class="jsave ${ahorro >= 0 ? "ok" : "bad"}" title="${esc(`${fmtSize(j.size)} → ${fmtSize(j.out_size)}`)}">${ahorro >= 0 ? "−" : "+"}${Math.abs(ahorro)} %<small>${fmtSize(j.out_size)}</small></span>`;
    let checks = [];
    try { checks = j.status === "done" && j.verify ? JSON.parse(j.verify) : []; } catch (e) { checks = []; }
    const okAll = j.verify_ok === 1;
    const passed = checks.filter((c) => c.ok).length;
    const verifChip = j.status === "done"
      ? `<button class="vchip ${okAll ? "ok" : "warn"}" data-act="checks" data-id="${j.id}" title="${esc(okAll ? L("Verificado: pulsa para ver las comprobaciones", "Verified: click to see the checks") : L("Alguna comprobación no pasó: pulsa para verlas", "Some check failed: click to see them"))}">${okAll ? "✓" : "⚠"}${checks.length ? ` ${passed}/${checks.length}` : ""}</button>` : "";
    const calidad = j.status !== "done" ? "" : (j.ssim != null
      ? qualityBadge(j.ssim, L(
          "Calidad visual (SSIM): similitud entre el original y la conversión (100 % = idénticos). Media de cinco tramos repartidos por la película. Por encima del 98 % no se nota; entre el 95 y el 98 % la pérdida es fina; por debajo del 95 % conviene revisar el perfil.",
          "Visual quality (SSIM): similarity between the original and the conversion (100% = identical). Average of five windows spread across the film. Above 98% you won't notice a thing; 95–98% is fine loss; below 95% it is worth reviewing the profile.") + ssimFragsTip(j.ssim_frags, "queue"))
      : (j.ssim_requested
        ? `<span class="tag tipper tip-up" data-tip="${esc(L(
            "El análisis de calidad está pedido: lo hace la máquina que convirtió el fichero en cuanto puede.",
            "The quality check is requested: the machine that converted the file runs it as soon as it can."))}">${L("calidad visual: en cola", "visual quality: queued")}</span>` : ""));
    const checksHtml = j.status !== "done" ? "" : `<div class="checks" id="checks-${j.id}"${state.checksOpen.has(j.id) ? "" : " hidden"}>
        ${tracksCompareHtml(checks)}
        ${checks.map((c) => `<div class="chkrow ${c.ok ? "ok" : "bad"}">
            <span class="cico">${c.ok ? "✓" : "✗"}</span>
            <span class="clabel">${esc(c.key ? t("chk." + c.key) + (c.key === "codec" && c.detail ? ` (${c.detail})` : "") : c.label)}</span>
            <small>${esc(tdetail(c.detail || ""))}${chkTracksHtml(c)}</small></div>`).join("")}
      </div>`;
    // ---- acciones: a la vista solo las del estado; el resto en «⋯» ----
    const b = (act, txt, extra = "", cls = "btn tiny ghost") =>
      `<button class="${cls}" data-act="${act}" data-id="${j.id}"${extra}>${txt}</button>`;
    const vistos = [];
    const menu = [];
    if (j.status === "done" && j.verify_ok === 1 && !j.replaced)
      vistos.push(b("replace", L("Sustituir original", "Replace original"), rep ? " disabled" : "", "btn tiny"));
    if (j.status === "running") vistos.push(pausedNow ? b("resume", L("Reanudar", "Resume"), "", "btn tiny") : b("pause", L("Pausar", "Pause")));
    if (JOB_CAN.retry(j)) vistos.push(b("retry", L("Reintentar", "Retry"), "", j.status === "done" ? "btn tiny ghost" : "btn tiny"));
    if (j.status === "done" && j.out_path) vistos.push(b("video", `▶ ${L("Ver vídeo", "Play")}`, ` title="${esc(L("Abrir el vídeo convertido para ver el resultado", "Open the converted video to check the result"))}"`));
    if (j.status === "done" && j.verify_ok === 1 && j.replaced && j.has_backup !== false)
      vistos.push(b("undo", L("Deshacer sustitución", "Undo replace")));
    if (j.status === "queued" && !["bench", "test"].includes(j.kind || ""))
      vistos.push(b("tracks", `🎚 ${L("Pistas", "Tracks")}`, ` title="${esc(L("Elegir pistas de audio y subtítulos y cómo sale cada una", "Choose audio and subtitle tracks and how each comes out"))}"`));
    if (j.status === "running") vistos.push(b("cancel", L("Cancelar", "Cancel")));
    if (j.status === "queued") menu.push(b("cancel", L("Cancelar", "Cancel")));
    if (j.status === "done" && j.ssim == null && !j.ssim_requested && !j.replaced && j.out_path)
      menu.push(b("ssim", L("Analizar calidad visual", "Check visual quality")));
    if (j.log) menu.push(b("log", state.logOpen.has(j.id) ? L("Ocultar log", "Hide log") : L("Ver log", "Show log")));
    if (!canCancel) menu.push(b("dequeue", L("Quitar de la cola", "Remove from queue"), ` title="${esc(L("Saca el trabajo de la lista sin borrar ningún fichero", "Removes the job from the list without deleting any file"))}"`));
    if (!canCancel && hasOutput(j)) menu.push(b("del", L("Borrar convertido…", "Delete conversion…"), ` title="${esc(L("Borra el fichero convertido de la carpeta de salida y saca el trabajo de la lista", "Deletes the converted file from the output folder and removes the job from the list"))}"`, "btn tiny ghost danger"));
    const abiertos = state.jobDetails.has(j.id);
    const hayDetalles = !!(msg || tiempo || out);
    const buttons = vistos.join(" ")
      + `<span class="jspacer"></span>`
      + (hayDetalles ? `<button class="btn tiny ghost jdet${abiertos ? " on" : ""}" data-det="${j.id}">${L("Detalles", "Details")} ${abiertos ? "▴" : "▾"}</button>` : "")
      + (menu.length ? `<span class="jmore"><button class="btn tiny ghost jmorebtn${state.jobMenu === j.id ? " on" : ""}" data-more="${j.id}" title="${esc(L("Más acciones", "More actions"))}">⋯</button>
          <span class="jmenu"${state.jobMenu === j.id ? "" : " hidden"}>${menu.join("")}</span></span>` : "");
    // el motivo de un error o una cancelación no se esconde
    const msgFuera = (j.status === "error" || j.status === "canceled") ? msg : "";
    const enCurso = j.status === "running" || isReplacing;
    const nuevo = jobNewName(j);
    return `<div class="job ${j.status}${isReplacing ? " replacing" : ""}">
      <div class="jobtop">
        <label class="jpick" title="${L("Seleccionar para acciones en lote", "Select for bulk actions")}"><input type="checkbox" class="jpickbox" data-id="${j.id}"${state.jobSel.has(j.id) ? " checked" : ""}></label>
        <div class="jobname${canRenameJob(j) ? " renamable" : ""}${nuevo ? " renamed" : ""}"${canRenameJob(j) ? ` data-rename="${j.id}"` : ""} title="${esc((nuevo ? `${nuevo}\n${L("antes", "was")}: ${j.name}` : j.name) + (canRenameJob(j) ? "\n" + L("Doble toque para cambiar el nombre del fichero final", "Double-tap to change the final file name") : ""))}">${nuevo
          ? `<span class="jnew">${esc(nuevo)}</span><s class="jold">${esc(j.name)}</s>`
          : esc(j.name)}</div>
        ${canRenameJob(j) ? `<button class="btn tiny ghost jrenamebtn" type="button" data-renamebtn="${j.id}" aria-label="${esc(L("Renombrar", "Rename"))}" title="${esc(L("Cambiar el nombre del fichero final", "Change the final file name"))}"><span class="ico-edit" aria-hidden="true"></span>${L("Renombrar", "Rename")}</button>` : ""}
        <span class="jbadges">${ahorroHtml}${calidad}${verifChip}</span>
        <span class="st ${stClass}">${isReplacing ? L("sustituyendo", "replacing") : stLabel}</span>
      </div>
      <div class="jobmeta dim small">${esc(j.preset_full || j.preset || "")}${j.track_sel ? ` <span class="tagsel" title="${esc(L("Pistas elegidas a mano al encolar: mandan sobre el perfil", "Tracks picked by hand when queuing: they override the profile"))}">🎚 ${L("pistas a mano", "custom tracks")}</span>` : ""} · 🖥 ${j.worker && j.worker !== "local" ? esc(j.worker) : esc(localName("este servidor", "this server"))}${offWorkers.has(j.worker || "local") && (j.status === "running" || j.status === "queued") ? ` <b class="jfoff">${j.status === "queued" ? L("· sin conexión: no empezará hasta que vuelva", "· offline: won't start until it is back") : L("· sin conexión", "· offline")}</b>` : ""}${j.out_h && j.src_h && j.out_h < j.src_h ? ` <b class="jdown" data-tip="${esc(L(`El perfil reduce la resolución: ${j.src_w}x${j.src_h} → ${j.out_w}x${j.out_h}`, `The profile downscales: ${j.src_w}x${j.src_h} → ${j.out_w}x${j.out_h}`))}">↓ ${j.out_w}x${j.out_h}</b>` : ""} · ${fmtSize(j.size)} ${j.out_size ? "→ " + fmtSize(j.out_size) : ""}</div>
      ${enCurso ? `<div class="bar"><div class="bar-fill" style="width:${barPct}%"></div></div>` : ""}
      ${j.status === "queued" ? `<div class="qmove">
        <button class="btn tiny ghost" data-act="jup" data-id="${j.id}" title="${L("Subir en la cola", "Move up")}">↑</button>
        <button class="btn tiny ghost" data-act="jdown" data-id="${j.id}" title="${L("Bajar en la cola", "Move down")}">↓</button>
        <span class="dim small">${L("máquina:", "machine:")}</span>
        <select data-act="jworker" data-id="${j.id}">${(state.workers.length ? state.workers : [{ name: "local" }]).map((w) =>
          `<option value="${esc(w.name)}" ${w.name === (j.worker || "local") ? "selected" : ""}>${esc(w.name === "local" ? localName("este servidor", "this server") : w.name)}</option>`).join("")}</select>
        <span class="dim small"${` title="${esc(queuedEstimateTip(j))}" data-tip="${esc(queuedEstimateTip(j))}"`}>${queuedEstimate(j)}</span>
      </div>` : ""}
      ${(j.status === "running" && !isReplacing) || isReplacing || inBatch ? `<div class="jobmeta dim small">${j.status === "running" && !isReplacing
          ? `${pausedNow ? L("En pausa", "Paused") : L("Progreso", "Progress")}: <b>${pct.toFixed(1)} %</b>${(!pausedNow && hbTask) ? ` · ${L("tarea", "task")} ${hbTask}` : ""}${pausedNow || !fps ? "" : ` ${fps}`}${hbAvg && !pausedNow ? L(` (media ${hbAvg.toFixed(1)})`, ` (avg ${hbAvg.toFixed(1)})`) : ""}${pausedNow ? "" : " " + eta}`
            + (j.duration ? L(` · ${fmtDur((j.duration * pct) / 100)} de ${fmtDur(j.duration)}`, ` · ${fmtDur((j.duration * pct) / 100)} of ${fmtDur(j.duration)}`) : "")
          : ""}${isReplacing
        ? L("sustituyendo", "replacing") + ` ${fmtNum((rep.pct || 0).toFixed(1))} %` +
          (rep.speed ? ` · ${fmtSize(rep.speed)}/s` : "") +
          (rep.eta ? L(` · quedan ${fmtDur(rep.eta)}`, ` · ${fmtDur(rep.eta)} left`) : "")
        : (inBatch ? L("sustitución en espera…", "replacement waiting…") : "")}</div>` : ""}
      ${msgFuera}
      <div class="jdetails"${abiertos ? "" : " hidden"}>${msgFuera ? "" : msg}${tiempo}${out}</div>
      ${checksHtml}
      <div class="jobactions">${buttons}</div>
      <pre class="joblog" id="log-${j.id}"${state.logOpen.has(j.id) ? "" : " hidden"}>${esc(j.log === "…" ? L("cargando…", "loading…") : (j.log || ""))}</pre>
    </div>`;
  }).join("");

  Object.entries(scroll).forEach(([id, top]) => {
    const el = document.getElementById(id);
    if (el) el.scrollTop = top;
  });

  box.querySelectorAll("[data-renamebtn]").forEach((el) =>
    el.addEventListener("click", () => startJobRename(el.dataset.renamebtn)));
  // doble toque propio: en el móvil el dblclick no siempre llega
  box.querySelectorAll(".jobname[data-rename]").forEach((el) => {
    let ultimo = 0;
    el.addEventListener("click", (e) => {
      if (el.classList.contains("renaming")) return;
      const ahora = Date.now();
      if (ahora - ultimo < 400) {
        e.preventDefault();
        ultimo = 0;
        startJobRename(el.dataset.rename);
      } else ultimo = ahora;
    });
  });

  box.querySelectorAll("button[data-det]").forEach((b) => b.addEventListener("click", () => {
    const id = Number(b.dataset.det);
    if (state.jobDetails.has(id)) state.jobDetails.delete(id); else state.jobDetails.add(id);
    renderJobs();
  }));
  box.querySelectorAll("button[data-more]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    const id = Number(b.dataset.more);
    state.jobMenu = state.jobMenu === id ? null : id;
    renderJobs();
  }));

  box.querySelectorAll("button[data-act]").forEach((b) => {
    b.addEventListener("click", async () => {
      if (b.closest(".jmenu")) { state.jobMenu = null; b.closest(".jmenu").hidden = true; }
      const id = b.dataset.id;
      const act = b.dataset.act;
      if (act === "video") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        if (job) openVideo(job);
        return;
      }
      if (act === "tracks") {
        await openJobTracks(id);
        return;
      }
      if (act === "log") {
        const el = document.getElementById("log-" + id);
        const key = Number(id);
        const open = !state.logOpen.has(key);
        if (open) state.logOpen.add(key); else state.logOpen.delete(key);
        if (el) {
          el.hidden = !open;
          if (open) el.scrollTop = el.scrollHeight;
        }
        if (open) pollJobs();             // el texto llega ahora, no viaja con la lista
        return;
      }
      if (act === "checks") {
        const el = document.getElementById("checks-" + id);
        const key = Number(id);
        const open = !state.checksOpen.has(key);
        if (open) state.checksOpen.add(key); else state.checksOpen.delete(key);
        if (el) el.hidden = !open;
        return;
      }
      if (act === "jup" || act === "jdown") {
        const r = await fetch(`/api/jobs/${id}/move`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ dir: act === "jup" ? "up" : "down" }),
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || L("No se pudo mover", "Could not move"), "bad");
          return;
        }
        await pollJobs();
        return;
      }
      if (act === "ssim") {
        b.disabled = true;
        b.textContent = L("Analizando…", "Analysing…");
        const r = await fetch(`/api/jobs/${id}/ssim`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || L("No se pudo analizar", "Could not analyse"), "bad");
          b.disabled = false;
          b.textContent = L("Analizar calidad visual", "Check visual quality");
          return;
        }
        const info = await r.json().catch(() => ({}));
        const quien = info.worker && info.worker !== "local" ? info.worker : null;
        if (info.queued && quien) {
          toast(L(`Análisis en cola en ${quien}: lo hará en cuanto esté libre…`,
                  `Quality check queued on ${quien}: it will run when free…`));
        } else if (info.queued) {
          toast(L("Análisis en cola: se hará en cuanto termine la conversión en curso…",
                  "Quality check queued: it will run when the current job finishes…"));
        } else {
          toast(L("Analizando calidad (1-3 min)…", "Checking quality (1-3 min)…"));
        }
        watchSsim(id);
        return;
      }
      if (act === "replace") {
        if (await replaceBlocked()) return;
        const job = state.jobs.find((x) => String(x.id) === String(id));
        const keep = !!(state.system && state.system.keep_originals);
        const aviso = keep
          ? L("Se moverá el original a _Originales y la conversión ocupará su lugar:", "The original will be moved to _Originales and the conversion will take its place:")
          : L("Se BORRARÁ el original definitivamente (no se puede deshacer) y la conversión ocupará su lugar:", "The original will be PERMANENTLY DELETED (cannot be undone) and the conversion will take its place:");
        if (!job) return;
        void aviso;
        const swarn = await seedCheck([job.path]);
        if (!(await askConfirm({
          title: L("Sustituir original", "Replace original"),
          html: (swarn ? seedWarnHtml(swarn) : "") + replaceConfirmHtml(job, keep), danger: !keep,
          ok: keep ? L("Sustituir", "Replace") : L("Borrar original y sustituir", "Delete original and replace"),
        }))) return;
        toast(L("Sustituyendo el original…", "Replacing the original…"));
        const r = await fetch(`/api/jobs/${id}/replace`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: true }),
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || L("No se pudo sustituir", "Could not replace"), "bad");
          return;
        }
        await pollJobs();
        return;
      }
      if (act === "undo") {
        if (!await askConfirm(L("¿Deshacer la sustitución y recuperar el original?", "Undo the replacement and restore the original?"))) return;
        const r = await fetch(`/api/jobs/${id}/undo-replace`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || L("No se pudo deshacer", "Could not undo"), "bad");
          return;
        }
        toast(L("Sustitución deshecha", "Replacement undone"), "ok");
        await pollJobs();
        await load(false, true);
        return;
      }
      if (act === "pause" || act === "resume") {
        const r = await fetch(`/api/jobs/${id}/${act}`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || (act === "pause" ? L("No se pudo pausar", "Could not pause") : L("No se pudo reanudar", "Could not resume")), "bad");
          await pollJobs();
          return;
        }
        toast(act === "pause" ? L("Conversión pausada", "Job paused") : L("Conversión reanudada", "Job resumed"), "ok");
        await pollJobs();
        return;
      }
      if (act === "dequeue") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        if (!await askConfirm(dequeueConfirmText([job || { name: "" }]))) return;
        const r = await fetch(`/api/jobs/${id}?keep_output=true`, { method: "DELETE" });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
          toast(d.detail || L("No se pudo quitar", "Could not remove"), "bad");
          await pollJobs();
          return;
        }
        toast(L("Quitado de la cola", "Removed from queue"), "ok");
        await pollJobs();
        return;
      }
      if (act === "del") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        const pv = await removePreview([id]);
        if (!await askConfirm(removeConfirmText(job ? [job] : [{ name: "" }], pv))) return;
        const r = await fetch(`/api/jobs/${id}`, { method: "DELETE" });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) {
          toast(d.detail || L("No se pudo borrar", "Could not delete"), "bad");
          await pollJobs();
          return;
        }
        toast((d.removed || []).length
          ? L("Conversión borrada y trabajo quitado de la cola", "Conversion deleted and job removed from queue")
          : L("Quitado de la cola", "Removed from queue"), "ok");
        await pollJobs();
        return;
      }
      if (act === "cancel") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        if (job && job.status === "running" && !await askConfirm(L(
          `¿Cancelar «${job.name}»? Se corta la conversión y se pierde lo que llevaba (${Math.round(job.progress || 0)} %).`,
          `Cancel “${job.name}”? The conversion stops and its progress (${Math.round(job.progress || 0)} %) is lost.`))) return;
        const r = await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) toast(L("No se pudo cancelar: ya no está en cola ni convirtiendo", "Could not cancel: it is no longer queued or converting"), "bad");
      }
      if (act === "retry") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        if (job && job.status === "done" && !await askConfirm(L(
          "¿Reintentar? Se borra la conversión que salió mal y se vuelve a convertir.",
          "Retry? The bad conversion is deleted and converted again."))) return;
        const r = await fetch(`/api/jobs/${id}/retry`, { method: "POST" });
        const d = await r.json().catch(() => ({}));
        if (!r.ok || d.ok === false) toast(L("No se puede reintentar", "Cannot retry"), "bad");
      }
      await pollJobs();
    });
  });
  box.querySelectorAll("input.jpickbox").forEach((cb) => {
    cb.addEventListener("change", () => {
      const id = Number(cb.dataset.id);
      if (cb.checked) state.jobSel.add(id); else state.jobSel.delete(id);
      renderJobSelBar(rep);
      syncJobSelectAll();
    });
  });
}

function updateQueueBars() {
  const bars = $("#queuebars");
  if (!bars) return;
  bars.hidden = $("#jobselbar").hidden && $("#replacebar").hidden;
}

function renderReplaceBar(rep) {
  const bar = $("#replacebar");
  if (!rep) { bar.hidden = true; updateQueueBars(); return; }
  bar.hidden = false;
  const pct = rep.pct || 0;
  $("#replacebar-fill").style.width = `${pct}%`;
  const idx = rep.index || 1, total = rep.total || 1;
  const name = rep.current_name ? ` · ${rep.current_name}` : "";
  const bytes = rep.bytes ? L(` · ${fmtSize(rep.copied || 0)} de ${fmtSize(rep.bytes)}`, ` · ${fmtSize(rep.copied || 0)} of ${fmtSize(rep.bytes)}`) : "";
  const speed = rep.speed ? ` · ${fmtSize(rep.speed)}/s` : "";
  const eta = rep.eta ? L(` · quedan ${fmtDur(rep.eta)}`, ` · ${fmtDur(rep.eta)} left`) : "";
  const pctTxt = pct.toFixed(1).replace(".", ",");
  const deshacer = rep.mode === "undo";
  const que = deshacer
    ? L(`Deshaciendo sustitucion${total > 1 ? `es (${idx} de ${total})` : ""}${name}`, `Undoing replacement${total > 1 ? `s (${idx} of ${total})` : ""}${name}`)
    : L(`Sustituyendo original${total > 1 ? `es (${idx} de ${total})` : ""}${name}`, `Replacing original${total > 1 ? `s (${idx} of ${total})` : ""}${name}`);
  $("#replacebar-text").textContent = rep.stop
    ? que + L(" · parando al acabar este fichero…", " · stopping after this file…")
    : que + ` · ${pctTxt} %${bytes}${speed}${eta}`;
  // parar solo tiene sentido si queda algo detrás del fichero en curso
  const stop = $("#replacestop");
  stop.hidden = total <= 1 || idx >= total || !!rep.stop;
  stop.textContent = L("Parar", "Stop");
  updateQueueBars();
}

$("#replacestop").addEventListener("click", async () => {
  if (!await askConfirm(L("¿Parar? El fichero que está a medias se termina; los que faltan se quedan como están.",
                 "Stop? The file in progress is finished; the remaining ones are left as they are."))) return;
  await fetch("/api/jobs/replace/stop", { method: "POST" });
  await pollJobs();
});

function renderJobSelBar(rep) {
  const bar = $("#jobselbar");
  const jobs = selectedBriefs();
  if (!jobs.length) {
    bar.hidden = true;
    $("#jobselcount").textContent = L("0 seleccionados", "0 selected");
    updateQueueBars();
    return;
  }
  bar.hidden = false;
  $("#jobselcount").textContent = L(`${jobs.length} seleccionado${jobs.length === 1 ? "" : "s"}`,
                                    `${jobs.length} selected`);
  $("#bulkclear").textContent = L("Limpiar selección", "Clear selection");
  const n = {};
  Object.keys(JOB_CAN).forEach((k) => { n[k] = jobs.filter(JOB_CAN[k]).length; });
  // cada botón dice a cuántos afecta; los que no admite ninguno no se ven
  const boton = (id, k, una, varias, bloquea) => {
    const b = $(id);
    b.hidden = !n[k];
    b.disabled = !n[k] || !!bloquea;
    b.textContent = n[k] > 1 ? varias(n[k]) : una;
  };
  boton("#bulkreplace", "replace", L("Sustituir original", "Replace original"),
        (c) => L(`Sustituir ${c} originales`, `Replace ${c} originals`), rep);
  boton("#bulkresume", "resume", L("Reanudar", "Resume"), (c) => L(`Reanudar ${c}`, `Resume ${c}`));
  boton("#bulkpause", "pause", L("Pausar", "Pause"), (c) => L(`Pausar ${c}`, `Pause ${c}`));
  boton("#bulkretry", "retry", L("Reintentar", "Retry"), (c) => L(`Reintentar ${c}`, `Retry ${c}`));
  boton("#bulkssim", "ssim", L("Analizar calidad", "Check quality"),
        (c) => L(`Analizar calidad de ${c}`, `Check quality of ${c}`));
  boton("#bulkundo", "undo", L("Deshacer sustitución", "Undo replace"),
        (c) => L(`Deshacer ${c} sustituciones`, `Undo ${c} replacements`), rep);
  boton("#bulktop", "top", L("Al principio de la cola", "To the front"),
        (c) => L(`${c} al principio de la cola`, `${c} to the front`));
  boton("#bulkbottom", "bottom", L("Al final de la cola", "To the back"),
        (c) => L(`${c} al final de la cola`, `${c} to the back`));
  boton("#bulkcancel", "cancel", L("Cancelar", "Cancel"), (c) => L(`Cancelar ${c}`, `Cancel ${c}`));
  boton("#bulkdel", "dequeue", L("Quitar de la cola", "Remove from queue"),
        (c) => L(`Quitar ${c} de la cola`, `Remove ${c} from queue`), rep);
  boton("#bulkdelout", "delout", L("Borrar convertido", "Delete conversion"),
        (c) => L(`Borrar ${c} convertidos`, `Delete ${c} conversions`), rep);
  // cambiar de máquina, para lo que aún está en cola
  $("#bulkmove").hidden = !n.worker;
  const sel = $("#bulkworker");
  if (n.worker && !sel.matches(":focus")) {
    const prev = sel.value;
    sel.innerHTML = (state.workers.length ? state.workers : [{ name: "local" }]).map((w) =>
      `<option value="${esc(w.name)}">${esc(w.name === "local" ? localName("este servidor", "this server") : w.name)}</option>`).join("");
    if (prev) sel.value = prev;
    $("#bulkworkergo").textContent = n.worker > 1
      ? L(`Mover ${n.worker} a esa máquina`, `Move ${n.worker} to that machine`)
      : L("Mover a esa máquina", "Move to that machine");
  }
  updateQueueBars();
}

$("#jobselectall").addEventListener("change", async (e) => {
  const all = e.target;
  if (!all.checked) { state.jobSel.clear(); renderJobs(); return; }
  visibleJobs().forEach((j) => state.jobSel.add(j.id));
  // la lista va por páginas: si hay más de los cargados, se piden todos los
  // del filtro (resumidos) para que las acciones lleguen a todos
  if (state.jobTotal > state.jobs.length) {
    all.disabled = true;
    try {
      const briefs = await fetchBriefs({ filter: state.jobFilter, q: state.jobQ });
      briefs.forEach((b) => { state.jobInfo.set(b.id, b); state.jobSel.add(b.id); });
    } catch (err) {
      toast(L("No se pudo obtener la lista completa", "Could not get the full list"), "bad");
    } finally {
      all.disabled = false;
    }
  }
  renderJobs();
});

// acción en bloque: se refresca lo seleccionado, se filtra lo que la admite,
// se confirma si hace falta y la hace el servidor uno a uno
// mientras una acción en bloque está en marcha (con 1500 trabajos son
// segundos) la barra se apaga: un segundo toque no lanza otra pasada
async function bulkBusy(fn) {
  if (state.bulkBusy) return;
  state.bulkBusy = true;
  const bar = $("#jobselbar");
  bar.classList.add("busy");
  const antes = $("#jobselcount").textContent;
  $("#jobselcount").textContent = L("Trabajando…", "Working…");
  try {
    await fn();
  } catch (e) {
    console.error(e);
    toast(L("No se pudo hablar con el servidor: no se sabe si se hizo. Mira la lista antes de repetirlo.",
            "Could not reach the server: it is unknown whether it was done. Check the list before retrying."), "bad", 9000);
    $("#jobselcount").textContent = antes;
  } finally {
    state.bulkBusy = false;
    bar.classList.remove("busy");
    renderJobSelBar(state.system && state.system.replace);
  }
}

async function runBulk(action, can, confirmText, extra) {
  return bulkBusy(async () => {
    try {
      await refreshSelection();
    } catch (e) { /* se actúa con lo que se sabe; el servidor comprueba cada uno */ }
    const jobs = selectedBriefs().filter(can);
    if (!jobs.length) { renderJobs(); return; }
    const aviso = confirmText ? confirmText(jobs) : null;   // null = no hace falta preguntar
    if (aviso && !await askConfirm(aviso)) return;
    const r = await fetch("/api/jobs/bulk", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, ids: jobs.map((j) => j.id), ...(extra || {}) }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo", "Could not"), "bad", 8000); return; }
    const hechos = (d.done || []).length, errs = d.errors || [];
    let msg = L(`${hechos} hecho(s)`, `${hechos} done`);
    if (errs.length) msg += L(` · ${errs.length} no se pudieron (siguen marcados) — `, ` · ${errs.length} could not (still selected) — `) + reasonsText(errs);
    toast(msg, errs.length ? "bad" : "ok", errs.length ? 10000 : 4000);
    // lo que no se pudo se queda seleccionado, para verlo y decidir
    state.jobSel = new Set(errs.map((e) => e.id).filter((id) => state.jobInfo.has(id)));
    await pollJobs();
  });
}

$("#bulkcancel").addEventListener("click", () => runBulk("cancel", JOB_CAN.cancel, (jobs) => {
  const corriendo = jobs.filter((j) => j.status === "running").length;
  return L(`¿Cancelar ${jobs.length} trabajo(s)?`, `Cancel ${jobs.length} job(s)?`)
    + (corriendo ? "\n\n" + L(`${corriendo} se están convirtiendo: se cortan y se pierde lo que llevaban.`,
                                `${corriendo} are converting: they stop and lose their progress.`) : "");
}));
$("#bulkpause").addEventListener("click", () => runBulk("pause", JOB_CAN.pause));
$("#bulkresume").addEventListener("click", () => runBulk("resume", JOB_CAN.resume));
$("#bulkretry").addEventListener("click", () => runBulk("retry", JOB_CAN.retry, (jobs) => {
  const malos = jobs.filter((j) => j.status === "done").length;
  return malos
    ? L(`¿Reintentar ${jobs.length}? De ${malos} que salieron «a revisar» se borra la conversión que salió mal y se vuelve a convertir.`,
        `Retry ${jobs.length}? For ${malos} marked “to check”, the bad conversion is deleted and converted again.`)
    : null;
}));
$("#bulkssim").addEventListener("click", () => runBulk("ssim", JOB_CAN.ssim));
$("#bulkundo").addEventListener("click", () => runBulk("undo", JOB_CAN.undo, (jobs) =>
  L(`¿Deshacer ${jobs.length} sustitución(es)? Vuelve el original a su sitio y la conversión a la carpeta de salida.`,
    `Undo ${jobs.length} replacement(s)? The original goes back in place and the conversion back to the output folder.`)));
$("#bulktop").addEventListener("click", () => runBulk("top", JOB_CAN.top));
$("#bulkbottom").addEventListener("click", () => runBulk("bottom", JOB_CAN.bottom));
$("#bulkworkergo").addEventListener("click", () => {
  const sel = $("#bulkworker");
  const destino = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].textContent : sel.value;
  runBulk("worker", JOB_CAN.worker, (jobs) => {
    const otros = jobs.filter((j) => j.worker !== sel.value).length;
    if (!otros) return null;
    return L(`¿Mover ${otros} trabajo(s) en cola a «${destino}»? Dejarán la máquina en la que estaban.`,
             `Move ${otros} queued job(s) to “${destino}”? They will leave the machine they were on.`);
  }, { worker: sel.value });
});

$("#bulkclear").addEventListener("click", () => {
  state.jobSel.clear();
  renderJobs();
});

$("#bulkreplace").addEventListener("click", async () => {
  if (await replaceBlocked()) return;
  try { await refreshSelection(); } catch (e) { /* lo comprueba el servidor */ }
  const ids = selectedBriefs().filter(JOB_CAN.replace).map((j) => j.id);
  if (!ids.length) return;
  const b = $("#bulkreplace");
  b.disabled = true;
  try {
    // 1) comprobación no destructiva: la lista exacta de lo que se sustituiría
    const pre = await fetch("/api/jobs/bulk-replace", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids, confirm: false }),
    });
    const p = await pre.json().catch(() => ({}));
    if (!pre.ok) { toast(p.detail || L("No se pudo comprobar", "Could not check"), "bad"); return; }
    const okList = p.ok || [];
    const errs = p.errors || [];
    if (!okList.length) {
      toast(errs.length ? errs[0].error : L("No hay nada que sustituir", "Nothing to replace"), "bad");
      return;
    }
    const aviso = p.keep_originals
      ? L(`Se moverán los originales a _Originales (${undoLimitTxt()}).`, `Originals will be moved to _Originales (${undoLimitTxt()}).`)
      : L("Se BORRARÁN estos originales definitivamente (no se puede deshacer):", "These originals will be PERMANENTLY DELETED (cannot be undone):");
    // con cientos, 100 nombres dejaban la pregunta fuera de la pantalla
    const lineas = okList.slice(0, 12).map((o) => "· " + o.name);
    if (okList.length > 12) lineas.push(L(`… y ${okList.length - 12} más`, `… and ${okList.length - 12} more`));
    const omit = errs.length
      ? L(`\n\nNo se tocarán ${errs.length}: `, `\n\n${errs.length} will be skipped: `) + reasonsText(errs)
      : "";
    const pregunta = L(`¿Sustituir ${okList.length} original${okList.length === 1 ? "" : "es"}?`, `Replace ${okList.length} original${okList.length === 1 ? "" : "s"}?`);
    const info = okList.map((o) => state.jobs.find((x) => x.id === o.id) || {});
    const antes = info.reduce((n, j) => n + (j.size || 0), 0);
    const despues = info.reduce((n, j) => n + (j.out_size || 0), 0);
    const total = antes && despues && info.every((j) => j.size && j.out_size)
      ? `<div class="cnote">${L("En total", "In total")}: ${fmtSize(antes)} → <b>${fmtSize(despues)}</b> · <b class="cgood">${L("liberas", "you free")} ${fmtSize(antes - despues)}</b></div>` : "";
    const swarn = await seedCheck(okList.map((o) => o.path));
    if (!(await askConfirm({
      title: pregunta,
      html: `${swarn ? seedWarnHtml(swarn) : ""}<ul class="clist">${okList.slice(0, 200).map((o) => {
          const j = state.jobs.find((x) => x.id === o.id);
          const fin = j ? finalLibraryName(j) : o.name;
          return `<li>${esc(o.name)}${fin !== o.name ? ` <span class="dim">→ ${esc(fin)}</span>` : ""}</li>`;
        }).join("")}${okList.length > 200 ? `<li class="dim">${L(`… y ${okList.length - 200} más`, `… and ${okList.length - 200} more`)}</li>` : ""}</ul>
        ${total}
        ${errs.length ? `<div class="cnote">${esc(omit.trim())}</div>` : ""}
        ${p.keep_originals
          ? `<div class="cnote">${esc(aviso)}</div>`
          : `<div class="cwarn">⚠ ${L("Los originales se <b>borran para siempre</b>. No se puede deshacer.", "The originals are <b>deleted forever</b>. It cannot be undone.")}</div>`}`,
      danger: !p.keep_originals,
      ok: p.keep_originals ? L(`Sustituir ${okList.length}`, `Replace ${okList.length}`)
                           : L(`Borrar ${okList.length} y sustituir`, `Delete ${okList.length} and replace`),
    }))) return;
    void lineas;
    // 2) ejecutar
    const r = await fetch("/api/jobs/bulk-replace", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: okList.map((o) => o.id), confirm: true }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo sustituir", "Could not replace"), "bad"); return; }
    state.jobSel.clear();
    if (d.errors && d.errors.length) {
      toast(L(`${d.errors.length} no se pueden sustituir: ${d.errors[0].error}`, `${d.errors.length} cannot be replaced: ${d.errors[0].error}`), "bad");
    }
    await pollJobs();
  } finally {
    b.disabled = false;
    renderJobSelBar(state.system && state.system.replace);
  }
});

$("#bulkdel").addEventListener("click", async () => {
  try { await refreshSelection(); } catch (e) { /* lo comprueba el servidor */ }
  const jobs = selectedBriefs().filter(JOB_CAN.dequeue);
  if (!jobs.length) return;
  if (!await askConfirm(dequeueConfirmText(jobs))) return;
  await bulkBusy(async () => {
    const r = await fetch("/api/jobs/bulk-delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: jobs.map((j) => j.id), keep_output: true }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo quitar", "Could not remove"), "bad", 8000); return; }
    const sk = d.skipped || [];
    state.jobSel = new Set(sk.map((s) => s.id).filter((id) => state.jobInfo.has(id)));
    toast(L(`${(d.deleted || []).length} quitado(s) de la cola`, `${(d.deleted || []).length} removed from queue`)
          + (sk.length ? L(` · ${sk.length} no (siguen marcados) — `, ` · ${sk.length} not (still selected) — `) + reasonsText(sk) : ""),
          sk.length ? "bad" : "ok", sk.length ? 10000 : 4000);
    await pollJobs();
  });
});

$("#bulkdelout").addEventListener("click", async () => {
  try { await refreshSelection(); } catch (e) { /* lo comprueba el servidor */ }
  const jobs = selectedBriefs().filter(JOB_CAN.delout);
  if (!jobs.length) return;
  const pv = await removePreview(jobs.map((j) => j.id));
  if (!await askConfirm(removeConfirmText(jobs, pv))) return;
  await bulkBusy(async () => {
    const r = await fetch("/api/jobs/bulk-delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: jobs.map((j) => j.id) }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo borrar", "Could not delete"), "bad", 8000); return; }
    const sk = d.skipped || [];
    state.jobSel = new Set(sk.map((s) => s.id).filter((id) => state.jobInfo.has(id)));
    const nfiles = (d.files || []).length;
    toast(L(`${(d.deleted || []).length} quitado(s)` + (nfiles ? ` · ${nfiles} conversión(es) borrada(s)` : ""),
            `${(d.deleted || []).length} removed` + (nfiles ? ` · ${nfiles} conversion(s) deleted` : ""))
          + (sk.length ? L(` · ${sk.length} no (siguen marcados) — `, ` · ${sk.length} not (still selected) — `) + reasonsText(sk) : ""),
          sk.length ? "bad" : "ok", sk.length ? 10000 : 4000);
    await pollJobs();
  });
});

function netState(ok) {
  pollJobs._fail = ok ? 0 : (pollJobs._fail || 0) + 1;
  const bar = $("#netbar");
  // un fallo suelto no se anuncia; dos seguidos, sí, hasta que vuelva
  bar.hidden = pollJobs._fail < 2;
  if (!bar.hidden) {
    bar.textContent = L("Sin conexión con el servidor: lo que ves puede estar desfasado. Reintentando…",
                        "No connection to the server: what you see may be stale. Retrying…");
  }
}

function renderQueueBadge() {
  const act = jobCount("running") + jobCount("queued");
  $("#queuecount").textContent = act;
  $("#queuecount").classList.toggle("hot", act > 0);
}

async function pollJobs() {
  // si llega una respuesta vieja (otro filtro, otra página) se descarta
  const seq = (pollJobs._seq = (pollJobs._seq || 0) + 1);
  let rep = null, running = false;
  try {
    // el estado de las máquinas cambia aunque no haya trabajos
    if (!pollJobs._w || Date.now() - pollJobs._w > 20000) {
      pollJobs._w = Date.now();
      loadWorkers();
      loadMissing();
    }
    const r = await fetch(jobsUrl());
    if (r.status === 401) { location.href = "/login"; return; }   // la sesión caducó
    if (!r.ok) throw new Error(r.status);
    const d = await r.json();
    if (seq !== pollJobs._seq) return;
    netState(true);
    const prevRunning = jobCount("running") > 0;
    const hadRep = !!(state.system && state.system.replace);
    state.jobs = d.jobs || [];
    state.system = d.system || {};
    state.queue = d.queue || null;
    renderTestHold();
    state.jobCounts = d.counts || null;
    state.jobFound = d.found || null;
    state.jobTotal = d.total ?? state.jobs.length;
    // lo seleccionado que no está cargado también cambia (termina, empieza…)
    const cargados = new Set(state.jobs.map((j) => j.id));
    if ([...state.jobSel].some((id) => !cargados.has(id))
        && (!pollJobs._sel || Date.now() - pollJobs._sel > 5000)) {
      pollJobs._sel = Date.now();
      try { await refreshSelection(); } catch (e) { /* en la siguiente vuelta */ }
    }
    // no se repinta mientras hay un desplegable (máquina, perfil) o un campo
    // en uso: el repintado cada 2 s se llevaba por delante la selección a
    // medio hacer y el cambio se perdía
    // (una casilla marcada no cuenta: en Chrome se queda con el foco y la
    // cola dejaba de repintarse hasta hacer clic en otro sitio)
    const ae = document.activeElement;
    const usando = ae && ae.closest && ae.closest("#jobs, #jobselbar")
      && (ae.tagName === "SELECT" || (ae.tagName === "INPUT" && ae.type !== "checkbox"));
    // con la Cola oculta no se repintan cientos de tarjetas cada 2 s: basta
    // con el contador de la pestaña
    if (state.view !== "queue") renderQueueBadge();
    else if (!usando) renderJobs();
    rep = state.system.replace || null;
    if (rep) pollJobs._repMode = rep.mode || "replace";
    running = jobCount("running") > 0;
    if (prevRunning && !running) load(false, true);  // refresca la biblioteca al terminar
    if (hadRep && !rep) {
      toast(pollJobs._repMode === "undo" ? L("Sustituciones deshechas", "Replacements undone")
                                         : L("Sustitución terminada", "Replacement finished"), "ok");
      load(false, true);
    }
  } catch (e) {
    // red caída o servidor reiniciándose: antes el sondeo moría aquí y la cola
    // se quedaba congelada hasta cambiar de pestaña
    if (seq !== pollJobs._seq) return;
    netState(false);
  }
  if (seq !== pollJobs._seq) return;
  clearTimeout(pollJobs._t);
  let espera;
  if (pollJobs._fail) espera = Math.min(30000, 2000 * 2 ** (pollJobs._fail - 1));
  else if (running || jobCount("queued") > 0 || rep) espera = rep ? 800 : 2000;
  // en reposo también: lo encolado desde otro dispositivo (o el bot) tiene
  // que aparecer sin recargar
  else espera = state.view === "queue" ? 15000 : 60000;
  pollJobs._t = setTimeout(pollJobs, espera);
}

// al volver a la pestaña (el iPad la duerme en segundo plano), ponerse al día ya
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { pollJobs(); pollScan(); }
});

async function testNotify(btn) {
  if (btn) btn.disabled = true;
  try {
    const r = await fetch("/api/notify/test", { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || L("No se pudo enviar", "Could not send"), "bad"); return; }
    toast(L(`Enviado con @${d.bot || "?"}`, `Sent with @${d.bot || "?"}`), "ok");
  } finally {
    if (btn) btn.disabled = false;
  }
}

// Ajustes se repinta cada poco: se escucha en el documento en vez de en el botón
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest("#setnotify");
  if (b) testNotify(b);
});

async function watchSsim(id) {
  let tries = 0;
  const timer = setInterval(async () => {
    tries++;
    await pollJobs();
    const job = state.jobs.find((j) => String(j.id) === String(id));
    if ((job && job.ssim != null) || tries > 60) clearInterval(timer);
  }, 5000);
}

/* ---------------- vistas ---------------- */
// orden de las pestañas: la vista nueva entra desde el lado hacia el que se va
const VIEW_ORDER = ["home", "lib", "pending", "queue", "tests", "presets", "settings"];

function animateView(prev, v) {
  if (!prev || prev === v) return;
  const el = $("#view-" + v);
  if (!el) return;
  const cls = VIEW_ORDER.indexOf(v) > VIEW_ORDER.indexOf(prev) ? "view-in-r" : "view-in-l";
  el.classList.remove("view-in-r", "view-in-l");
  void el.offsetWidth;                       // reinicia la animación
  el.classList.add(cls);
  el.addEventListener("animationend", () => el.classList.remove(cls), { once: true });
}

// fondo de la pestaña activa que se desliza de una a otra
function moveTabIndicator(instant) {
  const nav = $(".top .tabs");
  if (!nav) return;
  let ind = nav.querySelector(".tabind");
  if (!ind) {
    ind = document.createElement("span");
    ind.className = "tabind";
    nav.prepend(ind);
    nav.classList.add("has-ind");
    instant = true;
    if (window.ResizeObserver) {
      const ro = new ResizeObserver(() => moveTabIndicator(true));
      nav.querySelectorAll(".tab").forEach((t) => ro.observe(t));
    }
    window.addEventListener("resize", () => moveTabIndicator(true));
  }
  const on = nav.querySelector(".tab.on");
  if (!on) { ind.style.opacity = "0"; return; }
  if (instant) ind.style.transition = "none";
  ind.style.opacity = "1";
  ind.style.width = on.offsetWidth + "px";
  ind.style.transform = `translateX(${on.offsetLeft}px)`;
  if (instant) { void ind.offsetWidth; ind.style.transition = ""; }
}

function setView(v, push = false) {
  if (!["home", "lib", "pending", "queue", "tests", "presets", "settings"].includes(v)) v = "lib";
  const prevView = state.view;
  state.view = v;
  $("#view-home").hidden = v !== "home";
  $("#view-lib").hidden = v !== "lib";
  $("#view-queue").hidden = v !== "queue";
  $("#view-pending").hidden = v !== "pending";
  $("#view-tests").hidden = v !== "tests";
  $("#view-settings").hidden = v !== "settings";
  $("#view-presets").hidden = v !== "presets";
  $("#presetsbtn").classList.toggle("on", v === "presets");
  $("#tab-home").classList.toggle("on", v === "home");
  $("#tab-lib").classList.toggle("on", v === "lib");
  $("#tab-queue").classList.toggle("on", v === "queue");
  $("#tab-pending").classList.toggle("on", v === "pending");
  $("#tab-tests").classList.toggle("on", v === "tests");
  $("#tab-settings").classList.toggle("on", v === "settings");
  moveTabIndicator();
  const tabRail = $(".top .tabs"), tabOn = $(".top .tabs .tab.on");
  if (tabRail && tabOn) tabRail.scrollLeft = Math.max(0, tabOn.offsetLeft - (tabRail.clientWidth - tabOn.offsetWidth) / 2);
  animateView(prevView, v);
  $("#search").style.display = v === "lib" ? "" : "none";
  $("#search").hidden = v !== "lib"; // permite que el CSS coloque la cabecera según haya búsqueda
  // «Ficheros de subcarpetas» solo tiene sentido en la biblioteca
  if (v === "home") {
    const crumbs = $("#crumbs");
    if (crumbs) crumbs.innerHTML = `<span class="cur">${esc(L("Inicio", "Home"))}</span>`;
    loadHome();
  }
  if (v === "lib") { load(); applyFoldersLimit(); }
  if (v === "queue") pollJobs();
  if (v === "tests") pollTests();
  if (v === "pending") { updateScopeLabels(); loadPending(); }
  if (v === "settings") renderSettings();
  if (v === "presets") openPresets(true);
  renderSelbar();
  syncUrl(push);
  syncQueueSticky();       // cada vista deja la cabecera con otro alto
}
/* clic en una pestaña: entra en el historial del navegador, para que
   Atrás/Adelante vuelvan a estas vistas dentro de la SPA */
["home", "lib", "queue", "tests", "pending", "settings"].forEach((v) => {
  const el = $("#tab-" + v);
  if (el) el.addEventListener("click", () => setView(v, true));
});

/* ---------------- pendientes ---------------- */
const TARGET_LABEL = { av1: "AV1", hevc: "H.265" };
const OTHER_TARGET = { av1: "hevc", hevc: "av1" };

function pendingQuery(target) {
  return new URLSearchParams({
    path: state.path, codecs: [...state.codecs].join(","), q: state.q,
    scope: state.pendingScope || "pending", target,
    preset: state.pendingPreset || "",
    worker: state.pendingWorker || state.worker || "local",
    folders: state.pendingAll === state.path ? 5000 : 60,
    show_converted: state.hideConvertedPending ? "0" : "1",
  }).toString();
}

async function loadPending() {
  if (!state.presets.length) await loadPresets().catch(() => {});
  fillPendingPresets();
  const target = state.pendingTarget || "av1";
  const [r, r2] = await Promise.all([
    fetch("/api/pending?" + pendingQuery(target)),
    fetch("/api/pending?" + pendingQuery(OTHER_TARGET[target])),
  ]);
  const d = await r.json();
  const other = await r2.json().catch(() => null);
  state.pending = d;
  state.pendingOther = other;
  renderPending(d, other);
}

function fillPendingWorker() {
  const sel = $("#pendingworker");
  if (!sel) return;
  const list = state.workers.length ? state.workers.map((w) => w.name) : ["local"];
  if (!state.pendingWorker) state.pendingWorker = state.worker || list[0];
  sel.innerHTML = list.map((n) =>
    `<option value="${esc(n)}" ${n === state.pendingWorker ? "selected" : ""}>${esc(n === "local" ? localName("este servidor", "this server") : n)}</option>`).join("");
  if (!sel.dataset.bound) {
    sel.addEventListener("change", () => {
      state.pendingWorker = sel.value;
      state.worker = sel.value;
      // la máquina elegida aquí es también la de «Convertir» en Biblioteca:
      // que su desplegable lo refleje ya (antes tardaba hasta 20 s)
      const lib = $("#worker");
      if (lib && [...lib.options].some((o) => o.value === sel.value)) lib.value = sel.value;
      syncUrl(true);
      loadPending();
    });
    sel.dataset.bound = "1";
  }
}

function fillPendingPresets() {
  const sel = $("#pendingpreset");
  if (!sel) return;
  const want = state.pendingTarget || "av1";
  const rank = (p) => (p.mine ? 0 : p.imported ? 1 : 2);
  const list = state.presets
    .filter((p) => p.codec === want)
    .sort((a, b) => rank(a) - rank(b));
  const keep = list.some((p) => p.full === state.pendingPreset) ? state.pendingPreset : null;
  state.pendingPreset = keep || (list.find((p) => p.mine) || list[0] || {}).full || null;
  sel.innerHTML = list.length
    ? list.map((p) => `<option value="${esc(p.full)}" ${p.full === state.pendingPreset ? "selected" : ""}>${esc(p.folder ? p.folder + "/" : "")}${esc(p.name)}${p.quality != null ? " — q" + p.quality : ""}</option>`).join("")
    : `<option value="">(no hay perfiles ${TARGET_LABEL[want]})</option>`;
}

function updateScopeLabels() {
  const box = $("#scopes");
  if (!box) return;
  const target = state.pendingTarget || "av1";
  const tl = TARGET_LABEL[target];
  const opts = [{ scope: "pending", label: L(`H.264 y otros → ${tl}`, `H.264 and others → ${tl}`) },
                { scope: "all", label: L(`Todo (sin ${tl})`, `Everything (except ${tl})`) }];
  // «AV1 → H.265» no se ofrece: recomprimir AV1 a H.265 engorda el fichero
  if (target === "av1") opts.splice(1, 0, { scope: "other", label: `${TARGET_LABEL[OTHER_TARGET[target]]} → ${tl}` });
  if (!opts.some((o) => o.scope === state.pendingScope)) state.pendingScope = "pending";
  box.innerHTML = opts.map((o) =>
    `<button class="sbtn${o.scope === state.pendingScope ? " on" : ""}" data-scope="${o.scope}">${esc(o.label)}</button>`).join("") +
    `<label class="chipfilter" title="${esc(L(
      "Oculta los ficheros que ya tienen una conversión terminada cuyo original todavía no se ha sustituido. Al desmarcarlo vuelven a la lista como pendientes.",
      "Hides files that already have a finished conversion whose original has not been replaced yet. Uncheck it to list them as pending again."))}">
      <input type="checkbox" id="hideconvpending"${state.hideConvertedPending ? " checked" : ""}>
      ${L("Ocultar convertidos sin sustituir", "Hide converted, not replaced")}</label>`;
  box.querySelectorAll(".sbtn").forEach((b) => b.addEventListener("click", () => {
    state.pendingScope = b.dataset.scope;
    box.querySelectorAll(".sbtn").forEach((x) => x.classList.toggle("on", x === b));
    syncUrl(true);
    loadPending();
  }));
  const hc = box.querySelector("#hideconvpending");
  if (hc) hc.addEventListener("change", () => {
    state.hideConvertedPending = hc.checked;
    localStorage.setItem("hideConvertedPending", hc.checked ? "1" : "0");
    syncUrl(true);
    loadPending();
  });
}

function renderPending(d, other) {
  const t = d.total;
  const est = d.estimate || {};
  const scope = d.scope || "pending";
  const target = d.target || "av1";
  const tl = TARGET_LABEL[target], ol = TARGET_LABEL[OTHER_TARGET[target]];
  const what = scope === "other"
    ? L(`${ol} a recomprimir a ${tl}`, `${ol} to recompress to ${tl}`)
    : scope === "all"
      ? L(`todo lo que no es ya ${tl}`, `everything not already ${tl}`)
      : L(`pendientes de convertir a ${tl}`, `pending conversion to ${tl}`);
  const nodata = L("sin datos", "no data");
  const ahorro = t.saving == null
    ? L("ahorro: sin datos", "saved: no data")
    : (t.saving < 0
      ? L(`≈${fmtSize(-t.saving)} MÁS de espacio (la salida crece)`, `≈${fmtSize(-t.saving)} MORE space (output grows)`)
      : L(`≈${fmtSize(t.saving)} de ahorro`, `≈${fmtSize(t.saving)} saved`));
  // el ahorro se suma con lo medido; si algún fichero se queda fuera se dice
  const faltan = t.partial
    ? L(` (faltan ${t.unknown} sin ratio medido)`, ` (${t.unknown} without a measured ratio)`)
    : "";
  const aLaVez = (d.slots || 1) > 1 ? L(` (con ${d.slots} a la vez)`, ` (${d.slots} at once)`) : "";
  const tiempo = t.hours == null
    ? L("tiempo: sin datos", "time: no data")
    : L(`≈${t.hours} h de conversión${aLaVez}`, `≈${t.hours} h of conversion${aLaVez}`);
  // lo que ya está en cola o convertido no cuenta como pendiente: se dice aparte
  const yaHechos = [
    d.in_queue ? L(`${d.in_queue} ya en cola`, `${d.in_queue} already queued`) : "",
    d.converted ? L(`${d.converted} ya convertidos, a falta de sustituir`, `${d.converted} already converted, not yet replaced`) : "",
  ].filter(Boolean).join(L(" y ", " and "));
  const coste = t.cost == null ? ""
    : L(` · ≈${fmtEur(t.cost)} de luz`, ` · ≈${fmtEur(t.cost)} of power`);
  $("#pendinginfo").textContent = L(
    `${t.count} archivos en ${what} · ${fmtSize(t.size)} · ${tiempo} · ${ahorro}${faltan}`,
    `${t.count} file${t.count === 1 ? "" : "s"} in ${what} · ${fmtSize(t.size)} · ${tiempo} · ${ahorro}${faltan}`) +
    coste +
    (d.recompress && t.saving != null
      ? (t.saving < 0 ? L(" · aviso: este cambio no ahorra nada, AV1 es más eficiente que H.265", " · warning: this saves nothing, AV1 is more efficient than H.265")
                      : L(" · recomprimir un codec ya moderno ahorra mucho menos", " · recompressing an already modern codec saves much less"))
      : "") +
    (state.pendingPreset ? L(` · perfil: ${state.pendingPreset.split("/").pop()}`, ` · profile: ${state.pendingPreset.split("/").pop()}`) : "") +
    (d.downscaled > 0 && d.cap
      ? L(` · ${d.downscaled} bajarán a ${d.cap} con este perfil`, ` · ${d.downscaled} will be downscaled to ${d.cap} by this profile`)
      : "") +
    (yaHechos ? L(` · no se cuentan ${yaHechos}`, ` · not counting ${yaHechos}`) : "") +
    "";
  // el detalle, al pasar el ratón: ahí cabe la explicación que no cabe en la línea
  const tip = d.est_samples && d.est_speed
    ? (d.est_by_worker
      ? L(`Velocidad medida en ${d.est_worker}: ${d.est_fps} fps a 1080p. El tiempo se calcula por píxeles, así que un 4K tarda ~4 veces más que un 1080p de la misma duración. Peso = tamaño × ratio medido del perfil.`,
          `Speed measured on ${d.est_worker}: ${d.est_fps} fps at 1080p. Time is computed from pixels, so a 4K frame takes ~4× longer than 1080p at the same duration. Size = size × measured profile ratio.`) +
        (d.est_samples === 1 ? L(" Solo hay una conversión medida: la cifra puede variar bastante.",
                                 " Only one conversion measured: the figure may vary a lot.") : "")
      : L(`No hay medidas en ${d.est_worker}: se usa la media de ${d.est_samples} conversión(es) de otras máquinas.`,
          `No measurements on ${d.est_worker}: using the average of ${d.est_samples} job(s) from other machines.`))
    : L("En cuanto termine la primera conversión aparecerán el tiempo y el peso estimados: la velocidad se mide en la máquina elegida y el peso con el ratio del perfil.",
        "As soon as the first conversion finishes, the estimated time and size will show up: speed is measured on the chosen machine, size with the profile ratio.");
  const pi = $("#pendinginfo");
  const vel = d.est_fps ? `${d.est_fps} fps` : `${d.est_speed}×`;
  const tipCoste = t.cost == null ? "" : L(
    ` Coste eléctrico: ${d.watts} W en ${d.est_worker} al precio del kWh de Ajustes, aplicado a las horas estimadas. Si esa máquina está encendida igualmente, es lo que cuesta el rato de conversión, no el consumo total del equipo.`,
    ` Electricity: ${d.watts} W on ${d.est_worker} at the price per kWh set in Settings, applied to the estimated hours. If that machine is on anyway, this is what the conversion stint costs, not the whole machine's consumption.`);
  const tipTodo = tip + tipCoste;
  const estTxt = (d.est_samples && d.est_speed)
    ? (d.est_by_worker
      ? L(` · ${vel} a 1080p en ${d.est_worker}${d.est_samples === 1 ? " (1 muestra)" : ""}`,
          ` · ${vel} at 1080p on ${d.est_worker}${d.est_samples === 1 ? " (1 sample)" : ""}`)
      : L(` · ${vel} a 1080p de media${d.est_samples === 1 ? " (1 muestra)" : ` (${d.est_samples} muestras)`}`,
          ` · ${vel} at 1080p on average${d.est_samples === 1 ? " (1 sample)" : ` (${d.est_samples} samples)`}`))
    : L(" · sin datos todavía", " · no data yet");
  pi.dataset.tip = tipTodo;              // toda la línea responde al ratón
  const sp = document.createElement("span");
  sp.className = "tipper";
  sp.textContent = `${estTxt} ⓘ`;
  sp.dataset.tip = tipTodo;
  pi.appendChild(sp);
  const cmp = $("#pendingcompare");
  if (cmp && scope !== "pending") {
    // fuera de "pendientes" el conjunto depende del destino (AV1→H.265 no es
    // H.265→AV1, y "todo" excluye el codec de destino): compararlos engaña
    cmp.innerHTML = "";
    delete cmp.dataset.tip;
  } else if (cmp) {
    const parts = [];
    for (const [data, isCur] of [[d, true], [other, false]]) {
      if (!data || !data.total) continue;
      const lbl = TARGET_LABEL[data.target || "av1"];
      const sav = data.total.saving == null ? nodata
        : (data.total.saving < 0 ? `+${fmtSize(-data.total.saving)}` : `−${fmtSize(data.total.saving)}`);
      const h = data.total.hours == null ? nodata : `${data.total.hours} h`;
      // el asterisco avisa de que hay ficheros sin ratio que no entran en la cifra
      const marca = data.total.partial ? "*" : "";
      const txt = L(`${lbl}: ${data.total.count} archivos · ${h} · ${sav}${marca}`, `${lbl}: ${data.total.count} files · ${h} · ${sav}${marca}`);
      parts.push(isCur ? `<b>${txt}</b>` : txt);
    }
    cmp.innerHTML = parts.length > 1 ? L("Comparativa · ", "Comparison · ") + parts.join(" &nbsp;|&nbsp; ") : "";
    if (parts.length <= 1) {
      delete cmp.dataset.tip;
    } else {
      const ctip = L("Compara convertir todo lo pendiente a AV1 o a H.265: archivos, horas estimadas y espacio que se ahorraría. Si pone «sin datos» es que todavía no hay conversiones medidas para calcularlo. El asterisco indica que hay ficheros sin ratio medido que no entran en la cifra.",
                     "Compares converting everything pending to AV1 or H.265: files, estimated hours and space saved. «no data» means there are no measured conversions yet. The asterisk means some files have no measured ratio and are not part of the figure.");
      cmp.dataset.tip = ctip;
    }
  }

  const rel = d.path || "";
  const segs = rel ? rel.split("/") : [];
  let crumb = `<a class="pcrumb" data-goto="">${L("Todo", "All")}</a>`;
  let acc = "";
  segs.forEach((sg) => {
    acc = acc ? `${acc}/${sg}` : sg;
    crumb += ` <span class="psep">›</span> <a class="pcrumb" data-goto="${esc(acc)}">${esc(sg)}</a>`;
  });
  if (segs.length) crumb = `<a class="pcrumb up" data-goto="${esc(segs.slice(0, -1).join("/"))}">${L("‹ subir", "‹ up")}</a> · ` + crumb;
  const crumbBox = $("#pendingcrumbs");
  if (crumbBox) {
    crumbBox.innerHTML = crumb;
    crumbBox.querySelectorAll("[data-goto]").forEach((el) =>
      el.addEventListener("click", () => gotoPending(el.dataset.goto)));
  }

  // en una carpeta sin subcarpetas no hay filas que enseñar: se resume en una
  const folders = d.by_folder.length ? d.by_folder
    : (t.count ? [{ count: t.count, size: t.size, hours: t.hours, saving: t.saving,
                    known: t.known, unknown: t.unknown, partial: t.partial, self: true }] : []);
  const tipNoTime = L("Todavía no hay conversiones medidas: no se puede estimar cuánto tardará.",
                      "No measured conversions yet: the duration can't be estimated.");
  const tipNoSaving = L("Todavía no hay conversiones medidas: no se puede estimar cuánto espacio se ahorrará.",
                        "No measured conversions yet: the saving can't be estimated.");
  // carpeta con parte de los ficheros sin ratio: se suma lo medido y se dice
  const tipParcial = (f) => L(
    `Solo cuentan ${f.known} de ${f.count} ficheros. Los demás son de un codec sin ratio medido para este destino (los MPEG-4/XviD antiguos, por ejemplo) y no se inventa una cifra para ellos.`,
    `Only ${f.known} of ${f.count} files are counted. The rest have a source codec with no measured ratio for this target (old MPEG-4/XviD, for instance), and no figure is invented for them.`);
  const showCost = t.cost != null;
  const rows = folders.map((f) => `
    <tr>
      <td>${f.self ? `<span class="fname dim">${L("(esta carpeta)", "(this folder)")}</span>`
        : `<a class="fname pfile" data-goto="${esc(rel ? rel + "/" + f.name : f.name)}" title="${L("Abrir", "Open")}">${esc(f.name)}</a>`}</td>
      <td class="num dim">${f.count}</td>
      <td class="num">${fmtSize(f.size)}</td>
      <td class="num dim"${f.hours == null ? ` data-tip="${esc(tipNoTime)}"` : ""}>${f.hours == null ? nodata : `≈${f.hours} h`}</td>
      <td class="num${f.saving == null ? " tip-r" : ""}"${f.saving == null ? ` data-tip="${esc(tipNoSaving)}" style="color:var(--dim)"` : ` style="color:${f.saving < 0 ? "var(--other)" : "var(--h265)"}"`}>${f.saving == null ? nodata : (f.saving < 0 ? "+" + fmtSize(-f.saving) : "−" + fmtSize(f.saving))}${f.partial ? `<div class="dim small" data-tip="${esc(tipParcial(f))}">${f.known}/${f.count}</div>` : ""}</td>
      ${showCost ? `<td class="num${f.cost == null ? " dim" : ""}">${f.cost == null ? nodata : "≈" + fmtEur(f.cost)}</td>` : ""}
    </tr>`).join("");

  $("#pendingbox").innerHTML = `
    <table class="ptable">
      <colgroup><col><col style="width:90px"><col style="width:130px"><col style="width:120px"><col style="width:130px">${showCost ? `<col style="width:110px">` : ""}</colgroup>
      <thead><tr><th>${L("Carpeta", "Folder")}</th><th class="num">${L("Archivos", "Files")}</th><th class="num">${L("Tamaño", "Size")}</th><th class="num">${L("Tiempo", "Time")}</th><th class="num">${L("Ahorro", "Saved")}</th>${showCost ? `<th class="num">${L("Coste", "Cost")}</th>` : ""}</tr></thead>
      <tbody>${rows || `<tr><td colspan="${showCost ? 6 : 5}" class="dim">${L("Nada pendiente por aquí.", "Nothing pending here.")}</td></tr>`}</tbody>
    </table>
    ${(d.folders_total || 0) > d.by_folder.length ? `<div class="dim small" style="padding:8px 4px">
      ${L(`Se muestran las ${d.by_folder.length} carpetas más grandes de ${d.folders_total}. Los totales de arriba cuentan todas.`,
          `Showing the ${d.by_folder.length} largest folders of ${d.folders_total}. The totals above count all of them.`)}
      <button class="btn tiny ghost" id="pendallfolders">${L("Ver todas", "Show all")}</button></div>` : ""}
    <div class="codelist">${d.by_codec.map((c) =>
      `<span class="chip on" style="cursor:default"><span class="dot" style="background:${dotColor(c.codec)}"></span>
        ${esc(codecLabel(c.codec, d.labels))} <b>${c.count}</b> <small>${fmtSize(c.size)}</small></span>`).join("")}</div>`;

  $("#pendingbox").querySelectorAll("[data-goto]").forEach((el) =>
    el.addEventListener("click", () => gotoPending(el.dataset.goto)));
  const todas = $("#pendallfolders");
  if (todas) todas.addEventListener("click", () => { state.pendingAll = state.path; loadPending(); });
}

function gotoPending(path) {
  state.path = path || "";
  if (state.view !== "pending") setView("pending", true);
  else syncUrl(true);
  loadPending();
}

document.addEventListener("change", async (e) => {
  const sel = e.target;
  if (sel && (sel.id === "setbenchworker" || sel.id === "setbenchpreset")) { loadPerformance(); return; }
  if (!sel || sel.dataset.act !== "jworker") return;
  const r = await fetch(`/api/jobs/${sel.dataset.id}/worker`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worker: sel.value }),
  });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    toast(d.detail || L("No se pudo cambiar", "Could not change"), "bad");
    await pollJobs();
    return;
  }
  toast(L("Máquina cambiada", "Machine changed"), "ok");
  // refresco inmediato sin pasar por el sondeo: el desplegable sigue con el
  // foco y el sondeo no repinta para no cortar la interacción, así que la
  // estimación se quedaba con la máquina anterior hasta soltar el foco
  try {
    const d2 = await (await fetch(jobsUrl())).json();
    state.jobs = d2.jobs || [];
    state.system = d2.system || {};
    state.jobCounts = d2.counts || null;
    state.jobFound = d2.found || null;
    state.jobTotal = d2.total ?? state.jobs.length;
    renderJobs();
  } catch (e) { /* si falla, el sondeo lo hará en el siguiente ciclo */ }
});

$("#targetsel").addEventListener("change", (e) => {
  state.pendingTarget = e.target.value;
  state.pendingPreset = null;
  updateScopeLabels();
  syncUrl(true);
  loadPending();
});

$("#pendingpreset").addEventListener("change", (e) => {
  state.pendingPreset = e.target.value;
  syncUrl(true);
  loadPending();          // las estimaciones dependen del perfil: recalcularlas
});

/* ---------------- scan ---------------- */
let scanTimer = null;

async function pollScan() {
  let s;
  try {
    const r = await fetch("/api/scan/status");
    if (!r.ok) throw new Error(r.status);
    s = await r.json();
  } catch (e) {
    // sin esto, un fallo de red dejaba la barra parada y «Rescanear» apagado
    clearTimeout(scanTimer);
    scanTimer = setTimeout(pollScan, 5000);
    return;
  }
  const bar = $("#scanbar");
  if (s.running) {
    bar.hidden = false;
    $("#scanbar-fill").style.width = (s.percent || 0) + "%";
    $("#scanbar-text").textContent = L(`Analizando ${s.done}/${s.total} · ${s.errors} errores · ${s.current || ""}`,
      `Analysing ${s.done}/${s.total} · ${s.errors} errors · ${s.current || ""}`);
    $("#rescan").disabled = true;
    scanTimer = setTimeout(pollScan, 1200);
  } else {
    if (scanTimer) { clearTimeout(scanTimer); scanTimer = null; }
    $("#rescan").disabled = false;
    if (!bar.hidden) {
      bar.hidden = true;
      load(false, true);
      if (s.error) toast(L("Escaneo: ", "Scan: ") + s.error, "bad");
    }
  }
}

$("#rescan").addEventListener("click", async () => {
  await fetch("/api/scan?force=false", { method: "POST" });
  pollScan();
});

/* ---------------- search / sort / more ---------------- */
let searchTimer = null;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = e.target.value.trim();
    state.offset = 0;
    pushIfLibChanged();
    load();
  }, 300);
});


$$("#table th.sortable").forEach((th) => {
  th.addEventListener("click", () => {
    const col = th.dataset.sort;
    if (state.sort === col) state.order = state.order === "asc" ? "desc" : "asc";
    else { state.sort = col; state.order = "asc"; }
    state.offset = 0;
    pushIfLibChanged();
    load();
  });
});

$("#morebtn").addEventListener("click", () => {
  state.offset += state.limit;
  load(true);
});

/* ---------------- ajustes ---------------- */
const AUDIO_FALLBACK = {
  all: ["todas las pistas del fichero (no perder audio)", "every track in the file (never lose audio)"],
  first: ["solo la primera pista (audio principal)", "only the first track (main audio)"],
  none: ["nada: dejar la salida sin audio", "nothing: leave the output without audio"],
};

/* ---------- burbujas de ayuda: una sola, colocada junto al elemento ---------- */
let tipBox = null;

function showTip(target) {
  const texto = target.getAttribute("data-tip");
  if (!texto) return;
  if (!tipBox) {
    tipBox = document.createElement("div");
    tipBox.className = "floattip";
    document.body.appendChild(tipBox);
  }
  tipBox.textContent = texto;
  tipBox.style.display = "block";

  const r = target.getBoundingClientRect();
  const vw = window.innerWidth, vh = window.innerHeight;
  tipBox.style.maxWidth = Math.min(340, vw - 16) + "px";
  const bw = tipBox.offsetWidth, bh = tipBox.offsetHeight;

  // centrada en el elemento, pero sin salirse por los lados
  let left = r.left + r.width / 2 - bw / 2;
  left = Math.max(8, Math.min(left, vw - bw - 8));
  // encima si cabe; si no, debajo
  let top = r.top - bh - 8;
  if (top < 8) top = Math.min(vh - bh - 8, r.bottom + 8);
  tipBox.style.left = Math.round(left) + "px";
  tipBox.style.top = Math.round(top) + "px";
  if (target.hasAttribute("title")) target.removeAttribute("title");
}

function hideTip() {
  if (tipBox) tipBox.style.display = "none";
}

document.addEventListener("mouseover", (e) => {
  const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
  if (el) showTip(el);
});
document.addEventListener("mouseout", (e) => {
  const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
  if (el && !(e.relatedTarget && el.contains(e.relatedTarget))) hideTip();
});
document.addEventListener("focusin", (e) => {
  const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
  if (el) showTip(el);
});
document.addEventListener("focusout", hideTip);
// en el iPad no hay «pasar el ratón»: tocar un texto con ayuda la enseña (y
// tocar fuera la quita). Los botones y campos siguen haciendo lo suyo.
document.addEventListener("click", (e) => {
  const el = e.target && e.target.closest ? e.target.closest("[data-tip]") : null;
  if (el && !el.matches("button, a, input, select, textarea, label")) showTip(el);
  else if (!el) hideTip();
});
window.addEventListener("scroll", hideTip, { passive: true });
window.addEventListener("resize", hideTip);
window.addEventListener("resize", () => { if (state.view === "lib") applyFoldersLimit(); });

function hace(ts) {
  if (!ts) return "—";
  const s = Math.max(0, Math.round(Date.now() / 1000 - ts));
  if (s < 90) return L("hace un momento", "just now");
  const m = Math.round(s / 60);
  if (m < 60) return L(`hace ${m} min`, `${m} min ago`);
  const h = Math.round(m / 60);
  if (h < 48) return L(`hace ${h} h`, `${h} h ago`);
  return L(`hace ${Math.round(h / 24)} d`, `${Math.round(h / 24)} d ago`);
}

async function loadPerformance() {
  const box = $("#perfbox");
  if (!box) return;
  const sel = $("#setbenchworker");
  const maquina = (sel && sel.value) || "local";
  const perfilSel = $("#setbenchpreset");
  const perfil = (perfilSel && perfilSel.value) || "";
  const perfilNombre = perfilSel && perfilSel.options[perfilSel.selectedIndex]
    ? perfilSel.options[perfilSel.selectedIndex].textContent : (perfil || "—");
  const nombre = (w) => (w === "local" ? localName("este servidor", "this server") : w);
  let d = {};
  try { d = await (await fetch("/api/performance")).json(); } catch (e) { box.textContent = "—"; return; }
  const todas = d.rows || [];
  const rows = todas.filter((r) => (r.worker || "local") === maquina
                                  && (!perfil || (r.preset_full || "") === perfil));
  if (!rows.length) {
    const hayMaquina = todas.some((r) => (r.worker || "local") === maquina);
    let aviso;
    if (!todas.length) {
      aviso = L("Todavía no hay medidas. Usa «Probar ahora».", "No measurements yet. Use “Test now”.");
    } else if (hayMaquina) {
      aviso = L(`Todavía no hay medidas de ${nombre(maquina)} con el perfil «${perfilNombre}». Prueba con ese perfil o elige otro.`,
                `No measurements for ${nombre(maquina)} with the “${perfilNombre}” profile. Test with it or pick another.`);
    } else {
      aviso = L(`Todavía no hay medidas de ${nombre(maquina)}. Usa «Probar ahora» con esa máquina.`,
                `No measurements for ${nombre(maquina)} yet. Use “Test now” on that machine.`);
    }
    box.textContent = aviso;
    return;
  }
  const res = (w, h) => (w && h ? `${w}×${h}` : "—");
  // codec de origen de la muestra: H.264 y H.265 se miden por separado
  const srcName = (c) => (c === "h265" ? "H.265" : c === "h264" ? "H.264"
    : c === "av1" ? "AV1" : c ? String(c).toUpperCase() : "—");
  const costeHora = rows[0] && rows[0].cost_hour;
  // se ven 4 filas y el resto se desliza dentro de la tabla (cabecera fija)
  const visibles = 4;
  const pista = rows.length > visibles
    ? `<div class="dim small" style="margin-top:4px">${L(
        `Desliza dentro de la tabla para ver las ${rows.length} filas.`,
        `Scroll inside the table to see all ${rows.length} rows.`)}</div>` : "";
  box.innerHTML = `<div class="dim small" style="margin-bottom:2px">${esc(nombre(maquina))} · ${esc(perfilNombre)}${costeHora
    ? ` · ${esc(fmtEur(costeHora))} ${L("por hora de conversión", "per hour of conversion")}` : ""}</div>
    <div class="perfscroll"><table class="perftable">
    <thead><tr>
      <th>${L("Origen", "Source")}</th>
      <th>${L("Entrada", "Input")}</th>
      <th>${L("Salida", "Output")}</th>
      <th class="num">fps</th><th class="num">${L("Tamaño", "Size")}</th>
      <th class="num">${L("Muestras", "Samples")}</th>
      <th class="num">${L("Última", "Last")}</th></tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td class="dim"${r.label ? ` title="${esc(L("Clip de prueba", "Test clip") + " " + r.label)}"` : ""}>${srcName(r.src)}</td>
      <td class="dim"${r.label ? ` title="${esc(L("Clip de prueba", "Test clip") + " " + r.label)}"` : ""}>${res(r.in_width, r.in_height)}</td>
      <td class="dim">${r.width}×${r.height}</td>
      <td class="num">${r.fps}</td>
      <td class="num">${r.ratio ? Math.round(r.ratio * 100) + " %" : "—"}</td>
      <td class="num dim">${r.samples}</td>
      <td class="num dim">${hace(r.last)}</td></tr>`).join("")}</tbody></table></div>
    ${pista}
    <div class="dim small" style="margin-top:6px">${L(
      "Origen es el codec del vídeo de partida: H.264 y H.265 se miden por separado porque un H.265 ya comprimido se queda mucho más grande que un H.264 al pasar a AV1. Entrada es la resolución del vídeo original y salida la del fichero convertido; si no coinciden, lo más probable es que el original tuviera bandas negras y HandBrake las haya recortado.",
      "Source is the starting codec: H.264 and H.265 are measured separately because an already-compressed H.265 stays much larger than an H.264 when converted to AV1. Input is the source resolution and output the converted file’s; if they differ, the most likely reason is that the source had black bars and HandBrake cropped them.")}</div>`;
}

// Temas: el nombre, si es claro u oscuro y cuatro colores para la muestra
// (fondo, panel, texto, acento). Las paletas están en style.css.
const THEMES = [
  ["auto", ["Automático", "Automatic"], null, null],
  ["dark", ["Oscuro", "Dark"], "dark", ["#0b0f14", "#131a22", "#e6edf3", "#4f9cf9"]],
  ["light", ["Claro", "Light"], "light", ["#f4f7fb", "#ffffff", "#111a24", "#1d6fd6"]],
  ["oled", ["Negro OLED", "OLED black"], "dark", ["#000000", "#0a0a0a", "#ececec", "#4f9cf9"]],
  ["bosque", ["Bosque", "Forest"], "dark", ["#0c1410", "#121d17", "#e2efe6", "#4ade80"]],
  ["oceano", ["Océano", "Ocean"], "dark", ["#07141a", "#0d1e26", "#e0f2f7", "#38bdf8"]],
  ["ciruela", ["Ciruela", "Plum"], "dark", ["#120d17", "#1a1322", "#eee6f5", "#c084fc"]],
  ["ambar", ["Ámbar", "Amber"], "dark", ["#15110b", "#1e1810", "#f3ebdd", "#f59e0b"]],
  ["contraste", ["Alto contraste", "High contrast"], "dark", ["#000000", "#000000", "#ffffff", "#ffd400"]],
  ["papel", ["Papel", "Paper"], "light", ["#f6f1e7", "#fffcf5", "#2b2418", "#b45309"]],
  ["menta", ["Menta", "Mint"], "light", ["#f1f8f4", "#ffffff", "#10231a", "#059669"]],
];
const _themeMedia = window.matchMedia ? matchMedia("(prefers-color-scheme: light)") : null;

function applyTheme(theme) {
  const elegido = THEMES.some((t) => t[0] === theme) ? theme : "dark";
  const real = elegido === "auto" ? (_themeMedia && _themeMedia.matches ? "light" : "dark") : elegido;
  const def = THEMES.find((t) => t[0] === real);
  document.documentElement.dataset.theme = real;
  document.documentElement.dataset.tone = def[2] || "dark";
  try { localStorage.setItem("cf_theme", elegido); } catch (e) { /* modo privado */ }
  setFavicon();
}

// el favicon toma el acento del tema (el mismo cuadrado con degradado del logo)
function setFavicon() {
  const link = document.getElementById("favicon");
  if (!link) return;
  const css = getComputedStyle(document.documentElement);
  const acc = css.getPropertyValue("--accent").trim() || "#4f9cf9";
  const av1 = css.getPropertyValue("--av1").trim() || "#22d3ee";
  const tono = document.documentElement.dataset.tone === "light" ? "#ffffff" : "#06121f";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${acc}"/><stop offset="1" stop-color="${av1}"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="url(#g)"/><text x="32" y="45" font-size="38" text-anchor="middle" fill="${tono}" font-family="'Apple Symbols','Segoe UI Symbol','DejaVu Sans',sans-serif">⚒</text></svg>`;
  link.href = "data:image/svg+xml," + encodeURIComponent(svg);
}
document.addEventListener("click", (e) => {
  if (state.jobMenu == null || e.target.closest(".jmore")) return;
  state.jobMenu = null;
  document.querySelectorAll(".jmenu").forEach((m) => { m.hidden = true; });
  document.querySelectorAll(".jmorebtn.on").forEach((m) => m.classList.remove("on"));
});

// «Automático» sigue al sistema también si cambia con la web abierta
if (_themeMedia && _themeMedia.addEventListener) {
  _themeMedia.addEventListener("change", () => {
    if ((state.settings || {}).theme === "auto") applyTheme("auto");
  });
}

function themeGridHtml(actual) {
  return `<div class="themegrid">${THEMES.map(([k, [es, en], , sw]) => {
    const muestra = sw || ["#0b0f14", "#4f9cf9", "#f4f7fb", "#1d6fd6"];
    return `<button type="button" class="themecard${actual === k ? " on" : ""}" data-theme-pick="${k}">
      <span class="tsw">${muestra.map((c) => `<span style="background:${c}"></span>`).join("")}</span>
      <b>${L(es, en)}</b>${k === "auto" ? `<small>${L("claro u oscuro, como el sistema", "light or dark, like the system")}</small>` : ""}
    </button>`;
  }).join("")}</div>`;
}

function renderSettings() {
  const st = state.settings || {};
  const presets = state.presets || [];
  const groups = {};
  for (const p of presets) (groups[presetGroup(p)] = groups[presetGroup(p)] || []).push(p);
  let opts = `<option value="">${L("(el primero de Mis perfiles)", "(first of My presets)")}</option>`;
  for (const [g, items] of Object.entries(groups)) {
    opts += `<optgroup label="${esc(g)}">` + items.map((p) =>
      `<option value="${esc(p.full)}" ${p.full === st.default_preset ? "selected" : ""}>${esc(p.name)}</option>`).join("") + "</optgroup>";
  }
  const check = (id, on, label, dis = "") => `
    <div class="setrow">
      <label for="${id}">${label}</label>
      <input id="${id}" type="checkbox" ${on ? "checked" : ""}${dis}>
    </div>`;
  $("#settingsbox").innerHTML = `
    <div class="setgroup">
      <div class="settitle">${L("Interfaz", "Interface")}</div>
      <div class="setrow">
        <label for="setlang">${L("Idioma", "Language")}</label>
        <select id="setlang">
          <option value="" ${!st.lang ? "selected" : ""}>${L("Automático (el del navegador)", "Automatic (browser language)")}</option>
          <option value="es" ${st.lang === "es" ? "selected" : ""}>Español</option>
          <option value="en" ${st.lang === "en" ? "selected" : ""}>English</option>
        </select>
      </div>
      <div class="setrow">
        <label>${L("Tema", "Theme")}</label>
        <div><input type="hidden" id="settheme" value="${esc(st.theme || "dark")}">${themeGridHtml(st.theme || "dark")}
          <div class="dim small">${L("Se aplica y se guarda al tocarlo.", "Applied and saved as soon as you pick it.")}</div></div>
      </div>
      <div class="setrow">
        <label for="setservername">${L("Nombre de esta máquina", "Name of this machine")}</label>
        <div>
          <input id="setservername" type="text" maxlength="40" value="${esc(st.server_name || "")}" placeholder="${esc(L("este servidor", "this server"))}">
          <div class="dim small">${L("Cómo se llama este servidor en la cola, los agentes y las pruebas. Vacío = «este servidor» / «esta máquina».", "What this server is called in the queue, the agents and the tests. Empty = “this server” / “this machine”.")}</div>
        </div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Audio", "Audio")}</div>
      <div class="setrow">
        <label for="setaudio">${L("Idiomas preferidos", "Preferred languages")}</label>
        <div>
          <input id="setaudio" type="text" value="${esc(st.audio_langs || "")}" placeholder="spa,eng">
          <div class="dim small">${L("Códigos ISO 639-2 separados por comas, en orden de preferencia. Vacío = los del perfil de HandBrake.", "Comma-separated ISO 639-2 codes, in order of preference. Empty = use the HandBrake profile's list.")}</div>
          <div class="dim small">spa · eng · ger · fre · ita · por · dut · jpn · kor · chi · rus · ara · hin · swe · pol ${L("(también valen deu, fra, zho… y es, en, de…)", "(deu, fra, zho… and es, en, de… also work)")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setfallback">${L("Si no hay pista en esos idiomas", "If none of those languages is present")}</label>
        <select id="setfallback">
          ${Object.entries(AUDIO_FALLBACK).map(([k, v]) =>
            `<option value="${k}" ${st.audio_fallback === k ? "selected" : ""}>${L(v[0], v[1])}</option>`).join("")}
        </select>
      </div>
      ${check("setlightest", st.audio_prefer_lightest, L("Preferir la pista más ligera", "Prefer the lightest track"))}
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Subtítulos", "Subtitles")}</div>
      <div class="setrow">
        <label for="setsublangs">${L("Idiomas a conservar", "Languages to keep")}</label>
        <div>
          <input id="setsublangs" type="text" value="${esc(st.sub_langs || "")}" placeholder="spa,eng">
          <div class="dim small">${L("Códigos ISO 639-2 separados por comas. Vacío = los del perfil de HandBrake.", "Comma-separated ISO 639-2 codes. Empty = use the HandBrake profile's list.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setsubmode">${L("Qué pistas", "Which tracks")}</label>
        <div>
          <select id="setsubmode">
            ${[["", ["Como el perfil (o todas si pones idiomas)", "As the profile (or all if you set languages)"]],
               ["all", ["Todas las de esos idiomas", "All tracks in those languages"]],
               ["first", ["Solo la primera de cada idioma", "Only the first per language"]],
               ["none", ["Ninguna (quitar subtítulos)", "None (drop subtitles)"]]].map(([k, v]) =>
              `<option value="${k}" ${(st.sub_mode || "") === k ? "selected" : ""}>${L(v[0], v[1])}</option>`).join("")}
          </select>
          <div class="dim small">${L("Sin idiomas, «Todas» conserva todas las pistas del fichero. Los subtítulos quemados siguen dependiendo del perfil.",
                                     "With no languages, “All” keeps every track in the file. Burned-in subtitles still depend on the profile.")}</div>
        </div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Conversión", "Conversion")}</div>
      <div class="setrow">
        <label for="setpreset">${L("Perfil por defecto", "Default profile")}</label>
        <select id="setpreset">${opts}</select>
      </div>
      ${check("setkeep", st.keep_originals, L("Guardar copia del original al sustituir", "Keep a backup of the original when replacing"))}
      ${st.originals_problem ? `<div class="cwarn">⚠ ${esc(st.originals_problem)}</div>` : ""}
      <div class="setrow">
        <label for="setkeepdays">${L("Borrar esas copias a los (días)", "Delete those copies after (days)")}</label>
        <div>
          <div class="jobactions">
            <input id="setkeepdays" type="number" min="0" max="3650" value="${Number(st.originals_keep_days ?? 0)}">
            <button class="btn tiny danger" id="setpurge" type="button" disabled>${L("Borrar copias ahora", "Delete copies now")}</button>
          </div>
          <div class="dim small" id="setpurgeinfo"></div>
          <div class="dim small">${L("Cuentan desde que se sustituyó cada vídeo. Una vez borrada la copia, ya no se puede deshacer la sustitución. 0 = guardarlas siempre.",
                                     "Counted from when each video was replaced. Once the copy is deleted, the replacement can no longer be undone. 0 = keep them forever.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>${L("Conversiones a la vez", "Jobs at once")}</label>
        <div id="setslots">
          ${(() => {
            const guardados = {};
            String(st.worker_slots || "").split("\n").forEach((ln) => {
              const i = ln.indexOf("=");
              if (i > 0) guardados[ln.slice(0, i).trim()] = ln.slice(i + 1).trim();
            });
            const agentes = [...new Set([...(state.workers || []).map((w) => w.name).filter((n) => n !== "local"),
                                         ...Object.keys(guardados)])];
            return `<div class="wrow">
              <span class="wlabel">${esc(localName("este servidor", "this server"))}</span>
              <input data-slots="local" type="number" min="1" max="16" step="1" value="${esc(guardados.local ?? "1")}">
            </div>` + agentes.filter((m) => m !== "local").map((m) => {
              // un agente sin actualizar tiene su propio tope: se dice aquí,
              // que si no «10» se queda en 8 (o en 1) sin que nada lo explique
              const w = (state.workers || []).find((x) => x.name === m) || {};
              const pedido = Number(guardados[m] ?? 1);
              const corto = w.slots_cap && pedido > w.slots_cap
                ? `<span class="rangehint">${L(
                    `este agente (versión ${esc(w.version || "?")}) hace como mucho ${w.slots_cap}: actualiza su imagen para llegar a ${pedido}`,
                    `this agent (version ${esc(w.version || "?")}) does at most ${w.slots_cap}: update its image to reach ${pedido}`)}</span>`
                : "";
              return `<div class="wrow">
              <span class="wlabel">${esc(m)}</span>
              <input data-slots="${esc(m)}" type="number" min="1" max="16" step="1" value="${esc(guardados[m] ?? "1")}">${corto}
            </div>`;
            }).join("");
          })()}
          <div class="dim small">${L(
            "Cuántos trabajos convierte cada máquina en paralelo (este servidor y cada agente). Con una GPU (QSV, NVENC) o muchos núcleos suele compensar 2 o más: cada uno va algo más lento, pero salen más por hora. Si la máquina va justa, mejor 1. El cambio vale para lo siguiente que arranque; lo que ya está convirtiendo sigue.",
            "How many jobs each machine converts in parallel (this server and each agent). With a GPU (QSV, NVENC) or many cores 2 or more usually pays off: each one is a bit slower, but more finish per hour. If the machine is tight, keep 1. The change applies to whatever starts next; what is already converting carries on.")}</div>
        </div>
      </div>
      ${check("settestswhile", st.tests_while_encoding, L("Poder ejecutar pruebas mientras codificas", "Run tests while converting"))}
      ${check("settestpause", st.pause_encode_on_test, L("Pausar la conversión actual mientras se ejecuta una prueba", "Pause the current conversion while a test runs"))}
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Calidad", "Quality")}</div>
      ${check("setssimauto", st.ssim_auto, L("Analizar SSIM tras cada conversión", "Run SSIM after every conversion"))}
      ${check("setssimmid", st.ssim_midcheck, L("Comprobar SSIM al 25 % y al 50 % durante la conversión", "Check SSIM at 25% and 50% while converting"))}
      ${check("setssimretry", st.ssim_retry, L("Reintentar con un RF/ICQ menor", "Retry with a lower RF/ICQ"), st.ssim_midcheck ? "" : " disabled")}
      <div class="setrow">
        <label for="setssimretrystep">${L("Bajar el RF/ICQ en", "Lower RF/ICQ by")}</label>
        <div>
          <input id="setssimretrystep" type="number" min="1" max="30" step="1" value="${Number(st.ssim_retry_step ?? 5)}"${st.ssim_midcheck && st.ssim_retry ? "" : " disabled"}>
          <div class="dim small">${L("Al fallar el SSIM al 25 % o al 50 %, se crea un perfil temporal con el RF/ICQ rebajado y se reintenta una sola vez; al terminar se borra ese perfil. El resultado indica el RF/ICQ que se usó.", "When SSIM fails at 25% or 50%, a temporary preset with the lower RF/ICQ is created and the conversion is retried once; the temporary preset is deleted afterwards. The result shows the RF/ICQ used.")}</div>
        </div>
      </div>
      ${check("setssimcomplete", st.ssim_complete, L("Completar la conversión aunque el análisis intermedio no dé el resultado querido", "Complete the conversion even if the intermediate check does not meet the target"), st.ssim_midcheck ? "" : " disabled")}
      <div class="dim small">${L(
        "Si al 25 % o al 50 % el SSIM baja del umbral de abajo, por defecto se detiene la conversión, se borra el parcial y el trabajo se marca como error. Con el reintento se hace una segunda pasada con un perfil temporal de RF/ICQ menor; con «completar» se deja terminar aunque el SSIM intermedio no llegue (si no hay reintento ni comprobación al 25 %/50 %, esta opción no hace nada). El agente escribe primero a MKV temporal y al terminar lo remuxa al formato final; solo se aplica a las máquinas que tienen actualizado el agente.",
        "If SSIM drops below the threshold below at 25% or 50%, the conversion is stopped, the partial file is deleted and the job is marked as an error. The retry option makes a second pass with a temporary lower-RF/ICQ preset; the complete option lets it finish even if the intermediate SSIM is low (it does nothing without retry or the 25%/50% check). The agent writes to a temporary MKV first and remuxes to the final format when done; it only applies to machines with the updated agent.")}</div>
      <div class="setrow">
        <label for="setssimmin">${L("Avisar si el SSIM baja de", "Warn if SSIM drops below")}</label>
        <div><input id="setssimmin" type="number" min="0" max="100" step="0.1" value="${ssimToPct(st.ssim_min ?? 0.95)}"> %</div>
      </div>
      <div class="setrow">
        <label for="setssimskipstart">${L("No medir los primeros segundos (cabecera/créditos)", "Skip the first seconds (opening/credits)")}</label>
        <div><input id="setssimskipstart" type="number" min="0" max="900" step="1" value="${Number(st.ssim_skip_start ?? 90)}"></div>
      </div>
      <div class="setrow">
        <label for="setssimskipend">${L("No medir los últimos segundos (créditos)", "Skip the last seconds (credits)")}</label>
        <div><input id="setssimskipend" type="number" min="0" max="900" step="1" value="${Number(st.ssim_skip_end ?? 90)}"></div>
      </div>
      <div class="setrow">
        <label for="setautoreplace">${L("Sustituir el original automáticamente tras convertir", "Replace the original automatically after converting")}</label>
        <div>
          <input id="setautoreplace" type="checkbox"${st.auto_replace && st.ssim_auto ? " checked" : ""}${st.ssim_auto ? "" : " disabled"}>
          ${st.ssim_auto ? "" : `<div class="dim small">${L("Primero activa «Analizar SSIM tras cada conversión»: sin el SSIM no se puede decidir si sustituir.", "First enable “Run SSIM after every conversion”: without SSIM there is no way to decide whether to replace.")}</div>`}
        </div>
      </div>
      <div class="setrow">
        <label for="setautoreplacessim">${L("SSIM mínimo para sustituir", "Minimum SSIM to replace")}</label>
        <div><input id="setautoreplacessim" type="number" min="50" max="100" step="0.1" value="${ssimToPct(st.auto_replace_ssim ?? 0.98)}"${st.ssim_auto && st.auto_replace ? "" : " disabled"}> %
          <div class="dim small">${L("Solo sustituye si pasan todas las comprobaciones (las 10) y el SSIM es igual o mayor que este valor. Si alguna falla o el SSIM es menor, la conversión se queda en la Cola sin sustituir.", "Only replaces when every check passes (all 10) and SSIM is equal to or above this value. If any check fails or SSIM is lower, the conversion stays in the Queue unreplaced.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="settunetarget">${L("SSIM objetivo del afinado", "Tuning target SSIM")}</label>
        <div><input id="settunetarget" type="number" min="50" max="99.9" step="0.1" value="${ssimToPct(st.tune_target ?? 0.98)}"> %
          <div class="dim small">${L("Valor inicial al abrir el afinado; se puede cambiar antes de empezar.", "Initial value when opening tuning; it can still be changed before starting.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="settunemargin">${L("Margen del afinado", "Tuning margin")}</label>
        <div><input id="settunemargin" type="number" min="0.1" max="5" step="0.1" value="${ssimToPct(st.tune_margin ?? 0.005)}"> %
          <div class="dim small">${L("Margen ± alrededor del objetivo, en puntos (0,1 a 5 %).", "Margin ± around the target, in points (0.1 to 5%).")}</div>
        </div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">Jellyfin / Emby / Plex</div>
      <div class="setrow">
        <label for="setjfurl">${L("URL de Jellyfin", "Jellyfin URL")}</label>
        <div><input id="setjfurl" type="text" placeholder="http://192.168.1.10:8096" value="${esc(st.jellyfin_url || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setjfkey">${L("Clave de API de Jellyfin", "Jellyfin API key")}</label>
        <div>
          <input id="setjfkey" type="text" autocomplete="off" placeholder="${st.jellyfin_key_set ? L("(guardada — escribe para cambiarla)", "(saved — type to change)") : L("opcional", "optional")}">
          ${st.jellyfin_key_set ? `<button class="btn tiny ghost" data-clearsecret="jellyfin_key">${L("Quitar", "Remove")}</button>` : ""}
          <div class="dim small">${L("La clave no se envía al navegador. Déjalo vacío para no cambiarla.", "The key is never sent to the browser. Leave empty to keep it.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setemurl">${L("URL de Emby", "Emby URL")}</label>
        <div><input id="setemurl" type="text" placeholder="http://192.168.1.10:8096" value="${esc(st.emby_url || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setemkey">${L("Clave de API de Emby", "Emby API key")}</label>
        <div>
          <input id="setemkey" type="text" autocomplete="off" placeholder="${st.emby_key_set ? L("(guardada — escribe para cambiarla)", "(saved — type to change)") : L("opcional", "optional")}">
          ${st.emby_key_set ? `<button class="btn tiny ghost" data-clearsecret="emby_key">${L("Quitar", "Remove")}</button>` : ""}
          <div class="dim small">${L("Solo para pausar cuando Emby transcodifica. No se envía al navegador. Déjalo vacío para no cambiarla.", "Only used to pause when Emby transcodes. Never sent to the browser. Leave empty to keep it.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setpxurl">${L("URL de Plex", "Plex URL")}</label>
        <div><input id="setpxurl" type="text" placeholder="http://192.168.1.10:32400" value="${esc(st.plex_url || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setpxtoken">${L("Token de Plex", "Plex token")}</label>
        <div>
          <input id="setpxtoken" type="text" autocomplete="off" placeholder="${st.plex_token_set ? L("(guardado — escribe para cambiarlo)", "(saved — type to change)") : L("opcional", "optional")}">
          ${st.plex_token_set ? `<button class="btn tiny ghost" data-clearsecret="plex_token">${L("Quitar", "Remove")}</button>` : ""}
          <div class="dim small">${L("X-Plex-Token. No se envía al navegador. Déjalo vacío para no cambiarlo.", "X-Plex-Token. Never sent to the browser. Leave empty to keep it.")}</div>
        </div>
      </div>
      ${check("setmrefresh", st.media_refresh, L("Avisar a Jellyfin/Plex al sustituir un original (reescanean esa carpeta)", "Tell Jellyfin/Plex when an original is replaced (they rescan that folder)"))}
      <div class="setrow">
        <label for="setjfpath">${L("Biblioteca vista por Jellyfin", "Library as seen by Jellyfin")}</label>
        <div><input id="setjfpath" type="text" placeholder="${esc((state.system && state.system.library_root) || "/media")}" value="${esc(st.jellyfin_path || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setpxpath">${L("Biblioteca vista por Plex", "Library as seen by Plex")}</label>
        <div>
          <input id="setpxpath" type="text" placeholder="${esc((state.system && state.system.library_root) || "/media")}" value="${esc(st.plex_path || "")}">
          <div class="dim small">${L("La carpeta de la biblioteca tal y como la ve cada servidor, si su contenedor la monta en otra ruta (p. ej. /data/media). Vacío = la misma que aquí.",
                                     "The library folder as each server sees it, if its container mounts it elsewhere (e.g. /data/media). Empty = same as here.")}</div>
        </div>
      </div>
      ${check("setjfpause", st.jellyfin_pause, L("Pausar si Jellyfin, Emby o Plex transcodifican", "Pause when Jellyfin, Emby or Plex transcode"))}
      ${check("setjfaudio", st.jellyfin_pause_audio, L("Pausar también si solo transcodifica audio", "Also pause for audio-only transcoding"))}
      <div class="setrow">
        <label for="setjfaction">${L("Al pausar", "When pausing")}</label>
        <select id="setjfaction">
          <option value="suspend" ${st.jellyfin_action !== "requeue" ? "selected" : ""}>${L("Congelar HandBrake (conserva el progreso)", "Freeze HandBrake (keeps progress)")}</option>
          <option value="requeue" ${st.jellyfin_action === "requeue" ? "selected" : ""}>${L("Devolver el trabajo a la cola", "Put the job back in the queue")}</option>
        </select>
      </div>
      <div class="setrow">
        <label>${L("Máquinas que se pausan", "Machines to pause")}</label>
        <div id="setpausenodes">
          ${(() => {
            const elegidas = String(st.pause_nodes || "").split(",").map((x) => x.trim()).filter(Boolean);
            const lista = [...new Set(["local", ...(state.workers || []).map((w) => w.name), ...elegidas])];
            return lista.map((m) => `<label class="pnode"><input type="checkbox" data-pausenode="${esc(m)}"${elegidas.includes(m) ? " checked" : ""}> ${esc(m === "local" ? localName("este servidor", "this server") : m)}</label>`).join(" ");
          })()}
          <div class="dim small">${L("Marca la máquina que comparte equipo con Jellyfin, Emby o Plex: solo esa se pausa y el resto sigue convirtiendo. Sin ninguna marcada se pausan todas.",
                                     "Tick the machine that shares hardware with Jellyfin, Emby or Plex: only that one pauses and the rest keep converting. With none ticked, all of them pause.")}</div>
        </div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Biblioteca", "Library")}</div>
      <div class="setrow">
        <label for="setscan">${L("Rescanear cada (horas)", "Rescan every (hours)")}</label>
        <div>
          <input id="setscan" type="number" min="0" max="168" value="${Number(st.scan_interval_hours ?? 6)}">
          <div class="dim small">${L("0 = sin rescaneo automático.", "0 = no automatic rescan.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setworkers">${L("Hilos de ffprobe al escanear", "ffprobe workers when scanning")}</label>
        <div><input id="setworkers" type="number" min="1" max="16" value="${Number(st.scan_workers ?? 6)}"></div>
      </div>
      <div class="setrow">
        <label for="setscanskip">${L("Carpetas que no se escanean", "Folders not scanned")}</label>
        <div>
          <input id="setscanskip" type="text" placeholder="Extras, Series/Viejas" value="${esc(st.scan_skip || "")}">
          <div class="dim small">${L(
            "Separadas por comas. Un nombre se salta esté donde esté; una ruta con «/» (desde la biblioteca), solo esa. Las instantáneas y papeleras del NAS (#snapshot, @Recently-Snapshot, .zfs, .snapshots, #recycle…) ya se saltan siempre. Se aplica en el siguiente escaneo.",
            "Comma separated. A name is skipped wherever it is; a path with «/» (from the library root), only that one. NAS snapshots and recycle bins (#snapshot, @Recently-Snapshot, .zfs, .snapshots, #recycle…) are always skipped. Applies on the next scan.")}</div>
        </div>
      </div>
      ${check("setonstart", st.scan_on_start, L("Escanear al arrancar", "Scan on startup"))}
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Estimaciones", "Estimates")}</div>
      <div class="setrow">
        <label for="setprice">${L("Precio de la luz (€/kWh)", "Electricity price (€/kWh)")}</label>
        <div>
          <input id="setprice" type="number" min="0" max="2" step="0.001" value="${Number(st.price_kwh || 0)}">
          <div class="dim small">${L("Con el precio y los vatios de cada máquina se estima lo que cuesta convertir. 0 = no se enseña coste.", "With the price and each machine's watts the app estimates what a conversion costs. 0 = no cost shown.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>${L("Consumo de cada máquina", "Consumption per machine")}</label>
        <div id="setwatts">
          ${(() => {
            const guardados = {};
            String(st.worker_watts || "").split("\n").forEach((ln) => {
              const i = ln.indexOf("=");
              if (i > 0) guardados[ln.slice(0, i).trim()] = ln.slice(i + 1).trim();
            });
            const lista = [...new Set(["local", ...(state.workers || []).map((w) => w.name), ...Object.keys(guardados)])];
            return lista.map((m) => `<div class="wrow">
              <span class="wlabel">${esc(m === "local" ? localName("este servidor", "this server") : m)}</span>
              <input data-watts="${esc(m)}" type="number" min="0" max="5000" step="1" placeholder="—" value="${esc(guardados[m] ?? "")}">
              <span class="dim small">W</span>
            </div>`).join("");
          })()}
          <div class="dim small">${L("Vatios que consume la máquina mientras convierte (de pared, si lo tienes medido). En blanco = esa máquina no cuenta para el coste.", "Watts the machine draws while converting (wall power, if you measured it). Blank = that machine isn't counted.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>${L("Medir una máquina", "Measure a machine")}</label>
        <div>
          <div class="benchrow">
            <select id="setbenchworker">${(state.workers.length ? state.workers : [{name:"local"}]).map((w) =>
              `<option value="${esc(w.name)}" ${w.name === (state.worker || "local") ? "selected" : ""}>${esc(w.name === "local" ? localName("este servidor", "this server") : w.name)}</option>`).join("")}</select>
            <select id="setbenchpreset">${presets.map((p) =>
              `<option value="${esc(p.full)}" ${p.full === (st.default_preset || (presets[0] || {}).full) ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
            <button class="btn tiny" id="setbenchgo">${L("Probar ahora", "Test now")}</button>
            <label class="bchk" data-tip="${esc(L(
              "Mide con los vídeos de prueba en H.264 (lista de abajo): 720p, 1080p y 4K.",
              "Measures with the H.264 test videos (list below): 720p, 1080p and 4K."))}">
              <input type="checkbox" id="benchh264" checked> H.264</label>
            <label class="bchk" data-tip="${esc(L(
              "Mide con los vídeos de prueba en H.265 (su propia lista): 720p, 1080p y 4K. Igual que H.264, se descargan y se cortan a 30 s; así el ratio H.265→destino sale medido y no de una constante.",
              "Measures with the H.265 test videos (its own list): 720p, 1080p and 4K. Like H.264 they are downloaded and cut to 30 s, so the H.265→target ratio is measured instead of taken from a constant."))}">
              <input type="checkbox" id="benchh265"> H.265</label>
          </div>
          <div id="benchprog" class="benchprog"></div>
          <div class="dim small" style="margin:8px 0 4px">${L("Vídeos de prueba: una URL por línea (720p, 1080p, 4K). Se descarga solo un trozo de 30 s la primera vez.", "Test videos: one URL per line (720p, 1080p, 4K). Only a 30 s chunk is downloaded the first time.")}</div>
          <textarea id="setbenchs" rows="3" spellcheck="false">${esc(st.bench_urls || "")}</textarea>
          <div class="dim small" style="margin:8px 0 4px">${L("Vídeos de prueba en H.265: una URL por línea (720p, 1080p, 4K).", "H.265 test videos: one URL per line (720p, 1080p, 4K).")}</div>
          <textarea id="setbenchsh265" rows="3" spellcheck="false">${esc(st.bench_urls_h265 || "")}</textarea>
          <div class="dim small" id="setbenchinfo">${L("Convierte un trozo corto de cada vídeo de prueba (Sintel y Big Buck Bunny, Creative Commons) en cada resolución para medir velocidad y tamaño reales: tres pruebas en H.264 y, si lo marcas, tres en H.265. Se descargan una sola vez. Ocupa la máquina unos minutos (si está ocupada, espera su turno) y no toca tu biblioteca.", "Converts a short chunk of each test video (Sintel and Big Buck Bunny, Creative Commons) at each resolution to measure real speed and size: three H.264 tests and, if ticked, three H.265 tests. Downloaded once. Uses the machine for a few minutes (it waits if the machine is busy) and never touches your library.")}</div>
        </div>
      </div>
      <div class="setrow stack">
        <label>${L("Rendimiento medido", "Measured speed")}</label>
        <div id="perfbox" class="dim small">${L("Cargando…", "Loading…")}</div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Torrents (tiempo compartido)", "Torrents (seeding time)")}</div>
      <div class="dim small" style="margin-bottom:6px">${L("Conecta qBittorrent, Transmission o los dos a la vez para ver en la biblioteca cuánto lleva compartiéndose cada fichero y avisar antes de convertirlo o sustituirlo si aún no llega al mínimo. Deja la URL en blanco para no usar ese cliente.", "Connect qBittorrent, Transmission or both at once to see in the library how long each file has been seeding, and warn before converting or replacing it if it hasn't reached the minimum yet. Leave a URL blank to skip that client.")}</div>
      <div class="dim small" style="margin:10px 0 0;font-weight:600;color:var(--txt)">qBittorrent</div>
      <div class="setrow">
        <label for="qburl">${L("URL", "URL")}</label>
        <div><input id="qburl" type="text" spellcheck="false" value="${esc(st.qb_url || "")}" placeholder="http://192.168.2.34:9092"></div>
      </div>
      <div class="setrow">
        <label for="qbuser">${L("Usuario", "User")}</label>
        <div><input id="qbuser" type="text" autocomplete="off" value="${esc(st.qb_user || "")}"></div>
      </div>
      <div class="setrow">
        <label for="qbpass">${L("Contraseña", "Password")}</label>
        <div><input id="qbpass" type="password" autocomplete="new-password" placeholder="${st.qb_pass_set ? L("(guardada — escribe para cambiarla)", "(saved — type to change)") : L("sin contraseña", "no password yet")}"></div>
      </div>
      <div class="setrow">
        <label for="qbpath">${L("Ruta de la biblioteca en el cliente", "Library path in the client")}</label>
        <div>
          <input id="qbpath" type="text" spellcheck="false" value="${esc(st.qb_path || "")}" placeholder="/biblioteca">
          <div class="dim small">${L("Cómo ve qBittorrent la raíz de la biblioteca: sus torrents guardan /biblioteca/Pelis/… y aquí se ve como /media/Pelis/…. Vacío = las rutas son iguales.", "How qBittorrent sees the library root: its torrents store /biblioteca/Pelis/… and here it shows as /media/Pelis/…. Empty = same paths.")}</div>
        </div>
      </div>
      <div class="dim small" style="margin:14px 0 0;font-weight:600;color:var(--txt)">Transmission</div>
      <div class="setrow">
        <label for="trurl">${L("URL", "URL")}</label>
        <div><input id="trurl" type="text" spellcheck="false" value="${esc(st.tr_url || "")}" placeholder="${L("http://192.168.2.34:9091 (o …/transmission/rpc)", "http://192.168.2.34:9091 (or …/transmission/rpc)")}"></div>
      </div>
      <div class="setrow">
        <label for="truser">${L("Usuario", "User")}</label>
        <div><input id="truser" type="text" autocomplete="off" value="${esc(st.tr_user || "")}"></div>
      </div>
      <div class="setrow">
        <label for="trpass">${L("Contraseña", "Password")}</label>
        <div><input id="trpass" type="password" autocomplete="new-password" placeholder="${st.tr_pass_set ? L("(guardada — escribe para cambiarla)", "(saved — type to change)") : L("sin contraseña", "no password yet")}"></div>
      </div>
      <div class="setrow">
        <label for="trpath">${L("Ruta de la biblioteca en el cliente", "Library path in the client")}</label>
        <div><input id="trpath" type="text" spellcheck="false" value="${esc(st.tr_path || "")}" placeholder="/biblioteca"></div>
      </div>
      <div class="setrow">
        <label for="settmindays">${L("Mínimo de días compartiendo", "Minimum days seeding")}</label>
        <div>
          <input id="settmindays" type="number" min="0" max="3650" step="1" value="${Number(st.min_seed_days ?? 7)}">
          <div class="dim small">${L("Si un fichero no llega al mínimo, al convertirlo o sustituirlo se pedirá confirmación. 0 = no avisar. Si está en los dos clientes se toma el tiempo menor.", "If a file hasn't reached the minimum, converting or replacing it will ask for confirmation. 0 = no warning. If it is in both clients, the shorter time is used.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>&nbsp;</label>
        <div><button class="btn tiny ghost" id="seedtest" title="${L("Prueba los ajustes guardados", "Tests the saved settings")}">${L("Probar conexión", "Test connection")}</button>
          <span id="seedtestres" class="dim small"></span></div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Acceso", "Access")}</div>
      ${check("setauthen", st.auth_enabled, L("Pedir usuario y contraseña", "Require a password"))}
      <div class="setrow">
        <label for="setauthuser">${L("Usuario", "User")}</label>
        <div><input id="setauthuser" type="text" autocomplete="off" value="${esc(st.auth_user || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setauthpass">${L("Contraseña", "Password")}</label>
        <div>
          <input id="setauthpass" type="password" autocomplete="new-password" placeholder="${st.auth_pass_set ? L("(guardada — escribe para cambiarla)", "(saved — type to change)") : L("sin contraseña", "no password yet")}">
          <div class="dim small">${L("Hasta que haya usuario y contraseña guardados no se pide nada, aunque la casilla esté marcada. Las máquinas de conversión (agentes) no piden contraseña.", "Nothing is asked until a user and password are saved, even if the box is ticked. Conversion machines (agents) never ask for a password.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>&nbsp;</label>
        <div><button class="btn tiny ghost" id="setlogout">${L("Cerrar sesión", "Log out")}</button></div>
      </div>
    </div>
    <div class="setgroup">
      <div class="settitle">${L("Avisos e histórico", "Notifications and history")}</div>
      ${check("setndone", st.notify_done, L("Avisar de conversiones terminadas", "Notify finished jobs"))}
      ${check("setnerror", st.notify_error, L("Avisar de errores", "Notify errors"))}
      ${check("setnreplace", st.notify_replace, L("Avisar de sustituciones", "Notify replacements"))}
      ${check("setnworkers", st.notify_workers, L("Avisar si una máquina se cae o vuelve", "Notify when a machine goes offline or comes back"))}
      ${check("setnpause", st.notify_pause, L("Avisar de pausas y reanudaciones por Jellyfin/Emby/Plex", "Notify pauses and resumes caused by Jellyfin/Emby/Plex"))}
      ${check("setnqueue", st.notify_queue, L("Avisar cuando la cola se queda vacía, con el balance", "Notify when the queue empties, with the totals"))}
      <div class="setrow">
        <label for="setngroup">${L("Agrupar avisos (minutos)", "Group notices (minutes)")}</label>
        <div>
          <input id="setngroup" type="number" min="0" max="1440" step="1" value="${Number(st.notify_group_minutes ?? 10)}">
          <div class="dim small">${L(
            "Si llegan muchos avisos del mismo tipo seguidos (una cola larga), los 3 primeros salen normales y el resto se junta en un resumen cada tantos minutos: cuántas terminaron, cuántas hay que revisar, lo ahorrado y lo que queda. 0 = siempre un mensaje por conversión (con colas largas Telegram corta a partir de unos 20 por minuto).",
            "When many notices of the same kind arrive in a row (a long queue), the first 3 go out as usual and the rest are merged into one summary every so many minutes: how many finished, how many need checking, space saved and what is left. 0 = always one message per conversion (with long queues Telegram cuts off at about 20 per minute).")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="settgtoken">${L("Token del bot de Telegram", "Telegram bot token")}</label>
        <div>
          <input id="settgtoken" type="text" autocomplete="off" placeholder="${st.telegram_token_set ? L("(guardado — escribe para cambiarlo)", "(saved — type to change)") : "123456:ABC-…"}">
          ${st.telegram_token_set ? `<button class="btn tiny ghost" data-clearsecret="telegram_token">${L("Quitar", "Remove")}</button>` : ""}
          <div class="dim small">${L("Lo da @BotFather. No se envía al navegador. Déjalo vacío para no cambiarlo.", "Get it from @BotFather. Never sent to the browser. Leave empty to keep it.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="settgchat">${L("Chat de Telegram", "Telegram chat")}</label>
        <div><input id="settgchat" type="text" placeholder="123456789" value="${esc(st.telegram_chat || "")}"></div>
      </div>
      <div class="setrow">
        <label for="setpublicurl">${L("URL pública de la app", "App public URL")}</label>
        <div>
          <input id="setpublicurl" type="text" placeholder="http://192.168.1.10:8099" value="${esc(st.public_url || "")}">
          <div class="dim small">${L("Para el enlace «Abrir la cola» de los avisos.", "For the “Open the queue” link in notifications.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label>Telegram</label>
        <div>
          <button class="btn tiny ghost" id="setnotify">${L("Probar aviso", "Test notification")}</button>
          <div class="dim small">${(state.system && state.system.notify)
            ? L("El bot está configurado. Escribe <b>/status</b> en el chat para ver la cola desde el móvil; «Probar aviso» manda un mensaje de prueba.", "The bot is set up. Type <b>/status</b> in the chat to see the queue from your phone; “Test notification” sends a test message.")
            : L("Sin configurar: pon el token y el chat arriba y guarda. El bot tiene que haber recibido un /start de ese chat.", "Not set up: fill in the token and chat above and save. The bot must have received a /start from that chat.")}</div>
        </div>
      </div>
      <div class="setrow">
        <label for="setretention">${L("Borrar del historial los trabajos sustituidos tras (días)", "Delete replaced jobs from history after (days)")}</label>
        <div>
          <input id="setretention" type="number" min="0" max="3650" value="${Number(st.retention_days ?? 0)}">
          <div class="dim small">${L("Solo se borran las filas cuyo original se sustituyó. Los trabajos sin sustituir (errores, cancelados, conversiones sueltas) se conservan siempre. Las medidas de calidad y tamaño se guardan aparte y no se borran. 0 = no borrar nunca.", "Only rows whose original was replaced are deleted. Jobs without replacement (errors, cancelled, one-off conversions) are always kept. Quality and size samples are stored separately and never deleted. 0 = never delete.")}</div>
        </div>
      </div>
    </div>`;
  const syncSsimOpts = () => {
    const mid = $("#setssimmid") && $("#setssimmid").checked;
    const retry = $("#setssimretry") && $("#setssimretry").checked;
    if ($("#setssimretry")) $("#setssimretry").disabled = !mid;
    if ($("#setssimretrystep")) $("#setssimretrystep").disabled = !(mid && retry);
    if ($("#setssimcomplete")) $("#setssimcomplete").disabled = !mid;
  };
  if ($("#setssimmid")) $("#setssimmid").addEventListener("change", syncSsimOpts);
  if ($("#setssimretry")) $("#setssimretry").addEventListener("change", syncSsimOpts);
  syncSsimOpts();
  loadPerformance();
  loadOriginals();
  syncBench();
  settingsNav();
}

/* ---------------- ajustes: índice y buscador ---------------- */
// Ajustes es largo: a la izquierda, un buscador y el índice de secciones
// (pegado mientras se baja). El buscador deja solo las filas que casan con
// lo escrito (sin acentos ni mayúsculas) y las secciones que tienen alguna.
const sinAcentos = (x) => String(x || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

function settingsNav() {
  const nav = $("#setnav");
  const box = $("#settingsbox");
  if (!nav || !box) return;
  const grupos = [...box.querySelectorAll(".setgroup")];
  grupos.forEach((g, i) => { g.id = "setsec-" + i; });
  nav.innerHTML = `<input type="search" id="setsearch" placeholder="${esc(L("Buscar un ajuste…", "Find a setting…"))}" value="${esc(state.setQuery || "")}" autocomplete="off">
    <nav class="setlinks">${grupos.map((g, i) => {
      const t = g.querySelector(".settitle");
      return `<a href="#setsec-${i}" data-sec="${i}">${esc(t ? t.textContent.trim() : "")}<small></small></a>`;
    }).join("")}</nav>
    <div class="dim small setnone" hidden>${L("Ningún ajuste coincide.", "No setting matches.")}</div>`;
  const q = $("#setsearch");
  q.addEventListener("input", () => { state.setQuery = q.value; settingsFilter(); });
  nav.querySelectorAll("a[data-sec]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const g = document.getElementById("setsec-" + a.dataset.sec);
    if (!g) return;
    const top = g.getBoundingClientRect().top + window.scrollY - (parseInt(getComputedStyle(document.documentElement).getPropertyValue("--top-h")) || 66) - 14;
    window.scrollTo({ top, behavior: "smooth" });
    nav.querySelectorAll("a[data-sec]").forEach((x) => x.classList.toggle("on", x === a));
  }));
  settingsFilter();
  settingsSpy();
}

function settingsFilter() {
  const box = $("#settingsbox");
  const nav = $("#setnav");
  if (!box || !nav) return;
  const q = sinAcentos(state.setQuery || "").trim();
  let alguno = false;
  box.querySelectorAll(".setgroup").forEach((g, i) => {
    const titulo = sinAcentos((g.querySelector(".settitle") || {}).textContent);
    const filas = [...g.querySelectorAll(".setrow")];
    let n = 0;
    filas.forEach((r) => {
      const ok = !q || titulo.includes(q) || sinAcentos(r.innerText).includes(q);
      r.hidden = !ok;
      if (ok) n += 1;
    });
    const visible = !q || n > 0;
    g.hidden = !visible;
    alguno = alguno || visible;
    const a = nav.querySelector(`a[data-sec="${i}"]`);
    if (a) {
      a.hidden = !visible;
      a.querySelector("small").textContent = q && visible ? ` ${n}` : "";
    }
  });
  nav.querySelector(".setnone").hidden = alguno;
}

// resalta en el índice la sección que se está viendo
function settingsSpy() {
  if (state.setSpy) window.removeEventListener("scroll", state.setSpy);
  state.setSpy = () => {
    if (state.view !== "settings") return;
    const tope = (parseInt(getComputedStyle(document.documentElement).getPropertyValue("--top-h")) || 66) + 40;
    let actual = null;
    document.querySelectorAll("#settingsbox .setgroup:not([hidden])").forEach((g) => {
      if (g.getBoundingClientRect().top <= tope) actual = g.id;
    });
    if (!actual) { const p = document.querySelector("#settingsbox .setgroup:not([hidden])"); actual = p && p.id; }
    document.querySelectorAll("#setnav a[data-sec]").forEach((a) =>
      a.classList.toggle("on", "setsec-" + a.dataset.sec === actual));
  };
  window.addEventListener("scroll", state.setSpy, { passive: true });
  // el desplazamiento suave no siempre manda el último «scroll»
  if (!state.setSpyEnd) {
    state.setSpyEnd = true;
    window.addEventListener("scrollend", () => state.setSpy && state.setSpy());
  }
  state.setSpy();
}

let benchTimer = null;

async function runBenchmark() {
  const info = $("#setbenchinfo");
  const prog = $("#benchprog");
  const presetSel = $("#setbenchpreset");
  const preset = presetSel.value;
  const presetNombre = presetSel.options[presetSel.selectedIndex] ? presetSel.options[presetSel.selectedIndex].textContent : preset;
  const worker = $("#setbenchworker").value;
  const nombre = worker === "local" ? localName("este servidor", "this server") : worker;
  if (!preset) { toast(L("Elige un perfil", "Pick a profile"), "bad"); return; }
  const codecs = [];
  if ($("#benchh264") && $("#benchh264").checked) codecs.push("h264");
  if ($("#benchh265") && $("#benchh265").checked) codecs.push("h265");
  if (!codecs.length) {
    toast(L("Marca H.264, H.265 o los dos", "Tick H.264, H.265 or both"), "bad");
    return;
  }
  if (prog) prog.innerHTML = `<div class="dim small">${L(
    `Empezando la prueba en ${nombre}…`,
    `Starting the test on ${nombre}…`)}</div>`;
  const r = await fetch("/api/benchmark", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worker, preset, codecs }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    // si ya había una prueba sondeando, que no borre el motivo al repintar
    clearTimeout(benchTimer);
    if (prog) prog.innerHTML = `<div class="bpct bad berr">${esc(d.detail || L("No se pudo empezar", "Could not start"))}</div>`;
    return;
  }
  clearTimeout(benchTimer);
  benchTick(worker, presetNombre);
}

// Pinta el estado de las pruebas (y sigue sondeando) para una máquina.
async function benchTick(worker, presetNombre) {
  const nombre = worker === "local" ? localName("este servidor", "this server") : worker;
  const paso = async () => {
    const caja = $("#benchprog");
    if (!caja) return;                      // se salió de Ajustes
    let st = {};
    try { st = await (await fetch("/api/benchmark/status")).json(); } catch (e) { /* reintenta */ }
    const items = (st.items || []).filter((x) => (x.worker || "local") === worker);
    const prep = st.preparing;
    // mientras se descargan y cortan los clips no hay trabajos todavía: se
    // enseña qué vídeo va y cuánto lleva, en vez de una pantalla en blanco
    if (prep && !prep.finished) {
      const etiqueta = (prep.label || "") + (prep.codec
        ? ` · ${prep.codec === "h265" ? "H.265" : "H.264"}` : "");
      let cabecera, texto = "", pct = 0;
      if (prep.phase === "download") {
        cabecera = L(`Preparando vídeo ${prep.index || 1} de ${prep.total || 3}`,
                     `Preparing video ${prep.index || 1} of ${prep.total || 3}`);
        pct = prep.size ? Math.min(100, Math.round((prep.bytes / prep.size) * 100)) : 0;
        texto = prep.size
          ? `${pct} % · ${fmtSize(prep.bytes)} / ${fmtSize(prep.size)}`
          : `${fmtSize(prep.bytes)} ${L("descargados", "downloaded")}`;
      } else if (prep.phase === "queue") {
        cabecera = L(`Vídeos listos: encolando las pruebas en ${nombre}`,
                     `Videos ready: queueing the tests on ${nombre}`);
        texto = L("encolando…", "queueing…");
      } else {
        cabecera = L(`Preparando la prueba en ${nombre}`, `Preparing the test on ${nombre}`);
        texto = L("empezando…", "starting…");
      }
      caja.innerHTML = `<div class="dim small bhead">${esc(cabecera)}`
        + (etiqueta ? ` · ${esc(etiqueta)}` : "") + `</div>
        <div class="bprog"><span class="bres">${L("vídeo de prueba", "test video")}</span>
        <span class="bbar">${prep.size
          ? `<i style="width:${pct}%"></i>`
          : `<i class="indet"></i>`}</span>
        <span class="bpct">${esc(texto)}</span></div>`;
      benchTimer = setTimeout(paso, 1500);
      return;
    }
    if (prep && prep.finished && prep.phase === "error") {
      caja.innerHTML = `<div class="bpct bad berr">${esc(prep.error || L("No se pudo preparar", "Could not prepare"))}</div>`;
      return;
    }
    if (!items.length) {
      caja.innerHTML = `<div class="dim small">${L("Empezando…", "Starting…")}</div>`;
      benchTimer = setTimeout(paso, 2000);
      return;
    }
    const filas = items.map((it) => {
      const res = (it.label || (it.name.match(/(720p|1080p|4K)/) || [, "?"])[1])
        + (it.codec ? ` · ${it.codec === "h265" ? "H.265" : "H.264"}` : "");
      const pct = it.status === "done" ? 100 : Math.max(0, Math.min(100, Math.round(it.progress || 0)));
      let texto = "", cls = "dim";
      if (it.status === "queued") {
        if (it.online === false) { texto = L("máquina sin conexión", "machine offline"); cls = "bad"; }
        else if (it.running_now) { texto = L("esperando: la máquina está convirtiendo", "waiting: machine is busy"); }
        else if (it.queue_ahead) { texto = L(`en cola · ${it.queue_ahead} por delante`, `queued · ${it.queue_ahead} ahead`); }
        else { texto = L("en cola", "queued"); }
      } else if (it.status === "running") {
        texto = `${pct} %`; cls = "";
      } else if (it.status === "done") {
        const partes = [];
        if (it.fps) partes.push(`≈${it.fps} fps`);
        if (it.ratio) partes.push(L(`${Math.round(it.ratio * 100)} % del original`, `${Math.round(it.ratio * 100)}% of original`));
        texto = partes.join(" · ") || L("hecho", "done"); cls = "ok";
      } else if (it.status === "error") { texto = L("falló", "failed"); cls = "bad"; }
      else if (it.status === "canceled") { texto = L("cancelada", "cancelled"); cls = "dim"; }
      else { texto = it.status; }
      return `<div class="bprog">
        <span class="bres">${esc(res)}</span>
        <span class="bbar"><i class="${cls}" style="width:${pct}%"></i></span>
        <span class="bpct ${cls}">${esc(texto)}</span></div>`;
    }).join("");
    const hechos = items.filter((x) => ["done", "error", "canceled"].includes(x.status)).length;
    const cabecera = `<div class="dim small bhead">${L("Prueba en", "Test on")} <b>${esc(nombre)}</b>`
      + (presetNombre ? ` · ${esc(presetNombre)}` : "")
      + (hechos === items.length ? L(" · terminada", " · finished")
         : ` <button class="btn tiny ghost" data-benchcancel="${esc(worker)}">${L("Cancelar prueba", "Cancel test")}</button>`) + "</div>";
    caja.innerHTML = cabecera + filas;
    if (hechos < items.length) {
      benchTimer = setTimeout(paso, 2000);
    } else {
      const info = $("#setbenchinfo");
      if (info) info.textContent = L("Listo: las medidas ya cuentan para las estimaciones.",
                                     "Done: the measurements now count for the estimates.");
      loadPerformance();
    }
  };
  paso();
}

// Al abrir Ajustes: si hay una prueba a medias, seguir enseñándola.
async function syncBench() {
  let st = {};
  try { st = await (await fetch("/api/benchmark/status")).json(); } catch (e) { return; }
  if (!$("#benchprog")) return;
  const activos = (st.items || []).filter((x) => ["queued", "running"].includes(x.status));
  const prep = st.preparing || {};
  // mientras se descargan los clips todavía no hay trabajos: la máquina la dice
  // la preparación (usar activos[0] a ciegas reventaba con la lista vacía)
  const worker = activos.length ? (activos[0].worker || "local")
    : (!prep.finished && prep.worker) ? prep.worker : null;
  if (!worker) return;
  clearTimeout(benchTimer);
  benchTick(worker, null);
}

document.addEventListener("click", (e) => {
  if (e.target && e.target.id === "setbenchgo") { e.preventDefault(); runBenchmark(); }
  if (e.target && e.target.id === "seedtest") { e.preventDefault(); testSeed(); }
  if (e.target && e.target.id === "setlogout") {
    fetch("/api/logout", { method: "POST" }).then(() => { location.href = "/login"; });
  }
});

// copias de originales: cuántas hay y botón para borrarlas ya
async function loadOriginals() {
  const btn = $("#setpurge"), info = $("#setpurgeinfo");
  if (!btn) return null;
  let d;
  try {
    const r = await fetch("/api/originals");
    if (!r.ok) return null;
    d = await r.json();
  } catch (e) { return null; }
  btn.disabled = !d.count;
  info.textContent = (d.count
    ? L(`Ahora hay ${d.count} copia${d.count === 1 ? "" : "s"}: ${fmtSize(d.size)}.`, `There ${d.count === 1 ? "is 1 copy" : `are ${d.count} copies`} now: ${fmtSize(d.size)}.`)
    : L("Ahora no hay copias que borrar.", "There are no copies to delete now."))
    + (d.orphan ? " " + L(`${d.orphan} no se borran porque su conversión ya no está en la biblioteca.`,
                          `${d.orphan} are kept because their conversion is no longer in the library.`) : "");
  return d;
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("#setpurge");
  if (!b || b.disabled) return;
  const d = await loadOriginals();
  if (!d || !d.count) return;
  if (!await askConfirm({
    title: L("¿Borrar las copias de los originales?", "Delete the copies of the originals?"),
    text: L(`Se BORRARÁN ${d.count} (${fmtSize(d.size)}) de _Originales, también las recientes. No se puede deshacer, y esas sustituciones tampoco se podrán deshacer.`,
            `${d.count} (${fmtSize(d.size)}) will be DELETED from _Originales, recent ones included. This cannot be undone, and those replacements can no longer be undone either.`),
    ok: L(`Borrar ${d.count}`, `Delete ${d.count}`), danger: true,
  })) return;
  b.disabled = true;
  const r = await fetch("/api/originals/purge", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: true }),
  }).catch(() => null);
  const res = r ? await r.json().catch(() => ({})) : {};
  if (!r || !r.ok) toast(res.detail || L("No se pudieron borrar", "Could not delete them"), "bad");
  else {
    const errs = res.errors || [];
    toast(L(`${res.deleted} borrada(s) · ${fmtSize(res.freed)} liberados`, `${res.deleted} deleted · ${fmtSize(res.freed)} freed`)
      + (errs.length ? ` · ${reasonsText(errs)}` : ""), errs.length ? "bad" : "ok", errs.length ? 9000 : 5000);
  }
  loadOriginals();
  pollJobs();
});

$("#settingssave").addEventListener("click", async () => {
  const values = {
    lang: $("#setlang").value,
    theme: $("#settheme").value,
    server_name: $("#setservername").value.trim(),
    audio_langs: $("#setaudio").value,
    audio_fallback: $("#setfallback").value,
    sub_langs: $("#setsublangs").value,
    sub_mode: $("#setsubmode").value,
    audio_prefer_lightest: $("#setlightest").checked,
    default_preset: $("#setpreset").value,
    keep_originals: $("#setkeep").checked,
    originals_keep_days: Number($("#setkeepdays").value || 0),
    price_kwh: Number(String($("#setprice").value).replace(",", ".") || 0),
    ssim_auto: $("#setssimauto").checked,
    ssim_midcheck: $("#setssimmid").checked,
    ssim_retry: $("#setssimmid").checked && $("#setssimretry").checked,
    ssim_retry_step: Number($("#setssimretrystep").value || 5),
    ssim_complete: $("#setssimmid").checked && $("#setssimcomplete").checked,
    ssim_min: pctToSsim($("#setssimmin"), 0.95),
    ssim_skip_start: Number($("#setssimskipstart").value || 0),
    ssim_skip_end: Number($("#setssimskipend").value || 0),
    jellyfin_url: $("#setjfurl").value,
    jellyfin_pause: $("#setjfpause").checked,
    jellyfin_pause_audio: $("#setjfaudio").checked,
    jellyfin_action: $("#setjfaction").value,
    emby_url: $("#setemurl").value,
    plex_url: $("#setpxurl").value,
    telegram_chat: $("#settgchat").value.trim(),
    public_url: $("#setpublicurl").value.trim(),
    media_refresh: $("#setmrefresh").checked,
    jellyfin_path: $("#setjfpath").value.trim(),
    plex_path: $("#setpxpath").value.trim(),
    pause_nodes: [...document.querySelectorAll("#setpausenodes [data-pausenode]")]
      .filter((el) => el.checked).map((el) => el.dataset.pausenode).join(","),
    scan_interval_hours: Number($("#setscan").value || 0),
    scan_workers: Number($("#setworkers").value || 6),
    scan_skip: $("#setscanskip").value,
    scan_on_start: $("#setonstart").checked,
    qb_url: $("#qburl").value.trim(),
    qb_user: $("#qbuser").value.trim(),
    qb_path: $("#qbpath").value.trim(),
    tr_url: $("#trurl").value.trim(),
    tr_user: $("#truser").value.trim(),
    tr_path: $("#trpath").value.trim(),
    min_seed_days: Number($("#settmindays").value || 0),
    notify_done: $("#setndone").checked,
    notify_error: $("#setnerror").checked,
    bench_urls: $("#setbenchs").value,
    bench_urls_h265: $("#setbenchsh265").value,
    auth_enabled: $("#setauthen").checked,
    auth_user: $("#setauthuser").value.trim(),
    notify_replace: $("#setnreplace").checked,
    notify_workers: $("#setnworkers").checked,
    notify_pause: $("#setnpause").checked,
    notify_queue: $("#setnqueue").checked,
    notify_group_minutes: Number($("#setngroup").value || 0),
    retention_days: Number($("#setretention").value || 0),
    tests_while_encoding: $("#settestswhile").checked,
    pause_encode_on_test: $("#settestpause").checked,
    auto_replace: $("#setautoreplace").checked,
    auto_replace_ssim: pctToSsim($("#setautoreplacessim"), 0.98),
    tune_target: pctToSsim($("#settunetarget"), 0.98),
    tune_margin: pctToSsim($("#settunemargin"), 0.005),
  };
  const wattsOff = [];
  document.querySelectorAll("#setwatts [data-watts]").forEach((el) => {
    const v = Number(String(el.value).replace(",", ".").trim());
    if (v > 0) wattsOff.push(`${el.dataset.watts}=${v}`);
  });
  values.worker_watts = wattsOff.join("\n");
  values.worker_slots = [...document.querySelectorAll("#setslots [data-slots]")]
    .map((el) => [el.dataset.slots, Math.round(Number(el.value) || 1)])
    .filter(([, n]) => n > 1).map(([m, n]) => `${m}=${n}`).join("\n");
  const key = $("#setjfkey").value.trim();
  if (key) values.jellyfin_key = key;
  const tgtoken = $("#settgtoken").value.trim();
  if (tgtoken) values.telegram_token = tgtoken;
  const emkey = $("#setemkey").value.trim();
  if (emkey) values.emby_key = emkey;
  const pxtoken = $("#setpxtoken").value.trim();
  if (pxtoken) values.plex_token = pxtoken;
  const qbpass = $("#qbpass").value;
  if (qbpass) values.qb_pass = qbpass;
  const trpass = $("#trpass").value;
  if (trpass) values.tr_pass = trpass;
  const pw = $("#setauthpass").value;
  if (pw) values.auth_pass = pw;
  const r = await fetch("/api/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudo guardar", "Could not save"), "bad"); return; }
  state.settings = d.settings || values;
  const antes = LANG;
  LANG = idiomaDe(state.settings);
  if (antes !== LANG) { location.reload(); return; }   // repinta todo, sin restos
  applyTheme(state.settings.theme);
  applyI18n();
  updateScopeLabels();
  renderJobs();
  renderSettings();
  // lo que el servidor ajustó o descartó se dice (y con tiempo para leerlo):
  // antes salía «Ajustes guardados» aunque un valor se hubiera cambiado
  const notas = d.notes || [];
  if (notas.length) {
    // cada cambio, con el nombre de su campo (si no, «0,5 no vale» no dice de qué)
    const campo = {
      scan_interval_hours: L("Rescanear cada (horas)", "Rescan every (hours)"),
      scan_workers: L("Hilos de ffprobe", "ffprobe workers"),
      ssim_min: L("Umbral de SSIM", "SSIM threshold"),
      auto_replace: L("Sustituir el original automáticamente", "Replace the original automatically"),
      auto_replace_ssim: L("SSIM mínimo para sustituir", "Minimum SSIM to replace"),
      price_kwh: L("Precio de la luz", "Electricity price"),
      retention_days: L("Días de retención", "Retention days"),
      originals_keep_days: L("Borrar esas copias a los (días)", "Delete those copies after (days)"),
      notify_group_minutes: L("Agrupar avisos", "Group notices"),
      worker_slots: L("Conversiones a la vez", "Jobs at once"),
      worker_watts: L("Consumo de cada máquina", "Consumption per machine"),
      public_url: L("URL pública", "Public URL"),
      telegram_chat: L("Chat de Telegram", "Telegram chat"),
      audio_langs: L("Idiomas de audio", "Audio languages"),
      sub_langs: L("Idiomas de subtítulos", "Subtitle languages"),
      bench_urls: L("Vídeos de prueba (H.264)", "Test videos (H.264)"),
      bench_urls_h265: L("Vídeos de prueba (H.265)", "Test videos (H.265)"),
    };
    toast(L("Guardado, pero con cambios — ", "Saved, but with changes — ")
          + notas.map((n) => `${campo[n.key] || n.key}: ${n.text}`).join(" · "), "bad", 16000);
  } else {
    toast(L("Ajustes guardados", "Settings saved"), "ok");
  }
});

async function loadSettings() {
  try {
    const d = await (await fetch("/api/settings")).json();
    state.settings = d.settings || {};
  } catch (e) { state.settings = {}; }
  LANG = idiomaDe(state.settings);
}

/* ---------------- perfiles de HandBrake ---------------- */
function presetEditor(p) {
  const nombre = p.imported ? p.name : `${p.name} (editado)`;
  const velocidades = Array.isArray(p.speeds) ? p.speeds : [];
  const usaCrf = p.quality_type == null || Number(p.quality_type) === 2;
  const qmin = p.quality_min != null ? Number(p.quality_min) : 0;
  const qmax = p.quality_max != null ? Number(p.quality_max) : 63;
  // cómo llama HandBrake a la calidad en ese codificador: CRF (software),
  // CQ (NVENC), ICQ (QSV)… en una tarjeta no es "CRF"
  const qn = p.quality_name || "CRF";
  const qlabel = qn === "Calidad" ? L("Calidad", "Quality") : L(`Calidad (${qn})`, `Quality (${qn})`);
  const crf = usaCrf
    ? `<input data-quality type="number" min="${qmin}" max="${qmax}" step="0.5" value="${Number(p.quality ?? 25)}"
         data-tip="${esc(L(
           `${qn} de ${qmin} a ${qmax} con ${p.encoder || "este codificador"}: menor = mejor calidad y fichero más grande; ${qmax} es la peor. Fuera de ese rango HandBrake lo rechaza.`,
           `${qn} from ${qmin} to ${qmax} with ${p.encoder || "this encoder"}: lower = better quality and bigger file; ${qmax} is the worst. Outside that range HandBrake rejects it.`))}">`
    : `<div class="dim small">${L(
        "Este perfil va por bitrate, no por calidad constante: solo se pueden cambiar la velocidad y el nombre.",
        "This profile uses bitrate, not constant quality: only speed and name can be changed.")}</div>`;
  const vel = velocidades.length
    ? `<select data-speed data-tip="${esc(L(
        "Menor = mejor calidad por bit y más lento. En SVT-AV1, 0 es el más lento y 13 el más rápido.",
        "Lower = better quality per bit and slower. With SVT-AV1, 0 is the slowest and 13 the fastest."))}">
         ${velocidades.map((s) => `<option value="${esc(s)}" ${String(s) === String(p.speed) ? "selected" : ""}>${esc(s)}</option>`).join("")}
       </select>`
    : `<input data-speed type="text" value="${esc(p.speed || "")}" placeholder="${L("p. ej. slow", "e.g. slow")}">`;
  return `<div class="pledit" data-full="${esc(p.full)}">
    <div class="pleditrow"><span>${qlabel}</span><div>${crf}</div></div>
    <div class="pleditrow"><span>${L("Velocidad", "Speed")}</span><div>${vel}</div></div>
    <div class="pleditrow"><span>${L("Nombre", "Name")}</span><div><input data-name type="text" value="${esc(nombre)}"></div></div>
    <div class="pleditfoot">
      <button class="btn tiny" data-save="${esc(p.full)}">${L("Guardar", "Save")}</button>
      <button class="btn tiny ghost" data-editprofile="${esc(p.full)}"><span role="img" aria-label="perfil">👤</span> ${L("Editar perfil completo…", "Full profile edit…")}</button>
      <button class="btn tiny ghost" data-cancel="1">${L("Cancelar", "Cancel")}</button>
      <span class="dim small">${p.imported
        ? L("Se modifica este perfil importado.", "This imported profile is modified in place.")
        : L("Los perfiles de HandBrake son de solo lectura: al guardar se crea una copia en «Importados», y esa es la que se usa al convertir.",
            "HandBrake's profiles are read-only: saving creates a copy under «Importados», which is the one used to convert.")}</span>
    </div>
  </div>`;
}

/* ---------------- creador de perfiles ----------------
   Se parte de un perfil que ya funciona y solo se cambia lo del formulario; el
   resto de claves de HandBrake (filtros, opciones avanzadas…) se heredan. */
function creatorEncoderOf(p, opts) {
  // svt_av1_10bit → svt_av1 + 10 bits; uno que el formulario no ofrece se hereda
  const enc = String(p.encoder || "").toLowerCase();
  const diez = enc.endsWith("_10bit");
  const baseEnc = diez ? enc.slice(0, -6) : enc;
  return opts.encoders.some((e) => e.encoder === baseEnc) ? { enc: baseEnc, diez } : { enc: "", diez };
}

function creatorAudioOf(p) {
  const a = String(p.audio_encoder || "").toLowerCase();
  if (a.startsWith("copy")) return "copy";
  if (a.includes("aac")) return "av_aac";
  if (["opus", "ac3", "eac3"].includes(a)) return a;
  return "av_aac";
}

function creatorMachinesText(enc) {
  if (!enc) return "";
  const m = (enc.machines || []).map((x) => esc(x === "local" ? localName("este servidor", "this server") : x));
  return m.length
    ? L(`Disponible en: ${m.join(", ")}`, `Available on: ${m.join(", ")}`)
    : `⚠ ${L("Ninguna máquina conectada tiene este codificador.", "No connected machine has this encoder.")}`;
}

function creatorForm(base, list, opts) {
  const editMode = !!(state.presetCreate && state.presetCreate.mode === "edit");
  const nombreBase = editMode
    ? (base.imported ? base.name : base.name + L(" (editado)", " (edited)"))
    : base.name + L(" (mío)", " (mine)");
  const sel = (id, pares, actual, extra = "") => `<select data-f="${id}" ${extra}>${pares.map(([v, t]) =>
    `<option value="${esc(v)}" ${String(v) === String(actual) ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>`;
  const row = (label, html, tip = "") => `<div class="pleditrow"><span>${label}</span><div>${html}${tip ? `<div class="dim small">${tip}</div>` : ""}</div></div>`;
  const { enc, diez } = creatorEncoderOf(base, opts);
  const encOpt = opts.encoders.find((e) => e.encoder === enc);
  const encPares = [...(enc ? [] : [["", L(`Como el base (${base.encoder})`, `As the base (${base.encoder})`)]]),
                    ...opts.encoders.map((e) => [e.encoder, `${e.encoder} · ${(e.codec || "").toUpperCase()}`])];
  const qmin = encOpt ? encOpt.quality_min : (base.quality_min ?? 0);
  const qmax = encOpt ? encOpt.quality_max : (base.quality_max ?? 63);
  const speeds = encOpt ? encOpt.speeds : (base.speeds || []);
  const res = base.height >= 2000 ? "2160" : base.height >= 1000 ? "1080" : base.height >= 700 ? "720" : "";
  const aenc = creatorAudioOf(base);
  return `<div class="pcreate" data-base="${esc(base.full)}">
    <h4>${editMode ? L("Editar perfil", "Edit profile") : L("Nuevo perfil", "New profile")}</h4>
    ${row(L("A partir de", "Based on"),
          editMode ? `<span>${esc(base.full)}</span><input type="hidden" data-f="base" value="${esc(base.full)}">`
                   : sel("base", list.map((p) => [p.full, p.full]), base.full),
          editMode ? "" : L("Lo que no cambies aquí (filtros, opciones avanzadas…) se copia de este perfil.", "Anything not changed here (filters, advanced options…) is copied from this profile."))}
    ${row(L("Nombre", "Name"), `<input data-f="name" type="text" value="${esc(state.presetCreate.name || nombreBase)}">`,
          editMode ? (base.imported
            ? L("Se guardarán los cambios en este perfil.", "Changes will be saved to this profile.")
            : L("Este perfil es de HandBrake (solo lectura): se guardará una copia en «Importados».", "This is a HandBrake profile (read-only): a copy will be saved under «Importados».")) : "")}
    <div class="pcsec">${L("Vídeo", "Video")}</div>
    ${row(L("Codificador", "Encoder"), sel("encoder", encPares, enc) +
          ` <label class="pnode"><input type="checkbox" data-f="ten_bit"${diez ? " checked" : ""}${encOpt && !encOpt.ten_bit ? " disabled" : ""}> 10 bits</label>` +
          `<div class="dim small" data-machines>${creatorMachinesText(encOpt)}</div>`,
          L("Los de tarjeta (NVENC, QSV, VCE) solo funcionan en máquinas con esa tarjeta.", "GPU encoders (NVENC, QSV, VCE) only work on machines with that card."))}
    ${row(L(`Calidad (${encOpt ? encOpt.quality_name : base.quality_name || "CRF"})`, `Quality (${encOpt ? encOpt.quality_name : base.quality_name || "CRF"})`),
          `<input data-f="quality" type="number" step="0.5" min="${qmin}" max="${qmax}" value="${Number(base.quality ?? Math.round(qmax / 2))}"> <span class="dim small">${qmin}–${qmax} · ${L("menor = mejor calidad y más peso", "lower = better quality, bigger file")}</span>`)}
    ${row(L("Velocidad", "Speed"), speeds.length
          ? sel("speed", speeds.map((v) => [v, v]), speeds.includes(String(base.speed)) ? base.speed : speeds[Math.floor(speeds.length / 2)])
          : `<input data-f="speed" type="text" value="${esc(base.speed || "")}">`)}
    ${row(L("Resolución máxima", "Max resolution"), sel("resolution",
          [["", L("Como el base", "As the base")], ["2160", "4K (3840×2160)"], ["1080", "1080p"], ["720", "720p"]], res),
          L("Nunca se agranda: un 1080p sigue en 1080p con «4K».", "Never upscales: a 1080p stays 1080p with “4K”."))}
    ${row(L("Contenedor", "Container"), sel("format", [["av_mkv", "MKV"], ["av_mp4", "MP4"]], base.format || "av_mkv"))}
    <div class="pcsec">${L("Audio", "Audio")}</div>
    ${row(L("Idiomas", "Languages"), `<input data-f="audio_langs" type="text" placeholder="spa,eng" value="${esc((base.audio_langs || []).join(","))}">`,
          L("Vacío = cualquier idioma. Ajustes → Audio puede afinar la elección al convertir.", "Empty = any language. Settings → Audio can refine the choice when converting."))}
    ${row(L("Pistas", "Tracks"), sel("audio_tracks", [
          ["first", L("La primera de cada idioma", "First per language")],
          ["first_small", L("La primera de menor tamaño de cada idioma", "The smallest first track per language")],
          ["first_big", L("La primera de mayor tamaño de cada idioma", "The largest first track per language")],
          ["all", L("Todas las de esos idiomas", "All in those languages")]],
          base.audio_tracks || (base.audio_behavior === "all" ? "all" : "first"), 'style="min-width:360px"'))}
    ${row(L("Códec", "Codec"), sel("audio_encoder", [["copy", L("Copiar sin recodificar (passthru)", "Copy without re-encoding (passthru)")],
          ["av_aac", "AAC"], ["opus", "Opus"], ["ac3", "AC3"], ["eac3", "E-AC3"]], aenc))}
    ${row(L("Si no se puede copiar", "If it can't be copied"), sel("audio_fallback", [["av_aac", "AAC"], ["opus", "Opus"], ["ac3", "AC3"], ["eac3", "E-AC3"]],
          ["av_aac", "opus", "ac3", "eac3"].includes(String(base.audio_fallback || "").toLowerCase()) ? String(base.audio_fallback).toLowerCase() : "av_aac"),
          L("Se usa con las pistas que no se pueden copiar (p. ej. TrueHD en MP4).", "Used for tracks that can't be copied (e.g. TrueHD in MP4)."))}
    ${row(L("Bitrate", "Bitrate"), `<input data-f="audio_bitrate" type="number" min="32" max="1536" step="8" value="${Number(base.audio_bitrate || 160)}"> kbps`)}
    ${row(L("Mezcla", "Mixdown"), sel("audio_mixdown", [["stereo", L("Estéreo", "Stereo")], ["5point1", "5.1"], ["none", L("Como el original", "As the source")]],
          ["stereo", "5point1", "none"].includes(base.audio_mixdown) ? base.audio_mixdown : "stereo"),
          L("Al recodificar. Copiando, la pista sale tal cual.", "When re-encoding. When copying, the track is untouched."))}
    <div class="pcsec">${L("Subtítulos", "Subtitles")}</div>
    ${row(L("Idiomas", "Languages"), `<input data-f="sub_langs" type="text" placeholder="spa,eng" value="${esc((base.sub_langs || []).join(","))}">`)}
    ${row(L("Pistas", "Tracks"), sel("sub_tracks", [["none", L("Ninguna", "None")], ["first", L("La primera de cada idioma", "First per language")], ["all", L("Todas las de esos idiomas", "All in those languages")]],
          base.sub_behavior || "none"))}
    ${row(L("Quemar en la imagen", "Burn into the picture"), sel("sub_burn", [["none", L("No", "No")], ["foreign", L("Solo los forzados (diálogos en otro idioma)", "Forced only (foreign dialogue)")], ["first", L("La primera pista", "The first track")]],
          ["none", "foreign", "first"].includes(base.sub_burn) ? base.sub_burn : "none"))}
    <div class="pleditfoot">
      <button class="btn tiny" data-pc="create">${editMode ? L("Guardar cambios", "Save changes") : L("Crear perfil", "Create profile")}</button>
      <button class="btn tiny ghost" data-pc="test" data-tip="${esc(L(`Convierte 5 s de un vídeo de prueba con HandBrake en ${localName("este servidor", "this server")}, sin guardar el perfil.`, `Converts 5 s of a test video with HandBrake on ${localName("este servidor", "this server")}, without saving the profile.`))}">${L("Probar", "Test")}</button>
      <button class="btn tiny ghost" data-pc="cancel">${L("Cancelar", "Cancel")}</button>
      <span class="dim small">${L("Se guarda en «Importados». El audio usa un único códec para todas las pistas.", "It is saved under «Importados». Audio uses a single codec for every track.")}</span>
    </div>
    <div class="pctestbox"></div>
  </div>`;
}

function creatorFields(box) {
  const v = (k) => { const el = box.querySelector(`[data-f="${k}"]`); return el ? (el.type === "checkbox" ? el.checked : el.value) : undefined; };
  const f = {
    name: v("name").trim(), ten_bit: v("ten_bit"), quality: v("quality"), speed: v("speed"),
    resolution: v("resolution"), format: v("format"),
    audio_langs: v("audio_langs"), audio_tracks: v("audio_tracks"), audio_encoder: v("audio_encoder"),
    audio_fallback: v("audio_fallback"), audio_bitrate: Number(v("audio_bitrate") || 0), audio_mixdown: v("audio_mixdown"),
    sub_langs: v("sub_langs"), sub_tracks: v("sub_tracks"), sub_burn: v("sub_burn"),
  };
  if (v("encoder")) f.encoder = v("encoder");
  return f;
}

async function creatorOptions() {
  if (!state.creatorOpts) state.creatorOpts = await (await fetch("/api/presets/creator")).json();
  return state.creatorOpts;
}

// ---------------------------------------------------------------- afinar perfil
function tuneWorkerOptions() {
  const ws = state.workers && state.workers.length ? state.workers : [{ name: "local", label: L("esta máquina", "this machine") }];
  const cur = state.tuneWorker || "local";
  return ws.map((w) => `<option value="${esc(w.name)}"${w.name === cur ? " selected" : ""}>${esc(w.name === "local" ? localName("Esta máquina", "This machine") : w.name)}</option>`).join("");
}

function tuneFormHtml(p) {
  return `<div class="pltune" data-tuneform="${esc(p.full)}">
    <div class="pltunehead">${L("Afinar perfil", "Tune profile")} · ${esc(p.name)} <span class="dim small">(${L("RF actual", "current RF")}: ${esc(String(p.quality ?? "?"))})</span></div>
    <div class="pltunerow">
      <label>${L("SSIM objetivo", "Target SSIM")} <input id="tune-target" type="number" min="50" max="99.9" step="0.1" value="${ssimToPct((state.settings && state.settings.tune_target) ?? 0.98)}"> %</label>
      <label>${L("Margen", "Margin")} ± <input id="tune-margin" type="number" min="0.1" max="5" step="0.1" value="${ssimToPct((state.settings && state.settings.tune_margin) ?? 0.005)}"> %</label>
    </div>
    <div class="pltunerow">
      <label class="grow">${L("Vídeo de la biblioteca", "Library video")}
        <span class="tunecombo">
          <input id="tune-video" type="text" role="combobox" aria-expanded="false" aria-haspopup="listbox" aria-autocomplete="list" autocomplete="off"
            placeholder="${esc(L("Escribe para buscar en directo…", "Type to search live…"))}" value="${esc(state.tuneVideo ? state.tuneVideoRel || "" : "")}">
          <span id="tunepickhint" class="dim small tunehint">${state.tuneVideo ? `${esc(L("Elegido", "Selected"))}: ${esc(state.tuneVideoRel || "")}` : ""}</span>
          <span id="tuneresults" class="tuneresults tunecombo-list" role="listbox" hidden></span>
        </span>
      </label>
    </div>
    <div class="pltunerow">
      <label class="tunecopy"><input type="checkbox" id="tune-copy"> ${L("Guardar el resultado en una copia duplicada", "Save the result into a duplicated copy")}</label>
      <label class="grow" id="tune-copyname-row" hidden>${L("Nombre de la copia", "Copy name")}
        <input id="tune-copyname" type="text" placeholder="${esc(p.name)} (afinado)">
      </label>
      <span class="dim small" id="tune-copynote" hidden>${L("El perfil original no se toca.", "The original profile is not touched.")}</span>
    </div>
    <div class="pltunerow">
      <label>${L("Máquina", "Machine")} <select id="tune-worker">${tuneWorkerOptions()}</select></label>
      <button class="btn tiny" id="tune-go">${L("Empezar afinado", "Start tuning")}</button>
      <button class="btn tiny ghost" id="tune-cancelform">${L("Cerrar", "Close")}</button>
      <span class="dim small">${L("3 fragmentos de 10 s en escenas distintas a las de la prueba. Usa la cola de pruebas: si hay una prueba en marcha, espera.", "3 clips of 10 s at scenes different from the test's. Uses the test queue: if a test is running, it waits.")}</span>
    </div>
  </div>`;
}

// combobox del afinado: mientras escribes busca en directo (con una pausa
// corta) y abre el desplegable; si editas el texto tras elegir, la elección
// deja de valer hasta que vuelvas a pulsar una opción.
let tuneSearchTimer = null;
let tuneSearchSeq = 0;
function tuneComboClose() {
  const box = $("#tuneresults");
  const inp = $("#tune-video");
  if (box) box.hidden = true;
  if (inp) inp.setAttribute("aria-expanded", "false");
}
function tuneComboOpen(html) {
  const box = $("#tuneresults");
  const inp = $("#tune-video");
  if (!box) return;
  box.innerHTML = html;
  box.hidden = !html;
  if (inp) inp.setAttribute("aria-expanded", html ? "true" : "false");
}
function tuneComboMark() {
  const box = $("#tuneresults");
  if (!box) return;
  const activo = box.querySelector(".tuneresult.activo");
  box.querySelectorAll(".tuneresult").forEach((el) => el.classList.toggle("activo", el === activo));
}
async function tuneSearch() {
  const inp = $("#tune-video");
  const box = $("#tuneresults");
  if (!inp || !box) return;
  const q = (inp.value || "").trim();
  const seq = ++tuneSearchSeq;
  if (!q) { tuneComboClose(); return; }
  tuneComboOpen(`<div class="dim small">${L("Buscando…", "Searching…")}</div>`);
  let d;
  try {
    d = await (await fetch(`/api/browse?q=${encodeURIComponent(q)}&recursive=true&limit=20`)).json();
  } catch (e) {
    if (seq !== tuneSearchSeq) return;
    tuneComboOpen(`<div class="dim small">${L("No se pudo buscar.", "Search failed.")}</div>`);
    return;
  }
  if (seq !== tuneSearchSeq || document.activeElement !== inp) return;
  const files = d.files || [];
  if (!files.length) { tuneComboOpen(`<div class="dim small">${L("Ningún vídeo coincide.", "No video matches.")}</div>`); return; }
  tuneComboOpen(files.map((f, i) => `<button type="button" role="option" aria-selected="${i === 0}" class="tuneresult${i === 0 ? " activo" : ""}" data-tunepick="${esc(f.path)}" data-tunerel="${esc(f.rel || f.name || "")}">${esc(f.rel || f.name || f.path)}</button>`).join(""));
}
function tunePick(pick) {
  state.tuneVideo = pick.dataset.tunepick;
  state.tuneVideoRel = pick.dataset.tunerel || pick.dataset.tunepick;
  const inp = $("#tune-video");
  if (inp) inp.value = state.tuneVideoRel;
  const hint = $("#tunepickhint");
  if (hint) hint.textContent = `${L("Elegido", "Selected")}: ${state.tuneVideoRel}`;
  tuneComboClose();
  if (inp) inp.focus();
}

function renderTuneStarting() {
  const box = $("#tunebox");
  const s = state.tuneStarting;
  if (!box || !s) return;
  box.innerHTML = `<div class="tunebox"><div class="tunehead"><b>${esc(s.preset)}</b> · ${esc(s.name)} · ${L("Preparando…", "Preparing…")}</div>`
    + `<div class="dim small">${esc(s.worker === "local" ? localName("esta máquina", "this machine") : s.worker)} · SSIM ${esc(fmtSsim(s.target, null))} ± ${esc(fmtSsim(s.margin, null))}</div>`
    + `<div class="tuneprog"><div class="bar"><div class="bar-fill" style="width:0%"></div></div>`
    + `<div class="dim small">${L("Cortando los fragmentos del afinado…", "Cutting the tuning clips…")}</div></div></div>`;
}

async function tuneStart(full) {
  const target = pctToSsim($("#tune-target"), NaN);
  const margin = pctToSsim($("#tune-margin"), NaN);
  const worker = $("#tune-worker").value || "local";
  const copyOn = (() => { const c = $("#tune-copy"); return !!(c && c.checked); })();
  const copyName = (() => { const i = $("#tune-copyname"); return i ? i.value.trim() : ""; })();
  if (!state.tuneVideo) { toast(L("Elige un vídeo de la biblioteca", "Choose a library video"), "bad"); return; }
  if (copyOn && !copyName) { toast(L("Pon un nombre para la copia del perfil", "Enter a name for the profile copy"), "bad"); const i = $("#tune-copyname"); if (i) i.focus(); return; }
  if (copyOn && /[/\\]/.test(copyName)) { toast(L("El nombre de la copia no puede llevar «/»", "The copy name cannot contain «/»"), "bad"); return; }
  if (!Number.isFinite(target) || target <= 0 || target >= 1) { toast(L("SSIM objetivo entre 0 y 100 %", "Target SSIM between 0 and 100%"), "bad"); return; }
  if (!Number.isFinite(margin) || margin <= 0 || margin > 0.05) { toast(L("Margen entre 0,1 y 5 %", "Margin between 0.1 and 5%"), "bad"); return; }
  // La ventana aparece antes de esperar al servidor: si no, el botón parece
  // roto mientras se cortan los fragmentos.
  const btn = $("#tune-go");
  if (btn) { btn.disabled = true; btn.textContent = L("Empezando…", "Starting…"); }
  state.tuneStarting = {
    preset: (full || "").split("/").pop() || full,
    name: (state.tuneVideoRel || state.tuneVideo).split("/").pop(),
    worker, target, margin,
  };
  renderTuneStarting();
  let r, d;
  try {
    r = await fetch("/api/tunes", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset: full, path: state.tuneVideo, worker, target, margin,
        result_preset_name: copyOn ? copyName : null }) });
    d = await r.json();
  } catch (e) {
    state.tuneStarting = null;
    if (btn) { btn.disabled = false; btn.textContent = L("Empezar afinado", "Start tuning"); }
    renderTuneBox();
    toast(L("No se pudo lanzar el afinado", "Could not start the tuning"), "bad");
    return;
  }
  if (!r.ok) {
    state.tuneStarting = null;
    if (btn) { btn.disabled = false; btn.textContent = L("Empezar afinado", "Start tuning"); }
    renderTuneBox();
    toast(d.detail || L("No se pudo lanzar el afinado", "Could not start the tuning"), "bad");
    return;
  }
  state.tuneStarting = null;
  state.tuneForm = null; state.tuneVideo = null; state.tuneVideoRel = "";
  if (d && d.tune && d.tune.id != null) {
    const hid = Array.isArray(state.tuneHideIds) ? state.tuneHideIds : [];
    state.tuneHideIds = hid.filter((x) => x !== d.tune.id);
  } else if (Array.isArray(state.tuneHideIds)) state.tuneHideIds = [];
  if (state.tuneHide != null) state.tuneHide = null;
  toast(L("Afinado en marcha", "Tuning started"));
  await renderPresetsList();
  renderTuneBox();
}

function tuneStatusText(t) {
  if (t.status === "running") return L("Afinando…", "Tuning…");
  if (t.status === "done") return L("Afinado", "Tuned");
  if (t.status === "canceled") return L("Cancelado", "Cancelled");
  return L("No convergió", "Did not converge");
}

// Progreso estimado de un afinado (0-100) y su texto. No se sabe de antemano
// cuántas vueltas hará: se estiman con lo medido (cuánto cambia el SSIM por
// punto de RF y lo lejos que queda el objetivo; con medidas a ambos lados,
// 1-2 vueltas de bisección) y la vuelta en curso avanza con sus 3 trozos. La
// comprobación final cuenta como una vuelta más. Nunca va hacia atrás.
const TUNE_MAX_ITER = 12;
const _tuneShown = new Map();

function tuneProgress(t) {
  if (t.status !== "running") return { pct: 100, label: tuneStatusText(t) };
  const hist = t.history || [];
  const parts = t.parts || [];
  const target = Number(t.target), margin = Number(t.margin) || 0.005;
  // vueltas que faltan contando la que está en marcha: se simulan los
  // mismos pasos que da el servidor (_tune_next: saltos de 5 lejos del
  // objetivo, de 2 cerca, y bisección al pasarse) con la pendiente medida
  let quedan = 3;                                // sin medidas aún: típico
  const ult = hist[hist.length - 1];
  if (ult) {
    let pendiente = 0.0015;                       // SSIM por punto de RF, sin dos medidas
    if (hist.length >= 2) {
      const a = hist[hist.length - 2];
      const dq = Math.abs(ult.quality - a.quality);
      if (dq > 0) pendiente = Math.max(0.0002, Math.abs(ult.ssim - a.ssim) / dq);
    }
    const cruzado = hist.some((h) => h.ssim > target) && hist.some((h) => h.ssim <= target);
    let ssim = Number(ult.ssim);
    quedan = 0;
    if (Math.abs(ssim - target) > margin) {
      if (cruzado) quedan = 1;
      else {
        while (quedan < TUNE_MAX_ITER) {
          const diff = ssim - target;
          if (Math.abs(diff) <= margin) break;
          const paso = Math.abs(diff) <= margin * 2 ? 2 : 5;
          const nuevo = ssim - Math.sign(diff) * paso * pendiente;   // más RF, menos SSIM
          quedan += 1;
          if (Math.sign(nuevo - target) !== Math.sign(diff)) {        // se pasa: bisección
            if (Math.abs(nuevo - target) > margin) quedan += 1;
            break;
          }
          ssim = nuevo;
        }
      }
    }
  }
  const hechas = hist.length;
  // vueltas en total (la en marcha incluida) y una unidad más: la comprobación
  const vueltas = t.verify ? hechas : Math.min(TUNE_MAX_ITER, hechas + Math.max(1, quedan));
  const total = vueltas + 1;
  let enCurso = 0, label;
  if (t.verify) {
    enCurso = (Number(t.verify.progress) || 0) / 100;
    label = L("Comprobación final con 3 fragmentos de 20 s…", "Final check with 3 clips of 20 s…");
    const pct = ((total - 1) + enCurso) / total * 100;
    return tuneProgressKeep(t, pct, label);
  }
  if (!parts.length && !hechas) {
    return tuneProgressKeep(t, 2, L("Cortando los fragmentos de prueba…", "Cutting the test clips…"));
  }
  enCurso = parts.length ? parts.reduce((n, p) => n + (p.status === "done" ? 100 : Number(p.progress) || 0), 0) / (parts.length * 100) : 0;
  const vuelta = hechas + 1;
  const resto = Math.max(0, vueltas - vuelta);
  label = L(`Vuelta ${vuelta}${resto ? ` · quedan ~${resto}` : ""} y la comprobación final`,
            `Round ${vuelta}${resto ? ` · ~${resto} to go` : ""} and the final check`);
  return tuneProgressKeep(t, (hechas + enCurso) / total * 100, label);
}

function tuneProgressKeep(t, pct, label) {
  const antes = _tuneShown.get(t.id) || 0;
  const v = Math.max(antes, Math.min(99, pct));
  _tuneShown.set(t.id, v);
  return { pct: v, label };
}

function tuneProgressHtml(t) {
  const p = tuneProgress(t);
  return `<div class="tprog"><div class="bar"><div class="bar-fill" style="width:${p.pct.toFixed(1)}%"></div></div>
    <div class="dim small">${esc(p.label)}${t.status === "running" ? ` · ${Math.round(p.pct)} %` : ""}</div></div>`;
}

async function renderTuneBox() {
  const box = $("#tunebox");
  if (!box || !presetsShown()) return;
  if (state.tuneStarting) { renderTuneStarting(); return; }
  let d;
  try { d = await (await fetch("/api/tunes?limit=20")).json(); } catch (e) { return; }
  const all = d.tunes || [];
  const hidden = new Set(Array.isArray(state.tuneHideIds) ? state.tuneHideIds : []);
  // en Perfiles solo se ve lo que está en marcha (todas las sesiones a la
  // vez, para que una no tape a otra); si no hay ninguna en marcha, solo la
  // última terminada, para ver su RF guardado. El resto queda en el
  // historial del servidor y no ensucia la lista de perfiles.
  const enMarcha = all.filter((t) => t.status === "running" && !hidden.has(t.id));
  let visibles = enMarcha;
  if (!visibles.length) {
    const ultima = all.find((t) => !hidden.has(t.id));
    visibles = ultima ? [ultima] : [];
  }
  if (!visibles.length) { box.innerHTML = ""; return; }
  box.innerHTML = visibles.map((t) => tuneCardHtml(t)).join("");
}

function tuneCardHtml(t) {
  const accion = t.status === "running"
    ? `<button class="btn tiny ghost tune-corner" data-tunecancel="${t.id}">${L("Cancelar", "Cancel")}</button>`
    : `<button class="btn tiny ghost tune-corner" data-tunehide="${t.id}" aria-label="${esc(L("Ocultar afinado", "Hide tuning"))}" title="${esc(L("Ocultar", "Hide"))}">✕</button>`;
  const head = `<div class="tunehead"><b>${esc(t.preset_name || t.preset_full)}</b> · ${esc(t.name || "")} · ${tuneStatusText(t)}${accion}</div>`;
  let body = `<div class="dim small">${esc(t.name || "")} · ${esc(t.worker === "local" ? localName("esta máquina", "this machine") : t.worker)} · SSIM ${esc(fmtSsim(t.target, null))} ± ${esc(fmtSsim(t.margin, null))}</div>`;
  if (t.status === "running") body += tuneProgressHtml(t);
  const hist = (t.history || []).map((h) => {
    const det = (h.parts || []).map((v, i) => L(`Trozo ${i + 1}: ${fmtSsim(v)}`, `Clip ${i + 1}: ${fmtSsim(v)}`)).join(" · ");
    const tipParts = [];
    if (det) tipParts.push(`${L("SSIM de cada trozo", "SSIM of each clip")} — ${det}`);
    if (h.tune_ssim != null) {
      const noPasa = Math.abs(h.ssim - t.target) > t.margin;
      tipParts.push(L(`Prueba independiente (3×20 s): ${fmtSsim(h.ssim)} · afinado (3×10 s): ${fmtSsim(h.tune_ssim)}`,
        `Independent test (3×20 s): ${fmtSsim(h.ssim)} · tuned (3×10 s): ${fmtSsim(h.tune_ssim)}`)
        + (noPasa ? L(" · no llega al objetivo; se siguió afinando", " · misses the target; tuning continued") : ""));
    }
    const tip = tipParts.join(" — ");
    return `<span class="tunehist${Math.abs(h.ssim - t.target) <= t.margin ? " ok" : ""}${tip ? " tipper" : ""}"${tip ? ` data-tip="${esc(tip)}" title="${esc(tip)}"` : ""}>RF ${esc(String(h.quality))} → SSIM ${esc(fmtSsim(h.ssim))}${tuneSizeTxt(h)}</span>`;
  }).join(" ");
  if (t.status === "running" && !(t.parts || []).length) {
    body += `<div class="tuneprog"><div class="bar"><div class="bar-fill" style="width:0%"></div></div>`
      + `<div class="dim small">${esc(t.message || L("preparando los fragmentos del afinado…", "preparing the tuning clips…"))}</div></div>`;
  }
  if (t.status === "running" && (t.parts || []).length) {
    const parts = (t.parts || []).map((p) => {
      const lbl = L(`Trozo ${p.tune_part + 1}`, `Clip ${p.tune_part + 1}`);
      if (p.status === "done" && p.ssim != null) return `<span class="tunepart ok">${lbl}: SSIM ${fmtSsim(p.ssim)}</span>`;
      if (p.status === "queued") return `<span class="tunepart">${lbl}: ${L("en cola", "queued")}</span>`;
      if (p.status === "running") {
        const pct = Math.max(0, Math.min(100, Number(p.progress) || 0));
        const extra = [
          Number(p.fps) > 0 ? `${Number(p.fps).toFixed(1)} fps` : "",
          Number(p.eta) > 0 ? L(`quedan ${fmtDur(p.eta)}`, `${fmtDur(p.eta)} left`) : "",
        ].filter(Boolean).join(" · ");
        return `<span class="tunepart run">${lbl}: <b>${pct.toFixed(1)} %</b>${extra ? ` · ${esc(extra)}` : ""}</span>`;
      }
      return `<span class="tunepart bad">${lbl}: ${esc(p.status)}</span>`;
    }).join(" ");
    // porcentaje de la iteración completa: trozos terminados + el que está en marcha
    const total = (t.parts || []).length || 3;
    const hechos = (t.parts || []).filter((p) => p.status === "done").length;
    const enCurso = (t.parts || []).find((p) => p.status === "running");
    const frac = Math.min(1, (hechos + (enCurso ? (Number(enCurso.progress) || 0) / 100 : 0)) / total);
    const pctIter = (frac * 100).toFixed(1);
    body += `<div class="tuneprog"><div class="bar"><div class="bar-fill" style="width:${pctIter}%"></div></div>`
      + `<div class="dim small">${L("Iteración", "Iteration")} ${esc(String(t.iteration))} · RF ${esc(String(t.quality))} · `
      + `<b>${pctIter} %</b> ${L(`(${hechos}/${total} trozos)`, `(${hechos}/${total} clips)`)}</div></div>`;
    body += `<div class="tuneparts">${parts}</div>`;
  }
  if (t.status === "running" && t.verify) {
    const v = t.verify;
    const pct = Math.max(0, Math.min(100, Number(v.progress) || 0));
    const extra = [
      v.status === "queued" ? L("en cola", "queued") : "",
      Number(v.fps) > 0 ? `${Number(v.fps).toFixed(1)} fps` : "",
      Number(v.eta) > 0 ? L(`quedan ${fmtDur(v.eta)}`, `${fmtDur(v.eta)} left`) : "",
    ].filter(Boolean).join(" · ");
    const pctV = v.status === "queued" ? 0 : pct;
    body += `<div class="tuneprog"><div class="bar"><div class="bar-fill" style="width:${pctV}%"></div></div>`
      + `<div class="dim small">${L("Prueba independiente", "Independent test")} (3×20 s) · RF ${esc(String(v.tune_q ?? t.quality))} · `
      + `<b>${pctV.toFixed(1)} %</b>${extra ? ` · ${esc(extra)}` : ""}</div></div>`;
  }
  if (hist) body += `<div class="tunehistory">${hist}</div>`;
  if (t.status !== "running") {
    const saved = t.result_quality != null
      ? `<div class="tunesaved">${L("RF guardado", "Saved RF")}: <b>${esc(String(t.result_quality))}</b>${t.result_name ? ` → ${esc(t.result_full || t.result_name)}` : ""} · SSIM ${t.ssim != null ? esc(fmtSsim(t.ssim)) : "—"}</div>`
      : `<div class="dim small">${L("No se guardó ningún RF.", "No RF was saved.")}</div>`;
    body += saved + (t.message ? `<div class="dim small">${esc(t.message)}</div>` : "");
  }
  return `<div class="tunebox tuneone" data-tuneid="${t.id}">${head}${body}</div>`;
}

async function renderPresetsList() {
  const box = $("#presetslist");
  // sin «Cargando…» cuando ya hay lista: quitarla y volver a pintarla hacía
  // parpadear el panel entero en cada clic (editar, duplicar, borrar…)
  const tenia = box.children.length > 0;
  const scroll = box.scrollTop;
  if (!tenia) box.innerHTML = `<p class="dim small">${L("Cargando…", "Loading…")}</p>`;
  const d = await (await fetch("/api/presets")).json();
  const list = d.presets || [];
  let creador = "";
  if (state.presetCreate) {
    const opts = await creatorOptions();
    const base = list.find((p) => p.full === state.presetCreate.base) || list[0];
    if (base) creador = creatorForm(base, list, opts);
  }
  const groups = {};
  for (const p of list) {
    const g = presetGroup(p);
    (groups[g] = groups[g] || []).push(p);
  }
  const ask = state.presetAsk;
  const aviso = ask ? `<div class="plask">
      <div><b>${L("Perfil guardado", "Profile saved")}</b>: ${esc(ask.full)}</div>
      <div class="dim small">${L(
        `Hay ${ask.samples} conversión(es) medidas con este perfil y son de antes del cambio. Si las conservas, el tiempo y el tamaño que estime la app mezclarán los dos ajustes (CRF/velocidad antiguos y nuevos).`,
        `There are ${ask.samples} measured conversion(s) for this profile, all from before the change. If you keep them, the time and size the app estimates will mix both settings (old and new CRF/speed).`)}</div>
      <div class="dim small">${L(
        "Solo se borran las medidas de este perfil (tiempos, tamaños y resoluciones). El historial de trabajos y los ficheros no se tocan.",
        "Only this profile's measurements are deleted (times, sizes and resolutions). Job history and files are untouched.")}</div>
      <div class="pleditfoot">
        <button class="btn tiny" data-stats-clear="${esc(ask.full)}">${L(`Borrar las ${ask.samples} muestras`, `Delete those ${ask.samples} samples`)}</button>
        <button class="btn tiny ghost" data-stats-keep="1">${L("Conservarlas", "Keep them")}</button>
      </div>
    </div>` : "";
  box.innerHTML = creador + aviso + (Object.entries(groups).map(([g, items]) => `
    <div class="plgroup">
      <div class="plgt">${esc(g)} <span class="dim small">(${items.length})</span></div>
      ${items.map((p, idx) => {
        const abierto = state.presetEdit === p.full;
        const meta = [p.encoder, p.quality != null ? `q${p.quality}` : "",
                      p.speed ? `v${p.speed}` : ""].filter(Boolean).join(" · ");
        return `<div class="plitem${abierto ? " editing" : ""}" draggable="true" data-full="${esc(p.full)}" data-grp="${esc(g)}">
          <span class="pldrag" title="${esc(L("Arrastra para reordenar", "Drag to reorder"))}">⠿</span>
          <span class="plname">${esc(p.name)}${p.imported ? ` <small class="dim">${L("(importado)", "(imported)")}</small>` : ""}</span>
          <small class="dim">${esc(meta)}</small>
          <span class="plactions">
            <button class="btn tiny ghost" data-pup="${esc(p.full)}"${idx === 0 ? " disabled" : ""} title="${esc(L("Subir en la lista", "Move up"))}">↑</button>
            <button class="btn tiny ghost" data-pdown="${esc(p.full)}"${idx === items.length - 1 ? " disabled" : ""} title="${esc(L("Bajar en la lista", "Move down"))}">↓</button>
            <button class="btn tiny tune" data-tune="${esc(p.full)}" title="${esc(L("Busca el RF/ICQ que da el SSIM que le pidas, con 3 fragmentos de 10 s", "Finds the RF/ICQ that gives the SSIM you ask for, using 3 clips of 10 s"))}">${L("Afinar perfil", "Tune profile")}</button>
            <button class="btn tiny dup" data-dup="${esc(p.full)}" title="${esc(L("Crear un perfil nuevo a partir de este", "Create a new profile based on this one"))}">${L("Duplicar", "Duplicate")}</button>
            <button class="btn tiny edit" data-edit="${esc(p.full)}" title="${esc(L("Abre el editor del perfil: CRF y velocidad, y desde ahí «Editar perfil completo…» para cambiar cualquier opción", "Opens the profile editor: CRF and speed, and from there “Full profile edit…” to change any option"))}">${L("Editar", "Edit")}</button>
            <button class="btn tiny del" data-delpreset="${esc(p.full)}" data-imported="${p.imported ? 1 : ""}" title="${esc(p.imported
              ? L("Borra este perfil de «Importados» (no se puede deshacer)", "Delete this profile from «Importados» (cannot be undone)")
              : L("Quita este perfil de la lista (se puede recuperar)", "Remove this profile from the list (can be restored)"))}">${L("Borrar", "Delete")}</button>
          </span>
        </div>${abierto ? presetEditor(p) : ""}${state.tuneForm === p.full ? tuneFormHtml(p) : ""}`;
      }).join("")}
    </div>`).join("") || `<p class="dim">${L("No hay perfiles.", "No profiles.")}</p>`)
    + (d.hidden ? `<div class="plrestore dim small">${L(
        `${d.hidden} perfil${d.hidden === 1 ? "" : "es"} de fábrica quitado${d.hidden === 1 ? "" : "s"} de la lista.`,
        `${d.hidden} built-in profile${d.hidden === 1 ? "" : "s"} removed from the list.`)}
        <button class="btn tiny ghost" data-restorepresets="1">${L("Recuperarlos", "Restore them")}</button></div>` : "");
  if (tenia) box.scrollTop = scroll;
  creatorRestore();
}

// Lo que el usuario ha tocado en el creador se recuerda: al cambiar de perfil
// base el formulario se repinta con los valores del nuevo, y antes se perdía
// todo lo escrito (nombre, calidad, idiomas…).
function creatorDirty(box) {
  const keep = {};
  box.querySelectorAll("[data-f][data-dirty]").forEach((el) => {
    keep[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value;
  });
  return keep;
}

function creatorRestore() {
  const keep = state.presetCreate && state.presetCreate.keep;
  const box = $("#presetslist .pcreate");
  if (!keep || !box) return;
  state.presetCreate.keep = null;
  const poner = (f) => {
    const el = box.querySelector(`[data-f="${f}"]`);
    if (!el || el.disabled || !(f in keep)) return;
    const v = keep[f];
    if (el.type === "checkbox") el.checked = !!v;
    else if (el.tagName === "SELECT") {
      if (![...el.options].some((o) => o.value === String(v))) return;   // ya no existe con esta base
      el.value = v;
    } else if (el.type === "number") {
      const n = Number(v);
      if ((el.min !== "" && n < Number(el.min)) || (el.max !== "" && n > Number(el.max))) return;
      el.value = v;
    } else el.value = v;
    el.dataset.dirty = "1";
  };
  // primero el codificador: cambia los rangos y las velocidades de lo demás
  if ("encoder" in keep) {
    poner("encoder");
    const enc = box.querySelector('[data-f="encoder"]');
    if (enc) enc.dispatchEvent(new Event("change", { bubbles: true }));
  }
  Object.keys(keep).filter((f) => f !== "encoder" && f !== "base").forEach(poner);
}

$("#presetslist").addEventListener("keydown", (e) => {
  const inp = $("#tune-video");
  if (!inp || e.target !== inp) return;
  const box = $("#tuneresults");
  const items = box ? [...box.querySelectorAll(".tuneresult")] : [];
  if (e.key === "Enter") {
    e.preventDefault();
    const activo = items.find((el) => el.classList.contains("activo")) || items[0];
    if (activo) tunePick(activo);
    else tuneSearch();
    return;
  }
  if (!items.length) return;
  let idx = items.findIndex((el) => el.classList.contains("activo"));
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    idx = e.key === "ArrowDown"
      ? (idx < 0 ? 0 : Math.min(items.length - 1, idx + 1))
      : (idx < 0 ? items.length - 1 : Math.max(0, idx - 1));
    items.forEach((el, i) => {
      el.classList.toggle("activo", i === idx);
      el.setAttribute("aria-selected", i === idx ? "true" : "false");
    });
    if (box) box.hidden = false;
    inp.setAttribute("aria-expanded", "true");
  } else if (e.key === "Escape") {
    e.preventDefault();
    tuneComboClose();
  }
});
$("#presetslist").addEventListener("input", (e) => {
  if (e.target.id === "tune-video") {
    // editar tras elegir invalida la elección: hay que volver a pulsar
    state.tuneVideo = null; state.tuneVideoRel = "";
    const hint = $("#tunepickhint");
    if (hint) hint.textContent = "";
    clearTimeout(tuneSearchTimer);
    tuneSearchSeq++;
    tuneSearchTimer = setTimeout(tuneSearch, 200);
    return;
  }
  if (e.target.closest(".pcreate") && e.target.dataset.f && e.target.dataset.f !== "base") {
    e.target.dataset.dirty = "1";
  }
});
document.addEventListener("click", (e) => {
  const box = $("#tuneresults");
  if (!box || box.hidden) return;
  if (!e.target.closest(".tunecombo")) tuneComboClose();
});
$("#presetslist").addEventListener("change", (e) => {
  if (e.target.id === "tune-worker") state.tuneWorker = e.target.value;
  if (e.target.id === "tune-copy") {
    const on = e.target.checked;
    const row = $("#tune-copyname-row");
    const note = $("#tune-copynote");
    if (row) row.hidden = !on;
    if (note) note.hidden = !on;
    if (on) { const i = $("#tune-copyname"); if (i) i.focus(); }
  }
});
$("#presetslist").addEventListener("input", (e) => {
  if (e.target.closest(".pcreate") && e.target.dataset.f && e.target.dataset.f !== "base") {
    e.target.dataset.dirty = "1";
  }
});

$("#presetslist").addEventListener("change", (e) => {
  const box = e.target.closest(".pcreate");
  if (!box) return;
  if (e.target.dataset.f && e.target.dataset.f !== "base" && e.isTrusted) e.target.dataset.dirty = "1";
  // cambiar de base o de codificador cambia rangos y velocidades: se repinta
  // conservando lo que ya se hubiera escrito o elegido
  if (e.target.dataset.f === "base") {
    state.presetCreate = { base: e.target.value, name: "", keep: creatorDirty(box) };
    renderPresetsList();
  } else if (e.target.dataset.f === "encoder") {
    const opts = state.creatorOpts || { encoders: [] };
    const enc = opts.encoders.find((x) => x.encoder === e.target.value);
    const q = box.querySelector('[data-f="quality"]');
    const ten = box.querySelector('[data-f="ten_bit"]');
    if (enc && q) {
      q.min = enc.quality_min; q.max = enc.quality_max;
      if (Number(q.value) > enc.quality_max) q.value = Math.round(enc.quality_max / 2);
      q.nextElementSibling.textContent = `${enc.quality_min}–${enc.quality_max} · ${L("menor = mejor calidad y más peso", "lower = better quality, bigger file")}`;
      q.closest(".pleditrow").querySelector("span").textContent = `${L("Calidad", "Quality")} (${enc.quality_name})`;
    }
    if (ten) { ten.disabled = !!(enc && !enc.ten_bit); if (ten.disabled) ten.checked = false; }
    const mq = box.querySelector("[data-machines]");
    if (mq) mq.textContent = creatorMachinesText(enc);
    const sp = box.querySelector('[data-f="speed"]');
    if (enc && sp && enc.speeds.length) {
      const nuevo = document.createElement("select");
      nuevo.dataset.f = "speed";
      nuevo.innerHTML = enc.speeds.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
      nuevo.value = enc.speeds[Math.floor(enc.speeds.length / 2)];
      sp.replaceWith(nuevo);
    }
  }
});

async function savePresetOrder(order) {
  const r = await fetch("/api/presets/order", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ order }),
  });
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    toast(d.detail || L("No se pudo guardar el orden de los perfiles", "Could not save the profile order"), "bad");
    return false;
  }
  await loadPresets();
  fillPendingPresets();
  return true;
}

// Mueve un perfil una posición dentro de su grupo (los perfiles se pintan
// agrupados: Mis perfiles / carpeta / Otros).
async function movePreset(full, dir) {
  const d = await (await fetch("/api/presets")).json();
  const list = d.presets || [];
  const cur = list.find((p) => p.full === full);
  if (!cur) return;
  const g = presetGroup(cur);
  const same = list.filter((p) => presetGroup(p) === g);
  const i = same.findIndex((p) => p.full === full);
  const j = i + dir;
  if (j < 0 || j >= same.length) return;
  const flat = list.map((p) => p.full);
  const a = flat.indexOf(same[i].full), b = flat.indexOf(same[j].full);
  [flat[a], flat[b]] = [flat[b], flat[a]];
  if (await savePresetOrder(flat)) await renderPresetsList();
}

// Arrastrar y soltar dentro del mismo grupo: el arrastrado se coloca en la
// posición del destino y el orden entero se guarda en el servidor.
let presetDrag = null;
$("#presetslist").addEventListener("dragstart", (e) => {
  const it = e.target.closest(".plitem[draggable]");
  if (!it) return;
  presetDrag = { full: it.dataset.full, grp: it.dataset.grp };
  it.classList.add("dragging");
  try { e.dataTransfer.setData("text/plain", it.dataset.full); } catch (err) { /* noop */ }
  e.dataTransfer.effectAllowed = "move";
});
$("#presetslist").addEventListener("dragend", (e) => {
  presetDrag = null;
  $$("#presetslist .plitem.dragging").forEach((x) => x.classList.remove("dragging"));
  $$("#presetslist .plitem.dropzone").forEach((x) => x.classList.remove("dropzone"));
});
$("#presetslist").addEventListener("dragover", (e) => {
  const it = e.target.closest(".plitem[draggable]");
  if (!it || !presetDrag || it.dataset.grp !== presetDrag.grp || it.dataset.full === presetDrag.full) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  $$("#presetslist .plitem.dropzone").forEach((x) => { if (x !== it) x.classList.remove("dropzone"); });
  it.classList.add("dropzone");
});
$("#presetslist").addEventListener("drop", async (e) => {
  const it = e.target.closest(".plitem[draggable]");
  if (!it || !presetDrag || it.dataset.grp !== presetDrag.grp || it.dataset.full === presetDrag.full) return;
  e.preventDefault();
  const dragFull = presetDrag.full;
  const target = it.dataset.full;
  presetDrag = null;
  const d = await (await fetch("/api/presets")).json();
  const list = d.presets || [];
  const flat = list.map((p) => p.full).filter((f) => f !== dragFull);
  const at = flat.indexOf(target);
  if (at < 0) return;
  flat.splice(at, 0, dragFull);
  if (await savePresetOrder(flat)) await renderPresetsList();
});

$("#presetsnew").addEventListener("click", async () => {
  state.presetCreate = { base: state.preset || "", name: "", mode: "new" };
  state.presetEdit = null;
  await renderPresetsList();
  $("#presetslist").scrollTop = 0;
});

$("#presetslist").addEventListener("click", async (e) => {
  const tn = e.target.closest("[data-tune]");
  if (tn) {
    const nuevo = state.tuneForm === tn.dataset.tune ? null : tn.dataset.tune;
    state.tuneForm = nuevo;
    // al cambiar de perfil, el vídeo elegido para el anterior no vale
    if (state.tuneForm !== state.tuneVideoPreset) {
      state.tuneVideo = null; state.tuneVideoRel = ""; state.tuneVideoPreset = state.tuneForm;
    }
    state.tuneEdit = null; state.presetEdit = null;
    if (state.tuneForm) await loadWorkers();
    await renderPresetsList();
    return;
  }
  if (e.target.closest("#tune-go")) {
    const box = e.target.closest("[data-tuneform]");
    if (box) await tuneStart(box.dataset.tuneform);
    return;
  }
  if (e.target.closest("#tune-cancelform")) {
    state.tuneForm = null; state.tuneVideo = null; state.tuneVideoRel = "";
    await renderPresetsList();
    return;
  }
  const pick = e.target.closest("[data-tunepick]");
  if (pick) {
    tunePick(pick);
    return;
  }
  const pup = e.target.closest("[data-pup]");
  if (pup) { await movePreset(pup.dataset.pup, -1); return; }
  const pdown = e.target.closest("[data-pdown]");
  if (pdown) { await movePreset(pdown.dataset.pdown, 1); return; }
  const dele = e.target.closest("[data-delpreset]");
  if (dele) {
    const full = dele.dataset.delpreset;
    const nombre = full.split("/").pop();
    let uso = null;
    try {
      const r0 = await fetch(`/api/presets/usage?full=${encodeURIComponent(full)}`);
      if (r0.ok) uso = await r0.json();
    } catch (e) { /* sin uso se pregunta como antes */ }
    const activos = uso ? (uso.activos || 0) + (uso.tunes || 0) : 0;
    const nombres = uso && Array.isArray(uso.nombres) ? uso.nombres : [];
    const base = dele.dataset.imported
      ? L(`¿Borrar el perfil «${nombre}»? No se puede deshacer.`,
        `Delete the profile “${nombre}”? This cannot be undone.`)
      : L(`¿Quitar el perfil «${nombre}» de la lista? Es de fábrica: no se borra del fichero y lo puedes recuperar al final de la lista.`,
        `Remove the profile “${nombre}” from the list? It is built in: it is not deleted from the file and you can restore it at the end of the list.`);
    let html = `<div class="ctext">${esc(base)}</div>`;
    if (activos) {
      html += `<div class="cwarn">⚠ ${esc(L(`Se cancelarán ${activos} trabajo${activos === 1 ? "" : "s"} en cola o en marcha:`,
        `These ${activos} queued or running job${activos === 1 ? "" : "s"} will be cancelled:`))}</div>`;
      if (nombres.length) {
        html += `<ul class="clist">` + nombres.map((n) => {
          const maq = n.worker && n.worker !== "local" ? n.worker : localName("esta máquina", "this machine");
          const est = n.tune ? L("afinado", "tuning")
            : n.status === "running" ? L("en marcha", "running") : L("en cola", "queued");
          return `<li><b>${esc(n.name || L("(sin nombre)", "(unnamed)"))}</b> <span class="dim">· ${esc(est)} · ${esc(maq)}</span></li>`;
        }).join("") + `</ul>`;
      }
    }
    if (!await askConfirm({ html, danger: true,
      ok: activos ? L("Borrar y cancelar", "Delete and cancel") : L("Borrar", "Delete") })) return;
    // la fila se va desvaneciendo y encogiendo antes de desaparecer
    const fila = dele.closest(".plitem");
    if (fila) {
      fila.style.height = fila.offsetHeight + "px";
      fila.classList.add("removing");
      await new Promise((ok) => setTimeout(ok, 300));
    }
    const r = await fetch("/api/presets/delete", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ full, force: activos > 0 }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      if (fila) { fila.classList.remove("removing"); fila.style.height = ""; }
      toast(d.detail || L("No se pudo borrar el perfil", "Could not delete the profile"), "bad");
      return;
    }
    if (state.presetEdit === full) state.presetEdit = null;
    await loadPresets();
    fillPendingPresets();
    await renderPresetsList();
    if (state.view === "pending") loadPending();
    if (state.view === "settings") renderSettings();
    toast(activos
      ? L(`Perfil borrado y ${activos} trabajo${activos === 1 ? "" : "s"} cancelado${activos === 1 ? "" : "s"}`, `Profile deleted and ${activos} job${activos === 1 ? "" : "s"} cancelled`)
      : L("Perfil borrado", "Profile deleted"), "ok");
    return;
  }
  const restore = e.target.closest("[data-restorepresets]");
  if (restore) {
    const r = await fetch("/api/presets/restore", { method: "POST" });
    if (!r.ok) { toast(L("No se pudieron recuperar", "Could not restore them"), "bad"); return; }
    await loadPresets();
    fillPendingPresets();
    await renderPresetsList();
    toast(L("Perfiles recuperados", "Profiles restored"), "ok");
    return;
  }
  const dup = e.target.closest("[data-dup]");
  if (dup) {
    state.presetCreate = { base: dup.dataset.dup, name: "", mode: "new" };
    state.presetEdit = null;
    await renderPresetsList();
    $("#presetslist").scrollTop = 0;
    return;
  }
  const pc = e.target.closest("[data-pc]");
  if (pc) {
    const box = pc.closest(".pcreate");
    if (pc.dataset.pc === "cancel") { state.presetCreate = null; renderPresetsList(); return; }
    const body = { base: box.querySelector('[data-f="base"]').value, fields: creatorFields(box) };
    const out = box.querySelector(".pctestbox");
    pc.disabled = true;
    try {
      if (pc.dataset.pc === "test") {
        out.innerHTML = `<div class="pctest">${L("Convirtiendo 5 s con HandBrake…", "Converting 5 s with HandBrake…")}</div>`;
        const r = await fetch("/api/presets/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const d = await r.json().catch(() => ({}));
        const lineas = d.ok
          ? [L(`✓ HandBrake acepta el perfil en ${localName("este servidor", "this server")}.`, `✓ HandBrake accepts the profile on ${localName("este servidor", "this server")}.`),
             `${L("Vídeo", "Video")}: ${d.video || "?"}`,
             `${L("Audio", "Audio")} (${L("de", "from")} spa ac3 5.1 + eng aac): ${(d.audio || []).join(", ") || "—"}`,
             `${L("Subtítulos", "Subtitles")} (${L("de", "from")} spa): ${(d.subs || []).join(", ") || "—"}`]
          : [`✗ ${d.detail || L("No se pudo probar", "Could not test")}`];
        out.innerHTML = `<div class="pctest ${d.ok ? "ok" : "bad"}">${esc(lineas.join("\n"))}</div>` +
          (d.log ? `<details><summary class="dim small">${L("Log de HandBrake", "HandBrake log")}</summary><pre>${esc(d.log)}</pre></details>` : "");
        return;
      }
      const editando = !!(state.presetCreate && state.presetCreate.mode === "edit");
      const antes = editando ? state.presetCreate.base : null;
      const r = await fetch(editando ? "/api/presets/update" : "/api/presets/create", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(editando ? { full: body.base, fields: body.fields } : body),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { out.innerHTML = `<div class="pctest bad">✗ ${esc(d.detail || L("No se pudo guardar", "Could not save"))}</div>`; return; }
      state.presetCreate = null;
      if (editando) {
        toast(d.replaced ? L(`Perfil actualizado: ${d.full}`, `Profile updated: ${d.full}`)
                         : L(`Perfil creado: ${d.full}`, `Profile created: ${d.full}`), "ok");
        if (state.preset === antes) state.preset = d.full;
        state.presetAsk = d.samples > 0 ? { full: d.full, samples: d.samples } : null;
      } else {
        toast(L(`Perfil creado: ${d.full}`, `Profile created: ${d.full}`), "ok");
      }
      await loadPresets();
      await renderPresetsList();
      fillPendingPresets();
      if (state.view === "pending") loadPending();
      if (state.view === "settings") renderSettings();
    } finally {
      pc.disabled = false;
    }
    return;
  }
  if (e.target.closest("[data-stats-keep]")) {
    state.presetAsk = null;
    renderPresetsList();
    return;
  }
  const st = e.target.closest("[data-stats-clear]");
  if (st) {
    st.disabled = true;
    const r = await fetch("/api/presets/stats/clear", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ full: st.dataset.statsClear }),
    });
    const d = await r.json().catch(() => ({}));
    st.disabled = false;
    if (!r.ok) { toast(d.detail || L("No se pudo borrar", "Could not delete"), "bad"); return; }
    state.presetAsk = null;
    toast(L(`${d.deleted} muestras borradas: las estimaciones de ese perfil se calcularán de nuevo.`,
            `${d.deleted} samples deleted: that profile's estimates will be recalculated.`), "ok");
    renderPresetsList();
    if (state.view === "settings") renderSettings();
    if (state.view === "pending") loadPending();
    return;
  }
  const ed = e.target.closest("[data-edit]");
  if (ed) {
    state.presetEdit = state.presetEdit === ed.dataset.edit ? null : ed.dataset.edit;
    renderPresetsList();
    return;
  }
  const ep = e.target.closest("[data-editprofile]");
  if (ep) {
    state.presetCreate = { base: ep.dataset.editprofile, name: "", mode: "edit" };
    state.presetEdit = null;
    await renderPresetsList();
    const lista = $("#presetslist");
    if (lista) lista.scrollTop = 0;
    const form = $("#presetslist .pcreate");
    if (form && form.scrollIntoView) form.scrollIntoView({ block: "start" });
    return;
  }
  if (e.target.closest("[data-cancel]")) {
    state.presetEdit = null;
    renderPresetsList();
    return;
  }
  const sv = e.target.closest("[data-save]");
  if (!sv) return;
  const box = sv.closest(".pledit");
  if (!box) return;
  const body = { full: sv.dataset.save };
  const qEl = box.querySelector("[data-quality]");
  const sEl = box.querySelector("[data-speed]");
  const nEl = box.querySelector("[data-name]");
  if (qEl) {
    // vacío no puede convertirse en 0 (CRF 0 es pérdida cero): se corta aquí
    const raw = String(qEl.value || "").trim().replace(",", ".");
    const q = Number(raw);
    const lo = qEl.getAttribute("min") != null ? Number(qEl.getAttribute("min")) : 0;
    const hi = qEl.getAttribute("max") != null ? Number(qEl.getAttribute("max")) : 63;
    if (!raw || !Number.isFinite(q)) {
      toast(L("Escribe la calidad (CRF): un número.", "Enter the quality (CRF): a number."), "bad");
      return;
    }
    if (q < lo || q > hi) {
      toast(L(`La calidad va de ${lo} a ${hi} con este codificador.`,
              `Quality goes from ${lo} to ${hi} with this encoder.`), "bad");
      return;
    }
    body.quality = q;
  }
  if (sEl) body.speed = String(sEl.value || "").trim();
  if (nEl) body.name = nEl.value.trim();
  sv.disabled = true;
  const r = await fetch("/api/presets/edit", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({}));
  sv.disabled = false;
  if (!r.ok) { toast(d.detail || L("No se pudo guardar", "Could not save"), "bad"); return; }
  state.presetEdit = null;
  // si el perfil ya tenía medidas, son de antes del cambio: se pregunta
  state.presetAsk = d.samples > 0 ? { full: d.full, samples: d.samples } : null;
  toast(L(`Perfil guardado: ${d.full}`, `Profile saved: ${d.full}`), "ok");
  await loadPresets();                    // todos los selectores, no solo este
  await renderPresetsList();
  fillPendingPresets();
  if (state.view === "pending") loadPending();
  if (state.view === "settings") renderSettings();
});

$("#tunebox").addEventListener("click", async (e) => {
  const c = e.target.closest("[data-tunecancel]");
  if (c) {
    if (!await askConfirm(L("¿Cancelar el afinado en marcha?", "Cancel the tuning in progress?"))) return;
    const r = await fetch(`/api/tunes/${c.dataset.tunecancel}`, { method: "DELETE" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) toast(d.detail || L("No se pudo cancelar", "Could not cancel"), "bad");
    renderTuneBox();
    return;
  }
  const h = e.target.closest("[data-tunehide]");
  if (h) {
    const id = Number(h.dataset.tunehide);
    const hid = Array.isArray(state.tuneHideIds) ? state.tuneHideIds : [];
    if (!hid.includes(id)) hid.push(id);
    state.tuneHideIds = hid;
    renderTuneBox();
  }
});

// Perfiles es una pestaña más: openPresets(true) pinta la lista y el afinado
// cuando se entra en ella (desde setView) o se pide desde otro sitio.
const presetsShown = () => state.view === "presets";

function openPresets(on) {
  if (!on) return;
  if (!presetsShown()) { setView("presets"); return; }   // setView vuelve aquí
  state.creatorOpts = null;              // las máquinas (y sus codificadores) pueden haber cambiado
  renderPresetsList();
  renderTuneBox();
  if (!state.tuneTimer) state.tuneTimer = setInterval(() => {
    if (presetsShown()) renderTuneBox();
  }, 2000);
}

$("#presetsbtn").addEventListener("click", () => setView("presets", true));
$("#videoclose").addEventListener("click", closeVideo);
$("#videomodal").addEventListener("click", (e) => {
  if (e.target.id === "videomodal") closeVideo();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#videomodal").hidden) closeVideo();
});

async function importPresetFiles(files) {
  const all = [...(files || [])].filter(Boolean);
  const list = all.filter((f) => /\.json$/i.test(f.name || ""));
  if (!list.length) {
    if (all.length) toast(L("Suelta un fichero presets.json", "Drop a presets.json file"), "bad");
    return;
  }
  const dz = $("#presetsdrop");
  let added = 0, updated = 0, skipped = 0, total = 0;
  const motivos = [];
  const errs = [];
  dz.classList.add("busy");
  try {
    for (const f of list) {
      const text = await f.text();
      const r = await fetch("/api/presets/import", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data: text }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { errs.push(`${f.name}: ${d.detail || L("no se pudo importar", "could not import")}`); continue; }
      added += d.added || 0;
      updated += d.updated || 0;
      skipped += (d.skipped || []).length;
      total = d.total || total;
      (d.skipped || []).forEach((s) => motivos.push(typeof s === "string" ? s : (s.name || s.error || JSON.stringify(s))));
    }
  } finally {
    dz.classList.remove("busy");
  }
  if (errs.length) toast(errs[0], "bad", 8000);
  else if (!added && !updated) {
    // antes no salía nada: parecía que el fichero no se había leído
    toast(skipped
      ? L(`No se importó ningún perfil: ${skipped} omitido(s) — ${motivos.slice(0, 3).join(" · ")}`,
          `No profile was imported: ${skipped} skipped — ${motivos.slice(0, 3).join(" · ")}`)
      : L("No se importó ningún perfil", "No profile was imported"), "bad", 10000);
  }
  if (added || updated) {
    const partes = L([`${added} nuevo(s)`, `${updated} actualizado(s)`], [`${added} new`, `${updated} updated`]);
    if (skipped) partes.push(L(`${skipped} omitido(s): ${motivos.slice(0, 2).join(" · ")}`, `${skipped} skipped: ${motivos.slice(0, 2).join(" · ")}`));
    toast(L(`Perfiles importados: ${partes.join(" · ")} · ${total} en total · están en Perfiles → Importados`,
            `Profiles imported: ${partes.join(" · ")} · ${total} total · they live under Profiles → Importados`), "ok");
  }
  await loadPresets();
  await renderPresetsList();
  fillPendingPresets();                    // que salga ya en el selector de Pendientes
  if (state.view === "pending") loadPending();
}

$("#presetsfile").addEventListener("change", async (e) => {
  await importPresetFiles(e.target.files);
  e.target.value = "";
});

/* arrastrar y soltar un presets.json: en el panel o en cualquier parte */
function markDrop(on) {
  const dz = $("#presetsdrop");
  if (dz) dz.classList.toggle("hover", on);
}
["dragenter", "dragover"].forEach((ev) => document.addEventListener(ev, (e) => {
  if (![...(e.dataTransfer?.types || [])].includes("Files")) return;
  e.preventDefault();
  if (!presetsShown()) return;
  markDrop(true);
}));
["dragleave", "dragend"].forEach((ev) => document.addEventListener(ev, () => markDrop(false)));
document.addEventListener("drop", async (e) => {
  const files = e.dataTransfer && e.dataTransfer.files;
  if (!files || !files.length) return;
  e.preventDefault();                       // que el navegador no abra el fichero
  markDrop(false);
  if (!presetsShown()) setView("presets");
  await importPresetFiles(files);
});

$("#presetsclear").addEventListener("click", async () => {
  if (!await askConfirm(L("¿Quitar todos los perfiles importados? Los de la GUI no se tocan.", "Remove every imported profile? The GUI ones are untouched."))) return;
  const r = await fetch("/api/presets/import/clear", { method: "POST" });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudieron quitar", "Could not remove them"), "bad", 10000); return; }
  await loadPresets();
  fillPendingPresets();
  await renderPresetsList();
  if (state.view === "pending") loadPending();
  if (state.view === "settings") renderSettings();
  toast(L("Perfiles importados eliminados", "Imported profiles removed"), "ok");
});

/* ---------------- init ---------------- */
function libFromParams(p) {
  return {
    path: p.get("p") || "",
    codecs: new Set((p.get("c") || "").split(",").filter(Boolean)),
    recursive: p.get("r") === "1",
    q: p.get("q") || "",
    sort: p.get("s") || "name",
    order: p.get("o") === "desc" ? "desc" : "asc",
    hideConvertedLib: p.get("h") === "1",
  };
}
function pendingFromParams(p) {
  return {
    // los valores por defecto no viajan en la URL: si faltan, son estos
    scope: ["pending", "all", "other"].includes(p.get("ps")) ? p.get("ps") : "pending",
    target: ["av1", "hevc"].includes(p.get("pt")) ? p.get("pt") : "av1",
    preset: p.get("pp") || null,
    worker: p.get("pw") || "",
    hideConvertedPending: p.get("ph") === null
      ? localStorage.getItem("hideConvertedPending") !== "0"
      : p.get("ph") !== "0",
  };
}
/* ---------- Novedades al actualizar ----------
   Al cambiar de versión se enseña un cartel con lo importante de cada versión
   nueva, una página por versión (de la más antigua a la más nueva). Lo visto
   se apunta en el servidor para no repetirlo; la versión del pie abre todas. */
const NEWS = { list: [], i: 0, mark: [] };
const NEWS_CHANGELOG = "https://github.com/SamuelJimenezCampillo/codec-forge/blob/main/CHANGELOG.md";

function newsDate(d) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(d || "");
  if (!m) return d || "";
  const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return dt.toLocaleDateString(LANG === "en" ? "en-GB" : "es-ES",
    { day: "numeric", month: "short", year: "numeric" });
}

function newsInline(s) {
  return esc(s).replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
}

function newsSummary(md) {
  // sin resumen escrito: solo el título en negrita de cada viñeta
  return newsItems(md, true);
}

function newsItems(md, soloTitulos) {
  const items = [];
  for (const raw of String(md || "").split(/\r?\n/)) {
    const line = raw.replace(/\s+$/, "");
    if (!line.trim()) continue;
    const m = line.match(/^(\s*)[-*]\s+(.*)$/);
    if (m) {
      if (!items.length || m[1].length < 2) items.push({ text: m[2], subs: [] });
      else items[items.length - 1].subs.push(m[2]);
    } else if (items.length) {
      const cur = items[items.length - 1];
      if (cur.subs.length) cur.subs[cur.subs.length - 1] += " " + line.trim();
      else cur.text += " " + line.trim();
    } else {
      items.push({ text: line.trim(), subs: [] });
    }
  }
  if (soloTitulos) {
    return items.map((it) => {
      const m = /^\*\*([^*]+)\*\*/.exec(it.text);
      return `<li>${m ? `<b>${esc(m[1])}</b>` : newsInline(it.text)}</li>`;
    }).join("");
  }
  return items.map((it) => `<li>${newsInline(it.text)}` + (it.subs.length
    ? `<ul>${it.subs.map((s) => `<li>${newsInline(s)}</li>`).join("")}</ul>` : "") + "</li>").join("");
}

function newsRender() {
  const r = NEWS.list[NEWS.i];
  if (!r) return;
  const varias = NEWS.list.length > 1;
  $("#newsvers").hidden = !varias;
  $("#newsvers").innerHTML = NEWS.list.map((x, k) =>
    `<button type="button" class="newsver${k === NEWS.i ? " on" : ""}" data-k="${k}" ` +
    `role="tab" aria-selected="${k === NEWS.i}">v${esc(x.version)}</button>`).join("");
  // con una sola versión no hay pestañas: la cabecera lleva la etiqueta
  const etiqueta = varias ? "" : `<span class="newsver on">v${esc(r.version)}</span>`;
  const resumen = r.summary ? newsItems(r.summary) : newsSummary(r.body);
  $("#newsbody").innerHTML = `<div class="newsh">${etiqueta}` +
    `<span class="dim small">${esc(newsDate(r.date))}</span></div><ul class="newslist">${resumen}</ul>`;
  $("#newsstep").textContent = L(`${NEWS.i + 1} de ${NEWS.list.length}`,
    `${NEWS.i + 1} of ${NEWS.list.length}`);
  $("#newsprev").hidden = NEWS.i === 0;
  const last = NEWS.i === NEWS.list.length - 1;
  $("#newsnext").textContent = last ? (NEWS.mark.length ? L("Entendido", "Got it") : L("Cerrar", "Close"))
    : L("Siguiente", "Next");
  $("#newsbody").scrollTop = 0;
}

function openNews(list, mark) {
  if (!list || !list.length) return false;
  NEWS.mark = mark ? list.map((r) => r.version) : [];
  // al actualizar, de la versión más antigua a la más nueva; al consultar
  // desde el pie, de la más nueva a la más vieja
  NEWS.list = mark ? list.slice().reverse() : list.slice();
  NEWS.i = 0;
  $("#newstitle").textContent = L("Novedades de Codec Forge", "What's new in Codec Forge");
  $("#newsprev").textContent = L("Anterior", "Back");
  $("#newscl").textContent = L("Ver el changelog completo", "See the full changelog") + " ↗";
  $("#newscl").href = NEWS_CHANGELOG;
  const modal = $("#newsmodal");
  modal.hidden = false;
  newsRender();
  const box = modal.querySelector(".newsbox");
  if (box && box.focus) box.focus();
  return true;
}

function newsMarkSeen() {
  const vers = NEWS.mark.slice();
  NEWS.mark = [];
  if (!vers.length) return;
  fetch("/api/whats-new/seen", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ versions: vers }), keepalive: true,
  }).catch(() => {});
}

function closeNews(mark) {
  const modal = $("#newsmodal");
  if (modal.hidden) return;
  modal.hidden = true;
  if (mark) newsMarkSeen(); else NEWS.mark = [];
}

async function checkWhatsNew() {
  try {
    const r = await fetch("/api/whats-new");
    if (!r.ok) return;
    const d = await r.json();
    if (d.releases && d.releases.length) openNews(d.releases, true);
  } catch (e) { /* las novedades nunca deben estorbar al arrancar */ }
}

async function showAllNews() {
  try {
    const r = await fetch("/api/whats-new?all=1");
    const d = await r.json();
    if (!openNews(d.releases || [], false)) toast(L("No hay novedades que enseñar.", "Nothing to show yet."));
  } catch (e) { toast(L("No se pudieron cargar las novedades.", "Could not load the release notes."), "bad"); }
}

$("#newsclose").onclick = () => closeNews(false);
$("#newsnext").onclick = () => {
  if (NEWS.i < NEWS.list.length - 1) { NEWS.i += 1; newsRender(); }
  else closeNews(true);
};
$("#newsprev").onclick = () => { if (NEWS.i > 0) { NEWS.i -= 1; newsRender(); } };
$("#newsvers").onclick = (ev) => {
  const b = ev.target.closest("[data-k]");
  if (b) { NEWS.i = Number(b.dataset.k); newsRender(); }
};
$("#newsmodal").onclick = (ev) => { if (ev.target === ev.currentTarget) closeNews(false); };
$("#appversion").onclick = showAllNews;
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("#newsmodal").hidden) closeNews(false);
});

(async function init() {
  const p = new URLSearchParams(location.search);
  const lib0 = libFromParams(p);
  state.path = lib0.path;
  state.codecs = lib0.codecs;
  state.recursive = lib0.recursive;
  state.q = lib0.q;
  state.sort = lib0.sort;
  state.order = lib0.order;
  state.hideConvertedLib = lib0.hideConvertedLib;
  const pen0 = pendingFromParams(p);
  state.pendingScope = pen0.scope;
  state.pendingTarget = pen0.target;
  state.pendingPreset = pen0.preset;
  state.pendingWorker = pen0.worker;
  state.hideConvertedPending = pen0.hideConvertedPending;
  if (p.get("jf")) state.jobFilter = p.get("jf");
  state.testFilter = testFilterKey(p.get("tf"));
  state.jobQ = $("#jobsearch").value = p.get("jq") || "";
  state.testQ = $("#testsearch").value = p.get("tq") || "";
  const buscador0 = $("#search");
  if (buscador0 && state.q) buscador0.value = state.q;
  _libFilterSeen = libFilterKey();
  await loadSettings();
  applyTheme(state.settings.theme);
  applyI18n();
  moveTabIndicator(true);
  // la vista desde el principio (si no, se ve un parpadeo de la Biblioteca)
  const v0 = ["home", "lib", "queue", "tests", "pending", "presets", "settings"].includes(p.get("v")) ? p.get("v") : "home";
  setView(v0);
  await loadPresets();
  await loadWorkers();
  renderSelbar();
  pollScan();
  pollJobs();
  checkWhatsNew();
})();

/* Atrás/Adelante del navegador: reconstruir vista y carpeta desde la URL
   sin recargar la página. syncUrl() ya refleja cada estado con el que el
   usuario navega (carpeta o pestaña); los refrescos usan replaceState. */
window.addEventListener("popstate", () => {
  const p = new URLSearchParams(location.search);
  const view = ["home", "pending", "queue", "tests", "presets", "settings"].includes(p.get("v"))
    ? p.get("v") : "lib";
  const lib = libFromParams(p);
  const pen = pendingFromParams(p);
  const penChanged = state.pendingScope !== pen.scope || state.pendingTarget !== pen.target
    || state.pendingPreset !== pen.preset || state.pendingWorker !== pen.worker
    || state.hideConvertedPending !== pen.hideConvertedPending;
  const jf = p.get("jf") || "";
  const libChanged = libFilterKey() !== [lib.path, lib.recursive ? "1" : "0", lib.q,
    lib.sort, lib.order, lib.hideConvertedLib ? "1" : "0",
    [...lib.codecs].sort().join(",")].join("|");
  if (libChanged) {
    state.path = lib.path;
    state.codecs = lib.codecs;
    state.recursive = lib.recursive;
    state.q = lib.q;
    state.sort = lib.sort;
    state.order = lib.order;
    state.hideConvertedLib = lib.hideConvertedLib;
    state.offset = 0;
    _libFilterSeen = libFilterKey();
    const buscador = $("#search");
    if (buscador && buscador.value !== state.q) buscador.value = state.q;
    clearTimeout(searchTimer);
  }
  state.pendingScope = pen.scope;
  state.pendingTarget = pen.target;
  state.pendingPreset = pen.preset;
  state.pendingWorker = pen.worker;
  state.hideConvertedPending = pen.hideConvertedPending;
  const tselPend = $("#targetsel");
  if (tselPend && tselPend.value !== state.pendingTarget) tselPend.value = state.pendingTarget;
  const jq = p.get("jq") || "";
  if (state.jobFilter !== jf || (view === "queue" && state.jobQ !== jq)) {
    state.jobFilter = jf;
    if (view === "queue") state.jobQ = $("#jobsearch").value = jq;
    state.jobLimit = JOB_PAGE;
    if (view === "queue") pollJobs();
  }
  if (view === "tests") setTestFilter(p.get("tf"), p.get("tq") || "");
  // Pendientes recarga si cambia la carpeta o cualquiera de sus filtros
  if (libChanged || (view === "pending" && penChanged)) {
    if (view === "lib") load();
    else if (view === "pending") { updateScopeLabels(); loadPending(); }
  }
  if (state.view !== view) setView(view);
});

/* ---------- campos numéricos fuera de rango: se dice al salir del campo ---------- */
// En Ajustes el valor se ajusta a su límite y se explica al lado (y al
// guardar, el servidor confirma en el aviso qué ajustó). En los formularios
// de perfil NO se toca el valor: solo se marca, y Guardar lo rechaza con su
// rango; recortar ahí convertía un 220 tecleado por error en un CRF 63
// guardado sin que nadie lo pidiera.
// SSIM (0–1) siempre como porcentaje: 0.9832 → «98,32 %». Con dec = null,
// sin ceros de sobra (umbrales y márgenes: 0.95 → «95 %», 0.005 → «0,5 %»).
function fmtSsim(v, dec = 2) {
  const n = Number(v);
  if (v == null || !Number.isFinite(n)) return "—";
  const txt = dec == null ? String(Math.round(n * 100 * 1000) / 1000) : (n * 100).toFixed(dec);
  return LANG === "en" ? `${txt}%` : `${txt.replace(".", ",")} %`;
}

// «Calidad visual» (el SSIM) bien visible y con color: verde desde el 98 %
// (no se nota), ámbar entre el 95 y el 98 % (pérdida fina), rojo por debajo
function qualityBadge(v, tip) {
  const n = Number(v);
  const nivel = n >= 0.98 ? "ok" : n >= 0.95 ? "mid" : "bad";
  return `<span class="qbadge ${nivel} tipper tip-up" data-tip="${esc(tip)}">`
    + `<span class="qlabel">${L("Calidad visual", "Visual quality")}</span> <b>${fmtSsim(v)}</b></span>`;
}

// para los campos: se escribe en % y se guarda de 0 a 1
function ssimToPct(v) {
  return Math.round(Number(v) * 100 * 1000) / 1000;
}

function pctToSsim(el, def) {
  const raw = el && String(el.value).trim().replace(",", ".");
  if (!raw) return def;
  const n = Number(raw);
  return Number.isFinite(n) ? Math.round(n * 1000) / 100000 : def;
}

function fmtNum(n) {
  return String(n).replace(".", LANG === "en" ? "." : ",");
}

document.addEventListener("click", async (e) => {
  const card = e.target.closest && e.target.closest("[data-theme-pick]");
  if (!card) return;
  const theme = card.dataset.themePick;
  applyTheme(theme);
  document.querySelectorAll("[data-theme-pick]").forEach((c) => c.classList.toggle("on", c === card));
  const h = $("#settheme");
  if (h) h.value = theme;
  if (state.settings) state.settings.theme = theme;
  const r = await fetch("/api/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values: { theme } }),
  }).catch(() => null);
  if (!r || !r.ok) toast(L("No se pudo guardar el tema", "Could not save the theme"), "bad");
});

document.addEventListener("change", (e) => {
  const el0 = e.target;
  if (el0 && (el0.id === "setssimauto" || el0.id === "setautoreplace")) {
    const ssim = $("#setssimauto"), ar = $("#setautoreplace"), val = $("#setautoreplacessim");
    if (ssim && ar) {
      if (!ssim.checked) ar.checked = false;
      ar.disabled = !ssim.checked;
      if (val) val.disabled = !ssim.checked || !ar.checked;
    }
    return;
  }
  const el = e.target;
  if (!(el instanceof HTMLInputElement) || el.type !== "number" || el.disabled) return;
  const soloAvisar = !!el.closest("#view-presets");
  const raw = String(el.value).trim();
  let hint = el.nextElementSibling && el.nextElementSibling.classList.contains("rangehint")
    ? el.nextElementSibling : null;
  const v = Number(raw.replace(",", "."));
  const min = el.min !== "" ? Number(el.min) : null;
  const max = el.max !== "" ? Number(el.max) : null;
  let msg = "";
  if (raw === "") {
    el.classList.remove("invalid");
  } else if (!Number.isFinite(v)) {
    msg = L("No es un número", "Not a number");
    if (!soloAvisar) el.value = el.defaultValue;
  } else if (max != null && v > max) {
    msg = soloAvisar
      ? L(`Fuera de rango: el máximo es ${fmtNum(max)}`, `Out of range: the maximum is ${fmtNum(max)}`)
      : L(`El máximo es ${fmtNum(max)}: se queda en ${fmtNum(max)}`, `The maximum is ${fmtNum(max)}: set to ${fmtNum(max)}`);
    if (!soloAvisar) el.value = max;
  } else if (min != null && v < min) {
    msg = soloAvisar
      ? L(`Fuera de rango: el mínimo es ${fmtNum(min)}`, `Out of range: the minimum is ${fmtNum(min)}`)
      : L(`El mínimo es ${fmtNum(min)}: se queda en ${fmtNum(min)}`, `The minimum is ${fmtNum(min)}: set to ${fmtNum(min)}`);
    if (!soloAvisar) el.value = min;
  }
  el.classList.toggle("invalid", !!msg);
  if (!msg) { if (hint) hint.remove(); return; }
  if (!hint) {
    hint = document.createElement("span");
    hint.className = "rangehint";
    el.insertAdjacentElement("afterend", hint);
  }
  hint.textContent = msg;
  clearTimeout(hint._t);
  if (!soloAvisar) hint._t = setTimeout(() => { hint.remove(); el.classList.remove("invalid"); }, 6000);
}, true);

/* ---------- Ajustes: quitar una clave o token guardado ---------- */
// el servidor admitía borrarlos, pero la web no tenía cómo pedirlo: una vez
// puesto un token de Telegram, Plex, Emby o Jellyfin no había forma de quitarlo
document.addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("[data-clearsecret]");
  if (!b) return;
  if (!await askConfirm(L("¿Quitar el valor guardado? Lo que dependa de él dejará de funcionar hasta que pongas otro.",
                 "Remove the saved value? Whatever depends on it stops working until you set another."))) return;
  const r = await fetch("/api/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values: { [b.dataset.clearsecret]: "__clear__" } }),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) { toast(d.detail || L("No se pudo quitar", "Could not remove"), "bad"); return; }
  state.settings = d.settings || state.settings;
  renderSettings();
  toast(L("Quitado", "Removed"), "ok");
});

/* ---------- cancelar la prueba de velocidad ---------- */
document.addEventListener("click", async (e) => {
  const b = e.target.closest && e.target.closest("[data-benchcancel]");
  if (!b) return;
  b.disabled = true;
  const r = await fetch("/api/benchmark/cancel", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ worker: b.dataset.benchcancel }),
  });
  const d = await r.json().catch(() => ({}));
  toast(r.ok ? L(`Prueba cancelada (${(d.canceled || []).length})`, `Test cancelled (${(d.canceled || []).length})`)
             : L("No se pudo cancelar la prueba", "Could not cancel the test"), r.ok ? "ok" : "bad");
});

/* ---------------- Inicio: lo que llevas conseguido ---------------- */
function numES(x) {
  return String(x).replace(".", ",");
}

function horaLocal(ts) {
  return new Date(ts * 1000).toLocaleTimeString(LANG === "en" ? "en-GB" : "es-ES",
    { hour: "2-digit", minute: "2-digit" });
}

function cuandoAcaba(ts) {
  const d = new Date(ts * 1000);
  const hoy = new Date();
  const man = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() + 1);
  const mm = d.toDateString() === hoy.toDateString() ? ""
    : (d.toDateString() === man.toDateString() ? L("mañana", "tomorrow") + " " : d.toLocaleDateString(LANG === "en" ? "en-GB" : "es-ES", { weekday: "short" }) + " ");
  return mm ? `${mm}${horaLocal(ts)}` : `${L("las", "at")} ${horaLocal(ts)}`;
}

async function loadHome() {
  clearTimeout(loadHome._t);
  try {
    // el resumen es lo que importa: si falla la lista de máquinas, se pinta igual
    const [r, rw] = await Promise.allSettled([fetch("/api/summary"), fetch("/api/workers")]);
    if (r.status !== "fulfilled" || !r.value.ok) {
      throw new Error(r.status === "fulfilled" ? "HTTP " + r.value.status : r.reason);
    }
    const d = await r.value.json();
    if (rw.status === "fulfilled" && rw.value.ok) d._reg = ((await rw.value.json()) || {}).workers || [];
    renderHome(d);
    loadMissing();
  } catch (e) {
    $("#homegrid").innerHTML = `<div class="statcard"><div class="statsub">${esc(L("No se pudo cargar el resumen: ", "Could not load the summary: ") + (e && e.message ? e.message : e))}</div></div>`;
  } finally {
    // pase lo que pase, se vuelve a intentar (un fallo puntual no congela Inicio)
    if (state.view === "home") loadHome._t = setTimeout(loadHome, state.homeRunning ? 5000 : 10000);
  }
}

function renderHome(d) {
  const t = d.totals || {};
  const q = d.queue || {};
  const pct = t.reduction_pct;
  const tarjetas = [];

  tarjetas.push(`<div class="statcard accent">
    <div class="statlabel">${esc(L("Espacio liberado", "Space freed"))}</div>
    <div class="statvalue">${t.jobs ? fmtSize(t.saved_bytes || 0) : "—"}</div>
    <div class="statsub">${t.jobs
      ? esc(L(`de ${fmtSize(t.in_bytes)} a ${fmtSize(t.out_bytes)}`, `from ${fmtSize(t.in_bytes)} to ${fmtSize(t.out_bytes)}`))
        + (pct != null ? ` · <b>${numES(pct)} %</b> ${esc(L("menos", "less"))}` : "")
      : esc(L("Aún no hay conversiones terminadas.", "No finished conversions yet."))}</div>
  </div>`);

  tarjetas.push(`<div class="statcard">
    <div class="statlabel">${esc(L("Conversiones terminadas", "Finished conversions"))}</div>
    <div class="statvalue">${t.jobs || 0}</div>
    <div class="statsub">${t.ssim_n
      ? esc(L(`SSIM medio ${numES(t.ssim_avg)} (${t.ssim_n} medidas)`, `Average SSIM ${numES(t.ssim_avg)} (${t.ssim_n} measured)`))
      : esc(L("Sin medidas de calidad todavía", "No quality measurements yet"))}</div>
  </div>`);

  tarjetas.push(`<div class="statcard">
    <div class="statlabel">${esc(L("Tiempo de conversión", "Conversion time"))}</div>
    <div class="statvalue">${t.seconds ? esc(fmtDur(t.seconds)) : "—"}</div>
    <div class="statsub">${t.cost != null
      ? esc(L(`≈ ${fmtEur(t.cost)} de electricidad`, `≈ ${fmtEur(t.cost)} of electricity`))
      : esc(L("Pon el precio del kWh y los vatios en Ajustes para ver el coste", "Set the kWh price and watts in Settings to see the cost"))}</div>
  </div>`);

  const hayCola = !!(q.running || q.queued);
  let restante = "—";
  let subCola = esc(L("La cola está vacía", "The queue is empty"));
  if (hayCola) {
    const partes = [];
    if (q.paused) partes.push(L(`${q.paused} en pausa`, `${q.paused} paused`));
    if (q.running) partes.push(L(`${q.running} convirtiendo`, `${q.running} running`));
    if (q.queued) partes.push(L(`${q.queued} en cola`, `${q.queued} queued`));
    subCola = esc(partes.join(" · "));
    if (q.eta_seconds != null) {
      restante = esc(fmtDur(q.eta_seconds));
      subCola += " · " + esc(L("termina ", "ends ") + cuandoAcaba(q.finish_at));
      if (q.sin_estimar) subCola += " · " + esc(L(`${q.sin_estimar} sin estimar`, `${q.sin_estimar} not estimated`));
    } else if (q.sin_estimar) {
      subCola += " · " + esc(L(`${q.sin_estimar} sin estimar`, `${q.sin_estimar} not estimated`));
    }
  }
  tarjetas.push(`<div class="statcard">
    <div class="statlabel">${esc(L("Queda en la cola", "Left in the queue"))}</div>
    <div class="statvalue">${restante}</div>
    <div class="statsub">${subCola}</div>
  </div>`);

  $("#homegrid").innerHTML = tarjetas.join("");

  // el registro de máquinas de verdad (con su conexión), cruzado con la cola
  const porNombre = {};
  (d.workers || []).forEach((m) => { porNombre[m.worker] = m; });
  const reg = d._reg || [];
  const maquinas = reg.length
    ? reg.map((w) => Object.assign({ remaining: 0, running: 0, queued: 0, sin_estimar: 0 },
        porNombre[w.name] || {}, { worker: w.name, label: w.label, online: w.online, slots: w.slots }))
    : (d.workers || []);
  $("#homemachines").innerHTML = maquinas.map((m) => {
    const nombre = m.label && m.label !== m.worker ? `${m.label} (${m.worker})`
      : (m.worker === "local" ? L("este servidor", "this server") : m.worker);
    const pausada = m.running && m.paused >= m.running;
    const estado = m.online === false ? L("sin conexión", "offline")
      : (pausada ? L("en pausa", "paused")
        : (m.running ? L("convirtiendo", "converting")
          : (m.queued ? L("en espera", "waiting") : L("parada", "idle"))));
    const cls = m.online === false ? "bad" : (pausada ? "mid" : (m.running ? "ok" : (m.queued ? "mid" : "")));
    const extra = [];
    if (m.running) extra.push(L(`${m.running} en marcha`, `${m.running} running`));
    if (m.paused) extra.push(L(`${m.paused} en pausa`, `${m.paused} paused`));
    if (m.queued) extra.push(L(`${m.queued} en cola`, `${m.queued} queued`));
    if (m.remaining) extra.push(L(`quedan ${fmtDur(m.remaining)}`, `${fmtDur(m.remaining)} left`));
    return `<div class="machinerow">
      <span class="mname">${esc(nombre)}</span>
      <span class="tag ${cls}">${esc(estado)}</span>
      <span class="dim small">${esc(L(`${m.slots} a la vez`, `${m.slots} at a time`))}${extra.length ? " · " + esc(extra.join(" · ")) : ""}</span>
    </div>`;
  }).join("") || `<div class="dim small">${esc(L("Sin máquinas configuradas.", "No machines configured."))}</div>`;

  const enCurso = d.running || [];
  const enPausa = enCurso.filter((j) => j.paused);
  // aviso visible arriba del todo: si algo se está convirtiendo, se ve al entrar
  const live = $("#homelive");
  state.homeRunning = enCurso.length;
  if (live) {
    live.hidden = !enCurso.length;
    if (enCurso.length) {
      const trozos = enCurso.slice(0, 3).map((j) => `${j.name || ""} · ${numES(j.progress)} %`);
      const mas = enCurso.length > 3 ? L(` y ${enCurso.length - 3} más`, ` and ${enCurso.length - 3} more`) : "";
      const motivos = enPausa.slice(0, 2).map((j) => `⏸ ${j.name || ""}: ${tmsg(j.paused_text || L("pausa", "paused"))}`).join("  ·  ");
      live.innerHTML = `<div class="livehead"><span class="livedot${enPausa.length ? " pausa" : ""}"></span>${esc(L(`Convirtiendo ahora (${enCurso.length})`, `Converting now (${enCurso.length})`))}${enPausa.length ? esc(" · " + L(`${enPausa.length} en pausa`, `${enPausa.length} paused`)) : ""}${q.finish_at ? esc(" · " + L("termina ", "ends ") + cuandoAcaba(q.finish_at)) : ""}</div>`
        + `<div class="livesub">${esc(trozos.join("  ·  ") + mas)}</div>`
        + (enPausa.length ? `<div class="livesub livepaused">${esc(motivos + (enPausa.length > 2 ? L(` y ${enPausa.length - 2} más`, ` and ${enPausa.length - 2} more`) : ""))}</div>` : "");
    }
  }
  $("#homenow").innerHTML = enCurso.length ? enCurso.map((j) => `
    <div class="nowrow${j.paused ? " paused" : ""}">
      <div class="nowhead">
        <span class="nowname">${esc(j.name || "")}</span>
        <span class="dim small">${esc(j.worker === "local" ? L("este servidor", "this server") : j.worker)}</span>
        ${j.paused ? `<span class="tag mid">${esc(L("en pausa", "paused"))}</span>` : ""}
        <span class="nowpct">${numES(j.progress)} %</span>
      </div>
      ${j.paused ? `<div class="nowpause">⏸ ${esc(L("En pausa", "Paused"))} — ${esc(tmsg(j.paused_text || L("pausa", "paused")))}</div>` : ""}
      <div class="bar"><div class="bar-fill" style="width:${Math.max(0, Math.min(100, j.progress))}%"></div></div>
      <div class="dim small">${esc(L("lleva ", "running for ") + fmtDur(j.elapsed || 0) + (j.eta && !j.paused ? L(" · le quedan ", " · ") + fmtDur(j.eta) : ""))}</div>
    </div>`).join("")
    : `<div class="dim small">${esc(q.queued ? L(`Nada convirtiendo ahora; ${q.queued} en cola.`, `Nothing converting now; ${q.queued} queued.`) : L("Nada convirtiendo ahora.", "Nothing converting now."))}</div>`;
}

/* ---------------- originales que ya no están donde la app los busca ---------------- */
async function loadMissing() {
  let lista;
  try {
    const r = await fetch("/api/missing");
    if (!r.ok) return;
    lista = (await r.json()).missing || [];
  } catch (e) { return; }
  const est = {
    queued: L("en cola", "queued"), paused: L("en pausa", "paused"),
    running: L("convirtiendo", "converting"), error: L("con error", "failed"),
    done: L("pendiente de medir la calidad", "quality check pending"),
  };
  const html = lista.length ? `
    <div class="missinghead">⚠ ${esc(L(`Originales que ya no están donde la app los busca (${lista.length})`, `Originals no longer where the app looks for them (${lista.length})`))}</div>
    ${lista.map((j) => `<div class="missingrow">
      <div class="missingmain">
        <b>${esc(j.name || "")}</b> <span class="dim small">· ${esc(est[j.status] || j.status || "")}</span>
        <div class="dim small">${esc(L("apunta a", "points to"))}: <code>${esc(j.path)}</code></div>
        ${(j.opciones || []).map((p) => `<div class="missingopt"><code>${esc(p)}</code>
          <button class="btn tiny" data-relink="${j.id}" data-path="${esc(p)}">${esc(L("Usar esta ruta", "Use this path"))}</button></div>`).join("")
          || `<div class="dim small">${esc(L("No encuentro el mismo fichero en otro sitio: hay que volver a elegirlo en la biblioteca.", "Can't find the same file anywhere else: pick it again in the library."))}</div>`}
      </div>
    </div>`).join("")}` : "";
  for (const id of ["#missingbar", "#homemissing"]) {
    const el = $(id);
    if (!el) continue;
    el.hidden = !lista.length;
    el.innerHTML = html;
  }
}

document.addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-relink]");
  if (!b || b.disabled) return;
  b.disabled = true;
  try {
    const r = await fetch(`/api/missing/${b.dataset.relink}/relink`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: b.dataset.path }),
    });
    if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || ("HTTP " + r.status)); }
    b.textContent = L("✓ Ruta actualizada", "✓ Path updated");
    pollJobs();
    await loadMissing();
  } catch (e) {
    b.disabled = false;
    b.textContent = L("No se pudo: ", "Failed: ") + (e.message || "");
  }
});

/* ---------------- cuánto queda de cola, en la cabecera de la Cola ---------------- */
function renderQueueEta(queue, js, sys) {
  const el = $("#queueeta");
  if (!el) return;
  const ahora = Date.now() / 1000;
  let activos = 0, enCola = 0, sinEstimar = 0, fin = 0;
  if (queue && (queue.running != null || queue.queued != null)) {
    // las cifras del servidor: la cola entera, no la página/filtro que se ve
    activos = Number(queue.running) || 0;
    enCola = Number(queue.queued) || 0;
    sinEstimar = Number(queue.sin_estimar) || 0;
    fin = queue.finish_at ? Number(queue.finish_at) : 0;
  } else {
    const slots = {};
    String((sys || {}).worker_slots || "").split(/\r?\n/).forEach((ln) => {
      const [w, n] = ln.split("=");
      if (w && w.trim()) slots[w.trim()] = Math.max(1, parseInt(n, 10) || 1);
    });
    const por = {};
    const suma = (w, s) => { w = w || "local"; por[w] = (por[w] || 0) + s; };
    (js || []).forEach((j) => {
      if (j.status === "running") {
        activos++;
        let rem = j.eta != null ? Number(j.eta) : 0;
        if (!rem && j.progress > 0 && j.started) rem = (ahora - j.started) * (100 - j.progress) / j.progress;
        suma(j.worker, Math.max(0, rem));
      } else if (j.status === "queued") {
        enCola++;
        if (j.est_seconds) suma(j.worker, Number(j.est_seconds));
        else sinEstimar++;
      }
    });
    Object.keys(por).forEach((w) => { fin = Math.max(fin, ahora + por[w] / (slots[w] || 1)); });
  }
  if (!activos && !enCola) { el.textContent = ""; return; }
  let txt = fin
    ? L(`Quedan ${fmtDur(Math.max(0, fin - ahora))} · termina ${cuandoAcaba(fin)}`,
        `${fmtDur(Math.max(0, fin - ahora))} left · ends ${cuandoAcaba(fin)}`)
    : L("Sin datos para estimar cuándo acaba la cola.", "Not enough data to estimate when the queue ends.");
  if (sinEstimar) txt += " · " + L(`${sinEstimar} sin estimar`, `${sinEstimar} not estimated`);
  el.textContent = txt;
}
