// LANShare — app.js
// Drives the operator console: file browser, upload/download, live WS log stream, stats.

const state = {
  path: "",
  meta: null,
};

const $ = (sel) => document.querySelector(sel);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const k of kids) n.append(k instanceof Node ? k : document.createTextNode(k));
  return n;
};

function fmtBytes(n) {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${units[i]}`;
}

function fmtTime(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString([], { hour12: false });
}

function fmtDate(ts) {
  const d = new Date(ts * 1000);
  return d.toLocaleDateString() + " " + d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit' });
}

function toast(msg, isErr = false) {
  const t = el("div", { class: `toast${isErr ? " err" : ""}` }, msg);
  $("#toastStack").appendChild(t);
  setTimeout(() => t.remove(), 4000);
}

// ---------------------------------------------------------------------------
// Meta / stats
// ---------------------------------------------------------------------------
async function loadMeta() {
  const r = await fetch("/api/meta");
  const m = await r.json();
  state.meta = m;
  $("#metaHost").textContent = m.hostname;
  $("#metaIp").textContent = m.ip;
  $("#metaOs").textContent = m.os;
  $("#shareRoot").textContent = m.root;
  const url = `http://${m.ip}:${location.port}/`;
  $("#qrUrl").textContent = url;
  $("#qrImg").src = `https://api.qrserver.com/v1/create-qr-code/?size=160x160&data=${encodeURIComponent(url)}`;
}

let uptimeStart = Date.now();
async function loadStats() {
  const r = await fetch("/api/stats");
  const s = await r.json();
  $("#statReq").textContent = s.requests;
  $("#statUp").textContent = s.uploads;
  $("#statDown").textContent = s.downloads;
  $("#statBytesUp").textContent = fmtBytes(s.bytes_up);
  $("#statBytesDown").textContent = fmtBytes(s.bytes_down);
  $("#statAuthFail").textContent = s.auth_fail;
  uptimeStart = s.started_at * 1000;
}

function tickUptime() {
  const diff = Math.floor((Date.now() - uptimeStart) / 1000);
  const h = String(Math.floor(diff / 3600)).padStart(2, "0");
  const m = String(Math.floor((diff % 3600) / 60)).padStart(2, "0");
  const s = String(diff % 60).padStart(2, "0");
  $("#statUptime").textContent = `${h}:${m}:${s}`;
}
setInterval(tickUptime, 1000);

// ---------------------------------------------------------------------------
// File browser
// ---------------------------------------------------------------------------
function renderCrumbs() {
  const wrap = $("#crumbs");
  wrap.innerHTML = "";
  wrap.appendChild(el("button", { onclick: () => navigate("") }, "~/root"));
  if (!state.path) return;
  const parts = state.path.split("/").filter(Boolean);
  let acc = "";
  for (const p of parts) {
    acc = acc ? `${acc}/${p}` : p;
    wrap.appendChild(el("span", { class: "sep" }, "/"));
    const target = acc;
    wrap.appendChild(el("button", { onclick: () => navigate(target) }, p));
  }
}

async function navigate(path) {
  state.path = path;
  await loadFiles();
}

async function loadFiles() {
  const r = await fetch(`/api/list?path=${encodeURIComponent(state.path)}`);
  if (!r.ok) { toast("Failed to load directory", true); return; }
  const data = await r.json();
  state.path = data.path;
  renderCrumbs();
  const tbody = $("#fileRows");
  tbody.innerHTML = "";
  $("#emptyState").style.display = data.entries.length ? "none" : "block";

  for (const e of data.entries) {
    const nameCell = el("td", { class: "name" });
    const icon = el("span", { class: "ic" }, e.is_dir ? "▸" : "▪");
    nameCell.appendChild(icon);
    if (e.is_dir) {
      nameCell.appendChild(el("button", { class: "open", onclick: () => navigate(e.rel_path) }, e.name));
    } else {
      nameCell.appendChild(el("span", {}, e.name));
    }

    const sizeCell = el("td", {}, e.is_dir ? "—" : fmtBytes(e.size));
    const modCell = el("td", {}, fmtDate(e.modified));

    const actions = el("td", { class: "actions" });
    if (!e.is_dir) {
      actions.appendChild(el("button", {
        onclick: () => window.location = `/api/download?path=${encodeURIComponent(e.rel_path)}`
      }, "⇩ get"));
    } else {
      actions.appendChild(el("button", {
        onclick: () => window.location = `/api/download-zip?path=${encodeURIComponent(e.rel_path)}`
      }, "⇩ zip"));
    }
    if (state.meta && state.meta.allow_delete && !state.meta.read_only) {
      actions.appendChild(el("button", {
        class: "del",
        onclick: () => deleteEntry(e.rel_path)
      }, "✕ del"));
    }

    const row = el("tr", { class: "row" }, nameCell, sizeCell, modCell, actions);
    tbody.appendChild(row);
  }
}

