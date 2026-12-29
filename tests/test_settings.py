import pytest
import time

import numpy as np
from fastapi.testclient import TestClient

from barktracker import synth
from barktracker.app import BarkApp
from barktracker.classifier import HeuristicClassifier
from barktracker.config import Config
from barktracker.detector import BarkDetector
from barktracker.web import create_app


def make(tmp_path):
    cfg = Config(data_dir=str(tmp_path))
    app = BarkApp(cfg, None, start_detector=False)
    return cfg, app, TestClient(create_app(app))


def test_settings_apply_live_and_persist(tmp_path):
    cfg, app, c = make(tmp_path)
    s = c.get("/api/settings").json()
    assert s["values"]["detection.bark_threshold"] == 0.35
    assert s["disk"]["total_mb"] > 0 and "clips_mb" in s["disk"]
    r = c.put("/api/settings", json={"values": {"detection.bark_threshold": 0.6,
                                                 "clips.max_disk_mb": 40960,
                                                 "detection.min_episode_barks": "2"}})
    assert r.status_code == 200
    assert cfg.detection.bark_threshold == 0.6           # live config object updated
    assert cfg.detection.min_episode_barks == 2
    assert set(r.json()["overridden"]) == {"detection.bark_threshold", "clips.max_disk_mb",
                                           "detection.min_episode_barks"}
    # out of range is rejected and changes nothing
    bad = c.put("/api/settings", json={"values": {"detection.bark_threshold": 3, "clips.retention_days": 5}})
    assert bad.status_code == 400 and cfg.clips.retention_days == 60
    assert c.put("/api/settings", json={"values": {"web.password": "x"}}).status_code == 400
    app.shutdown()

    # survives a restart
    cfg2 = Config(data_dir=str(tmp_path))
    app2 = BarkApp(cfg2, None, start_detector=False)
    assert cfg2.detection.bark_threshold == 0.6 and cfg2.clips.max_disk_mb == 40960
    c2 = TestClient(create_app(app2))
    c2.put("/api/settings", json={"reset": True})
    assert cfg2.detection.bark_threshold == 0.35
    assert c2.get("/api/settings").json()["overridden"] == []
    app2.shutdown()


def test_live_state_follows_detector(tmp_path):
    cfg, app, c = make(tmp_path)
    assert c.get("/api/live").json()["state"] == "off"
    det = BarkDetector(cfg, HeuristicClassifier(), app.store)
    app.detector = det
    det.feed(np.zeros(16000, np.float32) + 1e-4, time.time() - 10)
    assert c.get("/api/live").json()["state"] == "idle"
    x = synth.scene(synth.bout(0.5, "Big dog", 3), 3.0, seed=1)
    det.feed(x, time.time() - 3)
    live = c.get("/api/live").json()
    assert live["state"] == "barking" and live["mode"] == "bark" and live["barks"] >= 2
    assert len(live["bands"]) == 20
    # bars rise with a bark and fall back in quiet
    from barktracker import features as F
    b = synth.bark(rng=np.random.default_rng(0)) * 0.5
    peak = F.eq_bands(b[np.argmax(np.abs(b)) - 400:][:800])
    assert peak.max() > 0.6 and F.eq_bands(np.zeros(800, np.float32)).max() == 0
    app.shutdown()


def test_media_folders(tmp_path):
    cfg, app, c = make(tmp_path)
    m = c.get("/api/media").json()
    assert [m[k][0]["name"] for k in ("quiet", "active", "bark")] == ["nap.svg", "sit.svg", "stand.svg"]
    assert not m["quiet"][0]["own"]                       # built-in drawings until you add your own
    assert c.get(m["bark"][0]["url"]).status_code == 200
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    r = c.put("/api/media/bark/my dog.png", content=png).json()
    assert [i["name"] for i in r["bark"]] == ["my dog.png"] and r["bark"][0]["own"]
    assert c.get("/media/bark/my dog.png").content == png
    assert c.put("/api/media/bark/evil.exe", content=b"x").status_code == 400
    assert c.put("/api/media/other/a.png", content=png).status_code == 404
    assert c.get("/media/bark/..%2F..%2Fbarktracker.db").status_code == 404
    r = c.delete("/api/media/bark/my dog.png").json()
    assert not r["bark"][0]["own"]
    # pictures in the older idle/ folder still count as nap pictures
    (cfg.media_path / "idle").mkdir(parents=True)
    (cfg.media_path / "idle" / "old.png").write_bytes(png)
    q = c.get("/api/media").json()["quiet"]
    assert q[0]["name"] == "old.png" and c.get(q[0]["url"]).status_code == 200
    app.shutdown()


