"""Translations: fallback, placeholders, the JSON files, and the dictionary the page gets."""
import json
import re

import pytest

from barktracker import i18n
from barktracker.i18n import t


@pytest.fixture(autouse=True)
def _english_again():
    yield
    i18n.set_language("en")


def test_english_is_the_text_itself():
    i18n.set_language("en")
    assert t("Choose a dog") == "Choose a dog"
    assert t("Barks by {name}", name="Rex") == "Barks by Rex"


def test_missing_translation_falls_back_to_english():
    i18n.set_language("de")
    assert t("This sentence has no translation {x}", x=1) == "This sentence has no translation 1"


def test_german_translation_and_placeholders():
    i18n.set_language("de")
    assert t("Choose a dog") == "Einen Hund wählen"
    assert t("Barks by {name}", name="Rex") == "Bellen von Rex"


def test_unknown_language_is_english():
    i18n.set_language("xx")
    assert i18n.language() == "en"


def test_locale_files_are_valid_flat_and_keep_placeholders():
    files = sorted((i18n.LOCALES / "de").glob("*.json"))
    assert files
    ph = re.compile(r"\{(\w+)\}")
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f
        for k, v in data.items():
            assert isinstance(k, str) and isinstance(v, str), (f.name, k)
            assert set(ph.findall(k)) == set(ph.findall(v)), (f.name, k)


def test_index_embeds_the_dictionary(tmp_path):
    from fastapi.testclient import TestClient
    from barktracker.app import BarkApp
    from barktracker.config import Config
    from barktracker.web import create_app
    cfg = Config(data_dir=str(tmp_path))
    app = BarkApp(cfg, None, start_detector=False)
    try:
        c = TestClient(create_app(app))
        assert '"lang": "en"' in c.get("/").text
        cfg.ui.language = "de"
        html = c.get("/").text
        assert "window.I18N" in html
        assert '"lang": "de"' in html
        assert '<html lang="de">' in html
        assert "Einen Hund wählen" in html
    finally:
        app.shutdown()


def test_notes_written_by_barktracker_are_translated_when_shown():
    i18n.set_language("de")
    assert i18n.note("Added from “I hear barking”.") == "Hinzugefügt über „Ich höre Bellen“."
    assert i18n.note("Only YAMNet heard a bark here, fmn06 didn't.") == "Nur YAMNet hörte hier Bellen, fmn06 nicht."
    assert i18n.note("mail carrier") == "mail carrier"         # your own notes stay as written
    assert i18n.note(None) is None
