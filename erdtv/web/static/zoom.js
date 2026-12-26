/* ERD TV playout – nagyítás az idő tengelyén.  */
"use strict";

// ------------------------------------------------------------------ nagyítás az idő tengelyén
const timeScroller = () => calendar.el.querySelector(".fc-timegrid-body")?.closest(".fc-scroller");

/** Nagyítás úgy, hogy az egér (vagy a nézet közepe) alatti időpont a helyén maradjon. */
function setZoom(level, anchorY) {
  level = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, level));
  if (level === zoom) return;
  const sc = timeScroller(), r = sc.getBoundingClientRect();
  const y = (anchorY ?? r.top + r.height / 2) - r.top;
  const bodyTop = () => calendar.el.querySelector(".fc-timegrid-body").getBoundingClientRect().top;
  // az egér alatti időpont (mp a nap elejétől), a valódi, mért sormagasság alapján
  const t = ((r.top + y - bodyTop()) / rowHeight()) * ZOOM_LEVELS[zoom].sec;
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
    const want = (t / ZOOM_LEVELS[zoom].sec) * rowHeight();          // az időpont helye az új nagyításon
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
