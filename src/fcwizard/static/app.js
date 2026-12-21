// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nicco Kunzmann
// Filament calibration wizard: a small single-page app (hash routes) on top of the JSON API.
const main = document.getElementById("main");
const crumbs = document.getElementById("crumbs");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

let USBINFO = {enabled: false};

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
// Tabs for a page with many sections: below the title and its description; the chosen tab is remembered per page.
function tabbed(key, tabs, first) {
  tabs = tabs.filter(Boolean);
  const saved = localStorage.getItem("tab:" + key);
  const on = tabs.some((t) => t[0] === saved) ? saved : first || tabs[0][0];
  return `<div class="tabs page-tabs" data-tabs="${esc(key)}" role="tablist">${tabs.map(([id, label]) =>
      `<button type="button" role="tab" class="tab${id === on ? " on" : ""}" data-tab="${esc(id)}">${label}</button>`).join("")}</div>`
    + tabs.map(([id, , html]) => `<section class="tabpanel" data-panel="${esc(id)}"${id === on ? "" : " hidden"}>${html}</section>`).join("");
}
document.addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-tabs] > [data-tab]");
  if (!b) return;
  const bar = b.parentElement;
  bar.querySelectorAll(":scope > [data-tab]").forEach((x) => x.classList.toggle("on", x === b));
  bar.parentElement.querySelectorAll(":scope > .tabpanel").forEach((p) => { p.hidden = p.dataset.panel !== b.dataset.tab; });
  localStorage.setItem("tab:" + bar.dataset.tabs, b.dataset.tab);
});

// the slicer files for one calibration (filament on a printer): a table per program, and a way to start it
const SLICERS = [["cura", "Cura"], ["prusaslicer", "PrusaSlicer"], ["orcaslicer", "OrcaSlicer"]];
let PROFILE_MENU = 0;

function profileMenu(projects, pid) {
  const id = "pm" + ++PROFILE_MENU;
  const which = projects && projects.length > 1
    ? `<p class="row"><label>Calibration <select data-pm-project>${projects.map((p) => `<option value="${esc(p.id)}"${p.id === pid ? " selected" : ""}>${esc(p.name)} on ${esc(p.printer_name || p.printer)}</option>`).join("")}</select></label></p>`
    : `<input type="hidden" data-pm-project value="${esc(pid)}">`;
  setTimeout(() => wireProfileMenu(id), 0);
  return `<div id="${id}" class="slicerfiles">${which}
    <div class="tabs">${SLICERS.map(([v, t], i) => `<button type="button" class="tab${i ? "" : " on"}" data-sl="${v}">${t}</button>`).join("")}</div>
    <div data-pm-body><p class="muted">…</p></div></div>`;
}

function slicerTable(pid, sl, d) {
  const L = d.launch;
  const rows = d.files.map((f) => `<tr>
      <td><a class="button" href="/api/projects/${encodeURIComponent(pid)}/slicer-files/${sl}/${f.kind}" download="${esc(f.file)}">${esc(f.label)}</a>
        <div class="muted small">${esc(f.file)}</div></td>
      <td>${f.differs.length
        ? `<b>Yes</b>: ${f.differs.length} calibrated value${f.differs.length > 1 ? "s" : ""}<ul class="small">${f.differs.map(([k, v]) => `<li>${esc(k.replaceAll("_", " "))}: ${esc(v)}</li>`).join("")}</ul>`
        : '<span class="muted">No: standard values, nothing calibrated changes them</span>'}</td>
      <td class="small">${esc(f.import)}${f.note ? `<p class="muted">${esc(f.note)}</p>` : ""}</td>
      <td><ul class="small">${f.contents.map(([k, v]) => `<li>${esc(k.replaceAll("_", " "))}${v ? ": " + esc(v) : ""}</li>`).join("")}</ul></td></tr>`).join("");
  const last = `<tr><td colspan="4"><p class="row">
      ${L.found ? `<button type="button" data-open>Open ${esc(L.program)} with these settings</button>`
        : `<a class="button" href="#/settings">Set up the command for ${esc(L.program)}</a><span class="muted">${esc(L.program)} was not found on this computer.</span>`}
      <button type="button" class="secondary" data-cmd>Show the command</button>
      ${L.found ? `<a class="button secondary" href="#/settings">Change the command</a>` : ""}</p>
      <p class="muted small" data-open-msg></p></td></tr>`;
  return `<table class="slicer-files"><thead><tr><th>Download</th><th>Differs from a new profile?</th><th>How to import it</th><th>What is in it</th></tr></thead>
    <tbody>${rows}${last}</tbody></table>`;
}

async function wireProfileMenu(id) {
  const box = document.getElementById(id);
  if (!box) return;
  const body = box.querySelector("[data-pm-body]");
  let sl = SLICERS[0][0];
  const update = async () => {
    const pid = box.querySelector("[data-pm-project]").value;
    body.innerHTML = '<p class="muted">…</p>';
    let d;
    try { d = await api(`/projects/${encodeURIComponent(pid)}/slicer-files/${sl}`); } catch (e) { body.innerHTML = `<p class="bad">${esc(e.message)}</p>`; return; }
    body.innerHTML = slicerTable(pid, sl, d);
    const msg = body.querySelector("[data-open-msg]");
    body.querySelector("[data-cmd]").onclick = () => ask(d.launch.display
      ? `${d.launch.configured ? "Your command" : "Found on this computer"}: ${d.launch.display}`
      : `No command: ${d.launch.program} was not found. Set its command in Settings.`, {cancel: ""});
    const op = body.querySelector("[data-open]");
    if (op) op.onclick = async () => {
      op.disabled = true;
      try {
        const r = await api(`/projects/${encodeURIComponent(pid)}/slicer-files/${sl}/open`, {method: "POST"});
        msg.textContent = `Started: ${r.started}. The files are in your Downloads folder. ${r.after}`;
      } catch (e) { msg.textContent = e.message; }
      op.disabled = false;
    };
  };
  box.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
    box.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    sl = t.dataset.sl;
    update();
  });
  const sel = box.querySelector("select[data-pm-project]");
  if (sel) sel.onchange = update;
  update();
}

// Settings: the commands that start the slicers (only the person changes them, not an AI agent)
async function settingsPage() {
  setCrumbs([["Settings", "#/settings"]]);
  const [cmds, st] = await Promise.all([api("/slicer-commands"), api("/settings")]);
  main.innerHTML = `<h1>Settings</h1>
    <h2>Slicer programs</h2>
    <p>The command that starts each program from a calibration's “Open … with these settings”. Leave it empty to
    use the one found on this computer. It runs without a shell; <code>{printer}</code>, <code>{print}</code>,
    <code>{filament}</code> and <code>{material}</code> become the saved files (when the program has none of them,
    the usual arguments are added). AI agents can start a program but cannot change these commands.</p>
    <form id="cmds"><table class="slicer-files"><thead><tr><th>Program</th><th>Command</th><th>Found?</th></tr></thead><tbody>
    ${Object.entries(cmds).map(([id, c]) => `<tr><td>${esc(c.program)}</td>
      <td><input name="${id}" class="wide-in" value="${esc(st.slicer_commands[id] || "")}" placeholder="${esc(c.configured ? "" : c.command || "not found")}" spellcheck="false">
        ${c.args ? `<div class="muted small">Added when the command has no placeholder: <code>${esc(c.args)}</code></div>` : ""}</td>
      <td>${c.found ? '<span class="ok">yes</span>' : '<span class="bad">no</span>'}</td></tr>`).join("")}
    </tbody></table><p class="row"><button>Save</button><span id="cmdmsg" class="muted"></span></p></form>`;
  document.getElementById("cmds").onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      await api("/settings", {method: "PUT", body: JSON.stringify({slicer_commands: Object.fromEntries(new FormData(ev.target))})});
      await settingsPage();
      document.getElementById("cmdmsg").textContent = "Saved.";
    } catch (e) { document.getElementById("cmdmsg").textContent = e.message; }
  };
}

