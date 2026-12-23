/* Alan Wake Control Panel - logica UI (vanilla JS, nessuna dipendenza) */
"use strict";

let S = null;
let currentView = "overview";
let optMeta = {};
let dirtyOpts = {};
let dirtyRes = null;
let dirtyKeys = {};
let flagValues = {};
let flagUnknown = [];
let kbFilter = "";
let busy = false;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));

function toast(kind, msg) {
  const wrap = $("toastWrap");
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = msg;
  wrap.appendChild(el);
  setTimeout(() => el.remove(), 5200);
}

async function api(path, body) {
  const opts = { method: body === undefined ? "GET" : "POST", headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.headers["X-AW"] = "1";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error("Server non raggiungibile: " + e.message);
  }
  let data;
  try {
    data = await res.json();
  } catch (e) {
    throw new Error(`Risposta non valida dal server (HTTP ${res.status})`);
  }
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || `Errore HTTP ${res.status}`);
  }
  return data;
}

/* ------------------------------------------------------------------ */
/* Stato                                                               */
/* ------------------------------------------------------------------ */

function rebuildMeta() {
  optMeta = {};
  if (!S || !S.config || !S.config.groups) return;
  for (const g of S.config.groups) {
    for (const f of g.fields) optMeta[f.id] = f;
  }
}

function flagPayload() {
  const out = {};
  for (const fd of S.flags_defs) {
    const v = flagValues[fd.id];
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (fd.kind === "bool" && v !== true) continue;
    out[fd.id] = v;
  }
  return out;
}

function flagsDirty() {
  if (!S) return false;
  const cur = JSON.stringify(flagPayload());
  const init = {};
  for (const fd of S.flags_defs) {
    const v = (S.flags.values || {})[fd.id];
    if (v === undefined || v === null || v === "" || v === false) continue;
    init[fd.id] = v;
  }
  const unk = JSON.stringify(flagUnknown || []);
  const initUnk = JSON.stringify(S.flags.unknown_tokens || []);
  return cur !== JSON.stringify(init) || unk !== initUnk;
}

function dirtyTotal() {
  let n = Object.keys(dirtyOpts).length;
  if (dirtyRes) n++;
  n += Object.keys(dirtyKeys).length;
  if (flagsDirty()) n++;
  return n;
}

function applyState(st) {
  S = st;
  rebuildMeta();
  flagValues = { ...(S.flags.values || {}) };
  flagUnknown = [ ...(S.flags.unknown_tokens || []) ];
  updateHeader();
  render();
}

async function loadState(clearDirty = true) {
  const d = await api("/api/state");
  if (clearDirty) {
    dirtyOpts = {};
    dirtyRes = null;
    dirtyKeys = {};
    kbFilter = "";
  }
  applyState(d.state);
}

function updateHeader() {
  if (!S) return;
  $("versionChip").textContent = "v" + (S.app.version || "-");
  const admin = $("adminChip");
  admin.textContent = S.app.admin ? "admin" : "non admin (UAC)";
  admin.className = "chip " + (S.app.admin ? "ok" : "bad");
  const run = $("runningChip");
  run.textContent = S.app.game_running ? "gioco in esecuzione" : "gioco chiuso";
  run.className = "chip " + (S.app.game_running ? "warn" : "ok");
  const cfg = $("configChip");
  if (S.config && S.config.ok) {
    cfg.textContent = `config v0x${S.config.version.toString(16)} · ${S.config.length} byte`;
    cfg.className = "chip ok soft";
  } else {
    cfg.textContent = "config non valido";
    cfg.className = "chip bad";
  }
  const n = dirtyTotal();
  const badge = $("dirtyCount");
  badge.hidden = n === 0;
  badge.textContent = String(n);
  $("btnSave").disabled = n === 0 || busy;
  const errs = S.errors || [];
  const bar = $("errorsBar");
  bar.hidden = errs.length === 0;
  bar.textContent = errs.join("  ·  ");
}

/* ------------------------------------------------------------------ */
/* Navigazione                                                         */
/* ------------------------------------------------------------------ */

function setupNav() {
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      currentView = btn.dataset.view;
      document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
      render();
      window.scrollTo({ top: 0 });
    });
  });
  $("btnReload").addEventListener("click", async () => {
    if (dirtyTotal() > 0 && !confirm("Ci sono modifiche non salvate. Ricaricare dal disco e scartarle?")) return;
    try {
      await loadState(true);
      toast("ok", "File riletti dal disco");
    } catch (e) {
      toast("err", e.message);
    }
  });
  $("btnSave").addEventListener("click", saveAll);
  $("btnSaves").addEventListener("click", () => openFolder("saves"));
  $("btnGame").addEventListener("click", () => openFolder("game"));
}

async function openFolder(which) {
  try {
    await api("/api/open-folder", { which });
  } catch (e) {
    toast("err", e.message);
  }
}

