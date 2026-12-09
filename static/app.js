const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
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
  presets: [],
  preset: null,
  worker: "local",
  workers: [],
  pendingScope: "pending",
  pendingTarget: "av1",
  pendingPreset: null,
  recursive: false,
  logOpen: new Set(),
  checksOpen: new Set(),
  jobSel: new Set(),
  view: "lib",
  jobs: [],
  system: {},
};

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
  return d.toLocaleDateString("es-ES", { year: "numeric", month: "2-digit", day: "2-digit" }) +
    " " + d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
}
function fmtDur(s) {
  if (s == null) return "—";
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h) return `${h} h ${String(m).padStart(2, "0")} min`;
  if (m) return `${m} min`;
  return `${Math.round(s)} s`;
}
// los importados cuentan como propios: se agrupan en "Mis perfiles"
const presetGroup = (p) => (p.mine || p.imported ? "Mis perfiles" : (p.folder || "Otros"));

const codecClass = (c) => (c === "av1" ? "av1" : c === "h265" ? "h265" : c === "h264" ? "h264" : "other");
const codecLabel = (c, labels) => (labels && labels[c]) || (c ? c.toUpperCase() : "—");
const dotColor = (c) =>
  c === "av1" ? "var(--av1)" : c === "h265" ? "var(--h265)" : c === "h264" ? "var(--h264)" : "var(--other)";

function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast " + kind;
  t.hidden = false;
  clearTimeout(t._t);
  t._t = setTimeout(() => { t.hidden = true; }, 4000);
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
    ...extra,
  }).toString();
}