async function home() {
  setCrumbs([]);
  const [projects, printers, mine, fils, info] = await Promise.all([api("/projects"), api("/printers"), api("/my-printers"), api("/filaments"), api("/info")]);
  document.getElementById("version").textContent = "Version " + info.version;
  const settingsText = (s) => Object.entries(s).map(([k, v]) => `${k.replaceAll("_", " ")} ${v}`).join(" · ");
  const opt = (v, t) => `<option value="${esc(v)}">${esc(t)}</option>`;
  main.innerHTML = `
    <h1>Calibrate a filament</h1>
    <p>Every new filament (brand, type, even colour) prints a little differently. This walks you through
    the guide step by step: measure, print a small test, look at it, enter what you see, and get the slicer
    settings at the end. Every G-code is checked by a safety audit before you can download it.</p>
    <p class="muted">Settings belong to different things: the <b>printer</b> (E-steps, done once per printer), the
    <b>filament</b> (its diameter, the same on every printer), and the <b>filament on this printer</b> (temperature,
    flow, retraction and the rest). A new filament on a calibrated printer skips the printer steps, and
    starts from what similar calibrations found.</p>
    ${tabbed("home", [
      projects.length && ["calibrations", "Your calibrations", `<div class="grid">${projects.map((p) => `<a class="card" href="#/f/${esc(p.id)}" style="text-decoration:none;color:inherit">
      <b>${esc(p.name)}</b><br><span class="muted">${esc(p.type)} ${esc(p.color || "")} on ${esc(p.printer_name || p.printer)}</span><br>
      <span class="badge ${p.done ? "started" : ""}">${p.done} steps done</span></a>`).join("")}</div>`],
      ["new", "New calibration", `<div class="card">
      <form id="new" class="grid">
        <div><label>Printer</label><select name="printer_id" id="printer_id">
          ${mine.map((p) => opt(p.id, p.name + (p.name !== p.model_name ? " (" + p.model_name + ")" : ""))).join("")}
          <option value="">+ add a printer …</option></select></div>
        <div id="newprinter" hidden><label>Printer model</label><select name="printer">${printers.map((p) => opt(p.id, p.name + (p.tested ? "" : " (not tested yet)"))).join("")}</select>
          <small class="muted">Missing? <a href="https://github.com/niccokunzmann/filament-calibration-wizard/issues/new?title=Please+add+my+printer%3A+">Ask for it</a></small></div>
        <div id="newprintername" hidden><label>Name of your printer</label><input name="printer_name" placeholder="Vyper in the workshop"></div>
        <div><label>Filament</label><select name="filament_id" id="filament_id">
          ${fils.map((f) => opt(f.id, f.name + " (" + f.type + ")")).join("")}
          <option value="">+ new filament …</option></select></div>
        <div class="newfil"><label>Name</label><input name="name" placeholder="Geeetech Wood PLA walnut"></div>
        <div class="newfil"><label>Brand</label><input name="brand"></div>
        <div class="newfil"><label>Type</label><select name="type">${info.filament_types.map((t) => `<option>${esc(t)}</option>`).join("")}</select></div>
        <div class="newfil"><label>Colour</label><input name="color"></div>
        <div class="newfil"><label>Link (shop, data sheet)</label><input name="link" type="url"></div>
        <div><label>&nbsp;</label><button>Start</button></div>
      </form></div>`],
      projects.length && ["slicer", "Slicer files", profileMenu(projects, projects[0].id)],
      mine.length && ["printers", "Your printers", `<table class="plain">${mine.map((p) => `<tr><td><b>${esc(p.name)}</b><br><span class="muted">${esc(p.model_name)}</span></td>
      <td>${esc(settingsText(p.settings)) || '<span class="muted">nothing found yet</span>'}</td><td class="muted">${p.calibrations.length} filament(s)</td></tr>`).join("")}</table>`],
      fils.length && ["filaments", "Your filaments", `<table class="plain">${fils.map((f) => `<tr><td><b>${esc(f.name)}</b><br><span class="muted">${esc(f.type)} ${esc(f.color || "")}</span></td>
      <td>${esc(settingsText(f.settings)) || '<span class="muted">nothing found yet</span>'}</td>
      <td class="muted">on ${f.calibrations.map((c) => `<a href="#/f/${esc(c.id)}">${esc(c.printer_name || "?")}</a>`).join(", ")}</td></tr>`).join("")}</table>`],
    ], projects.length ? "calibrations" : "new")}`;
  const form = document.getElementById("new");
  const sync = () => {
    const newPrinter = !form.printer_id.value, newFil = !form.filament_id.value;
    document.getElementById("newprinter").hidden = document.getElementById("newprintername").hidden = !newPrinter;
    for (const el of form.querySelectorAll(".newfil")) el.hidden = !newFil;
    form.name.required = newFil;
  };
  form.printer_id.onchange = form.filament_id.onchange = sync;
  sync();
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const data = Object.fromEntries(new FormData(form));
      if (!data.printer_id) {
        const pr = await api("/my-printers", {method: "POST", body: JSON.stringify({model: data.printer, name: data.printer_name})});
        data.printer_id = pr.id;
      }
      if (data.filament_id) for (const k of ["name", "brand", "type", "color", "link"]) delete data[k];
      const p = await api("/projects", {method: "POST", body: JSON.stringify(data)});
      location.hash = "#/f/" + p.id;
    } catch (e) { await ask(e.message, {ok: "OK", cancel: null}); }
  };
}

// ------------------------------------------------------------------ a filament: the steps
// The filament usage log of one calibration: USB prints log themselves, SD card prints from the job's button.
async function usageCard(pid) {
  const box = document.getElementById("usage");
  if (!box) return;
  const [u, p] = await Promise.all([api("/usage?project=" + encodeURIComponent(pid)), api("/projects/" + pid)]);
  const t = u.summary.total, today = new Date().toISOString().slice(0, 10);
  const other = `<details class="logother"><summary>Log another print with ${esc(p.name)} on this printer</summary>
    <form id="logother" class="row logsd">
      <label>Name <input name="name" maxlength="100" class="wide-in" required placeholder="e.g. phone holder"></label>
      <label>on <input name="date" type="date" value="${today}" max="${today}"></label>
      <label><input name="grams" ${numAttrs("float")} size="5" required> g</label>
      <label><input name="minutes" ${numAttrs("float")} size="5"> min</label>
      <button class="secondary">Log it</button><span id="logothermsg" class="muted"></span></form>
    <small class="muted">The grams are in the slicer's summary of the G-code. A print that stopped early: the part that printed.</small></details>`;
  const wire = () => {
    const f = box.querySelector("#logother");
    f.onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        await api("/usage", {method: "POST", body: JSON.stringify({filament_id: p.filament_id, printer: p.printer_id || p.printer, name: f.name.value, date: f.date.value, grams: f.grams.value, minutes: f.minutes.value})});
        usageCard(pid);
      } catch (err) { box.querySelector("#logothermsg").textContent = err.message; }
    };
  };
  if (!u.entries.length) {
    box.innerHTML = '<p class="muted">No prints logged yet. USB prints are logged when they end; for a print from the SD card press “Log the filament” under its G-code.</p>' + other;
    wire();
    return;
  }
  box.innerHTML = `<p><b>${esc(t.grams)} g</b> (${esc(t.metres)} m) in ${esc(t.prints)} print${t.prints === 1 ? "" : "s"}, ${esc(estText({minutes: t.minutes}))}.</p>
    <table class="usage"><thead><tr><th>Date</th><th>Print</th><th>How</th><th>Result</th><th>Filament</th><th></th></tr></thead><tbody>
    ${u.entries.map((e) => `<tr><td>${esc(e.date || e.time.slice(0, 10))}</td><td title="${esc(e.file || "")}">${esc(e.name || e.file || e.step || "")}</td>
      <td>${e.how === "usb" ? "USB" : "SD card"}</td><td>${esc(e.result)}${e.percent != null && e.result !== "done" ? " (" + esc(e.percent) + " %)" : ""}</td>
      <td title="${esc(e.source || "")}">${esc(e.grams)} g · ${esc(e.metres)} m</td>
      <td><button class="link" data-rm="${esc(e.id)}" title="Remove this entry">×</button></td></tr>`).join("")}</tbody></table>${other}`;
  wire();
  box.querySelectorAll("[data-rm]").forEach((b) => b.onclick = async () => {
    if (!(await ask("Remove this entry from the filament log?", {ok: "Remove", danger: true}))) return;
    await api("/usage/" + b.dataset.rm, {method: "DELETE"});
    usageCard(pid);
  });
}

