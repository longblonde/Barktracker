"use strict";
// Report: your local rules (ordinance text, quiet hours, the rules incidents are checked against)
// and the report options sit at the top; the printable report is rendered underneath.

// "How this was recorded": the person's own text (Your details), else the standard wording
function recordingDefault(clockOk) {
  return t("Sound was recorded continuously by a Raspberry Pi 4 with a USB microphone{device} at the preparer's home. Each loud sound was checked by an audio classification model trained to recognize dog barking, and barks less than {gap} seconds apart were grouped. Times come from the device clock{sync}. An audio clip was saved for each recorded episode and can be provided on request.", { device: S.status?.audio_device ? ` (${S.status.audio_device.split(":")[0]})` : "", gap: S.status?.settings?.episode_gap ?? 8, sync: clockOk === true ? t(", which is synchronized to internet time") : clockOk === false ? " " + t("(not confirmed synchronized at the time of this report)") : "" });
}
function recordingHtml(rp, clockOk) {
  const own = (rp && rp.recording || "").trim();
  return own ? `<p style="white-space:pre-line">${esc(own)}</p>` : `<p>${esc(recordingDefault(clockOk))}</p>`;
}
function reportQuery() {
  const r = S.report;
  const q = new URLSearchParams({ from: r.from, to: r.to });
  if (r.subject.startsWith("dog:")) q.set("dog", r.subject.slice(4));
  if (r.subject.startsWith("addr:")) q.set("address", r.subject.slice(5));
  if (r.flagged) q.set("flagged", "true");
  if (r.confirmed) q.set("confirmed", "true");
  return q.toString();
}