async function saveAll() {
  if (busy || dirtyTotal() === 0) return;
  busy = true;
  updateHeader();
  const done = [];
  let lastState = null;
  try {
    if (Object.keys(dirtyOpts).length) {
      const d = await api("/api/options", { changes: dirtyOpts });
      dirtyOpts = {};
      lastState = d.state;
      done.push("opzioni giocatore");
    }
    if (dirtyRes) {
      const d = await api("/api/resolution", dirtyRes);
      dirtyRes = null;
      lastState = d.state;
      done.push("risoluzione");
    }
    if (Object.keys(dirtyKeys).length) {
      const kb = Object.entries(dirtyKeys).map(([action, key]) => ({ action, key }));
      const d = await api("/api/keybinds", { keybinds: kb });
      dirtyKeys = {};
      lastState = d.state;
      done.push("tasti");
    }
    if (flagsDirty()) {
      const d = await api("/api/flags", { flags: flagPayload(), unknown_tokens: flagUnknown });
      lastState = d.state;
      done.push(d.result.written ? "flag di avvio (CommandLine.txt)" : "CommandLine.txt svuotato");
    }
    if (lastState) applyState(lastState);
    toast("ok", "Salvato: " + done.join(", "));
  } catch (e) {
    toast("err", e.message);
    try { await loadState(true); } catch (_) { /* ignore */ }
  } finally {
    busy = false;
    updateHeader();
  }
}

/* ------------------------------------------------------------------ */
/* Render dispatcher                                                   */
/* ------------------------------------------------------------------ */

function render() {
  const main = $("main");
  if (!S) return;
  let html = "";
  switch (currentView) {
    case "overview": html = viewOverview(); break;
    case "options": html = viewOptions(); break;
    case "graphics": html = viewGraphics(); break;
    case "flags": html = viewFlags(); break;
    case "resolution": html = viewResolution(); break;
    case "keybinds": html = viewKeybinds(); break;
    case "reference": html = viewReference(); break;
    case "internal": html = viewInternal(); break;
    default: html = viewOverview();
  }
  main.innerHTML = html;
  bindView();
}

function bindView() {
  if (currentView === "options" || currentView === "graphics") {
    bindOptionControls($("main"));
    if (currentView === "graphics") bindPresets();
  } else if (currentView === "flags") {
    bindFlags();
  } else if (currentView === "resolution") {
    bindResolution();
  } else if (currentView === "keybinds") {
    bindKeybinds();
  } else if (currentView === "internal") {
    $("main").querySelectorAll("[data-restore-file]").forEach((btn) => {
      btn.addEventListener("click", () => restoreBackup(btn.dataset.restoreFile, btn.dataset.restoreName));
    });
  }
}

/* ------------------------------------------------------------------ */
/* HUD / generici                                                      */
/* ------------------------------------------------------------------ */

function tierLabel(t) {
  return { visible: "menu", advanced: "avanzata", hidden: "nascosta" }[t] || t;
}

function riskLabel(r) {
  return { basso: "rischio basso", medio: "rischio medio", alto: "rischio alto" }[r] || r;
}

function humanSize(n) {
  if (n === null || n === undefined) return "—";
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
  return (n / 1024 / 1024).toFixed(2) + " MB";
}

function decimalsFor(step) {
  if (!step || step >= 1) return 0;
  if (step >= 0.1) return 1;
  return 2;
}
function fmtNum(v, step) {
  const n = Number(v);
  if (!isFinite(n)) return "";
  return n.toFixed(decimalsFor(step));
}
function pct(v, min, max) {
  if (max === min) return 0;
  return Math.max(0, Math.min(100, ((v - min) / (max - min)) * 100));
}

function optValue(fid) {
  return Object.prototype.hasOwnProperty.call(dirtyOpts, fid) ? dirtyOpts[fid] : optMeta[fid].value;
}

function graphicsQualityLabel(idx) {
  return ["Bassa", "Media", "Alta", "Personalizzata"][idx] ?? String(idx);
}

/* ------------------------------------------------------------------ */
/* Vista: Panoramica                                                   */
/* ------------------------------------------------------------------ */

