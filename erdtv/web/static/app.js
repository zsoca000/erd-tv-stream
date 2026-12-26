/* ERD TV playout – a weboldal logikája.
 *
 * Minden adat a szerver API-jából jön (/api/...), ami a központi adatbázist olvassa/írja.
 * A böngésző 2 másodpercenként lekéri az állapotot (/api/state); ha a menetrend „verziója”
 * (schedule_rev) változott – pl. egy másik böngészőből szerkesztettek –, újratölti a naptárat.
 */
"use strict";

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const COUNTDOWN_DEFAULT = 300;          // visszaszámláló alap hossza (mp)
const COUNTDOWN_AUTOFILL_MAX = 30 * 60; // ha ennél kisebb a rés a következő műsorig, pont kitölti
const SLOT_PX = 22;                     // egy naptársor magassága (style.css: .fc-timegrid-slot)
const TINY_PX = 22;                     // ennél alacsonyabb blokk már vékony vonal → olvasható címkével látszik
const BUNDLE_PX = 8;                    // az ennél is alacsonyabb, egymást követő elemek „N rövid elem” csomaggá vonódnak
// Nagyítási fokozatok az idő tengelyén: sor hossza, feliratok sűrűsége, illesztési lépés
const ZOOM_LEVELS = [
  { slot: "00:30:00", label: "01:00", snap: "00:05:00", sec: 1800, name: "nap" },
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


// ------------------------------------------------------------------ fülek
document.querySelectorAll(".tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".tab-page").forEach((p) => p.classList.toggle("active", p.id === "tab-" + btn.dataset.tab));
    if (btn.dataset.tab === "schedule") calendar.updateSize();
  })
);

// ------------------------------------------------------------------ adatok betöltése
async function loadLibrary() {
  [videos, categories] = await Promise.all([api("GET", "/api/videos"), api("GET", "/api/categories")]);
  renderSidebar();
  renderLibrary();
  renderCategories();
}

// ------------------------------------------------------------------ bal oldali lista (behúzható videók)
function renderSidebar() {
  const chips = $("#side-cats");
  const cats = [...categories, { id: "none", name: "Besorolatlan", color: "#607d8b" }];
  chips.innerHTML = cats
    .map((c) => `<span class="chip ${hiddenCats.has(String(c.id)) ? "" : "on"}" data-id="${c.id}"><span class="dot" style="background:${esc(c.color)}"></span>${esc(c.name)}</span>`)
    .join("");
  chips.querySelectorAll(".chip").forEach((ch) =>
    ch.addEventListener("click", () => {
      const id = ch.dataset.id;
      hiddenCats.has(id) ? hiddenCats.delete(id) : hiddenCats.add(id);
      renderSidebar();
    })
  );
  const q = $("#side-search").value.trim().toLowerCase();
  const list = videos.filter((v) => {
    if (hiddenCats.has(String(v.category_id ?? "none"))) return false;
    return !q || `${v.title} ${v.path} ${v.episode ?? ""}`.toLowerCase().includes(q);
  });
  $("#side-list").innerHTML = list
    .map((v) => `
      <div class="vid ${v.missing ? "missing" : ""}" style="--c:${esc(v.color || "#607d8b")}"
           data-id="${v.id}" data-dur="${v.duration_sec}" data-title="${esc(v.title)}"
           title="${esc(v.path)}${v.last_aired ? "\nUtoljára adva: " + fmtDate(v.last_aired) : ""}${v.missing ? "\nA FÁJL HIÁNYZIK" : ""}">
        <span class="t">${v.episode ? `<span class="muted">${v.episode} · </span>` : ""}${esc(v.title)}</span>
        <span class="d">${fmtDur(v.duration_sec)}</span>
      </div>`)
    .join("");
}
$("#side-search").addEventListener("input", renderSidebar);

new FullCalendar.Draggable($("#side-list"), {
  itemSelector: ".vid:not(.missing)",
  eventData: (el) => ({
    title: el.dataset.title,
    duration: { seconds: Math.max(1, Math.floor(+el.dataset.dur)) },
    create: true,
    extendedProps: { video_id: +el.dataset.id, duration: +el.dataset.dur },
  }),
});
new FullCalendar.Draggable($("#countdown-src"), {
  eventData: { title: "⏱ Visszaszámláló", duration: { seconds: COUNTDOWN_DEFAULT }, create: true, classNames: ["ev-countdown"], extendedProps: { countdown: true } },
});

// ------------------------------------------------------------------ illesztés (snap)
/** Ha az ejtés helye egy műsorra vagy közvetlenül utána (5 percen belül) esik, az illető végére igazít. */
/** Hová kerüljön a letett elem? Oda, ahová ejtetted – kivéve, ha így átfedne valamivel:
 *  - ha egy elemre ejtetted (a kezdete benne van), annak a végére illeszkedik;
 *  - ha a vége lógna bele a következőbe, úgy tolódik, hogy pont annak az elejéig tartson.
 *  durSec nélkül (visszaszámláló, ami magától a résbe igazodik) csak az első szabály él. */
function snapStart(start, ignoreIds = new Set(), durSec = null) {
  const items = schedule.filter((i) => !ignoreIds.has(i.id));
  const on = items.find((i) => itemStart(i) <= start && start < itemEnd(i));
  if (on) return itemEnd(on);
  if (durSec) {
    const end = start.getTime() + durSec * 1000;
    const next = items.filter((i) => itemStart(i) > start && itemStart(i).getTime() < end)
                      .sort((x, y) => itemStart(x) - itemStart(y))[0];
    if (next) return new Date(itemStart(next).getTime() - durSec * 1000);
  }
  return floorSec(start);
}