async function load(append = false) {
  // si ya hay una carga en curso, se encola otra en vez de perder el clic
  // (antes, pulsar una carpeta mientras cargaba parecía no hacer nada)
  if (state.loading) { state.reloadPending = true; return; }
  state.loading = true;
  document.body.classList.add("browsing");
  try {
    const r = await fetch("/api/browse?" + params());
    const d = await r.json();
    state.data = d;
    if (!append) {
      renderCrumbs(d);
      renderChips(d);
      renderFolders(d);
      $("#rows").innerHTML = "";
    }
    renderRows(d, append);
    renderFooter(d);
    syncUrl();
  } catch (e) {
    console.error(e);
  } finally {
    state.loading = false;
    document.body.classList.remove("browsing");
    if (state.reloadPending) {
      state.reloadPending = false;
      load();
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
      Todos <b>${d.total_count}</b> <small>${fmtSize(d.total_size)}</small></div>`;
  for (const s of d.stats) {
    if (!s.codec) continue;
    const on = state.codecs.has(s.codec) ? "on" : "";
    html += `<div class="chip ${on}" data-codec="${esc(s.codec)}">
      <span class="dot" style="background:${dotColor(s.codec)}"></span>
      ${esc(codecLabel(s.codec, d.labels))} <b>${s.count}</b> <small>${fmtSize(s.size)}</small></div>`;
  }
  el.innerHTML = html;
  el.querySelectorAll(".chip").forEach((c) =>
    c.addEventListener("click", () => {
      const codec = c.dataset.codec;
      if (!codec) state.codecs.clear();
      else if (state.codecs.has(codec)) state.codecs.delete(codec);
      else state.codecs.add(codec);
      state.offset = 0;
      load();
    }));
}

function renderFolders(d) {
  const el = $("#folders");
  // las carpetas siguen visibles con "Subcarpetas" marcado, para poder navegar
  if (!d.dirs.length) { el.innerHTML = ""; return; }
  el.innerHTML = d.dirs
    .map((f) => {
      const dots = Object.entries(f.codecs || {})
        .sort((a, b) => b[1] - a[1]).slice(0, 6)
        .map(([c]) => `<i style="background:${dotColor(c)}" title="${esc(c)}"></i>`).join("");
      return `<div class="folder" data-path="${esc((d.path ? d.path + "/" : "") + f.name)}">
        <div style="min-width:0">
          <div class="fname">${esc(f.name)}</div>
          <div class="fmeta">${f.count} archivos · ${fmtSize(f.size)}</div>
        </div>
        <div class="dots">${dots}</div>
      </div>`;
    })
    .join("");
  el.querySelectorAll(".folder").forEach((f) =>
    f.addEventListener("click", () => go(f.dataset.path)));
}

function renderRows(d, append) {
  const tb = $("#rows");
  const labels = d.labels;
  const html = d.files.map((f) => {
    const res = f.width && f.height ? `${f.width}×${f.height}` : "—";
    const bits = f.bit_depth ? `${f.bit_depth}-bit` : "—";
    const hdr = f.hdr ? `<span class="tag ${f.hdr === "DV" ? "dv" : "hdr"}">${esc(f.hdr)}</span>` : "";
    const audio = f.acodecs.length ? f.acodecs.map(a => `<span class="tag">${esc(a)}</span>`).join(" ") : "—";
    const on = state.selected.has(f.path) ? "checked" : "";
    return `<tr data-idx="${esc(f.path)}" class="${on ? "sel" : ""}">
      <td class="chk"><input type="checkbox" class="pick" data-path="${esc(f.path)}" ${on}></td>
      <td><div class="name"><span title="${esc(f.name)}">${esc(f.name)}</span></div>
        ${state.recursive && f.folder ? `<div class="dim small">${esc(f.folder)}</div>` : ""}</td>
      <td><span class="badge ${codecClass(f.vcodec)}">${esc(codecLabel(f.vcodec, labels))}</span></td>
      <td class="dim">${res}</td>
      <td class="dim">${bits}</td>
      <td>${hdr || '<span class="dim">SDR</span>'}</td>
      <td>${audio}</td>
      <td class="num">${fmtSize(f.size)}</td>
      <td class="dim">${fmtDate(f.mtime)}</td>
      <td class="dim">${fmtDate(f.ctime)}</td>
    </tr>`;
  }).join("");

  if (append) tb.insertAdjacentHTML("beforeend", html);
  else tb.innerHTML = html;

  tb.querySelectorAll("input.pick").forEach((cb) => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      const p = cb.dataset.path;
      if (cb.checked) state.selected.add(p); else state.selected.delete(p);
      cb.closest("tr").classList.toggle("sel", cb.checked);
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
      const extra = `codec: <code>${esc(f.vcodec_raw || "—")}</code>${f.vprofile ? " · perfil <code>" + esc(f.vprofile) + "</code>" : ""}` +
        (f.pix_fmt ? ` · pix_fmt <code>${esc(f.pix_fmt)}</code>` : "") +
        (f.fps ? ` · ${f.fps} fps` : "") +
        (f.bitrate ? ` · ${Math.round(f.bitrate / 1000)} kb/s` : "") +
        (f.duration ? ` · ${Math.floor(f.duration / 60)} min` : "") +
        ` · audio x${f.acount}`;
      tr.insertAdjacentHTML("afterend",
        `<tr class="detail"><td colspan="10">
          <div><code>${esc(f.rel)}</code></div>
          <div style="margin-top:4px">${extra}</div>
        </td></tr>`);
    });
  });

  $("#empty").hidden = d.files.length > 0;
  const shown = state.offset + d.files.length;
  $("#more").hidden = shown >= d.total;
  syncSelectAll();
}

function renderFooter(d) {
  const n = d.total;
  const filt = state.codecs.size ? ` · filtrado: ${d.sel_count} archivos, ${fmtSize(d.sel_size)}` : "";
  $("#summary").textContent =
    `${n} archivo${n === 1 ? "" : "s"} en esta carpeta · ${d.total_count} en el subárbol (${fmtSize(d.total_size)})${filt}`;
  $("#lastscan").textContent = d.last_scan
    ? "Último escaneo: " + fmtDate(d.last_scan)
    : "Sin escaneo todavía";
  $("#export").href = "/api/export?" + params({ offset: 0, limit: 0 });
  $$("#table thead th").forEach((th) => th.classList.toggle("sorted", th.dataset.sort === state.sort));
}

function syncUrl() {
  const p = new URLSearchParams();
  if (state.path) p.set("p", state.path);
  if (state.codecs.size) p.set("c", [...state.codecs].join(","));
  if (state.recursive) p.set("r", "1");
  history.replaceState(null, "", p.toString() ? "?" + p.toString() : location.pathname);
}

function go(path) {
  state.path = path || "";
  state.offset = 0;
  window.scrollTo({ top: 0 });
  load();
}

/* ---------------- selección ---------------- */
function syncSelectAll() {
  const boxes = $$("input.pick");
  const all = $("#selectall");
  const checked = boxes.filter((b) => b.checked).length;
  all.checked = boxes.length > 0 && checked === boxes.length;
  all.indeterminate = checked > 0 && checked < boxes.length;
}

function renderSelbar() {
  const n = state.selected.size;
  const bar = $("#selbar");
  // en Biblioteca la barra está siempre visible (perfil y máquina a mano);
  // solo se oculta al cambiar de pestaña
  const inLib = state.view === "lib";
  bar.hidden = !inLib;
  document.body.style.paddingBottom = inLib ? "70px" : "";
  $("#convert").disabled = n === 0;
  $("#clearsel").disabled = n === 0;
  if (n === 0) {
    $("#selcount").textContent = "Ningún fichero seleccionado";
    return;
  }
  const total = [...state.selected].reduce((acc, p) => acc + (state.data?.files.find((f) => f.path === p)?.size || 0), 0);
  $("#selcount").textContent = `${n} seleccionado${n === 1 ? "" : "s"}${total ? " · " + fmtSize(total) : ""}`;
}

$("#selectall").addEventListener("change", (e) => {
  const on = e.target.checked;
  $$("input.pick").forEach((cb) => {
    cb.checked = on;
    cb.closest("tr").classList.toggle("sel", on);
    if (on) state.selected.add(cb.dataset.path); else state.selected.delete(cb.dataset.path);
  });
  renderSelbar();
});

$("#clearsel").addEventListener("click", () => {
  state.selected.clear();
  $$("input.pick").forEach((cb) => { cb.checked = false; cb.closest("tr").classList.remove("sel"); });
  $("#selectall").checked = false;
  renderSelbar();
});

/* ---------------- presets ---------------- */
async function loadPresets() {
  const r = await fetch("/api/presets");
  const d = await r.json();
  state.presets = d.presets || [];
  state.preset = d.default;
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
  sel.innerHTML = html || '<option value="">(sin perfiles)</option>';
  if (!sel.dataset.bound) {
    sel.addEventListener("change", () => { state.preset = sel.value; });
    sel.dataset.bound = "1";
  }
}

/* ---------------- máquinas ---------------- */
async function loadWorkers() {
  let d = {};
  try {
    d = await (await fetch("/api/workers")).json();
  } catch (e) { return; }
  state.workers = d.workers || [];
  const sel = $("#worker");
  if (!sel) return;
  const prev = sel.value || state.worker;
  sel.innerHTML = state.workers.map((w) => {
    const st = w.online ? "" : " (sin conexión)";
    const cur = w.current ? ` · ${Math.round(w.current.progress || 0)}%` : "";
    const title = w.current
      ? `Convirtiendo ${w.current.name} (${Math.round(w.current.progress || 0)} %)`
      : (w.online ? "Sin trabajo ahora mismo" : "Sin conexión");
    const label = w.name === "local" ? `Esta máquina${cur}` : `${esc(w.name)}${st}${cur}`;
    return `<option value="${esc(w.name)}" title="${esc(title)}" ${w.name === prev ? "selected" : ""}>${label}</option>`;
  }).join("") || '<option value="local">Esta máquina</option>';
  state.worker = sel.value || "local";
  if (!sel.dataset.bound) {
    sel.addEventListener("change", () => { state.worker = sel.value; });
    sel.dataset.bound = "1";
  }
}

/* ---------------- convertir ---------------- */
$("#convert").addEventListener("click", async () => {
  const paths = [...state.selected];
  if (!paths.length) return;
  if (!state.preset) { toast("Elige un perfil de HandBrake", "bad"); return; }
  $("#convert").disabled = true;
  try {
    const r = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ paths, preset: state.preset, worker: state.worker }),
    });
    const d = await r.json();
    if (!r.ok) { toast(d.detail || "Error al encolar", "bad"); return; }
    toast(`${d.created} conversión(es) añadidas a la cola`, "ok");
    state.selected.clear();
    $$("input.pick").forEach((cb) => { cb.checked = false; cb.closest("tr").classList.remove("sel"); });
    $("#selectall").checked = false;
    renderSelbar();
    await pollJobs();
    setView("queue");
  } finally {
    $("#convert").disabled = false;
  }
});

/* ---------------- cola ---------------- */
const STATUS_LABEL = { queued: "en cola", running: "convirtiendo", done: "terminado", error: "error", canceled: "cancelado" };

function syncQueueSticky() {
  const top = document.querySelector(".top");
  const bars = $("#queuebars");
  if (top && bars) bars.style.top = top.offsetHeight + "px";
}
window.addEventListener("resize", syncQueueSticky);

function renderJobs() {
  syncQueueSticky();
  const box = $("#jobs");
  const jobs = state.jobs;
  $("#jobsempty").hidden = jobs.length > 0;
  const act = jobs.filter((j) => j.status === "running" || j.status === "queued").length;
  $("#queuecount").textContent = act;
  $("#queuecount").classList.toggle("hot", act > 0);

  // limpia selecciones de trabajos que ya no están en la lista
  const alive = new Set(jobs.map((j) => j.id));
  [...state.jobSel].forEach((id) => { if (!alive.has(id)) state.jobSel.delete(id); });

  const sys = state.system || {};
  const rep = sys.replace || null;
  renderReplaceBar(rep);
  renderJobSelBar(rep);
  $("#jobselectall").checked = jobs.length > 0 && jobs.every((j) => state.jobSel.has(j.id));

  const sessions = sys.sessions || [];
  let banner = "";
  if (sys.paused) banner = `<div class="pausebar">⏸ En pausa — ${esc(sys.paused)}${sys.pause_manual ? "" : ". Se reanuda sola."}</div>`;
  else if (sys.jellyfin_transcoding) banner = `<div class="pausebar">⏸ Jellyfin está transcodificando…</div>`;

  let watch = "";
  if (sessions.length) {
    const rowsHtml = sessions.map((s) => {
      const tag = s.video_transcode ? "transcode vídeo"
        : (s.transcoding ? "transcode audio" : "direct play");
      const cls = s.video_transcode ? "hot" : (s.transcoding ? "mid" : "ok");
      const hw = s.hw ? ` · ${esc(s.hw)}` : "";
      return `<div class="watchrow">
        <span class="wdot ${cls}"></span>
        <span class="wname"><b>${esc(s.user || s.device)}</b> · ${esc(s.title)}${s.series && s.series !== s.title ? ` <small class="dim">(${esc(s.series)})</small>` : ""}</span>
        <span class="tag ${cls}">${tag}</span>
        <small class="dim">${esc(s.device)}${hw}</small>
      </div>`;
    }).join("");
    watch = `<div class="watchbox">
      <div class="watchead">Jellyfin ahora <small class="dim">· vía ${esc(sys.jellyfin_method || "api")}</small></div>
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
    // la pausa de Jellyfin solo afecta al trabajo de ESTA máquina: el estado es
    // global, así que sin comparar el id cualquier trabajo remoto parecía pausado
    const isLocalJob = !j.worker || j.worker === "local";
    // local: el estado de pausa es del proceso; remoto: lo pide el servidor y
    // el agente congela su HandBrake
    const pausedNow = j.status === "running" && (
      isLocalJob
        ? (sys.suspended && String(sys.job_id) === String(j.id))
        : !!j.pause_requested);
    const stLabel = pausedNow ? "pausado" : (STATUS_LABEL[j.status] || j.status);
    const stClass = pausedNow ? "paused" : j.status;
    const out = j.out_path ? `<div class="dim small">salida: <code>${esc(j.out_path)}</code></div>` : "";
    const msg = j.message ? `<div class="dim small">${esc(j.message)}</div>` : "";
    // tiempo de reloj y tiempo efectivo (descontando pausas)
    let tiempo = "";
    if (j.started && (j.status === "done" || j.status === "error" || j.status === "canceled")) {
      const seg = Math.max(0, (j.finished || Date.now() / 1000) - j.started);
      const pausa = j.paused_sec || 0;
      const efectivo = Math.max(0, seg - pausa);
      const veces = j.duration ? ` · ${(efectivo / j.duration).toFixed(2)}× la duración` : "";
      const pausaTxt = pausa >= 60 ? ` · <b>${fmtDur(pausa)}</b> en pausa` : "";
      tiempo = `<div class="dim small">⏱ reloj <b>${fmtDur(seg)}</b> · efectivo <b>${fmtDur(efectivo)}</b>${veces}${pausaTxt}</div>`;
    } else if (j.status === "running" && j.started) {
      const seg = Math.max(0, Date.now() / 1000 - j.started);
      tiempo = `<div class="dim small">⏱ lleva <b>${fmtDur(seg)}</b>${pausedNow ? " (en pausa)" : ""}</div>`;
    }
    const canCancel = j.status === "running" || j.status === "queued";
    let verifyHtml = "";
    if (j.status === "done") {
      const checks = j.verify ? JSON.parse(j.verify) : [];
      const okAll = j.verify_ok === 1;
      const passed = checks.filter((c) => c.ok).length;
      verifyHtml = `<div class="verify ${okAll ? "ok" : "warn"}">
        <button class="vbtn" data-act="checks" data-id="${j.id}">
          ${okAll ? "✓ verificado" : "⚠ revisar"} ${checks.length ? `(${passed}/${checks.length})` : ""}
        </button>
        ${j.ssim != null
          ? `<span class="tag ssim">SSIM ${Number(j.ssim).toFixed(4)}</span>`
          : `<button class="btn tiny ghost" data-act="ssim" data-id="${j.id}">Analizar calidad</button>`}
      </div>
      <div class="checks" id="checks-${j.id}"${state.checksOpen.has(j.id) ? "" : " hidden"}>
        ${checks.map((c) => `<div class="chkrow ${c.ok ? "ok" : "bad"}">
            <span class="cico">${c.ok ? "✓" : "✗"}</span>
            <span class="clabel">${esc(c.label)}</span>
            <small>${esc(c.detail || "")}</small></div>`).join("")}
      </div>`;
    }
    const buttons = [
      canCancel ? `<button class="btn tiny ghost" data-act="cancel" data-id="${j.id}">Cancelar</button>` : "",
      (j.status === "running" && pausedNow)
        ? `<button class="btn tiny" data-act="resume" data-id="${j.id}">Reanudar</button>`
        : "",
      (j.status === "running" && !pausedNow)
        ? `<button class="btn tiny ghost" data-act="pause" data-id="${j.id}">Pausar</button>`
        : "",
      (j.status === "error" || j.status === "canceled") ? `<button class="btn tiny ghost" data-act="retry" data-id="${j.id}">Reintentar</button>` : "",
      (j.status === "done" && j.verify_ok === 1)
        ? (j.replaced
          ? (sys.keep_originals
            ? `<button class="btn tiny ghost" data-act="undo" data-id="${j.id}">Deshacer sustitución</button>`
            : "")
          : `<button class="btn tiny" data-act="replace" data-id="${j.id}"${rep ? " disabled" : ""}>Sustituir original</button>`)
        : "",
      !canCancel ? `<button class="btn tiny ghost" data-act="del" data-id="${j.id}">Quitar</button>` : "",
      j.log ? `<button class="btn tiny ghost" data-act="log" data-id="${j.id}">Log</button>` : "",
    ].join(" ");
    return `<div class="job ${j.status}${isReplacing ? " replacing" : ""}">
      <div class="jobtop">
        <label class="jpick" title="Seleccionar para acciones en lote"><input type="checkbox" class="jpickbox" data-id="${j.id}"${state.jobSel.has(j.id) ? " checked" : ""}></label>
        <div class="jobname" title="${esc(j.name)}">${esc(j.name)}</div>
        <span class="st ${stClass}">${isReplacing ? "sustituyendo" : stLabel}</span>
      </div>
      <div class="jobmeta dim small">${esc(j.preset_full || j.preset || "")}${j.worker && j.worker !== "local" ? " · 🖥 " + esc(j.worker) : ""} · ${fmtSize(j.size)} ${j.out_size ? "→ " + fmtSize(j.out_size) : ""}</div>
      <div class="bar"><div class="bar-fill" style="width:${barPct}%"></div></div>
      <div class="jobmeta dim small">${j.status === "running" && !isReplacing ? pct.toFixed(1) + " % " + fps + " " + eta : ""}${isReplacing
        ? `sustituyendo ${(rep.pct || 0).toFixed(1).replace(".", ",")} %` +
          (rep.speed ? ` · ${fmtSize(rep.speed)}/s` : "") +
          (rep.eta ? ` · quedan ${fmtDur(rep.eta)}` : "")
        : (inBatch ? "sustitución en espera…" : "")}</div>
      ${msg}${tiempo}${out}
      ${verifyHtml}
      <div class="jobactions">${buttons}</div>
      <pre class="joblog" id="log-${j.id}"${state.logOpen.has(j.id) ? "" : " hidden"}>${esc(j.log || "")}</pre>
    </div>`;
  }).join("");

  Object.entries(scroll).forEach(([id, top]) => {
    const el = document.getElementById(id);
    if (el) el.scrollTop = top;
  });

  box.querySelectorAll("button[data-act]").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = b.dataset.id;
      const act = b.dataset.act;
      if (act === "log") {
        const el = document.getElementById("log-" + id);
        const key = Number(id);
        const open = !state.logOpen.has(key);
        if (open) state.logOpen.add(key); else state.logOpen.delete(key);
        if (el) {
          el.hidden = !open;
          if (open) el.scrollTop = el.scrollHeight;
        }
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
      if (act === "ssim") {
        b.disabled = true;
        b.textContent = "Analizando…";
        const r = await fetch(`/api/jobs/${id}/ssim`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || "No se pudo analizar", "bad");
          b.disabled = false;
          b.textContent = "Analizar calidad";
          return;
        }
        toast("Analizando calidad (1-3 min)…");
        watchSsim(id);
        return;
      }
      if (act === "replace") {
        const job = state.jobs.find((x) => String(x.id) === String(id));
        const keep = !!(state.system && state.system.keep_originals);
        const aviso = keep
          ? `Se moverá el original a _Originales y la conversión ocupará su lugar:`
          : `Se BORRARÁ el original definitivamente (no se puede deshacer) y la conversión ocupará su lugar:`;
        if (!confirm(`${aviso}\n\n${job ? job.name : ""}\n\n¿Sustituir?`)) return;
        toast("Sustituyendo el original…");
        const r = await fetch(`/api/jobs/${id}/replace`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ confirm: true }),
        });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || "No se pudo sustituir", "bad");
          return;
        }
        await pollJobs();
        return;
      }
      if (act === "undo") {
        if (!confirm("¿Deshacer la sustitución y recuperar el original?")) return;
        const r = await fetch(`/api/jobs/${id}/undo-replace`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || "No se pudo deshacer", "bad");
          return;
        }
        toast("Sustitución deshecha", "ok");
        await pollJobs();
        await load();
        return;
      }
      if (act === "pause" || act === "resume") {
        const r = await fetch(`/api/jobs/${id}/${act}`, { method: "POST" });
        if (!r.ok) {
          const d = await r.json().catch(() => ({}));
          toast(d.detail || (act === "pause" ? "No se pudo pausar" : "No se pudo reanudar"), "bad");
          await pollJobs();
          return;
        }
        toast(act === "pause" ? "Conversión pausada" : "Conversión reanudada", "ok");
        await pollJobs();
        return;
      }
      if (act === "del") await fetch(`/api/jobs/${id}`, { method: "DELETE" });
      if (act === "cancel") await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
      if (act === "retry") await fetch(`/api/jobs/${id}/retry`, { method: "POST" });
      await pollJobs();
    });
  });
  box.querySelectorAll("input.jpickbox").forEach((cb) => {
    cb.addEventListener("change", () => {
      const id = Number(cb.dataset.id);
      if (cb.checked) state.jobSel.add(id); else state.jobSel.delete(id);
      renderJobSelBar(rep);
      $("#jobselectall").checked = state.jobs.length > 0 && state.jobs.every((j) => state.jobSel.has(j.id));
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
  const bytes = rep.bytes ? ` · ${fmtSize(rep.copied || 0)} de ${fmtSize(rep.bytes)}` : "";
  const speed = rep.speed ? ` · ${fmtSize(rep.speed)}/s` : "";
  const eta = rep.eta ? ` · quedan ${fmtDur(rep.eta)}` : "";
  const pctTxt = pct.toFixed(1).replace(".", ",");
  $("#replacebar-text").textContent =
    `Sustituyendo original${total > 1 ? `es (${idx} de ${total})` : ""}${name} · ${pctTxt} %${bytes}${speed}${eta}`;
  updateQueueBars();
}

function renderJobSelBar(rep) {
  const bar = $("#jobselbar");
  const jobs = state.jobs.filter((j) => state.jobSel.has(j.id));
  if (!jobs.length) {
    bar.hidden = true;
    $("#jobselcount").textContent = "0 seleccionados";
    updateQueueBars();
    return;
  }
  bar.hidden = false;
  const canRep = jobs.filter((j) => j.status === "done" && j.verify_ok === 1 && !j.replaced);
  const canDel = jobs.filter((j) => j.status !== "queued" && j.status !== "running");
  $("#jobselcount").textContent =
    `${jobs.length} seleccionado${jobs.length === 1 ? "" : "s"} · ${canRep.length} para sustituir · ${canDel.length} para quitar`;
  const br = $("#bulkreplace");
  br.disabled = !canRep.length || !!rep;
  br.textContent = canRep.length > 1 ? `Sustituir ${canRep.length} originales` : "Sustituir original";
  const bd = $("#bulkdel");
  bd.disabled = !canDel.length || !!rep;
  bd.textContent = canDel.length > 1 ? `Quitar ${canDel.length} de la cola` : "Quitar de la cola";
  updateQueueBars();
}

$("#jobselectall").addEventListener("change", (e) => {
  if (e.target.checked) state.jobs.forEach((j) => state.jobSel.add(j.id));
  else state.jobSel.clear();
  renderJobs();
});

$("#bulkclear").addEventListener("click", () => {
  state.jobSel.clear();
  renderJobs();
});

$("#bulkreplace").addEventListener("click", async () => {
  const ids = state.jobs
    .filter((j) => state.jobSel.has(j.id) && j.status === "done" && j.verify_ok === 1 && !j.replaced)
    .map((j) => j.id);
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
    if (!pre.ok) { toast(p.detail || "No se pudo comprobar", "bad"); return; }
    const okList = p.ok || [];
    const errs = p.errors || [];
    if (!okList.length) {
      toast(errs.length ? errs[0].error : "No hay nada que sustituir", "bad");
      return;
    }
    const aviso = p.keep_originals
      ? "Se moverán los originales a _Originales (se puede deshacer):"
      : "Se BORRARÁN estos originales definitivamente (no se puede deshacer):";
    const lineas = okList.slice(0, 100).map((o) => "· " + o.name);
    if (okList.length > 100) lineas.push(`… y ${okList.length - 100} más`);
    const omit = errs.length
      ? `\n\nNo se tocarán (${errs.length}):\n` + errs.slice(0, 10).map((e) => "· " + e.error).join("\n")
      : "";
    if (!confirm(`${aviso}\n\n${lineas.join("\n")}${omit}\n\n¿Sustituir ${okList.length} original${okList.length === 1 ? "" : "es"}?`)) return;
    // 2) ejecutar
    const r = await fetch("/api/jobs/bulk-replace", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: okList.map((o) => o.id), confirm: true }),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || "No se pudo sustituir", "bad"); return; }
    state.jobSel.clear();
    if (d.errors && d.errors.length) {
      toast(`${d.errors.length} no se pueden sustituir: ${d.errors[0].error}`, "bad");
    }
    await pollJobs();
  } finally {
    b.disabled = false;
    renderJobSelBar(state.system && state.system.replace);
  }
});

