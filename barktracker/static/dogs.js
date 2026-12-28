"use strict";
// Dogs: the dogs you've named, grouped by household; dogs the Pi keeps hearing that you haven't
// named yet; and for each dog its voice, where it barks from and its rhythm.

async function renderDogs() {
  if (route.arg) return renderDog(Number(route.arg));
  const r = await loadDogs();
  if (route.name !== "dogs") return;
  const need = r.min_labels;
  const homes = householdGroups(r.dogs);
  view.innerHTML = `
    <section class="dogs-head">
      <div><h1>${t("Dogs")}</h1>
      <p class="sub" style="max-width:66ch">${t("Name each dog you hear and put it in a household (the address it lives at). Label a few of its barks; after {need} labelled barks the Pi matches new barks to it by voice{dir}. Reports can cover one dog or a whole household.", { need, dir: r.direction_on ? t(" and by where they come from") : "" })}</p></div>
      ${r.direction_on ? `<label class="check dirmatch"><input type="checkbox" id="useDir" ${r.use_direction ? "checked" : ""}> ${t("Use direction when matching")}
        <span class="help">${t("A bark from where a dog usually barks counts toward that dog. Learned only from barks you labelled.")}</span></label>` : ""}
    </section>
    <datalist id="addrList">${homes.filter((g) => g.key).map((g) => `<option value="${esc(g.address)}">`).join("")}</datalist>
    ${r.dogs.length ? homes.map((g) => householdHtml(g, r, need)).join("") : `<section class="list"><div class="empty"><strong>${t("No dogs yet")}</strong>${t("Add one below, or name one the Pi has found. Barks are still logged without dogs; they show as unidentified.")}</div></section>`}
    <section>
      <form class="addform panel" id="addDog">
        <label>${t("Dog's name")}<input type="text" id="newName" required maxlength="40" placeholder="Rex"></label>
        <label>${t("Size")}<select id="newSize"><option value="">${t("Not sure")}</option><option value="small">${t("Small")}</option><option value="medium">${t("Medium")}</option><option value="large">${t("Large")}</option></select></label>
        <label>${t("Household (address)")}<input type="text" id="newAddr" list="addrList" maxlength="120" placeholder="123 Elm St"></label>
        <label>${t("Owner")}<input type="text" id="newOwner" maxlength="80" placeholder="${t("optional")}"></label>
        <button class="btn primary" type="submit">${t("Add dog")}</button>
      </form>
    </section>
    <section id="discovered"><h2>${t("Dogs you haven't named")} <span class="count" id="discCount"></span></h2><p class="small muted">${t("Looking for groups of unidentified barks that sound alike…")}</p></section>
    <section class="panel">
      <h2>${t("Ignoring false alarms")}</h2>
      <p class="small muted" style="margin:0">${r.not_bark_examples === 1 ? t("{n} sound marked “Not a bark”.", { n: r.not_bark_examples }) : t("{n} sounds marked “Not a bark”.", { n: r.not_bark_examples })} ${S.status?.identifier?.ready ? t("Similar sounds are dropped before they're logged.") : t("Mark at least {need} to start filtering them out.", { need })} ${t("Review them on the <a href=\"#/clips\" id=\"reviewNb\">Clips</a> page with “Hide clips that aren't barking” unticked.")}</p>
    </section>`;
  wireDogs(r);
  loadDiscovered(r);
}

function householdGroups(dogs) {
  const m = new Map();
  for (const d of dogs) {
    const addr = (d.address || "").trim(), key = addr.toLowerCase();
    if (!m.has(key)) m.set(key, { key, address: addr, owner: "", dogs: [] });
    const g = m.get(key);
    g.dogs.push(d);
    if (!g.owner && d.owner) g.owner = d.owner;
  }
  return [...m.values()].sort((a, b) => (a.key === "") - (b.key === "") || a.address.localeCompare(b.address));
}

function householdHtml(g, r, need) {
  return `<section class="household" data-home="${esc(g.address)}">
    <div class="home-head">
      ${g.key ? `<h2>${esc(g.address)}</h2><span class="muted small">${g.owner ? esc(g.owner) + " · " : ""}${g.dogs.length === 1 ? t("{n} dog", { n: 1 }) : t("{n} dogs", { n: g.dogs.length })}</span>
        <button type="button" class="linkish small" data-edithome>${t("Rename or set owner")}</button>
        <a class="small" href="#/report" data-reporthome="${esc(g.address)}">${t("Household report")}</a>`
      : `<h2>${t("No household yet")}</h2><span class="muted small">${t("Set an address on a dog to group it with its housemates.")}</span>`}
    </div>
    <div class="list">${g.dogs.map((d) => dogCard(d, need)).join("")}</div>
  </section>`;
}

