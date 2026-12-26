/* ERD TV playout – a naptár: elemek, húzás, kattintás, „most” vonal, terv/napló váltás.  */
"use strict";

// ------------------------------------------------------------------ illesztés (snap)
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
  return {
    id: "s" + i.id,
    title: cd ? i.label || "Visszaszámláló" : i.title || "(törölt videó)",
    start, end,
    backgroundColor: cd ? undefined : i.color || "#607d8b",
    borderColor: cd ? undefined : "rgba(255,255,255,0.55)",
    classNames: [cd ? "ev-countdown" : "", i.missing ? "ev-missing" : "", running ? "ev-running" : "",
                 end <= now ? "ev-past" : "", isTiny(start, end) ? "ev-tiny" : ""],
    startEditable: true,
    durationEditable: cd,
    extendedProps: { type: "schedule", item: i },
  };
}

function historyEvent(h) {
  const start = historyStart(h), end = historyEnd(h);
  return {
    id: "h" + h.id,
    title: h.title,
    start, end,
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
    schedule = await api("GET", "/api/schedule?" + rangeQuery(info.start, info.end));
    if (showLog) return ok([]);
    const visible = [...schedule].sort((a, b) => itemStart(a) - itemStart(b));
    const canGroup = (i) => i.duration_sec * pxPerSec() < BUNDLE_PX;
    ok(groupRuns(visible, itemStart, itemEnd, canGroup).map((run) =>
      run.length > 1 ? bundleEvent("schedule", run, itemStart, itemEnd) : scheduleEvent(run[0])));
  } catch (e) { fail(e); }
}

async function fetchHistory(info, ok, fail) {
  try {
    if (!showLog) return ok([]);
    const rows = await api("GET", "/api/history?" + rangeQuery(info.start, info.end));
    const canGroup = (h) => ((historyEnd(h) - historyStart(h)) / 1000) * pxPerSec() < BUNDLE_PX;
    ok(groupRuns(rows, historyStart, historyEnd, canGroup).map((run) =>
      run.length > 1 ? bundleEvent("history", run, historyStart, historyEnd) : historyEvent(run[0])));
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
      item = await api("POST", "/api/schedule", { start_at: start.toISOString(), duration_sec: dur });   // a feliratot a szerver adja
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
        await deleteItems(p.src, [x.id]);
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
        await deleteItems("history", [i.id]);
      } else if (dlg.returnValue === "delete") {
        if (!confirmLive([s.getTime(), e.getTime()])) return;
        await deleteItems("schedule", [i.id]);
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
    fill: { text: "Fill", hint: "Az üres részek kitöltése mostantól a vonalzóig", click: () => openFill() },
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
  const now = new Date(), frame = dayFrame(now);
  let line = drawNowLine.el;
  if (!frame) { line?.remove(); return; }            // a mai nap nincs a nézetben
  if (!line || line.parentElement !== frame) {        // a naptár újrarajzolásakor eltűnhet → újra betesszük
    line?.remove();
    line = drawNowLine.el = document.createElement("div");
    line.className = "now-line";
    frame.appendChild(line);
  }
  placeAtTime(line, now);
}
setInterval(drawNowLine, 1000);
calendar.on("datesSet", () => setTimeout(() => { drawNowLine(); drawRuler(); }, 0));
drawNowLine();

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
