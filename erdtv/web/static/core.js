/* ERD TV playout – közös állapot és segédek.
 *
 * Minden adat a szerver API-jából jön (/api/...). A fájlok sorrendje az index.html-ben:
 * core, library, selection, ruler, calendar, zoom, status (közös globális névtér).  */
"use strict";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const COUNTDOWN_DEFAULT = 300;          // visszaszámláló alap hossza (mp), mint schedule.py
const COUNTDOWN_AUTOFILL_MAX = 30 * 60; // ha ennél kisebb a rés a következő műsorig, pont kitölti
const SLOT_PX = 22;                     // egy naptársor magassága (style.css: .fc-timegrid-slot)
const TINY_PX = 22;                     // ennél alacsonyabb blokk már vékony vonal → olvasható címkével látszik
const BUNDLE_PX = 8;                    // az ennél is alacsonyabb, egymást követő elemek „N rövid elem” csomaggá vonódnak
// Nagyítási fokozatok az idő tengelyén: sor hossza, feliratok sűrűsége, illesztési lépés
const ZOOM_LEVELS = [
  { slot: "00:30:00", label: "01:00", snap: "00:05:00", sec: 1800 },
  { slot: "00:15:00", label: "01:00", snap: "00:01:00", sec: 900,  name: "óra" },
  { slot: "00:05:00", label: "00:30", snap: "00:00:30", sec: 300,  name: "negyedóra" },
  { slot: "00:02:00", label: "00:10", snap: "00:00:10", sec: 120,  name: "5 perc" },
  { slot: "00:01:00", label: "00:05", snap: "00:00:05", sec: 60,   name: "perc" },
  { slot: "00:00:30", label: "00:02", snap: "00:00:01", sec: 30,   name: "fél perc" },
];
let zoom = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, +(localStorage.getItem("erdtv-zoom") ?? 1)));
const pxPerSec = () => SLOT_PX / ZOOM_LEVELS[zoom].sec;

let videos = [], categories = [], schedule = [];
let hiddenCats = new Set();             // a bal oldali listában elrejtett kategóriák
let rev = null, calendar;
let plannedUntil = null;               // a vonalzó helye (Date); null vagy múlt → alapból mostantól 24 óra
let mode = "on_air";                    // a lejátszó üzemmódja (az állapotlekérésből)
let showLog = false;                    // false: terv (szerkeszthető) · true: adásnapló (mi ment ténylegesen)

// ------------------------------------------------------------------ segédek
async function api(method, url, body) {
  const r = await fetch(url, {
    method,
    cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const msg = typeof data.error === "string" ? data.error : Array.isArray(data.detail) ? "Hibás adat" : `Hiba (${r.status})`;
    throw new Error(msg);
  }
  return data;
}

function toast(msg, ok = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = ok ? "ok" : "";
  t.style.display = "block";
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.style.display = "none"), 3500);
}

function fmtDur(sec) {
  sec = Math.round(sec);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}
const hhmm = (d) => d.toLocaleTimeString("hu-HU", { hour: "2-digit", minute: "2-digit" });
const hhmmss = (d) => d.toLocaleTimeString("hu-HU", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString("hu-HU", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–");
const itemStart = (i) => new Date(i.start_at);
const itemEnd = (i) => new Date(new Date(i.start_at).getTime() + i.duration_sec * 1000);
const floorSec = (d) => new Date(Math.floor(d.getTime() / 1000) * 1000);
const historyStart = (h) => new Date(h.started_at);
const historyEnd = (h) => (h.ended_at ? new Date(h.ended_at) : new Date());   // a futó sor a „most”-ig
const rangeQuery = (start, end) => `start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`;
const deleteItems = (source, ids) => api("POST", `/api/${source}/delete`, { ids });   // source: "schedule" | "history"
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

// ------------------------------------------------------------------ naptár-geometria (a „most” vonalhoz és a vonalzóhoz)
const dayFrame = (d) => calendar.el.querySelector(`.fc-timegrid-col[data-date="${dayKey(d)}"] .fc-timegrid-col-frame`);
const rowHeight = () => calendar.el.querySelector(".fc-timegrid-slot-lane").getBoundingClientRect().height;
/** Vízszintes vonal a d időpont magasságába. */
function placeAtTime(line, d) {
  const sec = d.getHours() * 3600 + d.getMinutes() * 60 + d.getSeconds() + d.getMilliseconds() / 1000;
  line.style.top = `${(sec / ZOOM_LEVELS[zoom].sec) * rowHeight()}px`;
}