function dogCard(d, need) {
  return `<div class="dogcard" style="--c:${d.color}" data-dog="${d.id}">
    <input type="color" value="${d.color}" data-color="${d.id}" aria-label="${esc(t("Color for {name}", { name: d.name }))}" title="${esc(t("Color used for {name} everywhere", { name: d.name }))}">
    <div>
      <input class="name" value="${esc(d.name)}" data-field="name" data-id="${d.id}" aria-label="${t("Name")}">
      <div class="small muted">${t("{labelled} labelled, {matched} matched automatically", { labelled: d.labelled_barks, matched: d.predicted_barks })}</div>
      <div class="meter" title="${esc(t("{n} of {need} labels needed to start matching", { n: Math.min(d.labelled_barks, need), need }))}"><b style="width:${Math.min(100, (100 * d.labelled_barks) / need)}%"></b></div>
      <div class="dogfields">
        <label>${t("Size")} <select data-field="size" data-id="${d.id}">${[["", t("Not sure")], ["small", t("Small")], ["medium", t("Medium")], ["large", t("Large")]].map(([v, lab]) => `<option value="${v}" ${(d.size || "") === v ? "selected" : ""}>${lab}</option>`).join("")}</select></label>
        <label>${t("Household")} <input type="text" list="addrList" value="${esc(d.address)}" data-field="address" data-id="${d.id}" placeholder="${t("Address")}"></label>
        <label>${t("Owner")} <input type="text" value="${esc(d.owner)}" data-field="owner" data-id="${d.id}" placeholder="${t("optional")}"></label>
        <label>${t("Breed")} <input type="text" value="${esc(d.breed || "")}" data-field="breed" data-id="${d.id}" placeholder="${t("if you know it")}"></label>
        <label class="wide2">${t("Description")} <input type="text" value="${esc(d.description)}" data-field="description" data-id="${d.id}" placeholder="${t("Color, markings, size")}"></label>
      </div>
      <div class="dogtraits">${voiceBlock(d)}${dirBlock(d)}${rhythmBlock(d)}</div>
    </div>
    <div class="row dogactions">
      <a class="btn primary" href="#/dogs/${d.id}">${t("Details")}</a>
      <a class="btn" href="#/clips" data-filter="${d.id}">${t("Clips")}</a>
      <a class="btn" href="#/report" data-report="${d.id}">${t("Report")}</a>
      <button class="btn danger" data-del="${d.id}">${t("Remove")}</button>
    </div>
  </div>`;
}

