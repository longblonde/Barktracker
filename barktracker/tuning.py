"""Tuning: why a sound was or wasn't counted, "I hear barking" captures, and setting suggestions.

Every sound passes three checks before it's logged as a bark:
  1. loud enough: its level rises `trigger_db` over the background, and is louder than
     `min_level_dbfs` (the gate that keeps the sound model asleep in a quiet room),
  2. bark-like: the sound model scores it at least `bark_threshold`,
  3. not a known false alarm: it doesn't match the clips you marked "Not a bark".

A capture keeps the last 15 to 60 seconds of audio with the levels the detector saw. Every sound in
it is scored the same way the detector does, so the review page can say which check stopped each
one, and recompute that for "what if" settings without re-running the model.
"""
from __future__ import annotations

import json
import logging
import math
import time
import wave
from pathlib import Path

import numpy as np

from . import features as F
from . import models
from .classifier import window_of
from .i18n import t
from .storage import NOT_BARK, Store

log = logging.getLogger(__name__)

FRAME = int(0.05 * F.SR)
CANDIDATE_RISE_DB = 6.0          # sounds this far over the clip's background become candidates

SCHEMA = """
CREATE TABLE IF NOT EXISTS missed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    start_ts REAL NOT NULL,
    seconds REAL NOT NULL,
    clip_path TEXT,
    trace TEXT,
    events TEXT,
    analysis TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    episode_id INTEGER,
    marked TEXT,
    note TEXT DEFAULT ''
);
"""


# ---- the three checks ---------------------------------------------------------------------
def verdict(c: dict, s: dict) -> dict:
    """Which check (if any) stops this sound under settings `s` (trigger_db, min_level,
    threshold, suppress). Returns kind (bark | quiet | not_bark | filtered | unscored) and why."""
    peak, rise, prob = c.get("peak"), c.get("rise"), c.get("prob")
    if peak is not None and peak <= s["min_level"]:
        return {"kind": "quiet", "check": 1,
                "why": t("{peak} dBFS is quieter than the “ignore quieter than” level ({min} dBFS)",
                         peak=f"{peak:.0f}", min=f"{s['min_level']:.0f}")}
    if rise is not None and rise < s["trigger_db"]:
        return {"kind": "quiet", "check": 1,
                "why": t("only {rise} dB over the background; the loudness trigger needs {trigger} dB",
                         rise=f"{rise:.1f}", trigger=f"{s['trigger_db']:g}")}
    if prob is None:
        return {"kind": "unscored", "check": 2, "why": t("loud enough to be checked (not scored yet)")}
    if prob < s["threshold"]:
        pct, need = f"{prob * 100:.0f}", f"{s['threshold'] * 100:.0f}"
        if c.get("other") and (c.get("other_score") or 0) >= 0.3:
            why = t("the sound model was {pct}% sure it's barking; it needs {need}%; it sounded most like {other}",
                    pct=pct, need=need, other=c["other"].split(",")[0].lower())
        else:
            why = t("the sound model was {pct}% sure it's barking; it needs {need}%", pct=pct, need=need)
        return {"kind": "not_bark", "check": 2, "why": why}
    if c.get("filtered") and s.get("suppress", True):
        return {"kind": "filtered", "check": 3, "why": t("it matched sounds you marked “Not a bark”")}
    return {"kind": "bark", "check": 0, "why": t("counted as a bark")}


def current_settings(cfg) -> dict:
    d = cfg.detection
    model = models.resolve(d.mode, d.model_path)
    return {"trigger_db": d.trigger_db, "min_level": d.min_level_dbfs, "threshold": d.threshold_for(model),
            "suppress": d.suppress_learned_false_positives, "model": model}


def settings_from(cfg, trigger_db=None, min_level=None, threshold=None) -> dict:
    s = current_settings(cfg)
    if trigger_db is not None:
        s["trigger_db"] = float(trigger_db)
    if min_level is not None:
        s["min_level"] = float(min_level)
    if threshold is not None:
        s["threshold"] = float(threshold)
    return s