async function renderReport() {
  const today = isoToday();
  S.report = { subject: "all", from: shiftIso(today, -29), to: today, flagged: false, confirmed: false, ...(S.report || {}) };
  const R = S.report;
  let subj, rep, ord;
  try { [subj, rep, ord] = await Promise.all([api("/api/subjects"), api(`/api/report?${reportQuery()}`), api("/api/ordinance")]); }
  catch (e) { view.innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  if (route.name !== "report") return;
  RULE_LABELS = ord.labels;
  const opt = (v, label) => `<option value="${esc(v)}" ${R.subject === v ? "selected" : ""}>${esc(label)}</option>`;
  const placeholder = ord.ordinance.preset === "example";
  const q = reportQuery();
  view.innerHTML = `
    <section class="no-print">
      <h1>${t("Report")}</h1>
      <p class="sub" style="max-width:66ch">${t("A log of barking for one dog or one household, checked against your local rules, ready to print or download for a complaint.")}</p>
    </section>
    <section class="no-print">
      <details class="panel rulespanel" ${S.rulesOpen ? "open" : ""} id="rulesBox">
        <summary><h2>${t("Local rules")}</h2><span class="small muted">${placeholder ? t("Placeholder wording: set these up for where you live.") : esc(ord.ordinance.jurisdiction)} · ${t("quiet hours {start} to {end}", { start: clock12(ord.ordinance.thresholds.quiet_start), end: clock12(ord.ordinance.thresholds.quiet_end) })}${ord.ordinance.thresholds.weekend_quiet ? " " + t("(weekends differ)") : ""} · ${t("{n} rules", { n: ord.ordinance.rules.filter((r) => r.enabled).length })}</span></summary>
        <div id="ordForm"></div>
      </details>
    </section>
    <section class="panel no-print reportctl">
      <label>${t("Report on")}<select id="rSubj">
        ${opt("all", t("All barking"))}
        ${subj.dogs.length ? `<optgroup label="${esc(t("Dog"))}">${subj.dogs.map((d) => opt(`dog:${d.id}`, d.name + (d.address ? ` (${d.address})` : ""))).join("")}</optgroup>` : ""}
        ${subj.neighbors.length ? `<optgroup label="${esc(t("Household (all dogs at an address)"))}">${subj.neighbors.map((n) => opt(`addr:${n.address}`, n.address + (n.owner ? ` (${n.owner})` : ""))).join("")}</optgroup>` : ""}
      </select></label>
      <label>${t("From")}<input type="date" id="rFrom" value="${R.from}" max="${today}"></label>
      <label>${t("To")}<input type="date" id="rTo" value="${R.to}" max="${today}"></label>
      <div class="quick">
        <button class="btn" data-range="7">${t("Last 7 days")}</button><button class="btn" data-range="30">${t("Last 30 days")}</button><button class="btn" data-range="90">${t("Last 90 days")}</button>
      </div>
      <label class="check"><input type="checkbox" id="rFlag" ${R.flagged ? "checked" : ""}> ${t("Only incidents that meet a rule")}</label>
      <label class="check"><input type="checkbox" id="rConf" ${R.confirmed ? "checked" : ""} ${R.subject === "all" ? "disabled" : ""}> ${t("Only barks I've confirmed are this dog")}</label>
      <div class="actions">
        <button class="btn primary" id="rPrint">${t("Print or save as PDF")}</button>
        <span class="dl-group" role="group" aria-label="${esc(t("Download"))}">
          <span class="small muted">${t("Download")}</span>
          <a class="btn" href="/api/report.csv?${q}" title="${esc(t("One row per incident"))}">${t("Incidents (.csv)")}</a>
          <a class="btn" href="/api/report.csv?${q}&kind=daily" title="${esc(t("One row per day"))}">${t("Daily totals (.csv)")}</a>
          <a class="btn" href="/api/report/barks.csv?${q}" title="${esc(t("One row per bark: time, dog, how it was identified, direction"))}">${t("Every bark (.csv)")}</a>
          <a class="btn" href="/api/report/audio.zip?${q}" title="${esc(t("The recordings of every incident"))}">${t("Audio (.zip)")}</a>
          <a class="btn" href="/api/report/everything.zip?${q}" title="${esc(t("Recordings, every table, the rule text and the report data"))}">${t("Everything (.zip)")}</a>
        </span>
      </div>
      ${rep.reporter.name ? "" : `<p class="small muted" style="margin:0;grid-column:1/-1">${t("Add your name and contact details under Local rules → Your details so they print on the report.")}</p>`}
      ${R.subject !== "all" && rep.subject.kind === "dog" && !rep.subject.address ? `<p class="small muted" style="margin:0;grid-column:1/-1">${t("Add this dog's household on the {link} page so the owner and address print on the report.", { link: `<a href="#/dogs">${esc(t("Dogs"))}</a>` })}</p>` : ""}
    </section>
    ${reportDoc(rep)}`;
  drawOrdinance(ord);
  $("#rulesBox").addEventListener("toggle", (e) => { S.rulesOpen = e.target.open; });
  const set = (k, v) => { S.report[k] = v; renderReport(); };
  $("#rSubj").onchange = (e) => { S.report.confirmed = S.report.confirmed && e.target.value !== "all"; set("subject", e.target.value); };
  $("#rFrom").onchange = (e) => set("from", e.target.value);
  $("#rTo").onchange = (e) => set("to", e.target.value);
  $("#rFlag").onchange = (e) => set("flagged", e.target.checked);
  $("#rConf").onchange = (e) => set("confirmed", e.target.checked);
  view.querySelectorAll("[data-range]").forEach((b) => b.onclick = () => { S.report.to = today; set("from", shiftIso(today, -(Number(b.dataset.range) - 1))); });
  $("#rPrint").onclick = () => window.print();
}

// ---- local rules editor ------------------------------------------------------------------
// English keys; shown through t()
const PARAM_UNITS = { minutes: "min", window_hours: "hours", days: "days", window_days: "days", from_hour: "o'clock", to_hour: "o'clock", week_days: "days of the week" };
const PARAM_NAMES = { minutes: "At least", window_hours: "within", days: "At least", window_days: "within", from_hour: "from", to_hour: "to", week_days: "for the first" };

// the help line of a rule row: what it flags, plus the quiet hours or the longest break where they matter
function ruleHelp(rt, x, th) {
  const help = t(rt.help);
  if (x.type === "quiet_hours") {
    const q = { start: clock12(th.quiet_start), end: clock12(th.quiet_end) };
    return th.weekend_quiet
      ? t("{help}, between {start} and {end} (weekends {wstart} to {wend}).", { help, ...q, wstart: clock12(th.quiet_start_weekend), wend: clock12(th.quiet_end_weekend) })
      : t("{help}, between {start} and {end}.", { help, ...q });
  }
  if (x.type === "sustained") return t("{help}, no break over {s} s.", { help, s: th.max_pause_seconds });
  return `${help}.`;
}

function drawOrdinance(r) {
  const o = r.ordinance, th = o.thresholds, types = r.rule_types;
  const rules = o.rules.map((x) => ({ ...x, params: { ...x.params } }));
  const contacts = o.contacts.map((c) => ({ ...c }));
  const provs = (o.provisions || []).map((p) => ({ ...p }));
  const box = $("#ordForm");
  const ruleRow = (x, i) => {
    const rt = types[x.type];
    return `<div class="rule ${x.enabled ? "" : "off"}" data-i="${i}">
      <label class="check rule-on" title="${esc(t("Use this rule"))}"><input type="checkbox" data-k="enabled" ${x.enabled ? "checked" : ""}><span class="sr-only">${t("Use this rule")}</span></label>
      <input type="text" class="rule-name" data-k="label" value="${esc(x.label)}" aria-label="${esc(t("Rule name"))}" maxlength="120">
      <span class="rule-params">${Object.keys(rt.params).map((k) => `<label class="unit">${t(PARAM_NAMES[k])}<input type="number" min="0" step="1" data-p="${k}" value="${x.params[k]}">${t(PARAM_UNITS[k])}</label>`).join("")}</span>
      <span class="rule-scope small muted">${t(rt.scope === "day" ? "per day" : "per incident")}</span>
      <button type="button" class="btn icon" data-del aria-label="${esc(t("Remove {name}", { name: x.label }))}">×</button>
      <span class="rule-help small muted">${esc(ruleHelp(rt, x, th))}</span>
    </div>`;
  };
  const draw = () => {
    box.innerHTML = `
      <div class="ord-grid">
        <div class="form">
          <label class="inline">${t("Start from")} <select id="preset">${r.presets.map((p) => `<option value="${p.id}" ${p.id === o.preset ? "selected" : ""}>${esc(t(p.label))}</option>`).join("")}<option value="custom" ${r.presets.some((p) => p.id === o.preset) ? "" : "selected"}>${t("My own (custom)")}</option></select></label>
          <label>${t("Jurisdiction")}<input type="text" name="jurisdiction" value="${esc(o.jurisdiction)}" placeholder="City of Anytown, USA"></label>
          <label>${t("Code section")}<input type="text" name="code_section" value="${esc(o.code_section)}" placeholder="Municipal Code § 0-0-0, Animal Noise"></label>
          <label>${t("What the rule says, in plain words")}<textarea name="rule_text" rows="3">${esc(o.rule_text)}</textarea></label>
          <label>${t("Notes")}<textarea name="rule_note" rows="2">${esc(o.rule_note)}</textarea></label>
          <div class="two"><label>${t("Link to the code")}<input type="url" name="source_url" value="${esc(o.source_url)}" placeholder="https://"></label><label>${t("Penalty")}<input type="text" name="penalty" value="${esc(o.penalty)}"></label></div>
          <h3>${t("More provisions")}</h3>
          <p class="help" style="margin:-4px 0 0">${t("Further laws or ordinances the report cites after the one above, each with its wording and a link. Line breaks are kept.")}</p>
          <div class="provs-ed">${provs.map((p, i) => `<div class="prov" data-v="${i}"><div class="row spread"><input type="text" data-vk="title" value="${esc(p.title)}" placeholder="${esc(t("Law or ordinance, with section"))}" aria-label="${esc(t("Title"))}" maxlength="200"><button type="button" class="btn icon" data-vdel aria-label="${esc(t("Remove"))}">×</button></div><textarea data-vk="text" rows="4" placeholder="${esc(t("Wording of the provision"))}" aria-label="${esc(t("Wording"))}" maxlength="6000">${esc(p.text)}</textarea><input type="url" data-vk="source_url" value="${esc(p.source_url)}" placeholder="https://" aria-label="${esc(t("Link to the code"))}"></div>`).join("")}</div>
          <button type="button" class="btn" id="addProv">${t("+ Add a provision")}</button>
        </div>
        <div class="form">
          <h3>${t("Quiet hours")}</h3>
          <div class="grid3"><label>${t("Start")}<input type="time" name="quiet_start" value="${th.quiet_start}" required></label>
            <label>${t("End")}<input type="time" name="quiet_end" value="${th.quiet_end}" required></label>
            <label>${t("Breaks that end an incident")}<span class="unit"><input type="number" name="max_pause_seconds" value="${th.max_pause_seconds}" min="0" step="5">s</span></label></div>
          <label class="check"><input type="checkbox" name="weekend_quiet" ${th.weekend_quiet ? "checked" : ""}> ${t("Different quiet hours at weekends")}</label>
          <div class="grid3 wkq" ${th.weekend_quiet ? "" : "hidden"}><label>${t("Weekend start")}<input type="time" name="quiet_start_weekend" value="${th.quiet_start_weekend}"></label>
            <label>${t("Weekend end")}<input type="time" name="quiet_end_weekend" value="${th.quiet_end_weekend}"></label>
            <span class="help">${t("Overnight hours count as weekend on Friday and Saturday nights (named by the evening they start); daytime hours on Saturdays and Sundays.")}</span></div>
          <p class="help" style="margin:-4px 0 0">${t("Shown striped on the dashboard. An incident is barking with no break longer than the time on the right.")}</p>
          <h3>${t("Where to report")}</h3>
          <div class="contacts-ed">${contacts.map((c, i) => `<div class="contact" data-c="${i}"><input type="text" data-ck="name" value="${esc(c.name)}" placeholder="Anytown Animal Control" aria-label="${esc(t("Name"))}"><input type="text" data-ck="phone" value="${esc(c.phone)}" placeholder="555-555-0101 or a web address" aria-label="${esc(t("Phone or web address"))}"><button type="button" class="btn icon" data-cdel aria-label="${esc(t("Remove"))}">×</button></div>`).join("")}</div>
          <button type="button" class="btn" id="addContact">${t("+ Add a contact")}</button>
        </div>
      </div>
      <h3 class="rules-h">${t("Rules")} <span class="small muted">${t("Incidents and days that meet one are flagged on the dashboard and in reports. Most codes say “habitually or frequently” without numbers, so these are your documentation criteria, not legal limits.")}</span></h3>
      <div class="rules">${rules.map(ruleRow).join("") || `<p class="small muted">${t("No rules: reports will list barking without flagging anything.")}</p>`}</div>
      <div class="addrule">
        <button type="button" class="btn" id="addRule" aria-haspopup="true" aria-expanded="false">${t("+ Add rule")}</button>
        <div class="menu" id="ruleMenu" hidden role="menu">${Object.entries(types).map(([k, rt]) => `<button type="button" role="menuitem" data-type="${k}"><strong>${esc(t(rt.label))}</strong><span class="small muted">${esc(t(rt.help))} (${t(rt.scope === "day" ? "per day" : "per incident")})</span></button>`).join("")}</div>
      </div>
      <details class="reporter"><summary><h3>${t("Your details")}</h3> <span class="small muted">${t("printed on reports as the person submitting the log; stored only on this Pi")}</span></summary>
        <div class="two">${["name", "address", "phone", "email"].map((k) => `<label>${t({ name: "Name", address: "Address", phone: "Phone", email: "Email" }[k])}<input type="${k === "email" ? "email" : "text"}" name="reporter.${k}" value="${esc(r.reporter[k])}"></label>`).join("")}</div>
        <label class="wide">${t("How this was recorded")}<textarea name="reporter.recording" rows="4" placeholder="${esc(recordingDefault())}">${esc(r.reporter.recording || "")}</textarea>
          <span class="small muted">${t("Printed under “How this was recorded” on the report. Leave empty for the standard wording.")}</span></label>
      </details>
      <div class="row spread savebar">
        <span class="row"><button type="button" class="btn primary" id="saveOrd">${t("Save rules")}</button><span class="small muted" id="ordDirty"></span></span>
        <button type="button" class="btn" id="resetOrd">${t("Reset to the preset")}</button>
      </div>`;
    wire();
  };
  const dirty = () => { const d = $("#ordDirty"); if (d) d.textContent = t("Unsaved changes"); };
  const wire = () => {
    box.querySelectorAll(".rule").forEach((el) => {
      const x = rules[Number(el.dataset.i)];
      el.querySelector('[data-k="enabled"]').onchange = (e) => { x.enabled = e.target.checked; el.classList.toggle("off", !x.enabled); dirty(); };
      el.querySelector('[data-k="label"]').oninput = (e) => { x.label = e.target.value; dirty(); };
      el.querySelectorAll("[data-p]").forEach((inp) => inp.oninput = () => { x.params[inp.dataset.p] = Number(inp.value); dirty(); });
      el.querySelector("[data-del]").onclick = () => { rules.splice(Number(el.dataset.i), 1); draw(); dirty(); };
    });
    box.querySelectorAll(".contact").forEach((el) => {
      const c = contacts[Number(el.dataset.c)];
      el.querySelectorAll("[data-ck]").forEach((inp) => inp.oninput = () => { c[inp.dataset.ck] = inp.value; dirty(); });
      el.querySelector("[data-cdel]").onclick = () => { contacts.splice(Number(el.dataset.c), 1); keep(); draw(); dirty(); };
    });
    box.querySelectorAll("input[name], textarea[name]").forEach((i) => i.addEventListener("input", dirty));
    box.querySelectorAll(".prov").forEach((el) => {
      const p = provs[Number(el.dataset.v)];
      el.querySelectorAll("[data-vk]").forEach((inp) => inp.oninput = () => { p[inp.dataset.vk] = inp.value; dirty(); });
      el.querySelector("[data-vdel]").onclick = () => { provs.splice(Number(el.dataset.v), 1); keep(); draw(); dirty(); };
    });
    $("#addProv").onclick = () => { keep(); provs.push({ title: "", text: "", source_url: "" }); draw(); dirty(); box.querySelector(".prov:last-child input")?.focus(); };
    const wk = box.querySelector('[name="weekend_quiet"]');
    if (wk) wk.onchange = () => { box.querySelector(".wkq").hidden = !wk.checked; dirty(); };
    $("#addContact").onclick = () => { keep(); contacts.push({ name: "", phone: "" }); draw(); dirty(); box.querySelector(".contact:last-child input")?.focus(); };
    const menu = $("#ruleMenu"), add = $("#addRule");
    add.onclick = () => { menu.hidden = !menu.hidden; add.setAttribute("aria-expanded", String(!menu.hidden)); };
    menu.querySelectorAll("[data-type]").forEach((b) => b.onclick = () => {
      const rt = types[b.dataset.type];
      keep(); rules.push({ type: b.dataset.type, label: t(rt.label), enabled: true, params: { ...rt.params } });
      draw(); dirty();
      box.querySelector(".rule:last-child .rule-name")?.focus();
    });
    $("#preset").onchange = async (e) => {
      const p = e.target.value; if (p === "custom") return;
      const label = t(r.presets.find((x) => x.id === p)?.label || p);
      if (!confirm(t("Load the {label} wording, rules and contacts? Your details are kept.", { label }))) { e.target.value = o.preset; return; }
      await api("/api/ordinance", { method: "PUT", body: { reset: true, preset: p } });
      toast(t("Loaded {label}", { label })); renderReport();
    };
    $("#resetOrd").onclick = async () => {
      const p = $("#preset").value === "custom" ? "example" : $("#preset").value;
      if (!confirm(t("Replace the wording, quiet hours, rules and contacts with the preset? Your details are kept."))) return;
      await api("/api/ordinance", { method: "PUT", body: { reset: true, preset: p } }); toast(t("Reset to the preset")); renderReport();
    };
    $("#saveOrd").onclick = save;
  };
  // carry typed-in text across redraws (adding a rule or contact redraws the form)
  const keep = () => {
    box.querySelectorAll("input[name], textarea[name]").forEach((i) => {
      if (i.name.startsWith("reporter.")) r.reporter[i.name.slice(9)] = i.value;
      else if (i.type === "checkbox") th[i.name] = i.checked;
      else if (i.name in th) th[i.name] = i.name === "max_pause_seconds" ? Number(i.value) : i.value;
      else o[i.name] = i.value;
    });
  };
  async function save() {
    keep();
    const body = { rules, contacts: contacts.filter((c) => c.name.trim() || c.phone.trim()),
                   provisions: provs.filter((p) => p.title.trim() || p.text.trim() || p.source_url.trim()),
                   thresholds: { quiet_start: th.quiet_start, quiet_end: th.quiet_end, max_pause_seconds: th.max_pause_seconds,
                                 weekend_quiet: !!th.weekend_quiet, quiet_start_weekend: th.quiet_start_weekend, quiet_end_weekend: th.quiet_end_weekend } };
    for (const k of ["jurisdiction", "code_section", "rule_text", "rule_note", "source_url", "penalty"]) body[k] = o[k];
    const pv = $("#preset").value, base = r.presets.find((p) => p.id === pv);
    body.preset = pv === "custom" || ["jurisdiction", "code_section", "rule_text"].some((k) => body[k] !== r.ordinance[k]) ? "custom" : pv;
    if (!base && pv !== "custom") body.preset = "custom";
    try {
      await Promise.all([api("/api/ordinance", { method: "PUT", body }), api("/api/reporter", { method: "PUT", body: r.reporter })]);
      toast(t("Rules saved")); S.rulesOpen = true; renderReport();
    } catch (e) { toast(e.message); }
  }
  draw();
}

// The line above the rules table: on how many days barking was recorded, between which first and last day
function summaryLead(activeDays) {
  const date = (iso) => LANG === "de" ? new Date(iso + "T12:00:00Z").toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" }) : longDate(iso);
  const first = activeDays[0].date, last = activeDays[activeDays.length - 1].date;
  const span = Math.round((new Date(last + "T12:00:00Z") - new Date(first + "T12:00:00Z")) / 86400000) + 1;   // first to last day, both counted
  return first === last
    ? t("Barking was recorded on <strong>1 day</strong>, {first}. The following stood out:", { first: date(first) })
    : t("Barking was recorded on <strong>{days} of {span} days</strong> in the period from {first} to {last}. The following stood out:", { days: activeDays.length, span, first: date(first), last: date(last) });
}
function reportDoc(rep) {
  const o = rep.ordinance, sm = rep.summary, sub = rep.subject, rp = rep.reporter;
  const subjectLine = sub.kind === "all" ? t("All dogs heard at the recording location")
    : sub.kind === "dog" ? [sub.title, sub.owner && t("owned by {owner}", { owner: sub.owner }), sub.address].filter(Boolean).join(", ")
    : t("Dogs kept at {address}", { address: sub.title }) + (sub.owner ? ` (${sub.owner})` : "");
  const dogsLine = sub.dogs?.length ? sub.dogs.map((d) => d.name + (d.description ? ` (${d.description})` : "")).join("; ") : "";
  const flagTxt = (fl) => fl.map((f) => rep.flag_labels[f] || f).join(", ");
  const activeDays = rep.days.filter((d) => d.incidents);
  const generated = new Date(rep.generated_ts * 1000).toLocaleString(LOCALE, { dateStyle: "long", timeStyle: "short", ...timeOpts() });
  const clockOk = S.status?.clock?.ntp_synced;
  const nights = sm.nights || { with_barking: 0, list: [], weeks: [], disturbed: null };
  const th = o.thresholds;
  return `
  <article class="doc">
    <header class="doc-head">
      <h1>${t("Barking complaint log")}</h1>
      <dl class="doc-meta">
        <div><dt>${t("Subject")}</dt><dd>${esc(subjectLine)}${dogsLine && sub.kind !== "dog" ? `<br><span class="muted">${esc(dogsLine)}</span>` : sub.dogs?.[0]?.description ? `<br><span class="muted">${esc(sub.dogs[0].description)}</span>` : ""}</dd></div>
        <div><dt>${t("Period")}</dt><dd>${t("{from} to {to}", { from: longDate(rep.period.from), to: longDate(rep.period.to) })}</dd></div>
        <div><dt>${t("Prepared by")}</dt><dd>${rp.name ? esc([rp.name, rp.address].filter(Boolean).join(", ")) + (rp.phone || rp.email ? `<br>${esc([rp.phone, rp.email].filter(Boolean).join(", "))}` : "") : `<span class="blank">${t("Name and address")}</span>`}</dd></div>
        <div><dt>${t("Generated")}</dt><dd>${esc(generated)} (${esc(t("times in {tz}", { tz: rep.timezone }))})</dd></div>
      </dl>
    </header>

    <section class="doc-sec">
      <h2>${(o.provisions || []).length ? t("Ordinances") : t("Ordinance")}</h2>
      <p><strong>${esc(o.code_section)}</strong>, ${esc(o.jurisdiction)}</p>
      <p style="white-space:pre-line">${esc(o.rule_text)}</p>
      ${o.rule_note ? `<p class="muted">${esc(o.rule_note)}</p>` : ""}
      ${o.source_url ? `<p class="small muted">${esc(t("Source: {url}", { url: o.source_url }))}</p>` : ""}
      ${(o.provisions || []).map((p) => `<p class="prov-doc"><strong>${esc(p.title)}</strong></p>${p.text ? `<p style="white-space:pre-line">${esc(p.text)}</p>` : ""}${p.source_url ? `<p class="small muted">${esc(t("Source: {url}", { url: p.source_url }))}</p>` : ""}`).join("")}
    </section>

    <section class="doc-sec">
      <h2>${t("Summary")}</h2>
      ${sm.incidents ? `<p class="lead">${summaryLead(activeDays)}</p>`
        : `<p class="lead">${rep.flagged_only ? t("No barking meeting the criteria was recorded for this subject in the period.") : t("No barking was recorded for this subject in the period.")}</p>`}
      <table class="crit">
        <thead><tr><th>${t("Rule")}</th><th>${t("Definition used")}</th><th class="num">${t("Incidents")}</th><th class="num">${t("Days")}</th></tr></thead>
        <tbody>${Object.entries(rep.criteria).map(([k, v]) => `<tr><td>${esc(rep.flag_labels[k])}</td><td>${esc(v)}</td><td class="num">${k in sm.flag_counts ? sm.flag_counts[k] : "–"}</td><td class="num">${k in sm.flag_counts ? new Set(rep.incidents.filter((i) => i.flags.includes(k)).map((i) => i.date)).size : sm.days_flagged[k]}</td></tr>`).join("")}</tbody>
      </table>
    </section>

    ${activeDays.length ? `<section class="doc-sec">
      <h2>${t("Daily totals")}</h2>
      <table><thead><tr><th>${t("Date")}</th><th class="num">${t("Incidents")}</th><th class="num">${t("Total time")}</th>${sub.kind !== "all" ? `<th class="num">${t("Barks")}</th>` : ""}<th class="num">${t("Daytime")}</th><th class="num">${t("Quiet hours")}</th><th>${t("Criteria met")}</th></tr></thead>
      <tbody>${activeDays.map((d) => `<tr><td class="nw">${longDate(d.date)}</td><td class="num">${d.incidents}</td><td class="num">${fmtClock(d.seconds)}</td>${sub.kind !== "all" ? `<td class="num">${d.barks}</td>` : ""}<td class="num">${d.day_seconds ? fmtClock(d.day_seconds) : "–"}</td><td class="num">${d.quiet_seconds ? fmtClock(d.quiet_seconds) : "–"}</td><td>${esc(flagTxt([...new Set([...d.flags, ...rep.incidents.filter((i) => i.date === d.date).flatMap((i) => i.flags)])]))}</td></tr>`).join("")}</tbody>
      <tfoot><tr><th>${t("Total")}</th><th class="num">${activeDays.reduce((a, d) => a + d.incidents, 0)}</th><th class="num">${fmtClock(activeDays.reduce((a, d) => a + d.seconds, 0))}</th>${sub.kind !== "all" ? `<th class="num">${activeDays.reduce((a, d) => a + d.barks, 0)}</th>` : ""}<th class="num">${fmtClock(activeDays.reduce((a, d) => a + d.day_seconds, 0))}</th><th class="num">${fmtClock(activeDays.reduce((a, d) => a + d.quiet_seconds, 0))}</th><th></th></tr></tfoot></table>
      <p class="small muted">${t("Daytime is barking outside the quiet hours; quiet hours are {start} to {end}. Total time is the two added together.", { start: clock12(th.quiet_start), end: clock12(th.quiet_end) })}</p>
    </section>` : ""}

    ${nights.with_barking ? `<section class="doc-sec">
      <h2>${t("Nights")}</h2>
      <p>${nights.disturbed == null ? t("Barking was recorded in {n} nights during the quiet hours.", { n: nights.with_barking })
        : t("Barking was recorded in {n} nights during the quiet hours, {m} of them met a “Disturbed night” rule.", { n: nights.with_barking, m: nights.disturbed })} <span class="muted">${t("A night belongs to the evening it starts.")}</span></p>
      <table><thead><tr><th>${t("Night starting")}</th><th class="num">${t("Barking during the night")}</th>${nights.disturbed == null ? "" : `<th>${t("Disturbed")}</th>`}</tr></thead>
      <tbody>${nights.list.map((n) => `<tr><td class="nw">${longDate(n.date)}</td><td class="num">${fmtClock(n.seconds)}</td>${nights.disturbed == null ? "" : `<td>${n.disturbed ? t("yes") : "–"}</td>`}</tr>`).join("")}</tbody></table>
      ${nights.weeks.length > 1 ? `<table><thead><tr><th>${t("Week starting")}</th><th class="num">${t("Nights with barking")}</th>${nights.disturbed == null ? "" : `<th class="num">${t("Disturbed nights")}</th>`}<th class="num">${t("Barking during the night")}</th></tr></thead>
      <tbody>${nights.weeks.map((w) => `<tr><td class="nw">${longDate(w.week_start)}</td><td class="num">${w.nights}</td>${nights.disturbed == null ? "" : `<td class="num">${w.disturbed}</td>`}<td class="num">${fmtClock(w.seconds)}</td></tr>`).join("")}</tbody></table>` : ""}
    </section>` : ""}

    ${rep.incidents.length ? `<section class="doc-sec">
      <h2>${t("Incident log")}</h2>
      <table class="log"><thead><tr><th class="num">#</th><th>${t("Date")}</th><th>${t("Start")}</th><th>${t("End")}</th><th class="num">${t("Length")}</th><th class="num">${t("Barks")}</th>${sub.kind === "all" ? `<th>${t("Dogs heard")}</th>` : `<th>${t("Identified")}</th>`}<th>${t("Criteria met")}</th><th>${t("Notes")}</th></tr></thead>
      <tbody>${rep.incidents.map((i) => `<tr class="${i.flags.length ? "hit" : ""}"><td class="num">${i.number}</td><td class="nw">${shortDate(i.date)}</td><td class="nw">${esc(i.start)}</td><td class="nw">${esc(i.end)}</td><td class="num">${fmtClock(i.duration)}</td><td class="num">${sub.kind === "all" ? i.barks : i.subject_barks}</td><td>${sub.kind === "all" ? esc(Object.entries(i.dogs).map(([k, v]) => `${k} ×${v}`).join(", ")) : ({ confirmed: t("Confirmed"), automatic: t("Automatic"), mixed: t("Partly confirmed") }[i.identified] || "")}</td><td>${esc(flagTxt(i.flags))}</td><td>${esc(i.notes)}</td></tr>`).join("")}</tbody></table>
      <p class="small muted">${t("An incident is continuous barking with no break longer than {s} seconds.", { s: o.thresholds.max_pause_seconds })} ${sub.kind !== "all" ? t("“Confirmed” means a person listened to the recording and identified the dog; “Automatic” means it was matched by voice to barks that were confirmed earlier.") : ""}</p>
    </section>` : ""}

    <section class="doc-sec">
      <h2>${t("How this was recorded")}</h2>
      ${recordingHtml(rp, clockOk)}
    </section>

    ${o.contacts?.length ? `<section class="doc-sec"><h2>${t("Where to report")}</h2><ul class="contacts">${o.contacts.map((c) => `<li>${esc(c.name)}${c.phone ? `: ${esc(c.phone)}` : ""}</li>`).join("")}</ul></section>` : ""}

    <section class="doc-sec sign">
      <p>${t("I declare that this log was produced from recordings made at my residence and is accurate to the best of my knowledge.")}</p>
      <div class="sigline"><span>${t("Signature")}</span><span>${t("Date")}</span></div>
    </section>
  </article>`;
}
PAGES.report = renderReport;