function wireDogs(r) {
  $("#addDog").onsubmit = async (ev) => {
    ev.preventDefault();
    const addr = $("#newAddr").value.trim();
    const owner = $("#newOwner").value.trim() || r.dogs.find((d) => (d.address || "").trim().toLowerCase() === addr.toLowerCase() && d.owner)?.owner || "";
    try {
      await api("/api/dogs", { method: "POST", body: { name: $("#newName").value, size: $("#newSize").value, owner, address: addr } });
      toast(t("Dog added")); renderDogs();
    } catch (e) { toast(e.message.includes("UNIQUE") ? t("There's already a dog with that name") : e.message); }
  };
  const ud = $("#useDir");
  if (ud) ud.onchange = async () => {
    await api("/api/settings", { method: "PUT", body: { values: { "identify.use_direction": ud.checked } } });
    toast(ud.checked ? t("Direction now counts when matching; re-matching barks") : t("Matching by voice only"));
  };
  view.querySelectorAll("[data-field]").forEach((i) => i.addEventListener("change", async () => {
    const body = { [i.dataset.field]: i.value };
    if (i.dataset.field === "address" && i.value.trim()) {          // joining a household takes its owner
      const mate = r.dogs.find((d) => String(d.id) !== i.dataset.id && (d.address || "").trim().toLowerCase() === i.value.trim().toLowerCase() && d.owner);
      if (mate && !S.dogs[i.dataset.id]?.owner) body.owner = mate.owner;
    }
    try { await api(`/api/dogs/${i.dataset.id}`, { method: "PATCH", body }); } catch (e) { toast(e.message); return; }
    toast({ name: t("Name saved"), size: t("Size saved"), address: t("Household saved"), owner: t("Owner saved"), description: t("Description saved"), breed: t("Breed saved") }[i.dataset.field]);
    if (i.dataset.field === "address" || i.dataset.field === "size") renderDogs(); else loadDogs();
  }));
  view.querySelectorAll("[data-color]").forEach((i) => i.addEventListener("change", async () => {
    await api(`/api/dogs/${i.dataset.color}`, { method: "PATCH", body: { color: i.value } }); renderDogs();
  }));
  view.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    const d = S.dogs[b.dataset.del];
    if (!confirm(t("Remove {name}? Their barks stay in the log as unidentified.", { name: d.name }))) return;
    await api(`/api/dogs/${d.id}`, { method: "DELETE" }); toast(t("{name} removed", { name: d.name })); renderDogs();
  }));
  view.querySelectorAll("[data-edithome]").forEach((b) => b.onclick = () => {     // edit in place (no pop-ups)
    const sec = b.closest(".household"), old = sec.dataset.home, head = sec.querySelector(".home-head");
    if (sec.querySelector(".home-edit")) return;
    const dogs = r.dogs.filter((d) => (d.address || "").trim() === old);
    head.insertAdjacentHTML("afterend", `<div class="row inline-edit home-edit">
      <label class="small muted">${t("Address")} <input type="text" class="he-addr" value="${esc(old)}" maxlength="120"></label>
      <label class="small muted">${t("Owner")} <input type="text" class="he-owner" value="${esc(dogs.find((d) => d.owner)?.owner || "")}" maxlength="80" placeholder="${t("optional")}"></label>
      <button type="button" class="btn primary he-save">${t("Save")}</button><button type="button" class="btn he-no">${t("Cancel")}</button></div>`);
    const box = sec.querySelector(".home-edit");
    box.querySelector(".he-addr").focus();
    box.querySelector(".he-no").onclick = () => box.remove();
    box.querySelector(".he-save").onclick = async () => {
      const addr = box.querySelector(".he-addr").value.trim(), owner = box.querySelector(".he-owner").value.trim();
      await Promise.all(dogs.map((d) => api(`/api/dogs/${d.id}`, { method: "PATCH", body: { address: addr, owner } })));
      toast(t("Household saved")); renderDogs();
    };
  });
  view.querySelectorAll("[data-filter]").forEach((a) => a.addEventListener("click", () => { Object.assign(S.clipFilters, { dog: a.dataset.filter, offset: 0, tag: "" }); }));
  view.querySelectorAll("[data-report]").forEach((a) => a.addEventListener("click", () => { S.report = { ...(S.report || {}), subject: `dog:${a.dataset.report}` }; }));
  view.querySelectorAll("[data-reporthome]").forEach((a) => a.addEventListener("click", () => { S.report = { ...(S.report || {}), subject: `addr:${a.dataset.reporthome}` }; }));
  const rn = $("#reviewNb"); if (rn) rn.onclick = () => { S.clipFilters.hideNb = false; S.clipFilters.tag = "nb"; try { localStorage.setItem("bt.hideNb", "0"); } catch (_) { /* */ } };
}

