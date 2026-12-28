"""Choosing the sound model, the low cut, a second model listening along, and comparing models."""
import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from barktracker import classifier as C
from barktracker import features as F
from barktracker import models, synth
from barktracker import settings as S
from barktracker.app import BarkApp
from barktracker.classifier import FrameClassifier, HeuristicClassifier, window_of
from barktracker.config import Config
from barktracker.detector import BarkDetector
from barktracker.storage import Store
from barktracker.web import create_app

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


class Fixed(HeuristicClassifier):
    """Finds barks like the basic detector does, but reports them with a fixed score."""

    def __init__(self, model_id, score):
        self.id = self.name = model_id
        self.score = score

    def bark_probability(self, x):
        p, d = super().bark_probability(x)
        return (self.score if p > 0.35 else 0.0), {**d, "other": "Wind", "other_score": 0.4}


@pytest.fixture
def fakes(monkeypatch):
    """YAMNet that gives every bark 20% (not enough for it) and fmn06 that gives them 80%."""
    def make(mode, path):
        return Fixed(mode, {"yamnet": 0.2, "auto": 0.2}.get(mode, 0.8))
    for mod in ("barktracker.app", "barktracker.models"):
        monkeypatch.setattr(f"{mod}.make_classifier", make)
    monkeypatch.setattr(models, "problem", lambda m, p: None if m != "fmn10" else "fmn10 isn't installed: run it")


def listening(tmp_path, mode="yamnet", second=""):
    cfg = Config(data_dir=str(tmp_path))
    cfg.detection.mode, cfg.detection.second_model = mode, second
    app = BarkApp(cfg, None, start_detector=False)
    app.detector = BarkDetector(cfg, app._live_model(), app.store, app.identifier)
    app.detector.on_check = lambda *a: models.add_check(app.store, *a)
    app.detector.on_second_only = app._second_only
    app._set_second()
    return cfg, app, TestClient(create_app(app))


def barking(n=4, at=2.0, total=20.0, seed=3):
    return synth.scene(synth.bout(at, "Big dog", n, spacing=(0.8, 1.1), rng=np.random.default_rng(seed)), total, seed=seed)


def wait(check, seconds=10):
    for _ in range(int(seconds / 0.05)):
        r = check()
        if r:
            return r
        time.sleep(0.05)
    raise AssertionError("timed out")


# ---- the low cut --------------------------------------------------------------------------------
def test_level_above_a_frequency():
    t = np.arange(800) / F.SR
    hi, lo = (0.1 * np.sin(2 * np.pi * f * t).astype(np.float32) for f in (900, 60))
    assert abs(F.dbfs_above(hi, 200) - F.dbfs(hi)) < 0.5         # a bark's pitch is untouched
    assert F.dbfs_above(lo, 200) < F.dbfs(lo) - 30               # rumble is gone
    assert F.dbfs_above(lo, 40) > F.dbfs(lo) - 1.5               # unless the cut is below it


def test_low_cut_finds_barks_hidden_by_rumble(tmp_path):
    x = barking(4) * 0.05
    t = np.arange(len(x)) / F.SR
    x = x + (0.03 * np.sin(2 * np.pi * 55 * t)).astype(np.float32)
    got = {}
    for on in (False, True):
        cfg = Config(data_dir=str(tmp_path / str(on)))
        cfg.detection.highpass = on
        det = BarkDetector(cfg, HeuristicClassifier(), Store(cfg.db_path))
        det.feed(x, 1_760_000_000.0)
        det.flush()
        got[on] = det.stats["classified"], det.store.q("SELECT peak_db FROM barks")
    assert got[False][0] == 0 and got[True][0] >= 4
    # the loudness in the log is still the real one, not the filtered one
    assert all(r["peak_db"] > -33 for r in got[True][1])


# ---- settings ------------------------------------------------------------------------------------
def test_each_model_has_its_own_threshold():
    d = Config().detection
    assert d.threshold_for("yamnet") == d.threshold_for("heuristic") == 0.35
    d.threshold_fmn06 = 0.15
    assert d.threshold_for("fmn06") == 0.15 and d.threshold_for("fmn04") == 0.20