function viewOverview() {
  const c = S.config;
  let stats = "";
  if (c && c.ok) {
    const o = optMeta;
    const brightness = Math.round(Number(optValue("brightness")) * 100);
    const music = Math.round(Number(optValue("music")) * 100);
    stats = `
      <div class="stat-grid">
        <div class="stat"><div class="k">Qualità grafica</div><div class="v">${esc(graphicsQualityLabel(Number(optValue("graphicsquality"))))}</div></div>
        <div class="stat"><div class="k">Luminosità</div><div class="v">${brightness}<small>%</small></div></div>
        <div class="stat"><div class="k">Volume musica</div><div class="v">${music}<small>%</small></div></div>
        <div class="stat"><div class="k">Risoluzione</div><div class="v">${S.resolution.ok ? `${S.resolution.width}<small>×</small>${S.resolution.height}` : "—"}</div></div>
        <div class="stat"><div class="k">VSync</div><div class="v">${Number(optValue("vsync")) === 1 ? "On" : "Off"}</div></div>
        <div class="stat"><div class="k">Sottotitoli</div><div class="v">${optValue("subtitles") ? "Sì" : "No"}</div></div>
      </div>`;
  }
  const errors = (S.errors || []).length
    ? `<div class="card"><div class="card-head"><h2>Problemi rilevati</h2></div><ul class="notes-list">${S.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>`
    : "";
  const dumps = S.crash_dumps || [];
  const crashCard = dumps.length
    ? `<div class="card"><div class="card-head"><h2>Dump di crash presenti</h2><span class="sub">${dumps.length} file .dmp nella cartella salvataggi</span></div>
        <ul class="notes-list">${dumps.map((d) => `<li><code>${esc(d.name)}</code> — ${humanSize(d.size)}, ${esc(d.mtime || "—")}</li>`).join("")}</ul>
        <p class="card-note" style="margin-top:8px">Sono rapporti di crash generati dal gioco: la dashboard non li modifica né li cancella.</p></div>`
    : "";

  const flagCount = Object.keys(flagPayload()).length;

  return `
  <div class="view-head">
    <div>
      <h1>Panoramica</h1>
      <p>Alan Wake (EGS 01.07.33.72514) · opzioni lette e scritte direttamente nei file del gioco, con backup automatico prima di ogni salvataggio.</p>
    </div>
  </div>
  ${errors}
  ${crashCard}
  <div class="card">
    <div class="card-head"><h2>Stato attuale</h2><span class="sub">${c && c.ok ? `aggiornato ${esc(c.mtime || "")}` : ""}</span></div>
    ${stats || `<div class="empty-box">File <code>config</code> non leggibile: ${esc(c && c.error || "assente")}</div>`}
  </div>

  <div class="grid-2">
    <div class="card">
      <div class="card-head"><h2>Percorsi</h2></div>
      <dl class="kv">
        <dt>Salvataggi / config</dt><dd>${esc(S.paths.save_dir)}</dd>
        <dt>Installazione gioco</dt><dd>${esc(S.paths.game_dir)}</dd>
        <dt>File config</dt><dd>${esc(S.paths.config)}</dd>
        <dt>CommandLine.txt</dt><dd>${esc(S.paths.commandline)}</dd>
        <dt>Backup dashboard</dt><dd>${esc(S.paths.backups)}</dd>
      </dl>
    </div>
    <div class="card">
      <div class="card-head"><h2>Accesso e avvio</h2></div>
      <dl class="kv">
        <dt>Permessi admin</dt><dd class="plain">${S.app.admin ? "<span class='chip ok'>attivi</span>" : "<span class='chip bad'>assenti</span> — avvia con launch.bat (UAC) per salvare su OneDrive"}</dd>
        <dt>Processo gioco</dt><dd class="plain">${S.app.game_running ? "<span class='chip warn'>alanwake.exe attivo</span> — il salvataggio è bloccato finché non lo chiudi" : "<span class='chip ok'>chiuso</span>"}</dd>
        <dt>Flag di avvio attivi</dt><dd class="plain">${flagCount ? `${flagCount} flag in CommandLine.txt` : "nessuno"}</dd>
        <dt>File risoluzione</dt><dd class="plain">${S.resolution.ok ? `${S.resolution.width}×${S.resolution.height}, ${S.resolution.fullscreen ? "fullscreen" : "finestra"}` : "non valido"}</dd>
        <dt>Keybind</dt><dd class="plain">${S.keybinds.items ? S.keybinds.items.length : 0} azioni</dd>
      </dl>
      <div class="row-inline" style="margin-top:12px">
        <button class="btn sm" onclick="goTo('options')">Opzioni di gioco</button>
        <button class="btn sm" onclick="goTo('graphics')">Grafica</button>
        <button class="btn sm" onclick="goTo('flags')">Flag nascosti</button>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="card-head"><h2>File nella cartella salvataggi</h2><span class="sub">${esc(S.paths.save_dir)}</span></div>
    ${saveDirFilesTable()}
  </div>`;
}

function goTo(view) {
  const btn = document.querySelector(`.nav-item[data-view="${view}"]`);
  if (btn) btn.click();
}

function saveDirFilesTable() {
  const files = S.save_dir_files || [];
  if (!files.length) return `<div class="empty-box">Nessun file leggibile nella cartella salvataggi.</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Nome</th><th>Tipo</th><th>Dimensione</th><th>Modificato</th></tr></thead><tbody>
    ${files.map((f) => `<tr><td class="mono">${esc(f.name)}</td><td>${f.dir ? "cartella" : "file"}</td><td>${humanSize(f.size)}</td><td class="muted">${esc(f.mtime || "—")}</td></tr>`).join("")}
  </tbody></table></div>`;
}

/* ------------------------------------------------------------------ */
/* Opzioni (audio, gameplay) e Grafica                                 */
/* ------------------------------------------------------------------ */

function fieldRow(f) {
  const tier = `<span class="badge ${esc(f.tier)}">${tierLabel(f.tier)}</span>`;
  let ctrl = "";
  if (f.kind === "bool") {
    ctrl = `<label class="switch"><input type="checkbox" data-fid="${esc(f.id)}" data-kind="bool"><span class="track"></span><span class="state-label" data-label="${esc(f.id)}"></span></label>`;
  } else if (f.choices) {
    ctrl = `<select data-fid="${esc(f.id)}" data-kind="${esc(f.kind)}">${f.choices.map((c) => `<option value="${esc(c.value)}">${esc(c.label)}</option>`).join("")}</select>`;
  } else if (f.kind === "float") {
    ctrl = `<input type="range" data-fid="${esc(f.id)}" data-kind="float" min="${f.min}" max="${f.max}" step="${f.step}">
            <input type="number" class="num" data-fid-num="${esc(f.id)}" min="${f.min}" max="${f.max}" step="${f.step}">
            <span class="val-bubble" data-bubble="${esc(f.id)}"></span>`;
  } else if (f.kind === "int") {
    ctrl = `<input type="number" class="num" data-fid="${esc(f.id)}" data-kind="int" min="${f.min}" max="${f.max}" step="1">`;
  } else if (f.kind === "string") {
    ctrl = `<input type="text" data-fid="${esc(f.id)}" data-kind="string" maxlength="${f.maxlength}" style="width:100%" spellcheck="false">`;
  }
  const def = typeof f.default === "boolean" ? (f.default ? "Sì" : "No") : f.default;
  return `<div class="opt-row">
    <div class="opt-label">
      <div class="opt-name">${esc(f.label)} ${tier} <code class="muted tiny">${esc(f.id)}</code></div>
      <div class="opt-help">${esc(f.help)}</div>
    </div>
    <div class="opt-ctrl">${ctrl}</div>
    <button class="opt-reset" data-reset="${esc(f.id)}" title="Riporta al valore predefinito (${esc(String(def))})">default ${esc(String(def))}</button>
  </div>`;
}

