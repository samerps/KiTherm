"""Command-line helpers for scripted and agent-driven runs (issue #29):
heat sources by reference (`kitherm sources`), currents by pad
(`kitherm current`), temperature limits with a pass/fail exit code
(`kitherm report --limit`), and the short log (`--quiet`)."""
from __future__ import annotations

import fnmatch
import re

from . import project as P

# a reference range: Q1-Q8 or Q1-8 (the same prefix at both ends)
_RANGE = re.compile(r"^([A-Za-z_]+)(\d+)-(?:([A-Za-z_]+))?(\d+)$")


def match_refs(spec: str, refs: list[str]) -> tuple[list[str], list[str]]:
    """The references in refs that spec names, in board order, and the parts
    of spec that matched none. spec: comma- or space-separated references,
    wildcards (Q*, U?) and ranges (Q1-Q8 or Q1-8), case-insensitive."""
    words = [w for w in re.split(r"[,\s]+", spec or "") if w]
    picked, unmatched = [], []
    for w in words:
        m = _RANGE.match(w)
        if m and (m.group(3) is None or m.group(3).lower() == m.group(1).lower()):
            pre, a, b = m.group(1), int(m.group(2)), int(m.group(4))
            want = {f"{pre}{i}".lower() for i in range(min(a, b), max(a, b) + 1)}
            hit = [r for r in refs if r.lower() in want]
        else:
            hit = [r for r in refs if fnmatch.fnmatchcase(r.lower(), w.lower())]
        if not hit:
            unmatched.append(w)
        picked += [r for r in hit if r not in picked]
    order = {r: i for i, r in enumerate(refs)}
    return sorted(picked, key=order.get), unmatched


def _body_from_parts(proj: dict, src: dict) -> None:
    """As the browser does: a size read from the part's 3D model (Read sizes
    from 3D models, parts.json) replaces the outline estimate, thickness
    included; a thickness typed in the Board step (parts_override) wins."""
    from . import models3d
    ref = src["ref"]
    m = ((models3d.load_parts(proj) or {}).get("parts") or {}).get(ref) or {}
    if m.get("w") is not None:
        src["body"].update(w=round(float(m["w"]), 4), h=round(float(m["h"]), 4),
                           cx=round(float(m["cx"]), 4), cy=round(float(m["cy"]), 4), t=round(float(m["t"]), 4))
    o = (proj.get("parts_override") or {}).get(ref) or {}
    if o.get("t") not in (None, ""):
        src["body"]["t"] = float(o["t"])


def add_sources(proj: dict, board, spec: str, power: float = 1.0, preset: str | None = None) -> dict:
    """Add the footprints spec names as heat sources (the browser's "add by
    reference"). Already a source: left as it is (use set_sources).
    Returns dict(added, skipped, unmatched)."""
    if preset and preset not in P.SOURCE_PRESETS:
        raise ValueError(f"unknown type '{preset}': one of {', '.join(P.SOURCE_PRESETS)}")
    fps = {f.ref: f for f in board.footprints if f.ref}
    refs, unmatched = match_refs(spec, list(fps))
    have = {s["ref"] for s in proj.get("sources") or []}
    added, skipped = [], []
    outline = P.body_outline(proj)
    for r in refs:
        if r in have:
            skipped.append(r)
            continue
        f = fps[r]
        pre = preset or ("bare_die" if re.search("die", f.lib_id or "", re.I) else "smd_package")
        s = P.new_source(f, pre, float(power), outline=outline)
        _body_from_parts(proj, s)
        proj.setdefault("sources", []).append(s)
        added.append(r)
    return dict(added=added, skipped=skipped, unmatched=unmatched)


def set_sources(proj: dict, spec: str, power: float) -> dict:
    """Set the power of the heat sources spec names (a 3D part model's heat-
    making solids scale with it). Returns dict(changed, unmatched)."""
    srcs = proj.get("sources") or []
    refs, unmatched = match_refs(spec, [s["ref"] for s in srcs])
    for s in srcs:
        if s["ref"] in refs:
            P.set_source_power(s, float(power))
    return dict(changed=refs, unmatched=unmatched)


