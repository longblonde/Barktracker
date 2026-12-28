"""The sound models BarkTracker can listen with, what they need, and comparing them.

Scores from different models aren't on the same scale (a distant bark that gets 20% from YAMNet can
get 80% from fmn06), so every model has its own "bark confidence needed", and comparisons always say
which side of its own line a score falls on.
"""
from __future__ import annotations

import importlib.util
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import features as F
from .classifier import Classifier, make_classifier, window_of
from .i18n import t


@dataclass(frozen=True)
class Model:
    id: str
    name_en: str            # English text = translation key; read `name` for the one to show
    file: str | None        # in the same folder as detection.model_path
    note_en: str            # likewise: read `note`
    setting: str            # the setting that holds its threshold

    @property
    def name(self) -> str:
        return t(self.name_en)

    @property
    def note(self) -> str:
        return t(self.note_en)


MODELS = {m.id: m for m in [
    Model("yamnet", "YAMNet", None, "Google's one-second classifier. The lightest, and the default.",
          "detection.bark_threshold"),
    Model("fmn04", "fmn04", "fmn04.onnx", "Scores every 40 ms. Much better with distant barks than YAMNet; the lightest of the three.", "detection.threshold_fmn04"),
    Model("fmn06", "fmn06", "fmn06.onnx", "Scores every 40 ms. The best balance on a mini PC or a Pi 5.",
          "detection.threshold_fmn06"),
    Model("fmn10", "fmn10", "fmn10.onnx", "Scores every 40 ms. About twice the work of fmn06 for much the same result.",
          "detection.threshold_fmn10"),
    Model("heuristic", "Basic detector", None, "No model: judges loudness, pitch and length. Mistakes some claps and doors for barks.", "detection.bark_threshold"),
]}
FRAME_MODELS = ("fmn04", "fmn06", "fmn10")
CHOICES = ("auto", *MODELS)


def path_for(model_id: str, model_path: str) -> Path | None:
    if model_id == "yamnet":
        return Path(model_path)
    f = MODELS[model_id].file
    return Path(model_path).parent / f if f else None


def _has(*modules: str) -> bool:
    for m in modules:
        try:
            if importlib.util.find_spec(m):
                return True
        except (ImportError, ValueError):
            pass
    return False


def problem(model_id: str, model_path: str) -> str | None:
    """Why a model can't be used here, in words for the dashboard; None when it can."""
    if model_id == "heuristic":
        return None
    p = path_for(model_id, model_path)
    if not p.exists():
        return t("{name} isn't installed: run scripts/download_model.sh", name=MODELS[model_id].name)
    if model_id in FRAME_MODELS and not _has("onnxruntime"):
        return t("{name} needs ONNX Runtime: run scripts/install.sh again", name=MODELS[model_id].name)
    if model_id == "yamnet" and not _has("ai_edge_litert", "tflite_runtime", "tensorflow"):
        return t("YAMNet needs a TFLite runtime: run scripts/install.sh again")
    return None


def resolve(mode: str, model_path: str) -> str:
    """The model a setting really means here: "auto", or a model that can't run, becomes YAMNet or,
    failing that, the basic detector."""
    if mode in MODELS and not problem(mode, model_path):
        return mode
    return "yamnet" if not problem("yamnet", model_path) else "heuristic"


class Pool:
    """One instance of each model for work outside the live detector (reviewing, comparing). The
    interpreters aren't thread-safe, so using one means holding its lock."""

    def __init__(self, cfg):
        self.cfg = cfg
        self._lock = threading.Lock()
        self._have: dict[str, tuple[Classifier, threading.Lock]] = {}

    def use(self, model_id: str) -> tuple[Classifier, threading.Lock]:
        with self._lock:
            if model_id not in self._have:
                self._have[model_id] = (make_classifier(model_id, self.cfg.detection.model_path), threading.Lock())
            return self._have[model_id]


def score_sounds(clf: Classifier, x: np.ndarray, onsets: list[int]) -> list[dict]:
    """Every sound in a recording, judged the way the live detector does it."""
    get, out = window_of(x), []
    for on in onsets:
        p, d = clf.judge(get, on)
        out.append({"prob": round(float(p), 3), "other": d.get("other"),
                    "other_score": round(float(d.get("other_score", 0.0)), 2)})
    return out