// ---- dogs the Pi keeps hearing that nobody has named --------------------------------------
async function loadDiscovered(r) {
  let d;
  try { d = await api("/api/dogs/discovered"); } catch (_) { return; }
  const box = $("#discovered"); if (!box || route.name !== "dogs") return;
  $("#discCount").textContent = d.groups.length || "";
  if (!d.groups.length) {
    const why = r.unidentified ? (r.unidentified === 1 ? t("the {n} unidentified bark doesn't form a clear group yet", { n: r.unidentified }) : t("the {n} unidentified barks don't form a clear group yet", { n: r.unidentified })) : t("every recent bark is matched to a dog");
    box.innerHTML = `<h2>${t("Dogs you haven't named")}</h2><p class="small muted">${t("Nothing new: {why}. When the Pi keeps hearing a voice it can't match, on several days, it shows up here to listen to and name.", { why })}</p>`;
    return;
  }
  const opts = Object.values(S.dogs).map((x) => `<option value="${x.id}">${esc(x.name)}</option>`).join("");
  box.innerHTML = `<h2>${t("Dogs you haven't named")} <span class="count">${d.groups.length}</span></h2>
    <p class="small muted sec-sub">${t("Unidentified barks that sound alike and keep coming back. Listen to the examples; if it's one dog, name it (or say which dog it is). All the group's barks are labelled.")}</p>
    <div class="disc-grid">${d.groups.map((g, i) => `
      <div class="panel disc" data-g="${i}">
        <div class="row spread"><strong>${t("Voice {letter}", { letter: String.fromCharCode(65 + i) })}</strong><span class="small muted">${g.days === 1 ? t("{barks} barks · {clips} clips · 1 day", { barks: g.barks, clips: g.episodes }) : t("{barks} barks · {clips} clips · {days} days", { barks: g.barks, clips: g.episodes, days: g.days })}</span></div>
        ${g.profile ? `<div class="voice">${shapeSvg(g.profile.shape, "var(--muted)")}<dl class="voicefacts"><div><dt>${t("Pitch")}</dt><dd>${fmtHz(g.profile.pitch_hz)}</dd></div><div><dt>${t("Sounds")}</dt><dd>${SIZE_SOUND[g.profile.sounds_like]}</dd></div>${g.bearing != null ? `<div><dt>${LANG === "en" ? "From" : "Richtung"}</dt><dd>${Math.round(g.bearing)}°</dd></div>` : ""}</dl></div>` : ""}
        <p class="small muted" style="margin:0">${t("Last heard {day}, {time}.", { day: fmtDay(g.last_ts), time: fmtTime(g.last_ts) })}</p>
        <div class="row samples">${g.samples.map((s, j) => s.audio ? `<button type="button" class="btn sample" data-s="${j}" title="${fmtDay(s.ts)} ${fmtTimeS(s.ts)}">▶ ${j + 1}</button>` : "").join("")}</div>
        <div class="row disc-act">
          <input type="text" placeholder="${t("Name this dog")}" data-name maxlength="40" aria-label="${t("Name for this dog")}">
          <button type="button" class="btn primary" data-new>${t("Add")}</button>
          ${opts ? `<select data-which aria-label="${esc(t("Or it's one of your dogs"))}"><option value="">${t("…or it's")}</option>${opts}</select>` : ""}
          <button type="button" class="btn" data-nb title="${esc(t("Mark the group's barks as “Not a bark”"))}">${t("Not a dog")}</button>
        </div>
      </div>`).join("")}</div>`;
  box.querySelectorAll(".disc").forEach((el) => {
    const g = d.groups[Number(el.dataset.g)];
    el.querySelectorAll(".sample").forEach((b) => b.onclick = () => { const s = g.samples[Number(b.dataset.s)]; playSegment(b, s.episode_id, s.offset, s.duration); });
    const assign = async (body, msg) => {
      try { const r = await api(`/api/dogs/discovered/${g.key}`, { method: "POST", body }); toast(msg(r.labelled)); renderDogs(); }
      catch (e) { toast(e.message); }
    };
    el.querySelector("[data-new]").onclick = () => {
      const n = el.querySelector("[data-name]").value.trim();
      if (!n) { el.querySelector("[data-name]").focus(); return toast(t("Type a name first")); }
      assign({ new_name: n }, (k) => k === 1 ? t("Added {name} with {k} bark", { name: n, k }) : t("Added {name} with {k} barks", { name: n, k }));
    };
    el.querySelector("[data-name]").onkeydown = (e) => { if (e.key === "Enter") el.querySelector("[data-new]").click(); };
    const w = el.querySelector("[data-which]");
    if (w) w.onchange = () => { if (w.value) assign({ dog_id: Number(w.value) }, (k) => k === 1 ? t("Labelled {k} bark as {name}", { k, name: S.dogs[w.value].name }) : t("Labelled {k} barks as {name}", { k, name: S.dogs[w.value].name })); };
    el.querySelector("[data-nb]").onclick = () => assign({ dog_id: 0 }, (k) => k === 1 ? t("Marked {k} bark as not a bark", { k }) : t("Marked {k} barks as not a bark", { k }));
  });
}

// play one bark out of a clip, with a little audio either side
function playSegment(btn, eid, offset, dur) {
  player.pause(); resetBtn();
  player.src = `/api/episodes/${eid}/audio`;
  const stopAt = offset + dur + 0.35;
  player.onloadedmetadata = () => { player.currentTime = Math.max(0, offset - 0.25); player.play().catch(() => toast(t("Couldn't play that"))); };
  player.ontimeupdate = () => { if (player.currentTime >= stopAt) { player.pause(); player.ontimeupdate = null; btn.classList.remove("playing"); } };
  btn.classList.add("playing");
}

