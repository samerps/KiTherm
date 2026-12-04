"""The quick start's voiceover and music bed, timed to the captions of make_quickstart.py.

    python docs/videos/tools/make_voice.py <take dir> <out dir> --voice <piper .onnx>            # lines.json, audio
    python docs/videos/tools/make_quickstart.py <take dir> cut.mp4 --voice-lengths <out dir>/lines.json
    python docs/videos/tools/make_voice.py <take dir> <out dir> --voice <piper .onnx> --video cut.mp4   # mux
    (--engine chatterbox --ref me.wav --cbx-python <venv>/bin/python: the voice cloned from a recording)

- voice: one line per step (LINES), spoken by a Piper voice (offline TTS), each placed at its caption's time in
  the final video (title card + the recording at SPEED); a line never starts before the one before it has ended,
  and any line that runs into the next caption is reported.
- music: a calm bed made here (pad and soft plucks, Am - F - C - G, no drums), ducked under the voice.
- writes voiceover.wav, voiceover.srt, music_bed.wav, mix_voice.wav (voice + music), mix_music.wav (music only),
  and, with --video, <video stem>_voice.mp4 and <video stem>_music.mp4 (the picture copied, AAC audio).

The voice, its delivery ("firm") and the mix levels are in docs/videos/voice.json: the approved settings for
every KiTherm video. Use a voice whose licence allows a public video (Cori: public domain).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_music as MM          # noqa: E402
import make_quickstart as QS     # noqa: E402

SR = 48000

# (caption anchor or "title" / "end", the line spoken). The anchors are CAPTIONS' anchors in make_quickstart.py.
LINES = [
    ("title", "KiTherm quick start. Your first thermal simulation, with the basic minimum settings."),
    (("beat", "board"), "Open your KiCad board. Here, the buck converter from the KiTherm examples."),
    (("click", "Read sizes from 3D models"), "Read the part sizes from their 3D models."),
    (("beat", "sources"), "Next, add the heat sources. Type the references, or click the parts in the 3D view."),
    (("view", "point Type"), "Each card has the package, body and solder settings. The defaults are fine."),
    (("type", "Q2 power"), "Set Q2 to two watts. The others stay at half a watt."),
    (("beat", "defaults"), "Part models are optional. You don't need them for a first run."),
    (("click", "Materials & geometry"), "In materials and geometry, take the stack-up thicknesses as in the board file."),
    (("view", "point Board materials"), "Board materials and copper features keep their defaults."),
    (("click", "Model: all nets"), "Model all the copper nets, and simulate the whole board."),
    (("click", "Vias"), "Vias stay on auto. The advanced options are here when you need them."),
    (("beat", "boundary"), "Now fix the temperature under the board, as if it sat on a cold plate or a heatsink. "
                           "This shows how hot each part gets above the bottom surface: "
                           "usually the very first thermal simulation you run."),
    (("view", "point Read the solder mask from the board"), "The solder mask is read from the board."),
    (("beat", "mesh"), "Build the mesh, with auto sizes."),
    (("wait", "mesh"), "Meshing takes a few minutes. It's sped up here."),
    (("beat", "solve"), "Then run the built-in SPARTA solver. It takes seconds."),
    (("beat", "results"), "{q2_line}"),
    (("click", "Bottom"), "The bottom stays at the plate temperature, twenty-five degrees."),
    (("click", "Cross-section"), "A cross-section through Q2."),
    (("click", "3D"), "And every part and layer, in 3D."),
    (("click", "h map"), "The h map shows how well each bottom face passes heat to the plate, through the solder mask."),
    ("end", "More advanced features are shown in the next videos."),
]


def timeline(take: Path):
    """The take's events, its time map, and each LINES anchor in the recording's own time (tv; None: not in
    this take; "title" / "end": the cards)."""
    ev = json.loads((take / "events.json").read_text())
    events = ev["events"]
    t0 = next(e["t"] for e in events if e["type"] == "start")
    t_end = next((e["t"] for e in events if e["type"] == "end"), events[-1]["t"])
    segs, dur = QS.build_timemap(QS.keep_spans(events, t0, t_end), events=events)
    out, after = [], 0.0
    for anchor, _ in LINES:
        if anchor in ("title", "end"):
            out.append(anchor); continue
        e = QS._find(events, anchor, after)
        if not e:
            out.append(None); continue
        t = QS.out_time(segs, e["t"] - (0.6 if anchor[0] == "click" else 0.0)) or QS.out_time(segs, e["t"])
        out.append(t); after = e["t"]
    return ev, events, segs, dur, out


def q2_line(ev):
    rows = [l.split("\t") for l in (ev.get("table") or "").splitlines()[1:] if l.strip()]
    if not rows:
        return "Here are the results."
    top = max(rows, key=lambda r: float(r[2]))
    words = {k: v for k, v in enumerate("zero one two three four five six seven eight nine ten eleven twelve "
                                        "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
    rise = round(float(top[3]))
    say = words.get(rise, str(rise))
    return f"{top[0]} is the hottest part, about {say} degrees above the plate."


# the approved voice, its delivery presets and the mix levels: docs/videos/voice.json (shared by every video)
VOICE = json.loads((Path(__file__).resolve().parent.parent / "voice.json").read_text())
STYLES = {k: dict(length=v["length_scale"], noise=v["noise_scale"], noise_w=v["noise_w_scale"],
                  silence=v["sentence_silence_s"], af=v["ffmpeg_af"]) for k, v in VOICE["styles"].items()}
MIX = VOICE["mix"]


def find_voice(arg: str | None) -> str:
    """--voice, else the approved voice's .onnx in $KITHERM_VOICES or ~/.cache/kitherm/voices."""
    if arg:
        return arg
    import os
    name = VOICE["voice"]["name"] + ".onnx"
    for d in (os.environ.get("KITHERM_VOICES"), Path.home() / ".cache" / "kitherm" / "voices"):
        if d and (Path(d) / name).exists():
            return str(Path(d) / name)
    raise SystemExit(f"the voice {name} is not here: download it and its .onnx.json into ~/.cache/kitherm/voices\n"
                     f"  {VOICE['voice']['onnx']}\n  {VOICE['voice']['onnx_json']}")


