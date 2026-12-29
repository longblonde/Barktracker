"use strict";
// Clips: every recording in one list. A clip opens in place (spectrogram, player, who's barking,
// note) so you can work down the list without leaving it. ↑ and ↓ (or k and j) move between clips.

const TAGS = {
  unreviewed: [t("Unreviewed"), t("Nobody has checked this clip, and something about it is uncertain: a low bark score, a dog it couldn't name, or a shaky match.")],
  auto: [t("Auto"), t("Found and matched automatically with good confidence. Nobody has checked it.")],
  manual: [t("Manual"), t("You labelled the barks or reviewed this clip.")],
};
function tagBadge(tag, fp) {
  if (fp) return `<span class="mark mark-nb" title="${t("Marked “Not a bark”: left out of stats and reports")}">${t("Not a bark")}</span>`;
  if (!TAGS[tag]) return "";
  return `<span class="mark mark-${tag}" title="${TAGS[tag][1]}">${tag === "manual" ? "✓ " : ""}${TAGS[tag][0]}</span>`;
}
// The list starts with enough clips to fill a tall window and fetches more as you near the end.
// A filter change starts it over from the newest.
const CLIPS_FIRST = 50, CLIPS_MORE = 30;
let clipFeed = null;          // { qs, loaded, total, busy, done, gen } for the list on screen
let clipGen = 0;

// Undo and redo of labelling, for this browser session (newest step last). The server hands back what the
// labels looked like before each step; /api/labels/restore puts that back and returns what it replaced.
const LABEL_HISTORY = { undo: [], redo: [], busy: false };
const LABEL_HISTORY_MAX = 30;

function recordLabelStep(snap, epId, what) {
  if (!snap) return;
  LABEL_HISTORY.undo.push({ snap, ep: epId, what });
  if (LABEL_HISTORY.undo.length > LABEL_HISTORY_MAX) LABEL_HISTORY.undo.shift();
  LABEL_HISTORY.redo.length = 0;                        // a new step ends the redo line
  drawUndoButtons();
}

function drawUndoButtons() {
  for (const [id, dir, none, label] of [["undoBtn", "undo", t("Nothing to undo"), t("Undo: {what}")], ["redoBtn", "redo", t("Nothing to redo"), t("Redo: {what}")]]) {
    const b = document.getElementById(id), last = LABEL_HISTORY[dir][LABEL_HISTORY[dir].length - 1];
    if (!b) continue;
    b.disabled = !last;
    b.title = last ? label.replace("{what}", () => last.what) : none;
  }
}

async function stepLabels(dir) {
  const from = LABEL_HISTORY[dir], to = LABEL_HISTORY[dir === "undo" ? "redo" : "undo"], entry = from[from.length - 1];
  if (!entry) { toast(dir === "undo" ? t("Nothing to undo") : t("Nothing to redo")); return; }
  if (LABEL_HISTORY.busy) return;
  LABEL_HISTORY.busy = true;
  try {
    const res = await api("/api/labels/restore", { method: "POST", body: entry.snap });
    from.pop(); to.push({ snap: res.undo, ep: entry.ep, what: entry.what });
    toast(dir === "undo" ? t("Undone: {what}", { what: entry.what }) : t("Redone: {what}", { what: entry.what }));
    drawUndoButtons();
    route.arg = String(entry.ep); history.replaceState(null, "", `#/clips/${entry.ep}`);   // show the clip it changed
    await renderClips();
  } catch (e) { toast(e.message); }
  finally { LABEL_HISTORY.busy = false; }
}

function loadClipPrefs() {
  if (S.clipPrefsLoaded) return;
  S.clipPrefsLoaded = true;
  try { S.clipFilters.hideNb = localStorage.getItem("bt.hideNb") !== "0"; } catch (_) { S.clipFilters.hideNb = true; }
}