// ---- traits ------------------------------------------------------------------------------------
function shapeSvg(shape, color) {
  if (!shape?.length) return "";
  const W = 120, H = 28, n = shape.length, lo = -30;
  const pts = shape.map((v, i) => `${((i / (n - 1)) * W).toFixed(1)},${(H - ((Math.max(lo, v) - lo) / -lo) * (H - 2) - 1).toFixed(1)}`).join(" ");
  return `<svg class="shape" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${t("Spectral shape of the bark, low to high pitch")}"><polyline points="0,${H} ${pts} ${W},${H}" fill="${color}" fill-opacity=".18" stroke="${color}" stroke-width="1.5"/></svg>`;
}
function voiceBlock(d) {
  const p = d.profile;
  if (!p) return `<div class="trait"><h4>${t("Voice")}</h4><p class="small muted">${t("Label a few of {name}'s barks to build a voice profile.", { name: esc(d.name) })}</p></div>`;
  const sep = d.separation;
  const mismatch = d.size && p.sounds_like !== d.size && p.sounds_like_share >= 0.6
    ? t("Sounds more like {word} than the size you set; that's common, and labels decide matching.", { word: SIZE_WORD[p.sounds_like] }) : "";
  const told = sep ? (sep.confused_with && sep.accuracy < 0.9
    ? t("Told apart from your other dogs {pct}% of the time, sometimes mixed up with {name}.", { pct: Math.round(sep.accuracy * 100), name: esc(S.dogs[sep.confused_with]?.name || t("another dog")) })
    : t("Told apart from your other dogs {pct}% of the time.", { pct: Math.round(sep.accuracy * 100) })) : "";
  const from = p.barks === 1 ? t("From {n} confirmed bark.", { n: p.barks }) : t("From {n} confirmed barks.", { n: p.barks });
  return `<div class="trait"><h4>${t("Voice")}</h4>
    ${shapeSvg(p.shape, d.color)}
    <dl class="voicefacts">
      <div><dt>${t("Pitch")}</dt><dd>${fmtHz(p.pitch_hz)}</dd></div>
      <div><dt>${t("Tone")}</dt><dd>${fmtHz(p.brightness_hz)}</dd></div>
      <div><dt>${t("Bark length")}</dt><dd>${p.length_s.toFixed(2)} s</dd></div>
      <div><dt>${t("Sounds")}</dt><dd>${SIZE_SOUND[p.sounds_like]}</dd></div>
    </dl>
    <p class="small muted">${[from, told, mismatch].filter(Boolean).join(" ")}</p>
  </div>`;
}
function dirBlock(d) {
  const r = d.direction;
  if (!r) return "";
  const W = 120, H = 64, cx = 60, cy = 60, R = 54;
  const pt = (deg, rr) => [cx - Math.cos((deg * Math.PI) / 180) * rr, cy - Math.sin((deg * Math.PI) / 180) * rr];
  const mx = Math.max(1, ...r.hist);
  let wedges = "";
  r.hist.forEach((n, i) => {
    if (!n) return;
    const rr = 14 + (40 * n) / mx, [x0, y0] = pt(i * 10, rr), [x1, y1] = pt(i * 10 + 10, rr);
    wedges += `<path d="M${cx},${cy} L${x0.toFixed(1)},${y0.toFixed(1)} A${rr},${rr} 0 0 1 ${x1.toFixed(1)},${y1.toFixed(1)} Z" fill="${d.color}" fill-opacity=".55"/>`;
  });
  const [mx2, my2] = pt(r.bearing, R);
  return `<div class="trait"><h4>${t("Where it barks from")}</h4>
    <svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(t("Directions {name}'s barks came from", { name: d.name }))}">
      <path d="M${cx - R},${cy} A${R},${R} 0 0 1 ${cx + R},${cy}" fill="none" stroke="var(--faint)"/>${wedges}
      <line x1="${cx}" y1="${cy}" x2="${mx2.toFixed(1)}" y2="${my2.toFixed(1)}" stroke="var(--ink)" stroke-width="1.5"/></svg>
    <p class="small muted">${t("Usually about <strong>{deg}°</strong> ({spread}), {from}{confirmed}.", { deg: Math.round(r.bearing), spread: r.spread < 1 ? t("tightly grouped") : t("most within ±{deg}°", { deg: Math.round(r.spread) }),
      from: r.n === 1 ? t("from {n} bark with a clear direction", { n: r.n }) : t("from {n} barks with a clear direction", { n: r.n }), confirmed: r.labelled ? t(", {n} confirmed", { n: r.labelled }) : "" })}</p>
  </div>`;
}
function rhythmBlock(d) {
  const r = d.rhythm;
  if (!r) return "";
  const W = 120, H = 34, n = r.hist.length, mx = Math.max(1, ...r.hist), bw = W / n;
  const bars = r.hist.map((v, i) => `<rect x="${(i * bw + 1).toFixed(1)}" y="${(H - 10 - ((H - 12) * v) / mx).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${(((H - 12) * v) / mx).toFixed(1)}" fill="${d.color}" fill-opacity=".7"><title>${r.bins[i]}–${r.bins[i + 1]} s: ${v}</title></rect>`).join("");
  const style = r.singles >= 0.6 ? t("mostly single woofs") : r.burst >= 4 ? t("bursts of about {n}", { n: Math.round(r.burst) }) : t("short runs");
  const pause = r.pause_s < 1 ? `${Math.round(r.pause_s * 1000)} ms` : `${r.pause_s.toFixed(1)} s`;
  return `<div class="trait"><h4>${t("Rhythm")}</h4>
    <svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(t("How long {name} pauses between barks", { name: d.name }))}">${bars}<text x="0" y="${H - 1}" style="font-size:9px">0</text><text x="${W}" y="${H - 1}" text-anchor="end" style="font-size:9px">8 s</text></svg>
    <p class="small muted">${r.per_min ? t("Usually {pause} between barks, about {n} a minute while going; {style}.", { pause, n: Math.round(r.per_min), style }) : t("Usually {pause} between barks; {style}.", { pause, style })}</p>
  </div>`;
}