def test_settings_check_the_model(tmp_path):
    cfg = Config(data_dir=str(tmp_path))
    store, defaults = Store(cfg.db_path), S.current(cfg)
    cfg.detection.model_path = str(tmp_path / "models" / "yamnet.tflite")
    for bad in ({"detection.mode": "whisper"}, {"detection.second_model": "auto"},
                {"detection.mode": "fmn06"},                    # known, but its file isn't there
                {"detection.highpass_hz": 5}):
        with pytest.raises(ValueError):
            S.update(cfg, store, bad, defaults)
    assert cfg.detection.mode == "auto"
    S.update(cfg, store, {"detection.mode": "heuristic", "detection.second_model": "off",
                          "detection.highpass": True, "detection.highpass_hz": 250}, defaults)
    assert (cfg.detection.mode, cfg.detection.second_model, cfg.detection.highpass_hz) == ("heuristic", "", 250)
    assert models.resolve("fmn06", cfg.detection.model_path) == "heuristic"      # keeps listening regardless


def test_older_databases_get_the_new_columns(tmp_path):
    p = tmp_path / "old.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE episodes (id INTEGER PRIMARY KEY, start_ts REAL NOT NULL, end_ts REAL NOT NULL,"
              " bark_count INTEGER DEFAULT 0, peak_db REAL, max_prob REAL, clip_path TEXT, clip_start_ts REAL,"
              " clip_seconds REAL, reviewed INTEGER DEFAULT 0, false_positive INTEGER DEFAULT 0, note TEXT)")
    c.execute("INSERT INTO episodes(start_ts, end_ts) VALUES (1, 2)")
    c.commit()
    c.close()
    assert Store(p).q1("SELECT model, refined FROM episodes") == {"model": None, "refined": 0}


# ---- switching while listening ---------------------------------------------------------------------
def test_switch_model_live_and_rescan_on_request(tmp_path, fakes):
    cfg, app, c = listening(tmp_path)
    x = barking()
    app.detector.feed(x, time.time() - 60)
    app.detector.flush()
    assert c.get("/api/episodes").json()["total"] == 0           # 20% isn't enough for YAMNet
    assert c.put("/api/settings", json={"values": {"detection.mode": "fmn10"}}).status_code == 400
    r = c.put("/api/settings", json={"values": {"detection.mode": "fmn06"}}).json()
    assert r["info"]["model"] == "fmn06" and app.detector.threshold == 0.20
    app.detector.feed(x, app.detector.ts_of(app.detector.n))
    app.detector.flush()
    e = c.get("/api/episodes").json()["items"][0]
    assert e["bark_count"] == 4 and e["model"] == "fmn06"
    # clips are only counted again when asked, and never the ones built by hand from a capture
    app.store.set_episode(e["id"], refined=1)
    c.put("/api/settings", json={"values": {"detection.mode": "yamnet"}})
    assert c.get("/api/models").json()["clips"] == 1
    assert app.store.q1("SELECT refined FROM episodes")["refined"] == 1
    assert c.post("/api/models/rescan").json()["clips"] == 1
    assert app.store.q1("SELECT refined FROM episodes")["refined"] == 0
    with app.store.tx() as t:
        t.execute("INSERT INTO missed(created, start_ts, seconds, status, episode_id) VALUES (1, 1, 9, 'added', ?)", (e["id"],))
    assert app.clips_to_rescan() == 0
    app.shutdown()


# ---- a second model listening along ------------------------------------------------------------------
def test_second_model_reports_but_never_counts(tmp_path, fakes):
    cfg, app, c = listening(tmp_path, second="fmn06")
    app.detector.feed(barking(), time.time() - 60)
    app.detector.flush()
    assert c.get("/api/episodes").json()["total"] == 0           # what counts is still up to YAMNet
    t = c.get("/api/models").json()["tally"]
    assert t["only_b"] >= 3 and t["both"] == t["only_a"] == 0
    items = c.get("/api/missed").json()["items"]                 # one capture for the whole bout
    assert len(items) == 1 and items[0]["source"] == "second" and "Only fmn06" in items[0]["note"]
    ev = [e for e in app.detector.events if e.get("ok2")]
    assert ev and all(e["kind"] == "not_bark" and e["model2"] == "fmn06" for e in ev)
    app.shutdown()


