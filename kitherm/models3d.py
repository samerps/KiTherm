"""Component body sizes from the 3D models referenced in a .kicad_pcb.

Run on request (it reads model files, which takes a while):

    python -m kitherm parts project.thermal.json

For every footprint, the model paths are resolved (${VAR} from the
environment, KiCad's kicad_common.json, the "model_dirs" setting, then the
usual KiCad library folders), the model's bounding box is read
(.step/.stp with Gmsh/OpenCASCADE, .wrl in plain Python) and transformed by
the model's scale / rotate / offset into footprint-local coordinates.
Results go to <output>/parts.json; bounding boxes are cached per model file
in ~/.cache/kicad_thermal/model_bbox.json.

Models embedded in the board file (kicad-embed://) are zstd-compressed.
Reading them needs the `zstandard` package (optional, on
Python < 3.14) or Python 3.14's compression.zstd. If neither is there, those
parts keep their estimated size and a hint is printed; that is never an
error.
"""
from __future__ import annotations

import base64
import glob
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path

from . import kicad, project as P

CACHE = Path.home() / ".cache" / "kicad_thermal" / "model_bbox.json"
_VAR = re.compile(r"\$\{([^}]+)\}")


# ---------------------------------------------------------------- path variables
def _kicad_common_vars() -> dict:
    """Path variables the user defined in KiCad (newest version folder)."""
    roots = [Path.home() / "Library" / "Preferences" / "kicad", Path.home() / ".config" / "kicad"]
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "kicad")
    best = None
    for r in roots:
        for f in glob.glob(str(r / "*" / "kicad_common.json")):
            try:
                ver = tuple(int(x) for x in re.findall(r"\d+", Path(f).parent.name)) or (0,)
            except ValueError:
                ver = (0,)
            if best is None or ver > best[0]:
                best = (ver, f)
    if not best:
        return {}
    try:
        data = json.loads(Path(best[1]).read_text())
        return {k: v for k, v in ((data.get("environment") or {}).get("vars") or {}).items() if v}
    except (OSError, ValueError):
        return {}


def _default_lib_dirs() -> list[Path]:
    c = [Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"),
         Path("/usr/share/kicad/3dmodels"), Path("/usr/local/share/kicad/3dmodels"),
         Path.home() / ".local/share/kicad/3dmodels"]
    for base in ("C:/Program Files/KiCad", "C:/Program Files (x86)/KiCad"):
        c += [Path(p) for p in sorted(glob.glob(f"{base}/*/share/kicad/3dmodels"), reverse=True)]
    return [p for p in c if p.is_dir()]


def path_vars(board_dir: Path) -> dict:
    from .elmer import load_settings
    v = {}
    libs = _default_lib_dirs()
    if libs:
        for n in range(5, 12):
            v[f"KICAD{n}_3DMODEL_DIR"] = str(libs[0])
        v["KISYS3DMOD"] = str(libs[0])
    v.update(_kicad_common_vars())
    v.update({k: val for k, val in (load_settings().get("model_dirs") or {}).items() if val})
    v.update({k: val for k, val in os.environ.items() if k.endswith(("3DMODEL_DIR", "3DMOD"))})
    # boards mix ${KICAD9_3DMODEL_DIR} and ${KICAD10_3DMODEL_DIR}: they point at
    # the same kind of library, so a defined one stands in for the others
    std = [k for k in v if re.fullmatch(r"KICAD\d+_3DMODEL_DIR", k)]
    if std:
        pick = v[sorted(std, key=lambda k: int(re.findall(r"\d+", k)[0]))[-1]]
        for n in range(5, 12):
            v.setdefault(f"KICAD{n}_3DMODEL_DIR", pick)
    v["KIPRJMOD"] = str(board_dir)
    return v


