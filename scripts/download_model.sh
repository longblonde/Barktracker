#!/usr/bin/env bash
# Downloads the sound models into models/. Run it again any time: files already there are kept.
#   ./scripts/download_model.sh                 all of them (~26 MB)
#   ./scripts/download_model.sh yamnet fmn06    only these
# yamnet: Google's YAMNet (TFLite, Apache 2.0). fmn04, fmn06, fmn10: EfficientSED (MIT, Florian Schmid),
# converted to ONNX with scripts/convert_fmn.py; see docs/MODELS.md.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models

YAMNET_URLS=(
  "https://storage.googleapis.com/download.tensorflow.org/models/tflite/task_library/audio_classification/android/lite-model_yamnet_classification_tflite_1.tflite"
  "https://raw.githubusercontent.com/tensorflow/tflite-support/master/tensorflow_lite_support/cc/test/testdata/task/audio/yamnet_audio_classifier_with_metadata.tflite"
)
FMN_BASE="${BARKTRACKER_MODEL_BASE:-https://raw.githubusercontent.com/thetxm/Barktracker/model-files}"
declare -A SHA=(
  [fmn04]=36b2da81881b38331eb9b4a76215f5f6449ab1cf2d1a6f283f9dccaad13b8cd8
  [fmn06]=1b5868e734d752182625a51558b86f845366945946093a42f94cae75f73fe2ae
  [fmn10]=ff31d1f786ea81b2a1fdc9451e527d67998ba9dd498bb410051bcc4a9b1469b5
)

get_yamnet() {
  local out=models/yamnet.tflite u
  if [[ -s "$out" ]]; then echo "YAMNet already present at $out"; return 0; fi
  for u in "${YAMNET_URLS[@]}"; do
    echo "Downloading YAMNet from ${u%%/models/*}..."
    if curl -fsSL --retry 3 -o "$out.tmp" "$u" && [[ $(stat -c%s "$out.tmp") -gt 1000000 ]]; then
      mv "$out.tmp" "$out"; echo "Saved $out"; return 0
    fi
    rm -f "$out.tmp"
  done
  echo "Could not download YAMNet. BarkTracker will run with the basic detector." >&2
  return 1
}

get_fmn() {
  local m=$1 out="models/$1.onnx"
  if [[ -s "$out" ]] && echo "${SHA[$m]}  $out" | sha256sum -c --status; then echo "$m already present at $out"; return 0; fi
  echo "Downloading $m..."
  if curl -fsSL --retry 3 -o "$out.tmp" "$FMN_BASE/$m.onnx" && echo "${SHA[$m]}  $out.tmp" | sha256sum -c --status; then
    mv "$out.tmp" "$out"; echo "Saved $out"; return 0
  fi
  rm -f "$out.tmp"
  echo "Could not download $m (or its checksum didn't match). The other models still work." >&2
  return 1
}

failed=0
for m in "${@:-yamnet fmn04 fmn06 fmn10}"; do
  for one in $m; do
    case "$one" in
      yamnet) get_yamnet || failed=1 ;;
      fmn04|fmn06|fmn10) get_fmn "$one" || failed=1 ;;
      *) echo "Unknown model: $one (choose from yamnet fmn04 fmn06 fmn10)" >&2; failed=1 ;;
    esac
  done
done
exit $failed
