"""Copper geometry from KiCad itself: `kicad-cli pcb export step`.

KiCad writes the board's copper (zones, pads, tracks, inner layers) as solids,
fused per net (`--fuse-shapes`), in a few seconds and with KiCad's exact
geometry (arcs, custom pads, thermal reliefs). model.py imports that file,
moves it into the model frame and splits it per copper layer; vias stay the
model's own prisms. Needs KiCad 9 or later (inner copper and fusing).

kicad-cli is found from, in order: the KICAD_CLI environment variable or the
"kicad_cli" setting (a path, or a command line such as a container wrapper),
the PATH, then the standard install folders.
"""
from __future__ import annotations

import functools
import glob
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
from pathlib import Path

MIN_MAJOR = 9


def _candidates() -> list[str]:
    sysname = platform.system()
    if sysname == "Darwin":
        return ["/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
                str(Path.home() / "Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli")]
    if sysname == "Windows":
        out = []
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
            if base:
                out += sorted(glob.glob(os.path.join(base, "KiCad", "*", "bin", "kicad-cli.exe")), reverse=True)
        return out
    return ["/usr/bin/kicad-cli", "/usr/local/bin/kicad-cli", "/snap/bin/kicad-cli",
            "/var/lib/flatpak/exports/bin/org.kicad.KiCad"]


def _setting() -> str:
    try:
        from .elmer import load_settings
        return (os.environ.get("KICAD_CLI") or load_settings().get("kicad_cli") or "").strip()
    except Exception:      # noqa: BLE001
        return (os.environ.get("KICAD_CLI") or "").strip()


@functools.lru_cache(maxsize=4)
def _probe(setting: str) -> dict:
    if setting:
        cmds = [[setting]] if Path(setting).expanduser().exists() else [shlex.split(setting)]
        cmds[0][0] = str(Path(cmds[0][0]).expanduser())
    else:
        w = shutil.which("kicad-cli")
        cmds = ([[w]] if w else []) + [[c] for c in _candidates() if Path(c).exists()]
    if not cmds:
        return dict(cmd=None, version=None, major=0, note="kicad-cli not found (install KiCad 9 or later, or set "
                                                          "its location in Tool locations)")
    note = ""
    for cmd in cmds:
        try:
            r = subprocess.run(cmd + ["version"], capture_output=True, text=True, timeout=60)
        except Exception as e:     # noqa: BLE001
            note = f"{' '.join(cmd)} could not be run ({e})"
            continue
        m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", r.stdout + r.stderr)
        if r.returncode == 0 and m:
            major = int(m.group(1))
            ok = major >= MIN_MAJOR
            return dict(cmd=cmd if ok else None, version=m.group(0), major=major, path=" ".join(cmd),
                        note="" if ok else f"kicad-cli {m.group(0)} is too old (KiCad {MIN_MAJOR} or later is needed)")
        note = f"{' '.join(cmd)} did not report a version"
    return dict(cmd=None, version=None, major=0, note=note)


def find_cli() -> dict:
    """{cmd: [...] or None, version, major, note}"""
    return _probe(_setting())


def version_key() -> str:
    """For the mesh fingerprints: the kicad-cli version in use, or 'none'.
    KT_KICAD_CLI_KEY replaces it: a cloud job (cloud.py) sets the value of the
    computer that packed it, whose copper export (copper_kicad.step) comes
    with the job and is used on a machine without kicad-cli."""
    forced = os.environ.get("KT_KICAD_CLI_KEY")
    if forced:
        return forced
    c = find_cli()
    return c["version"] if c["cmd"] else "none"


def export(board_file: Path, out: Path, include_tracks: bool = True, include_zones: bool = True, log=print,
           nets=None) -> Path:
    """Write (or reuse) out/copper_kicad.step: the board's copper, fused per
    net, no board body, no components, via holes filled; only the given nets
    if `nets` is a set. Raises RuntimeError when kicad-cli is unavailable or
    the export fails."""
    cli = find_cli()
    forced = os.environ.get("KT_KICAD_CLI_KEY")      # a cloud job: the export came with it
    version = forced or cli["version"]
    if not cli["cmd"] and not forced:
        raise RuntimeError(cli["note"])
    flags = ["--no-board-body", "--no-components", "--include-pads", "--include-inner-copper", "--fuse-shapes",
             "--fill-all-vias", "--no-extra-pad-thickness"]
    if include_tracks:
        flags.append("--include-tracks")
    if include_zones:
        flags.append("--include-zones")
    if nets is not None:
        # a comma-separated list works (KiCad 10.0.8: "GND,SW,VIN,VOUT"); '|',
        # braces and spaces do not. Names that would be read as a pattern or
        # a separator cannot be passed: then the built-in reader is used.
        bad = [n for n in nets if any(ch in n for ch in ",*?")]
        if bad:
            raise RuntimeError(f"net name(s) {', '.join(bad)} cannot be passed to kicad-cli's net filter")
        if not nets:
            raise RuntimeError("no copper nets selected")
        flags += ["--net-filter", ",".join(sorted(nets))]
    board_file = Path(board_file).resolve()
    key = hashlib.sha1(board_file.read_bytes() + json.dumps([flags, version]).encode()).hexdigest()[:16]
    step, meta = out / "copper_kicad.step", out / "copper_kicad.json"
    try:
        if json.loads(meta.read_text()).get("key") == key and step.exists():
            log(f"copper: KiCad export reused (kicad-cli {version})")
            return step
    except (OSError, ValueError):
        pass
    if not cli["cmd"]:
        raise RuntimeError(f"no KiCad copper export for these settings came with the job, and there is no "
                           f"kicad-cli here ({cli['note']})")
    step.unlink(missing_ok=True)
    meta.unlink(missing_ok=True)
    import time
    t0 = time.time()
    try:
        r = subprocess.run(cli["cmd"] + ["pcb", "export", "step", *flags, "-f", "-o", str(step), str(board_file)],
                           capture_output=True, text=True, timeout=1800, cwd=str(out))
    except Exception as e:     # noqa: BLE001
        raise RuntimeError(f"kicad-cli could not be run ({e})")
    # kicad-cli returns 2 on warnings (e.g. 'BOPAlgo_AlertFaceBuilderUnusedEdges') with a good file
    if not step.exists() or step.stat().st_size == 0:
        tail = " | ".join((r.stdout + r.stderr).strip().splitlines()[-3:])
        raise RuntimeError(f"kicad-cli export failed (exit {r.returncode}): {tail}")
    meta.write_text(json.dumps(dict(key=key, version=cli["version"], flags=flags, board=str(board_file))))
    log(f"copper: exported by kicad-cli {cli['version']} in {time.time() - t0:.0f} s")
    return step
