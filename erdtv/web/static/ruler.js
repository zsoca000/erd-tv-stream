/* ERD TV playout – vonalzó és Fill.  */
"use strict";

// ------------------------------------------------------------------ vonalzó („tervezett eddig”) és Fill
function rulerTime() {
  if (plannedUntil && plannedUntil > new Date()) return plannedUntil;
  const d = new Date(Date.now() + 24 * 3600e3);
  d.setMinutes(0, 0, 0);
  return d;
}

function drawRuler() {
  const t = rulerTime();
  const frame = dayFrame(t);
  let line = drawRuler.el;
  if (!frame || showLog) { if (!drawRuler.dragging) line?.remove(); return; }
  if (!line) {
    line = drawRuler.el = document.createElement("div");
    line.className = "ruler";
    line.innerHTML = `<span class="ruler-tag" title="Húzd oda, ameddig a Fill töltsön (a naptár szélén tartva lapoz)"></span>`;
    line.firstChild.addEventListener("pointerdown", dragRuler);
  }
  if (line.parentElement !== frame) frame.appendChild(line);
  placeAtTime(line, t);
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
    const top = col.querySelector(".fc-timegrid-col-frame").getBoundingClientRect().top;
    const sec = Math.min(86400 - step, Math.max(0,
      Math.round(((e.clientY - top) / rowHeight()) * ZOOM_LEVELS[zoom].sec / step) * step));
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