function nextItemAfter(t) {
  return schedule
    .filter((i) => itemStart(i) >= new Date(t.getTime() - 1000))
    .sort((a, b) => itemStart(a) - itemStart(b))[0];
}

/** Visszaszámláló felirata: a következő műsor alapján (Pertu / Brassai / Erdővidék TV). */
function countdownLabel(next) {
  const cat = next && next.kind !== "countdown" ? next.category : null;
  return "Következik: " + (cat === "Pertu" || cat === "Brassai" ? cat : "Erdővidék TV");
}

// ------------------------------------------------------------------ naptár
const isTiny = (startDate, endDate) => ((endDate - startDate) / 1000) * pxPerSec() < TINY_PX;

/** Egymás után (legfeljebb 2 mp réssel) jövő, összevonható elemek csoportokba szedése. */
function groupRuns(list, startOf, endOf, canGroup) {
  const out = [];
  let run = [];
  const flush = () => { if (run.length) out.push(run); run = []; };
  for (const x of list) {
    if (!canGroup(x)) { flush(); out.push([x]); continue; }
    if (run.length && startOf(x) - endOf(run[run.length - 1]) > 2000) flush();
    run.push(x);
  }
  flush();
  return out;
}

function scheduleEvent(i) {
  const start = itemStart(i), end = itemEnd(i), now = new Date();
  const cd = i.kind === "countdown";
  const running = start <= now && now < end;
  const shownStart = start;
  return {
    id: "s" + i.id,
    title: cd ? i.label || "Visszaszámláló" : i.title || "(törölt videó)",
    start: shownStart, end,
    backgroundColor: cd ? undefined : i.color || "#607d8b",
    borderColor: cd ? undefined : "rgba(255,255,255,0.55)",
    classNames: [cd ? "ev-countdown" : "", i.missing ? "ev-missing" : "", running ? "ev-running" : "",
                 end <= now ? "ev-past" : "", isTiny(shownStart, end) ? "ev-tiny" : ""],
    startEditable: true,
    durationEditable: cd,
    extendedProps: { type: "schedule", item: i },
  };
}

function historyEvent(h) {
  const start = new Date(h.started_at), end = h.ended_at ? new Date(h.ended_at) : new Date();
  return {
    id: "h" + h.id,
    title: h.title,
    start, end, // a most futó sor a „most” vonalig
    backgroundColor: h.kind === "video" ? h.color || "#607d8b" : undefined,
    borderColor: "rgba(255,255,255,0.3)",
    classNames: ["ev-history", "ev-" + (h.kind || "gap"), h.kind === "countdown" ? "ev-countdown" : "",
                 isTiny(start, end) ? "ev-tiny" : ""],
    editable: false,
    extendedProps: { type: "history", item: h },
  };
}

/** Több egymást követő rövid elem (pl. reklámblokk) egyetlen naptárelemként. */
function bundleEvent(src, items, startOf, endOf) {
  const start = startOf(items[0]), end = endOf(items[items.length - 1]);
  const editable = src === "schedule";
  return {
    id: (src === "schedule" ? "bs" : "bh") + items[0].id,
    title: `${items.length} rövid elem`,
    start, end,
    backgroundColor: "#55606e",
    borderColor: "rgba(255,255,255,0.4)",
    classNames: ["ev-tiny", "ev-bundle", src === "history" ? "ev-history" : "", end <= new Date() ? "ev-past" : ""],
    startEditable: editable,
    durationEditable: false,
    extendedProps: { type: "bundle", src, items, startOf, endOf },
  };
}

function itemColor(x) {
  return x.kind === "countdown" ? "repeating-linear-gradient(135deg,#4a5869 0 4px,#3c4857 4px 8px)"
    : x.kind && x.kind !== "video" && x.kind !== "manual" && x.kind !== "fill" ? "#6b7480" : x.color || "#607d8b";
}

function eventContent(arg) {
  const p = arg.event.extendedProps;
  if (!p.type) return true; // háttér (fix sáv): alapértelmezett megjelenítés
  const tiny = arg.event.classNames.includes("ev-tiny");

  if (p.type === "bundle") {
    const total = (arg.event.end - arg.event.start) / 1000;
    const dots = p.items.map((x) => `<span class="tdot" style="background:${itemColor(x)}"></span>`).join("");
    return { html: `<div class="tiny-tag" title="Kattints a részletekért">${dots}<b>${p.items.length} rövid elem</b> · ${fmtDur(total)}</div>` };
  }

  const i = p.item;
  // a valódi időpontok (a futó elem blokkja a „most”-tól látszik, de a felirat a teljes időt mutatja)
  const s = p.type === "schedule" ? itemStart(i) : arg.event.start;
  const e = p.type === "schedule" ? itemEnd(i) : arg.event.end;
  const icon = i.kind === "countdown" ? "⏱ " : "";
  const warn = i.missing ? "⚠ " : "";
  if (tiny) {
    return { html: `<div class="tiny-tag" style="--c:${esc(itemColor(i))}" title="${hhmmss(s)}–${hhmmss(e)}">` +
                   `${warn}${icon}${esc(arg.event.title)} · ${fmtDur((e - s) / 1000)}</div>` };
  }
  const meta = [`${hhmm(s)}–${hhmm(e)}`];
  if (i.category) meta.push(esc(i.category));
  if (i.episode) meta.push("#" + i.episode);
  if (p.type === "history" && i.note) meta.push(esc(i.note));
  return { html: `<div class="ev-title">${warn}${icon}${esc(arg.event.title)}</div><div class="ev-meta">${meta.join(" · ")}</div>` };
}