async function renderClips() {
  loadClipPrefs();
  await loadDogs();
  const f = S.clipFilters, openId = route.arg ? Number(route.arg) : null;
  const qs = new URLSearchParams({ include_fp: !f.hideNb });
  if (f.dog) qs.set("dog", f.dog);
  if (f.tag) qs.set("tag", f.tag);
  if (f.min) qs.set("min_duration", f.min);
  const gen = ++clipGen;
  const [r, nb] = await Promise.all([api(`/api/episodes?${qs}&limit=${CLIPS_FIRST}&offset=0`), api("/api/not-bark")]);
  if (route.name !== "clips" || gen !== clipGen) return;
  clipFeed = { qs: String(qs), loaded: r.items.length, total: r.total, busy: false, done: r.items.length >= r.total, gen };
  const items = r.items;
  try { localStorage.setItem("bt.clipsSeen", String(Date.now() / 1000)); } catch (_) { /* private mode */ }
  const opts = Object.values(S.dogs).map((d) => `<option value="${d.id}" ${f.dog == d.id ? "selected" : ""}>${esc(d.name)}</option>`).join("");
  view.innerHTML = `
    <section>
      <h1 style="margin-bottom:14px">${t("Clips")}</h1>
      <div class="filters">
        <label class="check"><input type="checkbox" id="fHideNb" ${f.hideNb ? "checked" : ""}> ${t("Hide clips that aren't barking")}${nb.episodes ? ` <span class="muted">(${nb.episodes})</span>` : ""}</label>
        <select id="fDog" aria-label="${t("Filter by dog")}"><option value="">${t("All dogs")}</option>${opts}<option value="u" ${f.dog === "u" ? "selected" : ""}>${t("Unidentified")}</option></select>
        <select id="fTag" aria-label="${t("Filter by review")}"><option value="">${t("Any status")}</option>
          ${Object.entries(TAGS).map(([k, [label]]) => `<option value="${k}" ${f.tag === k ? "selected" : ""}>${label}</option>`).join("")}
          ${f.hideNb ? "" : `<option value="nb" ${f.tag === "nb" ? "selected" : ""}>${t("Not a bark")}</option>`}</select>
        <label class="row" style="gap:6px">${t("At least")} <input type="number" id="fMin" min="0" step="5" value="${f.min || 0}" style="width:5em"> s</label>
        <span class="row" style="gap:6px"><button type="button" class="btn" id="undoBtn" disabled>↶ ${t("Undo")}</button><button type="button" class="btn" id="redoBtn" disabled>↷ ${t("Redo")}</button></span>
        <span class="muted small" style="margin-left:auto">${r.total === 1 ? t("1 clip") : t("{n} clips", { n: r.total })}</span>
      </div>
      ${!f.hideNb && nb.with_audio ? `<div class="notice nb small">${t("Clips marked “Not a bark” teach the Pi to ignore similar sounds")}${nb.filter_active ? ` (${t("it's doing so now")})` : ""}. ${t("Their audio isn't needed for that.")} <button class="btn" id="nbBulk">${t("Delete audio of all {n} ({mb} MB)", { n: nb.with_audio, mb: nb.audio_mb })}</button></div>` : ""}
      <div class="list cliplist" id="clipList">${items.length ? items.map(clipRow).join("") : `<div class="empty"><strong>${t("No clips match")}</strong>${r.total ? t("Try another filter.") : t("When the Pi hears barking it saves a clip here.")}</div>`}</div>
      <div class="pager" id="clipMore" aria-live="polite"></div>
      <p class="small muted">${t("Select a clip to open it here. While one is open, ↑ and ↓ move to the clip above or below.")}</p>
    </section>`;
  const reload = () => { f.offset = 0; location.hash = "#/clips"; renderClips(); };
  $("#undoBtn").onclick = () => stepLabels("undo");
  $("#redoBtn").onclick = () => stepLabels("redo");
  drawUndoButtons();
  $("#fHideNb").onchange = (e) => { f.hideNb = e.target.checked; if (f.hideNb && f.tag === "nb") f.tag = ""; try { localStorage.setItem("bt.hideNb", f.hideNb ? "1" : "0"); } catch (_) { /* */ } reload(); };
  $("#fDog").onchange = (e) => { f.dog = e.target.value; reload(); };
  $("#fTag").onchange = (e) => { f.tag = e.target.value; reload(); };
  $("#fMin").onchange = (e) => { f.min = Number(e.target.value) || 0; reload(); };
  drawClipMore();
  const more = $("#clipMore");
  if ("IntersectionObserver" in window) {        // fetch the next clips before the end comes into view
    const obs = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) loadMoreClips(); }, { rootMargin: "800px 0px" });
    obs.observe(more);
    LOOPS.add(() => obs.disconnect());
  }
  const bulk = $("#nbBulk");
  if (bulk) bulk.onclick = async () => {
    const res = await api("/api/not-bark/delete-audio", { method: "POST" });
    toast(res.deleted === 1 ? t("Deleted audio of 1 clip, freed {mb} MB", { mb: res.freed_mb }) : t("Deleted audio of {n} clips, freed {mb} MB", { n: res.deleted, mb: res.freed_mb })); renderClips();
  };
  const list = $("#clipList");
  list.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-play]")) return;
    const row = ev.target.closest(".ep[data-id]");
    if (!row || ev.target.closest(".clipdetail")) return;
    toggleClip(Number(row.dataset.id));
  });
  list.addEventListener("keydown", (ev) => {
    const row = ev.target.closest?.(".ep[data-id]");
    if (row && (ev.key === "Enter" || ev.key === " ") && ev.target === row) { ev.preventDefault(); toggleClip(Number(row.dataset.id)); }
  });
  document.onkeydown = (ev) => {
    if (route.name === "clips" && (ev.ctrlKey || ev.metaKey) && !ev.altKey && !ev.target.closest?.("input, textarea, select")) {
      const k = ev.key.toLowerCase();
      if (k === "z" && !ev.shiftKey) { ev.preventDefault(); stepLabels("undo"); return; }
      if ((k === "z" && ev.shiftKey) || k === "y") { ev.preventDefault(); stepLabels("redo"); return; }
    }
    if (route.name !== "clips" || ev.target.closest?.("input, textarea, select, audio") || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    const open = list.querySelector(".ep.open"); if (!open) return;
    const rows = [...list.querySelectorAll(".ep[data-id]")], i = rows.indexOf(open);
    const go = (j) => { if (rows[j]) { ev.preventDefault(); toggleClip(Number(rows[j].dataset.id), true); } };
    if ((ev.key === "ArrowDown" || ev.key === "j") && i === rows.length - 1 && clipFeed && !clipFeed.done) {
      ev.preventDefault();                       // at the last clip loaded: fetch more, then move on
      loadMoreClips().then(() => { const next = open.nextElementSibling?.nextElementSibling; if (next?.dataset?.id) toggleClip(Number(next.dataset.id), true); });
    } else if (ev.key === "ArrowDown" || ev.key === "j") go(i + 1);
    else if (ev.key === "ArrowUp" || ev.key === "k") go(i - 1);
    else if (ev.key === "Escape") { ev.preventDefault(); toggleClip(Number(open.dataset.id)); }
  };
  if (openId) {
    if (!list.querySelector(`.ep[data-id="${openId}"]`)) {        // linked clip isn't on this page: show it first
      try {
        const e = await api(`/api/episodes/${openId}?all_kinds=true`);
        list.insertAdjacentHTML("afterbegin", clipRow(e));
      } catch (_) { toast(t("That clip no longer exists")); }
    }
    toggleClip(openId, true);
  }
}

