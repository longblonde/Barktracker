"""Bark classifiers (which one runs is a setting; the list of models is in models.py).

YamnetClassifier  - Google's YAMNet (AudioSet, 521 classes) via TFLite. Accurate, ~20-40 ms/run on a Pi 4.
FrameClassifier   - EfficientSED's frame-wise MobileNets (fmn04/06/10) via ONNX Runtime: a score every
                    40 ms instead of one per second, so short and distant barks aren't averaged away.
HeuristicClassifier - pure numpy fallback when no TFLite runtime/model is available. Works for
                      loud, close barks but will mistake some claps/door slams for barks.
"""
from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from typing import Callable

import numpy as np

from . import features as F

log = logging.getLogger(__name__)

WINDOW = 15600  # 0.975 s at 16 kHz, YAMNet's native patch
PRE_ONSET = int(0.25 * F.SR)      # a one-second window starts this long before the sound
ALT_SHIFT = int(0.2 * F.SR)       # second try with the sound placed later in the window

# Which AudioSet classes count as a bark, with weights (dog-ish but not barks count less).
DOG_LABELS = {
    "Bark": 1.0, "Bow-wow": 1.0, "Yip": 0.9, "Dog": 0.8,
    "Howl": 0.6, "Growling": 0.4, "Whimper (dog)": 0.3,
}
FALLBACK_INDEX = {"Dog": 69, "Bark": 70, "Yip": 71, "Howl": 72, "Bow-wow": 73,
                  "Growling": 74, "Whimper (dog)": 75}


class Classifier:
    name = "base"              # as shown in status
    id = "base"                # as in models.py and the settings
    post = WINDOW - PRE_ONSET  # audio needed after a sound's start before it can be judged
    frame_wise = False         # True: scores() has its own fine time resolution (see FrameClassifier)

    def bark_probability(self, x: np.ndarray) -> tuple[float, dict]:
        """x: 16 kHz mono float32 ~1 s window. Returns (p_bark 0-1, details)."""
        raise NotImplementedError

    def judge(self, get: Callable[[int, int], np.ndarray], onset: int,
              enough: float | None = None) -> tuple[float, dict]:
        """Score the sound that starts at sample `onset`; `get(start, end)` returns that stretch of
        audio (silence where there is none). One-second models are sensitive to where the sound sits
        in their window, so they get a second try unless the first already reached `enough`."""
        p, d = self.bark_probability(get(onset - PRE_ONSET, onset - PRE_ONSET + WINDOW))
        if enough is None or p < enough:
            p2, d2 = self.bark_probability(get(onset - PRE_ONSET - ALT_SHIFT, onset - PRE_ONSET - ALT_SHIFT + WINDOW))
            if p2 > p:
                p, d = p2, d2
        return p, d

    def curve(self, x: np.ndarray, max_points: int = 400) -> tuple[float, float, np.ndarray]:
        """Bark score over a whole clip, for drawing: (time of the first point, step, scores)."""
        n = max(1, 1 + int(np.ceil(max(0, len(x) - WINDOW) / (0.24 * F.SR))))
        n = min(n, max_points)
        hop = 0.0 if n == 1 else (len(x) - WINDOW) / (n - 1)
        get = window_of(x)
        v = [self.bark_probability(get(int(i * hop), int(i * hop) + WINDOW))[0] for i in range(n)]
        return WINDOW / 2 / F.SR, hop / F.SR, np.asarray(v, np.float32)

    def dog_scores(self, x: np.ndarray) -> tuple[float, float]:
        """(p_bark, dogness): dogness is the chance the sound is any dog sound at all."""
        p, _ = self.bark_probability(x)
        return p, p


def window_of(x: np.ndarray) -> Callable[[int, int], np.ndarray]:
    """get(start, end) over an array, with silence before its start and after its end."""
    def get(a: int, b: int) -> np.ndarray:
        out = np.zeros(max(0, b - a), np.float32)
        lo, hi = max(0, a), min(len(x), b)
        if hi > lo:
            out[lo - a:hi - a] = x[lo:hi]
        return out
    return get