async function fetchSchedule(info, ok, fail) {
  try {
    const q = `start=${encodeURIComponent(info.start.toISOString())}&end=${encodeURIComponent(info.end.toISOString())}`;
    schedule = await api("GET", "/api/schedule?" + q);
    if (showLog) return ok([]);
    const visible = [...schedule].sort((a, b) => itemStart(a) - itemStart(b));
    const canGroup = (i) => i.duration_sec * pxPerSec() < BUNDLE_PX;
    ok(groupRuns(visible, itemStart, itemEnd, canGroup).map((run) =>
      run.length > 1 ? bundleEvent("schedule", run, itemStart, itemEnd) : scheduleEvent(run[0])));
  } catch (e) { fail(e); }
}

async function fetchHistory(info, ok, fail) {
  try {
    const q = `start=${encodeURIComponent(info.start.toISOString())}&end=${encodeURIComponent(info.end.toISOString())}`;
    if (!showLog) return ok([]);
    const rows = await api("GET", "/api/history?" + q);
    const hs = (h) => new Date(h.started_at), he = (h) => (h.ended_at ? new Date(h.ended_at) : new Date());
    ok(groupRuns(rows, hs, he, (h) => ((he(h) - hs(h)) / 1000) * pxPerSec() < BUNDLE_PX).map((run) =>
      run.length > 1 ? bundleEvent("history", run, hs, he) : historyEvent(run[0])));
  } catch (e) { fail(e); }
}

async function fetchFixed(info, ok, fail) {
  try {
    const slots = await api("GET", "/api/fixed_slots");
    ok(slots.map((s) => {
      const [h, m] = s.start.split(":").map(Number);
      const endMin = h * 60 + m + s.duration_min;
      const end = `${String(Math.floor(endMin / 60) % 24).padStart(2, "0")}:${String(endMin % 60).padStart(2, "0")}`;
      return { title: s.label, daysOfWeek: [s.weekday % 7], startTime: s.start, endTime: endMin >= 1440 ? "24:00" : end,
               display: "background", color: "rgba(212, 167, 44, 0.22)", classNames: ["ev-fixed"] };
    }));
  } catch (e) { fail(e); }
}

/** Ütközne-e a [start, start+dur) sáv a terv valamelyik (nem kihagyott) elemével? */
function overlaps(start, durSec, ignoreIds = new Set()) {
  const s = start.getTime(), e = s + durSec * 1000;
  return schedule.some((i) => !ignoreIds.has(i.id) &&
    Math.min(e, itemEnd(i).getTime()) - Math.max(s, itemStart(i).getTime()) > 1);
}

/** Húzás közben: csak oda engedjük letenni, ahol az illesztett helyen nem ütközne semmivel. */
function allowDrop(info, ev) {
  if (showLog) return false;
  const p = ev ? ev.extendedProps : {};
  if (p.type === "bundle") {
    const ids = new Set(p.items.map((x) => x.id));
    const span = (itemEnd(p.items[p.items.length - 1]) - itemStart(p.items[0])) / 1000;
    const delta = snapStart(info.start, ids, span) - itemStart(p.items[0]);
    return !p.items.some((x) => overlaps(new Date(itemStart(x).getTime() + delta), x.duration_sec, ids)) && span > 0;
  }
  if (p.type === "schedule") {
    const ids = new Set([p.item.id]);
    const resized = p.item.kind === "countdown" && +info.start === +itemStart(p.item);
    const dur = resized ? (info.end - info.start) / 1000 : p.item.duration_sec;
    return !overlaps(resized ? info.start : snapStart(info.start, ids, dur), dur, ids);
  }
  if (p.countdown) return true;   // a visszaszámláló magától a szabad résbe igazodik
  if (p.video_id) {
    const dur = Math.max(1, Math.floor(p.duration));
    return !overlaps(snapStart(info.start, new Set(), dur), dur);
  }
  return true;
}

/** Ha a módosítás a „most” alatti elemet érinti és megy az adás, az azonnal látszik a képernyőn → kérdezzük meg. */
function confirmLive(...ranges) {
  if (mode !== "on_air") return true; // Stop / kikapcsolt adás alatt nyugodtan lehet
  const now = Date.now();
  const live = ranges.some(([s, e]) => s <= now && now < e);
  return !live || confirm("Ez a módosítás a most futó adást érinti: azonnal átvált. Folytatod?");
}

/** Új elem azonnali kirajzolása (a szerver válaszából), majd teljes frissítés a háttérben. */
function showNewItem(item) {
  schedule.push(item);
  calendar.addEvent(scheduleEvent(item), "sched");
  setTimeout(() => calendar.refetchEvents(), 0);
}

async function onReceive(info) {
  // külső (bal oldali listából) behúzott elem → mentés a szerverre
  const ev = info.event, p = ev.extendedProps;
  const start = snapStart(ev.start, new Set(), p.countdown ? null : Math.max(1, Math.floor(p.duration)));
  info.revert(); // az ideiglenes elemet a naptár eltávolítja; a végleges a szerver válaszából jön
  try {
    let item;
    if (p.countdown) {
      const next = nextItemAfter(start);
      let dur = COUNTDOWN_DEFAULT;
      if (next) {
        const gap = (itemStart(next) - start) / 1000;
        if (gap >= 10 && gap <= COUNTDOWN_AUTOFILL_MAX) dur = gap; // pont kitölti a rést a következő műsorig
      }
      if (!confirmLive([start, start.getTime() + dur * 1000])) return;
      item = await api("POST", "/api/schedule", { start_at: start.toISOString(), duration_sec: dur, label: countdownLabel(next) });
    } else {
      if (!confirmLive([start, start.getTime() + Math.floor(p.duration || 0) * 1000])) return;
      item = await api("POST", "/api/schedule", { start_at: start.toISOString(), video_id: p.video_id });
    }
    showNewItem(item);
  } catch (e) { toast(e.message); }
}