$("#bulkdel").addEventListener("click", async () => {
  const jobs = state.jobs.filter((j) =>
    state.jobSel.has(j.id) && j.status !== "queued" && j.status !== "running");
  if (!jobs.length) return;
  if (!confirm(`¿Quitar ${jobs.length} trabajo${jobs.length === 1 ? "" : "s"} de la cola?\n\nNo borra ningún fichero de la biblioteca.`)) return;
  const r = await fetch("/api/jobs/bulk-delete", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids: jobs.map((j) => j.id) }),
  });
  const d = await r.json().catch(() => ({}));
  state.jobSel.clear();
  toast(`${(d.deleted || []).length} quitado(s) de la cola` +
    (d.skipped && d.skipped.length ? ` · ${d.skipped.length} omitidos` : ""), "ok");
  await pollJobs();
});

async function pollJobs() {
  try {
    const r = await fetch("/api/jobs");
    const d = await r.json();
    const prevRunning = state.jobs.some((j) => j.status === "running");
    const hadRep = !!(state.system && state.system.replace);
    state.jobs = d.jobs || [];
    state.system = d.system || {};
    renderJobs();
    const rep = state.system.replace || null;
    const running = state.jobs.some((j) => j.status === "running");
    if (prevRunning && !running) load();  // refresca la biblioteca al terminar
    if (hadRep && !rep) {
      toast("Sustitución terminada", "ok");
      load();
    }
    clearTimeout(pollJobs._t);
    if (running || state.jobs.some((j) => j.status === "queued") || rep) {
      pollJobs._t = setTimeout(pollJobs, rep ? 800 : 2000);
    } else if (state.view === "queue" && state.system && state.system.jellyfin_api) {
      pollJobs._t = setTimeout(pollJobs, 15000);  // refresca "Jellyfin ahora"
    }
  } catch (e) { /* red caída: reintenta */ }
}