def test_no_extra_capture_when_the_clip_exists_anyway(tmp_path, fakes):
    cfg, app, c = listening(tmp_path, mode="fmn06", second="yamnet")
    cfg.detection.bark_threshold = 0.1                           # now both hear every bark
    app.detector.feed(barking(), time.time() - 60)
    app.detector.flush()
    assert c.get("/api/episodes").json()["total"] == 1
    assert c.get("/api/models").json()["tally"]["both"] == 4
    assert c.get("/api/missed").json()["items"] == []
    app.shutdown()


def test_a_broken_second_model_cant_stop_the_detector(tmp_path, fakes):
    cfg, app, c = listening(tmp_path, mode="fmn06", second="yamnet")

    def broken(*a):
        raise RuntimeError("boom")
    app.detector.second.judge = broken
    app.detector.feed(barking(), time.time() - 60)
    app.detector.flush()
    assert c.get("/api/episodes").json()["items"][0]["bark_count"] == 4 and app.detector.second is None
    app.shutdown()


# ---- comparing ---------------------------------------------------------------------------------------
def test_compare_a_clip(tmp_path, fakes):
    cfg, app, c = listening(tmp_path, mode="fmn06")
    app.detector.feed(barking(), time.time() - 60)
    app.detector.flush()
    eid = c.get("/api/episodes").json()["items"][0]["id"]
    before = app.store.q("SELECT * FROM barks")
    r = c.get(f"/api/episodes/{eid}/compare").json()             # the model in use and YAMNet by default
    assert list(r["models"]) == ["fmn06", "yamnet"]
    assert (r["models"]["fmn06"]["barks"], r["models"]["yamnet"]["barks"]) == (4, 0)
    logged = [s for s in r["sounds"] if s["bark_id"]]
    assert len(logged) == 4
    for s in logged:
        assert s["scores"]["fmn06"]["ok"] and not s["scores"]["yamnet"]["ok"] and s["scores"]["yamnet"]["prob"] == 0.2
    assert max(r["curves"]["fmn06"]["values"]) == 0.8
    assert app.store.q("SELECT * FROM barks") == before          # looking changes nothing
    assert c.get(f"/api/episodes/{eid}/compare?models=nope").status_code == 400
    assert c.get(f"/api/episodes/{eid}/compare?models=fmn10").status_code == 409
    app.shutdown()


def test_compare_a_capture_and_judge_by_the_model_in_use(tmp_path, fakes):
    cfg, app, c = listening(tmp_path)
    app.detector.feed(barking(), time.time() - 20)
    mid = c.post("/api/missed", json={"seconds": 20}).json()["id"]
    d = wait(lambda: (lambda r: r if r["analyzed"] else None)(c.get(f"/api/missed/{mid}").json()))
    assert all(list(x["scores"]) == ["yamnet"] for x in d["candidates"])
    d = c.post(f"/api/missed/{mid}/compare", json={"models": ["fmn06"]}).json()
    barks = [x for x in d["candidates"] if x["scores"]["fmn06"]["prob"] == 0.8]
    assert len(barks) == 4 and all(x["scores"]["yamnet"]["prob"] == 0.2 for x in barks)
    assert all(x["verdict"]["kind"] == "not_bark" for x in barks)       # YAMNet is still in use
    c.put("/api/settings", json={"values": {"detection.mode": "fmn06"}})
    d = c.get(f"/api/missed/{mid}").json()
    assert d["current"]["model"] == "fmn06" and d["current"]["threshold"] == 0.20
    assert sum(x["verdict"]["kind"] == "bark" for x in d["candidates"]) == 4
    # added barks carry the score, and the episode the name, of the model that gave it
    r = c.post(f"/api/missed/{mid}/add", json={"candidates": [x["i"] for x in barks], "dog_id": -1}).json()
    e = c.get(f"/api/episodes/{r['episode_id']}").json()
    assert e["model"] == "fmn06" and e["max_prob"] == 0.8
    assert c.get("/api/tuning/suggest").json()["missed_now"] == 0
    app.shutdown()


# ---- the frame-wise models -----------------------------------------------------------------------------
class FakeSession:
    """Scores "Bark" by how loud each 40 ms is: enough to check the time bookkeeping."""

    def run(self, _, feed):
        p = feed["power"]                                        # (1, 257, 10 ms frames)
        e = p[0, 20:].sum(axis=0)
        n = (len(e) + 3) // 4
        v = np.array([e[i * 4:i * 4 + 4].max() for i in range(n)])
        out = np.zeros((1, n, 3), np.float32)
        out[0, :, 0] = (v > 1.0) * 0.9
        return [out]