async function onMove(info) {
  const p = info.event.extendedProps;
  try {
    if (p.type === "bundle") {
      const ids = new Set(p.items.map((x) => x.id));
      const oldStart = itemStart(p.items[0]);
      const span = (itemEnd(p.items[p.items.length - 1]) - itemStart(p.items[0])) / 1000;
      const newStart = snapStart(info.event.start, ids, span);
      const delta = newStart - oldStart;
      const end0 = itemEnd(p.items[p.items.length - 1]).getTime();
      if (!confirmLive([oldStart.getTime(), end0], [oldStart.getTime() + delta, end0 + delta])) return info.revert();
      await api("POST", "/api/schedule/move", { ids: [...ids], delta_sec: (newStart - oldStart) / 1000 });
    } else {
      const start = snapStart(info.event.start, new Set([p.item.id]), p.item.duration_sec);
      const d = p.item.duration_sec * 1000;
      if (!confirmLive([itemStart(p.item).getTime(), itemEnd(p.item).getTime()], [start.getTime(), start.getTime() + d])) return info.revert();
      await api("PATCH", `/api/schedule/${p.item.id}`, { start_at: start.toISOString() });
    }
  } catch (e) { toast(e.message); info.revert(); }
  calendar.refetchEvents();
}

async function onResize(info) {
  const i = info.event.extendedProps.item;
  if (!confirmLive([itemStart(i).getTime(), Math.max(itemEnd(i).getTime(), info.event.end.getTime())])) return info.revert();
  try {
    await api("PATCH", `/api/schedule/${i.id}`, { duration_sec: (info.event.end - info.event.start) / 1000 });
  } catch (e) { toast(e.message); info.revert(); }
  calendar.refetchEvents();
}

function openBundle(p) {
  const dlg = $("#item-dialog");
  const s = p.startOf(p.items[0]), e = p.endOf(p.items[p.items.length - 1]);
  $("#dlg-title").textContent = `${p.items.length} rövid elem`;
  const now = new Date();
  const rows = p.items.map((x) => {
    const xs = p.startOf(x), xe = p.endOf(x);
    const title = x.kind === "countdown" ? "⏱ " + (x.label || x.title || "Visszaszámláló") : x.title || "(törölt videó)";
    const running = p.src === "history" && !x.ended_at;
    const del = running ? "" : `<button type="button" class="danger del-one" data-id="${x.id}">Törlés</button>`;
    return `<tr><td class="muted">${hhmmss(xs)}</td><td><span class="cat-dot" style="background:${itemColor(x)}"></span>${esc(title)}</td>` +
           `<td class="muted">${fmtDur((xe - xs) / 1000)}</td><td>${del}</td></tr>`;
  });
  $("#dlg-body").innerHTML =
    `<p><b>${s.toLocaleDateString("hu-HU")}</b> ${hhmmss(s)} – ${hhmmss(e)} (${fmtDur((e - s) / 1000)})</p>` +
    (p.src === "history" ? `<p class="muted">Adásnapló – ez ment ténylegesen adásba.</p>` : `<p class="muted">A csomag egyben húzható a naptárban.</p>`) +
    `<table class="bundle-list">${rows.join("")}</table>`;
  $("#dlg-delete").style.display = "none";
  $("#dlg-save").style.display = "none";
  $("#dlg-body").querySelectorAll(".del-one").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const x = p.items.find((y) => String(y.id) === btn.dataset.id);
      if (p.src === "schedule" && !confirmLive([p.startOf(x).getTime(), p.endOf(x).getTime()])) return;
      try {
        await api("DELETE", `/api/${p.src}/${btn.dataset.id}`);
        dlg.close();
        calendar.refetchEvents();
      } catch (err) { toast(err.message); }
    }));
  dlg.onclose = null;
  dlg.showModal();
}

function onClick(info) {
  const p = info.event.extendedProps;
  if (!p.type) return;
  const k = info.jsEvent;   // Ctrl / Shift, vagy már van kijelölés → kijelölünk, nem nyitunk ablakot
  if (k.ctrlKey || k.metaKey || k.shiftKey || selected.size) return select(p, k.shiftKey);
  if (p.type === "bundle") return openBundle(p);
  const i = p.item;
  const s = p.type === "schedule" ? itemStart(i) : info.event.start;
  const e = p.type === "schedule" ? itemEnd(i) : info.event.end;
  const dlg = $("#item-dialog");
  const cd = i.kind === "countdown";
  $("#dlg-title").textContent = (cd ? "⏱ " : "") + info.event.title;
  const rows = [`<p><b>${s.toLocaleDateString("hu-HU")}</b> ${hhmmss(s)} – ${hhmmss(e)} (${fmtDur((e - s) / 1000)})</p>`];
  if (i.category) rows.push(`<p>Kategória: ${esc(i.category)}${i.episode ? ` · adásszám: ${i.episode}` : ""}</p>`);
  if (p.type === "history") {
    rows.push(`<p class="muted">Adásnapló – ez ment ténylegesen adásba.</p>`);
    if (i.note) rows.push(`<p>Megjegyzés: ${esc(i.note)}</p>`);
  } else {
    if (i.missing) rows.push(`<p style="color:var(--red)">⚠ A videófájl hiányzik – a helyén várakozó kép menne.</p>`);
    if (cd) rows.push(`<label>Felirat<input id="dlg-label" value="${esc(i.label)}"></label>`);
    const nowD = new Date();
    if (s <= nowD && nowD < e) rows.push(`<p class="muted">Ez az elem most fut a terv szerint${mode === "on_air" ? " – a törlése azonnal az adásban is látszik" : ""}.</p>`);
    else if (e <= nowD) rows.push(`<p class="muted">Múltbeli tervelem – a módosítása az adást nem érinti (ami lement, az adásnaplóban marad).</p>`);
  }
  $("#dlg-body").innerHTML = rows.join("");
  $("#dlg-delete").style.display = p.type === "schedule" || i.ended_at ? "" : "none"; // a futó naplósor nem törölhető
  $("#dlg-save").style.display = p.type === "schedule" && cd ? "" : "none";
  dlg.onclose = async () => {
    try {
      if (dlg.returnValue === "delete" && p.type === "history") {
        await api("DELETE", `/api/history/${i.id}`);
      } else if (dlg.returnValue === "delete") {
        if (!confirmLive([s.getTime(), e.getTime()])) return;
        await api("DELETE", `/api/schedule/${i.id}`);
      } else if (dlg.returnValue === "save") {
        await api("PATCH", `/api/schedule/${i.id}`, { label: $("#dlg-label").value });
      } else return;
      calendar.refetchEvents();
    } catch (err) { toast(err.message); }
  };
  dlg.returnValue = "";
  dlg.showModal();
}