# ---- analysing a capture ---------------------------------------------------------------------
def frame_levels(x: np.ndarray, above_hz: float | None = None) -> np.ndarray:
    n = len(x) // FRAME
    if not n:
        return np.zeros(0)
    if above_hz:
        return np.array([F.dbfs_above(x[i * FRAME:(i + 1) * FRAME], above_hz) for i in range(n)])
    fr = x[:n * FRAME].reshape(n, FRAME).astype(np.float64)
    return 10 * np.log10(np.mean(fr * fr, axis=1) + 1e-12)


def analyze(x: np.ndarray, trace: list, classifier, identifier=None, live_events: list | None = None,
            above_hz: float | None = None) -> list[dict]:
    """Every sound in a capture, measured and scored the way the live detector would."""
    lv = frame_levels(x, above_hz)
    get = window_of(x)
    if trace and len(trace) >= len(lv) * 0.8:
        fl = np.array([t[2] for t in trace], dtype=float)
        fl = np.pad(fl, (0, max(0, len(lv) - len(fl))), mode="edge")[:len(lv)]
    else:                                   # no live background trace: estimate it from the clip
        fl = np.full(len(lv), float(np.percentile(lv, 20)) if len(lv) else -90.0)
    env = F.band_envelope(x)
    attacks = sorted(F.find_attacks(env, min_rise=CANDIDATE_RISE_DB), key=lambda a: a["onset"])
    out: list[dict] = []
    for a in attacks:
        on = max(0, F.frame_to_sample(a["onset"]))
        end = min(len(x), F.frame_to_sample(a["end"]) + F.HOP)
        if out and on < int(out[-1]["end"] * F.SR) + int(0.05 * F.SR):
            continue                         # part of the previous sound
        k0, k1 = on // FRAME, max(on // FRAME + 1, min(len(lv), (on + int(0.5 * F.SR)) // FRAME + 1))
        if k0 >= len(lv):
            continue
        peak = float(lv[k0:k1].max())
        floor = float(fl[max(0, k0 - 1)])
        if peak - floor < 2.0:
            continue                         # a flicker in the band, not a sound you'd hear
        c = {"t": round(on / F.SR, 3), "end": round(max(end, on + int(0.08 * F.SR)) / F.SR, 3),
             "peak": round(peak, 1), "floor": round(floor, 1), "rise": round(peak - floor, 1)}
        if classifier is not None:
            best, detail = classifier.judge(get, on)
            c.update(prob=round(float(best), 3), other=detail.get("other"),
                     other_score=round(float(detail.get("other_score", 0.0)), 2))
        seg = x[max(0, on - int(0.03 * F.SR)):max(end, on + int(0.2 * F.SR))]
        feats = F.bark_features(seg) if len(seg) >= F.N_FFT else None
        if feats is not None and identifier is not None and identifier.ready:
            dog, conf = identifier.predict_one(feats)
            c["filtered"] = dog == NOT_BARK
            c["dog"], c["dog_conf"] = (None if dog == NOT_BARK else dog), (round(conf, 2) if conf else None)
        if live_events:
            near = [e for e in live_events if abs(e["t"] - c["t"]) <= 0.35]
            if near:
                c["live"] = min(near, key=lambda e: abs(e["t"] - c["t"]))["kind"]
        out.append(c)
    return out


def scored_by(c: dict, model: str, row_model: str | None) -> dict | None:
    """A capture's sound as `model` scored it, or None if it hasn't. A capture's own scores come from
    the model in use at the time (captures from before models could be chosen: YAMNet)."""
    if model in (c.get("probs") or {}):
        return {**c, **c["probs"][model]}
    return c if model == (row_model or "yamnet") else None


# ---- the review pool ---------------------------------------------------------------------------
def ensure_schema(store: Store) -> None:
    with store.tx() as c:
        c.executescript(SCHEMA)
        cols = {r[1] for r in c.execute("PRAGMA table_info(missed)")}
        if "source" not in cols:            # 'you' pressed "I hear barking", or the 'second' model heard it
            c.execute("ALTER TABLE missed ADD COLUMN source TEXT NOT NULL DEFAULT 'you'")
        if "model" not in cols:             # whose scores `analysis` holds (others are under its "probs")
            c.execute("ALTER TABLE missed ADD COLUMN model TEXT")


