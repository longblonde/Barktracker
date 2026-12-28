# Sound models: using, comparing and changing them

BarkTracker can listen with several sound models. This page explains which one to pick, how the
comparison works, and (from [For developers and agents](#for-developers-and-agents) on) how it is built.

## Which model

| Model | Hard-to-hear barks found* | Work per sound** | File | Good for |
|---|---|---|---|---|
| YAMNet (default) | 55% | 1x (one or two passes) | 4.1 MB | Raspberry Pi 4 |
| fmn04 | 86% | about 3x | 3.0 MB | Raspberry Pi 4 and 5 |
| **fmn06** | **91%** | about 4x | 5.6 MB | **Intel N100 and other small PCs**, Raspberry Pi 5 |
| fmn10 | 92% | about 8x | 13.8 MB | Small PCs; hardly better than fmn06 |
| Basic detector | not measured | almost nothing | none | When nothing else runs |

\* Barks 5 to 10 dB over background noise, or muffled by distance, at 1% false alarms. Measured on
[ESC-50](https://github.com/karolpiczak/ESC-50): 40 dog clips against 1,960 others, mixed with wind, rain,
engines and the like. The mixing is artificial and 40 dogs is a small sample, so read it as a ranking.
\** Time on one core of a server CPU, compared with one YAMNet pass (0.8 ms there). Estimated, not
measured, for an Intel N100: YAMNet 4 to 8 ms, fmn04 12 to 24 ms, fmn06 16 to 33 ms. A model only runs
when something is loud enough, so any of them leaves an N100 idle.

YAMNet gives one score per second. The fmn models ("frame-wise MobileNets" from
[EfficientSED](https://github.com/theMoro/EfficientSED)) give one every 40 ms and were also trained on
time-stamped labels, which is why a short bark isn't averaged away by the noise around it.

**Scores aren't comparable between models.** A distant bark that gets 20% from YAMNet can get 80% from
fmn06, and the other way round nothing follows from "60% against 40%". So each model has its own **bark
confidence needed** (35% for YAMNet, 20% for the fmn models, about 0.3% false alarms in the test above),
and every comparison shows on which side of its own line a score lands.

## Using it

- **Settings → Microphone and detection → Sound model.** Pick the model; it switches without a restart. If
  there are saved clips, BarkTracker asks whether to count them again. "Leave them as they are" changes
  nothing. Counting again keeps your labels, skips clips you built by hand from a capture, and leaves a
  clip as it was when the new model finds nothing in it.
- **Also listen with, to compare.** A second model judges the same sounds but never changes what is
  counted. Tuning shows how often they agreed. Barking only the second one hears is saved as a 15-second
  capture (at most one a minute, and none while 50 are waiting for review).
- **Low cut.** Judges loudness only by the sound above a frequency you choose (200 Hz to start with), so
  traffic, wind and machine hum can't hide a bark from the loudness trigger. Recordings, the logged
  loudness and the sound model still get everything. Off by default.
- **Clips → open a clip → Compare models.** Pick the models and press **Compare**; nothing is calculated
  before that. You get a strip per model with its score over time, and a table with every sound. Nothing in
  the log changes.
- **Tuning → a capture.** One column per model. **Judge with** chooses whose scores decide the Result
  column and the what-if sliders; **Compare with** adds another model.

What the comparison can't show: sounds that never triggered anything weren't recorded. Let a second model
listen along, or press **I hear barking**.

## Installing or updating

`./scripts/install.sh` installs the runtimes and downloads all models; it can be run again after an
update. Only the models: `./scripts/download_model.sh [yamnet] [fmn04] [fmn06] [fmn10]`. The fmn files come
from the `model-files` branch of this fork and are checked against the SHA-256 sums in the script. A model
that isn't installed is greyed out in Settings.

### Updating an existing installation

Clips, barks, dogs, labels, notes and settings live in `data/` and `config.yaml`, which git leaves alone. The
new version only adds columns and a table to the database, so going back to the old one works too. In the
folder BarkTracker was cloned into:

```bash
sudo systemctl stop barktracker
mkdir ../barktracker-backup && cp -a data config.yaml ../barktracker-backup/     # or take a Proxmox snapshot
git remote set-url origin https://github.com/thetxm/Barktracker
git fetch origin model-choice && git checkout -B model-choice FETCH_HEAD
.venv/bin/pip install onnxruntime
./scripts/download_model.sh
sudo systemctl start barktracker
```

Nothing changes until you pick another model under Settings. To go back: `git checkout main` and restart (if
the chosen model was set in `config.yaml`, set `detection.mode` back to `auto` first).

---

# For developers and agents

## Where things are

| File | What it does |
|---|---|
| `barktracker/models.py` | The list of models (`MODELS`), what's missing for one to run (`problem`), what a setting comes down to (`resolve`), one shared instance per model for reviewing (`Pool`), `compare()` for clips, and the live tally (`model_checks` table) |
| `barktracker/classifier.py` | `Classifier.judge(get, onset, enough)` scores one sound; `curve(x)` scores a whole clip for drawing. `YamnetClassifier`, `FrameClassifier` (fmn), `HeuristicClassifier`, `make_classifier` |
| `barktracker/detector.py` | Live: `classifier` counts, `second` listens along (`_listen_along`, `_save_second_only`). `gate_level` applies the low cut |
| `barktracker/refine.py` | Second pass. Frame-wise models score the clip once (`track`), others judge each attack alone |
| `barktracker/app.py` | `_live_model`, `_switch_model`, `rescan_clips`, `score_capture`, `rescore_captures` |
| `barktracker/tuning.py` | Captures. `scored_by(c, model, row_model)` picks a model's scores for a sound |
| `barktracker/web.py` | `/api/models`, `/api/models/rescan`, `/api/episodes/{id}/compare`, `/api/missed/{id}/compare` |
| `barktracker/static/models.js` | All of the model UI: settings fields, the rescan question, clip comparison, tally |
| `scripts/convert_fmn.py` | Rebuilds the ONNX files from EfficientSED's checkpoints (needs PyTorch) |
| `tests/test_models.py` | Tests with stand-in models; the real ones are tested when their files are there |

## Settings and data

- `detection.mode` is the model id (`auto`, `yamnet`, `fmn04`, `fmn06`, `fmn10`, `heuristic`),
  `detection.second_model` the one listening along (`""` = off). `auto` means YAMNet, else the basic detector.
- Thresholds: `detection.bark_threshold` (YAMNet, basic) and `detection.threshold_<id>`. Never read
  `bark_threshold` directly; use `cfg.detection.threshold_for(model_id)`.
- `detection.highpass`, `detection.highpass_hz`: the low cut.
- `episodes.model`: whose scores a clip's barks carry (empty: YAMNet, from before models could be chosen).
- `missed.model` and `missed.analysis[].probs[<id>]`: a capture's own scores, and the ones added later.
  `missed.source`: `you` or `second`.

## Rules worth keeping

- **Frame-wise scores count only around the sound**: from 0.1 s before to 0.6 s after its start
  (`FrameClassifier.FROM/TO`), judged with 1 s of real context on both sides. Taking the best of the whole
  window would credit a door slam with the bark next to it. The restriction cost nothing in the test.
- **The fmn front end must match the training exactly**: pre-emphasis 0.97, *non-periodic* Hann of 400 in an
  FFT of 512, hop 160, reflect padding (`FrameClassifier._power`). The mel bands (128, 0 to 7000 Hz, Kaldi
  style) are inside the ONNX file. Use it unchanged for any new fmn file.
- **The low cut is only for the loudness gate.** `det.levels` stays unfiltered because it becomes the
  loudness in the log; `det.trace` and `det.floor` are what the gate compares.
- **TFLite interpreters aren't thread-safe.** The live detector and the second pass have their own instances;
  everything else goes through `Pool.use()` and holds the lock it returns.
- **ONNX Runtime threads must not spin while idle** (`session.intra_op.allow_spinning = 0`). Checks are rare,
  but after each one a worker busy-waits for 2^20 pause steps by default. On CPUs with the TPAUSE instruction
  (Intel N100 and other recent Intel cores) a step is 1,000 clock ticks, about 1.3 s in all, which kept a core
  about 70% busy. Older CPUs hardly show it, so measure on an N100. Set it for every new ONNX session.
- **The second model must never break or change the detector.** Its errors are caught and switch it off.
- **Old clips are never recounted on their own** after a switch; `REFINE_VERSION` is a separate mechanism for
  changes to the second-pass logic itself.

## Adding a model

1. Put the file next to `yamnet.tflite` and add an entry to `MODELS` (and to `FRAME_MODELS` if it is
   frame-wise; then it needs `labels` in the ONNX metadata and the input described above).
2. Otherwise write a `Classifier` with `id`, `bark_probability` and, if it needs more than a second of audio,
   `judge` and `post`; return it from `make_classifier`.
3. Add `threshold_<id>` to `DetectionConfig` and to `SPECS` in `settings.py`. Settings, Clips and Tuning pick the
   model up by themselves.
4. Add it to `scripts/download_model.sh` with its SHA-256, to the table above and to `config.example.yaml`.

**Tried and left out:** EfficientAT mn10 saturates on short windows (it reports nearly every class at 100%,
even for silence); mn04 and CED-tiny were only a little better than YAMNet (58 to 65% in the test above).

## Next step: learning from your labels (not built yet)

A small extra stage on top of a frozen model can learn from clips marked as barking or "Not a bark". Tried on
the ESC-50 mixture with logistic regression on fmn06's features, 10 dog clips and 100 others for training:
75% to 85% of the hard barks at 0.3% false alarms, but only 91% to 93% at 1%. So it mainly buys fewer false
alarms. What it would take:

- **Features:** the ONNX files only return class scores. Export the layer before the last one as a second
  output (mean and maximum over the frames of a sound) with `scripts/convert_fmn.py`, and publish new files.
- **Training data:** the stored bark features (`barks.features`) are for telling dogs apart and don't fit; the
  audio is needed. Retention deletes clips (60 days by default), so labelled clips must be kept or their
  model features stored when they are labelled.
- **Score:** adding half the new stage's log-odds to the model's own worked better than replacing it,
  especially with few examples.
- **Safety:** hold back part of the clips (split by day, not by bark), switch the stage on only if it is better
  there, and make it easy to switch off.

## Known limits

- Tested on x86 with recorded audio, including one real recording of distant barking: 6 of 6 barks with fmn06
  and the low cut, none with YAMNet at 35%. Not yet run on a Raspberry Pi or, live, on an Intel N100.
- "Unreviewed" below a 60% bark score (Settings → Advanced) was chosen for YAMNet. With an fmn model you may
  want to lower it to about 40%.
