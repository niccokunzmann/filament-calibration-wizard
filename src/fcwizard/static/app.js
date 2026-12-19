// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nicco Kunzmann
// Filament calibration wizard: a small single-page app (hash routes) on top of the JSON API.
const main = document.getElementById("main");
const crumbs = document.getElementById("crumbs");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

async function api(path, opts = {}) {
  const r = await fetch("/api" + path, {headers: {"Content-Type": "application/json"}, ...opts});
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (e) { /* not JSON */ }
    throw new Error(msg);
  }
  return r.json();
}

function setCrumbs(parts) {
  crumbs.innerHTML = parts.map(([t, h]) => h ? `<a href="${h}">${esc(t)}</a>` : esc(t)).join(" › ");
}

function fail(e) { main.innerHTML = `<div class="card bad">${esc(e.message || e)}</div>`; }

// ------------------------------------------------------------------ home: filaments
async function home() {
  setCrumbs([]);
  const [projects, printers, info] = await Promise.all([api("/projects"), api("/printers"), api("/info")]);
  document.getElementById("version").textContent = "Version " + info.version;
  main.innerHTML = `
    <h1>Calibrate a filament</h1>
    <p>Every new filament (brand, type, even colour) prints a little differently. This walks you through
    the guide step by step: measure, print a small test, look at it, enter what you see, and get the slicer
    settings at the end. Every G-code is checked by a safety audit before you can download it.</p>
    <div class="card"><h2>New filament</h2>
      <form id="new" class="grid">
        <div><label>Name</label><input name="name" required placeholder="Geeetech Wood PLA walnut"></div>
        <div><label>Brand</label><input name="brand"></div>
        <div><label>Type</label><select name="type">${info.filament_types.map((t) => `<option>${esc(t)}</option>`).join("")}</select></div>
        <div><label>Colour</label><input name="color"></div>
        <div><label>Printer</label><select name="printer">${printers.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("")}</select></div>
        <div><label>Link (shop, data sheet)</label><input name="link" type="url"></div>
        <div><label>&nbsp;</label><button>Start</button></div>
      </form></div>
    <h2>Your filaments</h2>
    ${projects.length ? "" : '<p class="muted">None yet.</p>'}
    <div class="grid">${projects.map((p) => `<a class="card" href="#/f/${esc(p.id)}" style="text-decoration:none;color:inherit">
      <b>${esc(p.name)}</b><br><span class="muted">${esc(p.type)} ${esc(p.color || "")} · ${esc(p.printer)}</span><br>
      <span class="badge ${p.done ? "started" : ""}">${p.done} steps done</span></a>`).join("")}</div>`;
  document.getElementById("new").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const p = await api("/projects", {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(ev.target)))});
      location.hash = "#/f/" + p.id;
    } catch (e) { await ask(e.message, {ok: "OK", cancel: null}); }
  };
}