def test_mode_nap_sit_bark(tmp_path):
    from types import SimpleNamespace
    from barktracker.live import LiveMode, SETTLE_SECONDS
    cfg = Config(data_dir=str(tmp_path), timezone="America/Chicago")
    app = BarkApp(cfg, None, start_detector=False)
    lm = LiveMode(cfg, app.store)
    det = SimpleNamespace(ep=None, last_bark_wall=0, stats={"barks": 0}, prev_level=-60, floor=-60,
                          eq=np.zeros(20), history=[(0, -60.0, -60.0)] * 20)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    night = datetime(2026, 10, 25, 23, 30, tzinfo=ZoneInfo("America/Chicago")).timestamp()
    day = datetime(2026, 10, 25, 14, 0, tzinfo=ZoneInfo("America/Chicago")).timestamp()
    assert lm.snapshot(det, now=night)["mode"] == "nap"          # quiet hours, calm
    det.history = [(0, -40.0, -60.0)] * 20                        # medium noise at night
    assert lm.snapshot(det, now=night + 1)["mode"] == "nap"      # waits before switching
    assert lm.snapshot(det, now=night + 2 + SETTLE_SECONDS)["mode"] == "sit"
    det.last_bark_wall = night + 10
    assert lm.snapshot(det, now=night + 10.5)["mode"] == "bark"  # barking switches at once
    det.last_bark_wall, det.history = 0, [(0, -60.0, -60.0)] * 20
    lm2 = LiveMode(cfg, app.store)
    assert lm2.snapshot(det, now=day)["mode"] == "nap"           # daytime, background below -50 dBFS
    det.history = [(0, -45.0, -45.0)] * 20                        # daytime with steady background noise
    lm3 = LiveMode(cfg, app.store)
    snap = lm3.snapshot(det, now=day)
    assert snap["mode"] == "sit" and snap["ambient_db"] == -45.0 and not snap["noisy"]
    cfg.ui.day_nap = False                                        # setting off: quiet daytime is "sit"
    det.history = [(0, -60.0, -60.0)] * 20
    assert LiveMode(cfg, app.store).snapshot(det, now=day)["mode"] == "sit"
    app.shutdown()


def test_microphone_list_and_switch(tmp_path, monkeypatch):
    import sys, types
    cfg, app, c = make(tmp_path)
    sd = types.ModuleType("sounddevice")
    sd.query_devices = lambda *a, **k: [
        {"name": "bcm2835 Headphones", "max_input_channels": 0, "default_samplerate": 44100.0},
        {"name": "HD Pro Webcam C920: USB Audio (hw:2,0)", "max_input_channels": 2, "default_samplerate": 32000.0},
        {"name": "USB PnP Sound Device: Audio (hw:3,0)", "max_input_channels": 1, "default_samplerate": 48000.0}]
    monkeypatch.setitem(sys.modules, "sounddevice", sd)

    class FakeMic:
        device_name, device, gain, switched = "HD Pro Webcam C920: USB Audio (hw:2,0)", "auto", 1.0, None
        def switch(self, d): self.switched = d
    app.source = FakeMic()
    r = c.get("/api/audio/devices").json()
    assert [d["short"] for d in r["devices"]] == ["HD Pro Webcam C920: USB Audio", "USB PnP Sound Device: Audio"]
    assert [d["active"] for d in r["devices"]] == [True, False]
    c.put("/api/settings", json={"values": {"audio.device": "USB PnP Sound Device: Audio"}})
    assert app.source.switched == "USB PnP Sound Device: Audio" and cfg.audio.device == "USB PnP Sound Device: Audio"
    c.put("/api/settings", json={"values": {"audio.device": ""}})
    assert app.source.switched == "auto"
    app.shutdown()


def test_live_stream_sends_events(tmp_path):
    import json
    cfg, app, c = make(tmp_path)
    with c.stream("GET", "/api/live/stream?count=2") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        events = []
        for line in r.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    assert len(events) == 2 and events[0]["state"] == "off" and events[0]["mode"] == "nap"
    assert events[0]["interval"] == pytest.approx(1 / 6)          # slow while nothing is barking
    app.shutdown()


def test_stream_speeds_up_while_barking(tmp_path):
    import json
    cfg, app, c = make(tmp_path)
    det = BarkDetector(cfg, HeuristicClassifier(), app.store)
    app.detector = det
    det.last_bark_wall = time.time() + 30            # pretend a bark is happening right now
    t0 = time.monotonic()
    with c.stream("GET", "/api/live/stream?count=6") as r:
        events = [json.loads(l[6:]) for l in r.iter_lines() if l.startswith("data: ")]
    elapsed = time.monotonic() - t0
    assert len(events) == 6 and all(e["mode"] == "bark" for e in events)
    assert events[0]["interval"] == pytest.approx(1 / 20)
    assert elapsed < 0.8                              # 6 events at 20/s, not 6/s (~0.8 s+)
    app.shutdown()