// Labelling retrains the Pi, which re-guesses the dogs of every other clip: bring the rows on screen up to date
async function refreshListRows() {
  const c = clipFeed, list = $("#clipList");
  if (!c || !list) return;
  const gen = c.gen;
  try {
    const r = await api(`/api/episodes?${c.qs}&limit=${Math.min(Math.max(c.loaded, 1), 300)}&offset=0`);
    if (c.gen !== gen || !list.isConnected) return;
    for (const e of r.items) {
      const old = list.querySelector(`.ep[data-id="${e.id}"]`);
      if (old && old.getAttribute("aria-expanded") !== "true") old.replaceWith(h(clipRow(e)));
    }
  } catch (_) { /* the list is only a convenience; the next visit loads it fresh */ }
}

function drawClipMore() {
  const el = $("#clipMore"); if (!el || !clipFeed) return;
  const c = clipFeed;
  el.innerHTML = !c.total ? "" : c.done
    ? `<span class="small muted">${c.total > CLIPS_FIRST ? t("All {n} clips shown", { n: c.total }) : ""}</span>`
    : `<span class="small muted">${c.busy ? t("Loading more…") : t("Showing {loaded} of {total}", { loaded: c.loaded, total: c.total })}</span>
       <button class="btn" id="clipMoreBtn" ${c.busy ? "disabled" : ""}>${t("Load more")}</button>`;
  const b = $("#clipMoreBtn"); if (b) b.onclick = () => loadMoreClips();
}