async function project(pid) {
  const p = await api("/projects/" + pid);
  setCrumbs([[p.name, null]]);
  const guide = p.step_list.filter((s) => !s.extra), extra = p.step_list.filter((s) => s.extra);
  // One row per step; both tables share their column widths (style.css), so the columns line up.
  const item = (s, i) => `<tr class="${s.status}"><td class="num">${i}</td>
      <td class="title"><a href="#/f/${esc(pid)}/${s.id}">${esc(s.title)}</a>${s.optional ? ' <span class="muted">(optional)</span>' : ""}</td>
      <td class="kind">${s.kind === "print" ? "test print" : "measure"}</td>
      <td class="scope">${esc(s.scope)}</td>
      <td class="est" title="estimated at the suggested settings">${s.estimate ? esc(estText(s.estimate)) : ""}</td>
      <td class="gains">${esc((s.gains || []).join(" · "))}</td>
      <td class="status"><span class="badge ${s.status}">${s.status === "todo" ? "to do" : s.status === "done" ? "✓ done" : s.status}</span></td></tr>`;
  const table = (list, num) => `<table class="steps"><colgroup><col class="c-num"><col class="c-title"><col class="c-kind"><col class="c-scope"><col class="c-est"><col class="c-gains"><col class="c-status"></colgroup>
    <thead><tr><th></th><th>Step</th><th>Kind</th><th>Applies to</th><th>Time · filament</th><th>Improves</th><th>Status</th></tr></thead>
    <tbody>${list.map((s, i) => item(s, num(i))).join("")}</tbody></table>`;
  const settings = Object.entries(p.settings);
  main.innerHTML = `
    <h1>${esc(p.name)}</h1>
    <p class="muted">${esc(p.brand || "")} ${esc(p.type)} ${esc(p.color || "")} on ${esc(p.my_printer?.name || p.printer_profile.name)}${p.my_printer?.name && p.my_printer.name !== p.printer_profile.name ? " (" + esc(p.printer_profile.name) + ")" : ""}
      ${p.link ? `· <a href="${esc(p.link)}" rel="noopener noreferrer">link</a>` : ""}</p>
    ${(() => {
      const sum = (list) => list.reduce((a, s) => ({minutes: a.minutes + (s.estimate?.minutes || 0), grams: a.grams + (s.estimate?.grams || 0)}), {minutes: 0, grams: 0});
      const g = sum(guide.filter((s) => !s.optional)), x = sum(extra);
      return `<p class="muted">Test prints at the suggested settings: about <b>${esc(estText(g))}</b> for the steps${x.minutes ? `, ${esc(estText(x))} more for the extra tests` : ""}.</p>`;
    })()}
    ${tabbed("project", [
      ["steps", "Steps", `${table(guide, (i) => i + 1)}
    ${Object.keys(p.start_sources || {}).length ? `<p class="muted">Suggested starting values come from ${esc([...new Set(Object.values(p.start_sources))].join("; "))}.</p>` : ""}
    <p class="muted">"printer" steps are shared by every filament on this printer, "filament" steps by every printer with this filament.</p>`],
      ["more", "More tests", table(extra, () => "+")],
      ["found", `Settings found${settings.length ? " (" + settings.length + ")" : ""}`, `${settings.length ? `<table class="found">${settings.map(([k, v]) => `<tr><td><a href="#/f/${esc(pid)}/set/${esc(settingPage(k))}">${esc(k.replaceAll("_", " "))}</a></td><td><b>${esc(v)}</b></td><td><a class="muted" href="#/f/${esc(pid)}/set/${esc(settingPage(k))}">How to set it in Cura and others →</a></td></tr>`).join("")}</table>` : '<p class="muted">Nothing yet.</p>'}`],
      ["usage", "Filament used", '<div id="usage"><p class="muted">…</p></div>'],
      ["slicer", "Slicer files", profileMenu(null, pid)],
    ])}
    <p class="row"><a class="button secondary" href="/api/projects/${esc(pid)}/export.yaml">Download all results (YAML)</a>
      <button class="secondary" id="del">Delete this filament</button></p>
    <div class="card muted">${esc(p.printer_profile.notes || "")}</div>`;
  usageCard(pid);
  document.getElementById("del").onclick = async () => {
    if (!(await ask(`Delete “${p.name}” and all its results?`, {ok: "Delete", danger: true}))) return;
    await api("/projects/" + pid, {method: "DELETE"});
    location.hash = "#/";
  };
}

// ------------------------------------------------------------------ numbers
// Number fields take only the characters a number has, and turn red while what is typed is not a number.
// A comma works as the decimal point (it is turned into a dot); in a list ("floats") the comma separates.
const NUM = {
  float: {keep: /[^0-9.,-]/g, pattern: "-?([0-9]+([.,][0-9]+)?|[.,][0-9]+)", title: "a number, for example 0.12", mode: "decimal"},
  int: {keep: /[^0-9-]/g, pattern: "-?[0-9]+", title: "a whole number, for example 200", mode: "numeric"},
  floats: {keep: /[^0-9.,; -]/g, pattern: " *-?[0-9]+(\\.[0-9]+)?( *[,;] *-?[0-9]+(\\.[0-9]+)?)* *[,;]? *",
    title: "numbers separated by commas, for example 3,5,8", mode: "decimal"},
};
const numAttrs = (kind) => `data-num="${kind}" inputmode="${NUM[kind].mode}" pattern="${NUM[kind].pattern}" title="${NUM[kind].title}"`;
document.addEventListener("input", (ev) => {
  const t = ev.target, kind = t.dataset?.num;
  if (!kind) return;
  const clean = t.value.replace(NUM[kind].keep, "");
  if (clean !== t.value) {
    const at = t.selectionStart - (t.value.length - clean.length);
    t.value = clean;
    t.setSelectionRange(Math.max(0, at), Math.max(0, at));
  }
});
// "3,5" -> "3.5" when the field is left and before a form is read (capture: before its own submit handler)
const decimalPoint = (root) => root.querySelectorAll('input[data-num="float"]').forEach((t) => { t.value = t.value.replace(",", "."); });
document.addEventListener("change", (ev) => { if (ev.target.dataset?.num === "float") decimalPoint(ev.target.parentNode); }, true);
document.addEventListener("submit", (ev) => decimalPoint(ev.target), true);

