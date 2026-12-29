"""Configuration loading. Defaults are tuned for a Pi 4/5 with a USB microphone."""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class AudioConfig:
    device: str | int | None = "auto"    # auto = first USB webcam/mic (Logitech etc.); None = system default;
                                         # or a name substring / index
    samplerate: int = 16000              # capture rate; falls back to the device's native rate if refused
    channels: int = 0                    # 0 = auto (webcams are stereo; mixed to mono)
    block_seconds: float = 0.05          # 50 ms analysis frames
    gain_db: float = 0.0                 # software gain applied before analysis


@dataclass
class DetectionConfig:
    mode: str = "auto"                   # the sound model: auto | yamnet | fmn04 | fmn06 | fmn10 | heuristic
    second_model: str = ""               # a second model that listens along for comparison ("" = off)
    model_path: str = "models/yamnet.tflite"   # YAMNet; the fmn models live in the same folder
    trigger_db: float = 10.0             # frame must exceed noise floor by this much to wake the classifier
    min_level_dbfs: float = -55.0        # ignore anything quieter than this regardless of floor
    highpass: bool = False               # ignore sound below highpass_hz when judging loudness (rumble,
    highpass_hz: float = 200.0           # traffic, wind); clips and the sound model still get everything
    bark_threshold: float = 0.35         # score needed to count a bark: YAMNet and the basic detector
    threshold_fmn04: float = 0.20        # ...and the fmn models, whose scores are on another scale
    threshold_fmn06: float = 0.20
    threshold_fmn10: float = 0.20
    min_bark_interval: float = 0.25      # seconds between counted bark onsets
    classify_cooldown: float = 0.30      # min seconds between classifier runs during sustained noise
    episode_gap: float = 8.0             # barks closer than this merge into one episode
    min_episode_barks: int = 1           # episodes with fewer barks are discarded
    noise_floor_adapt: float = 0.02      # EMA rate for noise floor tracking (per frame)
    suppress_learned_false_positives: bool = True
    refine: bool = True                  # re-scan each finished clip to place barks exactly

    def threshold_for(self, model_id: str) -> float:
        return getattr(self, f"threshold_{model_id}", self.bark_threshold)


@dataclass
class ClipConfig:
    preroll: float = 2.0
    postroll: float = 2.0
    max_clip_seconds: float = 300.0
    retention_days: int = 60
    max_disk_mb: int = 4000


@dataclass
class IdentifyConfig:
    enabled: bool = True
    k: int = 7
    min_labels_per_dog: int = 3
    min_confidence: float = 0.55
    min_confidence_not_bark: float = 0.55   # how sure a match must be before a sound is set to "Not a bark" by itself
    use_direction: bool = True           # also weigh where a bark came from (when direction is on)


@dataclass
class WebConfig:
    host: str = "0.0.0.0"
    port: int = 8080
    username: str | None = None          # set both to enable HTTP basic auth
    password: str | None = None


@dataclass
class NotifyConfig:
    webhook_url: str | None = None       # POST JSON on episode end (ntfy, Home Assistant, etc.)
    min_duration: float = 30.0           # only notify for episodes at least this long


@dataclass
class UiConfig:
    media_dir: str | None = None         # folder holding quiet/, active/ and bark/ pictures; default <data_dir>/media
    language: str = "en"                 # dashboard, report and alert language: en or de (Settings > Language)
    bark_words: bool = True              # red BARK words over the live band when a bark is detected
    # day_nap, sound_notes and sound_note_min follow the active theme while running
    # (themes.apply_live_band); config.yaml values only seed a theme once when upgrading
    day_nap: bool = True                 # show the napping dog in the daytime too when it's quiet...
    day_nap_below_dbfs: float = -50.0    # ...meaning background noise below this level (a microphone setting)
    sound_notes: bool = True             # "Hearing a car" on the live band for other recognised sounds...
    sound_note_min: float = 0.8          # ...when the sound model is at least this sure
    alert_color: str = "#e8a800"         # (moved into themes in v0.15; kept so old settings load)
    bark_icon_color: str | None = None   # (unused since v0.12.1)