function initOptionControlsIn(scope) {
  scope.querySelectorAll("[data-fid],[data-fid-num],[data-reset]").forEach((el) => {
    const fid = el.dataset.fid || el.dataset.fidNum || el.dataset.reset;
    if (fid && optMeta[fid]) syncOptControls(fid);
  });
}

function fieldsCard(title, sub, fields) {
  return `<div class="card">
    <div class="card-head"><h2>${esc(title)}</h2><span class="sub">${esc(sub || "")}</span></div>
    <div class="opt-list">${fields.map(fieldRow).join("")}</div>
  </div>`;
}

function viewOptions() {
  if (!S.config || !S.config.ok) {
    return `<div class="view-head"><div><h1>Opzioni di gioco</h1></div></div>
      <div class="empty-box">config non leggibile: ${esc(S.config && S.config.error || "")}</div>`;
  }
  const groups = Object.fromEntries(S.config.groups.map((g) => [g.id, g.fields]));
  const audio = groups.audio || [];
  const gameplay = groups.gameplay || [];
  return `
  <div class="view-head">
    <div>
      <h1>Opzioni di gioco</h1>
      <p>Audio, sottotitoli, controlli e opzioni avanzate. I nomi in codice (es. <code>mousesensitivityx</code>) sono quelli usati dal menu del gioco. Le modifiche restano in sospeso finché non premi <b>Salva</b>.</p>
    </div>
  </div>
  ${fieldsCard("Audio", "volumi e doppiaggio", audio)}
  ${fieldsCard("Gioco e controlli", "sottotitoli, mouse, vibrazione", gameplay)}`;
}

function viewGraphics() {
  if (!S.config || !S.config.ok) {
    return `<div class="view-head"><div><h1>Grafica</h1></div></div>
      <div class="empty-box">config non leggibile: ${esc(S.config && S.config.error || "")}</div>`;
  }
  const groups = Object.fromEntries(S.config.groups.map((g) => [g.id, g.fields]));
  const video = groups.video || [];
  const current = Number(optValue("graphicsquality"));
  return `
  <div class="view-head">
    <div>
      <h1>Grafica e schermo</h1>
      <p>Preset e parametri individuali (usati dal preset <b>Personalizzata</b>). I preset corrispondono ai valori decompilati dal binario; applicarli scrive subito <code>config</code> con backup automatico.</p>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h2>Preset grafici rapidi</h2><span class="sub">scrittura immediata su config</span></div>
    <div class="preset-row">
      <button class="btn ${current === 0 ? "active" : ""}" data-preset="low">Bassa</button>
      <button class="btn ${current === 1 ? "active" : ""}" data-preset="medium">Media</button>
      <button class="btn ${current === 2 ? "active" : ""}" data-preset="high">Alta</button>
      <span class="hint">Preset attuale nel file: <b>${esc(graphicsQualityLabel(Number(optMeta.graphicsquality.value)))}</b></span>
    </div>
    <p class="card-note" style="margin-top:10px">Bassa: ombre/backdrop minimi, niente SSAO/SSAA, LOD 50, erba 15. Media: shadow 1, SSAO 0, MSAA 4x, aniso 4x, LOD 70, erba 20. Alta: SSAO 3, SSAA, aniso 8x, LOD 100, erba 25.</p>
  </div>
  ${fieldsCard("Opzioni video", "qualità, effetti, sincronia", video)}`;
}

function bindOptionControls(scope) {
  initOptionControlsIn(scope);
  scope.querySelectorAll("[data-fid]").forEach((el) => {
    const fid = el.dataset.fid;
    const f = optMeta[fid];
    if (!f) return;
    const evt = (f.kind === "bool" || f.choices) ? "change" : "input";
    el.addEventListener(evt, () => {
      let v;
      if (f.kind === "bool") v = !!el.checked;
      else if (f.choices) v = Number(el.value);
      else if (f.kind === "int") { v = parseInt(el.value, 10); if (Number.isNaN(v)) return; }
      else if (f.kind === "float") { v = parseFloat(el.value); if (Number.isNaN(v)) return; }
      else v = el.value;
      setDirtyOpt(fid, v);
    });
  });
  scope.querySelectorAll("[data-fid-num]").forEach((el) => {
    const fid = el.dataset.fidNum;
    const f = optMeta[fid];
    if (!f) return;
    el.addEventListener("input", () => {
      const v = parseFloat(el.value);
      if (Number.isNaN(v)) return;
      setDirtyOpt(fid, v);
    });
  });
  scope.querySelectorAll("[data-reset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const fid = btn.dataset.reset;
      const f = optMeta[fid];
      if (!f) return;
      setDirtyOpt(fid, f.default);
    });
  });
}

function isSameValue(f, a, b) {
  if (f.kind === "float") return Math.abs(Number(a) - Number(b)) < 1e-9;
  return a === b;
}

function setDirtyOpt(fid, val) {
  const f = optMeta[fid];
  if (isSameValue(f, val, f.value)) delete dirtyOpts[fid];
  else dirtyOpts[fid] = val;
  syncOptControls(fid);
  updateHeader();
}