// ---- one dog in detail -------------------------------------------------------------------------
async function renderDog(id) {
  const days = S.dogDays || 90;
  let r;
  try { [r] = await Promise.all([api(`/api/dogs/${id}/detail?days=${days}`), loadDogs()]); }
  catch (e) { view.innerHTML = `<section><a href="#/dogs" class="small">${t("All dogs")}</a><div class="notice err">${esc(e.message)}</div></section>`; return; }
  if (route.name !== "dogs" || Number(route.arg) !== id) return;
  const d = r.dog, tot = r.totals, full = S.dogs[id] || d, v = r.voice;
  const homeTxt = [d.address, d.owner].filter(Boolean).join(" · ");
  view.innerHTML = `
    <section class="dog-head" style="--c:${d.color}">
      <a href="#/dogs" class="small">${t("All dogs")}</a>
      <div class="row spread">
        <h1><i class="dogdot"></i>${esc(d.name)}</h1>
        <span class="seg" role="radiogroup" aria-label="${t("Period")}">${[30, 90, 365].map((n) => `<button type="button" role="radio" data-days="${n}" aria-checked="${days === n}">${n === 365 ? t("Year") : t("{n} days", { n })}</button>`).join("")}</span>
      </div>
      <p class="sub">${[homeTxt || t("No household set"), d.breed || "", d.size ? ({ small: t("small (your setting)"), medium: t("medium (your setting)"), large: t("large (your setting)") }[d.size] || t("{size} (your setting)", { size: d.size })) : ""].filter(Boolean).map(esc).join(" · ")}</p>
      <dl class="facts">
        <div><dt>${days === 365 ? t("Barking, last year") : t("Barking, last {days} days", { days })}</dt><dd>${fmtDur(tot.recent_seconds)}</dd></div>
        <div><dt>${t("Barks in that time")}</dt><dd>${tot.recent_barks}</dd></div>
        <div><dt>${t("All barks")}</dt><dd>${tot.barks} <span class="small muted">${t("{n} labelled", { n: tot.labelled })}</span></dd></div>
        <div><dt>${t("First heard")}</dt><dd class="small">${tot.first_ts ? fmtDay(tot.first_ts) : "–"}</dd></div>
        <div><dt>${t("Last heard")}</dt><dd class="small">${tot.last_ts ? `${fmtDay(tot.last_ts)}, ${fmtTime(tot.last_ts)}` : "–"}</dd></div>
      </dl>
    </section>
    <section class="panel"><h2>${t("Timeline")}</h2>${dogDaily(r.daily, d.color)}<p class="small muted" style="margin:6px 0 0">${t("Minutes of barking per day (this dog's share of each clip).")}</p></section>
    <section class="grid2">
      <div class="panel"><h2>${t("Time of day")}</h2>${dogHours(r.hours, d.color)}<p class="small muted" style="margin:6px 0 0">${t("Barks by hour, over the period.")}</p></div>
      <div class="panel"><h2>${t("Density")}</h2>${dogWeek(r.week, d.color)}<p class="small muted" style="margin:6px 0 0">${t("Barks by weekday and hour. Darker means more.")}</p></div>
    </section>
    <section class="panel"><h2>${t("Voice")}</h2>
      ${v ? `<div class="dogtraits"><div class="solo-trait">${voiceBlock(full)}</div>
        ${histBlock(t("Pitch"), v.pitch, (x) => fmtHz(x), d.color)}${histBlock(t("Tone (brightness)"), v.tone, (x) => fmtHz(x), d.color)}${histBlock(t("Bark length"), v.length, (x) => `${x.toFixed(2)} s`, d.color)}</div>
        <p class="small muted">${v.confirmed ? t("From the {n} barks you labelled.", { n: v.from }) : t("From {n} automatically matched barks; label some to make this firmer.", { n: v.from })} ${t("Breed can't be told from sound reliably, so it's yours to fill in.")}</p>`
        : `<p class="small muted">${t("No barks with a voice measurement yet.")}</p>`}
      <h3>${t("Typical barks")}</h3>
      <div class="typical">${r.typical.length ? r.typical.map((b, i) => `
        <figure class="tbark" data-b="${b.bark_id}">
          <canvas class="tb-spec" width="300" height="64"></canvas><canvas class="tb-wave" height="44"></canvas>
          <figcaption><button type="button" class="btn sample" data-s="${i}">${t("▶ Play")}</button> <span class="small muted">${fmtDay(b.ts)} ${fmtTime(b.ts)} · ${t("{pct}% bark", { pct: Math.round(b.prob * 100) })}</span> <a class="small" href="#/clips/${b.episode_id}">${t("clip")}</a></figcaption>
        </figure>`).join("") : `<p class="small muted">${t("No recordings of this dog are left (clips are removed by the storage rules).")}</p>`}</div>
      <p class="small muted">${t("The barks closest to this dog's usual sound: spectrogram on top (low pitch at the bottom), waveform below, the bark itself between the marks.")}</p>
    </section>
    <section class="grid2">
      <div class="panel solo-trait"><h2>${t("Where it barks from")}</h2>${r.direction ? dirBlock({ ...full, direction: r.direction }) : `<p class="small muted">${t("No directions yet: they need two microphones (Settings → Microphone and detection).")}</p>`}</div>
      <div class="panel solo-trait"><h2>${t("Rhythm")}</h2>${r.rhythm ? rhythmBlock({ ...full, rhythm: r.rhythm }) : `<p class="small muted">${t("Not enough barks yet.")}</p>`}</div>
    </section>
    <section><h2>${t("Longest clips")}</h2>
      <div class="list">${r.longest.length ? r.longest.map((e) => `<a class="ep" href="#/clips/${e.id}"><span></span><span class="when">${fmtTime(e.start_ts)}<span class="day">${fmtDay(e.start_ts)}</span></span><span class="dur">${fmtDur(e.duration)}</span><span class="n">${t("{n} barks", { n: e.bark_count })}</span><span></span><span></span></a>`).join("") : `<div class="empty">${t("None in this period.")}</div>`}</div>
    </section>`;
  view.querySelectorAll("[data-days]").forEach((b) => b.onclick = () => { S.dogDays = Number(b.dataset.days); renderDog(id); });
  view.querySelectorAll(".tbark").forEach((fig, i) => {
    const b = r.typical[i];
    fig.querySelector(".sample").onclick = (e) => playSegment(e.currentTarget, b.episode_id, b.offset, b.duration);
    api(`/api/barks/${b.bark_id}/wave?width=300`).then((w) => drawBark(fig, w, d.color)).catch(() => {});
  });
}