// ------------------------------------------------------------------ one step
function inputFor(f, value) {
  const v = value ?? "";
  if (f.type === "select") return `<select name="${f.name}">${f.choices.map((c) => `<option ${c === v ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
  if (f.type === "text" && f.name === "notes") return `<textarea name="${f.name}">${esc(v)}</textarea>`;
  const num = f.type === "float" || f.type === "int";
  const kind = f.type === "int" ? "int" : f.type === "floats" ? "floats" : num ? "float" : "";
  return `<input name="${f.name}" value="${esc(v)}" ${kind ? numAttrs(kind) : ""} ${f.min != null ? `min="${f.min}"` : ""} ${f.max != null ? `max="${f.max}"` : ""}>`;
}

function estText(e) {
  if (!e) return "";
  const out = [];
  if (e.minutes != null) out.push(e.minutes >= 60 ? `${Math.floor(e.minutes / 60)} h ${String(e.minutes % 60).padStart(2, "0")} min` : `${e.minutes} min`);
  if (e.grams != null) out.push(`${Math.round(e.grams)} g`);
  return out.join(" · ");
}

const markHtml = (m) => (m ? `<span class="mark">${esc(m)}</span>` : "");

function field(f, value, levels) {
  let control;
  if (f.type === "per_level") {
    const vals = Array.isArray(value) ? value : String(value ?? "").split(",");
    control = levels && levels.length
      ? `<div class="perlevel">${levels.map((l, i) => `<label>${markHtml(String(i + 1))}<span>${esc(l)} ${esc(f.unit)}</span>
          <input name="${f.name}.${i}" value="${esc(vals[i] ?? "")}" ${numAttrs("float")}></label>`).join("")}</div>`
      : '<p class="muted">Generate the test print first.</p>';
    return `<div class="wide"><label>${esc(f.label)}${f.unit ? ` (${esc(f.unit)})` : ""}</label>${control}${f.help ? `<small class="muted">${esc(f.help)}</small>` : ""}</div>`;
  }
  if (f.type === "level" && levels && levels.length) {
    // The printed values, and "Other" for a value between them (or one you measured yourself).
    const known = levels.some((l) => String(l) === String(value));
    const other = value != null && value !== "" && !known;
    const none = value == null || value === "";
    // "none" first: nothing picked yet, or a value taken back.
    control = `<div class="levels"><label class="none"><input type="radio" name="${f.name}" value="" ${none ? "checked" : ""}>none</label>${levels.map((l) => `<label><input type="radio" name="${f.name}" value="${l}" ${String(l) === String(value) ? "checked" : ""}>${l}</label>`).join("")}
      <label class="other"><input type="radio" name="${f.name}" value="" data-other ${other ? "checked" : ""}>Other:
        <input data-other-for="${f.name}" value="${other ? esc(value) : ""}" ${numAttrs("float")} placeholder="value" aria-label="${esc(f.label)}: other value"></label></div>`;
  } else {
    control = inputFor(f, value);
  }
  return `<div><label>${markHtml(f.mark)}${esc(f.label)}${f.unit ? ` (${esc(f.unit)})` : ""}</label>${control}${f.help ? `<small class="muted">${esc(f.help)}</small>` : ""}</div>`;
}

// Steps whose test print is two towers with one value per level: draw them from the print's own levels,
// so the picture shows exactly the levels you pick from (and the one you picked).
const TWO_TOWERS = {retraction: "mm", retraction_speed: "mm/s"};
function towersSvg(levels, unit, chosen) {
  const n = levels.length, h = Math.max(18, Math.min(30, 300 / n)), top = 30, base = top + n * h;
  const xs = [190, 420], w = 60;
  const strings = Math.max(1, Math.round(n * 0.4));
  let s = `<svg class="towers" viewBox="0 0 640 ${base + 60}" role="img" aria-label="The test print from the side: one band per level">`;
  s += `<rect x="120" y="${base}" width="440" height="12" rx="2" fill="#a08f78"/>`;
  levels.forEach((v, i) => {
    const y = base - (i + 1) * h, on = String(v) === String(chosen);
    if (on) s += `<rect x="60" y="${y - 2}" width="560" height="${h + 4}" rx="6" fill="none" stroke="#2e7d32" stroke-width="3"/>`;
    xs.forEach((x) => { s += `<rect x="${x}" y="${y}" width="${w}" height="${h - 2}" fill="${on ? "#7fae6e" : "#b8a68c"}"/>`; });
    s += `<text x="${xs[0] - 12}" y="${y + h / 2 + 5}" text-anchor="end" font-size="15" fill="#3a2e22">${esc(v)} ${esc(unit)}</text>`;
    if (i < strings) for (let k = 0; k < 3; k++) {
      const yy = y + 4 + k * (h - 8) / 3, sag = 6 + (strings - i) * 3;
      s += `<path d="M${xs[0] + w} ${yy} Q 335 ${yy + sag} ${xs[1]} ${yy + 1}" stroke="#6b5a48" stroke-width="1" fill="none" opacity="0.7"/>`;
    }
  });
  s += `<text x="335" y="${base + 34}" text-anchor="middle" font-size="14" fill="#6b5a48">level 1 is at the bottom · strings (thin lines) get fewer going up</text>`;
  if (chosen != null && chosen !== "") s += `<text x="${xs[1] + w + 14}" y="${base - (levels.findIndex((v) => String(v) === String(chosen)) + 1) * h + h / 2 + 5}" font-size="15" font-weight="bold" fill="#2e7d32">your choice</text>`;
  return s + "</svg>";
}

function creditLine(c) {
  return `${esc(c.what)}: by <a href="${esc(c.url)}">${esc(c.author)}</a>, <a href="${esc(c.license_url)}">${esc(c.license)}</a>.`;
}

function creditsHtml(list) {
  if (!(list || []).length) return "";
  return `<div class="credits muted"><b>Credits.</b> ${list.map(creditLine).join(" ")}</div>`;
}

async function stepPage(pid, sid) {
  const [p, d] = await Promise.all([api("/projects/" + pid), api(`/projects/${pid}/steps/${sid}`)]);
  const st = d.step, rec = d.record || {}, results = rec.results || {};
  setCrumbs([[p.name, "#/f/" + pid], [st.title, null]]);
  const lastJob = d.jobs[d.jobs.length - 1];
  const levels = (lastJob && lastJob.levels) || st.default_levels || null;
  const towers = TWO_TOWERS[sid] && levels && levels.length;
  const pictures = towers
    ? `<figure><div id="towers">${towersSvg(levels, TWO_TOWERS[sid], results.best)}</div><figcaption>${esc((st.pictures[0] || {}).caption || "")} The levels are those of your test print${lastJob ? "" : " at the settings above"}.</figcaption></figure>`
    : (st.pictures || []).map((p) => `<figure><img src="${esc(p.src)}" alt="" loading="lazy"><figcaption>${esc(p.caption)}</figcaption></figure>`).join("");
  const idx = p.step_list.findIndex((s) => s.id === sid);
  // Steps already done (e.g. the printer's E-steps, measured with another filament) are skipped by "Next".
  const ahead = p.step_list.slice(idx + 1);
  const next = ahead.find((s) => s.status !== "done") || ahead[0];
  const skipped = next ? ahead.slice(0, ahead.indexOf(next)).filter((s) => s.status === "done") : [];
  const shared = st.scope === "printer" ? `It belongs to your printer (${esc(p.my_printer?.name || p.printer_profile.name)}), so every filament on it shares it.`
    : st.scope === "filament" ? "It belongs to the filament, so every printer with it shares it." : "";
  main.innerHTML = `
    ${(st.stages || []).length > 1 ? `<div class="tabs stage-tabs">${st.stages.map((s, i) => `<a class="tab ${s.id === sid ? "on" : ""}" href="#/f/${esc(pid)}/${esc(s.id)}">Stage ${i + 1}: ${esc(s.title.replace(/^.*?: /, ""))}</a>`).join("")}</div>` : ""}
    <h1>${esc(st.title)}${st.optional ? ' <span class="muted">(optional)</span>' : ""}</h1>
    <p>${esc(st.why)}</p>
    ${rec.status === "done" ? `<div class="card done-banner"><p><b>✓ Already done</b>${rec.updated ? " on " + esc(String(rec.updated).replace("T", " ").slice(0, 16)) : ""}: ${esc(rec.computed?.summary || "")}</p>
      <p>${shared} You can skip this step, or measure again below to replace the result.</p>
      ${next ? `<p class="row"><a class="button" href="#/f/${esc(pid)}/${next.id}">Skip to: ${esc(next.title)}</a></p>` : ""}</div>` : ""}
    <p class="muted">Applies to: <b>${esc(st.scope)}</b>${st.scope === "printer" ? " (shared by every filament on " + esc(p.my_printer?.name || "this printer") + ")" : st.scope === "filament" ? " (shared by every printer with this filament)" : ""}.</p>
    ${st.tunes ? `<div class="card tunes"><h2>What this finds</h2>
      <p class="setting">${esc(st.tunes.setting)}</p>
      <p>${st.tunes.gains.map((g) => `<span class="gain">${esc(g)}</span>`).join(" ")}</p>
      <p><b>With the right value:</b> ${esc(st.tunes.right)}</p>
      ${st.tunes.too_low || st.tunes.too_high ? `<ul class="tl">
        ${st.tunes.too_low ? `<li><b>${esc(st.tunes.too_low.split(":")[0])}:</b>${esc(st.tunes.too_low.split(":").slice(1).join(":"))}</li>` : ""}
        ${st.tunes.too_high ? `<li><b>${esc(st.tunes.too_high.split(":")[0])}:</b>${esc(st.tunes.too_high.split(":").slice(1).join(":"))}</li>` : ""}</ul>` : ""}
    </div>` : ""}
    ${st.warning ? `<div class="card bad">${esc(st.warning)}</div>` : ""}
    ${(st.explain || []).length ? `<div class="card explain"><h2>What you measure and how it is worked out</h2>${st.explain.map((x) => `<p>${esc(x)}</p>`).join("")}</div>` : ""}
    <div class="card"><h2>How</h2><ol class="how">${st.how.map((h) => `<li>${esc(h)}</li>`).join("")}</ol>
      ${(st.parts || []).length ? `<p>On this plate: ${st.parts.map((x) => `<a href="#/f/${esc(pid)}/${esc(x.id)}">${esc(x.title)}</a>`).join(", ")}. Each part has the settings it has on its own page.</p>` : ""}
      ${(st.plates || []).length ? `<p class="muted">Or print it together with other tests: ${st.plates.map((x) => `<a href="#/f/${esc(pid)}/${esc(x.id)}">${esc(x.title)}</a>`).join(", ")}. Then measure it here.</p>` : ""}</div>
    ${st.kind === "print" ? `<div class="card"><h2>1. Make the test print</h2>
      ${st.estimate ? `<p class="est-line">At the suggested settings this print takes about <b>${esc(estText(st.estimate))}</b> of filament on the ${esc(p.printer_profile.name)}.</p>` : ""}
      <form id="gen" class="grid">${st.params.map((f) => field(f, f.value)).join("")}
        <div><label>&nbsp;</label><button id="genbtn">Generate</button></div></form>
      <p id="pvstate" class="muted">The 3D model these settings make:</p><div id="preview" class="viewer"></div>
      <div id="job"></div></div>` : ""}
    ${sid === "esteps" ? usbHelper(pid, sid, p, rec) : ""}
    ${(st.parts || []).length ? `<div class="card"><h2>2. Measure</h2><p>Measure each part on its own page: ${st.parts.map((x) => `<a href="#/f/${esc(pid)}/${esc(x.id)}">${esc(x.title)}</a>`).join(", ")}.</p></div>` : `<div class="card"><h2>${st.kind === "print" ? "2. What you see" : "Your measurements"}</h2>
      ${pictures ? `<div class="pictures">${pictures}</div>` : ""}
      <form id="res" class="grid">${st.results.map((f) => field(f, results[f.name] ?? lastJob?.prefill?.[f.name], levels)).join("")}
        <div><label>&nbsp;</label><button>Save</button></div></form>
      <div id="computed">${computedHtml(rec.computed)}</div></div>`}
    ${sid !== "esteps" ? usbHelper(pid, sid, p, rec) : ""}
    <p class="row"><a class="button secondary" href="#/f/${esc(pid)}">All steps</a>
      ${next ? `<a class="button" href="#/f/${esc(pid)}/${next.id}">Next: ${esc(next.title)}</a>` : ""}</p>
    ${creditsHtml(st.credits)}
    ${skipped.length ? `<p class="muted skip-note">Skipping ${skipped.map((s) => `<a href="#/f/${esc(pid)}/${s.id}">${esc(s.title)}</a>`).join(", ")}: already done${skipped.some((s) => s.scope === "printer") ? " for this printer" : ""}.</p>` : ""}`;
  CURRENT_PRINTER = p.printer;
  CURRENT_STEP = sid;
  document.querySelectorAll("#res [data-other-for]").forEach((t) => t.addEventListener("input", () => {
    const r = t.closest("label").querySelector("input[data-other]");
    if (!r.checked) { r.checked = true; r.dispatchEvent(new Event("change")); }
  }));
  if (towers) document.querySelectorAll('#res input[name="best"]').forEach((r) => r.addEventListener("change", () => {
    document.getElementById("towers").innerHTML = towersSvg(levels, TWO_TOWERS[sid], r.value);
  }));
  wireUsbHelper(pid, sid);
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
        SHOWN_MODEL = r.headers.get("X-Model-Key");
        await showStl(await r.arrayBuffer(), document.getElementById("preview"));
        state.textContent = "The 3D model these settings make (drag to turn, scroll to zoom):";
        markJobModel();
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
    else {
      document.getElementById("job").innerHTML = '<div id="printit" class="printit"></div>';
      printPending("Make the G-code from the model shown above first.");
    }
  }
  if (document.getElementById("res")) document.getElementById("res").onsubmit = async (ev) => {
    ev.preventDefault();
    const out = {};
    for (const [k, v] of new FormData(ev.target)) {
      const m = k.match(/^(.+)\.(\d+)$/);
      if (m) (out[m[1]] ||= [])[+m[2]] = v; else out[k] = v;
    }
    // "Other": the value typed next to it.
    ev.target.querySelectorAll("input[data-other]:checked").forEach((r) => {
      out[r.name] = ev.target.querySelector(`[data-other-for="${CSS.escape(r.name)}"]`).value.trim().replace(",", ".");
    });
    const r = await api(`/projects/${pid}/steps/${sid}`, {method: "PUT", body: JSON.stringify(out)});
    document.getElementById("computed").innerHTML = computedHtml(r.record.computed);
  };
}