/** A saját fejlécgombok. A feliratot csak így szabad cserélni: a DOM átírása után a FullCalendar megduplázná. */
function toolbarButtons() {
  return {
    zoomOut: { text: "−", hint: "Kicsinyítés (Ctrl + görgő)", click: () => setZoom(zoom - 1) },
    zoomIn: { text: "+", hint: "Nagyítás – rövid elemekhez (Ctrl + görgő)", click: () => setZoom(zoom + 1) },
    fill: { text: "Fill", hint: "Az üres részek kitöltése mostantól a vonalzóig", click: openFill },
    logToggle: { text: showLog ? "← Vissza a tervhez" : "Adásnapló",
                 hint: "Váltás a terv és a ténylegesen leadott adás között", click: toggleLog },
  };
}

calendar = new FullCalendar.Calendar($("#calendar"), {
  locale: "hu",
  initialView: "timeGridWeek",
  firstDay: 1,
  height: "100%",
  allDaySlot: false,
  nowIndicator: false,    // saját, másodpercenként frissülő „most” vonal (lent); a beépített csak percenként lép
  eventMinHeight: 0,      // a rövid elemek pontos (vékony) helyen; olvasható címkéjük nem foglal helyet
  eventShortHeight: 28,
  slotDuration: ZOOM_LEVELS[zoom].slot,
  slotLabelInterval: ZOOM_LEVELS[zoom].label,
  snapDuration: ZOOM_LEVELS[zoom].snap,
  eventAllow: allowDrop,
  slotLabelFormat: { hour: "2-digit", minute: "2-digit", hour12: false },
  eventTimeFormat: { hour: "2-digit", minute: "2-digit", hour12: false },
  scrollTime: new Date(Date.now() - 3600e3).toTimeString().slice(0, 5) + ":00",
  headerToolbar: { left: "prev,next today zoomOut,zoomIn", center: "title", right: "fill logToggle timeGridWeek,timeGridDay" },
  customButtons: toolbarButtons(),
  editable: true,
  droppable: true,
  eventOverlap: true, // az átfedést a szerver ellenőrzi (az illesztés miatt kell ráejteni engedni)
  eventSources: [{ id: "fixed", events: fetchFixed }, { id: "hist", events: fetchHistory }, { id: "sched", events: fetchSchedule }],
  eventContent,
  eventReceive: onReceive,
  eventDrop: onMove,
  eventResize: onResize,
  eventClick: onClick,
  eventDidMount: (info) => {
    const p = info.event.extendedProps;
    if (!p.type) return;
    info.el.dataset.ids = (p.type === "bundle" ? p.items : [p.item]).map((x) => x.id).join(",");
    markSelected(info.el);
  },
});
calendar.render();

// ------------------------------------------------------------------ „most” vonal (másodpercenként)
function drawNowLine() {
  const now = new Date();
  const day = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const frame = calendar.el.querySelector(`.fc-timegrid-col[data-date="${day}"] .fc-timegrid-col-frame`);
  let line = drawNowLine.el;
  if (!frame) { line?.remove(); return; }            // a mai nap nincs a nézetben
  if (!line || line.parentElement !== frame) {        // a naptár újrarajzolásakor eltűnhet → újra betesszük
    line?.remove();
    line = drawNowLine.el = document.createElement("div");
    line.className = "now-line";
    frame.appendChild(line);
  }
  const lane = calendar.el.querySelector(".fc-timegrid-slot-lane");
  const sec = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds() + now.getMilliseconds() / 1000;
  line.style.top = `${(sec / ZOOM_LEVELS[zoom].sec) * lane.getBoundingClientRect().height}px`;
}
setInterval(drawNowLine, 1000);
calendar.on("datesSet", () => setTimeout(() => { drawNowLine(); drawRuler(); }, 0));
drawNowLine();

// ------------------------------------------------------------------ kijelölés és csoportos törlés
// Egyszerre egy nézet elemei lehetnek kijelölve (terv VAGY adásnapló); nézetváltáskor ürül.
const selected = new Map();             // id → {start, end} (ms)
let anchor = null;                      // Shift + kattintás innen jelöl

const rangeOf = (x) => showLog
  ? { start: Date.parse(x.started_at), end: x.ended_at ? Date.parse(x.ended_at) : Date.now() }
  : { start: itemStart(x).getTime(), end: itemEnd(x).getTime() };

