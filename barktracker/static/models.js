"use strict";
// Sound models: choosing them in Settings, and comparing what they make of the same recording (Clips
// and Tuning captures). Scores of different models are on different scales, so every score is shown
// against its own model's line and the curves are drawn one strip per model, never on one axis.

const MODELS = { list: null };
async function loadModels(fresh = false) {
  if (!MODELS.list || fresh) { const r = await api("/api/models"); MODELS.list = r.models; MODELS.info = r; }
  return MODELS.info;
}
const modelOf = (id) => (MODELS.list || []).find((m) => m.id === id);
const modelName = (id) => modelOf(id)?.name || ({ yamnet: "YAMNet", heuristic: t("Basic detector") })[id] || id || "";
const thresholdKey = (id) => (!id || id === "yamnet" || id === "heuristic" ? "detection.bark_threshold" : `detection.threshold_${id}`);
const pct = (p) => p == null ? "–" : p > 0 && p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`;

// One model's score: the number, and in words (not just color) whether that counts as a bark.
function scoreCell(s, threshold) {
  if (!s || s.prob == null) return `<td class="num muted">–</td>`;
  const ok = s.prob >= threshold;
  return `<td class="num"><span class="mscore ${ok ? "yes" : "no"}" title="${esc(ok ? t("Counts as a bark: this model needs {pct}", { pct: pct(threshold) }) : t("Not enough: this model needs {pct}", { pct: pct(threshold) }))}"><b>${pct(s.prob)}</b> ${ok ? t("bark") : t("no")}</span></td>`;
}
const soundsLike = (s) => s && s.other && (s.other_score || 0) >= 0.2 ? `${esc(s.other.split(",")[0])} ${pct(s.other_score)}` : "";

function modelChips(chosen, attr) {
  return (MODELS.list || []).map((m) => `<button type="button" class="chip mchip" ${attr}="${m.id}" aria-pressed="${chosen.has(m.id)}" ${m.problem ? "disabled" : ""}
    title="${esc(m.problem || m.note)}">${esc(m.name)}</button>`).join("");
}
function usualModels(info) {
  const other = info.second || (info.in_use !== "yamnet" ? "yamnet" : "fmn06");
  return new Set([info.in_use, other].filter((id) => id === info.in_use || !modelOf(id)?.problem));
}

// Ask something with more than yes and no. Resolves to the chosen value, or null when closed.
function askChoice(title, text, choices) {
  return new Promise((done) => {
    const d = h(`<dialog class="ask"><h2>${esc(title)}</h2><p>${text}</p><div class="row">${choices.map((c, i) => `<button type="button" class="btn${c.primary ? " primary" : ""}" data-i="${i}">${esc(c.label)}</button>`).join("")}</div></dialog>`);
    let v = null;
    d.addEventListener("close", () => { d.remove(); done(v); });
    d.querySelectorAll("[data-i]").forEach((b) => b.onclick = () => { v = choices[Number(b.dataset.i)].value; d.close(); });
    document.body.append(d); d.showModal();
  });
}

// ---- Clips: compare models on one saved clip -----------------------------------------------------
// Opening a clip only shows the choice of models. Nothing is calculated until Compare is pressed.
function compareClip(box, id, clipLen, play) {
  if (!MODELS.info) { box.remove(); return; }
  const chosen = usualModels(MODELS.info);
  box.innerHTML = `<h3>${t("Compare models")}</h3>
    <p class="small muted" style="margin:0">${t("Choose models and press Compare to have them listen to this clip again. Nothing in the log changes.")}</p>
    <div class="row mpick">${modelChips(chosen, "data-m")}<button type="button" class="btn" data-go>${t("Compare")}</button></div>
    <div class="mresult" aria-live="polite"></div>`;
  const out = box.querySelector(".mresult");
  box.querySelectorAll("[data-m]").forEach((b) => b.onclick = () => {
    chosen.has(b.dataset.m) ? chosen.delete(b.dataset.m) : chosen.add(b.dataset.m);
    b.setAttribute("aria-pressed", chosen.has(b.dataset.m));
  });
  const btn = box.querySelector("[data-go]");
  btn.onclick = async () => {
    if (!chosen.size) { toast(t("Choose at least one model")); return; }
    btn.disabled = true;
    const ids = MODELS.list.map((m) => m.id).filter((m) => chosen.has(m));
    out.innerHTML = `<p class="small muted">${t("Listening to the clip again…")}</p>`;
    try { const r = await api(`/api/episodes/${id}/compare?models=${ids.join(",")}`); if (out.isConnected) drawComparison(out, r, ids, clipLen || r.seconds, play); }
    catch (e) { out.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; }
    btn.disabled = false;
  };
}

function drawComparison(out, r, ids, len, play) {
  const sounds = r.sounds;
  out.innerHTML = `
    <div class="mstrips">${ids.map((m) => `<div class="mstrip" data-strip="${m}"><canvas aria-hidden="true"></canvas>
      <span class="mlabel">${t("<strong>{name}</strong> counts {n}, best {best}, needs {need}", { name: esc(r.models[m].name), n: r.models[m].barks, best: pct(r.models[m].best), need: pct(r.models[m].threshold) })}${m === r.in_use ? ` · ${t("in use")}` : ""}</span></div>`).join("")}
      <div class="mcross" hidden></div></div>
    <p class="small muted mread">${t("Each strip shows one model's bark score over the clip; the dashed line is what that model needs. Point at a strip to read it, click to listen.")}</p>
    <div class="tablewrap"><table class="cand-table"><thead><tr><th>${t("At")}</th><th>${t("In the log")}</th>${ids.map((m) => `<th>${esc(r.models[m].name)}<br><span class="muted">${t("needs {pct}", { pct: pct(r.models[m].threshold) })}</span></th>`).join("")}<th>${t("Sounds most like")}</th></tr></thead>
      <tbody>${sounds.map((s, i) => {
        const verdicts = new Set(ids.map((m) => s.scores[m].ok));
        return `<tr class="${verdicts.size > 1 ? "differs" : ""}"><td><button type="button" class="linkish" data-play="${i}">${s.t.toFixed(1)} s</button></td>
          <td>${s.bark_id != null ? t("bark") : `<span class="muted">${t("no")}</span>`}</td>${ids.map((m) => scoreCell(s.scores[m], r.models[m].threshold)).join("")}
          <td class="small">${ids.map((m) => soundsLike(s.scores[m])).find(Boolean) || "–"}</td></tr>`;
      }).join("") || `<tr><td colspan="${ids.length + 3}" class="muted">${t("No sound rises above the background in this clip.")}</td></tr>`}</tbody></table></div>
    ${ids.length > 1 ? `<p class="small muted" style="margin:0">${t("Percentages of different models aren't on the same scale. Compare which side of its own line each one lands on; rows where they disagree are highlighted.")}</p>` : ""}`;
  out.querySelectorAll("[data-play]").forEach((b) => b.onclick = () => { const s = sounds[Number(b.dataset.play)]; play(s.t, s.end); });
  const strips = [...out.querySelectorAll(".mstrip")], wrap = out.querySelector(".mstrips"), cross = out.querySelector(".mcross"), read = out.querySelector(".mread"), hint = read.textContent;
  const paint = () => strips.forEach((el) => {
    const m = el.dataset.strip, c = r.curves[m], cv = el.querySelector("canvas"), W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (!W) return;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    const x = (i) => ((c.start + i * c.step) / len) * W, y = (p) => H - 2 - p * (H - 6), thr = r.models[m].threshold;
    const line = () => { g.beginPath(); c.values.forEach((p, i) => i ? g.lineTo(x(i), y(p)) : g.moveTo(x(i), y(p))); };
    g.save(); g.beginPath(); g.rect(0, 0, W, y(thr)); g.clip();           // filled where it's enough for this model
    line(); g.lineTo(x(c.values.length - 1), H); g.lineTo(x(0), H); g.closePath(); g.globalAlpha = 0.45; g.fillStyle = cssVar("--ok-bark"); g.fill(); g.restore();
    line(); g.lineWidth = 2; g.lineJoin = "round"; g.strokeStyle = cssVar("--ink"); g.stroke();
    if (c.values.length === 1) { g.beginPath(); g.arc(W / 2, y(c.values[0]), 4, 0, 7); g.fillStyle = cssVar("--ink"); g.fill(); }
    g.beginPath(); g.setLineDash([5, 4]); g.lineWidth = 1; g.strokeStyle = cssVar("--muted"); g.moveTo(0, y(thr)); g.lineTo(W, y(thr)); g.stroke();
  });
  paint();
  new ResizeObserver(paint).observe(wrap);
  const at = (ev) => { const b = wrap.getBoundingClientRect(); return Math.min(1, Math.max(0, (ev.clientX - b.left) / b.width)); };
  wrap.onpointermove = (ev) => {
    const f = at(ev), t = f * len;
    cross.hidden = false; cross.style.left = `${f * 100}%`;
    read.textContent = `${t.toFixed(1)} s: ` + ids.map((m) => { const c = r.curves[m], i = c.step ? Math.round((t - c.start) / c.step) : 0; return `${r.models[m].name} ${pct(c.values[Math.min(c.values.length - 1, Math.max(0, i))])}`; }).join(" · ");
  };
  wrap.onpointerleave = () => { cross.hidden = true; read.textContent = hint; };
  wrap.onclick = (ev) => play(at(ev) * len, null);
}

// ---- Settings: the sound model --------------------------------------------------------------------
function modelFields(v) {
  const opt = (id, cur, label, off = "") => `<option value="${id}" ${id === cur ? "selected" : ""} ${off ? "disabled" : ""}>${esc(label)}${off ? ` ${t("(not installed)")}` : ""}</option>`;
  const list = MODELS.list, info = MODELS.info;
  return `<h3>${t("Sound model")}</h3>
    <div class="grid3">
      <label>${t("Detect barks with")}<select name="detection.mode" id="modelPick">${opt("auto", v["detection.mode"], t("Automatic ({name})", { name: modelName(info.auto) }))}${list.map((m) => opt(m.id, v["detection.mode"], m.name, m.problem)).join("")}</select>
        <span class="help" id="modelNote"></span></label>
      <label>${t("Also listen with, to compare")}<select name="detection.second_model" id="secondPick">${opt("", v["detection.second_model"], t("Nothing"))}${list.map((m) => opt(m.id, v["detection.second_model"], m.name, m.problem)).join("")}</select>
        <span class="help">${t("Never changes what is counted. Barking only this model hears is saved under Captures on <a href=\"#/tune\">Detection and tuning</a>.")}</span></label>
    </div>
    <p class="small muted intro">${t("Bark confidence needed. Each model has its own line, because their scores aren't on the same scale.")}</p>
    <div class="grid3">${[["detection.bark_threshold", t("YAMNet and basic detector")], ...list.filter((m) => m.setting !== "detection.bark_threshold").map((m) => [m.setting, m.name])].map(([k, label]) => `
      <label>${esc(label)}<span class="unit"><input type="range" name="${k}" min="0.05" max="0.95" step="0.01" value="${v[k]}" oninput="this.nextElementSibling.textContent=Math.round(this.value*100)+'%'"><output>${Math.round(v[k] * 100)}%</output></span></label>`).join("")}
    </div>
    <h3>${t("Low cut")}</h3>
    <div class="grid3">
      ${fieldCheck("detection.highpass", t("Ignore low rumble when judging loudness"), v["detection.highpass"], t("Traffic, wind and machines hum below most barks and can hide them from the loudness trigger. Recordings and the sound model still get the full sound."))}
      ${fieldNum("detection.highpass_hz", t("Ignore sound below"), v["detection.highpass_hz"], { unit: "Hz", min: 40, max: 1000, help: t("200 Hz suits most dogs. Higher hides more noise but also deep barks; the background on Detection and tuning drops when it works.") })}
    </div>`;
}
function wireModelFields(f) {
  const pick = f.elements["detection.mode"], second = f.elements["detection.second_model"], hz = f.elements["detection.highpass_hz"], hp = f.elements["detection.highpass"];
  const sync = () => {
    const id = pick.value === "auto" ? MODELS.info.auto : pick.value;
    f.querySelector("#modelNote").textContent = modelOf(id)?.note || "";
    [...second.options].forEach((o) => { o.hidden = o.value === id; });
    if (second.value === id) second.value = "";
    hz.closest("label").classList.toggle("dim", !hp.checked);
  };
  pick.onchange = hp.onchange = sync; sync();
}
// After a switch: should the clips already saved be counted again?
async function offerRescan(before) {
  const info = await loadModels(true);
  if (info.in_use === before || !info.clips) return;
  const n = info.clips, name = modelName(info.in_use);
  const yes = await askChoice(t("Now listening with {name}", { name }),
    n === 1 ? t("You have {n} saved clip with audio, counted by an earlier model. Counting them again with {name} can change the number and times of barks in past days and reports. Your labels are kept either way.", { n, name: esc(name) })
      : t("You have {n} saved clips with audio, counted by an earlier model. Counting them again with {name} can change the number and times of barks in past days and reports. Your labels are kept either way.", { n, name: esc(name) }),
    [{ label: t("Leave them as they are"), value: false, primary: true }, { label: n === 1 ? t("Count it again") : t("Count all {n} again", { n }), value: true }]);
  if (!yes) return;
  try { const r = await api("/api/models/rescan", { method: "POST", body: {} }); toast(r.clips === 1 ? t("Counting {n} clip again in the background", { n: r.clips }) : t("Counting {n} clips again in the background", { n: r.clips })); }
  catch (e) { toast(e.message); }
}

// ---- Tuning: how the two models compare live -------------------------------------------------------
function tallyHtml(info) {
  if (!info.second) return "";
  const a = modelName(info.in_use), b = modelName(info.second), ty = info.tally;
  return `<section class="panel" id="tally"><h2>${t("{a} and {b} side by side", { a: esc(a), b: esc(b) })}</h2>
    ${ty && ty.sounds ? `<p class="small muted intro">${t("Sounds both models judged in the last {days} days. {a} decides what is counted.", { days: Math.round(ty.days), a: esc(a) })}</p>
    <dl class="facts"><div><dt>${t("Both heard a bark")}</dt><dd>${ty.both}</dd></div><div><dt>${t("Only {a}", { a: esc(a) })}</dt><dd>${ty.only_a}</dd></div>
      <div><dt>${t("Only {b}", { b: esc(b) })}</dt><dd>${ty.only_b}</dd></div><div><dt>${t("Neither")}</dt><dd>${ty.neither}</dd></div></dl>
    ${ty.only_b ? `<p class="small muted" style="margin:0">${t("What only {b} heard is under Captures to review, at most one a minute.", { b: esc(b) })}</p>` : ""}`
    : `<p class="small muted" style="margin:0">${t("No sounds judged yet. Counts appear here as soon as something is loud enough to be checked.")}</p>`}</section>`;
}