function computedHtml(c) {
  if (!c) return "";
  const s = Object.entries(c.settings || {});
  return `<p class="summary">${esc(c.summary || "")}</p>
    ${c.commands ? `<p>Printer commands${USBINFO.enabled ? " (the USB buttons send them for you)" : ""}: ${c.commands.map((x) => `<code>${esc(x)}</code>`).join(" ")}</p>` : ""}
    ${s.length ? `<table>${s.map(([k, v]) => `<tr><td>${esc(k.replaceAll("_", " "))}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table>` : ""}`;
}

// -- the printer on USB (desktop app) ----------------------------------------------------------
const chip = document.getElementById("printer");
let usbTimer = null;

async function usbRefresh() {
  try { USBINFO = await api("/usb"); } catch { USBINFO = {enabled: false}; }
  if (!chip) return USBINFO;
  if (!USBINFO.enabled) { chip.hidden = true; return USBINFO; }
  chip.hidden = false;
  const s = USBINFO.status || {}, t = s.temps || {};
  const temp = (a, b) => (a == null ? "" : `${Math.round(a)}${b ? "/" + Math.round(b) : ""} °C`);
  chip.innerHTML = s.connected
    ? `<span class="dot on"></span> Printer ${s.job && !s.job.result ? `printing ${s.job.percent} %` : esc(s.state)}
       · nozzle ${temp(t.nozzle, t.nozzle_target)} · bed ${temp(t.bed, t.bed_target)}`
    : (USBINFO.ports || []).length
      ? ((USBINFO.ports || []).some((p) => p.access !== false)
        ? '<span class="dot found"></span> Printer found: connect'
        : '<span class="dot warn"></span> Printer found: needs permission')
      : '<span class="dot"></span> Printer not connected';
  document.dispatchEvent(new CustomEvent("usb", {detail: USBINFO}));
  clearTimeout(usbTimer);
  usbTimer = setTimeout(usbRefresh, s.connected ? 2000 : 6000);
  return USBINFO;
}
if (chip) chip.onclick = () => printerDialog();

async function usbPost(path, body) {
  const r = await api("/usb/" + path, {method: "POST", body: JSON.stringify(body || {})});
  usbRefresh();
  return r;
}

async function printerDialog() {
  const info = await usbRefresh();
  const s = info.status || {};
  const d = document.createElement("dialog");
  d.className = "ask printer";
  const ports = info.ports || [];
  d.innerHTML = `<form method="dialog"><h2>Printer on USB</h2>
    ${s.connected ? `<p>Connected: <b>${esc(s.name)}</b><br><small class="muted">${esc(s.firmware)}</small></p>
        ${s.job && !s.job.result ? `<div class="card"><p><b>${s.state === "paused" ? "Paused" : "Printing"}:</b> ${esc(s.job.label)}</p>
          <div class="progress"><div style="width:${s.job.percent}%"></div></div>
          <p>${s.job.percent} % · ${Math.floor(s.job.elapsed_s / 60)} min · height ${s.job.z ?? "–"} mm</p>
          <p class="row">${s.job.project && s.job.step ? `<a class="button" href="#/f/${esc(s.job.project)}/${esc(s.job.step)}" id="tojob">Open its step</a>` : ""}
            ${s.state === "paused" ? '<button type="button" data-c="resume">Resume</button>' : '<button type="button" data-c="pause" class="secondary">Pause</button>'}
            <button type="button" data-c="stop" class="danger">Stop</button></p></div>`
        : `<p class="row"><button type="button" data-a="home" class="secondary">Home</button>
          <button type="button" data-a="cooldown" class="secondary">Cool down</button>
          <button type="button" data-a="motors_off" class="secondary">Motors off</button>
          <button type="button" id="disc" class="danger">Disconnect</button></p>`}
        <details><summary>Printer messages</summary><pre>${esc((s.log || []).join("\n"))}</pre></details>`
      : ports.length ? `<p class="bad">Connecting can restart the printer. Do not connect while it prints from the SD card.</p>
        <label>Port</label><select id="port">${ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)} ${esc(p.description)}${p.access === false ? " (no permission)" : ""}</option>`).join("")}</select>
        <div id="perm"></div>`
      : `<p>No printer found. Plug in the printer's USB cable${navigator.userAgent.includes("Linux") ? ". On Qubes, attach the USB device to this qube" : ""}.
         On Linux your user also needs access to serial ports (group <code>dialout</code>); the app shows how when it finds the printer.</p>`}
    <p id="perr" class="bad"></p>
    <div class="row end">${!s.connected && ports.length ? '<button type="button" id="conn">Connect</button>' : ""}<button value="close" class="secondary">Close</button></div></form>`;
  document.body.append(d);
  d.addEventListener("close", () => d.remove());
  const err = (e) => { d.querySelector("#perr").textContent = e.message; };
  const portSel = d.querySelector("#port");
  const showPerm = () => {
    const p = ports.find((x) => x.device === portSel.value) || {};
    const box = d.querySelector("#perm");
    box.innerHTML = p.access === false ? permissionHelp(p) : "";
    d.querySelector("#conn").disabled = p.access === false;
    box.querySelectorAll("[data-copy]").forEach((b) => b.onclick = async () => {
      try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied"; } catch (e) { b.textContent = "Select and copy it"; }
    });
    box.querySelector("#recheck")?.addEventListener("click", () => { d.close(); printerDialog(); });
  };
  if (portSel) { portSel.onchange = showPerm; showPerm(); }
  d.querySelector("#conn")?.addEventListener("click", async () => {
    try { await usbPost("connect", {device: d.querySelector("#port").value, printer: CURRENT_PRINTER}); d.close(); } catch (e) { err(e); }
  });
  d.querySelector("#disc")?.addEventListener("click", async () => { try { await usbPost("disconnect"); d.close(); } catch (e) { err(e); } });
  d.querySelector("#tojob")?.addEventListener("click", () => d.close());
  d.querySelectorAll("[data-c]").forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.c === "stop" && !(await ask("Stop the print? The printer cools down and the part stays on the bed.", {ok: "Stop", danger: true}))) return;
    try { await usbPost(b.dataset.c); d.close(); } catch (e) { err(e); }
  }));
  d.querySelectorAll("[data-a]").forEach((b) => b.addEventListener("click", async () => {
    try { await usbPost("action", {name: b.dataset.a}); } catch (e) { err(e); }
  }));
  // A printer plugged in (or attached to the qube) while this dialog is open: show it at once.
  const portsKey = (list) => (list || []).map((p) => p.device + ":" + p.access).join(",");
  const seen = portsKey(ports);
  const onUsb = (ev) => {
    if (!d.open || s.connected) return;
    if (portsKey(ev.detail.ports) !== seen) { d.close(); printerDialog(); }
  };
  let fastPoll = null;
  document.addEventListener("usb", onUsb);
  d.addEventListener("close", () => { document.removeEventListener("usb", onUsb); clearTimeout(fastPoll); });
  const poll = () => { fastPoll = setTimeout(async () => { if (d.open) { await usbRefresh(); poll(); } }, 2000); };
  if (!s.connected) poll();
  d.showModal();
}
let CURRENT_PRINTER = "anycubic-vyper";
let CURRENT_STEP = null;
// A finished test print fixes some measurement fields (e.g. the line width it was sliced with): fill in the empty ones.
function applyPrefill(values) {
  const form = document.getElementById("res");
  if (!form || !values) return;
  for (const [k, v] of Object.entries(values)) {
    const el = form.querySelector(`input[name="${k}"]`);
    if (el && el.value === "") { el.value = v; el.classList.add("prefilled"); }
  }
}