def _load(path: Path, af: str = ""):
    tmp = path.with_suffix(".48k.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), *(["-af", af] if af else []),
                    "-ar", str(SR), "-ac", "1", str(tmp)], check=True)
    with wave.open(str(tmp)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    idx = np.flatnonzero(np.abs(x) > 0.01)                 # trim the silence at the ends
    return x[max(0, idx[0] - 480): idx[-1] + 2400] if len(idx) else x


def synth(texts, cache: Path, engine: str, voice: str | None, ref: str | None, cbx_python: str | None,
          style: str = VOICE["voice"]["style"]):
    """Each text as a mono 48 kHz array. Cached by engine, voice, style and text, so re-cuts don't re-synthesise."""
    cache.mkdir(parents=True, exist_ok=True)
    st = STYLES[style] if engine == "piper" else dict(af="")
    key = lambda t: hashlib.sha1(f"{engine}|{voice}|{ref}|{style}|{t}".encode()).hexdigest()[:16]   # noqa: E731
    todo = [t for t in texts if not (cache / f"{key(t)}.wav").exists()]
    if todo and engine == "piper":
        for t in todo:
            subprocess.run([sys.executable, "-m", "piper", "-m", voice, "-f", str(cache / f"{key(t)}.wav"),
                            "--sentence-silence", str(st["silence"]), "--length-scale", str(st["length"]),
                            "--noise-scale", str(st["noise"]), "--noise-w-scale", str(st["noise_w"])],
                           input=t.encode(), check=True, capture_output=True)
    elif todo:                     # Chatterbox, in its own venv: one process, the model loaded once
        jobs = cache / "jobs.json"
        jobs.write_text(json.dumps([{"text": t, "out": str(cache / f"{key(t)}.wav")} for t in todo]))
        subprocess.run([cbx_python, str(Path(__file__).with_name("chatterbox_say.py")), "--ref", ref, str(jobs)], check=True)
    return [_load(cache / f"{key(t)}.wav", st["af"]) for t in texts]


def music_bed(dur: float) -> np.ndarray:
    """Calm and in the background: a slow Am - F - C - G pad (a chord every 4 s) with a soft plucked arpeggio."""
    bar = 4.0
    n = int((dur + 2) * SR)
    L, R = np.zeros(n), np.zeros(n)
    arp = np.zeros(n)
    k = 0
    while k * bar < dur + 2:
        root, tones = MM.CHORDS[k % 4]
        a, b = MM.pad_chord(tones, bar + 1.0, cutoff=1100, detune=0.08)
        i = int(k * bar * SR); m = min(len(a), n - i)
        L[i:i + m] += a[:m] * 0.8; R[i:i + m] += b[:m] * 0.8
        lo = MM.pad_chord([root], bar + 1.0, cutoff=400, detune=0.04)[0]
        L[i:i + m] += lo[:m] * 0.6; R[i:i + m] += lo[:m] * 0.6
        pat = [tones[0] + 12, tones[1] + 12, tones[2] + 12, tones[1] + 12]
        for j in range(8):                                    # 8ths at 60 BPM: one every 0.5 s
            p = MM.pluck(pat[j % 4], 0.9, bright=0.2)
            s = i + int(j * 0.5 * SR); mm = min(len(p), n - s)
            if mm > 0:
                arp[s:s + mm] += p[:mm] * 0.22
        k += 1
    al, ar = MM.pingpong(arp, delay=0.75, fb=0.4, mix=0.4)
    mix = np.stack([L + al, R + ar])
    out = MM.master(mix, wet=0.4)[:, :int(dur * SR)]
    nfo = int(3.0 * SR)
    out[:, -nfo:] *= np.linspace(1, 0, nfo) ** 2
    return out


def write_wav(x: np.ndarray, path: Path):
    x = np.atleast_2d(x)
    pcm = (np.clip(x.T, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[0]); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())


def srt_time(t):
    h, r = divmod(t, 3600); m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("take"); ap.add_argument("out")
    ap.add_argument("--engine", default="piper", choices=["piper", "chatterbox"])
    ap.add_argument("--voice", help="piper: the voice's .onnx (default: voice.json's, from ~/.cache/kitherm/voices)")
    ap.add_argument("--style", default=VOICE["voice"]["style"], choices=list(STYLES), help="piper: the delivery preset")
    ap.add_argument("--ref", help="chatterbox: a recording of the voice to clone (30 s or more, clean)")
    ap.add_argument("--cbx-python", help="chatterbox: the python of the venv it is installed in")
    ap.add_argument("--video", help="mux the mixes onto this cut (made with make_quickstart.py --voice-lengths)")
    ap.add_argument("--music-db", type=float, default=MIX["music_vs_voice_db"], help="the bed's RMS against the voice's, in dB (then ducked ~6 dB more under speech)")
    a = ap.parse_args(argv)
    take, out = Path(a.take), Path(a.out); out.mkdir(parents=True, exist_ok=True)
    ev, events, segs, dur, anchors = timeline(take)
    texts = [t.format(q2_line=q2_line(ev)) for _, t in LINES]
    keep = [i for i, t in enumerate(anchors) if t is not None]
    clips = synth([texts[i] for i in keep], out / "lines" / a.engine, a.engine, find_voice(a.voice) if a.engine == "piper" else None, a.ref, a.cbx_python, a.style)
    clip = dict(zip(keep, clips))
    # the pace: quiet holds between the lines play faster (the same warp make_quickstart.py builds from lines.json)
    lines = [{"tv": anchors[i], "secs": len(clip[i]) / SR, "text": texts[i]} for i in keep
             if anchors[i] not in ("title", "end")]
    (out / "lines.json").write_text(json.dumps(lines, indent=1))
    warp = QS.build_warp(events, segs, dur, QS.load_voice(out / "lines.json"))
    total = QS.T_TITLE + warp.total + QS.T_END
    at = lambda tv: 0.4 if tv == "title" else (QS.T_TITLE + warp.total + 0.4 if tv == "end" else QS.T_TITLE + warp.to_out(tv))  # noqa: E731
    n = int(total * SR)
    voice = np.zeros(n, np.float32)
    srt, prev_end, report = [], 0.0, []
    for i in keep:
        x, t = clip[i], at(anchors[i])
        start = max(t + 0.15, prev_end + QS.VIDEO["pace"]["line_gap_s"])
        if start - t > 0.8:
            report.append(f"{srt_time(start)}  {start - t:.1f} s after its caption: {texts[i]}")
        end = start + len(x) / SR
        s = int(start * SR); m = min(len(x), n - s)
        voice[s:s + m] += x[:m]
        srt.append((start, end, texts[i])); prev_end = end
    sp = voice[np.abs(voice) > 0.01]
    voice *= 10 ** (MIX["voice_rms_db"] / 20) / max(np.sqrt(np.mean(sp ** 2)), 1e-9)
    voice *= min(1.0, 10 ** (MIX["voice_peak_db"] / 20) / max(np.abs(voice).max(), 1e-9))
    write_wav(voice, out / "voiceover.wav")
    (out / "voiceover.srt").write_text("".join(f"{k + 1}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n\n"
                                               for k, (s, e, t) in enumerate(srt)))
    bed = music_bed(total)
    bed = bed / max(np.sqrt(np.mean(bed ** 2)), 1e-9) * 10 ** ((MIX["voice_rms_db"] + a.music_db) / 20)
    write_wav(bed, out / "music_bed.wav")
    env = np.abs(voice); k = int(0.25 * SR)                    # duck the bed ~6 dB more under speech
    env = np.convolve(env, np.ones(k) / k, mode="same")
    duck = 1 - MIX["duck_under_speech"] * np.clip(env / (env.max() * 0.15 + 1e-9), 0, 1)
    duck = np.convolve(duck, np.ones(k) / k, mode="same")
    mix = bed[:, :n] * duck[None, :bed.shape[1]] + voice[None, :]
    mix *= min(1.0, 10 ** (-1 / 20) / max(np.abs(mix).max(), 1e-9))
    write_wav(mix, out / "mix_voice.wav")
    mo = bed * 10 ** (8 / 20); mo *= min(1.0, 10 ** (-1 / 20) / max(np.abs(mo).max(), 1e-9))
    write_wav(mo, out / "mix_music.wav")
    gaps = [b[0] - a_[1] for a_, b in zip(srt, srt[1:])]
    print(f"video {total:.1f} s; {len(srt)} lines; voice ends at {prev_end:.1f} s; longest gap between lines "
          f"{max(gaps):.1f} s; lines.json -> make_quickstart.py --voice-lengths")
    for r in report:
        print("  " + r)
    if a.video:
        v = Path(a.video)
        for tag, wav in (("voice", "mix_voice.wav"), ("music", "mix_music.wav")):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(v), "-i", str(out / wav), "-map", "0:v",
                            "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                            str(out / f"{v.stem}_{tag}.mp4")], check=True)
        print(out / f"{v.stem}_voice.mp4")


if __name__ == "__main__":
    main()