$("#testnotify").addEventListener("click", async () => {
  $("#testnotify").disabled = true;
  try {
    const r = await fetch("/api/notify/test", { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { toast(d.detail || "No se pudo enviar", "bad"); return; }
    toast(`Enviado con @${d.bot || "?"}`, "ok");
  } finally {
    $("#testnotify").disabled = false;
  }
});

$("#clearfinished").addEventListener("click", async () => {
  await fetch("/api/jobs/clear", { method: "POST" });
  pollJobs();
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
function setView(v) {
  state.view = v;
  $("#view-lib").hidden = v !== "lib";
  $("#view-queue").hidden = v !== "queue";
  $("#view-pending").hidden = v !== "pending";
  $("#tab-lib").classList.toggle("on", v === "lib");
  $("#tab-queue").classList.toggle("on", v === "queue");
  $("#tab-pending").classList.toggle("on", v === "pending");
  $("#search").style.display = v === "lib" ? "" : "none";
  if (v === "queue") pollJobs();
  if (v === "pending") { updateScopeLabels(); loadPending(); }
  renderSelbar();
  syncUrl();
}
$("#tab-lib").addEventListener("click", () => setView("lib"));
$("#tab-queue").addEventListener("click", () => setView("queue"));
$("#tab-pending").addEventListener("click", () => setView("pending"));

/* ---------------- pendientes ---------------- */
const TARGET_LABEL = { av1: "AV1", hevc: "H.265" };
const OTHER_TARGET = { av1: "hevc", hevc: "av1" };

function pendingQuery(target) {
  return new URLSearchParams({
    path: state.path, codecs: [...state.codecs].join(","), q: state.q,
    scope: state.pendingScope || "pending", target,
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
  const t = TARGET_LABEL[state.pendingTarget || "av1"];
  const o = TARGET_LABEL[OTHER_TARGET[state.pendingTarget || "av1"]];
  $$("#scopes .sbtn").forEach((b) => {
    if (b.dataset.scope === "pending") b.textContent = `H.264 y otros → ${t}`;
    if (b.dataset.scope === "other") b.textContent = `${o} → ${t}`;
    if (b.dataset.scope === "all") b.textContent = `Todo (sin ${t})`;
  });
}

function renderPending(d, other) {
  const t = d.total;
  const est = d.estimate || {};
  const scope = d.scope || "pending";
  const target = d.target || "av1";
  const tl = TARGET_LABEL[target], ol = TARGET_LABEL[OTHER_TARGET[target]];
  const what = scope === "other" ? `${ol} a recomprimir a ${tl}`
    : scope === "all" ? `todo lo que no es ya ${tl}` : `pendientes de convertir a ${tl}`;
  const ahorro = t.saving < 0
    ? `≈${fmtSize(-t.saving)} MÁS de espacio (la salida crece)`
    : `≈${fmtSize(t.saving)} de ahorro`;
  $("#pendinginfo").textContent =
    `${t.count} archivos en ${what} · ${fmtSize(t.size)} · ≈${t.hours} h de conversión · ${ahorro}` +
    (est.measured ? " (medido en tus conversiones)" : " (estimación inicial)") +
    (d.recompress
      ? (t.saving < 0 ? " · aviso: este cambio no ahorra, AV1 es más eficiente que H.265"
                      : " · recomprimir un codec ya moderno ahorra mucho menos")
      : "") +
    (state.pendingPreset ? ` · perfil: ${state.pendingPreset.split("/").pop()}` : "");
  const cmp = $("#pendingcompare");
  if (cmp && scope !== "pending") {
    // fuera de "pendientes" el conjunto depende del destino (AV1→H.265 no es
    // H.265→AV1, y "todo" excluye el codec de destino): compararlos engaña
    cmp.innerHTML = "";
  } else if (cmp) {
    const parts = [];
    for (const [data, isCur] of [[d, true], [other, false]]) {
      if (!data || !data.total) continue;
      const lbl = TARGET_LABEL[data.target || "av1"];
      const sav = data.total.saving < 0 ? `+${fmtSize(-data.total.saving)}` : `−${fmtSize(data.total.saving)}`;
      const txt = `${lbl}: ${data.total.count} archivos · ≈${data.total.hours} h · ${sav}`;
      parts.push(isCur ? `<b>${txt}</b>` : txt);
    }
    cmp.innerHTML = parts.length > 1 ? "Comparativa · " + parts.join(" &nbsp;|&nbsp; ") : "";
  }

  const rows = d.by_folder.map((f) => `
    <tr>
      <td><span class="fname">${esc(f.name)}</span></td>
      <td class="dim">${f.count}</td>
      <td class="num">${fmtSize(f.size)}</td>
      <td class="num dim">≈${f.hours} h</td>
      <td class="num" style="color:${f.saving < 0 ? "var(--other)" : "var(--h265)"}">${f.saving < 0 ? "+" + fmtSize(-f.saving) : "−" + fmtSize(f.saving)}</td>
      <td class="num"><button class="btn tiny ghost" data-bulk="${esc(f.name)}">Encolar</button></td>
    </tr>`).join("");

  $("#pendingbox").innerHTML = `
    <table class="ptable">
      <thead><tr><th>Carpeta</th><th>Archivos</th><th class="num">Tamaño</th><th class="num">Tiempo</th><th class="num">Ahorro</th><th></th></tr></thead>
      <tbody>${rows || '<tr><td colspan="6" class="dim">Nada pendiente por aquí.</td></tr>'}</tbody>
    </table>
    <div class="codelist">${d.by_codec.map((c) =>
      `<span class="chip on" style="cursor:default"><span class="dot" style="background:${dotColor(c.codec)}"></span>
        ${esc(codecLabel(c.codec, d.labels))} <b>${c.count}</b> <small>${fmtSize(c.size)}</small></span>`).join("")}</div>`;

  $("#pendingbox").querySelectorAll("[data-bulk]").forEach((b) =>
    b.addEventListener("click", () => bulkEnqueue(b.dataset.bulk)));
}

async function bulkEnqueue(folder) {
  const label = folder === "(esta carpeta)" ? "esta carpeta" : folder;
  const scope = state.pendingScope || "pending";
  const preset = state.pendingPreset;
  if (!preset) { toast("Elige un perfil de HandBrake en la barra de arriba", "bad"); return; }
  const target = state.pendingTarget || "av1";
  const recompress = scope === "other";
  const aviso = recompress
    ? `\n\n⚠️ Son ${TARGET_LABEL[OTHER_TARGET[target]]}: recomprimir a ${TARGET_LABEL[target]} ahorra bastante menos y cuesta muchas horas de CPU.`
    : "";
  if (!confirm(`¿Encolar todos los pendientes de "${label}" con el perfil seleccionado?\n\nPerfil: ${preset}\nDestino: ${TARGET_LABEL[target]}${aviso}`)) return;
  const body = {
    path: folder === "(esta carpeta)" ? state.path : (state.path ? state.path + "/" : "") + folder,
    codecs: [...state.codecs].join(","),
    q: state.q,
    preset,
    worker: state.worker,
    limit: 2000,
    scope,
    target,
  };
  const r = await fetch("/api/jobs/bulk", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const d = await r.json();
  if (!r.ok) { toast(d.detail || "No se pudo encolar", "bad"); return; }
  toast(`${d.created} conversiones añadidas a la cola`, "ok");
  setView("queue");
}

$("#bulkall").addEventListener("click", () => bulkEnqueue("(esta carpeta)"));

$$("#scopes .sbtn").forEach((b) => b.addEventListener("click", () => {
  state.pendingScope = b.dataset.scope;
  $$("#scopes .sbtn").forEach((x) => x.classList.toggle("on", x === b));
  loadPending();
}));

$("#targetsel").addEventListener("change", (e) => {
  state.pendingTarget = e.target.value;
  state.pendingPreset = null;
  updateScopeLabels();
  loadPending();
});

$("#pendingpreset").addEventListener("change", (e) => {
  state.pendingPreset = e.target.value;
  const d = state.pending;
  if (d) renderPending(d, state.pendingOther);
});

/* ---------------- scan ---------------- */
let scanTimer = null;

async function pollScan() {
  const r = await fetch("/api/scan/status");
  const s = await r.json();
  const bar = $("#scanbar");
  if (s.running) {
    bar.hidden = false;
    $("#scanbar-fill").style.width = (s.percent || 0) + "%";
    $("#scanbar-text").textContent = `Analizando ${s.done}/${s.total} · ${s.errors} errores · ${s.current || ""}`;
    $("#rescan").disabled = true;
    scanTimer = setTimeout(pollScan, 1200);
  } else {
    if (scanTimer) { clearTimeout(scanTimer); scanTimer = null; }
    $("#rescan").disabled = false;
    if (!bar.hidden) { bar.hidden = true; load(); }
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
    load();
  }, 300);
});

const recurBox = $("#recursive");
if (recurBox) {
  recurBox.addEventListener("change", () => {
    state.recursive = recurBox.checked;
    state.offset = 0;
    window.scrollTo({ top: 0 });
    load();
  });
}

$$("#table th.sortable").forEach((th) => {
  th.addEventListener("click", () => {
    const col = th.dataset.sort;
    if (state.sort === col) state.order = state.order === "asc" ? "desc" : "asc";
    else { state.sort = col; state.order = "asc"; }
    state.offset = 0;
    load();
  });
});

$("#morebtn").addEventListener("click", () => {
  state.offset += state.limit;
  load(true);
});

/* ---------------- perfiles de HandBrake ---------------- */
async function renderPresetsList() {
  const box = $("#presetslist");
  box.innerHTML = '<p class="dim small">Cargando…</p>';
  const d = await (await fetch("/api/presets")).json();
  const list = d.presets || [];
  const groups = {};
  for (const p of list) {
    const g = presetGroup(p);
    (groups[g] = groups[g] || []).push(p);
  }
  box.innerHTML = Object.entries(groups).map(([g, items]) => `
    <div class="plgroup">
      <div class="plgt">${esc(g)} <span class="dim small">(${items.length})</span></div>
      ${items.map((p) => `<div class="plitem">
        <span>${esc(p.name)}${p.imported ? ' <small class="dim">(importado)</small>' : ""}</span>
        <small class="dim">${esc(p.encoder || "")}${p.quality != null ? " · q" + p.quality : ""}</small>
      </div>`).join("")}
    </div>`).join("") || '<p class="dim">No hay perfiles.</p>';
}

function openPresets(on) {
  $("#presetsmodal").hidden = !on;
  if (on) renderPresetsList();
}

$("#presetsbtn").addEventListener("click", () => openPresets(true));
$("#presetsclose").addEventListener("click", () => openPresets(false));
$("#presetsmodal").addEventListener("click", (e) => {
  if (e.target.id === "presetsmodal") openPresets(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#presetsmodal").hidden) openPresets(false);
});

async function importPresetFiles(files) {
  const all = [...(files || [])].filter(Boolean);
  const list = all.filter((f) => /\.json$/i.test(f.name || ""));
  if (!list.length) {
    if (all.length) toast("Suelta un fichero presets.json", "bad");
    return;
  }
  const dz = $("#presetsdrop");
  let added = 0, updated = 0, skipped = 0, total = 0;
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
      if (!r.ok) { errs.push(`${f.name}: ${d.detail || "no se pudo importar"}`); continue; }
      added += d.added || 0;
      updated += d.updated || 0;
      skipped += (d.skipped || []).length;
      total = d.total || total;
      if (d.skipped && d.skipped.length) console.warn("Perfiles omitidos en", f.name, d.skipped);
    }
  } finally {
    dz.classList.remove("busy");
  }
  if (errs.length) toast(errs[0], "bad");
  if (added || updated) {
    const partes = [`${added} nuevo(s)`, `${updated} actualizado(s)`];
    if (skipped) partes.push(`${skipped} omitido(s)`);
    toast(`Perfiles importados: ${partes.join(" · ")} · ${total} en total · están en Perfiles → Importados`, "ok");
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
  if ($("#presetsmodal").hidden) return;
  markDrop(true);
}));
["dragleave", "dragend"].forEach((ev) => document.addEventListener(ev, () => markDrop(false)));
document.addEventListener("drop", async (e) => {
  const files = e.dataTransfer && e.dataTransfer.files;
  if (!files || !files.length) return;
  e.preventDefault();                       // que el navegador no abra el fichero
  markDrop(false);
  if ($("#presetsmodal").hidden) openPresets(true);
  await importPresetFiles(files);
});

$("#presetsclear").addEventListener("click", async () => {
  if (!confirm("¿Quitar todos los perfiles importados? Los de la GUI no se tocan.")) return;
  await fetch("/api/presets/import/clear", { method: "POST" });
  await loadPresets();
  await renderPresetsList();
  toast("Perfiles importados eliminados", "ok");
});

/* ---------------- init ---------------- */
(async function init() {
  const p = new URLSearchParams(location.search);
  state.path = p.get("p") || "";
  if (p.get("c")) p.get("c").split(",").filter(Boolean).forEach((c) => state.codecs.add(c));
  if (p.get("r") === "1") {
    state.recursive = true;
    const rb = $("#recursive");
    if (rb) rb.checked = true;
  }
  await loadPresets();
  await loadWorkers();
  await load();
  renderSelbar();
  pollScan();
  pollJobs();
  if (p.get("v") === "queue") setView("queue");
  else if (p.get("v") === "pending") setView("pending");
})();