// Linux: serial ports belong to a group (dialout; uucp on Arch) the user must be in. The app runs in a
// sandbox and cannot change groups itself (that needs the administrator password): it shows how.
function permissionHelp(p) {
  const g = p.group || "dialout";
  const cmd = `sudo usermod -aG ${g} $USER`;
  const qubes = "echo 'usermod -aG dialout user' | sudo tee -a /rw/config/rc.local";
  const copy = (c) => `<pre class="cmd"><code>${esc(c)}</code><button type="button" class="secondary small" data-copy="${esc(c)}">Copy</button></pre>`;
  return `<div class="perm"><p><b>This app may not use ${esc(p.device)} yet.</b> Linux lets only members of the group
      <code>${esc(g)}</code> use serial ports, and your user is not in it. The app cannot change that itself: it needs
      your administrator password. It takes one command:</p>
    <ol class="how"><li>Open a terminal and run:${copy(cmd)}
        <small class="muted">Arch Linux, Manjaro, EndeavourOS: the group is called <code>uucp</code>: <code>sudo usermod -aG uucp $USER</code></small></li>
      <li><b>Log out and log in again</b> (or restart the computer): only then the new group counts.</li>
      <li>Open this app again and press <button type="button" class="secondary small" id="recheck">Check again</button></li></ol>
    <details><summary>Qubes OS</summary><p>In an app qube, changes to the system are lost when the qube restarts. Run this
      once in the qube that has the printer attached, then restart the qube:</p>${copy(qubes)}</details>
    <details><summary>Do I need this?</summary><p>Printing from the SD card needs none of this.
      USB is only for printing directly from this app and for sending the E-steps.</p></details></div>`;
}

// "Print it" before there is a current G-code: the same SD card / USB tabs, each with the way to make it.
function printPending(why) {
  const box = document.getElementById("printit");
  if (!box) return;
  const gen = `<p>${esc(why)}</p><p><button type="button" class="genhere">Generate the G-code</button></p>`;
  box.innerHTML = `<h2>Print it</h2>
    <div class="tabs"><button type="button" data-t="sd" class="tab on">SD card</button>
      ${USBINFO.enabled ? '<button type="button" data-t="usb" class="tab">USB</button>' : ""}</div>
    <div data-p="sd">${gen}<p class="muted">Then download it, copy it to the top level of the SD card and start it on the printer.</p></div>
    <div data-p="usb" hidden>${gen}<p class="muted">Then send it to the printer over USB from here, with progress, Pause and Stop.</p></div>`;
  box.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
    box.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    box.querySelectorAll("[data-p]").forEach((p) => p.hidden = p.dataset.p !== t.dataset.t);
  });
  box.querySelectorAll(".genhere").forEach((b) => b.onclick = () => document.getElementById("gen").requestSubmit());
}

function printIt(jid, j) {
  const box = document.getElementById("printit");
  if (!box) return;
  const gname = j.files.gcode;
  const sd = `<ol class="how"><li><a href="/api/jobs/${jid}/files/${encodeURIComponent(gname)}">Download the G-code</a> (${esc(gname)}).</li>
      <li>Copy it to the <b>top level</b> of the SD card (the printer does not look into folders).</li>
      <li>Put the card in the printer, choose the file on its screen and start.</li>
      <li>When it is done, continue with <b>2. What you see</b> below.</li></ol>
    ${j.estimate ? `<form id="logsd" class="row logsd"><span>Printed it from the SD card?</span>
      <label>Name <input name="name" value="${esc(document.querySelector("main h1")?.textContent?.replace(" (optional)", "") || "")}" maxlength="100" class="wide-in"></label>
      <label>on <input name="date" type="date" value="${new Date().toISOString().slice(0, 10)}" max="${new Date().toISOString().slice(0, 10)}"></label>
      <label><input name="percent" value="100" ${numAttrs("float")} size="4"> % of it printed</label>
      <button class="secondary">Log the filament</button><span id="logsdmsg" class="muted"></span></form>` : ""}`;
  box.innerHTML = `<h2>Print it</h2>
    <div class="tabs"><button type="button" data-t="sd" class="tab on">SD card</button>
      ${USBINFO.enabled ? '<button type="button" data-t="usb" class="tab">USB</button>' : ""}</div>
    <div data-p="sd">${sd}</div><div data-p="usb" hidden></div>`;
  box.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
    box.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    box.querySelectorAll("[data-p]").forEach((p) => p.hidden = p.dataset.p !== t.dataset.t);
  });
  const lf = box.querySelector("#logsd");
  if (lf) lf.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const e = await api(`/jobs/${jid}/printed`, {method: "POST", body: JSON.stringify({percent: Number(lf.percent.value), name: lf.name.value, date: lf.date.value})});
      box.querySelector("#logsdmsg").textContent = `Logged “${e.name}” on ${e.date}: ${e.grams} g.`;
    } catch (err) { box.querySelector("#logsdmsg").textContent = err.message; }
  };
  const usbBox = box.querySelector('[data-p="usb"]');
  const draw = (info) => {
    if (!usbBox.isConnected) return document.removeEventListener("usb", onUsb);
    const s = info.status || {};
    const mine = s.job && s.job.file === gname;
    if (!s.connected) {
      usbBox.innerHTML = '<p>Connect the printer first: <button type="button" class="secondary" id="pc">Printer…</button></p>';
      usbBox.querySelector("#pc").onclick = () => printerDialog();
    } else if (mine && !s.job.result) {
      const jb = s.job;
      usbBox.innerHTML = `<div class="progress"><div style="width:${jb.percent}%"></div></div>
        <p>${jb.percent} % · ${Math.floor(jb.elapsed_s / 60)} min · height ${jb.z ?? "–"} mm ${jb.now ? "· now: <b>" + esc(jb.now) + "</b>" : ""}</p>
        <p class="row">${s.state === "paused" ? '<button type="button" data-c="resume">Resume</button>' : '<button type="button" data-c="pause" class="secondary">Pause</button>'}
          <button type="button" data-c="stop" class="danger">Stop</button></p>
        <p class="muted">Keep this app open while it prints: it sends the print line by line.</p>`;
    } else {
      usbBox.innerHTML = `${mine ? `<p class="${s.job.result === "done" ? "ok" : "bad"}">Last print: ${esc(s.job.result)}.
          ${s.job.result === "done" ? "Continue with <b>2. What you see</b> below." : ""}</p>` : ""}
        <p>The printer heats up, homes and prints the test. This app must stay open until it is done.</p>
        <p class="row"><button type="button" id="go" ${s.state !== "idle" ? "disabled" : ""}>Print now over USB</button></p>`;
      usbBox.querySelector("#go")?.addEventListener("click", async () => {
        if (!(await ask("Start the print? Make sure the bed is empty and clean.", {ok: "Print"}))) return;
        try { await usbPost("print", {job: jid}); } catch (e) { await ask(e.message, {cancel: null}); }
      });
    }
    usbBox.querySelectorAll("[data-c]").forEach((b) => b.onclick = async () => {
      if (b.dataset.c === "stop" && !(await ask("Stop the print? The printer cools down and lifts the nozzle.", {ok: "Stop", danger: true}))) return;
      try { await usbPost(b.dataset.c); } catch (e) { await ask(e.message, {cancel: null}); }
    });
  };
  const onUsb = (ev) => { if (!usbBox.hidden || ev.detail.status?.job?.file === gname) draw(ev.detail); };
  document.addEventListener("usb", onUsb);
  draw(USBINFO);
  if ((USBINFO.status?.job || {}).file === gname && !USBINFO.status.job.result) box.querySelector('[data-t="usb"]')?.click();
}

function usbHelper(pid, sid, p, rec) {
  if (!USBINFO.enabled || !["esteps", "linear_advance"].includes(sid)) return "";
  if (sid === "esteps") {
    const temp = p.settings.nozzle_temperature || 200;
    return `<div class="card"><h2>With the printer on USB</h2>
      <ol class="how"><li><button type="button" class="secondary" data-u="read">Read the current E-steps</button></li>
        <li>Mark the filament 120 mm above the extruder entry (A).</li>
        <li><button type="button" class="secondary" data-u="extrude" data-temp="${temp}">Heat to ${temp} °C and push 100 mm</button> (slowly, about a minute)</li>
        <li>Measure B, enter it below and save.</li>
        <li><button type="button" data-u="send">Send the new E-steps to the printer and save them</button></li></ol>
      <p id="uerr"></p></div>`;
  }
  return p.printer_profile.linear_advance === false ? "" : `<div class="card"><h2>With the printer on USB</h2>
      <p><button type="button" data-u="la">Send the chosen K to the printer and save it</button></p><p id="uerr"></p></div>`;
}

