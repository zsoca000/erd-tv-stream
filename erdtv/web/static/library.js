/* ERD TV playout – videótár: oldalsáv és Videótár fül.  */
"use strict";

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
    if (v.missing) return false;   // archivált / eltűnt fájl nem tervezhető (a Videótár fülön látszik)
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

// ------------------------------------------------------------------ videótár fül
function categoryOptions(selected) {
  return `<option value="">— besorolatlan —</option>` +
    categories.map((c) => `<option value="${c.id}" ${c.id === selected ? "selected" : ""}>${esc(c.name)}</option>`).join("");
}

function filteredVideos() {
  const cat = $("#lib-cat").value, q = $("#lib-search").value.trim().toLowerCase();
  return videos.filter((v) => {
    if (cat === "none" ? v.category_id !== null : cat && String(v.category_id) !== cat) return false;
    return !q || `${v.title} ${v.path} ${v.episode ?? ""}`.toLowerCase().includes(q);
  });
}

// fejléc-pipák: be, ha minden látható sor be van pipálva; félig, ha csak egy részük
function syncHeaderChecks() {
  const list = filteredVideos();
  document.querySelectorAll("#lib-table th input[data-all]").forEach((box) => {
    const on = list.filter((v) => v[box.dataset.all]).length;
    box.checked = list.length > 0 && on === list.length;
    box.indeterminate = on > 0 && on < list.length;
    box.disabled = list.length === 0;
  });
}

function renderLibrary() {
  const sel = $("#lib-cat"), cur = sel.value;
  sel.innerHTML = `<option value="">Minden kategória</option><option value="none">Besorolatlan</option>` +
    categories.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  sel.value = cur;
  const list = filteredVideos();
  $("#lib-count").textContent = `${list.length} / ${videos.length} videó`;
  $("#lib-table tbody").innerHTML = list
    .map((v) => `
      <tr data-id="${v.id}" class="${v.missing ? "missing" : ""}">
        <td><input type="text" data-f="title" value="${esc(v.title)}"></td>
        <td><span class="cat-dot" style="background:${esc(v.color || "#607d8b")}"></span><select data-f="category_id">${categoryOptions(v.category_id)}</select></td>
        <td><input type="number" data-f="episode" min="0" value="${v.episode ?? ""}"></td>
        <td>${fmtDur(v.duration_sec)}</td>
        <td><input type="checkbox" data-f="fill_allowed" ${v.fill_allowed ? "checked" : ""}></td>
        <td><input type="checkbox" data-f="burned_in" ${v.burned_in ? "checked" : ""}></td>
        <td class="muted">${fmtDate(v.last_aired)}</td>
        <td class="path" title="${esc(v.path)}">${v.missing ? "⚠ HIÁNYZIK · " : ""}${esc(v.path)}</td>
      </tr>`)
    .join("");
  syncHeaderChecks();
}
$("#lib-search").addEventListener("input", renderLibrary);
$("#lib-cat").addEventListener("change", renderLibrary);

$("#lib-table").addEventListener("change", async (e) => {
  const el = e.target, f = el.dataset.f;
  if (el.dataset.all) return setAllVisible(el.dataset.all, el.checked);
  if (!f) return;
  const tr = el.closest("tr"), id = +tr.dataset.id;
  let value;
  if (f === "fill_allowed" || f === "burned_in") value = el.checked;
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
    syncHeaderChecks();
    tr.classList.remove("saved"); void tr.offsetWidth; tr.classList.add("saved");
    renderSidebar();
    calendar.refetchEvents();
  } catch (err) { toast(err.message); }
});

async function setAllVisible(flag, value) {
  const list = filteredVideos().filter((v) => !!v[flag] !== value);
  const name = flag === "fill_allowed" ? "Fill" : "Logo (ráégetve)";
  if (list.length && confirm(`${name}: ${value ? "bepipálod" : "kiveszed a pipát"} a szűrt lista ${list.length} videóján?`)) {
    try {
      await api("POST", "/api/videos/flags", { ids: list.map((v) => v.id), [flag]: value });
      list.forEach((v) => (v[flag] = value));
    } catch (err) { toast(err.message); }
  }
  renderLibrary();   // mégse / hiba esetén a fejléc-pipa is visszaáll
}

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
