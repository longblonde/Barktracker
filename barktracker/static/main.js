"use strict";
// Start-up: runs last, after every page file has registered itself.

// The fixed texts in index.html are English; in another language they are swapped here.
function translateShell() {
  if (LANG === "en") return;
  const nav = { dashboard: t("Dashboard"), clips: t("Clips"), report: t("Report"), dogs: t("Dogs"), tune: t("Tuning"), settings: t("Settings") };
  for (const [k, text] of Object.entries(nav)) { const a = $(`[data-nav="${k}"]`); if (a) a.textContent = text; }
  $(".brand")?.setAttribute("aria-label", t("BarkTracker home"));
  $("#beat")?.setAttribute("aria-label", t("Live listening status"));
  $("#beatFrame")?.setAttribute("aria-label", t("Open full-screen live view"));
  const title = $("#beatTitle"); if (title) title.textContent = t("Connecting…");
}
translateShell();
Beat.start();
Theme.load();
pollStatus().finally(navigate);
setInterval(pollStatus, 2000);