function wireUsbHelper(pid, sid) {
  const msg = (t, ok) => { const e = document.getElementById("uerr"); if (e) { e.className = ok ? "ok" : "bad"; e.textContent = t; } };
  const need = () => { if (!USBINFO.status?.connected) { printerDialog(); throw new Error("Connect the printer first."); } };
  document.querySelectorAll("[data-u]").forEach((b) => b.onclick = async () => {
    try {
      need();
      const rec = (await api(`/projects/${pid}/steps/${sid}`)).record || {};
      const settings = (rec.computed || {}).settings || {};
      if (b.dataset.u === "read") {
        const r = await usbPost("action", {name: "read_settings"});
        const inp = document.querySelector('[name="current_esteps"]');
        if (inp && r.esteps) inp.value = r.esteps;
        msg(`The printer has ${r.esteps} E-steps per mm.`, true);
      } else if (b.dataset.u === "extrude") {
        if (!(await ask("Heat the nozzle and push 100 mm of filament? Mark the filament first.", {ok: "Start"}))) return;
        b.disabled = true; msg("Heating and pushing… this takes a few minutes.", true);
        await usbPost("action", {name: "extrude", args: {mm: 100, temp: +b.dataset.temp}});
        b.disabled = false; msg("Done: now measure B.", true);
      } else if (b.dataset.u === "send") {
        if (!settings.e_steps) throw new Error("Enter your measurements and save first.");
        if (!(await ask(`Set the E-steps to ${settings.e_steps} and save them in the printer (M92 E${settings.e_steps}, M500)?`, {ok: "Send and save"}))) return;
        const r = await usbPost("action", {name: "set_esteps", args: {value: settings.e_steps, save: true}});
        msg(`Saved: the printer now has ${r.esteps} E-steps per mm.`, true);
      } else if (b.dataset.u === "la") {
        const k = settings.linear_advance_k;
        if (k == null) throw new Error("Pick K and save first.");
        if (!(await ask(`Set Linear Advance K to ${k} and save it in the printer?`, {ok: "Send and save"}))) return;
        const r = await usbPost("action", {name: "set_linear_advance", args: {value: k, save: true}});
        msg(`Saved: K = ${r.linear_advance_k}.`, true);
      }
    } catch (e) { b.disabled = false; msg(e.message); }
  });
}

// What is shown is what is printed: the key of the model in the 3D view, compared with each G-code's.
let SHOWN_MODEL = null;

function markJobModel() {
  const box = document.querySelector("#job [data-model]");
  if (!box) return;
  const same = SHOWN_MODEL && box.dataset.model === SHOWN_MODEL;
  box.innerHTML = same || !SHOWN_MODEL ? "" : '<p class="bad">The 3D model above has other settings than this G-code. Generate again to print what is shown.</p>';
  document.querySelectorAll("#job .needs-shown").forEach((el) => el.hidden = !same);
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
    const stale = j.status === "done" && !j.current;
    box.innerHTML = `<h2>Result</h2>
      ${j.status === "failed" ? `<p class="bad">${esc(j.error)}</p><pre>${esc(j.log)}</pre>` : ""}
      ${stale ? '<p class="bad">This G-code was made from another 3D model than the app makes now (an older version of the app or other settings). It is not printed or downloaded: press Generate to make it from the model shown above.</p>' : ""}
      ${j.status === "done" && j.current ? `<div data-model="${esc(j.model_key)}"></div>` : ""}
      ${j.estimate ? `<p>This print: about <b>${esc(estText(j.estimate))}</b> (${esc(j.estimate.metres)} m of filament).</p>` : ""}
      ${audit}
      <p class="row">${files.gcode && !stale ? `<a class="button needs-shown" href="/api/jobs/${jid}/files/${encodeURIComponent(files.gcode)}">Download G-code</a>` : ""}
        ${files.stl ? `<a class="button secondary" href="/api/jobs/${jid}/files/${encodeURIComponent(files.stl)}">Download STL</a>` : ""}</p>
      ${j.levels ? `<p class="muted">Levels from the bottom: ${j.levels.map(esc).join(", ")}</p>` : ""}
      <div id="printit" class="printit${files.gcode && !stale ? " needs-shown" : ""}"></div>
`;
    if (files.gcode && !stale) printIt(jid, j);
    else printPending(stale ? "This G-code is from an older 3D model, so it is not printed." : "There is no G-code to print yet.");
    markJobModel();
    applyPrefill((j.prefill || {})[CURRENT_STEP]);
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

// ------------------------------------------------------------------ about
const REPO = "https://github.com/niccokunzmann/filament-calibration-wizard";
const MCP_CMD = "claude mcp add filament-calibration -- flatpak run --command=fcw-mcp io.github.niccokunzmann.FilamentCalibrationWizard";
// How to add this app (a local MCP server started with flatpak) to popular agents.
const MCP_APP = "io.github.niccokunzmann.FilamentCalibrationWizard";
const MCP_ARGS = ["run", "--command=fcw-mcp", MCP_APP];
const MCP_JSON = (top, extra = {}) => JSON.stringify({[top]: {"filament-calibration": {...extra, command: "flatpak", args: MCP_ARGS}}}, null, 2);
const AGENTS = [
  {id: "claude", name: "Claude Code", url: "https://code.claude.com/docs/en/mcp",
    steps: ["Run once in a terminal:"], code: MCP_CMD,
    after: "In Claude Code, /mcp shows the server and its tools."},
  {id: "codex", name: "OpenAI Codex", url: "https://developers.openai.com/codex/mcp",
    steps: ["Run once in a terminal (the CLI, the IDE extension and the ChatGPT desktop app share this setting):"],
    code: "codex mcp add filament-calibration -- flatpak run --command=fcw-mcp " + MCP_APP,
    alt: ["Or add to ~/.codex/config.toml:", '[mcp_servers.filament-calibration]\ncommand = "flatpak"\nargs = ["run", "--command=fcw-mcp", "' + MCP_APP + '"]'],
    after: "codex mcp list shows it."},
  {id: "gemini", name: "Gemini CLI", url: "https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md",
    steps: ["Add this to ~/.gemini/settings.json (merge it with what is there):"], code: MCP_JSON("mcpServers"),
    after: "In Gemini CLI, /mcp shows the server and its tools."},
  {id: "vscode", name: "VS Code (GitHub Copilot)", url: "https://code.visualstudio.com/docs/copilot/customization/mcp-servers",
    steps: ["Run once in a terminal:"],
    code: "code --add-mcp '" + JSON.stringify({name: "filament-calibration", command: "flatpak", args: MCP_ARGS}) + "'",
    alt: ["Or in .vscode/mcp.json of a project:", MCP_JSON("servers", {type: "stdio"})],
    after: "Use it in the Copilot chat in agent mode; the tools button lists it."},
  {id: "cursor", name: "Cursor", url: "https://docs.cursor.com/context/mcp",
    steps: ["Add this to ~/.cursor/mcp.json (for every project) or .cursor/mcp.json (for one):"], code: MCP_JSON("mcpServers"),
    after: "Settings > MCP shows whether it is connected."},
  {id: "open", name: "Open model (OpenCode + Ollama)", url: "https://opencode.ai/docs/mcp-servers/",
    steps: ["Everything on your computer, with an open model: install Ollama (ollama.com) and OpenCode (opencode.ai).",
      "Download a model that can use tools, e.g.: ollama pull qwen3:8b",
      "Put this into ~/.config/opencode/opencode.json:"],
    code: JSON.stringify({
      "$schema": "https://opencode.ai/config.json",
      provider: {ollama: {npm: "@ai-sdk/openai-compatible", name: "Ollama (local)",
        options: {baseURL: "http://localhost:11434/v1"}, models: {"qwen3:8b": {name: "Qwen3 8B"}}}},
      mcp: {"filament-calibration": {type: "local", command: ["flatpak", ...MCP_ARGS], enabled: true}},
    }, null, 2),
    after: "Start opencode and choose the model with /models. Small models use tools less reliably: an 8B model is about the smallest that works; bigger is better."},
];

async function about(tab) {
  tab = tab || "about";
  setCrumbs([["About", null]]);
  const tabs = [["about", "About"], ["agents", "AI agents"], ["licenses", "Licenses"]];
  const head = `<h1>About</h1><div class="tabs">${tabs.map(([id, t]) => `<a class="tab ${id === tab ? "on" : ""}" href="#/about${id === "about" ? "" : "/" + id}">${t}</a>`).join("")}</div>`;
  let body = "";
  if (tab === "about") {
    const info = await api("/info");
    body = `<div class="card"><p><b>Filament calibration</b> ${esc(info.version)}: calibrate a new 3D printer filament step by step.
        Measure, print small tests, enter what you see, and get the slicer settings.</p>
      <ul>
        <li>Steps follow the guide <a href="https://www.instructables.com/Perfect-Prints-the-Ultimate-Guide-to-Filament-Cali/">Perfect Prints: the Ultimate Guide to Filament Calibration</a>.</li>
        <li>Test prints: <a href="https://pypi.org/project/filament-calibrator/">filament-calibrator</a> ${esc(info.filament_calibrator)} (GPL-3.0) and PrusaSlicer.</li>
        <li>Every G-code passes the safety check <a href="https://github.com/niccokunzmann/gcode-audit">gcode-audit</a> ${esc(info.gcode_audit)} before it can be saved or printed.</li>
      </ul>
      <p class="row"><a class="button secondary" href="https://filament-calibration-wizard.quelltext.eu/">Website</a>
        <a class="button secondary" href="${REPO}">Source code</a>
        <a class="button secondary" href="${REPO}/issues">Report a problem or ask for a printer</a>
        <a class="button secondary" href="https://filament-calibration-wizard.quelltext.eu/changelog/">What's new</a></p>
      <p class="muted">Free software: GPL-3.0-or-later. No warranty: watch your printer.</p></div>`;
  } else if (tab === "agents") {
    const s = await api("/settings");
    body = s.desktop ? `<div class="card"><h2>Let AI agents use this app</h2>
      <p>An AI agent can help you through the steps: read your filaments and measurements, make test prints, show
        pages in this window and work with the printer on USB. It talks to this app over MCP (Model Context Protocol),
        only on this computer. Any agent that supports MCP works.</p>
      <p><label class="switch"><input type="checkbox" id="agents" ${s.agents ? "checked" : ""}> Allow AI agents</label></p>
      <h3>Add the app to your agent once</h3>
      <div class="tabs agent-tabs">${AGENTS.map((g, i) => `<button type="button" class="tab${i ? "" : " on"}" data-t="${g.id}">${esc(g.name)}</button>`).join("")}</div>
      ${AGENTS.map((g, i) => `<div data-p="${g.id}"${i ? " hidden" : ""}>
        ${g.steps.map((s) => `<p>${esc(s)}</p>`).join("")}
        <pre class="cmd"><code>${esc(g.code)}</code><button type="button" class="secondary small" data-copy="${esc(g.code)}">Copy</button></pre>
        ${g.alt ? `<p>${esc(g.alt[0])}</p><pre class="cmd"><code>${esc(g.alt[1])}</code><button type="button" class="secondary small" data-copy="${esc(g.alt[1])}">Copy</button></pre>` : ""}
        <p class="muted">${esc(g.after)} <a href="${g.url}" rel="noopener noreferrer">${esc(g.name)}: MCP documentation</a></p></div>`).join("")}
      <p class="muted">Every agent starts the same command: <code>flatpak run --command=fcw-mcp ${MCP_APP}</code>. Switch on "Allow AI agents" above first.</p>
      <h3>An agent can do what you can do in the app</h3><ul><li>add printers, start and delete calibrations (it asks you before deleting)</li>
        <li>make test prints (3D model, slicing, safety check), wait for them, cancel them and save them to your Downloads folder</li>
        <li>log every print in the filament log, asking you which filament is loaded</li>
        <li>close or restart the app (for a new version), never while a USB print runs</li>
      <li>save measurements you tell it, read the settings found and how to enter them into Cura, PrusaSlicer or OrcaSlicer, export the profile</li>
        <li>show any page in this window</li>
        <li>on USB: connect (after asking you), use the printer buttons (home, preheat, cool down, E-steps, Linear Advance), print a checked test print, watch it, pause, resume or stop it</li></ul>
      <h3>An agent cannot</h3><ul><li>run programs or commands, or read and write files on your computer</li>
        <li>send its own G-code or printer commands: only the app's buttons and test prints that passed the safety check</li>
        <li>change this switch</li></ul>
      <p class="muted">The agent's helper runs inside the same Flatpak sandbox as this app.</p></div>`
      : `<div class="card"><p>AI agents (MCP) can use the desktop app (Flatpak), not this web version.</p></div>`;
  } else {
    const [L, CR] = await Promise.all([(await fetch("/static/licenses.json")).json(), api("/credits")]);
    // A text longer than 3 lines (or very long) is folded: its first line, the rest on a click.
    const fold = (t) => {
      t = String(t ?? "");
      const lines = t.split("\n");
      if (lines.length <= 3 && t.length <= 240) return esc(t);
      const first = lines.find((l) => /[A-Za-z]/.test(l)) || lines.find((l) => l.trim()) || "";
      return `<details class="fold"><summary>${esc(first.length > 80 ? first.slice(0, 80) + "…" : first)}</summary><pre>${esc(t)}</pre></details>`;
    };
    body = tabbed("licenses", [
      ["designs", "Designs and guides", `<div class="card"><ul class="credit-list">${CR.map((c) => `<li>${creditLine(c)}</li>`).join("")}</ul>
      <p class="muted">The test prints are this app's own designs or made with filament-calibrator; where they follow someone's design, it is named here and on the step's page.</p></div>`],
      ["app", "This app", `<div class="card"><table class="lic"><tr><th>License</th><th>Copyright</th><th>Files</th></tr>
        ${L.app.map((g) => `<tr><td><a href="https://spdx.org/licenses/${esc(g.license.split(" ")[0])}.html">${fold(g.license)}</a></td><td>${fold(g.copyright)}</td><td>${g.files}: ${esc(g.where.join(", "))}</td></tr>`).join("")}</table>
      <p class="muted">From the <a href="https://reuse.software/">REUSE</a> information of the <a href="${REPO}">source code</a>; the license texts are in its LICENSES folder.</p></div>`],
      ["packages", "Python packages", `<div class="card"><table class="lic"><tr><th>Package</th><th>Version</th><th>License</th></tr>
        ${L.packages.map((p) => `<tr><td><a href="${esc(p.url)}">${esc(p.name)}</a></td><td>${esc(p.version)}</td><td>${fold(p.license)}</td></tr>`).join("")}</table></div>`],
      ["bundled", "Also in the desktop app", `<div class="card"><ul>${L.bundled.map((b) => `<li><a href="${esc(b.url)}">${esc(b.name)}</a> (${fold(b.license)}): ${fold(b.note)}</li>`).join("")}</ul></div>`],
    ]);
  }
  document.getElementById("main").innerHTML = head + body;
  document.querySelectorAll("[data-copy]").forEach((b) => b.onclick = async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied"; } catch (e) { b.textContent = "Select and copy it"; }
  });
  const at = document.querySelector(".agent-tabs");
  if (at) {
    const card = at.parentElement;
    at.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
      at.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
      card.querySelectorAll(":scope > [data-p]").forEach((x) => x.hidden = x.dataset.p !== t.dataset.t);
      localStorage.setItem("agent", t.dataset.t);
    });
    at.querySelector(`.tab[data-t="${localStorage.getItem("agent")}"]`)?.click();
  }
  const sw = document.getElementById("agents");
  if (sw) sw.onchange = async () => {
    await api("/settings", {method: "PUT", body: JSON.stringify({agents: sw.checked})});
  };
}

