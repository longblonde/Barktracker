#!/usr/bin/env python3
"""Rebuild models/fmn04.onnx, fmn06.onnx and fmn10.onnx from EfficientSED's checkpoints.

Not needed to run BarkTracker (scripts/download_model.sh fetches the finished files). On a PC:

    pip install torch torchaudio torchvision onnx onnxruntime
    git clone https://github.com/theMoro/EfficientSED
    python scripts/convert_fmn.py path/to/EfficientSED fmn06 --out models

The checkpoint is downloaded from EfficientSED's GitHub release. The file that comes out takes a power
spectrum (batch, 257, 10 ms frames), see FrameClassifier._power, and returns class probabilities
(batch, 40 ms frames, 447). Labels and origin are stored in its metadata.
"""
import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

RELEASE = "https://github.com/theMoro/EfficientSED/releases/download/v0.0.1/"
WIDTH = {"fmn04": 0.4, "fmn06": 0.6, "fmn10": 1.0}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("efficientsed", type=Path, help="a checkout of github.com/theMoro/EfficientSED")
    ap.add_argument("models", nargs="+", choices=list(WIDTH))
    ap.add_argument("--out", type=Path, default=Path("models"))
    a = ap.parse_args()

    import numpy as np
    import onnx
    import onnxruntime as ort
    import torch
    import torchaudio
    sys.path.insert(0, str(a.efficientsed.resolve()))
    from data_util.audioset_classes import as_strong_train_classes as labels
    from models.efficient_cnns.fmn.model import get_model

    class Wrap(torch.nn.Module):
        def __init__(self, net, head_w, head_b):
            super().__init__()
            self.net = net
            # EfficientSED's mel bands: 128 bands, 0 to 7000 Hz, Kaldi style
            mel, _ = torchaudio.compliance.kaldi.get_mel_banks(128, 512, 16000, 0.0, 7000, vtln_low=100.0,
                                                               vtln_high=-500.0, vtln_warp_factor=1.0)
            self.register_buffer("mel", torch.nn.functional.pad(mel, (0, 1)))
            self.register_buffer("w", head_w)
            self.register_buffer("b", head_b)

        def forward(self, power):
            x = (torch.log(torch.clip(self.mel @ power, min=1e-7)) + 4.5) / 5.0
            return torch.sigmoid(self.net(x.unsqueeze(1)) @ self.w.T + self.b)

    a.out.mkdir(parents=True, exist_ok=True)
    for name in a.models:
        ckpt = a.out / f"{name}_strong.pt"
        if not ckpt.exists():
            urllib.request.urlretrieve(RELEASE + ckpt.name, ckpt)
        sd = torch.load(ckpt, map_location="cpu", weights_only=True)
        net = get_model(width_mult=WIDTH[name])
        net.features.load_state_dict({k.split("features.", 1)[1]: v for k, v in sd.items() if "features." in k})
        w = next(k for k in sd if k.endswith("strong_head.weight"))
        full = Wrap(net, sd[w], sd[w.replace("weight", "bias")]).eval()

        example = torch.rand(1, 257, 201) * 0.01
        out = a.out / f"{name}.onnx"
        torch.onnx.export(full, (example,), str(out), input_names=["power"], output_names=["prob"], opset_version=17,
                          dynamo=False, dynamic_axes={"power": {0: "b", 2: "t"}, "prob": {0: "b", 1: "t"}})
        m = onnx.load(str(out))
        for k, v in {"labels": "\n".join(labels), "model": name, "checkpoint": ckpt.name,
                     "source": "https://github.com/theMoro/EfficientSED",
                     "license": "MIT, Copyright (c) 2024 Florian Schmid",
                     "input": "power spectrum (batch, 257, frames): 16 kHz, pre-emphasis 0.97, Hann 400, FFT 512, hop 160",
                     "output": "class probabilities (batch, frames, 447), one frame per 40 ms"}.items():
            e = m.metadata_props.add()
            e.key, e.value = k, v
        onnx.checker.check_model(m)
        onnx.save(m, str(out))
        with torch.no_grad():
            want = full(example).numpy()
        got = ort.InferenceSession(str(out)).run(None, {"power": example.numpy()})[0]
        print(f"{out}: {out.stat().st_size} bytes, sha256 {hashlib.sha256(out.read_bytes()).hexdigest()},"
              f" differs from PyTorch by at most {np.abs(got - want).max():.1e}")


if __name__ == "__main__":
    main()
