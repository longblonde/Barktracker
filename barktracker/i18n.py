"""Translations. The English text in the code is the key; locales/<lang>/*.json map it to another language.

    from .i18n import t
    t("Dog not found")                          -> "Hund nicht gefunden" (German), unchanged (English)
    t("{n} clips kept", n=3)                    -> placeholders in {braces}

A text without a translation falls back to the English original, so nothing breaks while a language is
incomplete. English is the default and needs no file. The same JSON files feed the dashboard (see
static/i18n.js): the server puts the active language's dictionary into the page.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

LOCALES = Path(__file__).resolve().parent / "locales"
LANGS = {"en": "English", "de": "Deutsch"}       # code -> name shown in Settings
DEFAULT = "en"

_lang = DEFAULT
_cache: dict[str, dict[str, str]] = {}


def load(lang: str) -> dict[str, str]:
    """Every translation of one language, merged from all of its files (cached)."""
    if lang not in _cache:
        merged: dict[str, str] = {}
        for f in sorted((LOCALES / lang).glob("*.json")) if (LOCALES / lang).is_dir() else []:
            merged.update(json.loads(f.read_text(encoding="utf-8")))
        _cache[lang] = merged
    return _cache[lang]


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in LANGS else DEFAULT


def language() -> str:
    return _lang


def note(text: str | None) -> str | None:
    """The notes BarkTracker writes itself are stored in English; translate them when they are shown."""
    if not text or _lang == DEFAULT:
        return text
    text = text.replace("Added from “I hear barking”.", t("Added from “I hear barking”."))
    return re.sub(r"Only (.+?) heard a bark here, (.+?) didn't\.",
                  lambda m: t("Only {a} heard a bark here, {b} didn't.", a=m.group(1), b=m.group(2)), text)


def t(text: str, **kw) -> str:
    out = load(_lang).get(text, text) if _lang != DEFAULT else text
    return out.format(**kw) if kw else out