def _load_interpreter(model_path: str):
    try:
        from ai_edge_litert.interpreter import Interpreter  # type: ignore
    except ImportError:
        try:
            from tflite_runtime.interpreter import Interpreter  # type: ignore
        except ImportError:
            from tensorflow.lite import Interpreter  # type: ignore  # noqa
    return Interpreter(model_path=model_path, num_threads=2)


class YamnetClassifier(Classifier):
    name = id = "yamnet"

    def __init__(self, model_path: str):
        self.interp = _load_interpreter(model_path)
        self.interp.allocate_tensors()
        inp = self.interp.get_input_details()[0]
        self.in_idx = inp["index"]
        self.in_shape = tuple(inp["shape"])
        self.out_idx = self.interp.get_output_details()[0]["index"]
        labels = self._labels(model_path)
        self.labels = labels
        self.dog_idx = {}
        for name, w in DOG_LABELS.items():
            if labels and name in labels:
                self.dog_idx[labels.index(name)] = (name, w)
            elif name in FALLBACK_INDEX:
                self.dog_idx[FALLBACK_INDEX[name]] = (name, w)
        any_names = set(DOG_LABELS) | {"Domestic animals, pets"}
        self.dog_any = [i for i, n in enumerate(labels or []) if n in any_names] or list(self.dog_idx)
        log.info("YAMNet loaded (%s), dog classes: %s", model_path,
                 sorted(n for n, _ in self.dog_idx.values()))

    @staticmethod
    def _labels(model_path: str) -> list[str] | None:
        # Task-library models carry their label list as a zip appended to the flatbuffer.
        try:
            with zipfile.ZipFile(model_path) as z:
                for n in z.namelist():
                    if n.endswith(".txt"):
                        return z.read(n).decode().splitlines()
        except zipfile.BadZipFile:
            pass
        side = Path(model_path).with_suffix(".labels.txt")
        if side.exists():
            return side.read_text().splitlines()
        return None

    def scores(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32)
        if len(x) < WINDOW:
            x = np.pad(x, ((WINDOW - len(x)) // 2, WINDOW - len(x) - (WINDOW - len(x)) // 2))
        x = np.clip(x[:WINDOW], -1.0, 1.0).reshape(self.in_shape)
        self.interp.set_tensor(self.in_idx, x)
        self.interp.invoke()
        return np.asarray(self.interp.get_tensor(self.out_idx)).reshape(-1)

    def dog_scores(self, x):
        s = self.scores(x)
        weighted = [float(s[i]) * w for i, (_, w) in self.dog_idx.items()]
        dogness = 1.0 - float(np.prod([1.0 - float(s[i]) for i in self.dog_any]))
        return float(min(1.0, max(weighted) if weighted else 0.0)), dogness

    def bark_probability(self, x):
        s = self.scores(x)
        weighted = {name: float(s[i]) * w for i, (name, w) in self.dog_idx.items()}
        p = max(weighted.values()) if weighted else 0.0
        top = int(np.argmax(s))
        top_label = self.labels[top] if self.labels else str(top)
        other = {}
        if self.labels:        # the strongest sound that isn't the dog or the room (live band note)
            from .sounds import SKIP
            for i in np.argsort(s)[::-1][:8]:
                if self.labels[i] not in SKIP:
                    other = {"other": self.labels[i], "other_score": float(s[i])}
                    break
        return float(min(1.0, p)), {"top": top_label, "top_score": float(s[top]), **other,
                                    **{k: round(v, 3) for k, v in weighted.items()}}


class FrameClassifier(Classifier):
    """EfficientSED's frame-wise MobileNets ("fmn", Morocutti et al. 2025), trained on AudioSet's
    time-stamped labels. They return every class every 40 ms, so a sound is judged by the frames it
    occupies, with a second of real context on each side, instead of by one score for a whole second."""
    frame_wise = True
    CONTEXT = F.SR                   # 1 s before and after the sound's start
    post = F.SR
    STEP = 640                       # samples per frame (40 ms)
    FROM, TO = -0.10, 0.60           # the part of a sound that is scored, around its start (seconds)
    CHUNK = 10 * F.SR                # the length the models were trained on; longer audio goes in chunks

    def __init__(self, model_path: str, model_id: str):
        import onnxruntime as ort
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 2
        # Let the worker thread sleep between checks. By default it busy-waits for about a million "pause"
        # steps first; on CPUs with TPAUSE (Intel N100) that's over a second of a full core per check.
        opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.sess = ort.InferenceSession(model_path, opt, providers=["CPUExecutionProvider"])
        self.id = self.name = model_id
        meta = self.sess.get_modelmeta().custom_metadata_map
        self.labels = meta["labels"].split("\n")
        self.dog_idx = [(self.labels.index(n), n, w) for n, w in DOG_LABELS.items() if n in self.labels]
        self._i = np.array([i for i, _, _ in self.dog_idx])
        self._w = np.array([w for _, _, w in self.dog_idx], np.float32)
        log.info("%s loaded (%s)", model_id, model_path)

    @staticmethod
    def _power(x: np.ndarray) -> np.ndarray:
        """The models' front end up to the power spectrum (the mel bands are part of the ONNX file)."""
        x = np.asarray(x, np.float32)
        x = x[1:] - 0.97 * x[:-1]
        x = np.pad(x, 256, mode="reflect")
        w = np.zeros(512, np.float32)
        w[56:456] = np.hanning(400)
        idx = np.arange(512)[None, :] + 160 * np.arange(1 + (len(x) - 512) // 160)[:, None]
        return (np.abs(np.fft.rfft(x[idx] * w, axis=1)) ** 2).astype(np.float32).T[None]

    def frames(self, x: np.ndarray) -> np.ndarray:
        """(frames, classes) for up to ~10 s of audio, smoothed over three frames (120 ms)."""
        x = np.clip(np.asarray(x, np.float32), -1.0, 1.0)
        if len(x) < F.SR // 2:
            x = np.pad(x, (0, F.SR // 2 - len(x)))
        p = self.sess.run(None, {"power": self._power(x)})[0][0]
        q = np.pad(p, ((1, 1), (0, 0)), mode="edge")
        return (q[:-2] + q[1:-1] + q[2:]) / 3.0

    def _summary(self, p: np.ndarray) -> tuple[float, dict]:
        best = p.max(axis=0)
        dogs = best[self._i] * self._w
        top = int(np.argmax(best))
        from .sounds import SKIP
        other = {}
        for i in np.argsort(best)[::-1][:12]:
            if self.labels[i] not in SKIP:
                other = {"other": self.labels[i], "other_score": float(best[i])}
                break
        return float(min(1.0, dogs.max())), {
            "top": self.labels[top], "top_score": float(best[top]), **other,
            **{n: round(float(v), 3) for (_, n, _), v in zip(self.dog_idx, dogs)}}

    def _dogness(self, p: np.ndarray) -> np.ndarray:
        return 1.0 - np.prod(1.0 - p[:, self._i], axis=1)

    def bark_probability(self, x):
        return self._summary(self.frames(x))

    def dog_scores(self, x):
        p = self.frames(x)
        return float(min(1.0, (p[:, self._i] * self._w).max())), float(self._dogness(p).max())

    def judge(self, get, onset, enough=None):
        p = self.frames(get(onset - self.CONTEXT, onset + self.post))
        a, b = (int(round((self.CONTEXT / F.SR + t) * F.SR / self.STEP)) for t in (self.FROM, self.TO))
        return self._summary(p[a:b + 1])

    def track(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(bark score, dog-like score) every 40 ms over a clip of any length."""
        bark, dog = [], []
        over = F.SR                                     # overlap: each chunk's edges lack context
        n_all = max(1, len(x) // self.STEP)
        for a in range(0, max(1, len(x) - over), self.CHUNK - 2 * over):
            p = self.frames(x[a:a + self.CHUNK])
            lo = 0 if a == 0 else over // self.STEP
            last = a + self.CHUNK >= len(x)
            hi = len(p) if last else (self.CHUNK - over) // self.STEP
            bark.append(np.minimum(1.0, (p[lo:hi, self._i] * self._w).max(axis=1)))
            dog.append(self._dogness(p[lo:hi]))
            if last:
                break
        return np.concatenate(bark)[:n_all + 1], np.concatenate(dog)[:n_all + 1]

    def curve(self, x, max_points=1000):
        v, _ = self.track(x)
        k = max(1, int(np.ceil(len(v) / max_points)))
        if k > 1:
            v = np.pad(v, (0, -len(v) % k)).reshape(-1, k).max(axis=1)
        return 0.0, k * self.STEP / F.SR, v


class HeuristicClassifier(Classifier):
    """Scores how bark-like a sound is from simple acoustics:
    sharp onset, short burst, energy concentrated 300-3000 Hz, partly harmonic."""
    name = id = "heuristic"

    def bark_probability(self, x):
        x = np.asarray(x, dtype=np.float32)
        p = F.power_spectrogram(x)
        freqs = np.fft.rfftfreq(F.N_FFT, 1.0 / F.SR)
        frame_db = 10 * np.log10(p.sum(axis=1) + 1e-10)
        peak = int(np.argmax(frame_db))
        pk = frame_db[peak]
        # burst length: frames within 10 dB of peak around the peak
        loud = frame_db > pk - 10
        l, r = peak, peak
        while l > 0 and loud[l - 1]:
            l -= 1
        while r < len(loud) - 1 and loud[r + 1]:
            r += 1
        burst = (r - l + 1) * F.HOP / F.SR
        # onset sharpness: rise over 30 ms before peak
        pre = frame_db[max(0, l - 3):l + 1]
        rise = pk - (pre.min() if len(pre) else pk)
        seg = p[l:r + 1].sum(axis=0)
        band = seg[(freqs >= 300) & (freqs <= 3000)].sum() / (seg.sum() + 1e-10)
        low = seg[freqs < 150].sum() / (seg.sum() + 1e-10)
        flat = float(np.exp(np.mean(np.log(seg + 1e-10))) / (np.mean(seg) + 1e-10))
        _, voiced = F.estimate_pitch(x)

        def ramp(v, a, b):
            return float(np.clip((v - a) / (b - a), 0, 1))

        s_burst = 1.0 - abs(np.clip(burst, 0.04, 1.2) - 0.25) / 0.95
        s_rise = ramp(rise, 4, 18)
        s_band = ramp(band, 0.35, 0.8)
        s_low = 1.0 - ramp(low, 0.25, 0.6)
        s_tone = 1.0 - ramp(flat, 0.25, 0.6)  # pure noise (claps, hiss) is very flat
        s_voice = ramp(voiced, 0.2, 0.6)
        score = (0.2 * s_burst + 0.15 * s_rise + 0.25 * s_band + 0.1 * s_low
                 + 0.15 * s_tone + 0.15 * s_voice)
        prob = float(np.clip((score - 0.35) / 0.45, 0, 1))
        # hard gates: barks live in the 300-3000 Hz band and aren't dominated by rumble/hum
        prob *= min(1.0, s_band * 2.0) * s_low
        return prob, {"burst_s": round(float(burst), 3), "band": round(float(band), 2),
                      "flatness": round(flat, 2), "voiced": round(float(voiced), 2)}


def make_classifier(mode: str, model_path: str) -> Classifier:
    """`mode` is a model id from models.py, or "auto" (YAMNet when installed, else the basic detector).
    A model chosen by name that can't run raises; "auto" falls back."""
    from . import models
    if mode in models.FRAME_MODELS:
        why = models.problem(mode, model_path)
        if why:
            raise RuntimeError(why)
        return FrameClassifier(str(models.path_for(mode, model_path)), mode)
    if mode in ("auto", "yamnet"):
        if Path(model_path).exists():
            try:
                return YamnetClassifier(model_path)
            except Exception as e:  # noqa: BLE001
                if mode == "yamnet":
                    raise
                log.warning("YAMNet unavailable (%s); falling back to heuristic detector", e)
        elif mode == "yamnet":
            raise FileNotFoundError(f"YAMNet model not found at {model_path}; run scripts/download_model.sh")
        else:
            log.warning("No model at %s; using heuristic detector (run scripts/download_model.sh)",
                        model_path)
    return HeuristicClassifier()