def compare(x: np.ndarray, pool: Pool, ids: list[str], logged: list[dict]) -> dict:
    """What each model makes of a saved clip: a score per sound, and the score over time. `logged` are
    the barks in the log ({id, offset, duration}); sounds the log doesn't have are listed too."""
    det = pool.cfg.detection
    env = F.band_envelope(x)
    sounds: list[dict] = [{"t": b["offset"], "end": b["offset"] + b["duration"], "bark_id": b["id"], "rise": None}
                          for b in logged if 0 <= b["offset"] < len(x) / F.SR]
    for a in F.find_attacks(env, min_rise=6.0):
        t, end = max(0, F.frame_to_sample(a["onset"])) / F.SR, min(len(x), F.frame_to_sample(a["end"]) + F.HOP) / F.SR
        rise = round(a["peak_db"] - a["floor"], 1)
        near = next((s for s in sounds if abs(s["t"] - t) < 0.12), None)
        if near:
            near["rise"] = max(near["rise"] or 0.0, rise)
        elif not any(s["t"] < t < s["end"] - 0.03 for s in sounds):
            sounds.append({"t": t, "end": max(end, t + 0.08), "bark_id": None, "rise": rise})
    sounds.sort(key=lambda s: s["t"])
    curves, summary = {}, {}
    for s in sounds:
        s["scores"], s["t"], s["end"] = {}, round(s["t"], 3), round(s["end"], 3)
    for m in ids:
        thr = det.threshold_for(m)
        clf, lock = pool.use(m)
        with lock:
            t0 = time.perf_counter()
            res = score_sounds(clf, x, [int(s["t"] * F.SR) for s in sounds])
            ms = (time.perf_counter() - t0) * 1000
            start, step, v = clf.curve(x)
        for s, r in zip(sounds, res):
            s["scores"][m] = {**r, "ok": r["prob"] >= thr}
        curves[m] = {"start": round(start, 3), "step": round(step, 4), "values": [round(float(p), 3) for p in v]}
        summary[m] = {"name": MODELS[m].name, "threshold": thr, "barks": sum(r["prob"] >= thr for r in res),
                      "best": max((r["prob"] for r in res), default=0.0),
                      "ms_per_sound": round(ms / len(res), 1) if res else None}
    # barely audible flickers no model cares about would only pad the table
    sounds = [s for s in sounds if s["bark_id"] is not None or (s["rise"] or 0) >= 8.0
              or any(r["prob"] >= 0.1 for r in s["scores"].values())]
    return {"seconds": round(len(x) / F.SR, 2), "models": summary, "sounds": sounds, "curves": curves}


# ---- the live comparison (a second model listening along) --------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS model_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    model_a TEXT NOT NULL, prob_a REAL NOT NULL, ok_a INTEGER NOT NULL,
    model_b TEXT NOT NULL, prob_b REAL NOT NULL, ok_b INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_model_checks_ts ON model_checks(ts);
"""
KEEP_CHECKS_DAYS = 90


def ensure_schema(store) -> None:
    with store.tx() as c:
        c.executescript(SCHEMA)


def add_check(store, ts: float, a: str, pa: float, oka: bool, b: str, pb: float, okb: bool) -> None:
    with store.tx() as c:
        c.execute("INSERT INTO model_checks(ts, model_a, prob_a, ok_a, model_b, prob_b, ok_b) VALUES (?,?,?,?,?,?,?)",
                  (ts, a, float(pa), int(oka), b, float(pb), int(okb)))


def prune_checks(store) -> None:
    with store.tx() as c:
        c.execute("DELETE FROM model_checks WHERE ts < ?", (time.time() - KEEP_CHECKS_DAYS * 86400,))


def tally(store, a: str, b: str, days: float = 7.0) -> dict:
    """How often the two models agreed on the sounds heard live."""
    r = store.q1("SELECT COUNT(*) n, COALESCE(SUM(ok_a AND ok_b),0) both_, COALESCE(SUM(ok_a AND NOT ok_b),0) only_a,"
                 " COALESCE(SUM(ok_b AND NOT ok_a),0) only_b, MIN(ts) since FROM model_checks"
                 " WHERE model_a=? AND model_b=? AND ts >= ?", (a, b, time.time() - days * 86400))
    return {"days": days, "sounds": r["n"], "both": r["both_"], "only_a": r["only_a"], "only_b": r["only_b"],
            "neither": r["n"] - r["both_"] - r["only_a"] - r["only_b"], "since": r["since"]}