// ------------------------------------------------------------------ one setting: how to enter it
// Settings that are the same thing in other units open the page of the main one.
const SAME_AS = {cura_flow_percent: "extrusion_multiplier", "max_print_speed_mm_s_at_0.2mm": "max_volumetric_speed_mm3_s",
  max_overhang_deg: "support_angle_deg", scale_y_percent: "scale_x_percent"};
function settingPage(k) { return (SAME_AS[k] || k).replaceAll(".", "_"); }

async function settingPage_(pid, key) {
  const p = await api("/projects/" + pid);
  const real = Object.keys(p.settings).find((k) => settingPage(k) === key) || key;
  const g = await api("/projects/" + pid + "/settings/" + encodeURIComponent(real));
  const tabs = g.software.map((s, i) => `<button type="button" class="tab${i === 0 ? " on" : ""}" data-t="${esc(s.id)}">${esc(s.program)}</button>`).join("");
  const panes = g.software.map((s, i) => `<div data-p="${esc(s.id)}"${i === 0 ? "" : " hidden"}>${s.none
    ? `<p class="muted">${esc(s.none)}</p>`
    : `<ol class="how">${s.where.map((w) => `<li>${esc(w)}</li>`).join("")}</ol>
       <table class="lic"><tr><th>Setting</th><td><code>${esc(s.name || "–")}</code></td></tr>
         <tr><th>Enter</th><td><b>${esc(s.value)}</b></td></tr></table>
       ${s.note ? `<p class="muted">${esc(s.note)}</p>` : ""}`}</div>`).join("");
  main.innerHTML = `<p><a href="#/f/${esc(pid)}">← ${esc(p.name)}</a></p>
    <h1>${esc(g.title)}</h1>
    <p>Found: <b>${esc(g.value)}</b> <span class="muted">(${esc(g.key.replaceAll("_", " "))})</span></p>
    <div class="card"><div class="tabs">${tabs}</div>${panes}</div>
    <p class="muted">Menu names are those of Cura 5, PrusaSlicer 2.8 and OrcaSlicer 2; other versions can differ a little.</p>`;
  const box = main.querySelector(".card");
  box.querySelectorAll(".tab").forEach((t) => t.onclick = () => {
    box.querySelectorAll(".tab").forEach((x) => x.classList.toggle("on", x === t));
    box.querySelectorAll("[data-p]").forEach((x) => x.hidden = x.dataset.p !== t.dataset.t);
    localStorage.setItem("slicer", t.dataset.t);
  });
  const pref = localStorage.getItem("slicer");
  box.querySelector(`.tab[data-t="${pref}"]`)?.click();
}

// ------------------------------------------------------------------ router
async function route() {
  document.querySelectorAll(".viewer").forEach((e) => e._cleanup && e._cleanup());
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  try {
    if (parts[0] === "f" && parts.length === 2) await project(parts[1]);
    else if (parts[0] === "f" && parts.length === 3) await stepPage(parts[1], parts[2]);
    else if (parts[0] === "f" && parts.length === 4 && parts[2] === "set") await settingPage_(parts[1], parts[3]);
    else if (parts[0] === "about") await about(parts[1]);
    else if (parts[0] === "settings") await settingsPage();
    else await home();
  } catch (e) { fail(e); }
  window.scrollTo(0, 0);
  // remembered across restarts: an agent can open the app at the last page (MCP open_page last=true)
  fetch("/api/ui/last", {method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify({route: location.hash || "#/"})}).catch(() => {});
}
window.addEventListener("hashchange", route);
usbRefresh().finally(route);
api("/info").then((i) => { document.getElementById("version").textContent = "Version " + i.version; }).catch(() => {});
