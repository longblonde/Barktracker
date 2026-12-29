"""Time-window, Sundays-and-holidays and disturbed-night rules, plus the daytime/night split per day."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from barktracker import holidays as H
from barktracker import ordinance as O

BER = ZoneInfo("Europe/Berlin")
CLOCK = O.Clock("Europe/Berlin")
TH = {**O.THRESHOLDS, "quiet_start": "22:00", "quiet_end": "06:00", "max_pause_seconds": 30}


def ts(y, mo, d, h, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=BER).timestamp()


def ep(start, dur, barks=5):
    return {"id": 1, "start_ts": start, "end_ts": start + dur, "bark_count": barks, "subject_barks": barks}


def rule(typ, **params):
    p = {**O.RULE_TYPES[typ]["params"], **params}
    return {"id": typ, "type": typ, "label": typ, "enabled": True, "params": p}


def test_holidays_of_lower_saxony():
    assert H.easter(2026) == date(2026, 4, 5)
    h = H.holidays(2026)
    for d in (date(2026, 1, 1), date(2026, 4, 3), date(2026, 4, 6), date(2026, 5, 1), date(2026, 5, 14),
              date(2026, 5, 25), date(2026, 10, 3), date(2026, 10, 31), date(2026, 12, 25), date(2026, 12, 26)):
        assert d in h, d
    assert date(2026, 1, 6) not in h and date(2026, 11, 1) not in h       # Epiphany and All Saints: not here
    assert H.is_rest_day(date(2026, 12, 27)) and not H.is_rest_day(date(2026, 12, 28))   # a Sunday, a Monday


def test_time_window_rule_flags_barking_in_the_midday_rest():
    r = [rule("time_window", minutes=5, from_hour=13, to_hour=15, week_days=6)]
    monday = ts(2026, 12, 28, 13, 50)
    inc = O.build_incidents([ep(monday, 360)], TH, CLOCK, r)               # 6 min, all inside 13-15
    assert inc[0]["flags"] == ["time_window"]
    inc = O.build_incidents([ep(ts(2026, 12, 28, 14, 58), 360)], TH, CLOCK, r)   # 2 min inside the window
    assert inc[0]["flags"] == []
    inc = O.build_incidents([ep(ts(2026, 12, 27, 13, 50), 360)], TH, CLOCK, r)   # Sunday: not in Monday to Saturday
    assert inc[0]["flags"] == []


def test_time_window_can_run_past_midnight():
    r = [rule("time_window", minutes=2, from_hour=23, to_hour=1, week_days=7)]
    inc = O.build_incidents([ep(ts(2026, 12, 28, 23, 59), 180)], TH, CLOCK, r)
    assert inc[0]["flags"] == ["time_window"]


def test_rest_days_rule_counts_sundays_and_holidays_but_not_other_days():
    r = [rule("rest_days", minutes=1)]
    assert O.build_incidents([ep(ts(2026, 12, 27, 11), 90)], TH, CLOCK, r)[0]["flags"] == ["rest_days"]   # Sunday
    assert O.build_incidents([ep(ts(2026, 12, 26, 11), 90)], TH, CLOCK, r)[0]["flags"] == ["rest_days"]   # holiday
    assert O.build_incidents([ep(ts(2026, 12, 28, 11), 90)], TH, CLOCK, r)[0]["flags"] == []              # Monday
    # a Saturday night running into Sunday: only the minutes after midnight count
    assert O.build_incidents([ep(ts(2026, 12, 26 + 1, 0) - 30, 120)], TH, CLOCK, [rule("rest_days", minutes=1)])[0]["flags"] \
        == ["rest_days"]


def test_disturbed_nights_and_the_daytime_night_split_per_day():
    r = [rule("disturbed_night", minutes=1)]
    # evening of the 28th 22:05-22:06 (30 s) in two pieces, 23:30 20 s, after midnight on the 29th 02:00 40 s,
    # and 14:00 for 10 minutes by day
    eps = [ep(ts(2026, 12, 28, 22, 5), 30), ep(ts(2026, 12, 28, 23, 30), 20), ep(ts(2026, 12, 29, 2), 40),
           ep(ts(2026, 12, 28, 14), 600)]
    inc = O.build_incidents(eps, TH, CLOCK, r)
    days = O.flag_days(inc, TH, date(2026, 12, 27), date(2026, 12, 29), r, CLOCK)
    d28 = days["2026-12-28"]
    assert round(d28["night_seconds"]) == 90                      # the whole night that starts on the 28th
    assert "disturbed_night" in d28["flags"]
    assert round(d28["day_seconds"] + d28["quiet_seconds"]) == round(d28["seconds"])
    assert round(d28["day_seconds"]) == 600
    assert days["2026-12-27"]["night_seconds"] == 0 and "disturbed_night" not in days["2026-12-27"]["flags"]
    s = O._nights_summary([days[k] for k in sorted(days)], ["disturbed_night"])
    assert s["with_barking"] == 1 and s["disturbed"] == 1 and s["weeks"][0]["week_start"] == "2026-12-28"
    assert O._nights_summary([days[k] for k in sorted(days)], [])["disturbed"] is None


def test_rule_parameters_are_checked():
    with pytest.raises(ValueError):
        O.clean_rule({"type": "time_window", "params": {"from_hour": 25}}, set())
    with pytest.raises(ValueError):
        O.clean_rule({"type": "time_window", "params": {"week_days": 0}}, set())
    assert O.clean_rule({"type": "time_window", "params": {"to_hour": 24}}, set())["params"]["to_hour"] == 24


def test_new_rules_have_plain_descriptions():
    th = TH
    assert "13:00" in O.describe_rule(rule("time_window"), th) or "1:00 PM" in O.describe_rule(rule("time_window"), th)
    assert "holiday" in O.describe_rule(rule("rest_days"), th)
    assert "night" in O.describe_rule(rule("disturbed_night"), th)


def test_report_with_the_new_rules_in_english_and_german(tmp_path):
    import csv, io
    import numpy as np
    from barktracker import i18n
    from barktracker.storage import Store
    from barktracker.web import render_csv

    store = Store(tmp_path / "db.sqlite")

    def add(start, dur, barks):
        eid = store.create_episode(start, None, start - 2)
        feats = np.zeros(10, np.float32)
        for k in range(barks):
            store.add_bark(eid, start + k * dur / barks, 0.3, 0.9, -20, feats, None, None)
        store.finish_episode(eid, start + dur, barks, -20, 0.9, dur + 4)

    add(ts(2026, 12, 20, 23, 30), 90, 20)          # Sunday night, 1.5 minutes
    add(ts(2026, 12, 21, 13, 30), 400, 40)         # Monday, midday rest
    add(ts(2026, 12, 25, 10), 120, 30)             # Christmas Day (public holiday), by day
    o = O.get_ordinance(store)
    o["rules"] += [rule("time_window", minutes=5), rule("rest_days"), rule("disturbed_night")]
    for r in o["rules"][-3:]:
        r["id"] = r["type"]
    O.save_ordinance(store, {"rules": o["rules"]})
    try:
        for lang in ("en", "de"):
            i18n.set_language(lang)
            rep = O.build_report(store, "Europe/Berlin", date(2026, 12, 14), date(2026, 12, 27))
            # the Sunday night is a rest day too; Monday midday is in the time window; Christmas Day is a holiday
            assert [i["flags"] for i in rep["incidents"]] == [["rest_days"], ["time_window"], ["rest_days"]]
            n = rep["summary"]["nights"]
            assert n["with_barking"] == 1 and n["disturbed"] == 1 and n["list"][0]["date"] == "2026-12-20"
            assert round(rep["summary"]["quiet_seconds"] + rep["summary"]["day_seconds"]) == round(rep["summary"]["total_seconds"])
            head = list(csv.reader(io.StringIO(render_csv(rep, "daily")), delimiter=";" if lang == "de" else ","))[0]
            assert len(head) == 10
    finally:
        i18n.set_language("en")


def test_rule_titles_may_be_up_to_120_characters():
    title = "Nachtruhe " + "x" * 200
    r = O.clean_rule({"type": "quiet_hours", "label": title}, set())
    assert len(r["label"]) == 120 == O.RULE_LABEL_MAX
    assert O.clean_rule({"type": "quiet_hours", "label": "Nachtruhe 22–6 Uhr"}, set())["label"] == "Nachtruhe 22–6 Uhr"


def test_identical_notes_of_one_incident_are_printed_once():
    inc = O.build_incidents([{**ep(ts(2026, 12, 28, 20, 0) + 10 * k, 5), "id": k, "note": "Added from “I hear barking”."}
                             for k in range(4)] + [{**ep(ts(2026, 12, 28, 20, 1), 5), "id": 9, "note": "mail carrier"}],
                            TH, CLOCK)
    assert len(inc) == 1 and len(inc[0]["episodes"]) == 5
    out = O._incident_out({**inc[0], "number": 1, "day_flags": []}, CLOCK)
    assert out["notes"] == "Added from “I hear barking”.; mail carrier"


def test_more_provisions_are_saved_cleaned_and_reported(tmp_path):
    from fastapi.testclient import TestClient
    from barktracker.app import BarkApp
    from barktracker.config import Config
    from barktracker.web import create_app
    app = BarkApp(Config(data_dir=str(tmp_path), timezone="Europe/Berlin"), None, start_detector=False)
    c = TestClient(create_app(app))
    assert c.get("/api/ordinance").json()["ordinance"]["provisions"] == []
    body = {"provisions": [{"title": " OWiG § 117 Abs. 1 ", "text": "Ordnungswidrig handelt …\nzweite Zeile", "source_url": "https://example.org/x"},
                           {"title": "", "text": "", "source_url": ""}]}                  # an empty one is dropped
    got = c.put("/api/ordinance", json=body).json()["ordinance"]["provisions"]
    assert got == [{"title": "OWiG § 117 Abs. 1", "text": "Ordnungswidrig handelt …\nzweite Zeile", "source_url": "https://example.org/x"}]
    assert c.put("/api/ordinance", json={"provisions": "nope"}).status_code == 400
    rep = c.get("/api/report?from=2026-12-01&to=2026-12-02").json()
    assert rep["ordinance"]["provisions"][0]["title"] == "OWiG § 117 Abs. 1"
    c.put("/api/ordinance", json={"reset": True, "preset": "example"})           # loading a preset clears them
    assert c.get("/api/ordinance").json()["ordinance"]["provisions"] == []
    app.shutdown()
