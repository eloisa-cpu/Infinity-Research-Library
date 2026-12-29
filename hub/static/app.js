"use strict";
// The page holds no secrets: Google's short-lived token is handed to the local server once and then forgotten here.
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = u => /^https?:\/\//i.test(u || "") ? esc(u) : "#";
const ext = (u, t, cls = "") => u?.startsWith("sample:") ? `<button type="button" class="${cls || "lnk"}" data-sample="${esc(u.slice(7))}">${t}</button>` : u ? `<a href="${safeUrl(u)}" target="_blank" rel="noopener noreferrer" class="${cls}">${t}</a>` : "";
let CFG, ME, CHAT = [], CHATCO = "", nav = 0;

async function api(path, opt = {}) {
  const o = { method: opt.method || (opt.body ? "POST" : "GET"), headers: { "X-Hub": "1" } };
  if (opt.body) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opt.body); }
  let r;
  try { r = await fetch("/api" + path, o); } catch { throw new Error("The Hub is not running. Start it again with python run.py."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "/session") { ME = null; login(typeof j.detail === "string" && j.code === "signin" ? j.detail : ""); throw new Error("signin"); }
    throw new Error(typeof j.detail === "string" ? j.detail : "That did not work. Check the fields and try again.");
  }
  return j;
}
let tt;
function toast(t) { const e = $("#toast"); e.textContent = t; e.classList.add("on"); clearTimeout(tt); tt = setTimeout(() => e.classList.remove("on"), 4500); }
const fail = e => { if (e.message !== "signin") toast(e.message); };
async function busy(b, f) { b.disabled = true; try { return await f(); } catch (e) { fail(e); } finally { b.disabled = false; } }

