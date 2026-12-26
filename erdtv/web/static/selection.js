/* ERD TV playout – kijelölés és csoportos törlés.  */
"use strict";

// ------------------------------------------------------------------ kijelölés és csoportos törlés
// Egyszerre egy nézet elemei lehetnek kijelölve (terv VAGY adásnapló); nézetváltáskor ürül.
const selected = new Map();             // id → {start, end} (ms)
let anchor = null;                      // Shift + kattintás innen jelöl

const rangeOf = (x) => showLog
  ? { start: historyStart(x).getTime(), end: historyEnd(x).getTime() }
  : { start: itemStart(x).getTime(), end: itemEnd(x).getTime() };

async function select(p, range) {
  let items = p.type === "bundle" ? p.items : [p.item];
  if (showLog) items = items.filter((x) => x.ended_at);   // a most futó naplósor nem törölhető
  if (!items.length) return;
  if (range && anchor !== null) {
    const times = [anchor, ...items.map((x) => rangeOf(x).start)];
    const lo = Math.min(...times), hi = Math.max(...times);
    try {
      const all = await api("GET", `/api/${showLog ? "history" : "schedule"}?${rangeQuery(new Date(lo), new Date(hi + 1000))}`);
      for (const x of all) {
        const r = rangeOf(x);
        if (r.start >= lo && r.start <= hi && (!showLog || x.ended_at)) selected.set(x.id, r);
      }
    } catch (e) { return toast(e.message); }
  } else {
    const off = items.every((x) => selected.has(x.id));
    for (const x of items) off ? selected.delete(x.id) : selected.set(x.id, rangeOf(x));
    anchor = rangeOf(items[0]).start;
  }
  showSelection();
}

function markSelected(el) {
  el.classList.toggle("ev-selected", el.dataset.ids.split(",").some((id) => selected.has(+id)));
}

function showSelection() {
  calendar.el.querySelectorAll("[data-ids]").forEach(markSelected);
  $("#sel-count").textContent = `${selected.size} elem kijelölve`;
  $("#selbar").style.display = selected.size ? "flex" : "none";
}

function clearSelection() {
  selected.clear();
  anchor = null;
  showSelection();
}

async function deleteSelected() {
  if (!selected.size) return;
  if (!confirm(`Törlöd a kijelölt ${selected.size} elemet ${showLog ? "az adásnaplóból" : "a tervből"}?`)) return;
  if (!showLog && !confirmLive(...[...selected.values()].map((r) => [r.start, r.end]))) return;
  try {
    const r = await deleteItems(showLog ? "history" : "schedule", [...selected.keys()]);
    clearSelection();
    calendar.refetchEvents();
    toast(`${r.deleted} elem törölve`, true);
  } catch (e) { toast(e.message); }
}

$("#sel-delete").addEventListener("click", deleteSelected);
$("#sel-clear").addEventListener("click", clearSelection);
document.addEventListener("keydown", (e) => {
  if (!selected.size || document.querySelector("dialog[open]") || e.target.closest("input, select")) return;
  if (e.key === "Escape") clearSelection();
  if (e.key === "Delete") deleteSelected();
});