@dataclass
class DirectionConfig:
    """Which way sounds come from, using two microphones. Off = mix the input to mono."""
    enabled: bool = False                # Settings > Microphone: "Stereo" or "Two microphones"
    mode: str = "stereo"                 # stereo = the main mic's two channels; pair = main + second mic
    device: str | None = None            # second microphone for pair mode (part of its name)
    spacing_cm: float = 7.0              # distance between the two microphones
    offset_ms: float = 0.0               # pair mode: clock offset between the mics (set by calibrating)
    swap: bool = False                   # mic A is on the other side


# config.yaml files from before v0.15 used a "dev:" section with array_* names
LEGACY_DIRECTION = {"array": "enabled", "array_mode": "mode", "array_device": "device",
                    "array_spacing_cm": "spacing_cm", "array_offset_ms": "offset_ms", "array_swap": "swap"}


@dataclass
class BackupConfig:
    path: str | None = None              # USB drive folder, e.g. /mnt/barktracker-backup (see README)
    enabled: bool = True                 # back up automatically when a path is set
    interval_hours: float = 24.0         # how often
    keep: int = 7                        # database snapshots to keep on the drive
    include_clips: bool = True           # mirror the recordings too (not just the log)
    allow_same_disk: bool = False        # allow a folder on the SD card itself (testing only)


@dataclass
class Config:
    data_dir: str = "data"
    timezone: str | None = None          # e.g. America/Chicago; None = system local time
    audio: AudioConfig = field(default_factory=AudioConfig)
    detection: DetectionConfig = field(default_factory=DetectionConfig)
    clips: ClipConfig = field(default_factory=ClipConfig)
    identify: IdentifyConfig = field(default_factory=IdentifyConfig)
    web: WebConfig = field(default_factory=WebConfig)
    notify: NotifyConfig = field(default_factory=NotifyConfig)
    ui: UiConfig = field(default_factory=UiConfig)
    backup: BackupConfig = field(default_factory=BackupConfig)
    direction: DirectionConfig = field(default_factory=DirectionConfig)

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).expanduser().resolve()

    @property
    def clips_path(self) -> Path:
        return self.data_path / "clips"

    @property
    def media_path(self) -> Path:
        return Path(self.ui.media_dir).expanduser().resolve() if self.ui.media_dir else self.data_path / "media"

    @property
    def db_path(self) -> Path:
        return self.data_path / "barktracker.db"


def _merge(dc: Any, values: dict) -> Any:
    known = {f.name: f for f in fields(dc)}
    for key, val in (values or {}).items():
        if key not in known:
            raise ValueError(f"Unknown config key: {key}")
        cur = getattr(dc, key)
        if is_dataclass(cur) and isinstance(val, dict):
            _merge(cur, val)
        else:
            setattr(dc, key, val)
    return dc


def load_config(path: str | os.PathLike | None = None) -> Config:
    cfg = Config()
    cfg.source_file = None                # the config.yaml that was loaded (copied into backups)
    candidates = [path] if path else [os.environ.get("BARKTRACKER_CONFIG"), "config.yaml"]
    for cand in candidates:
        if cand and Path(cand).exists():
            with open(cand) as fh:
                raw = yaml.safe_load(fh) or {}
            legacy = raw.pop("dev", None) or {}
            if legacy:
                raw.setdefault("direction", {})
                for old, new in LEGACY_DIRECTION.items():
                    if old in legacy:
                        raw["direction"].setdefault(new, legacy[old])
            _merge(cfg, raw)
            cfg.source_file = str(Path(cand).resolve())
            base = Path(cand).resolve().parent
            # Relative paths in a config file are relative to that file.
            if not Path(cfg.data_dir).expanduser().is_absolute():
                cfg.data_dir = str(base / cfg.data_dir)
            if not Path(cfg.detection.model_path).expanduser().is_absolute():
                cfg.detection.model_path = str(base / cfg.detection.model_path)
            break
    return cfg


def clone(cfg: Config) -> Config:
    return copy.deepcopy(cfg)