function drawBark(fig, w, color) {
  const sc = fig.querySelector(".tb-spec"); paintSpec(sc, w.spec);
  const cv = fig.querySelector(".tb-wave"), dpr = window.devicePixelRatio || 1, W = cv.clientWidth || 300, H = cv.clientHeight || 44;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
  const n = w.min.length, x = (i) => (i / n) * W, y = (v) => H / 2 - v * (H / 2 - 2);
  g.fillStyle = cssVar("--faint"); g.fillRect((w.bark_start / w.seconds) * W, 0, ((w.bark_end - w.bark_start) / w.seconds) * W, H);
  g.fillStyle = color;
  for (let i = 0; i < n; i++) g.fillRect(x(i), y(w.max[i]), Math.max(1, W / n), Math.max(1, y(w.min[i]) - y(w.max[i])));
  g.fillStyle = cssVar("--ink");
  for (const tt of [w.bark_start, w.bark_end]) g.fillRect((tt / w.seconds) * W, 0, 1, H);
}
// hour labels on the charts: 12-hour with a/p in English, plain 24-hour in German
function hourTick(hr) {
  if (LANG === "de") return `${hr} h`;
  return hr === 0 ? "12a" : hr === 12 ? "12p" : hr > 12 ? hr - 12 + "p" : hr + "a";
}
function dogDaily(daily, color) {
  const W = 1000, H = 120, n = daily.length, mx = Math.max(60, ...daily.map((x) => x.seconds)), bw = W / n;
  let g = "";
  daily.forEach((x, i) => {
    const hh = ((H - 20) * x.seconds) / mx;
    g += `<rect x="${(i * bw + bw * 0.12).toFixed(1)}" y="${(H - 18 - hh).toFixed(1)}" width="${(bw * 0.76).toFixed(1)}" height="${Math.max(0, hh).toFixed(1)}" fill="${color}"><title>${t("{date}: {dur}, {n} barks", { date: prettyIso(x.date), dur: fmtDur(x.seconds), n: x.barks })}</title></rect>`;
  });
  const step = Math.ceil(n / 8);
  daily.forEach((x, i) => { if (i % step === 0) g += `<text x="${(i * bw).toFixed(1)}" y="${H - 4}">${new Date(x.date + "T12:00:00Z").toLocaleDateString(LOCALE, { month: "short", day: "numeric", timeZone: "UTC" })}</text>`; });
  g += `<text x="0" y="10">${t("top: {dur} a day", { dur: fmtDur(mx) })}</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${t("Barking per day")}">${g}</svg>`;
}
function dogHours(hours, color) {
  const W = 480, H = 120, mx = Math.max(1, ...hours), bw = W / 24;
  let g = "";
  hours.forEach((v, i) => {
    const hh = ((H - 20) * v) / mx;
    g += `<rect x="${(i * bw + 1).toFixed(1)}" y="${(H - 18 - hh).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${hh.toFixed(1)}" fill="${color}"><title>${t("{hour}: {n} barks", { hour: hourName(i), n: v })}</title></rect>`;
  });
  for (const hr of [0, 6, 12, 18]) g += `<text x="${hr * bw}" y="${H - 4}">${hourTick(hr)}</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${t("Barks by hour")}">${g}</svg>`;
}
function dogWeek(week, color) {
  const names = [t("Mon"), t("Tue"), t("Wed"), t("Thu"), t("Fri"), t("Sat"), t("Sun")], lx = 34, cw = 18, ch = 16, W = lx + 24 * cw, H = 7 * ch + 18;
  const mx = Math.max(1, ...week.flat());
  let g = "";
  week.forEach((row, r) => {
    g += `<text x="0" y="${r * ch + 12}">${names[r]}</text>`;
    row.forEach((v, c) => { g += `<rect x="${lx + c * cw}" y="${r * ch + 1}" width="${cw - 2}" height="${ch - 3}" rx="2" fill="${v ? color : "var(--faint)"}" fill-opacity="${v ? (0.15 + 0.85 * Math.sqrt(v / mx)).toFixed(2) : 1}"><title>${t("{day} {hour}: {n} barks", { day: names[r], hour: hourName(c), n: v })}</title></rect>`; });
  });
  for (const hr of [0, 6, 12, 18]) g += `<text x="${lx + hr * cw}" y="${H - 2}">${hourTick(hr)}</text>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${t("Barks by weekday and hour")}">${g}</svg>`;
}
function histBlock(title, h, fmt, color) {
  if (!h?.hist?.length) return "";
  const W = 200, H = 52, n = h.hist.length, mx = Math.max(1, ...h.hist), bw = W / n;
  const bars = h.hist.map((v, i) => `<rect x="${(i * bw + 1).toFixed(1)}" y="${(H - 12 - ((H - 14) * v) / mx).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${(((H - 14) * v) / mx).toFixed(1)}" fill="${color}" fill-opacity=".7"/>`).join("");
  return `<div class="trait"><h4>${title}</h4><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(t("{title} spread", { title }))}">${bars}<text x="0" y="${H - 1}" style="font-size:9px">${fmt(h.lo)}</text><text x="${W}" y="${H - 1}" text-anchor="end" style="font-size:9px">${fmt(h.hi)}</text></svg></div>`;
}

PAGES.dogs = renderDogs;