function syncOptControls(fid) {
  const f = optMeta[fid];
  if (!f) return;
  const val = optValue(fid);
  document.querySelectorAll(`[data-fid="${fid}"]`).forEach((el) => {
    if (f.kind === "bool") el.checked = !!val;
    else if (f.choices) el.value = String(val);
    else if (f.kind === "float" && el.type === "range") {
      el.value = String(val);
      el.style.setProperty("--pct", pct(Number(val), f.min, f.max) + "%");
    } else el.value = String(val);
  });
  document.querySelectorAll(`[data-fid-num="${fid}"]`).forEach((el) => {
    if (document.activeElement !== el) el.value = fmtNum(val, f.step);
  });
  document.querySelectorAll(`[data-bubble="${fid}"]`).forEach((el) => {
    el.textContent = fmtNum(val, f.step);
  });
  document.querySelectorAll(`[data-label="${fid}"]`).forEach((el) => {
    el.textContent = (val === true || val === 1) ? "Sì" : "No";
    if (f.kind === "bool") el.textContent = val ? "Sì" : "No";
  });
  document.querySelectorAll(`[data-reset="${fid}"]`).forEach((el) => {
    el.disabled = isSameValue(f, val, f.default);
  });
}

async function applyPreset(preset) {
  if (busy) return;
  if (!confirm("Applicare il preset grafico? Verrà scritto subito su config (backup automatico) e verranno scartate eventuali modifiche non salvate alle opzioni.")) return;
  busy = true;
  updateHeader();
  try {
    const d = await api("/api/preset", { preset });
    dirtyOpts = {};
    applyState(d.state);
    toast("ok", "Preset grafico applicato e salvato (backup creato)");
  } catch (e) {
    toast("err", e.message);
    try { await loadState(true); } catch (_) {}
  } finally {
    busy = false;
    updateHeader();
  }
}

function bindPresets() {
  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.dataset.preset));
  });
}

/* ------------------------------------------------------------------ */
/* Vista: Avvio avanzato (flag nascosti)                               */
/* ------------------------------------------------------------------ */

function buildPreview() {
  const tokens = [];
  for (const fd of S.flags_defs) {
    const v = flagValues[fd.id];
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (fd.kind === "bool") {
      if (v === true) tokens.push("-" + fd.flag);
    } else if (fd.kind === "choice") {
      tokens.push(`-${fd.flag.replace("{value}", String(v))}`);
    } else if (fd.kind === "int") {
      tokens.push(`-${fd.flag.replace("{value}", String(parseInt(v, 10)))}`);
    } else if (fd.kind === "float") {
      tokens.push(`-${fd.flag.replace("{value}", String(Number(v)))}`);
    }
  }
  for (const t of flagUnknown || []) tokens.push(t);
  return tokens.join(" ");
}

function flagRow(fd) {
  const val = flagValues[fd.id];
  let ctrl = "";
  if (fd.kind === "bool") {
    ctrl = `<label class="switch"><input type="checkbox" data-flag="${esc(fd.id)}" ${val === true ? "checked" : ""}><span class="track"></span><span class="state-label" data-flag-label="${esc(fd.id)}">${val === true ? "Sì" : "No"}</span></label>`;
  } else if (fd.kind === "choice") {
    ctrl = `<select data-flag="${esc(fd.id)}">${(fd.choices || []).map((c) => `<option value="${esc(c)}" ${String(val ?? "") === c ? "selected" : ""}>${c === "" ? "— non forzare —" : esc(c)}</option>`).join("")}</select>`;
  } else {
    const inputType = fd.kind === "int" ? "number" : "number";
    const extra = fd.kind === "int" ? `min="${fd.min}" max="${fd.max}" step="1"` : `min="${fd.min}" max="${fd.max}" step="0.01"`;
    ctrl = `<input type="${inputType}" class="num" style="width:120px" data-flag="${esc(fd.id)}" ${extra} value="${val ?? ""}" placeholder="${esc(fd.placeholder || "")}">`;
  }
  const flagText = fd.flag.replace("{value}", fd.arg === "float" ? "1.0" : fd.arg === "num" ? "N" : "…");
  return `<div class="flag-row">
    <div class="opt-label">
      <div class="opt-name">${esc(fd.label)} <span class="badge risk-${esc(fd.risk)}">${riskLabel(fd.risk)}</span></div>
      <div class="opt-help">${esc(fd.help)}</div>
    </div>
    <div class="opt-ctrl">${ctrl}</div>
    <code class="muted tiny">-${esc(flagText)}</code>
  </div>`;
}

