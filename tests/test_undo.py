"""Undo and redo of labelling: every label step hands back what it replaced, /api/labels/restore puts it back."""
import numpy as np
from fastapi.testclient import TestClient

from barktracker.app import BarkApp
from barktracker.config import Config
from barktracker.web import create_app


def make(tmp_path):
    app = BarkApp(Config(data_dir=str(tmp_path), timezone="Europe/Berlin"), None, start_detector=False)
    store = app.store
    eid = store.create_episode(1_800_000_000.0, None, 1_799_999_998.0)
    from barktracker import features as F
    feats = np.zeros(2 * F.N_MELS + 8, np.float32)
    for k in range(4):
        store.add_bark(eid, 1_800_000_000.0 + k, 0.3, 0.9, -20, feats, None, None)
    store.finish_episode(eid, 1_800_000_004.0, 4, -20, 0.9, 8.0)
    return app, TestClient(create_app(app)), eid


def labels(c, eid):
    ep = c.get(f"/api/episodes/{eid}?all_kinds=true").json()
    return sorted(b["dog_id"] for b in ep["barks"]), ep["false_positive"]


def test_whole_clip_label_can_be_undone_and_redone(tmp_path):
    app, c, eid = make(tmp_path)
    rex = c.post("/api/dogs", json={"name": "Rex"}).json()["id"]
    r1 = c.post(f"/api/episodes/{eid}/label", json={"dog_id": rex}).json()
    assert labels(c, eid) == ([rex] * 4, 0)
    assert len(r1["undo"]["barks"]) == 4 and r1["undo"]["episodes"][0][2] == 0
    r2 = c.post(f"/api/episodes/{eid}/label", json={"dog_id": 0}).json()          # then "not a bark"
    assert labels(c, eid)[1] == 1

    undone = c.post("/api/labels/restore", json=r2["undo"]).json()                # undo that: back to Rex
    assert labels(c, eid) == ([rex] * 4, 0)
    redone = c.post("/api/labels/restore", json=undone["undo"]).json()            # redo: not a bark again
    assert labels(c, eid)[1] == 1
    c.post("/api/labels/restore", json=redone["undo"])                            # undo again
    assert labels(c, eid) == ([rex] * 4, 0)
    c.post("/api/labels/restore", json=r1["undo"])                                # and the first step
    assert [b["dog_id"] for b in c.get(f"/api/episodes/{eid}?all_kinds=true").json()["barks"]] == [None] * 4
    app.shutdown()


def test_labelling_selected_barks_restores_only_those(tmp_path):
    app, c, eid = make(tmp_path)
    rex = c.post("/api/dogs", json={"name": "Rex"}).json()["id"]
    c.post(f"/api/episodes/{eid}/label", json={"dog_id": rex})
    ids = [b["id"] for b in c.get(f"/api/episodes/{eid}?all_kinds=true").json()["barks"]]
    r = c.post("/api/barks/label", json={"bark_ids": ids[:2], "dog_id": -1}).json()    # two barks: unknown dog
    got = {b["id"]: b["label_dog_id"] for b in c.get(f"/api/episodes/{eid}?all_kinds=true").json()["barks"]}
    assert [got[i] for i in ids] == [-1, -1, rex, rex]
    c.post("/api/labels/restore", json=r["undo"])
    got = {b["id"]: b["label_dog_id"] for b in c.get(f"/api/episodes/{eid}?all_kinds=true").json()["barks"]}
    assert [got[i] for i in ids] == [rex] * 4
    app.shutdown()


def test_restore_refuses_a_dog_that_no_longer_exists(tmp_path):
    app, c, eid = make(tmp_path)
    r = c.post("/api/labels/restore", json={"barks": [[1, 999]], "episodes": []})
    assert r.status_code == 400
    app.shutdown()


def test_add_missed_bark_in_clip(tmp_path):
    import wave
    import numpy as np
    from fastapi.testclient import TestClient
    from barktracker.app import BarkApp
    from barktracker.config import Config
    from barktracker.web import create_app
    app = BarkApp(Config(data_dir=str(tmp_path), timezone="Europe/Berlin"), None, start_detector=False)
    sr = 16000
    x = np.random.default_rng(1).normal(0, 0.002, sr * 6).astype(np.float32)
    for t0 in (1.0, 4.0):                                   # two short loud bursts
        n = int(0.15 * sr)
        x[int(t0 * sr):int(t0 * sr) + n] += 0.4 * np.sin(2 * np.pi * 600 * np.arange(n) / sr)
    path = tmp_path / "c.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes((x * 32767).astype("<i2").tobytes())
    eid = app.store.create_episode(1000.0 + 1.0, str(path), 1000.0, "yamnet")
    app.store.add_bark(eid, 1001.0, 0.15, 0.6, -20.0, None)
    app.store.finish_episode(eid, 1001.15, 1, -20.0, 0.6, 6.0)
    c = TestClient(create_app(app))
    r = c.post(f"/api/episodes/{eid}/barks", json={"offset": 4.1})        # a little off: snaps to 4.0
    assert r.status_code == 200, r.text
    ep = r.json()["episode"]
    assert len(ep["barks"]) == 2 and ep["bark_count"] == 2
    new = ep["barks"][1]
    assert abs(new["offset"] - 4.0) < 0.1 and new["unknown"] and ep["end_ts"] > 1004.0
    undo = r.json()["undo"]
    ep0 = c.get(f"/api/episodes/{eid}?all_kinds=true").json()
    r2 = c.post("/api/labels/restore", json=undo)                     # undo: the bark is gone, the span is back
    assert r2.status_code == 200, r2.text
    ep1 = c.get(f"/api/episodes/{eid}?all_kinds=true").json()
    assert len(ep1["barks"]) == 1 and ep1["bark_count"] == 1 and ep1["end_ts"] < 1002
    r3 = c.post("/api/labels/restore", json=r2.json()["undo"])        # redo: same bark, same id, back
    ep2 = c.get(f"/api/episodes/{eid}?all_kinds=true").json()
    assert [b["id"] for b in ep2["barks"]] == [b["id"] for b in ep0["barks"]] and ep2["bark_count"] == 2
    assert ep2["end_ts"] == ep0["end_ts"]
    assert c.post(f"/api/episodes/{eid}/barks", json={"offset": 99}).status_code == 400
    assert c.post(f"/api/episodes/{eid}/barks", json={}).status_code == 400
    app.shutdown()


def test_not_bark_needs_its_own_confidence():
    import numpy as np
    from barktracker.identify import DogIdentifier
    rng = np.random.default_rng(0)
    A, B = rng.normal(0, 1, (6, 4)), rng.normal(0, 1, (6, 4)) + 1.5          # overlapping classes: mixed votes
    X, y = np.vstack([A, B]), np.array([1] * 6 + [0] * 6)
    q = B[:1] * 0.5 + A[:1] * 0.5
    easy = DogIdentifier(7, 3, 0.3)
    easy.fit(X, y)
    dog, conf = easy.predict(q)[0]
    strict = DogIdentifier(7, 3, 0.3, 0.99)                                   # not-a-bark only when nearly certain
    strict.fit(X, y)
    d2, _ = strict.predict(q)[0]
    if dog == 0:
        assert d2 is None
    else:
        assert d2 == dog                                                      # dogs are judged by min_conf alone
    assert DogIdentifier(7, 3, 0.55).min_conf_nb == 0.55                      # default: as before