def frame_clf():
    clf = FrameClassifier.__new__(FrameClassifier)
    clf.sess, clf.id, clf.name = FakeSession(), "fmn06", "fmn06"
    clf.labels = ["Bark", "Speech", "Dog"]
    clf.dog_idx = [(0, "Bark", 1.0), (2, "Dog", 0.8)]
    clf._i, clf._w = np.array([0, 2]), np.array([1.0, 0.8], np.float32)
    return clf


def clicks(times, seconds):
    x = np.zeros(int(seconds * F.SR), np.float32)
    for t in times:
        b = synth.bark(rng=np.random.default_rng(1)) * 0.5
        a = int(t * F.SR)
        x[a:a + len(b)] += b[:len(x) - a]
    return x


def test_frame_model_scores_only_the_sound_itself():
    clf, x = frame_clf(), clicks([3.0], 6.0)
    p, d = clf.judge(window_of(x), int(3.0 * F.SR))
    assert p > 0.8 and "top" in d
    assert clf.judge(window_of(x), int(2.0 * F.SR))[0] < 0.1     # a bark a second later isn't this sound's
    assert clf.judge(window_of(x), int(3.9 * F.SR))[0] < 0.1
    assert clf.judge(window_of(x), int(5.9 * F.SR))[0] < 0.1     # and running off the end is fine


def test_frame_model_tracks_long_clips_in_place():
    clf, truth = frame_clf(), [1.0, 8.9, 9.6, 17.5, 26.0, 33.3]
    x = clicks(truth, 35.0)
    v, dog = clf.track(x)
    assert abs(len(v) - 35.0 / 0.04) <= 2 and len(v) == len(dog)
    on = [i * 0.04 for i in range(1, len(v)) if v[i] > 0.5 >= v[i - 1]]
    assert len(on) == len(truth) and all(abs(a - b) < 0.15 for a, b in zip(on, truth))
    start, step, c = clf.curve(x, max_points=100)
    assert start == 0 and len(c) <= 100 and abs(step * len(c) - 35.0) < 0.5


def test_frame_model_in_the_second_pass(tmp_path):
    from barktracker.clips import ClipWriter
    from barktracker.refine import refine_episode
    cfg = Config(data_dir=str(tmp_path))
    store, truth = Store(cfg.db_path), [2.0, 3.1, 4.0]
    x = clicks(truth, 8.0) + np.random.default_rng(0).normal(0, 0.001, 8 * F.SR).astype(np.float32)
    w = ClipWriter(tmp_path / "clip.wav", 60)
    w.write(x)
    w.close()
    eid = store.create_episode(102.0, str(tmp_path / "clip.wav"), 100.0, "yamnet")
    store.add_bark(eid, 102.0, 0.2, 0.4, -20.0, None)
    store.finish_episode(eid, 104.2, 1, -20.0, 0.4, 8.0)
    refine_episode(store, eid, frame_clf(), None, 0.2)
    got = [b["ts"] - 100.0 for b in store.barks_for(eid)]
    assert len(got) == 3 and all(abs(a - b) < 0.05 for a, b in zip(got, truth))
    assert store.q1("SELECT model FROM episodes")["model"] == "fmn06"


@pytest.mark.parametrize("name", models.FRAME_MODELS)
def test_real_fmn_models_load_and_stay_quiet_on_silence(name):
    pytest.importorskip("onnxruntime")
    if not (MODELS_DIR / f"{name}.onnx").exists():
        pytest.skip("model not downloaded")
    clf = C.make_classifier(name, str(MODELS_DIR / "yamnet.tflite"))
    assert clf.id == name and len(clf.labels) == 447 and len(clf.dog_idx) == 7
    # idle threads must sleep: on an Intel N100 they would otherwise keep a core busy after every check
    assert clf.sess.get_session_options().get_session_config_entry("session.intra_op.allow_spinning") == "0"
    noise = np.random.default_rng(0).normal(0, 0.003, 12 * F.SR).astype(np.float32)
    assert clf.judge(window_of(noise), 5 * F.SR)[0] < 0.05 and clf.track(noise)[0].max() < 0.05