function viewFlags() {
  const cats = [];
  for (const fd of S.flags_defs) {
    let c = cats.find((x) => x.name === fd.category);
    if (!c) { c = { name: fd.category, defs: [] }; cats.push(c); }
    c.defs.push(fd);
  }
  const raw = S.flags.exists ? (S.flags.raw_text || "").trim() : "";
  return `
  <div class="view-head">
    <div>
      <h1>Avvio avanzato — flag nascosti</h1>
      <p>Flag letti dal parser di <code>alanwake.exe</code> (funzione <code>FUN_00401070</code>). La dashboard li scrive in <code>CommandLine.txt</code> accanto ad <code>alanwake.exe</code>: il gioco lo legge all'avvio quando non riceve argomenti.</p>
    </div>
  </div>

  <div class="card">
    <div class="card-head"><h2>CommandLine.txt</h2><span class="sub mono">${esc(S.paths.commandline)}</span></div>
    <p class="card-note">Contenuto generato (max ${255} byte, scritto su una riga):</p>
    <div class="cmd-preview empty" id="cmdPreview">(nessun flag)</div>
    <div class="row-inline" style="margin-top:10px">
      <span class="hint" id="cmdLen">0 / 255 byte</span>
      <span class="spacer"></span>
      <span class="hint">File attuale: ${S.flags.exists ? (raw ? `<code>${esc(raw)}</code>` : "esiste ma è vuoto") : "assente"}</span>
    </div>
    ${flagUnknown.length ? `<p class="card-note warn" style="margin-top:10px">Token non riconosciuti preservati nel file: <code>${esc(flagUnknown.join(" "))}</code></p>` : ""}
  </div>

  <div class="card">
    ${cats.map((c) => `<div class="flag-cat">
      <div class="flag-cat-title">${esc(c.name)}</div>
      ${c.defs.map(flagRow).join("")}
    </div>`).join("")}
    <p class="card-note" style="margin-top:10px">I flag con <span class="badge risk-high">rischio alto</span> possono cambiare menu, camera o dati dell'account: usali consapevolmente. <code>-developermenu</code> abilita il menu sviluppatore.</p>
  </div>`;
}

function updateFlagPreview() {
  const text = buildPreview();
  const el = $("cmdPreview");
  if (!el) return;
  el.textContent = text || "(nessun flag)";
  el.classList.toggle("empty", !text);
  const len = new TextEncoder().encode(text).length;
  const lenEl = $("cmdLen");
  if (lenEl) {
    lenEl.textContent = `${len} / 255 byte`;
    lenEl.style.color = len > 255 ? "var(--danger)" : "";
  }
}

function bindFlags() {
  document.querySelectorAll("[data-flag]").forEach((el) => {
    const fid = el.dataset.flag;
    const fd = S.flags_defs.find((f) => f.id === fid);
    if (!fd) return;
    const evt = fd.kind === "bool" ? "change" : "input";
    el.addEventListener(evt, () => {
      if (fd.kind === "bool") {
        if (el.checked) flagValues[fid] = true; else delete flagValues[fid];
        document.querySelectorAll(`[data-flag-label="${fid}"]`).forEach((l) => l.textContent = el.checked ? "Sì" : "No");
      } else {
        const raw = el.value.trim();
        if (raw === "") delete flagValues[fid];
        else {
          const num = Number(raw);
          if (fd.kind === "choice") flagValues[fid] = raw;
          else if (Number.isNaN(num)) { /* lascia il valore grezzo: il server rifiutera' */ flagValues[fid] = raw; }
          else flagValues[fid] = num;
        }
      }
      updateFlagPreview();
      updateHeader();
    });
  });
  updateFlagPreview();
}

/* ------------------------------------------------------------------ */
/* Vista: Risoluzione                                                  */
/* ------------------------------------------------------------------ */

const COMMON_RES = [
  [1280, 720], [1366, 768], [1600, 900], [1920, 1080], [1920, 1200],
  [2560, 1440], [2560, 1600], [3440, 1440], [3840, 2160], [1024, 768], [800, 600],
];

function viewResolution() {
  const r = S.resolution;
  if (!r.exists) {
    return `<div class="view-head"><div><h1>Risoluzione</h1></div></div>
      <div class="empty-box">resolution.xml non trovato in ${esc(S.paths.resolution)}</div>`;
  }
  const cur = dirtyRes || { width: r.width, height: r.height, fullscreen: r.fullscreen };
  return `
  <div class="view-head">
    <div>
      <h1>Risoluzione e schermo</h1>
      <p>Valori scritti in <code>resolution.xml</code>. Vanno bene anche se il gioco è chiuso; se è aperto il salvataggio viene bloccato.</p>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h2>Impostazioni</h2><span class="sub mono">${esc(S.paths.resolution)}</span></div>
    <div class="grid-3">
      <label class="field"><span class="opt-help">Preset</span><br>
        <select id="resPreset" style="width:100%">
          <option value="">— scegli —</option>
          ${COMMON_RES.map(([w, h]) => `<option value="${w}x${h}" ${w === cur.width && h === cur.height ? "selected" : ""}>${w} × ${h}</option>`).join("")}
        </select>
      </label>
      <label class="field"><span class="opt-help">Larghezza (px)</span><br>
        <input type="number" id="resW" min="640" max="7680" step="1" value="${cur.width}" style="width:100%">
      </label>
      <label class="field"><span class="opt-help">Altezza (px)</span><br>
        <input type="number" id="resH" min="480" max="4320" step="1" value="${cur.height}" style="width:100%">
      </label>
    </div>
    <div style="margin-top:14px">
      <label class="switch"><input type="checkbox" id="resFull" ${cur.fullscreen ? "checked" : ""}><span class="track"></span><span class="state-label" id="resFullLabel">${cur.fullscreen ? "Schermo intero" : "Finestra"}</span></label>
    </div>
    <p class="card-note" style="margin-top:12px">Nota: la modalità finestra richiede anche il flag di avvio <code>-window</code> (vedi Avvio avanzato).</p>
  </div>
  <div class="card">
    <div class="card-head"><h2>File attuale</h2></div>
    <pre class="cmd-preview" style="white-space:pre-wrap">${esc(r.raw || "")}</pre>
  </div>`;
}