const fmt = d => { if (!d) return ""; const [y, m, x] = d.slice(0, 10).split("-").map(Number); return new Date(y, m - 1, x).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); };
const localToday = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };
const cname = id => ME.companies.find(c => c.id === id)?.name || "";
const colink = id => cname(id) ? `<a href="#/company/${esc(id)}">${esc(cname(id))}</a>` : "";
const clink = (id, t) => `<a href="#/doc/${encodeURIComponent(id)}">${t}</a>`;
document.addEventListener("click", e => { const b = e.target.closest?.("[data-sample]"); if (b) toast(b.dataset.sample === "drive" ? "Sample file. In live mode this opens the original in Google Drive." : "Sample task. In live mode this opens the task in Asana."); });
const KIND = { "application/vnd.google-apps.document": "Google Doc", "application/vnd.google-apps.spreadsheet": "Google Sheet", "application/vnd.google-apps.presentation": "Google Slides", "application/pdf": "PDF",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel", "text/markdown": "Markdown", "text/plain": "Text", "text/csv": "CSV", "application/vnd.google-apps.folder": "Folder" };
const kindOf = m => KIND[m] || (m ? m.split("/").pop().split(".").pop() : "");
function status(s) {
  if (!s) return "";
  const t = s.toLowerCase();
  const c = /unsigned|waiting|pending|to do|draft|expir/.test(t) ? "warn" : /blocked|overdue|lost|terminated/.test(t) ? "bad" : /active|signed|done|customer|paid|in force|complete|confirmed/.test(t) ? "ok" : /progress|open|conversation/.test(t) ? "acc" : "";
  return `<span class="tag ${c}">${esc(s)}</span>`;
}
const classTag = d => d.class_status === "confirmed" ? esc(d.doc_type) : d.class_status === "suggested" ? `${esc(d.doc_type)} <span class="tag warn">Suggested</span>` : `<span class="tag">Unclassified</span>`;
const source = r => r.source_doc ? `<div class="src">Source: ${r.source_name === "Drive document" ? "Drive document (not in the library)" : clink(r.source_doc, esc(r.source_name))}</div>` : `<div class="src">Entered by ${esc(r.created_by)}</div>`;
const opts = (l, v, first) => (first !== undefined ? `<option value="">${esc(first)}</option>` : "") + l.map(x => { const [k, t] = Array.isArray(x) ? x : [x, x]; return `<option value="${esc(k)}" ${k === v ? "selected" : ""}>${esc(t)}</option>`; }).join("");
const coOpts = (v, first) => opts(ME.companies.map(c => [c.id, c.name]), v, first);
const can = s => ME.sections.includes(s);

// ------------------------------------------------------------------ sign-in (same Google flow as the Research Library)
let gsi;
const loadGsi = () => gsi ||= new Promise((ok, no) => { const s = document.createElement("script"); s.src = "https://accounts.google.com/gsi/client"; s.onload = ok; s.onerror = () => { gsi = null; no(new Error("Google's sign-in script could not be loaded. Check the internet connection.")); }; document.head.append(s); });
async function googleSignIn() {
  await loadGsi();
  const token = await new Promise((ok, no) => google.accounts.oauth2.initTokenClient({ client_id: CFG.client_id, scope: CFG.scope,
    callback: r => r.access_token ? ok(r.access_token) : no(new Error(r.error_description || r.error || "Google did not sign you in")),
    error_callback: e => no(new Error(e.type === "popup_closed" ? "The Google window was closed before sign-in finished." : e.type === "popup_failed_to_open" ? "Your browser blocked the Google window. Allow pop-ups for this page." : e.message || "Google sign-in failed"))
  }).requestAccessToken({ prompt: "select_account" }));
  await api("/session", { body: { access_token: token } });
}
function login(msg = "") {
  $("#app").innerHTML = `<div class="login"><h1>Intelligence Hub</h1>` + (CFG.demo ?
    `<p>Demo with made-up companies and files. Choose who to sign in as to compare what each role can see.</p><div class="stack" style="gap:8px">${CFG.demo_users.map(u => `<button class="btn" data-u="${esc(u.email)}" style="text-align:left">${esc(u.name)} <span class="mut">${esc(u.role)}</span></button>`).join("")}</div>` :
    `<p>Sign in with your work Google account. The Hub gets read-only access and shows only files you can already open in Drive.</p><div><button class="btn p" id="g">Sign in with Google</button></div>
     <details class="sm mut"><summary>Google shows “redirect_uri_mismatch” or “origin not allowed”?</summary><p style="margin-top:6px">The Hub's address has to be added once to the existing Google sign-in settings. Open Google Cloud Console, go to APIs &amp; Services, Credentials, open the Research Library's web client, and add <b>http://localhost</b> and <b>${esc(location.origin)}</b> under Authorized JavaScript origins. It can take a few minutes to work.</p>${location.hostname !== "localhost" ? `<p class="err">Open the Hub at http://localhost:${esc(location.port)} instead of this address.</p>` : ""}</details>`) +
    `<p class="err" id="lerr" role="alert">${esc(msg)}</p></div>`;
  $$("[data-u]").forEach(b => b.onclick = () => busy(b, async () => { await api("/demo-session", { body: { email: b.dataset.u } }); location.hash = "#/"; start(); }));
  if ($("#g")) { loadGsi().catch(() => {}); $("#g").onclick = async e => { e.target.disabled = true; $("#lerr").textContent = ""; try { await googleSignIn(); await start(); } catch (x) { if ($("#lerr")) $("#lerr").textContent = x.message; } if (e.target) e.target.disabled = false; }; }
}

// ------------------------------------------------------------------ frame
async function start() {
  CFG ||= await api("/config");
  try { ME = await api("/me"); } catch {
    if (!CFG.demo || start.tried) return;
    start.tried = true;                       // sample mode opens directly, without a sign-in page
    await api("/demo-session", { body: { email: CFG.demo_users[0].email } }); ME = await api("/me");
  }
  CHAT = [];
  frame(); route();
  if (ME.sync) watchSync();
}
function frame() {
  const L = [["dashboard", "Dashboard", "#/"], ["companies", "Companies", "#/companies"], ["investors", "Investors", "#/investors"], ["projects", "Projects", "#/projects"], ["documents", "Documents", "#/documents"], ["assistant", "Assistant", "#/assistant"], ["tasks", "Tasks", "#/tasks"]];
  $("#app").innerHTML = `<div class="layout"><nav class="side" aria-label="Main"><div class="brand">Intelligence Hub${CFG.demo ? ` <span class="tag warn">Sample data</span>` : ""}</div>${L.filter(l => can(l[0])).map(l => `<a class="nav" href="${l[2]}">${l[1]}</a>`).join("")}
    ${ME.admin ? `<div class="grp">Admin</div><a class="nav" href="#/admin">People and roles</a>` : ""}
    <div class="who">${CFG.demo ? `<label class="sm">Signed in as<select id="du">${opts(CFG.demo_users.map(u => [u.email, u.name]), ME.email)}</select></label>` : `<b>${esc(ME.name)}</b>`}${esc(ME.role)}${ME.is_admin ? `<label class="sm" style="display:block;margin-top:8px">Preview as role<select id="va">${opts(ME.roles, ME.role)}</select></label>` : "<br>"}${CFG.demo ? "" : `<button id="out">Sign out</button>`}</div></nav>
    <div><div class="top"><button class="btn menu" id="menu" aria-label="Menu">☰</button>${can("documents") ? `<form id="gs" role="search"><input type="search" name="q" placeholder="Search documents, companies and facts" aria-label="Search" autocomplete="off"><button class="btn">Search</button></form>` : ""}</div>
    ${CFG.demo ? `<div class="banner sample" role="note"><b>Sample data</b> Documents, contracts, people, amounts and tasks are invented. Google Drive and Asana are not connected.</div>` : ""}
    ${ME.role !== ME.real_role ? `<div class="banner">Simulated view: this is what the ${esc(ME.role)} role sees with your own Drive access. <button class="btn s" id="vb">Back to ${esc(ME.real_role)}</button></div>` : ""}
    <div class="banner" id="sync" hidden></div><main id="main" tabindex="-1"></main></div></div>`;
  const as = role => api("/view-as", { body: { role } }).then(() => { location.hash = "#/"; return start(); }).catch(fail);
  $("#va")?.addEventListener("change", e => as(e.target.value)); $("#vb")?.addEventListener("click", () => as(null));
  $("#du")?.addEventListener("change", e => api("/demo-session", { body: { email: e.target.value } }).then(() => { location.hash = "#/"; return start(); }).catch(fail));
  if ($("#out")) $("#out").onclick = async () => { await api("/session", { method: "DELETE" }).catch(() => {}); ME = null; login(); };
  $("#menu").onclick = () => $(".side").classList.toggle("open");
  $("#gs")?.addEventListener("submit", e => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) location.hash = "#/search?" + new URLSearchParams({ q, mode: localStorage.mode || "hybrid" }); });
}
let syncT;
async function watchSync() {
  clearTimeout(syncT);
  const j = await api("/sync").catch(() => null), b = $("#sync");
  if (!j || !b) return;
  if (j.running) { b.hidden = false; b.textContent = `Reading documents: ${j.done} of ${j.total}. ${j.current}`; syncT = setTimeout(watchSync, 900); return; }
  const m = [j.note, j.errors?.length ? `${j.errors.length} could not be read: ${j.errors.join("; ")}` : ""].filter(Boolean).join(" ");
  b.hidden = !m; b.textContent = m;
  toast(`Sync finished. ${j.updated || 0} updated, ${j.unchanged || 0} unchanged.`);
  if (/^#\/(documents|company|doc|$)/.test(location.hash || "#/")) route();
}
const PAGES = { "": dashboard, companies: () => companies(false), investors: () => companies(true), company, projects, project, documents, doc: docPage, search: searchPage, assistant, tasks, admin };
async function route() {
  if (!ME) return;
  const [path, qs] = (location.hash.slice(2) || "").split("?"), [p, ...rest] = path.split("/"), n = ++nav, main = $("#main");
  $(".side").classList.remove("open");
  $$(".side a.nav").forEach(a => { const on = a.getAttribute("href").slice(2) === p || (p === "company" && a.textContent === "Companies") || (p === "project" && a.textContent === "Projects") || (p === "doc" && a.textContent === "Documents"); a.classList.toggle("on", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  const slow = setTimeout(() => { if (n === nav) main.innerHTML = `<p class="mut">Loading…</p>`; }, 250);
  try {
    const f = PAGES[p]; if (!f) throw new Error("This page does not exist.");
    const draw = await f(rest.map(decodeURIComponent), new URLSearchParams(qs || ""));
    clearTimeout(slow); if (n !== nav) return;
    main.innerHTML = draw.html; draw.ready?.(main); document.title = ($("h1", main)?.textContent || "Hub") + (CFG.demo ? " · SAMPLE DATA" : "") + " · Intelligence Hub";
  } catch (e) { clearTimeout(slow); if (n === nav && e.message !== "signin") main.innerHTML = `<h1>Could not open this page</h1><p class="mut" style="margin-top:8px">${esc(e.message)}</p>`; }
}
const reload = () => route();
addEventListener("hashchange", () => { route(); scrollTo(0, 0); });

// ------------------------------------------------------------------ dashboard
async function dashboard() {
  const d = await api("/dashboard"), li = (a, b, r = "") => `<div class="li"><div>${a}${b ? `<div class="sm mut">${b}</div>` : ""}</div>${r}</div>`;
  const box = (t, items, none, more = "") => `<section class="panel"><div class="ph"><h2>${t}</h2>${more}</div>${items.join("") || `<p class="empty">${none}</p>`}</section>`;
  const today = localToday();
  return { html: `<div class="head"><h1>Dashboard</h1></div>
  <div class="stats">${can("companies") ? `<a href="#/companies"><b>${d.companies.length}</b><span>Companies and partners</span></a>` : ""}${can("investors") ? `<a href="#/investors"><b>${d.investors.length}</b><span>Investors</span></a>` : ""}${can("projects") ? `<a href="#/projects"><b>${d.projects.length}</b><span>Active projects</span></a>` : ""}${can("documents") ? `<a href="#/documents"><b>${d.n_documents}</b><span>Documents</span></a>` : ""}<div><b>${d.open_items}</b><span>Open items</span></div></div>
  <div class="g2"><div class="stack">
    ${box("Upcoming tasks and deadlines", d.upcoming.map(u => `<div class="li"><span class="date">${fmt(u.date)}</span><div style="flex:1">${u.url ? ext(u.url, esc(u.title)) : esc(u.title)}<div class="sm mut">${[colink(u.company_id), u.kind === "task" ? "Asana task" : "Deadline", esc(u.assignee)].filter(Boolean).join(" · ")}</div></div>${u.date < today ? `<span class="tag bad">Overdue</span>` : status(u.status)}</div>`), "Nothing is due.") + (d.tasks_note ? `<p class="sm mut">${esc(d.tasks_note)}</p>` : "")}
    ${box("Latest updates", d.updates.map(u => `<div class="li"><span class="date">${fmt(u.date)}</span><div style="flex:1">${esc(u.title)}<div class="sm mut">${colink(u.company_id)}</div></div></div>`), "No updates yet.")}
    ${can("documents") ? box("Recent documents", d.documents.map(x => li(clink(x.id, esc(x.name)), [colink(x.company_id), kindOf(x.mime)].filter(Boolean).join(" · "), `<span class="sm mut nw">${fmt(x.modified)}</span>`)), "No documents yet.", `<a href="#/documents">All documents</a>`) : ""}
  </div><div class="stack">
    ${box("Active projects", d.projects.map(p => li(`<a href="#/project/${p.id}">${esc(p.title)}</a>`, [colink(p.company_id), p.date ? "Due " + fmt(p.date) : ""].filter(Boolean).join(" · "), status(p.status))), "No active projects.")}
    ${box("Companies and partners", d.companies.map(c => li(`<a href="#/company/${esc(c.id)}">${esc(c.name)}</a>`, esc(c.kind), status(c.status))), "None yet.")}
    ${can("investors") ? box("Investors", d.investors.map(c => li(`<a href="#/company/${esc(c.id)}">${esc(c.name)}</a>`, "", status(c.status))), "No investors added yet.", ME.edit ? `<a href="#/investors">Add</a>` : "") : ""}
    ${box("Recently opened by you", d.recent.map(r => li(`<a href="#/${{ company: "company", document: "doc", project: "project" }[r.kind]}/${encodeURIComponent(r.id)}">${esc(r.title)}</a>`, r.kind[0].toUpperCase() + r.kind.slice(1))), "Pages you open will be listed here.")}
  </div></div>` };
}

// ------------------------------------------------------------------ tables with sorting
function table(cols, rows, sort, none) {
  let [k, dir] = sort;
  const id = "t" + Math.random().toString(36).slice(2);
  const draw = r => { const c = cols[k]; const s = [...r].sort((a, b) => { const x = c.v(a) ?? "", y = c.v(b) ?? ""; return (x === "" ? 1 : y === "" ? -1 : typeof x === "number" ? x - y : String(x).localeCompare(String(y))) * (x === "" || y === "" ? 1 : dir); });
    return `<table><thead><tr>${cols.map((c, i) => `<th ${i === k ? `aria-sort="${dir > 0 ? "ascending" : "descending"}"` : ""}>${c.v ? `<button data-c="${i}">${c.t}${i === k ? (dir > 0 ? " ↑" : " ↓") : ""}</button>` : c.t}</th>`).join("")}</tr></thead><tbody>${s.map(x => `<tr>${cols.map(c => `<td class="${c.nw ? "nw" : ""}">${c.h(x)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${cols.length}" class="mut">${none}</td></tr>`}</tbody></table>`; };
  return { html: `<div class="tw" id="${id}">${draw(rows)}</div>`, ready(after, get = () => rows) { const el = document.getElementById(id); const re = () => { el.innerHTML = draw(get()); after?.(); };
    el.addEventListener("click", e => { const b = e.target.closest("[data-c]"); if (!b) return; const i = +b.dataset.c; dir = i === k ? -dir : 1; k = i; re(); }); after?.(); return re; } };
}

// ------------------------------------------------------------------ dialogs
function dialog(title, body, onSave, save = "Save") {
  const d = document.createElement("dialog");
  d.innerHTML = `<form class="grid"><h2 class="full" style="margin:0">${esc(title)}</h2>${body}<p class="err full" role="alert"></p><div class="row full" style="justify-content:flex-end"><button type="button" class="btn" data-x>Cancel</button>${onSave ? `<button class="btn p">${save}</button>` : ""}</div></form>`;
  document.body.append(d); d.showModal();
  d.addEventListener("close", () => d.remove()); $("[data-x]", d).onclick = () => d.close();
  $("form", d).onsubmit = async e => { e.preventDefault(); const b = $(".btn.p", d); if (!b) return; b.disabled = true; $(".err", d).textContent = "";
    try { await onSave(e.target); d.close(); } catch (x) { $(".err", d).textContent = x.message === "signin" ? "" : x.message; if (x.message === "signin") d.close(); } b.disabled = false; };
  return d;
}
const F = (label, inner, full) => `<label class="f ${full ? "full" : ""}">${label}${inner}</label>`;
const checks = (name, all, on) => `<div class="row">${all.map(x => `<label class="row sm" style="gap:5px"><input type="checkbox" name="${name}" value="${esc(x)}" ${on.includes(x) ? "checked" : ""}>${esc(x)}</label>`).join("")}</div>`;
const checked = (f, n) => $$(`[name=${n}]:checked`, f).map(x => x.value);

// ------------------------------------------------------------------ companies
async function companies(inv) {
  const all = await api("/companies"), rows = all.filter(c => (c.kind === "Investor") === inv);
  let q = "", st = "";
  const t = table([{ t: "Name", v: c => c.name, h: c => `<a href="#/company/${esc(c.id)}">${esc(c.name)}</a>` }, { t: "Type", v: c => c.kind, h: c => esc(c.kind) }, { t: "Status", v: c => c.status, h: c => status(c.status) }, { t: "Our owners", v: c => c.owners, h: c => esc(c.owners) },
    { t: "Open items", v: c => c.n_open, h: c => c.n_open || "" }, { t: "Documents", v: c => c.n_docs, h: c => c.n_docs || "" }, { t: "Last update", v: c => c.last, h: c => fmt(c.last), nw: 1 }], rows, [0, 1], inv ? "No investors yet." : "No companies yet.");
  return { html: `<div class="head"><h1>${inv ? "Investors" : "Companies and partners"}</h1>${ME.edit ? `<button class="btn p" id="add">Add ${inv ? "investor" : "company"}</button>` : ""}</div>
    <div class="row" style="margin-bottom:12px"><input id="f" placeholder="Filter by name" aria-label="Filter by name"><select id="s" aria-label="Status">${opts([...new Set(rows.map(r => r.status).filter(Boolean))], "", "Any status")}</select></div>${t.html}`,
    ready() {
      const re = t.ready(null, () => rows.filter(c => c.name.toLowerCase().includes(q) && (!st || c.status === st)));
      $("#f").oninput = e => { q = e.target.value.toLowerCase(); re(); }; $("#s").onchange = e => { st = e.target.value; re(); };
      if ($("#add")) $("#add").onclick = () => dialog(inv ? "Add investor" : "Add company", F("Name", `<input name="name" required>`) + F("Type", `<select name="kind">${opts(inv ? ["Investor"] : ME.company_kinds.filter(k => k !== "Investor"), "")}</select>`) + F("Status", `<input name="status" placeholder="For example, in conversation">`) + F("Website", `<input name="website">`) + F("Overview", `<textarea name="summary" rows="3"></textarea>`, 1),
        async f => { const r = await api("/companies", { body: Object.fromEntries(new FormData(f)) }); ME = await api("/me"); location.hash = "#/company/" + r.id; }, "Add");
    } };
}
const SECT = { agreement: ["Contracts and agreements", "agreement", "Contract"], contact: ["Key contacts", "contact", "People"], update: ["Latest updates", "update", "Meeting notes"], project: ["Projects", "project", "Project"], deadline: ["Deadlines", "deadline", "Project"], openitem: ["Open items", "open item", "Project"], technical: ["Technical information", "technical note", "Technical"], note: ["Internal notes", "note", "Relationship brief"] };
function editRecord(kind, cid, docs, r) {
  const d = r?.data || {}, extra = { contact: [["role", "Role"], ["email", "Email"], ["note", "Note"]], agreement: [["value", "Value"]], project: [["owner", "Owner"]], openitem: [["owner", "Owner"]] }[kind] || [];
  dialog(`${r ? "Edit" : "Add"} ${SECT[kind][1]}`, F(kind === "contact" ? "Name" : "Title", `<input name="title" required value="${esc(r?.title)}">`, 1) + (kind === "contact" ? "" : F("Details", `<textarea name="body" rows="4">${esc(r?.body)}</textarea>`, 1) + F("Date", `<input type="date" name="date" value="${esc(r?.date)}">`)) +
    (["contact", "note", "update"].includes(kind) ? "" : F("Status", `<input name="status" value="${esc(r?.status)}">`)) + extra.map(([k, t]) => F(t, `<input data-k="${k}" value="${esc(d[k])}">`)).join("") +
    F("Source document", `<select name="source_doc">${opts(docs.map(x => [x.id, x.name]), r?.source_doc || "", "None: entered by hand")}</select>`) + F("Visible to roles that can see", `<select name="category">${opts(ME.all_doc_types.filter(t => ME.doc_types.includes(t)), r?.category || SECT[kind][2])}</select>`),
    async f => { const b = Object.fromEntries(new FormData(f)); b.data = { ...d }; $$("[data-k]", f).forEach(i => b.data[i.dataset.k] = i.value); await api("/records" + (r ? "/" + r.id : ""), { method: r ? "PATCH" : "POST", body: r ? b : { ...b, kind, company_id: cid } }); reload(); });
}
const taskRow = (t, showCo) => `<div class="li"><div>${ext(t.url, esc(t.title))}<div class="sm mut">${[showCo ? colink(t.company_id) : "", esc(t.project), t.assignee ? "Assigned to " + esc(t.assignee) : t.link_only ? "" : "Unassigned", t.due ? "Due " + fmt(t.due) : ""].filter(Boolean).join(" · ")}</div></div><div class="row">${t.link_only ? `<span class="tag">Link only</span>` : status(t.status)}${t.due && !t.completed && t.due < localToday() ? `<span class="tag bad">Overdue</span>` : ""}</div></div>`;
async function company([id], qs) {
  const D = await api("/companies/" + encodeURIComponent(id)), c = D.company, R = D.records, tab = qs.get("tab") || "overview";
  const ctl = r => ME.edit ? `<div class="row sm" style="flex:none"><button class="lnk" data-e="${r.id}">Edit</button><button class="lnk bad" data-d="${r.id}">Delete</button></div>` : "";
  const sec = (k, item, none) => `<section class="panel"><div class="ph"><h2>${SECT[k][0]}</h2>${ME.edit ? `<button class="lnk" data-a="${k}">Add</button>` : ""}</div>${R[k].map(r => `<div class="li"><div style="flex:1">${item(r)}${source(r)}</div>${ctl(r)}</div>`).join("") || `<p class="empty">${none}</p>`}</section>`;
  const gen = r => `<div class="row"><b style="font-weight:600">${esc(r.title)}</b>${status(r.status)}</div>${r.body ? `<div class="pre">${esc(r.body)}</div>` : ""}<div class="sm mut">${[fmt(r.date), ...Object.entries(r.data).filter(([k]) => k !== "project").map(([k, v]) => `${k[0].toUpperCase() + k.slice(1)}: ${esc(v)}`)].filter(Boolean).join(" · ")}</div>`;
  const S = {
    contact: () => sec("contact", r => `<b style="font-weight:600">${esc(r.title)}</b>${r.data.role ? `<div>${esc(r.data.role)}</div>` : ""}${r.data.email ? `<div>${esc(r.data.email)}</div>` : ""}${r.data.note ? `<div class="sm mut">${esc(r.data.note)}</div>` : ""}`, "No contacts you can see."),
    agreement: () => sec("agreement", gen, "No agreements you can see."), update: () => sec("update", gen, "No updates yet."), openitem: () => sec("openitem", gen, "Nothing is open."), deadline: () => sec("deadline", gen, "No deadlines."),
    technical: () => sec("technical", gen, "No technical information yet."), note: () => sec("note", gen, "No notes yet."),
    project: () => sec("project", r => can("projects") ? gen(r).replace(esc(r.title), `<a href="#/project/${r.id}">${esc(r.title)}</a>`) : gen(r), "No projects yet."),
    tasks: () => can("tasks") ? `<section class="panel"><div class="ph"><h2>Asana tasks</h2>${ME.edit ? `<span class="row"><button class="lnk" id="tl">Link a task</button><button class="lnk" id="as">Asana settings</button></span>` : ""}</div>${D.tasks.map(t => taskRow(t)).join("") || `<p class="empty">No related tasks.</p>`}${D.tasks_note ? `<p class="sm mut" style="margin-top:8px">${esc(D.tasks_note)}</p>` : ""}</section>` : "",
    docs: (types, title) => { const l = D.documents.filter(d => !types || types.includes(d.doc_type)).sort((a, b) => (b.modified || "").localeCompare(a.modified || "")); return `<section class="panel"><div class="ph"><h2>${title}</h2>${can("documents") ? `<a href="#/documents?company=${esc(id)}">Open in library</a>` : ""}</div>${l.map(d => `<div class="li"><div>${can("documents") ? clink(d.id, esc(d.name)) : esc(d.name)}<div class="sm mut">${[classTag(d), esc(d.topic)].filter(Boolean).join(" · ")}</div></div><span class="sm mut nw">${fmt(d.doc_date || d.modified)}</span></div>`).join("") || `<p class="empty">No documents you can see.</p>`}</section>`; },
  };
  const T = { overview: ["Overview", () => `<div class="g2"><div class="stack">${S.update()}${S.openitem()}${S.project()}</div><div class="stack">${S.contact()}${S.deadline()}${S.tasks()}</div></div>`],
    contracts: ["Contracts", () => `<div class="g2"><div class="stack">${S.agreement()}</div><div class="stack">${S.docs(["Contract", "Finance"], "Contract and finance files")}</div></div>`],
    meetings: ["Meetings", () => `<div class="g2"><div class="stack">${S.docs(["Meeting notes"], "Meeting notes and transcripts")}</div><div class="stack">${S.update()}</div></div>`],
    technical: ["Technical", () => `<div class="g2"><div class="stack">${S.technical()}</div><div class="stack">${S.docs(["Technical"], "Technical files")}</div></div>`],
    work: ["Projects and tasks", () => `<div class="g2"><div class="stack">${S.project()}${S.openitem()}</div><div class="stack">${S.tasks()}${S.deadline()}</div></div>`],
    documents: ["Documents", () => S.docs(null, "All documents")], notes: ["Internal notes", () => S.note()] };
  return { html: `<div class="head"><div><div class="row"><h1>${esc(c.name)}</h1>${CFG.demo ? `<span class="tag warn">Sample profile</span>` : ""}${status(c.status)}</div><p class="mut" style="margin-top:6px">${[esc(c.kind), ext(c.website, esc((c.website || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""))), c.owners ? "Our owners: " + esc(c.owners) : "", ...c.links.map(l => ext(l.url, esc(l.title)))].filter(Boolean).join(" · ")}</p></div>
    <div class="row">${can("assistant") ? `<a class="btn" href="#/assistant?company=${esc(id)}">Ask about ${esc(c.name)}</a>` : ""}${ME.edit ? `<button class="btn" id="ed">Edit profile</button>` : ""}${ME.admin ? `<button class="btn" id="ac">Access and AI</button>` : ""}</div></div>
    ${c.summary ? `<p class="pre" style="max-width:820px;margin-bottom:6px">${esc(c.summary)}</p>${c.summary_source ? `<div class="src" style="margin-bottom:16px">Source: ${clink(c.summary_source, esc(D.documents.find(d => d.id === c.summary_source)?.name || "Drive document"))}</div>` : `<div style="height:10px"></div>`}` : ""}
    <nav class="tabs" aria-label="Profile sections">${Object.entries(T).map(([k, [t]]) => `<a href="#/company/${esc(id)}?tab=${k}" class="${k === tab ? "on" : ""}">${t}</a>`).join("")}</nav>${(T[tab] || T.overview)[1]()}
    <p class="sm mut" style="margin-top:16px">You see only entries your role allows and whose source file you can open in Drive.</p>`,
    ready(m) {
      const all = Object.values(R).flat();
      $$("[data-a]", m).forEach(b => b.onclick = () => editRecord(b.dataset.a, id, D.documents));
      $$("[data-e]", m).forEach(b => b.onclick = () => { const r = all.find(x => x.id == b.dataset.e); editRecord(r.kind, id, D.documents, r); });
      $$("[data-d]", m).forEach(b => b.onclick = () => { const r = all.find(x => x.id == b.dataset.d); dialog("Delete this entry?", `<p class="full">“${esc(r.title)}” is removed from the Hub. Files in Drive are not affected.</p>`, async () => { await api("/records/" + r.id, { method: "DELETE" }); reload(); }, "Delete entry"); });
      if ($("#ed")) $("#ed").onclick = () => dialog("Edit profile", F("Name", `<input name="name" required value="${esc(c.name)}">`) + F("Type", `<select name="kind">${opts(ME.company_kinds, c.kind)}</select>`) + F("Status", `<input name="status" value="${esc(c.status)}">`) + F("Website", `<input name="website" value="${esc(c.website)}">`) + F("Our owners", `<input name="owners" value="${esc(c.owners)}">`, 1) + F("Overview", `<textarea name="summary" rows="5">${esc(c.summary)}</textarea>`, 1), async f => { await api("/companies/" + id, { method: "PATCH", body: Object.fromEntries(new FormData(f)) }); reload(); });
      if ($("#ac")) $("#ac").onclick = () => dialog("Access and AI", `<div class="full stack" style="gap:6px"><b>Roles that can open this company</b><p class="sm mut">Leave all unticked to follow the general role settings. Admins always have access.</p>${checks("rr", ME.roles.filter(r => r !== "Admin"), c.restricted_roles)}</div>
        <div class="full stack" style="gap:6px"><b>AI assistant</b><label class="row"><input type="checkbox" name="ai" ${c.ai_allowed ? "checked" : ""}> Allow AI on this company's documents</label><p class="sm mut">When this is on, passages from these documents are sent to the AI provider (Anthropic) to answer questions. Check that your agreements with ${esc(c.name)} and your AI account's data-retention terms allow it.</p></div>`,
        async f => { await api("/companies/" + id, { method: "PATCH", body: { restricted_roles: checked(f, "rr"), ai_allowed: f.ai.checked } }); reload(); });
      if ($("#tl")) $("#tl").onclick = () => linkTask(id);
      if ($("#as")) $("#as").onclick = () => dialog("Asana settings", F("Asana project links, one per line", `<textarea name="p" rows="3" placeholder="https://app.asana.com/…">${esc((c.asana.projects || []).join("\n"))}</textarea>`, 1) + F("Also show tasks whose name matches", `<input name="q" value="${esc(c.asana.query)}">`, 1), async f => { await api("/companies/" + id, { method: "PATCH", body: { asana: { projects: f.p.value.split(/\s+/).filter(Boolean), query: f.q.value.trim() } } }); reload(); });
    } };
}
const linkTask = id => dialog("Link an Asana task", F("Task link", `<input name="url" required placeholder="https://app.asana.com/…">`, 1) + F(ME.asana ? "Title (leave empty to use the one in Asana)" : "Title", `<input name="title">`, 1) + (id ? "" : F("Company", `<select name="company_id">${coOpts("")}</select>`)), async f => { await api("/tasks/link", { body: { company_id: id, ...Object.fromEntries(new FormData(f)) } }); reload(); }, "Link task");

// ------------------------------------------------------------------ projects
async function projects() {
  const rows = await api("/projects");
  const t = table([{ t: "Project", v: p => p.title, h: p => `<a href="#/project/${p.id}">${esc(p.title)}</a>` }, { t: "Company", v: p => cname(p.company_id), h: p => colink(p.company_id) }, { t: "Status", v: p => p.status, h: p => status(p.status) }, { t: "Owner", v: p => p.data.owner, h: p => esc(p.data.owner) }, { t: "Due", v: p => p.date, h: p => fmt(p.date), nw: 1 }, { t: "Documents", v: p => p.n_docs, h: p => p.n_docs || "" }], rows, [4, 1], "No projects yet. Add one on a company page.");
  return { html: `<div class="head"><h1>Projects</h1></div>${t.html}`, ready: () => t.ready() };
}
async function project([id]) {
  const D = await api("/projects/" + id), p = D.project;
  return { html: `<div class="head"><div><div class="row"><h1>${esc(p.title)}</h1>${status(p.status)}</div><p class="mut" style="margin-top:6px">${[colink(p.company_id), p.data.owner ? "Owner: " + esc(p.data.owner) : "", p.date ? "Due " + fmt(p.date) : ""].filter(Boolean).join(" · ")}</p></div>${ME.edit ? `<button class="btn" id="e">Edit project</button>` : ""}</div>
    <p class="pre" style="max-width:820px">${esc(p.body)}</p><div style="margin:4px 0 16px">${source(p)}</div>
    <div class="g2"><div class="stack"><section class="panel"><div class="ph"><h2>Facts and updates</h2></div>${D.related.map(r => `<div class="li"><div><b style="font-weight:600">${esc(r.title)}</b><div class="pre">${esc(r.body)}</div>${source(r)}</div><span class="sm mut nw">${fmt(r.date)}</span></div>`).join("") || `<p class="empty">Nothing recorded yet.</p>`}</section>
    <section class="panel"><div class="ph"><h2>Documents</h2></div>${D.documents.map(d => `<div class="li"><div>${clink(d.id, esc(d.name))}<div class="sm mut">${classTag(d)}</div></div><span class="sm mut nw">${fmt(d.doc_date || d.modified)}</span></div>`).join("") || `<p class="empty">No documents are filed under this project.</p>`}</section></div>
    <section class="panel"><div class="ph"><h2>Asana tasks</h2></div>${D.tasks.map(t => taskRow(t)).join("") || `<p class="empty">No related tasks.</p>`}</section></div>`,
    ready() { if ($("#e")) $("#e").onclick = async () => editRecord("project", p.company_id, (await api("/companies/" + p.company_id)).documents, p); } };
}

// ------------------------------------------------------------------ documents
async function documents(_, qs) {
  const rows = await api("/documents"), f = { q: "", company: qs.get("company") || "", type: "", topic: "", project: "", state: "" };
  const uniq = k => [...new Set(rows.map(r => r[k]).filter(Boolean))].sort();
  const t = table([{ t: "Name", v: d => d.name, h: d => `${clink(d.id, esc(d.name))}${d.sync_status === "error" || d.sync_status === "no text" ? `<div class="sm err">${esc(d.sync_error)}</div>` : d.sync_status === "pending" ? `<div class="sm mut">Not synced yet</div>` : ""}` }, { t: "Company", v: d => cname(d.company_id), h: d => colink(d.company_id) }, { t: "Type", v: d => d.doc_type, h: classTag }, { t: "Topic", v: d => d.topic, h: d => esc(d.topic) }, { t: "Date", v: d => d.doc_date || d.modified?.slice(0, 10), h: d => fmt(d.doc_date || d.modified), nw: 1 }, { t: "Format", v: d => kindOf(d.mime), h: d => esc(kindOf(d.mime)) }, { t: "", h: d => ext(d.web_link, "Open in Drive"), nw: 1 }], rows, [4, -1], "No documents match.");
  const sel = (k, l, any) => `<select data-f="${k}" aria-label="${any}">${l}</select>`;
  return { html: `<div class="head"><div><h1>Documents</h1><p class="mut" style="margin-top:4px">${CFG.demo ? "Sample files stored with the Hub. In live mode this page shows files from Google Drive." : "Files stay in Google Drive. The Hub keeps details and a search index."}</p></div>${ME.edit ? `<div class="row"><button class="btn" id="sy">Sync changes</button><button class="btn p" id="ad">Add from Drive</button></div>` : ""}</div>
    <div class="row" style="margin-bottom:12px"><input data-f="q" placeholder="Filter by name, person or keyword" aria-label="Filter" style="width:240px">${sel("company", coOpts(f.company, "All companies"), "Company")}${sel("type", opts([...uniq("doc_type")], "", "All types"), "Type")}${uniq("project").length ? sel("project", opts(uniq("project"), "", "All projects"), "Project") : ""}${sel("state", opts([["review", "Needs review"], ["confirmed", "Reviewed"]], "", "Any review state"), "Review state")}</div>${t.html}`,
    ready() {
      const re = t.ready(null, () => rows.filter(d => (!f.company || d.company_id === f.company) && (!f.type || d.doc_type === f.type) && (!f.project || d.project === f.project) && (!f.state || (d.class_status === "confirmed") === (f.state === "confirmed")) && (!f.q || [d.name, d.topic, ...d.people, ...d.keywords].join(" ").toLowerCase().includes(f.q.toLowerCase()))));
      $$("[data-f]").forEach(e => e.addEventListener(e.tagName === "INPUT" ? "input" : "change", () => { f[e.dataset.f] = e.value; re(); })); re();
      if ($("#sy")) $("#sy").onclick = e => busy(e.target, async () => { const r = await api("/sync", { method: "POST" }); r.started ? watchSync() : toast(rows.length ? "A sync is already running." : "Add documents first."); });
      if ($("#ad")) $("#ad").onclick = () => driveDialog(f.company);
    } };
}
function driveDialog(cid) {
  const d = dialog("Add documents from Drive", `<div class="full row"><input name="q" style="flex:1" placeholder="Search your Drive, or paste a file or folder link" aria-label="Search Drive"><button type="button" class="btn" id="dq">Search</button></div><div class="full" id="dl" style="max-height:42vh;overflow:auto"><p class="mut">Only the files you tick are read and indexed. Nothing in Drive changes.</p></div>` + F("File under", `<select name="c">${coOpts(cid, "Decide later")}</select>`, 1),
    async f => { const ids = checked(f, "id"); if (!ids.length) throw new Error("Tick at least one file"); const r = await api("/drive/add", { body: { ids, company_id: f.c.value || null } }); toast(`${r.added} added.`); reload(); if (r.added) watchSync(); }, "Add ticked files");
  const go = async p => { const l = $("#dl", d); l.innerHTML = `<p class="mut">Looking in Drive…</p>`;
    try { const r = await api("/drive?" + new URLSearchParams(p)); l.innerHTML = (r.folder ? `<p class="sm mut">Folder: ${esc(r.folder.name)}</p>` : "") + (r.files.map(x => x.folder ? `<div class="li"><button type="button" class="lnk" data-o="${esc(x.id)}">${esc(x.name)}</button><span class="sm mut">Folder</span></div>` : `<div class="li"><label class="row" style="flex-wrap:nowrap;align-items:baseline"><input type="checkbox" name="id" value="${esc(x.id)}" ${x.added ? "disabled" : ""}><span>${esc(x.name)}${x.copies ? ` <span class="sm mut">(${x.copies} identical ${x.copies > 1 ? "copies" : "copy"} left out)</span>` : ""}</span></label><span class="sm mut nw">${x.added ? "Already added" : x.supported ? esc(kindOf(x.mime)) + " · " + fmt(x.modified) : "Can be listed, not searched"}</span></div>`).join("") || `<p class="empty">Nothing found.</p>`);
      $$("[data-o]", l).forEach(b => b.onclick = () => go({ folder: b.dataset.o })); } catch (e) { l.innerHTML = `<p class="err">${esc(e.message)}</p>`; } };
  const q = $("[name=q]", d); $("#dq", d).onclick = () => go({ q: q.value }); q.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); go({ q: q.value }); } };
}
function mark(t, ms) { let o = "", p = 0; for (const [a, b] of ms) { o += esc(t.slice(p, a)) + "<mark>" + esc(t.slice(a, b)) + "</mark>"; p = b; } return o + esc(t.slice(p)); }
async function docPage([id]) {
  const d = await api("/documents/" + encodeURIComponent(id)), u = `/api/documents/${encodeURIComponent(id)}/file`, up = x => x === "original" ? "Download original" : "Download " + x.toUpperCase();
  return { html: `<div class="head"><div><h1>${esc(d.name)}</h1><p class="mut" style="margin-top:6px">${[esc(kindOf(d.mime)), "Changed " + fmt(d.modified), colink(d.company_id)].filter(Boolean).join(" · ")}</p></div>
    <div class="row">${ext(d.web_link, "Open in Drive", "btn p")}${d.formats.map(f => `<a class="btn" href="${u}?format=${f}" download>${up(f)}</a>`).join("")}</div></div>
    <div class="g2"><div class="stack"><section class="panel"><div class="ph"><h2>Preview</h2>${d.pdf_preview ? `<div class="seg"><button class="on" data-v="text">Text</button><button data-v="pages">Pages</button></div>` : ""}</div><div id="pv"><div class="doc pre">${esc(d.text) || `<span class="mut">${esc(d.sync_error || "Not synced yet.")}</span>`}</div>${d.text_length > d.text.length ? `<p class="sm mut">The first part is shown. Open the file in Drive for the rest.</p>` : ""}</div></section></div>
    <div class="stack"><section class="panel"><div class="ph"><h2>Summary</h2></div><div id="sum">${d.summary ? `<div class="a">${md(d.summary)}</div><p class="sm mut">${d.summary_source === "AI" ? "Written by AI. Check important points in the document." : "Key sentences picked on this computer and quoted word for word. No AI was used."}</p>` : `<p class="empty">No summary yet.</p>`}</div>${can("assistant") ? `<div class="row" style="margin-top:8px"><button class="btn s" id="sm">${d.summary ? "Summarize again" : "Summarize"}</button><a class="btn s" href="#/assistant?doc=${encodeURIComponent(id)}">Ask about this document</a></div>` : ""}</section>
    <section class="panel"><div class="ph"><h2>Details</h2>${ME.edit ? `<button class="lnk" id="cl">${d.class_status === "confirmed" ? "Edit" : "Review"}</button>` : ""}</div>${d.class_status !== "confirmed" ? `<p class="sm" style="margin-bottom:10px"><span class="tag warn">Not reviewed</span> Until someone confirms these details, only roles that may see unclassified documents can open this one.</p>` : ""}
      <dl><dt>Type</dt><dd>${classTag(d)}</dd><dt>Topic</dt><dd>${esc(d.topic) || "–"}</dd><dt>Date</dt><dd>${fmt(d.doc_date) || "–"}</dd><dt>Project</dt><dd>${esc(d.project) || "–"}</dd><dt>People</dt><dd>${esc(d.people.join(", ")) || "–"}</dd><dt>Keywords</dt><dd>${esc(d.keywords.join(", ")) || "–"}</dd></dl></section>
    ${d.used_by.length ? `<section class="panel"><div class="ph"><h2>Used as the source for</h2></div>${d.used_by.map(r => `<div class="li"><div>${esc(r.title)}</div><span class="sm mut nw">${esc(SECT[r.kind][1])}</span></div>`).join("")}</section>` : ""}
    ${ME.edit ? `<button class="lnk bad" id="rm" style="justify-self:start">Remove from the Hub</button>` : ""}</div></div>`,
    ready(m) {
      const text = $("#pv").innerHTML;
      $$("[data-v]", m).forEach(b => b.onclick = () => { $$("[data-v]", m).forEach(x => x.classList.toggle("on", x === b)); $("#pv").innerHTML = b.dataset.v === "pages" ? `<iframe title="Pages" src="${u}?preview=true"></iframe>` : text; });
      if ($("#sm")) $("#sm").onclick = e => busy(e.target, async () => { e.target.textContent = "Summarizing…"; try { await api(`/documents/${encodeURIComponent(id)}/summary`, { method: "POST" }); reload(); } finally { e.target.textContent = "Summarize"; } });
      if ($("#rm")) $("#rm").onclick = () => dialog("Remove from the Hub?", `<p class="full">The Hub forgets this document's details and search index. The file in Drive stays exactly as it is.</p>`, async () => { await api("/documents/" + encodeURIComponent(id), { method: "DELETE" }); location.hash = "#/documents"; }, "Remove from the Hub");
      if ($("#cl")) $("#cl").onclick = () => {
        const dl = dialog("Review details", `<div class="full row"><button type="button" class="btn s" id="sg">Suggest details</button><span class="sm mut" id="sgn">Suggestions are filled in below. Nothing is saved until you confirm.</span></div>` + F("Type", `<select name="doc_type">${opts(ME.all_doc_types, d.doc_type)}</select>`) + F("Company", `<select name="company_id">${coOpts(d.company_id, "None")}</select>`) + F("Topic", `<input name="topic" value="${esc(d.topic)}">`) + F("Date", `<input type="date" name="doc_date" value="${esc(d.doc_date)}">`) + F("Project", `<input name="project" value="${esc(d.project)}">`) + F("People, separated by commas", `<input name="people" value="${esc(d.people.join(", "))}">`) + F("Keywords, separated by commas", `<input name="keywords" value="${esc(d.keywords.join(", "))}">`, 1) + (ME.admin ? `<div class="full stack" style="gap:6px"><span class="sm mut">Limit to these roles (none ticked: follow the type)</span>${checks("rr", ME.roles.filter(r => r !== "Admin"), d.restricted_roles)}</div>` : ""),
          async f => { const b = Object.fromEntries(new FormData(f)); delete b.rr; for (const k of ["people", "keywords"]) b[k] = b[k].split(",").map(s => s.trim()).filter(Boolean); if (ME.admin) b.restricted_roles = checked(f, "rr"); await api("/documents/" + encodeURIComponent(id), { method: "PATCH", body: b }); reload(); }, "Confirm details");
        $("#sg", dl).onclick = e => busy(e.target, async () => { const s = await api(`/documents/${encodeURIComponent(id)}/classify`, { method: "POST" }), f = $("form", dl); for (const k of ["doc_type", "topic", "doc_date", "project"]) if (s[k]) f[k].value = s[k]; if (s.company_id) f.company_id.value = s.company_id; for (const k of ["people", "keywords"]) if (s[k].length) f[k].value = s[k].join(", "); $("#sgn", dl).textContent = s.source === "AI" ? "Suggested by AI. Check before confirming." : "Suggested from words in the title and text (no AI). Check before confirming."; });
      };
    } };
}

// ------------------------------------------------------------------ search
async function searchPage(_, qs) {
  const q = qs.get("q") || "", mode = qs.get("mode") || "hybrid", company = qs.get("company") || "", type = qs.get("type") || "";
  const r = await api("/search?" + new URLSearchParams({ q, mode, company, type })), go = p => location.hash = "#/search?" + new URLSearchParams({ q, mode, company, type, ...p });
  if ($("#gs")) $("#gs").q.value = q;
  const M = [["hybrid", "Smart", "Exact words and meaning together"], ["exact", "Exact words", "Every word must appear. Use quotes for a phrase, OR, or -word to leave out."], ["semantic", "Meaning", "Finds passages with a similar meaning, even in other words"]];
  return { html: `<div class="head"><h1>Results for “${esc(q)}”</h1></div><div class="row"><div class="seg">${M.map(m => `<button data-m="${m[0]}" class="${m[0] === mode ? "on" : ""}" aria-pressed="${m[0] === mode}">${m[1]}</button>`).join("")}</div><select id="c" aria-label="Company">${coOpts(company, "All companies")}</select><select id="ty" aria-label="Type">${opts(ME.doc_types, type, "All types")}</select>${can("assistant") ? `<a class="btn" href="#/assistant?${new URLSearchParams({ q, company })}">Ask the assistant</a>` : ""}</div>
    <p class="sm mut" style="margin:8px 0">${M.find(m => m[0] === mode)[2]}. ${r.results.length} document${r.results.length === 1 ? "" : "s"}. ${esc(r.note)}</p>
    ${r.companies.length || r.records.length ? `<section class="panel" style="max-width:860px;margin:12px 0"><h2 style="margin-bottom:6px">In company profiles</h2>${r.companies.map(c => `<div class="li"><div><a href="#/company/${esc(c.id)}">${esc(c.name)}</a></div><span class="sm mut">${esc(c.kind)}</span></div>`).join("")}${r.records.map(x => `<div class="li"><div><a href="#/company/${esc(x.company_id)}?tab=${{ agreement: "contracts", technical: "technical", note: "notes", project: "work" }[x.kind] || "overview"}">${esc(x.title)}</a></div><span class="sm mut nw">${esc(cname(x.company_id))} · ${esc(SECT[x.kind][1])}</span></div>`).join("")}</section>` : ""}
    ${r.results.map(d => `<article class="res"><h3>${clink(d.id, esc(d.name))}</h3><div class="sm mut">${[colink(d.company_id), classTag(d), fmt(d.doc_date || d.modified), ext(d.web_link, "Open in Drive")].filter(Boolean).join(" · ")}</div>${d.snippets.map(s => `<p class="snip">${mark(s.text, s.marks)}</p>`).join("")}<p class="why">Why it matched: ${esc(d.why.join(". "))}</p></article>`).join("") || `<p class="empty">No documents match. ${mode === "exact" ? "Try Smart or Meaning." : "Try other words."}</p>`}`,
    ready(m) { $$("[data-m]", m).forEach(b => b.onclick = () => { localStorage.mode = b.dataset.m; go({ mode: b.dataset.m }); }); $("#c").onchange = e => go({ company: e.target.value }); $("#ty").onchange = e => go({ type: e.target.value }); } };
}

// ------------------------------------------------------------------ assistant
// Small, strict formatting: paragraphs, "- " lists, **bold** and [n] source markers. No links or images from an answer are ever loaded.
function md(t, k) {
  const inl = s => esc(s).replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/\[(\d+)\]/g, (m, n) => k !== undefined ? `<a class="cite" href="#s${k}-${n}" data-s="s${k}-${n}">${n}</a>` : m);
  return t.split(/\n{2,}/).map(b => { const L = b.split("\n"); let o = "", ul = false; for (const l of L) { const li = /^\s*(?:[-*•]|\d+\.)\s+(.*)/.exec(l); if (li) { o += (ul ? "" : "<ul>") + `<li>${inl(li[1])}</li>`; ul = true; } else { if (ul) o += "</ul>"; ul = false; if (l.trim()) o += `<p>${inl(l.replace(/^#+\s*/, ""))}</p>`; } } return o + (ul ? "</ul>" : ""); }).join("");
}
function answerHtml(m, k) {
  const s = m.sources || [];
  return `<div class="a">${md(m.content, k)}${m.mode === "ai" && !m.cited ? `<p class="sm"><span class="tag warn">No source</span> This answer cites no document. Do not rely on it.</p>` : ""}${m.note ? `<p class="sm mut">${esc(m.note)}</p>` : ""}${s.length ? `<div class="sources"><b class="sm">${"Sources"}</b>${s.map(x => `<div id="s${k}-${x.n}"><span class="cite" style="margin:0 6px 0 0">${x.n}</span>${x.doc_id ? clink(x.doc_id, esc(x.name)) : x.company_id ? `<a href="#/company/${esc(x.company_id)}">${esc(x.name)}</a>` : esc(x.name)}${x.link ? ` <span class="sm">${ext(x.link, "Open in Drive")}</span>` : ""}${(m.mode === "local" ? [] : x.quotes).map(q => `<div class="quote">${esc(q)}</div>`).join("")}</div>`).join("")}</div>` : ""}</div>`;
}
async function assistant(_, qs) {
  const doc = qs.get("doc"), D = doc ? await api("/documents/" + encodeURIComponent(doc)) : null;
  if (qs.has("company")) CHATCO = qs.get("company");
  const key = doc || ""; if (assistant.key !== key) { CHAT = []; assistant.key = key; }
  const co = ME.companies.find(c => c.id === CHATCO), name = co?.name || "";
  const ex = D ? ["What are the key points?", "Which dates and deadlines does it mention?"] : name ? [`What is the current status with ${name}?`, `What is still open with ${name}?`, "What are the latest technical results?"] : ["Which agreements are not signed yet?", "What changed in the last meetings?"];
  return { html: `<div class="head"><div><h1>Assistant</h1><p class="mut" style="margin-top:4px">Answers come only from documents you can open, with their sources. ${ME.ai ? "" : "No AI key is set, so answers are sentences quoted from the documents."}</p></div>
    <div class="row">${D ? `<span class="tag acc">Only: ${esc(D.name)}</span><a href="#/assistant">Ask about everything</a>` : `<select id="c" aria-label="Company">${coOpts(CHATCO, "All companies")}</select>`}<button class="btn" id="new">New chat</button></div></div><div class="chat" id="chat" aria-live="polite"></div>
    <form class="ask" id="ask"><textarea name="q" rows="2" placeholder="Ask a question" aria-label="Question"></textarea><button class="btn p">Ask</button></form>`,
    ready() {
      const chat = $("#chat"), f = $("#ask");
      const draw = () => { chat.innerHTML = CHAT.map((m, k) => m.role === "user" ? `<div class="q pre">${esc(m.content)}</div>` : m.wait ? `<p class="mut">Reading the documents…</p>` : m.error ? `<p class="err">${esc(m.content)}</p>` : answerHtml(m, k)).join("") || `<div class="row">${ex.map(x => `<button class="btn" data-x="${esc(x)}">${esc(x)}</button>`).join("")}</div>`;
        $$("[data-x]", chat).forEach(b => b.onclick = () => send(b.dataset.x)); $$("[data-s]", chat).forEach(a => a.onclick = e => { e.preventDefault(); document.getElementById(a.dataset.s)?.scrollIntoView({ block: "center" }); }); };
      const send = async q => { q = q.trim(); if (!q || CHAT.at(-1)?.wait) return; f.q.value = ""; const mine = CHAT, hist = mine.filter(m => !m.error && m.mode !== "local" && m.mode !== "none").map(m => ({ role: m.role, content: m.content }));
        mine.push({ role: "user", content: q }, { role: "assistant", wait: true, content: "" }); draw(); chat.lastElementChild.scrollIntoView({ block: "center" });
        try { const r = await api("/ask", { body: { question: q, company_id: doc ? null : CHATCO || null, doc_id: doc, history: hist } }); mine[mine.length - 1] = { role: "assistant", content: r.answer, ...r }; } catch (e) { mine[mine.length - 1] = { role: "assistant", error: true, content: e.message }; }
        if (mine === CHAT && document.contains(chat)) { draw(); $$(".q", chat).at(-1)?.scrollIntoView({ block: "start" }); scrollBy(0, -80); } };
      f.onsubmit = e => { e.preventDefault(); send(f.q.value); }; f.q.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(f.q.value); } };
      $("#new").onclick = () => { CHAT = []; draw(); }; if ($("#c")) $("#c").onchange = e => { CHATCO = e.target.value; CHAT = []; history.replaceState(null, "", "#/assistant"); reload(); };
      draw(); if (qs.get("q") && !CHAT.length) { history.replaceState(null, "", "#/assistant"); send(qs.get("q")); }
    } };
}

// ------------------------------------------------------------------ tasks
async function tasks() {
  const D = await api("/tasks"); let f = { c: "", a: "", s: "open" };
  const people = [...new Set(D.tasks.map(t => t.assignee).filter(Boolean))].sort();
  const t = table([{ t: "Task", v: t => t.title, h: t => ext(t.url, esc(t.title)) }, { t: "Company", v: t => cname(t.company_id), h: t => colink(t.company_id) }, { t: "Assignee", v: t => t.assignee, h: t => esc(t.assignee) }, { t: "Status", v: t => t.status, h: t => t.link_only ? `<span class="tag">Link only</span>` : status(t.status) }, { t: "Due", v: t => t.due, h: t => fmt(t.due) + (t.due && !t.completed && t.due < localToday() ? ` <span class="tag bad">Overdue</span>` : ""), nw: 1 }, { t: "Asana project", v: t => t.project, h: t => esc(t.project) }, { t: "", h: t => t.link_id && ME.edit ? `<button class="lnk" data-ul="${t.link_id}">Unlink</button>` : "" }], D.tasks, [4, 1], "No tasks to show.");
  return { html: `<div class="head"><div><h1>Tasks</h1><p class="mut" style="margin-top:4px">${CFG.demo ? "Sample tasks. In live mode this page shows tasks from Asana." : "Tasks live in Asana. Click one to open it there."}</p></div>${ME.edit ? `<div class="row"><button class="btn" id="ln">Link a task</button><button class="btn" id="sg">Suggest tasks</button><button class="btn p" id="nw">Draft a task</button></div>` : ""}</div>
    ${D.drafts.length ? `<section class="panel" style="margin-bottom:16px"><div class="ph"><h2>Drafts waiting for approval</h2><span class="sm mut">Nothing is created in Asana until you approve it.</span></div>${D.drafts.map(d => `<div class="li"><div style="flex:1"><b style="font-weight:600">${esc(d.title)}</b> ${d.origin === "AI" ? `<span class="tag acc">Suggested by AI</span>` : d.origin === "notes" ? `<span class="tag">From action items</span>` : ""}${d.notes ? `<div class="pre">${esc(d.notes)}</div>` : ""}<div class="sm mut">${[colink(d.company_id), d.due ? "Due " + fmt(d.due) : "", d.source_doc ? "From " + clink(d.source_doc, "source document") : ""].filter(Boolean).join(" · ")}</div></div>${ME.edit ? `<div class="row" style="flex:none"><button class="btn s p" data-ap="${d.id}">Review and create</button><button class="btn s" data-rj="${d.id}">Discard</button></div>` : ""}</div>`).join("")}</section>` : ""}
    <div class="row" style="margin-bottom:12px"><select data-f="c" aria-label="Company">${coOpts("", "All companies")}</select><select data-f="a" aria-label="Assignee">${opts(people, "", "Anyone")}</select><select data-f="s" aria-label="Status">${opts([["open", "Not done"], ["done", "Done"]], "open", "All")}</select></div>${D.note ? `<p class="sm mut" style="margin-bottom:8px">${esc(D.note)}</p>` : ""}${t.html}`,
    ready(m) {
      const re = t.ready(null, () => D.tasks.filter(t => (!f.c || t.company_id === f.c) && (!f.a || t.assignee === f.a) && (!f.s || t.completed === (f.s === "done")))); re();
      $$("[data-f]", m).forEach(e => e.onchange = () => { f[e.dataset.f] = e.value; re(); });
      m.addEventListener("click", e => { const b = e.target.closest("[data-ul]"); if (b) busy(b, async () => { await api("/tasks/link/" + b.dataset.ul, { method: "DELETE" }); reload(); }); });
      const form = d => F("Title", `<input name="title" required value="${esc(d?.title)}">`, 1) + F("Notes", `<textarea name="notes" rows="4">${esc(d?.notes)}</textarea>`, 1) + F("Due", `<input type="date" name="due" value="${esc(d?.due)}">`);
      $$("[data-ap]", m).forEach(b => b.onclick = () => { const d = D.drafts.find(x => x.id == b.dataset.ap); dialog(CFG.demo ? "Create this sample task?" : "Create this task in Asana?", (CFG.demo ? `<p class="full">Nothing is sent to the real Asana.</p>` : "") + form(d), async f => { await api(`/tasks/drafts/${d.id}/approve`, { body: Object.fromEntries(new FormData(f)) }); toast(CFG.demo ? "Sample task created. Nothing was sent to Asana." : "Task created in Asana."); reload(); }, CFG.demo ? "Create sample task" : "Create in Asana"); });
      $$("[data-rj]", m).forEach(b => b.onclick = () => busy(b, async () => { await api(`/tasks/drafts/${b.dataset.rj}/reject`, { method: "POST" }); reload(); }));
      if (!ME.edit) return;
      $("#ln").onclick = () => linkTask(); $("#nw").onclick = () => dialog("Draft a task", form() + F("Company", `<select name="company_id">${coOpts("")}</select>`), async f => { await api("/tasks/drafts", { body: Object.fromEntries(new FormData(f)) }); reload(); }, "Save draft");
      $("#sg").onclick = () => dialog("Suggest tasks", `<p class="full">${ME.ai ? "The assistant reads the company's six most recent documents and drafts follow-ups." : "Without an AI key, drafts are taken from the action items listed in the company's six most recent documents."} You review each one before it is created.</p>` + F("Company", `<select name="company_id">${coOpts("")}</select>`, 1), async f => { const r = await api("/tasks/suggest", { body: { company_id: f.company_id.value } }); toast(r.added ? `${r.added} drafts added.` : "No open follow-ups found."); reload(); }, "Suggest tasks");
    } };
}

// ------------------------------------------------------------------ admin
async function admin() {
  const D = await api("/admin"), S = D.status;
  return { html: `<div class="head"><h1>People and roles</h1><button class="btn p" id="au">Add person</button></div>
    <section class="panel" style="margin-bottom:16px"><h2 style="margin-bottom:6px">What is protected in this prototype</h2><ul style="margin:0;padding-left:20px;max-width:860px"><li><b>Enforced:</b> a person sees a document only if Google Drive lets their own account open it. This also applies to search and AI answers.</li><li><b>Enforced inside the Hub only:</b> role limits. They do not protect the index file on this computer, which holds the extracted text without encryption.</li><li><b>Simulated:</b> “Preview as role” uses your own Drive access, so another person may see less.</li><li><b>Shared:</b> Asana tasks are read with one account, so everyone with the Tasks section sees what that account sees.</li></ul></section>
    <div class="tw"><table><thead><tr><th>Person</th><th>Role</th><th>Last seen</th><th>State</th><th></th></tr></thead><tbody>${D.users.map(u => `<tr><td>${esc(u.name)}<div class="sm mut">${esc(u.email)}</div></td><td>${esc(u.role)}</td><td class="nw">${fmt(u.last_seen) || "Never"}</td><td>${u.active ? `<span class="tag ok">Active</span>` : `<span class="tag">Off</span>`}</td><td>${u.email === ME.email ? "" : `<button class="lnk" data-u="${esc(u.email)}">Edit</button>`}</td></tr>`).join("")}</tbody></table></div>
    <p class="sm mut" style="margin:8px 0 20px">${S.domains.length ? `Anyone at ${S.domains.map(esc).join(", ")} can sign in and starts as Research.` : "Only people listed here can sign in."}</p>
    <div class="head"><h2>Roles</h2><button class="btn" id="ar">Add role</button></div><div class="tw"><table><thead><tr><th>Role</th><th>Sections</th><th>Document types</th><th>Can edit</th><th></th></tr></thead><tbody>${D.roles.map(r => `<tr><td>${esc(r.name)}</td><td>${r.policy.sections.length === D.sections.length ? "All" : esc(r.policy.sections.join(", "))}</td><td>${r.policy.doc_types.length === D.doc_types.length ? "All" : esc(r.policy.doc_types.join(", "))}</td><td>${r.policy.edit ? "Yes" : "No"}</td><td>${r.name === "Admin" ? "" : `<button class="lnk" data-r="${esc(r.name)}">Edit</button>`}</td></tr>`).join("")}</tbody></table></div>
    <div class="g2" style="margin-top:20px"><section class="panel"><h2 style="margin-bottom:6px">Recent activity</h2>${D.audit.slice(0, 15).map(a => `<div class="li"><div>${esc(a.email)} ${esc(a.action)} <span class="mut">${esc(a.ref)}</span></div><span class="sm mut nw">${esc(new Date(a.at).toLocaleString())}</span></div>`).join("")}</section>
    <section class="panel"><h2 style="margin-bottom:6px">Connections</h2><dl><dt>Data</dt><dd>${S.demo ? "Sample mode. To connect Google Drive, set HUB_MODE=live in hub/.env and restart. Sample data is kept apart and never mixes with live data." : "Live: Google Drive"}</dd><dt>AI</dt><dd>${S.ai ? "Connected, " + esc(S.ai_model) : "Not connected. Set ANTHROPIC_API_KEY in hub/.env."}</dd><dt>Asana</dt><dd>${S.demo ? "Sample tasks" : S.asana ? "Connected" : "Not connected. Set ASANA_TOKEN in hub/.env."}</dd><dt>Meaning search</dt><dd>${S.model_error ? esc(S.model_error) : "Runs on this computer"}</dd></dl></section></div>`,
    ready(m) {
      const user = u => dialog(u ? "Edit person" : "Add person", F("Email of their Google account", `<input type="email" name="email" required value="${esc(u?.email)}" ${u ? "readonly" : ""}>`, 1) + F("Role", `<select name="role">${opts(ME.roles, u?.role || "Research")}</select>`) + (u ? `<label class="row full"><input type="checkbox" name="active" ${u.active ? "checked" : ""}> Can sign in</label>` : ""), async f => { await api("/admin/users", { method: "PUT", body: { email: f.email.value, role: f.role.value, active: u ? f.active.checked : true } }); reload(); });
      const role = r => dialog(r ? "Edit role" : "Add role", F("Name", `<input name="name" required value="${esc(r?.name)}" ${r ? "readonly" : ""}>`, 1) + `<div class="full stack" style="gap:6px"><b>Sections</b>${checks("sections", D.sections, r?.policy.sections || ["dashboard"])}</div><div class="full stack" style="gap:6px"><b>Document types</b>${checks("doc_types", D.doc_types, r?.policy.doc_types || [])}</div><label class="row full"><input type="checkbox" name="edit" ${r?.policy.edit ? "checked" : ""}> Can add and edit</label>`, async f => { await api("/admin/roles", { method: "PUT", body: { name: f.name.value, sections: checked(f, "sections"), doc_types: checked(f, "doc_types"), edit: f.edit.checked } }); ME = await api("/me"); reload(); });
      $("#au").onclick = () => user(); $("#ar").onclick = () => role(); $$("[data-u]", m).forEach(b => b.onclick = () => user(D.users.find(u => u.email === b.dataset.u))); $$("[data-r]", m).forEach(b => b.onclick = () => role(D.roles.find(r => r.name === b.dataset.r)));
    } };
}
start().catch(e => { $("#app").innerHTML = `<div class="login"><h1>Intelligence Hub</h1><p class="err">${esc(e.message)}</p></div>`; });
