"use strict";
// Translations: the English text in the code is the key, window.I18N.dict maps it to the chosen language
// (the server puts the dictionary into the page; see barktracker/i18n.py). A text without a translation
// shows in English. Placeholders are {name}: t("{n} clips", { n: 3 }).
// The two notes BarkTracker writes itself are stored in English; they are translated when shown.
function tNote(s) {
  if (!s || LANG === "en") return s;
  return s.replace(/Added from “I hear barking”\./g, () => t("Added from “I hear barking”."))
    .replace(/Only (.+?) heard a bark here, (.+?) didn't\./g, (m, a, b) => t("Only {a} heard a bark here, {b} didn't.", { a, b }));
}
const LANG = (window.I18N && window.I18N.lang) || "en";
const LOCALE = LANG === "de" ? "de-DE" : undefined;            // for toLocale*String; undefined = the browser's own
function t(text, vars) {
  let s = (window.I18N && window.I18N.dict && window.I18N.dict[text]) || text;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  return s;
}