async function select(p, range) {
  let items = p.type === "bundle" ? p.items : [p.item];
  if (showLog) items = items.filter((x) => x.ended_at);   // a most futó naplósor nem törölhető
  if (!items.length) return;
  if (range && anchor !== null) {
    const times = [anchor, ...items.map((x) => rangeOf(x).start)];
    const lo = Math.min(...times), hi = Math.max(...times);
    try {
      const all = await api("GET", `/api/${showLog ? "history" : "schedule"}?start=${encodeURIComponent(new Date(lo).toISOString())}` +
                                   `&end=${encodeURIComponent(new Date(hi + 1000).toISOString())}`);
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
  const src = showLog ? "history" : "schedule";
  if (!confirm(`Törlöd a kijelölt ${selected.size} elemet ${showLog ? "az adásnaplóból" : "a tervből"}?`)) return;
  if (!showLog && !confirmLive(...[...selected.values()].map((r) => [r.start, r.end]))) return;
  try {
    const r = await api("POST", `/api/${src}/delete`, { ids: [...selected.keys()] });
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

// ------------------------------------------------------------------ vonalzó („tervezett eddig”) és Fill
function rulerTime() {
  if (plannedUntil && plannedUntil > new Date()) return plannedUntil;
  const d = new Date(Date.now() + 24 * 3600e3);
  d.setMinutes(0, 0, 0);
  return d;
}

const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

function drawRuler() {
  const t = rulerTime();
  const frame = calendar.el.querySelector(`.fc-timegrid-col[data-date="${dayKey(t)}"] .fc-timegrid-col-frame`);
  let line = drawRuler.el;
  if (!frame || showLog) { if (!drawRuler.dragging) line?.remove(); return; }
  if (!line) {
    line = drawRuler.el = document.createElement("div");
    line.className = "ruler";
    line.innerHTML = `<span class="ruler-tag" title="Húzd oda, ameddig a Fill töltsön (a naptár szélén tartva lapoz)"></span>`;
    line.firstChild.addEventListener("pointerdown", dragRuler);
  }
  if (line.parentElement !== frame) frame.appendChild(line);
  const lane = calendar.el.querySelector(".fc-timegrid-slot-lane");
  const sec = t.getHours() * 3600 + t.getMinutes() * 60 + t.getSeconds();
  line.style.top = `${(sec / ZOOM_LEVELS[zoom].sec) * lane.getBoundingClientRect().height}px`;
  line.firstChild.textContent = `⇕ eddig ${hhmm(t)}`;
}

/** Húzás: az egér alatti nap és időpont lesz a vonalzó (a nézet szélén magától görget). */
function dragRuler(down) {
  down.preventDefault();
  drawRuler.dragging = true;
  const step = ZOOM_LEVELS[zoom].sec >= 900 ? 300 : 60;
  let last = null, edgeSince = 0;
  // A naptár szélén (bal: időoszlop, jobb: utolsó nap széle) tartva lapozunk: 0,7 mp-enként egy hét (nap nézetben egy nap).
  const pager = setInterval(() => {
    if (!last) return;
    const cols = [...calendar.el.querySelectorAll(".fc-timegrid-col[data-date]")];
    let dir = 0;
    if (last.clientX < cols[0].getBoundingClientRect().left) dir = -1;
    else if (last.clientX > cols.at(-1).getBoundingClientRect().right - 12) dir = 1;
    const view = calendar.view;       // a múltba és a Fill 14 napos határán túlra nem lapozunk
    if ((dir < 0 && view.activeStart <= new Date()) || (dir > 0 && view.activeEnd > new Date(Date.now() + 14 * 86400e3))) dir = 0;
    if (!dir) { edgeSince = 0; return; }
    edgeSince ||= performance.now();
    if (performance.now() - edgeSince < 700) return;
    edgeSince = 0;
    const scroll = timeScroller().scrollTop;
    dir > 0 ? calendar.next() : calendar.prev();
    setTimeout(() => { timeScroller().scrollTop = scroll; if (drawRuler.dragging) move(last); }, 0);
  }, 100);
  const move = (e) => {
    last = e;
    const sc = timeScroller().getBoundingClientRect();
    if (e.clientY > sc.bottom - 20) timeScroller().scrollTop += 15;
    if (e.clientY < sc.top + 20) timeScroller().scrollTop -= 15;
    const col = [...calendar.el.querySelectorAll(".fc-timegrid-col[data-date]")].find((c) => {
      const r = c.getBoundingClientRect();
      return r.left <= e.clientX && e.clientX < r.right;
    });
    if (!col) return;
    const rowPx = calendar.el.querySelector(".fc-timegrid-slot-lane").getBoundingClientRect().height;
    const top = col.querySelector(".fc-timegrid-col-frame").getBoundingClientRect().top;
    const sec = Math.min(86400 - step, Math.max(0,
      Math.round(((e.clientY - top) / rowPx) * ZOOM_LEVELS[zoom].sec / step) * step));
    const d = new Date(col.dataset.date + "T00:00:00");
    d.setSeconds(sec);
    plannedUntil = d > new Date() ? d : null;
    drawRuler();
  };
  const up = async () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    clearInterval(pager);
    try { await api("PUT", "/api/planned_until", { until: rulerTime().toISOString() }); } catch (e) { toast(e.message); }
    drawRuler.dragging = false;
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
}

function openFill() {
  if (showLog) return;
  const dlg = $("#fill-dialog"), input = $("#fill-until"), t = rulerTime();
  input.value = `${dayKey(t)}T${hhmm(t).padStart(5, "0")}`;
  dlg.onclose = async () => {
    if (dlg.returnValue !== "fill" || !input.value) return;
    try {
      const r = await api("POST", "/api/fill", { until: new Date(input.value).toISOString() });
      plannedUntil = new Date(input.value);
      calendar.refetchEvents();
      drawRuler();
      toast(`Fill: ${r.videos} videó, ${r.countdowns} visszaszámláló` +
            (r.repeats ? ` (ebből ${r.repeats} korai ismétlés)` : ""), true);
    } catch (e) { toast(e.message); }
  };
  dlg.returnValue = "";
  dlg.showModal();
}

// ------------------------------------------------------------------ nagyítás az idő tengelyén
const timeScroller = () => calendar.el.querySelector(".fc-timegrid-body")?.closest(".fc-scroller");

/** Nagyítás úgy, hogy az egér (vagy a nézet közepe) alatti időpont a helyén maradjon. */
function setZoom(level, anchorY) {
  level = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, level));
  if (level === zoom) return;
  const sc = timeScroller(), r = sc.getBoundingClientRect();
  const y = (anchorY ?? r.top + r.height / 2) - r.top;
  const rowPx = () => calendar.el.querySelector(".fc-timegrid-slot-lane").getBoundingClientRect().height;
  const bodyTop = () => calendar.el.querySelector(".fc-timegrid-body").getBoundingClientRect().top;
  // az egér alatti időpont (mp a nap elejétől), a valódi, mért sormagasság alapján
  const t = ((r.top + y - bodyTop()) / rowPx()) * ZOOM_LEVELS[zoom].sec;
  zoom = level;
  localStorage.setItem("erdtv-zoom", String(zoom));
  const z = ZOOM_LEVELS[zoom];
  calendar.batchRendering(() => {
    calendar.setOption("slotDuration", z.slot);
    calendar.setOption("slotLabelInterval", z.label);
    calendar.setOption("snapDuration", z.snap);
  });
  calendar.refetchEvents();               // a „rövid elem” határ a nagyítástól függ
  requestAnimationFrame(() => {
    const sc2 = timeScroller();
    const want = (t / ZOOM_LEVELS[zoom].sec) * rowPx();          // az időpont helye az új nagyításon
    sc2.scrollTop += (bodyTop() + want) - (r.top + y);           // odagörgetjük az egér alá
    drawNowLine();
    drawRuler();
  });
  updateZoomButtons();
}

function updateZoomButtons() {
  const out = calendar.el.querySelector(".fc-zoomOut-button"), inn = calendar.el.querySelector(".fc-zoomIn-button");
  if (out) out.disabled = zoom === 0;
  if (inn) inn.disabled = zoom === ZOOM_LEVELS.length - 1;
  if (inn) inn.title = `Nagyítás (most: 1 sor = ${ZOOM_LEVELS[zoom].sec >= 60 ? ZOOM_LEVELS[zoom].sec / 60 + " perc" : ZOOM_LEVELS[zoom].sec + " mp"}) – Ctrl + görgő`;
}
updateZoomButtons();

// Ctrl + görgő a naptár fölött: nagyítás az egér helyén; sima görgő: görgetés (alapból)
calendar.el.addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;
  e.preventDefault();                     // a böngésző saját oldalnagyítása helyett
  const now = performance.now();
  if (now - (setZoom.last || 0) < 180) return;   // érintőpadon sok apró esemény jön: egy lépés / 180 ms
  setZoom.last = now;
  setZoom(zoom + (e.deltaY < 0 ? 1 : -1), e.clientY);
}, { passive: false });