def resolve(path: str, board_dir: Path, vars_: dict) -> tuple[Path | None, str]:
    """(existing file or None, readable reason)."""
    missing = [m for m in _VAR.findall(path) if m not in vars_]
    expanded = _VAR.sub(lambda m: vars_.get(m.group(1), m.group(0)), path)
    p = Path(expanded).expanduser()
    if not p.is_absolute():
        p = board_dir / p
    cands = [p]
    if p.suffix.lower() == ".wrl":
        cands += [p.with_suffix(".step"), p.with_suffix(".stp")]
    elif p.suffix.lower() in (".step", ".stp"):
        cands += [p.with_suffix(".wrl")]
    for c in cands:
        if c.is_file():
            return c, ""
    if missing:
        return None, f"path variable ${{{missing[0]}}} is not defined (set it in Tool locations › 3D model folders)"
    return None, f"file not found: {p}"


# ---------------------------------------------------------------- bounding boxes
def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return {}


def _save_cache(c: dict):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(c))
    except OSError:
        pass


def bbox_wrl(path: Path):
    """Bounding box of all 'point [ ... ]' coordinates (KiCad VRML units =
    0.1 inch, returned in mm)."""
    text = path.read_text(errors="ignore")
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for blk in re.finditer(r"point\s*\[([^\]]*)\]", text):
        nums = [float(x) for x in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", blk.group(1))]
        for i in range(0, len(nums) - 2, 3):
            for k in range(3):
                lo[k] = min(lo[k], nums[i + k])
                hi[k] = max(hi[k], nums[i + k])
    if lo[0] == math.inf:
        return None
    return [v * 2.54 for v in lo] + [v * 2.54 for v in hi]


class StepReader:
    """Reads STEP bounding boxes with Gmsh/OpenCASCADE (one Gmsh session)."""

    def __init__(self):
        from .gmsh_loader import import_gmsh
        self.gmsh = import_gmsh()
        self.gmsh.initialize(readConfigFiles=False)
        self.gmsh.option.setNumber("General.Terminal", 0)
        self.gmsh.option.setNumber("General.Verbosity", 1)
        self.gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)

    def bbox(self, path: Path):
        g = self.gmsh
        g.clear()
        g.model.add("m")
        ents = g.model.occ.importShapes(str(path), highestDimOnly=True)
        g.model.occ.synchronize()
        if not ents:
            return None
        lo, hi = [math.inf] * 3, [-math.inf] * 3
        for dim, tag in ents:
            b = g.model.getBoundingBox(dim, tag)
            for k in range(3):
                lo[k] = min(lo[k], b[k])
                hi[k] = max(hi[k], b[k + 3])
        return lo + hi

    def close(self):
        try:
            self.gmsh.finalize()
        except Exception:      # noqa: BLE001
            pass


def _zstd_decompress(data: bytes):
    try:
        import zstandard
        return zstandard.ZstdDecompressor().decompressobj().decompress(data)
    except ImportError:
        pass
    try:
        from compression import zstd       # Python 3.14+
        return zstd.decompress(data)
    except ImportError:
        return None


def _zstd_compress(data: bytes) -> bytes:
    try:
        import zstandard
        return zstandard.ZstdCompressor(level=19).compress(data)
    except ImportError:
        pass
    try:
        from compression import zstd       # Python 3.14+
        return zstd.compress(data, level=19)
    except ImportError:
        raise RuntimeError("embedding a 3D model needs the zstandard package "
                           "(python -m pip install zstandard)") from None


def embedded_files_block(files: dict, indent: str = "\t") -> str:
    """KiCad 10 `(embedded_files ...)` block for a .kicad_pcb, holding the
    given 3D models ({name: bytes}). Footprints refer to them as
    "kicad-embed://<name>". The data is zstd-compressed and base64-encoded as
    KiCad writes it. The checksum is the SHA-256 of the uncompressed file
    (lower-case hex), which KiCad's loader accepts; KiCad replaces it with its
    own 128-bit hash the next time it saves the board."""
    import hashlib
    i1, i2, i3, i4 = (indent * n for n in (1, 2, 3, 4))
    out = [f"{i1}(embedded_files\n"]
    for name, raw in files.items():
        b64 = base64.b64encode(_zstd_compress(raw)).decode()
        data = f"\n{i4}".join(b64[k:k + 76] for k in range(0, len(b64), 76))
        out.append(f'{i2}(file\n{i3}(name "{name}")\n{i3}(type model)\n{i3}(data |{data}|\n{i3})\n'
                   f'{i3}(checksum "{hashlib.sha256(raw).hexdigest()}")\n{i2})\n')
    out.append(f"{i1})\n")
    return "".join(out)