async function loadMoreClips() {
  const c = clipFeed, list = $("#clipList");
  if (!c || c.busy || c.done || !list || c.gen !== clipGen) return;
  c.busy = true; drawClipMore();
  try {
    const r = await api(`/api/episodes?${c.qs}&limit=${CLIPS_MORE}&offset=${c.loaded}`);
    if (c.gen !== clipGen || !list.isConnected) return;
    const have = new Set([...list.querySelectorAll(".ep[data-id]")].map((x) => x.dataset.id));
    list.insertAdjacentHTML("beforeend", r.items.filter((e) => !have.has(String(e.id))).map(clipRow).join(""));
    c.loaded += r.items.length; c.total = r.total;
    c.done = !r.items.length || c.loaded >= r.total;
  } catch (e) { toast(e.message); }
  finally { c.busy = false; drawClipMore(); }
  // a very tall window may still show the end: keep going until it's filled
  const el = $("#clipMore");
  if (el && !c.done && c.gen === clipGen && el.getBoundingClientRect().top < innerHeight + 800) loadMoreClips();
}

function spanText(e) { return e.bark_count > 1 ? fmtDur(e.duration) : t("single bark"); }

function clipRow(e) {
  return `<div class="ep ${e.live ? "live-ep" : ""}${e.false_positive ? " nbrow" : ""}" data-id="${e.id}" tabindex="0" role="button" aria-expanded="false">
      ${e.has_clip ? playBtn(e.id) : `<span></span>`}
      <span class="when">${fmtTime(e.start_ts)}<span class="day">${fmtDay(e.start_ts)}</span></span>
      <span class="dur" title="${t("From the first bark to the last, pauses included")}">${spanText(e)}</span>
      <span class="n">${e.false_positive ? (e.bark_count === 1 ? t("{n} sound", { n: e.bark_count }) : t("{n} sounds", { n: e.bark_count })) : (e.bark_count === 1 ? t("{n} bark", { n: e.bark_count }) : t("{n} barks", { n: e.bark_count }))}</span>
      <span class="dogs">${e.false_positive ? "" : dogTags(e.dogs, e.match)}${confPill(e.max_prob, e.false_positive)}</span>
      <span class="state">${e.live ? `<span class="mark mark-live">${t("Recording")}</span>` : tagBadge(e.tag, e.false_positive)}</span>
    </div>`;
}

async function toggleClip(id, scroll = false) {
  const list = $("#clipList"); if (!list) return;
  const row = list.querySelector(`.ep[data-id="${id}"]`); if (!row) return;
  const wasOpen = row.classList.contains("open");
  list.querySelectorAll(".ep.open").forEach((r) => { r.classList.remove("open"); r.setAttribute("aria-expanded", "false"); });
  list.querySelectorAll(".clipdetail").forEach((d) => d.remove());
  player.pause(); resetBtn();
  if (wasOpen) { history.replaceState(null, "", "#/clips"); return; }
  row.classList.add("open"); row.setAttribute("aria-expanded", "true");
  history.replaceState(null, "", `#/clips/${id}`);
  const box = h(`<div class="clipdetail" role="region" aria-label="${t("Clip details")}"><p class="muted small">${t("Loading…")}</p></div>`);
  row.after(box);
  if (scroll) row.scrollIntoView({ block: "nearest", behavior: "smooth" });
  try { await clipDetail(box, id, row); } catch (e) { box.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; }
}