function toggleLog() {
  clearSelection();
  showLog = !showLog;
  calendar.setOption("editable", !showLog);
  calendar.setOption("droppable", !showLog);
  document.body.classList.toggle("log-view", showLog);
  calendar.setOption("customButtons", toolbarButtons());
  updateZoomButtons();
  drawRuler();
  calendar.refetchEvents();
}

// ------------------------------------------------------------------ állapotsáv + vezérlés
async function pollState() {
  try {
    const st = await api("GET", "/api/state");
    const badge = $("#mode-badge");
    const labels = { on_air: "● ADÁS", standby: "◐ VÁRAKOZÓ KÉP", off: "○ KIKAPCSOLVA" };
    mode = st.mode;
    if (!drawRuler.dragging) { plannedUntil = st.planned_until ? new Date(st.planned_until) : null; drawRuler(); }
    badge.className = "badge " + (st.engine_alive ? st.mode : "dead");
    badge.textContent = st.engine_alive ? labels[st.mode] : "⚠ A LEJÁTSZÓ NEM FUT";
    const np = st.now_playing || {};
    $("#now-title").textContent = np.title || "–";
    let sub = "";
    if (np.ends_at) sub = `még ${fmtDur(Math.max(0, (new Date(np.ends_at) - Date.now()) / 1000))}`;
    if (st.next) {
      const n = st.next;
      sub += `${sub ? " · " : ""}következik ${hhmm(itemStart(n))}: ${n.kind === "countdown" ? "⏱ " + (n.label || "visszaszámláló") : n.title}`;
    }
    $("#now-sub").textContent = sub || "nincs több betervezett műsor";
    $("#btn-stop").style.display = st.mode === "on_air" ? "" : "none";
    $("#btn-start").style.display = st.mode !== "on_air" ? "" : "none";
    $("#btn-off").style.display = st.mode !== "off" ? "" : "none";
    if (rev !== null && st.schedule_rev !== rev) {
      calendar.refetchEvents();
      // ha épp egy mezőben gépelsz a Videótárban, nem rajzoljuk újra alóla – a következő körben frissül
      const typing = document.activeElement?.closest?.("#lib-table, #cat-table");
      if (typing) return;
      loadLibrary();
    }
    rev = st.schedule_rev;
  } catch (e) {
    $("#mode-badge").className = "badge dead";
    $("#mode-badge").textContent = "⚠ A SZERVER NEM ÉRHETŐ EL";
  }
}

