"use strict";
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};
function icon(type) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#" + type);
  svg.append(use);
  return svg;
}
let docs = [], active, pageNum, timer, refreshID = 0, searchID = 0, viewID = 0;
let queryTimer, messageTimer, hits = [], busy = false;

async function api(path, options) {
  const res = await fetch("/api/" + path, options);
  const data = await res.json();
  if (!res.ok) throw Error(typeof data.detail === "string" ? data.detail : "Request failed.");
  return data;
}
function notice(text, error = false) {
  clearTimeout(messageTimer);
  $("notice").hidden = !text;
  $("notice").textContent = text;
  $("notice").className = error ? "error" : "";
  if (text && !error) messageTimer = setTimeout(() => $("notice").hidden = true, 5000);
}
function fail(err) {
  notice(err instanceof TypeError ? "Cannot reach the local app. Check the terminal and reload." : err.message, true);
}
const count = (n, label) => n + " " + label + (n === 1 ? "" : "s");
const ready = () => docs.filter(doc => doc.state === "ready");

async function refresh() {
  const id = ++refreshID;
  clearTimeout(timer);
  try {
    const data = await api("documents");
    if (id !== refreshID) return;
    docs = data;
    $("empty").hidden = docs.length !== 0;
    $("catalog").hidden = $("import").hidden = !docs.length;
    $("stats").textContent = docs.length ?
      count(docs.length, "document") + " · " + count(ready().reduce((sum, d) => sum + d.total, 0), "indexed page") :
      "English and Nepali scans, searchable on this device.";
    $("progress").replaceChildren();
    for (const doc of docs.filter(d => d.state !== "ready")) {
      const job = el("div", "job " + doc.state);
      const state = doc.state === "queued" ? "Queued" : doc.state === "failed" ?
        doc.error + " Import the same file to retry." :
        doc.done === doc.total ? "Building searchable PDF…" : "Reading pages · " + doc.done + " of " + doc.total;
      job.append(el("strong", "", doc.name), el("small", "", state));
      if (doc.state === "running") {
        const bar = el("progress");
        bar.max = doc.total;
        bar.value = doc.done;
        bar.setAttribute("aria-label", doc.name);
        job.append(bar);
      }
      $("progress").append(job);
    }
    if (docs.some(d => d.state === "queued" || d.state === "running")) timer = setTimeout(refresh, 1200);
    if (docs.length) list();
  } catch (err) { fail(err); }
}

function row(doc, hit) {
  const button = el("button", "row");
  const tile = el("span", "tile");
  tile.append(icon("file"));
  const info = el("span");
  info.append(el("strong", "", doc.name));
  if (hit) {
    const snippet = el("span", "excerpt");
    snippet.append(hit.before, el("mark", "", hit.match), hit.after);
    info.append(snippet);
  } else {
    const date = new Date(doc.created).toLocaleDateString(undefined, {day:"numeric", month:"short", year:"numeric"});
    info.append(el("small", "", count(doc.total, "page") + " · " + (doc.size / 1048576).toFixed(2)
      + " MiB · " + date + (doc.blank ? " · " + doc.blank + " without text" : "")));
  }
  const end = el("span", "end", hit ? "Page " + hit.page : "Open");
  end.append(icon("chev"));
  button.append(tile, info, end);
  button.onclick = () => {
    active = doc;
    $("library").hidden = true;
    $("reader").hidden = false;
    $("docName").textContent = doc.name;
    $("download").href = "/api/documents/" + doc.id + "/pdf";
    showPage(hit ? hit.page : 1);
    window.scrollTo(0, 0);
  };
  return button;
}
async function list(append = false) {
  const id = ++searchID;
  const term = $("query").value.trim();
  $("clear").hidden = !term;
  $("more").hidden = true;
  if (!term) {
    $("listTitle").textContent = "All documents";
    $("rows").replaceChildren(...ready().map(doc => row(doc)));
    if (!ready().length) $("rows").append(el("div", "message", "Completed documents will appear here."));
    return;
  }
  try {
    const data = await api("search?q=" + encodeURIComponent(term) + "&offset=" + (append ? hits.length : 0));
    if (id !== searchID) return;
    hits = append ? hits.concat(data.hits) : data.hits;
    $("listTitle").textContent = data.more ? hits.length + "+ matching pages" : count(hits.length, "matching page");
    const byID = new Map(docs.map(d => [d.id, d]));
    $("rows").replaceChildren(...hits.filter(h => byID.has(h.id)).map(h => row(byID.get(h.id), h)));
    if (!hits.length) $("rows").append(el("div", "message", "No pages found. Try a shorter word or check the spelling."));
    $("more").hidden = !data.more;
  } catch (err) { if (id === searchID) fail(err); }
}