async function clipDetail(box, id, row) {
  const [ep] = await Promise.all([api(`/api/episodes/${id}?all_kinds=true`), loadModels().catch(() => null)]);
  if (!box.isConnected) return;
  const clipLen = ep.clip_seconds || (ep.duration + 4);
  const sel = new Set();
  box.innerHTML = `
    <dl class="facts">
      <div><dt>${ep.false_positive ? t("Lasted") : t("First bark to last")}</dt><dd>${fmtDur(ep.duration)}</dd></div>
      <div><dt>${ep.false_positive ? (LANG === "en" ? "Sounds" : "Geräusche") : t("Barks")}</dt><dd>${ep.bark_count}</dd></div>
      <div><dt>${t("Loudest")}</dt><dd>${ep.peak_db != null ? ep.peak_db.toFixed(0) + " dBFS" : "–"}</dd></div>
      <div><dt>${t("Bark score")}</dt><dd>${ep.max_prob != null ? Math.round(ep.max_prob * 100) + "%" : "–"} <span class="small muted">${esc(modelName(ep.model))}</span></dd></div>
      ${ep.bearing != null ? `<div><dt>${t("Direction")}</dt><dd>${t("about {deg}°", { deg: Math.round(ep.bearing) })} <span class="small muted">${t("{n} of {total} barks", { n: ep.bearings, total: ep.barks.length })}</span></dd></div>` : ""}
      <div><dt>${t("Started")}</dt><dd class="small">${fmtTimeS(ep.start_ts)}</dd></div>
    </dl>
    ${ep.live ? `<div class="notice">${t("Still recording. Open it again when the barking stops to hear the whole clip.")}</div>` : ""}
    ${ep.false_positive ? `<div class="notice nb">
      <p style="margin:0 0 8px"><strong>${t("Marked “Not a bark”.")}</strong> ${t("It's left out of stats and reports, and its sounds teach the Pi to ignore similar ones.")}</p>
      <div class="row"><button class="btn" data-act="restore">${t("Restore as barking")}</button>
        ${ep.has_clip ? `<button class="btn" data-act="audio">${t("Delete audio, keep what it learned")}</button>` : ""}
        <button class="btn danger" data-act="forget">${t("Delete and forget")}</button></div></div>` : ""}
    ${ep.has_clip ? `
      <div class="spec-wrap"><canvas width="900" height="80"></canvas><div class="spec-marks"></div><div class="playhead" style="left:0"></div></div>
      <div class="spec-time"><span>0 s</span><span>${t("Select a bark to hear it alone and label it. Shift-select for several.")}</span><span>${fmtDec(clipLen)} s</span></div>
      <audio controls preload="auto" src="/api/episodes/${id}/audio"></audio>`
      : `<div class="notice">${ep.false_positive ? t("The audio was deleted. Its sounds are still used to recognize this false alarm.") : t("The audio was removed by the storage rules (Settings → Storage). The log entry is kept.")}</div>`}
    ${ep.has_clip && !ep.live ? `<div class="row addbark"><button class="btn" id="addBark" aria-pressed="false" title="${esc(t("For a bark the Pi missed: click its place in the picture above. It is added as “Unknown dog”; then choose who it was."))}">${t("Add a missed bark")}</button><span class="small muted" id="addHint"></span></div>` : ""}
    <div class="labeler"></div>
    ${ep.has_clip && !ep.live ? `<div class="mcompare"></div>` : ""}
    <div class="clipfoot">
      <textarea rows="1" placeholder="${t("Note: mail carrier, squirrel, doorbell…")}" aria-label="${t("Note")}">${esc(tNote(ep.note))}</textarea>
      <button class="btn" data-act="note">${t("Save note")}</button>
      ${ep.false_positive ? "" : `<button class="btn danger" data-act="delete">${t("Delete clip")}</button>`}
    </div>`;
  const q = (s) => box.querySelector(s);
  const aud = q("audio"), marks = q(".spec-marks"), lab = q(".labeler");
  let stopAt = null, adding = false;
  const setAdding = (on) => {
    adding = on;
    const b = q("#addBark"); if (!b) return;
    b.setAttribute("aria-pressed", String(on));
    q("#addHint").textContent = on ? t("Click in the picture where the missed bark starts (about).") : "";
    q(".spec-wrap")?.classList.toggle("adding", on);
  };
  q("#addBark")?.addEventListener("click", () => setAdding(!adding));
  const refreshRow = async () => {
    try { const e = await api(`/api/episodes/${id}?all_kinds=true`); const fresh = h(clipRow(e)); fresh.classList.add("open"); fresh.setAttribute("aria-expanded", "true"); row.replaceWith(fresh); row = fresh; } catch (_) { /* gone */ }
  };
  const moveOn = (msg) => {
    toast(msg);
    const next = box.nextElementSibling?.dataset?.id || row.previousElementSibling?.previousElementSibling?.dataset?.id;
    box.remove(); row.remove();
    if (clipFeed) { clipFeed.loaded = Math.max(0, clipFeed.loaded - 1); clipFeed.total = Math.max(0, clipFeed.total - 1); drawClipMore(); }
    if (next) toggleClip(Number(next), true); else history.replaceState(null, "", "#/clips");
  };
  if (ep.has_clip) {
    api(`/api/episodes/${id}/spectrogram?width=900&height=80`).then((sp) => paintSpec(q("canvas"), sp)).catch(() => {});
    const tick = () => {
      if (!box.isConnected) return;
      q(".playhead").style.left = `${(aud.currentTime / clipLen) * 100}%`;
      if (stopAt != null && aud.currentTime >= stopAt) { aud.pause(); stopAt = null; }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    q(".spec-wrap").addEventListener("click", async (ev) => {
      if (ev.target.closest(".mark-bark")) return;
      const r = ev.currentTarget.getBoundingClientRect();
      if (adding) {                                   // "Add a missed bark" is on: this click marks the bark
        setAdding(false);
        try {
          const res = await api(`/api/episodes/${id}/barks`, { method: "POST", body: { offset: ((ev.clientX - r.left) / r.width) * clipLen } });
          recordLabelStep(res.undo, id, t("{what}, clip at {time}", { what: t("Missed bark added"), time: fmtTime(ep.start_ts) }));
          Object.assign(ep, res.episode); sel.clear(); sel.add(res.bark_id); drawMarks(); drawLabeler(); refreshRow(); refreshListRows();
          toast(t("Bark added as “Unknown dog”. Choose who it was below."));
        } catch (e) { toast(e.message); }
        return;
      }
      aud.currentTime = ((ev.clientX - r.left) / r.width) * clipLen; stopAt = null; aud.play();
    });
  }
  if (q(".mcompare")) compareClip(q(".mcompare"), id, clipLen, (from, to) => {
    aud.currentTime = Math.max(0, from - (to == null ? 0 : 0.25)); stopAt = to == null ? null : to + 0.35; aud.play();
  });
  function drawMarks() {
    if (!marks) return;
    marks.innerHTML = ep.barks.map((b) => {
      const k = b.dog_id === NOT_BARK ? null : b.dog_id == null ? "u" : String(b.dog_id);
      const color = b.dog_id === NOT_BARK ? "var(--danger)" : dogColor(k);
      const who = b.dog_id === NOT_BARK ? t("Not a bark") : b.unknown ? t("Unknown dog") : dogName(k);
      const how = b.unknown ? t("marked by you") : b.label_dog_id != null ? t("labelled by you") : b.pred_dog_id != null ? t("guessed, {pct}% sure", { pct: Math.round((b.pred_conf || 0) * 100) }) : t("not identified yet");
      const sec = fmtDec(b.offset);
      const tip = b.bearing != null ? t("{who} ({how}) at {sec} s, from about {deg}°", { who: esc(who), how, sec, deg: Math.round(b.bearing) }) : t("{who} ({how}) at {sec} s", { who: esc(who), how, sec });
      return `<button class="mark-bark${b.unknown ? " unknown" : ""}" data-b="${b.id}" aria-pressed="${sel.has(b.id)}" style="--c:${color};left:${(b.offset / clipLen) * 100}%;width:${Math.max(0.5, (b.duration / clipLen) * 100)}%" title="${tip}" aria-label="${t("Bark at {sec} seconds: {who}, {how}", { sec, who: esc(who), how })}"></button>`;
    }).join("");
    marks.querySelectorAll(".mark-bark").forEach((btn) => btn.addEventListener("click", (ev) => {
      const bid = Number(btn.dataset.b), b = ep.barks.find((x) => x.id === bid);
      if (!(ev.shiftKey || ev.metaKey || ev.ctrlKey)) { const had = sel.has(bid) && sel.size === 1; sel.clear(); if (!had) sel.add(bid); }
      else sel.has(bid) ? sel.delete(bid) : sel.add(bid);
      drawMarks(); drawLabeler();
      if (aud && sel.has(bid)) { aud.currentTime = Math.max(0, b.offset - 0.25); stopAt = b.offset + b.duration + 0.35; aud.play(); }
    }));
  }
  function drawLabeler() {
    if (ep.false_positive) { lab.innerHTML = ""; return; }
    const dogs = Object.values(S.dogs);
    const current = sel.size ? null : (() => { const ids = new Set(ep.barks.map((b) => b.label_dog_id)); return ids.size === 1 ? [...ids][0] : undefined; })();
    const snd = ep.sound;
    const suggest = new Set(snd && !sel.size ? dogs.filter((d) => d.size === snd.sounds_like && d.labelled_barks < (S.minLabels || 3)).map((d) => d.id) : []);
    lab.innerHTML = `
      <h3>${sel.size ? (sel.size === 1 ? t("Who made the 1 selected bark?") : t("Who made the {n} selected barks?", { n: sel.size })) : t("Who's barking in this clip?")}</h3>
      ${snd && !sel.size ? `<p class="small muted" style="margin:0">${t("Sounds {sound} (around {hz}), like {word}.", { sound: SIZE_SOUND[snd.sounds_like], hz: fmtHz(snd.pitch_hz), word: SIZE_WORD[snd.sounds_like] })}${suggest.size ? ` ${t("Suggested: {dogs}.", { dogs: [...suggest].map((i) => esc(S.dogs[i].name)).join(` ${t("or")} `) })}` : ""}</p>` : ""}
      <div class="row">
        ${dogs.map((d) => `<button class="chip ${suggest.has(d.id) ? "suggest" : ""}" data-label="${d.id}" style="--c:${d.color}" aria-pressed="${current === d.id}" title="${esc(t("Counts as barking by {name} that you confirmed (also in reports limited to confirmed barks) and teaches the Pi this dog's voice.", { name: d.name }))}"><i></i>${esc(d.name)}${suggest.has(d.id) ? ` <span class="sugg">${t("suggested")}</span>` : ""}</button>`).join("")}
        <button class="chip" data-label="-1" style="--c:${UNKNOWN}" aria-pressed="${current === -1}" title="${t("It's a bark, but you can't tell whose. Not credited to any dog, and the Pi doesn't learn from it.")}"><i></i>${t("Unknown dog")}</button>
        <button class="chip" data-label="0" style="--c:var(--danger)" aria-pressed="${current === 0}" title="${esc(t("Leaves the clip out of stats and reports, and similar sounds are ignored from now on and no longer logged."))}"><i></i>${t("Not a bark")}</button>
        <button class="btn" data-label="clear" title="${esc(t("The barks count as automatically recognized again, “Not a bark” is lifted, and the Pi relearns without these examples."))}">${t("Clear labels")}</button>
        ${sel.size ? `<button class="btn" data-label="whole">${t("Whole clip instead")}</button>` : ""}
      </div>
      ${dogs.length ? "" : `<p class="small muted" style="margin:0"><a href="#/dogs">${t("Add your dogs")}</a> ${t("first, then label clips here to teach the Pi who's who.")}</p>`}`;
    lab.querySelectorAll("[data-label]").forEach((b) => b.addEventListener("click", async () => {
      if (b.dataset.label === "whole") { sel.clear(); drawMarks(); drawLabeler(); return; }
      const v = b.dataset.label === "clear" ? null : Number(b.dataset.label);
      try {
        const res = sel.size ? await api("/api/barks/label", { method: "POST", body: { bark_ids: [...sel], dog_id: v } })
          : await api(`/api/episodes/${id}/label`, { method: "POST", body: { dog_id: v } });
        const who = v === null ? t("Labels cleared") : v === 0 ? t("Marked as not a bark") : v === -1 ? t("Marked as an unknown dog") : t("Labelled as {name}", { name: S.dogs[v]?.name });
        recordLabelStep(res.undo, id, t("{what}, clip at {time}", { what: who, time: fmtTime(ep.start_ts) }));
        if (v === 0 && !sel.size && S.clipFilters.hideNb) { moveOn(t("Marked as not a bark")); return; }
        Object.assign(ep, await api(`/api/episodes/${id}?all_kinds=true`)); sel.clear(); drawMarks(); drawLabeler();
        const info = res.identifier || {};
        toast(info.trained ? t("{who}. Retrained on {n} labelled barks.", { who, n: Object.values(info.counts).reduce((a, c) => a + c, 0) }) : `${who}.`);
        refreshRow(); refreshListRows();
      } catch (e) { toast(e.message); }
    }));
  }
  box.querySelectorAll("[data-act]").forEach((b) => b.onclick = async () => {
    try {
      const act = b.dataset.act;
      if (act === "note") { await api(`/api/episodes/${id}`, { method: "PATCH", body: { note: q("textarea").value } }); toast(t("Note saved")); }
      else if (act === "delete") {
        if (!confirm(t("Delete this clip and its log entry? This can't be undone."))) return;
        await api(`/api/episodes/${id}`, { method: "DELETE" }); moveOn(t("Clip deleted"));
      } else if (act === "restore") {
        const res = await api(`/api/episodes/${id}/label`, { method: "POST", body: { dog_id: null } });
        recordLabelStep(res.undo, id, t("{what}, clip at {time}", { what: t("Restored as barking"), time: fmtTime(ep.start_ts) }));
        moveOn(t("Restored as barking"));
      }
      else if (act === "audio") { await api(`/api/episodes/${id}?keep_training=true`, { method: "DELETE" }); moveOn(t("Audio deleted; the filter still remembers this sound")); }
      else if (act === "forget") {
        if (!confirm(t("Delete this clip and stop using it to recognize false alarms? This can't be undone."))) return;
        await api(`/api/episodes/${id}`, { method: "DELETE" }); moveOn(t("Deleted and forgotten"));
      }
    } catch (e) { toast(e.message); }
  });
  drawMarks(); drawLabeler();
  if (!ep.reviewed && !ep.live && !ep.false_positive) {          // opening a clip counts as reviewing it
    api(`/api/episodes/${id}`, { method: "PATCH", body: { reviewed: true } }).then(refreshRow).catch(() => {});
  }
}

const SIZE_WORD = { small: t("a small dog"), medium: t("a medium dog"), large: t("a large dog") };
const SIZE_SOUND = { small: t("high and bright"), medium: t("mid-range"), large: t("deep") };
function fmtHz(hz) { return hz >= 1000 ? `${fmtDec(hz / 1000)} kHz` : `${Math.round(hz)} Hz`; }

PAGES.clips = renderClips;
