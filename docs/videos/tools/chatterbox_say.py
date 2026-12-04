"""Speak lines in a voice cloned from a recording, with Chatterbox (Resemble AI, MIT licence; offline, CPU is fine).
Run with the python of the venv Chatterbox is installed in; make_voice.py --engine chatterbox calls it.

    <venv>/bin/python docs/videos/tools/chatterbox_say.py --ref me.wav jobs.json

jobs.json: [{"text": ..., "out": "path.wav"}]. The model loads once for all the lines. Chatterbox marks its audio
with an inaudible watermark (Perth), so it can be identified as generated.
"""
import argparse
import json
import time

import torch
import torchaudio
from chatterbox.tts import ChatterboxTTS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jobs")
    ap.add_argument("--ref", required=True, help="the voice to clone: a clean recording, 10 s or more")
    ap.add_argument("--exaggeration", type=float, default=0.45, help="0.25-0.7; higher is more animated")
    ap.add_argument("--cfg", type=float, default=0.5, help="lower is slower and more deliberate")
    a = ap.parse_args()
    torch.manual_seed(1)
    model = ChatterboxTTS.from_pretrained(device="cpu")
    for j in json.loads(open(a.jobs).read()):
        t = time.time()
        wav = model.generate(j["text"], audio_prompt_path=a.ref, exaggeration=a.exaggeration, cfg_weight=a.cfg)
        torchaudio.save(j["out"], wav, model.sr)
        print(f"{time.time() - t:5.1f} s  {j['text'][:70]}", flush=True)


if __name__ == "__main__":
    main()