function readResInputs() {
  const w = parseInt($("resW").value, 10);
  const h = parseInt($("resH").value, 10);
  const full = $("resFull").checked ? 1 : 0;
  if (!Number.isFinite(w) || !Number.isFinite(h)) return;
  const r = S.resolution;
  if (w === r.width && h === r.height && full === r.fullscreen) dirtyRes = null;
  else dirtyRes = { width: w, height: h, fullscreen: full };
  const lbl = $("resFullLabel");
  if (lbl) lbl.textContent = full ? "Schermo intero" : "Finestra";
  const sel = $("resPreset");
  if (sel) {
    const match = COMMON_RES.find(([pw, ph]) => pw === w && ph === h);
    sel.value = match ? `${match[0]}x${match[1]}` : "";
  }
  updateHeader();
}

function bindResolution() {
  const w = $("resW"), h = $("resH"), full = $("resFull"), sel = $("resPreset");
  if (!w) return;
  w.addEventListener("input", readResInputs);
  h.addEventListener("input", readResInputs);
  full.addEventListener("change", readResInputs);
  sel.addEventListener("change", () => {
    if (!sel.value) return;
    const [pw, ph] = sel.value.split("x").map(Number);
    w.value = pw; h.value = ph;
    readResInputs();
  });
}

/* ------------------------------------------------------------------ */
/* Vista: Tasti                                                        */
/* ------------------------------------------------------------------ */

function viewKeybinds() {
  const items = S.keybinds.items || [];
  if (!items.length) {
    return `<div class="view-head"><div><h1>Tasti</h1></div></div>
      <div class="empty-box">keybinds.xml assente o vuoto: ${esc(S.paths.keybinds)}</div>`;
  }
  return `
  <div class="view-head">
    <div>
      <h1>Tasti (keybinds.xml)</h1>
      <p>Codici tasto in esadecimale come usati dal gioco (es. <code>0x39</code> = spazio, <code>0x100</code>/<code>0x101</code>/<code>0x102</code> = pulsanti mouse). Modifica il valore e premi <b>Salva</b>.</p>
    </div>
    <input type="search" id="kbSearch" placeholder="Filtra azioni…" value="${esc(kbFilter)}" style="min-width:220px">
  </div>
  <div class="card">
    <div class="table-wrap"><table>
      <thead><tr><th>Azione</th><th>Codice tasto</th><th>Stato</th></tr></thead>
      <tbody id="kbBody">${kbRows()}</tbody>
    </table></div>
  </div>`;
}

function kbRows() {
  const items = S.keybinds.items || [];
  const q = kbFilter.trim().toLowerCase();
  return items.filter((it) => !q || it.action.toLowerCase().includes(q) || it.key.toLowerCase().includes(q))
    .map((it) => {
      const val = Object.prototype.hasOwnProperty.call(dirtyKeys, it.action) ? dirtyKeys[it.action] : it.key;
      const dirty = Object.prototype.hasOwnProperty.call(dirtyKeys, it.action);
      return `<tr>
        <td class="mono">${esc(it.action)}</td>
        <td><input type="text" class="hex" data-kb-action="${esc(it.action)}" value="${esc(val)}" spellcheck="false"></td>
        <td>${dirty ? `<span class="badge risk-medium">modificato</span>` : `<span class="muted tiny">originale</span>`}</td>
      </tr>`;
    }).join("") || `<tr><td colspan="3" class="muted">Nessuna azione corrisponde al filtro.</td></tr>`;
}

function bindKeybinds() {
  const body = $("kbBody");
  const search = $("kbSearch");
  const wire = () => {
    body.querySelectorAll("[data-kb-action]").forEach((el) => {
      const action = el.dataset.kbAction;
      const orig = (S.keybinds.items.find((x) => x.action === action) || {}).key || "";
      el.addEventListener("input", () => {
        const v = el.value.trim();
        if (v.toLowerCase() === orig.toLowerCase()) delete dirtyKeys[action];
        else dirtyKeys[action] = v;
        const cell = el.closest("tr").lastElementChild;
        if (cell) cell.innerHTML = Object.prototype.hasOwnProperty.call(dirtyKeys, action)
          ? `<span class="badge risk-medium">modificato</span>` : `<span class="muted tiny">originale</span>`;
        updateHeader();
      });
    });
  };
  wire();
  if (search) {
    search.addEventListener("input", () => {
      kbFilter = search.value;
      body.innerHTML = kbRows();
      wire();
    });
  }
}

/* ------------------------------------------------------------------ */
/* Vista: Console & cheat                                              */
/* ------------------------------------------------------------------ */

function chips(list, cls = "") {
  return `<div class="ref-chips">${list.map((x) => `<span class="ref-chip ${cls}">${esc(x)}</span>`).join("")}</div>`;
}

function viewReference() {
  const ref = S.reference;
  return `
  <div class="view-head">
    <div>
      <h1>Console e cheat</h1>
      <p>Riferimenti trovati nel binario del gioco: non sono applicati automaticamente dalla dashboard, ma sono utili se abiliti il menu sviluppatore / console con i flag di avvio.</p>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h2>Cheat di gioco</h2><span class="sub">stringhe <code>cheat_*</code> nel binario</span></div>
    <div class="table-wrap"><table>
      <thead><tr><th>Stringa</th><th>Effetto</th></tr></thead>
      <tbody>${ref.cheats.map((c) => `<tr><td class="mono">${esc(c.token)}</td><td>${esc(c.desc)}</td></tr>`).join("")}</tbody>
    </table></div>
  </div>
  <div class="card">
    <div class="card-head"><h2>Comandi debug / cheat engine</h2><span class="sub">${S.config ? "opzioni debug e cheat trovate nel binario" : ""}</span></div>
    ${chips(ref.debug_commands, "cheat")}
  </div>
  <div class="grid-2">
    <div class="card">
      <div class="card-head"><h2>Comandi di menu</h2></div>
      ${chips(ref.menu_commands)}
    </div>
    <div class="card">
      <div class="card-head"><h2>Chiavi di progresso</h2></div>
      ${chips(ref.progress_keys)}
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h2>Note sulla console</h2></div>
    <ul class="notes-list">${ref.console_notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
  </div>`;
}