def _blocks(text: str, start: int, end: int):
    """(name, start, end) of the s-expression blocks directly inside text[start:end]
    (quoted strings and |embedded data| skipped)."""
    i, depth, open_at = start, 0, None
    while i < end:
        c = text[i]
        if c == '"':
            i += 1
            while i < end and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "|":
            i = text.index("|", i + 1)
        elif c == "(":
            depth += 1
            if depth == 1:
                open_at = i
        elif c == ")":
            if depth == 1:
                j = open_at + 1
                while j < end and text[j] not in " \t\n()":
                    j += 1
                yield text[open_at + 1:j], open_at, i + 1
            depth -= 1
        i += 1


_MODEL_ENTRY = ('{i}(model "kicad-embed://{name}"\n{i}\t(offset\n{i}\t\t(xyz 0 0 0)\n{i}\t)\n'
                '{i}\t(scale\n{i}\t\t(xyz 1 1 1)\n{i}\t)\n{i}\t(rotate\n{i}\t\t(xyz 0 0 0)\n{i}\t)\n{i})\n')


def embed_models(proj: dict, out_file: Path, log=print) -> tuple[Path, list]:
    """Write a copy of the board with the STEP part models of the heat sources
    embedded (KiCad's `(embedded_files ...)`, the footprints pointing at
    "kicad-embed://<name>"), so the board carries what the simulation needs
    from the 3D libraries (Export to Colab). Every other byte of the board is
    kept; the original is not changed. Returns (out_file, [(ref, name, how)])."""
    from . import parts3d
    board_file = P.board_path(proj)
    text = board_file.read_text(encoding="utf-8")
    board = P.load_board(proj, board_file)
    new: dict[str, bytes] = {}               # name -> STEP bytes to add
    repath: dict[str, str] = {}              # ref -> embedded name
    done = []
    for src in proj.get("sources", []):
        bm = P.step_model(src)
        fp = board.footprint(src["ref"]) if bm else None
        if fp is None:
            continue
        m = parts3d.find_model(board, board_file.parent, fp, bm.get("file") or None)
        if m["file"] is None:
            raise ValueError(f"{src['ref']}: its 3D model cannot be found here ({m['note']}): pick the STEP file in "
                             "the Part models step, or switch the part back to a box")
        if str(m.get("key") or "").startswith("embed:"):
            done.append((src["ref"], m["key"].split(":")[1], "already in the board"))
            continue
        raw = Path(m["file"]).read_bytes()
        base = Path(bm.get("file") or m["file"]).name
        stem = Path(base).stem
        name = base if base.lower().endswith((".step", ".stp")) else stem + ".step"
        k = 2
        while True:                          # one name per distinct model
            if name in new:
                if new[name] == raw:
                    break
            elif name in board.embedded:
                if _zstd_decompress(base64.b64decode(board.embedded[name])) == raw:
                    break                    # this very model is already embedded
            else:
                new[name] = raw
                break
            name, k = f"{stem}_{k}.step", k + 1
        repath[src["ref"]] = name
        done.append((src["ref"], name, f"{len(raw) / 1e3:.0f} kB"))
    # the footprints: their first (model ...) path, or a new model entry
    root = next(_blocks(text, 0, len(text)))
    edits = []                                  # (start, end, replacement), applied from the end
    for kind, a, b in _blocks(text, root[1] + 1, root[2] - 1):
        if kind != "footprint" or not repath:
            continue
        block = text[a:b]
        ref = next((r for r in repath if f'(property "Reference" "{r}"' in block), None)
        if ref is None:
            continue
        name = repath.pop(ref)
        mi = next(((ka, kb) for kk, ka, kb in _blocks(text, a + 1, b - 1) if kk == "model"), None)
        if mi:
            q0 = text.index('"', mi[0])
            q1 = text.index('"', q0 + 1)
            edits.append((q0, q1 + 1, f'"kicad-embed://{name}"'))
        else:                                # no model yet: one before the footprint's closing line
            line0 = text.rfind("\n", 0, b - 1) + 1
            indent = text[line0:b - 1]
            edits.append((line0, line0, _MODEL_ENTRY.format(i=indent + "\t", name=name)))
    if repath:
        raise ValueError(f"no footprint for {', '.join(repath)} in {board_file.name}")
    if new:
        ef = next(((a, b) for kind, a, b in _blocks(text, root[1] + 1, root[2] - 1) if kind == "embedded_files"), None)
        block = embedded_files_block(new)
        if ef:                                  # add the files to the board's block
            inner = block[block.index("\n") + 1:block.rstrip().rindex("\n") + 1]
            close = text.rfind("\n", 0, ef[1] - 1) + 1
            edits.append((close, close, inner))
        else:
            close = text.rfind("\n", 0, root[2] - 1) + 1
            edits.append((close, close, block))
    for a, b, rep in sorted(edits, reverse=True):
        text = text[:a] + rep + text[b:]
    out_file = Path(out_file)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(text, encoding="utf-8")
    for ref, name, how in done:
        log(f"3D model of {ref}: {name} ({how})")
    log(f"board with the 3D models embedded: {out_file} ({out_file.stat().st_size / 1e6:.1f} MB)")
    return out_file, done