def test_themes(tmp_path):
    cfg, app, c = make(tmp_path)
    t = c.get("/api/themes").json()
    assert t["active"] == "default" and {"default", "night-watch", "high-contrast"} <= {x["id"] for x in t["themes"]}
    assert "--ink:#1d2833" in c.get("/theme.css").text
    # built-in themes are read-only; a duplicate is yours to change, download, delete
    assert c.put("/api/themes/default", json={"name": "x"}).status_code == 400
    mine = {**c.get("/api/themes/default.json").json(), "name": "Porch light", "alert_color": "#ff8800"}
    mine["colors"]["light"]["ink"] = "#102030"
    t = c.post("/api/themes", json=mine).json()
    assert t["active"] == "porch-light" and t["theme"]["alert_color"] == "#ff8800"
    assert "--ink:#102030" in c.get("/theme.css").text and "--alert:#ff8800" in c.get("/theme.css").text
    assert (tmp_path / "themes" / "porch-light.json").exists()           # a file: backed up, shareable
    assert c.post("/api/themes", json={**mine, "alert_color": "orange"}).status_code == 400
    assert c.post("/api/themes", json={**mine, "colors": {"light": {"ink": "#123456"}}}).json()["active"] == "porch-light-2"
    assert c.delete("/api/themes/porch-light").status_code == 200
    assert c.delete("/api/themes/default").status_code == 400
    app.shutdown()


def test_old_alert_color_becomes_a_theme(tmp_path):
    from barktracker.storage import Store
    st = Store(tmp_path / "barktracker.db")
    st.set_meta("app_settings", {"ui.alert_color": "#00aaff", "ui.bark_words": False,
                                 "dev.array": True, "dev.array_spacing_cm": 7.1})
    cfg, app, c = make(tmp_path)
    t = c.get("/api/themes").json()["theme"]
    assert t["name"] == "My theme" and t["alert_color"] == "#00aaff" and t["behaviors"]["bark_words"] is False
    assert cfg.direction.enabled is True and cfg.direction.spacing_cm == 7.1      # renamed settings carried over
    app.shutdown()


def test_theme_controls_the_live_band(tmp_path):
    cfg, app, c = make(tmp_path)
    r = c.get("/api/themes").json()
    assert r["theme"]["live_band"] == {"day_nap": True, "sound_notes": True, "sound_note_min": 0.8}
    assert "day_nap" in r["live_band"]                                  # labels for the editor
    t = {**r["theme"], "name": "Porch", "live_band": {"day_nap": False, "sound_notes": False, "sound_note_min": 5,
                                                      "day_nap_below_dbfs": -80}}
    mine = c.post("/api/themes", json=t).json()["theme"]
    assert mine["live_band"] == {"day_nap": False, "sound_notes": False, "sound_note_min": 0.99}   # clamped
    assert cfg.ui.day_nap_below_dbfs == -50.0                           # calm is the microphone's, not a theme's
    assert cfg.ui.day_nap is False and cfg.ui.sound_notes is False      # the live band follows at once
    assert c.get(f"/api/themes/{mine['id']}.json").json()["live_band"]["day_nap"] is False   # shared with it
    c.put("/api/themes/active", json={"id": "default"})
    assert cfg.ui.day_nap is True and cfg.ui.sound_notes is True
    vals = c.get("/api/settings").json()["values"]
    assert [k for k in vals if k.startswith("ui.")] == ["ui.language", "ui.day_nap_below_dbfs"]   # the rest moved into themes
    c.put("/api/settings", json={"values": {"ui.day_nap_below_dbfs": -62}})
    assert cfg.ui.day_nap_below_dbfs == -62.0
    app.shutdown()


def test_old_live_band_settings_move_into_a_theme(tmp_path):
    from barktracker.storage import Store
    st = Store(tmp_path / "barktracker.db")
    st.set_meta("theme", "default")
    st.set_meta("app_settings", {"ui.day_nap": False, "ui.sound_note_min": 0.9, "ui.day_nap_below_dbfs": -60, "audio.gain_db": 6})
    cfg, app, c = make(tmp_path)
    t = c.get("/api/themes").json()["theme"]
    assert t["name"] == "My theme" and t["live_band"]["day_nap"] is False and t["live_band"]["sound_note_min"] == 0.9
    assert cfg.ui.day_nap is False and cfg.ui.sound_note_min == 0.9
    assert app.store.get_meta("app_settings") == {"ui.day_nap_below_dbfs": -60, "audio.gain_db": 6}   # stays a setting
    assert cfg.ui.day_nap_below_dbfs == -60.0
    app.shutdown()
    cfg2, app2, c2 = make(tmp_path)                                     # only once
    assert len([x for x in c2.get("/api/themes").json()["themes"] if not x["builtin"]]) == 1
    app2.shutdown()


def test_version_shown(tmp_path):
    from barktracker import __version__
    cfg, app, c = make(tmp_path)
    b = c.get("/api/settings").json()["build"]
    assert b["version"] == __version__
    assert c.get("/api/status").json()["build"]["version"] == __version__
    app.shutdown()