/* ------------------------------------------------------------------ */
/* Vista: Dati interni & backup                                        */
/* ------------------------------------------------------------------ */

function viewInternal() {
  const c = S.config;
  let internalHtml = "";
  if (c && c.ok) {
    const it = c.internal;
    const lists = it.lists;
    const groupRows = it.collectibles.map((g) => `<tr><td class="mono">${esc(g.name)}</td><td>${g.count}</td><td class="mono muted">${g.values.length ? esc(g.values.slice(0, 24).join(" ")) : "—"}</td></tr>`).join("");
    internalHtml = `
    <div class="card">
      <div class="card-head"><h2>Campi sconosciuti (sola lettura)</h2><span class="sub">preservati byte per byte</span></div>
      <dl class="kv">
        <dt>unknown_flag_134</dt><dd>${esc(String(it.unknown.unknown_flag_134))}</dd>
        <dt>unknown_flag_135</dt><dd>${esc(String(it.unknown.unknown_flag_135))}</dd>
        <dt>unknown_byte_208</dt><dd>${esc(String(it.unknown.unknown_byte_208))}</dd>
        <dt>reserved floats</dt><dd>${esc(JSON.stringify(it.reserved.floats))}</dd>
        <dt>reserved ints</dt><dd>${esc(JSON.stringify(it.reserved.ints))}</dd>
        <dt>profile_ints (11)</dt><dd>${esc(JSON.stringify(it.profile_ints))}</dd>
        <dt>list_a1</dt><dd>${esc(JSON.stringify(lists.list_a1))}</dd>
        <dt>list_a2</dt><dd>${esc(JSON.stringify(lists.list_a2))}</dd>
        <dt>list_a3</dt><dd>${esc(JSON.stringify(lists.list_a3))}</dd>
        <dt>list_a4 (ushort)</dt><dd>${esc(JSON.stringify(lists.list_a4))}</dd>
        <dt>list_a5</dt><dd>${esc(JSON.stringify(lists.list_a5))}</dd>
      </dl>
    </div>
    <div class="card">
      <div class="card-head"><h2>Collezionabili / progressi</h2><span class="sub">categorie nel file config — sola lettura</span></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Categoria</th><th>Elementi</th><th>Valori</th></tr></thead>
        <tbody>${groupRows || `<tr><td colspan="3" class="muted">nessun dato</td></tr>`}</tbody>
      </table></div>
    </div>`;
  } else {
    internalHtml = `<div class="empty-box">config non leggibile</div>`;
  }

  const backupSections = Object.entries(S.backups || {}).map(([key, items]) => {
    if (!items.length) return "";
    return `<div style="margin-bottom:14px">
      <div class="flag-cat-title">${esc(key)}</div>
      <div class="table-wrap"><table>
        <thead><tr><th>Backup</th><th>Dimensione</th><th>Data</th><th></th></tr></thead>
        <tbody>${items.map((b) => `<tr>
          <td class="mono">${esc(b.name)}</td>
          <td>${humanSize(b.size)}</td>
          <td class="muted">${esc(b.mtime)}</td>
          <td><button class="btn sm ghost" data-restore-file="${esc(key)}" data-restore-name="${esc(b.name)}">Ripristina</button></td>
        </tr>`).join("")}</tbody>
      </table></div>
    </div>`;
  }).join("");

  return `
  <div class="view-head">
    <div>
      <h1>Dati interni &amp; backup</h1>
      <p>Campi del file <code>config</code> che la dashboard non modifica (progressi, collezionabili, dati sconosciuti) e copie di sicurezza create prima di ogni scrittura.</p>
    </div>
  </div>
  ${internalHtml}
  <div class="card">
    <div class="card-head"><h2>Backup automatici</h2><span class="sub">cartella backups\\&lt;file&gt;\\ della dashboard</span></div>
    ${backupSections || `<div class="empty-box">Nessun backup ancora: verrà creato al primo salvataggio.</div>`}
  </div>`;
}

async function restoreBackup(fileKey, backupName) {
  if (!confirm(`Ripristinare il backup ${backupName} su ${fileKey}?\nIl file attuale verrà prima copiato a sua volta nel backup.`)) return;
  busy = true;
  updateHeader();
  try {
    const d = await api("/api/restore", { file: fileKey, backup: backupName });
    dirtyOpts = {}; dirtyRes = null; dirtyKeys = {};
    applyState(d.state);
    toast("ok", `Ripristinato ${backupName}`);
  } catch (e) {
    toast("err", e.message);
    try { await loadState(true); } catch (_) {}
  } finally {
    busy = false;
    updateHeader();
  }
}

/* ------------------------------------------------------------------ */
/* Avvio                                                               */
/* ------------------------------------------------------------------ */

window.addEventListener("DOMContentLoaded", async () => {
  setupNav();
  try {
    await loadState(true);
  } catch (e) {
    $("main").innerHTML = `<div class="empty-box">Impossibile contattare il server: ${esc(e.message)}</div>`;
  }
});

window.goTo = goTo;