# ---------------------------------------------------------------- transform
def _rot(v, axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    x, y, z = v
    if axis == 0:
        return (x, y * c - z * s, y * s + z * c)
    if axis == 1:
        return (x * c + z * s, y, -x * s + z * c)
    return (x * c - y * s, x * s + y * c, z)


def place(bb, model, side):
    """Model bbox (model frame: mm, y up, z up from the board) -> footprint-
    local box (x right, y down) and height above (or below) the board."""
    sx, sy, sz = model["scale"]
    rx, ry, rz = model["rotate"]
    ox, oy, oz = model["offset"]
    pts = []
    for x in (bb[0], bb[3]):
        for y in (bb[1], bb[4]):
            for z in (bb[2], bb[5]):
                p = (x * sx, y * sy, z * sz)
                # KiCad applies the model rotation as -X, then -Y, then -Z
                p = _rot(p, 0, -rx)
                p = _rot(p, 1, -ry)
                p = _rot(p, 2, -rz)
                pts.append((p[0] + ox, p[1] + oy, p[2] + oz))
    xs = [p[0] for p in pts]
    ys = [-p[1] for p in pts]                 # model y is up; footprint y is down
    zs = [p[2] for p in pts]
    if side == "bottom":
        # the file already stores bottom footprints mirrored; the model is
        # flipped through the board, so its height is measured downwards
        ys = [-y for y in ys]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return dict(w=x1 - x0, h=y1 - y0, cx=(x0 + x1) / 2, cy=(y0 + y1) / 2,
                t=max(0.0, max(zs)), zmin=min(zs))


# ---------------------------------------------------------------- main entry
def read_parts(proj: dict, log=print) -> dict:
    board_file = P.board_path(proj)
    board = P.load_board(proj, board_file)
    bdir = board_file.parent
    vars_ = path_vars(bdir)
    cache = _load_cache()
    step = None
    out, found, missing, skipped = {}, 0, 0, 0
    hints = set()
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="kt_embed_"))
    log(f"reading 3D models for {len(board.footprints)} footprints ...")
    try:
        for f in board.footprints:
            if not f.ref:
                continue
            if not f.models:
                out[f.ref] = dict(source="no 3D model in the footprint")
                continue
            boxes, notes = [], []
            for m in f.models:
                path = m["path"]
                if path.startswith("kicad-embed://"):
                    name = path[len("kicad-embed://"):]
                    data = board.embedded.get(name)
                    if not data:
                        notes.append(f"embedded model {name} not found in the board file")
                        continue
                    raw = _zstd_decompress(base64.b64decode(data))
                    if raw is None:
                        notes.append("embedded model: install zstandard to read it")
                        hints.add("Some models are embedded in the board file. To read them, "
                                  "install zstandard (python -m pip install zstandard); those parts keep "
                                  "their estimated size otherwise.")
                        skipped += 1
                        continue
                    fpath = tmp / name.replace("/", "_")
                    fpath.write_bytes(raw)
                    key = f"embed:{name}:{len(data)}"
                else:
                    fpath, why = resolve(path, bdir, vars_)
                    if fpath is None:
                        notes.append(why)
                        continue
                    st = fpath.stat()
                    key = f"{fpath.resolve()}:{st.st_mtime_ns}:{st.st_size}"
                bb = cache.get(key)
                if bb is None:
                    try:
                        if fpath.suffix.lower() == ".wrl":
                            bb = bbox_wrl(fpath)
                        else:
                            if step is None:
                                step = StepReader()
                            bb = step.bbox(fpath)
                    except Exception as e:     # noqa: BLE001
                        notes.append(f"could not read {fpath.name}: {e}")
                        continue
                    if bb:
                        cache[key] = bb
                if not bb:
                    notes.append(f"{fpath.name} has no geometry")
                    continue
                boxes.append((place(bb, m, f.side), fpath.name))
            if boxes:
                x0 = min(b["cx"] - b["w"] / 2 for b, _ in boxes)
                x1 = max(b["cx"] + b["w"] / 2 for b, _ in boxes)
                y0 = min(b["cy"] - b["h"] / 2 for b, _ in boxes)
                y1 = max(b["cy"] + b["h"] / 2 for b, _ in boxes)
                out[f.ref] = dict(w=round(x1 - x0, 4), h=round(y1 - y0, 4), cx=round((x0 + x1) / 2, 4),
                                  cy=round((y0 + y1) / 2, 4), t=round(max(b["t"] for b, _ in boxes), 4),
                                  source="3D model: " + ", ".join(n for _, n in boxes))
                found += 1
                log(f"  {f.ref:>6}: {out[f.ref]['w']:.2f} x {out[f.ref]['h']:.2f} x {out[f.ref]['t']:.2f} mm  ({out[f.ref]['source'][10:]})")
            else:
                out[f.ref] = dict(source="; ".join(notes) or "model not readable")
                missing += 1
                log(f"  {f.ref:>6}: {out[f.ref]['source']}")
    finally:
        if step:
            step.close()
        _save_cache(cache)
        for p_ in tmp.glob("*"):
            p_.unlink()
        tmp.rmdir()
    for h in hints:
        log("note: " + h)
    summary = (f"{found} parts sized from 3D models, {missing} not found, "
               f"{sum(1 for v in out.values() if v.get('source', '').startswith('no 3D'))} without a model"
               f" ({time.time() - t0:.0f} s)")
    log(summary)
    res = dict(board=str(board_file), parts=out, summary=summary, hints=sorted(hints),
               vars={k: v for k, v in vars_.items() if k != "KIPRJMOD"})
    od = P.output_dir(proj)
    od.mkdir(parents=True, exist_ok=True)
    (od / "parts.json").write_text(json.dumps(res, indent=1))
    return res


def load_parts(proj: dict) -> dict:
    try:
        return json.loads((P.output_dir(proj) / "parts.json").read_text())
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    print(json.dumps(path_vars(Path.cwd()), indent=1))
    sys.exit(0)