async function upload(file) {
  if (busy) return;
  if (file && (!/\.pdf$/i.test(file.name) || file.size > 512 * 1048576)) {
    notice("Select a PDF of up to 512 MiB.", true);
    return;
  }
  busy = true;
  for (const id of ["import", "choose", "sample"]) $(id).disabled = true;
  const options = {method: "POST", headers: {"X-Local-OCR": "1"}};
  if (file) {
    options.body = new FormData();
    options.body.append("file", file);
  }
  notice("Checking PDF locally…");
  try {
    const data = await api(file ? "documents" : "sample", options);
    notice(data.duplicate ? "This PDF is already in your library." : "");
    $("query").value = "";
    await refresh();
  } catch (err) { fail(err); }
  finally {
    busy = false;
    for (const id of ["import", "choose", "sample"]) $(id).disabled = false;
  }
}

async function showPage(n) {
  const id = ++viewID;
  pageNum = Number.isInteger(n) && n >= 1 && n <= active.total ? n : pageNum;
  $("number").value = pageNum;
  $("total").textContent = $("number").max = active.total;
  $("prev").disabled = pageNum <= 1;
  $("next").disabled = pageNum >= active.total;
  const path = "documents/" + active.id + "/pages/" + pageNum;
  $("scan").alt = "Original scan, page " + pageNum;
  $("scan").src = "/api/" + path + "/image";
  $("copy").disabled = true;
  $("transcript").textContent = "Loading…";
  try {
    const data = await api(path);
    if (id !== viewID) return;
    $("transcript").textContent = data.text || "No text recognized on this page.";
    $("transcript").scrollTop = 0;
    $("copy").disabled = !data.text;
  } catch (err) {
    if (id === viewID) { $("transcript").textContent = "Cannot read page."; fail(err); }
  }
}
$("query").oninput = () => {
  ++searchID;
  clearTimeout(queryTimer);
  queryTimer = setTimeout(list, 180);
};
$("clear").onclick = () => { $("query").value = ""; list(); $("query").focus(); };
$("more").onclick = () => list(true);
$("choose").onclick = $("import").onclick = () => $("picker").click();
$("picker").onchange = () => {
  const file = $("picker").files[0];
  if (file) upload(file);
  $("picker").value = "";
};
$("sample").onclick = () => upload();
$("back").onclick = () => {
  ++viewID;
  $("reader").hidden = true;
  $("library").hidden = false;
  $("query").focus();
};
$("next").onclick = () => showPage(pageNum + 1);
$("prev").onclick = () => showPage(pageNum - 1);
$("number").onchange = () => showPage(Number($("number").value));
$("number").onkeydown = e => { if (e.key === "Enter") $("number").blur(); };
$("copy").onclick = async () => {
  try { await navigator.clipboard.writeText($("transcript").textContent); notice("Page text copied."); }
  catch { notice("Select the text and press Ctrl+C to copy.", true); }
};
$("helpBtn").onclick = () => $("helpDialog").showModal();
document.addEventListener("keydown", e => {
  if (!$("catalog").hidden && !$("library").hidden && !$("helpDialog").open &&
      e.key === "/" && e.target.tagName !== "INPUT") { e.preventDefault(); $("query").focus(); }
});
document.addEventListener("dragover", e => {
  e.preventDefault();
  if (!$("library").hidden) document.body.classList.add("drag");
});
document.addEventListener("dragleave", e => { if (!e.relatedTarget) document.body.classList.remove("drag"); });
document.addEventListener("drop", e => {
  e.preventDefault();
  document.body.classList.remove("drag");
  if ($("library").hidden) return;
  if (e.dataTransfer.files.length === 1) upload(e.dataTransfer.files[0]);
  else notice("Drop one PDF at a time.", true);
});
refresh();
