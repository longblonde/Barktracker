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