// ------------------------------------------------------------------ a filament: the steps
async function project(pid) {
  const p = await api("/projects/" + pid);
  setCrumbs([[p.name, null]]);
  const guide = p.step_list.filter((s) => !s.extra), extra = p.step_list.filter((s) => s.extra);
  const item = (s, i) => `<li class="${s.status}"><span class="num">${i}</span>
      <a href="#/f/${esc(pid)}/${s.id}">${esc(s.title)}${s.optional ? ' <span class="muted">(optional)</span>' : ""}</a>
      <span class="badge">${s.kind === "print" ? "test print" : "measure"}</span>
      ${(s.gains || []).map((g) => `<span class="gain">${esc(g)}</span>`).join("")}
      <span class="badge ${s.status}">${s.status === "todo" ? "to do" : s.status}</span></li>`;
  const settings = Object.entries(p.settings);
  main.innerHTML = `
    <h1>${esc(p.name)}</h1>
    <p class="muted">${esc(p.brand || "")} ${esc(p.type)} ${esc(p.color || "")} on the ${esc(p.printer_profile.name)}
      ${p.link ? `· <a href="${esc(p.link)}" rel="noopener noreferrer">link</a>` : ""}</p>
    <h2>Steps</h2><ol class="steps">${guide.map((s, i) => item(s, i + 1)).join("")}</ol>
    <h2>More tests</h2><ol class="steps">${extra.map((s, i) => item(s, "+")).join("")}</ol>
    <h2>Settings found so far</h2>
    ${settings.length ? `<table>${settings.map(([k, v]) => `<tr><td>${esc(k.replaceAll("_", " "))}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table>` : '<p class="muted">Nothing yet.</p>'}
    <p class="row"><a class="button" href="/api/projects/${esc(pid)}/export.yaml">Download the profile (YAML)</a>
      <button class="secondary" id="del">Delete this filament</button></p>
    <div class="card muted">${esc(p.printer_profile.notes || "")}</div>`;
  document.getElementById("del").onclick = async () => {
    if (!(await ask(`Delete “${p.name}” and all its results?`, {ok: "Delete", danger: true}))) return;
    await api("/projects/" + pid, {method: "DELETE"});
    location.hash = "#/";
  };
}

// ------------------------------------------------------------------ one step
function inputFor(f, value) {
  const v = value ?? "";
  if (f.type === "select") return `<select name="${f.name}">${f.choices.map((c) => `<option ${c === v ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
  if (f.type === "text" && f.name === "notes") return `<textarea name="${f.name}">${esc(v)}</textarea>`;
  const num = f.type === "float" || f.type === "int";
  return `<input name="${f.name}" value="${esc(v)}" ${num ? 'inputmode="decimal"' : ""} ${f.min != null ? `min="${f.min}"` : ""} ${f.max != null ? `max="${f.max}"` : ""}>`;
}

const markHtml = (m) => (m ? `<span class="mark">${esc(m)}</span>` : "");

function field(f, value, levels) {
  let control;
  if (f.type === "per_level") {
    const vals = Array.isArray(value) ? value : String(value ?? "").split(",");
    control = levels && levels.length
      ? `<div class="perlevel">${levels.map((l, i) => `<label>${markHtml(String(i + 1))}<span>${esc(l)} ${esc(f.unit)}</span>
          <input name="${f.name}.${i}" value="${esc(vals[i] ?? "")}" inputmode="decimal"></label>`).join("")}</div>`
      : '<p class="muted">Generate the test print first.</p>';
    return `<div class="wide"><label>${esc(f.label)}${f.unit ? ` (${esc(f.unit)})` : ""}</label>${control}${f.help ? `<small class="muted">${esc(f.help)}</small>` : ""}</div>`;
  }
  if (f.type === "level" && levels && levels.length) {
    control = `<div class="levels">${levels.map((l) => `<label><input type="radio" name="${f.name}" value="${l}" ${String(l) === String(value) ? "checked" : ""}>${l}</label>`).join("")}</div>`;
  } else {
    control = inputFor(f, value);
  }
  return `<div><label>${markHtml(f.mark)}${esc(f.label)}${f.unit ? ` (${esc(f.unit)})` : ""}</label>${control}${f.help ? `<small class="muted">${esc(f.help)}</small>` : ""}</div>`;
}

async function stepPage(pid, sid) {
  const [p, d] = await Promise.all([api("/projects/" + pid), api(`/projects/${pid}/steps/${sid}`)]);
  const st = d.step, rec = d.record || {}, results = rec.results || {};
  setCrumbs([[p.name, "#/f/" + pid], [st.title, null]]);
  const lastJob = d.jobs[d.jobs.length - 1];
  const levels = (lastJob && lastJob.levels) || st.default_levels || null;
  const pictures = (st.pictures || []).map((p) => `<figure><img src="${esc(p.src)}" alt="" loading="lazy"><figcaption>${esc(p.caption)}</figcaption></figure>`).join("");
  const idx = p.step_list.findIndex((s) => s.id === sid);
  const next = p.step_list[idx + 1];
  main.innerHTML = `
    <h1>${esc(st.title)}${st.optional ? ' <span class="muted">(optional)</span>' : ""}</h1>
    <p>${esc(st.why)}</p>
    ${st.tunes ? `<div class="card tunes"><h2>What this finds</h2>
      <p class="setting">${esc(st.tunes.setting)}</p>
      <p>${st.tunes.gains.map((g) => `<span class="gain">${esc(g)}</span>`).join(" ")}</p>
      <p><b>With the right value:</b> ${esc(st.tunes.right)}</p>
      ${st.tunes.too_low || st.tunes.too_high ? `<ul class="tl">
        ${st.tunes.too_low ? `<li><b>${esc(st.tunes.too_low.split(":")[0])}:</b>${esc(st.tunes.too_low.split(":").slice(1).join(":"))}</li>` : ""}
        ${st.tunes.too_high ? `<li><b>${esc(st.tunes.too_high.split(":")[0])}:</b>${esc(st.tunes.too_high.split(":").slice(1).join(":"))}</li>` : ""}</ul>` : ""}
    </div>` : ""}
    ${st.warning ? `<div class="card bad">${esc(st.warning)}</div>` : ""}
    <div class="card"><h2>How</h2><ol class="how">${st.how.map((h) => `<li>${esc(h)}</li>`).join("")}</ol></div>
    ${st.kind === "print" ? `<div class="card"><h2>1. Make the test print</h2>
      <form id="gen" class="grid">${st.params.map((f) => field(f, f.value)).join("")}
        <div><label>&nbsp;</label><button id="genbtn">Generate</button></div></form>
      <p id="pvstate" class="muted">The 3D model these settings make:</p><div id="preview" class="viewer"></div>
      <div id="job"></div></div>` : ""}
    <div class="card"><h2>${st.kind === "print" ? "2. What you see" : "Your measurements"}</h2>
      ${pictures ? `<div class="pictures">${pictures}</div>` : ""}
      <form id="res" class="grid">${st.results.map((f) => field(f, results[f.name], levels)).join("")}
        <div><label>&nbsp;</label><button>Save</button></div></form>
      <div id="computed">${computedHtml(rec.computed)}</div></div>
    <p class="row"><a class="button secondary" href="#/f/${esc(pid)}">All steps</a>
      ${next ? `<a class="button" href="#/f/${esc(pid)}/${next.id}">Next: ${esc(next.title)}</a>` : ""}</p>`;
  if (st.kind === "print") {
    const form = document.getElementById("gen");
    let timer = null, shown = "";
    const preview = async () => {
      const params = JSON.stringify(Object.fromEntries(new FormData(form)));
      if (params === shown) return;
      shown = params;
      const state = document.getElementById("pvstate");
      state.textContent = "Building the 3D model…";
      const url = `/api/projects/${pid}/steps/${sid}/preview.stl?params=${encodeURIComponent(params)}`;
      try {
        const r = await fetch(url);
        if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
        if (shown !== params) return;  // the settings changed meanwhile
        await showStl(await r.arrayBuffer(), document.getElementById("preview"));
        state.textContent = "The 3D model these settings make (drag to turn, scroll to zoom):";
      } catch (e) { state.innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
    };
    form.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(preview, 900); });
    preview();
    document.getElementById("gen").onsubmit = async (ev) => {
      ev.preventDefault();
      const btn = document.getElementById("genbtn");
      btn.disabled = true;
      try {
        const job = await api(`/projects/${pid}/steps/${sid}/generate`, {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(ev.target)))});
        await watchJob(job.id, () => { btn.disabled = false; });
      } catch (e) { btn.disabled = false; document.getElementById("job").innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
    };
    if (lastJob) watchJob(lastJob.id);
  }
  document.getElementById("res").onsubmit = async (ev) => {
    ev.preventDefault();
    const out = {};
    for (const [k, v] of new FormData(ev.target)) {
      const m = k.match(/^(.+)\.(\d+)$/);
      if (m) (out[m[1]] ||= [])[+m[2]] = v; else out[k] = v;
    }
    const r = await api(`/projects/${pid}/steps/${sid}`, {method: "PUT", body: JSON.stringify(out)});
    document.getElementById("computed").innerHTML = computedHtml(r.record.computed);
  };
}

function computedHtml(c) {
  if (!c) return "";
  const s = Object.entries(c.settings || {});
  return `<p class="summary">${esc(c.summary || "")}</p>
    ${c.commands ? `<p>Send to the printer (USB terminal): ${c.commands.map((x) => `<code>${esc(x)}</code>`).join(" ")}</p>` : ""}
    ${s.length ? `<table>${s.map(([k, v]) => `<tr><td>${esc(k.replaceAll("_", " "))}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table>` : ""}`;
}

async function watchJob(jid, done) {
  const box = document.getElementById("job");
  for (;;) {
    let j;
    try { j = await api("/jobs/" + jid); } catch (e) { box.innerHTML = `<p class="bad">${esc(e.message)}</p>`; break; }
    if (!box.isConnected) return;
    if (j.status === "queued" || j.status === "running") {
      box.innerHTML = `<p>${j.status === "queued" ? "Waiting…" : "Building the model and slicing… (this can take a minute)"}</p>`;
      await new Promise((r) => setTimeout(r, 1500));
      continue;
    }
    const files = j.files || {}, a = j.audit;
    const audit = a ? `<p class="${a.ok ? "ok" : "bad"}">Safety check: ${a.ok ? "passed" : "FAILED, the G-code cannot be downloaded"}
        (${a.error_count ?? 0} errors, ${a.warning_count ?? 0} warnings)</p>
        ${(a.errors || []).length + (a.warnings || []).length ? `<pre>${esc([...(a.errors || []), ...(a.warnings || [])].join("\n"))}</pre>` : ""}` : "";
    box.innerHTML = `<h2>Result</h2>
      ${j.status === "failed" ? `<p class="bad">${esc(j.error)}</p><pre>${esc(j.log)}</pre>` : ""}
      ${audit}
      <p class="row">${files.gcode ? `<a class="button" href="/api/jobs/${jid}/files/${encodeURIComponent(files.gcode)}">Download G-code</a>` : ""}
        ${files.stl ? `<a class="button secondary" href="/api/jobs/${jid}/files/${encodeURIComponent(files.stl)}">Download STL</a>` : ""}</p>
      ${files.gcode ? `<p class="muted">${esc(files.gcode)}: copy it to the printer's SD card and print it.</p>` : ""}
      ${j.levels ? `<p class="muted">Levels from the bottom: ${j.levels.map(esc).join(", ")}</p>` : ""}
`;
    if (done) done();
    return;
  }
}

async function showStl(data, el) {
  const THREE = await import("three");
  const {STLLoader} = await import("three/addons/STLLoader.js");
  const {OrbitControls} = await import("three/addons/OrbitControls.js");
  if (!el) return;
  if (el._cleanup) el._cleanup();
  el.innerHTML = "";
  const renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(window.devicePixelRatio);
  renderer.setSize(el.clientWidth, el.clientHeight);
  el.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x20262c);
  const camera = new THREE.PerspectiveCamera(40, el.clientWidth / el.clientHeight, 0.1, 5000);
  camera.up.set(0, 0, 1);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 2.2));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(1, -1, 2); scene.add(sun);
  const geo = new STLLoader().parse(typeof data === "string" ? await (await fetch(data)).arrayBuffer() : data);
  geo.computeBoundingBox();
  const bb = geo.boundingBox, c = new THREE.Vector3(); bb.getCenter(c);
  geo.translate(-c.x, -c.y, -bb.min.z);
  const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({color: 0xc8a27a, roughness: 0.8}));
  scene.add(mesh);
  const size = bb.getSize(new THREE.Vector3()).length();
  const grid = new THREE.GridHelper(Math.max(50, size * 1.5), 10, 0x555555, 0x333333); grid.rotation.x = Math.PI / 2; scene.add(grid);
  camera.position.set(size * 0.9, -size * 1.2, size * 0.8);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0, (bb.max.z - bb.min.z) / 2); controls.update();
  let alive = true;
  const loop = () => { if (!alive || !el.isConnected) return renderer.dispose(); controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop); };
  loop();
  el._cleanup = () => { alive = false; };
}

// The app's own dialog (the browser's confirm/alert shows the page address).
function ask(text, {ok = "OK", cancel = "Cancel", danger = false} = {}) {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "ask";
    d.innerHTML = `<p>${esc(text)}</p><form method="dialog" class="row">
      ${cancel ? `<button value="no" class="secondary">${esc(cancel)}</button>` : ""}
      <button value="yes" class="${danger ? "danger" : ""}" autofocus>${esc(ok)}</button></form>`;
    d.addEventListener("close", () => { resolve(d.returnValue === "yes"); d.remove(); });
    document.body.appendChild(d);
    d.showModal();
  });
}

// A short message at the bottom (the desktop app reports saved downloads with it).
window.fcwNotice = (text) => {
  const el = document.createElement("div");
  el.className = "notice";
  el.textContent = text;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 6000);
};

// ------------------------------------------------------------------ router
async function route() {
  document.querySelectorAll(".viewer").forEach((e) => e._cleanup && e._cleanup());
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  try {
    if (parts[0] === "f" && parts.length === 2) await project(parts[1]);
    else if (parts[0] === "f" && parts.length === 3) await stepPage(parts[1], parts[2]);
    else await home();
  } catch (e) { fail(e); }
  window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);
route();