async function setMode(mode, question) {
  if (question && !confirm(question)) return;
  try {
    await api("POST", "/api/mode", { mode });
    pollState();
  } catch (e) { toast(e.message); }
}
$("#btn-stop").addEventListener("click", () => setMode("standby", "Stop: a műsor helyett a várakozó kép megy adásba (a jel nem szakad meg). Mehet?"));
$("#btn-start").addEventListener("click", () => setMode("on_air"));
$("#btn-off").addEventListener("click", () => setMode("off", "Biztosan KIKAPCSOLOD az adást? A DIGI felé teljesen megszűnik a jel."));

setInterval(pollState, 2000);
setInterval(() => calendar.refetchEvents(), 60000); // a lement műsorok átkerülnek az adásnaplóba

// ------------------------------------------------------------------ videótár fül
function categoryOptions(selected) {
  return `<option value="">— besorolatlan —</option>` +
    categories.map((c) => `<option value="${c.id}" ${c.id === selected ? "selected" : ""}>${esc(c.name)}</option>`).join("");
}

function renderLibrary() {
  const sel = $("#lib-cat"), cur = sel.value;
  sel.innerHTML = `<option value="">Minden kategória</option><option value="none">Besorolatlan</option>` +
    categories.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  sel.value = cur;
  const q = $("#lib-search").value.trim().toLowerCase();
  const list = videos.filter((v) => {
    if (sel.value === "none" ? v.category_id !== null : sel.value && String(v.category_id) !== sel.value) return false;
    return !q || `${v.title} ${v.path} ${v.episode ?? ""}`.toLowerCase().includes(q);
  });
  $("#lib-count").textContent = `${list.length} / ${videos.length} videó`;
  $("#lib-table tbody").innerHTML = list
    .map((v) => `
      <tr data-id="${v.id}" class="${v.missing ? "missing" : ""}">
        <td><input type="text" data-f="title" value="${esc(v.title)}"></td>
        <td><span class="cat-dot" style="background:${esc(v.color || "#607d8b")}"></span><select data-f="category_id">${categoryOptions(v.category_id)}</select></td>
        <td><input type="number" data-f="episode" min="0" value="${v.episode ?? ""}"></td>
        <td>${fmtDur(v.duration_sec)}</td>
        <td><input type="checkbox" data-f="fill_allowed" ${v.fill_allowed ? "checked" : ""}></td>
        <td class="muted">${fmtDate(v.last_aired)}</td>
        <td class="path" title="${esc(v.path)}">${v.missing ? "⚠ HIÁNYZIK · " : ""}${esc(v.path)}</td>
      </tr>`)
    .join("");
}
$("#lib-search").addEventListener("input", renderLibrary);
$("#lib-cat").addEventListener("change", renderLibrary);

$("#lib-table").addEventListener("change", async (e) => {
  const el = e.target, f = el.dataset.f;
  if (!f) return;
  const tr = el.closest("tr"), id = +tr.dataset.id;
  let value;
  if (f === "fill_allowed") value = el.checked;
  else if (f === "category_id") value = el.value ? +el.value : null;
  else if (f === "episode") value = el.value === "" ? null : +el.value;
  else value = el.value;
  try {
    await api("PATCH", `/api/videos/${id}`, { [f]: value });
    const v = videos.find((x) => x.id === id);
    v[f] = value;
    if (f === "category_id") {
      const c = categories.find((x) => x.id === value);
      v.color = c ? c.color : null;
      v.category = c ? c.name : null;
      tr.querySelector(".cat-dot").style.background = v.color || "#607d8b";
    }
    tr.classList.remove("saved"); void tr.offsetWidth; tr.classList.add("saved");
    renderSidebar();
    calendar.refetchEvents();
  } catch (err) { toast(err.message); }
});

function renderCategories() {
  $("#cat-table tbody").innerHTML = categories
    .map((c) => `
      <tr data-id="${c.id}">
        <td><input type="color" data-f="color" value="${esc(c.color)}"></td>
        <td><input type="text" data-f="name" value="${esc(c.name)}"></td>
        <td><input type="text" data-f="folder" value="${esc(c.folder)}" placeholder="—"></td>
        <td class="muted">${c.videos}</td>
        <td><button class="danger" data-del="1" title="Törlés (a videói besorolatlanok lesznek)">✕</button></td>
      </tr>`)
    .join("");
}

$("#cat-table").addEventListener("change", async (e) => {
  const f = e.target.dataset.f;
  if (!f) return;
  const id = +e.target.closest("tr").dataset.id;
  try {
    await api("PATCH", `/api/categories/${id}`, { [f]: e.target.value });
    await loadLibrary();
    calendar.refetchEvents();
  } catch (err) { toast(err.message); loadLibrary(); }
});
$("#cat-table").addEventListener("click", async (e) => {
  if (!e.target.dataset.del) return;
  const id = +e.target.closest("tr").dataset.id;
  const c = categories.find((x) => x.id === id);
  if (!confirm(`Törlöd a(z) „${c.name}” kategóriát? A ${c.videos} videója besorolatlan lesz.`)) return;
  try {
    await api("DELETE", `/api/categories/${id}`);
    await loadLibrary();
    calendar.refetchEvents();
  } catch (err) { toast(err.message); }
});
$("#cat-add").addEventListener("click", async () => {
  const hue = Math.floor(Math.random() * 360);
  const color = `#${[0, 8, 4].map((n) => { const k = (n + hue / 30) % 12; const v = 0.45 - 0.35 * Math.max(-1, Math.min(k - 3, 9 - k, 1)); return Math.round(v * 255).toString(16).padStart(2, "0"); }).join("")}`;
  let name = "Új kategória", n = 1;
  while (categories.some((c) => c.name === name)) name = `Új kategória ${++n}`;
  try {
    await api("POST", "/api/categories", { name, color });
    await loadLibrary();
  } catch (err) { toast(err.message); }
});

// ------------------------------------------------------------------ indulás
loadLibrary().catch((e) => toast(e.message));
pollState();