async function deleteEntry(relPath) {
  if (!confirm(`Delete "${relPath}"? This cannot be undone.`)) return;
  const r = await fetch(`/api/delete?path=${encodeURIComponent(relPath)}`, { method: "DELETE" });
  if (r.ok) { toast(`Deleted ${relPath}`); loadFiles(); }
  else toast("Delete failed", true);
}

// ---------------------------------------------------------------------------
// Upload
// ---------------------------------------------------------------------------
function uploadFile(file) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("path", state.path);

    const progressWrap = $("#uploadProgress");
    progressWrap.classList.add("active");
    $("#uploadName").textContent = file.name;

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        const pct = Math.round((e.loaded / e.total) * 100);
        $("#uploadBarFill").style.width = pct + "%";
        $("#uploadPct").textContent = pct + "%";
      }
    };
    xhr.onload = () => {
      progressWrap.classList.remove("active");
      $("#uploadBarFill").style.width = "0%";
      if (xhr.status >= 200 && xhr.status < 300) {
        toast(`Uploaded ${file.name}`);
        resolve();
      } else {
        toast(`Upload failed: ${file.name}`, true);
        reject();
      }
    };
    xhr.onerror = () => {
      progressWrap.classList.remove("active");
      toast(`Upload error: ${file.name}`, true);
      reject();
    };
    xhr.send(fd);
  });
}

async function handleFiles(fileList) {
  const files = Array.from(fileList);
  for (const f of files) {
    try { await uploadFile(f); } catch (e) { /* already toasted */ }
  }
  loadFiles();
}

const dropzone = $("#dropzone");
["dragenter", "dragover"].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add("drag"); })
);
["dragleave", "drop"].forEach(ev =>
  dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove("drag"); })
);
dropzone.addEventListener("drop", (e) => {
  if (e.dataTransfer.files.length) handleFiles(e.dataTransfer.files);
});
$("#fileInput").addEventListener("change", (e) => {
  if (e.target.files.length) handleFiles(e.target.files);
  e.target.value = "";
});

// ---------------------------------------------------------------------------
// Toolbar
// ---------------------------------------------------------------------------
$("#refreshBtn").addEventListener("click", loadFiles);
$("#zipBtn").addEventListener("click", () => {
  window.location = `/api/download-zip?path=${encodeURIComponent(state.path)}`;
});

$("#qrBtn").addEventListener("click", () => $("#qrPop").classList.toggle("show"));
document.addEventListener("click", (e) => {
  if (!e.target.closest("#qrBtn") && !e.target.closest("#qrPop")) $("#qrPop").classList.remove("show");
});

// mkdir modal
$("#mkdirBtn").addEventListener("click", () => $("#mkdirModal").classList.add("show"));
$("#mkdirCancel").addEventListener("click", () => $("#mkdirModal").classList.remove("show"));
$("#mkdirConfirm").addEventListener("click", async () => {
  const name = $("#mkdirName").value.trim();
  if (!name) return;
  const fd = new FormData();
  fd.append("path", state.path);
  fd.append("name", name);
  const r = await fetch("/api/mkdir", { method: "POST", body: fd });
  if (r.ok) { toast(`Created folder ${name}`); $("#mkdirModal").classList.remove("show"); $("#mkdirName").value = ""; loadFiles(); }
  else toast("Failed to create folder", true);
});

// ---------------------------------------------------------------------------
// Live log console (WebSocket)
// ---------------------------------------------------------------------------
function statusClass(status) {
  if (status >= 500) return "err";
  if (status >= 400) return "warn";
  return "ok";
}

function appendLog(ev) {
  const consoleEl = $("#console");
  const line = el("div", { class: "log-line" });
  line.appendChild(el("span", { class: "t" }, fmtTime(ev.ts)));
  line.appendChild(el("span", { class: `m ${ev.method}` }, ev.method || "—"));

  const pathCell = el("span", { class: "p" });
  if (ev.kind !== "http" && ev.kind !== "system") {
    pathCell.appendChild(el("span", { class: `tag ${ev.kind}` }, ev.kind));
  }
  pathCell.appendChild(document.createTextNode(`${ev.ip || ""} ${ev.detail || ev.path}`));
  line.appendChild(pathCell);

  line.appendChild(el("span", { class: `s ${statusClass(ev.status)}` }, String(ev.status || "—")));
  consoleEl.appendChild(line);

  // keep console capped
  while (consoleEl.children.length > 300) consoleEl.removeChild(consoleEl.firstChild);
  consoleEl.scrollTop = consoleEl.scrollHeight;
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/logs`);
  ws.onmessage = (msg) => {
    const ev = JSON.parse(msg.data);
    appendLog(ev);
    loadStats();
    // auto-refresh file list on upload/delete/mkdir affecting current dir
    if (["upload", "system"].includes(ev.kind)) loadFiles();
  };
  ws.onclose = () => setTimeout(connectWS, 2000);
  ws.onerror = () => ws.close();
}

// ---------------------------------------------------------------------------
// Init
// ---------------------------------------------------------------------------
(async function init() {
  await loadMeta();
  await loadStats();
  await loadFiles();
  connectWS();
  setInterval(loadStats, 5000);
})();