def write_wav(path: Path, x: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(F.SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def row_view(r: dict, s: dict | None = None) -> dict:
    cands = json.loads(r["analysis"]) if r.get("analysis") else None
    marked = set(json.loads(r["marked"])) if r.get("marked") else set()
    out = {"id": r["id"], "created": r["created"], "start_ts": r["start_ts"], "seconds": r["seconds"],
           "status": r["status"], "episode_id": r["episode_id"], "note": r.get("note") or "",
           "source": r.get("source") or "you", "model": r.get("model") or "yamnet",
           "analyzed": cands is not None,
           "has_audio": bool(r["clip_path"]) and Path(r["clip_path"]).exists()}
    if cands is not None and s is not None:
        own = r.get("model") or "yamnet"
        for c in cands:                      # every model that has scored it, side by side
            c["scores"] = {own: {k: c.get(k) for k in ("prob", "other", "other_score")}, **(c.get("probs") or {})}
        cands = [scored_by(c, s["model"], own) or c for c in cands] if s.get("model") else cands
        for i, c in enumerate(cands):
            c.pop("probs", None)
            c["i"] = i
            c["verdict"] = verdict(c, s)
            c["marked"] = i in marked
        out["candidates"] = cands
        out["summary"] = {k: sum(1 for c in cands if c["verdict"]["kind"] == k)
                          for k in ("bark", "quiet", "not_bark", "filtered")}
    return out


def suggest(store: Store, cfg) -> dict:
    """From the barks you marked in captures (and the sounds you didn't), the gentlest settings
    that would have counted them, and what else those settings would let through."""
    rows = store.q("SELECT analysis, marked, status, model FROM missed WHERE analysis IS NOT NULL"
                   " AND status IN ('added', 'dismissed')")
    barks, others = [], []
    cur = current_settings(cfg)
    for r in rows:
        cands = json.loads(r["analysis"])
        marked = set(json.loads(r["marked"])) if r["marked"] else set()
        for i, c in enumerate(cands):
            c = scored_by(c, cur["model"], r["model"])      # only this model's scores say anything here
            if c is not None:
                (barks if i in marked else others).append(c)
    if not barks:
        return {"barks": 0, "others": len(others), "current": cur}
    missed = [c for c in barks if verdict(c, cur)["kind"] != "bark"]
    by_check = {n: sum(1 for c in missed if verdict(c, cur)["check"] == n) for n in (1, 2, 3)}
    sug = dict(cur)
    peaks = [c["peak"] for c in missed if c.get("peak") is not None]
    rises = [c["rise"] for c in missed if c.get("rise") is not None]
    probs = [c["prob"] for c in missed if c.get("prob") is not None and c.get("rise", 99) >= 0]
    if peaks and min(peaks) <= cur["min_level"]:
        sug["min_level"] = float(max(-90, math.floor(min(peaks)) - 2))
    if rises and min(rises) < cur["trigger_db"]:
        sug["trigger_db"] = float(max(3, math.floor(min(rises) * 2) / 2 - 0.5))
    low = [p for p in probs if p < cur["threshold"]]
    if low:
        least = 0.05 if cur["model"] in models.FRAME_MODELS else 0.1
        sug["threshold"] = float(max(least, math.floor((min(low) - 0.02) * 20) / 20))
    caught = sum(1 for c in barks if verdict(c, sug)["kind"] == "bark")
    extra = sum(1 for c in others if verdict(c, sug)["kind"] == "bark")
    extra_now = sum(1 for c in others if verdict(c, cur)["kind"] == "bark")
    return {"barks": len(barks), "others": len(others), "current": cur, "suggested": sug,
            "missed_now": len(missed), "missed_by_check": by_check,
            "caught": caught, "extra": extra, "extra_now": extra_now,
            "changed": [k for k in ("trigger_db", "min_level", "threshold") if sug[k] != cur[k]]}


def prune(store: Store, older_than_days: int) -> int:
    """Captures you never reviewed (or dismissed) are removed with the clip retention."""
    if not older_than_days:
        return 0
    cut = time.time() - older_than_days * 86400
    n = 0
    for r in store.q("SELECT id, clip_path FROM missed WHERE created < ? AND status != 'added'", (cut,)):
        if r["clip_path"]:
            Path(r["clip_path"]).unlink(missing_ok=True)
        with store.tx() as c:
            c.execute("DELETE FROM missed WHERE id=?", (r["id"],))
        n += 1
    return n