def remove_sources(proj: dict, spec: str) -> dict:
    srcs = proj.get("sources") or []
    refs, unmatched = match_refs(spec, [s["ref"] for s in srcs])
    proj["sources"] = [s for s in srcs if s["ref"] not in refs]
    return dict(removed=refs, unmatched=unmatched)


def set_current(proj: dict, net: str, words: list[str], kind: str = "dc") -> dict:
    """Set a net's current: words are PAD=AMPS (into the copper; "rest" for
    what the others leave), kind "dc" or "ripple" (amps RMS). Replaces the
    net's entry of that kind. Returns the entry."""
    pads = []
    for w in words:
        if "=" not in w:
            raise ValueError(f"'{w}': write it as PAD=AMPS, e.g. L4.2=10, or PAD=rest")
        name, a = w.rsplit("=", 1)
        try:
            pads.append(dict(pad=name.strip(), A="rest" if a.strip().lower() == "rest" else float(a)))
        except ValueError:
            raise ValueError(f"'{w}': '{a}' is not a number of amps") from None
    e = dict(net=net, kind=kind, pads=pads)
    cur = proj.setdefault("currents", [])
    same = [i for i, x in enumerate(cur) if x.get("net") == net and x.get("kind", "dc") == kind]
    if same:
        cur[same[0]] = e
    else:
        cur.append(e)
    return e


def remove_current(proj: dict, net: str) -> int:
    """Remove a net's currents, DC and ripple. Returns how many there were."""
    cur = proj.get("currents") or []
    left = [e for e in cur if e.get("net") != net]
    if left:
        proj["currents"] = left
    else:
        proj.pop("currents", None)
    return len(cur) - len(left)


# ---------------------------------------------------------------- limits

def parse_limits(specs: list[str] | None) -> list[tuple[str, float]]:
    """--limit "Q*=125,U1=100" (the flag may repeat): [(pattern, Tmax C)].
    The first pattern that matches a source sets its limit."""
    out = []
    for spec in specs or []:
        for part in re.split(r"[,\s]+", spec.strip()):
            if not part:
                continue
            if "=" not in part:
                raise ValueError(f"limit '{part}': write it as REF=TEMPERATURE, e.g. Q*=125")
            pat, val = part.split("=", 1)
            try:
                out.append((pat.strip(), float(val)))
            except ValueError:
                raise ValueError(f"limit '{part}': '{val}' is not a temperature in C") from None
    return out


def check_limits(sources: list[dict], limits: list[tuple[str, float]]) -> dict:
    """Each source's limit (the first matching pattern) and whether its Tmax
    is within it. A pattern that matches no source is an error: a typo must
    not pass silently. Returns dict(rows, ok, unmatched)."""
    refs = [s["ref"] for s in sources]
    unmatched = [p for p, _ in limits if not match_refs(p, refs)[0]]
    rows = []
    for s in sources:
        lim = next((v for p, v in limits if s["ref"] in match_refs(p, refs)[0]), None)
        rows.append(dict(ref=s["ref"], T_max_C=s["T_max_C"], limit_C=lim,
                         margin_K=None if lim is None else lim - s["T_max_C"],
                         ok=None if lim is None else bool(s["T_max_C"] <= lim)))
    ok = not unmatched and all(r["ok"] is not False for r in rows)
    return dict(rows=rows, ok=ok, unmatched=unmatched)


# ---------------------------------------------------------------- short log

_KEEP = re.compile(r"warn|error|failed|failure|problem|not physical|refus|"
                   r"^\[\s*\d+ s\] mesh: \d|geometry ready|^case \S+: .* W in|results ->", re.I)


def keep_quiet(msg: str) -> bool:
    """--quiet: the lines worth reading (problems, the mesh and energy
    summaries); progress lines are left out."""
    return bool(_KEEP.search(str(msg)))
