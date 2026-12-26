/* ERD TV playout – fülek, állapotsáv, adásvezérlés, indulás.  */
"use strict";

// ------------------------------------------------------------------ fülek
document.querySelectorAll(".tab").forEach((btn) =>
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".tab-page").forEach((p) => p.classList.toggle("active", p.id === "tab-" + btn.dataset.tab));
    if (btn.dataset.tab === "schedule") calendar.updateSize();
  })
);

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

// ------------------------------------------------------------------ indulás
loadLibrary().catch((e) => toast(e.message));
pollState();
