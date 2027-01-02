"""Command line.

    python -m kitherm [ui] [board.kicad_pcb | project.thermal.json] [--port 8765] [--no-browser]
    python -m kitherm init  board.kicad_pcb          # write a default project file
    python -m kitherm check project.thermal.json     # validate the project
    python -m kitherm build project.thermal.json     # Gmsh model + mesh
    python -m kitherm solve project.thermal.json [--case NAME]
    python -m kitherm report project.thermal.json [--case NAME] [--json] [--limit "Q*=125,U1=100"]
    python -m kitherm run   project.thermal.json [--case NAME] [--json] [--limit ...]   # build (if needed) + solve + report
       --method voxel|mesh (build, solve, run): the project's "method" for this run;
       voxel = a rectilinear grid solved on the GPU (Apple Metal), no Gmsh mesh
    python -m kitherm sources project.thermal.json [list]               # the heat sources
    python -m kitherm sources project.thermal.json add Q1-Q8 [--power W] [--type PRESET]
    python -m kitherm sources project.thermal.json set "Q*" --power W   # change their power
    python -m kitherm sources project.thermal.json remove U3,U4
       references: comma-separated, wildcards (Q*, U?) and ranges (Q1-Q8)
       --limit: each source's Tmax limit in C (the first matching pattern
       applies); exit code 0 within every limit, 3 over a limit, 2 a limit
       that names no source, 1 any other error. --json: the report as JSON
       on stdout (the log goes to stderr). --quiet: problems and summaries only.
    python -m kitherm current project.thermal.json [--temp C] [--size MM] [--json]
       voltage drop and copper loss of the nets with a current (no thermal solve)
    python -m kitherm current project.thermal.json set NET PAD=AMPS PAD=rest [--ripple]
       amps into the copper at each pad (L4.2=10; negative: out of it; rest: what
       the others leave); --ripple: amps RMS, beside the net's DC
    python -m kitherm current project.thermal.json list | remove NET
    python -m kitherm adapt project.thermal.json [--case NAME] [--passes N] [--again]   # adaptive mesh: coarse start, refine, re-solve (reuses an up-to-date adapted mesh unless --again)
    python -m kitherm coupling project.thermal.json [--case NAME]   # thermal coupling matrix (one solve per source)
    python -m kitherm network project.thermal.json [--case NAME]    # thermal network per source (Rth jc, solder, PCB, ...)
    python -m kitherm sweep project.thermal.json [--case NAME] --param ID --values 1,2,3   # parameter sweep
    python -m kitherm report-pdf project.thermal.json [--case NAME]   # PNG plots + report.pdf (needs matplotlib)
    python -m kitherm vias project.thermal.json [--all]   # 2D cells of the via types (materials.via_model; --all: every type)
    python -m kitherm parts project.thermal.json     # component sizes from the 3D models
    python -m kitherm clean project.thermal.json [--all]   # free disk space
    python -m kitherm blender-export project.thermal.json [--case NAME]
    python -m kitherm part-inspect project.thermal.json REF [--file F.step] [--split JSON]
                                                           # list the solids of a part's STEP model
    python -m kitherm env [--json]                   # what is installed and missing, with how to add it
    python -m kitherm version                        # version, build number and date
    python -m kitherm update [--check]               # is there a newer release; install it (uv installs)
    python -m kitherm stamp                          # write build.json (the package build does this itself)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import project as P


LOG = dict(quiet=False, stderr=False)       # --quiet; --json (the log goes to stderr, stdout is the JSON)


def _log(msg):
    if LOG["quiet"]:
        from .cli_tools import keep_quiet
        if not keep_quiet(msg):
            return
    print(msg, flush=True, file=sys.stderr if LOG["stderr"] else sys.stdout)


def _load(path):
    path = Path(path)
    if path.suffix == ".kicad_pcb":
        pp = P.project_path_for(path)
        if not pp.exists():
            sys.exit(f"no project file {pp}; run 'init' or use the UI first")
        path = pp
    return P.load(path)


def _need(module, hint):
    import importlib.util
    if importlib.util.find_spec(module) is None:
        sys.exit(f"{module} is not installed for {sys.executable}. {hint}")


def cmd_clean(proj, everything=False):
    from . import cleanup
    if not everything:
        for it in cleanup.items(proj):
            _log(f"  {'x' if it['safe'] else ' '} {it['size'] / 1e6:9.1f} MB  {it['label']}")
    r = cleanup.clean(proj, everything=everything)
    _log(f"freed {r['freed'] / 1e6:.1f} MB ({len(r['removed'])} items)")


def cmd_blender_export(proj, case):
    from . import blender_export
    f = blender_export.export(proj, case, log=_log)
    _log(f"written {f}")
    from .voxel.case import is_voxel
    if is_voxel(P.output_dir(proj) / P.safe(case or proj.get("case") or "baseline")) or P.method(proj) == "voxel":
        _log("the Coil EM viewer's file (coilsim_view.npz) is written for mesh cases only")
        return
    f2 = blender_export.export_coilsim(proj, case, log=_log)
    _log(f"written for the Coil EM viewer {f2}")


def cmd_parts(proj):
    from . import models3d
    models3d.read_parts(proj, log=_log)


def cmd_build(proj):
    if P.method(proj) == "voxel":
        _log("voxel method: the grid is built with each solve; there is no mesh to build")
        return
    from .gmsh_loader import import_gmsh
    from .version import text
    _log(f"kitherm {text()}")
    try:
        import_gmsh()
    except ImportError as e:
        sys.exit(str(e))
    from . import model
    errs = P.validate(proj)
    if errs:
        sys.exit("project problems:\n  " + "\n  ".join(errs))
    model.build(proj, log=_log)


def cmd_solve(proj, case):
    if P.method(proj) == "voxel":
        return cmd_solve_voxel(proj, case)
    from . import elmer
    from .version import text
    _log(f"kitherm {text()}")
    errs = P.validate(proj)
    if errs:
        sys.exit("project problems:\n  " + "\n  ".join(errs))
    try:
        elmer.solve(proj, case, log=_log)
    except RuntimeError as e:
        sys.exit(str(e))


def cmd_solve_voxel(proj, case):
    from .version import text
    from .current.heat import Runaway
    from .voxel import VoxelUnavailable
    _log(f"kitherm {text()}")
    errs = P.validate(proj)
    if errs:
        sys.exit("project problems:\n  " + "\n  ".join(errs))
    from .voxel.solve import run
    try:
        run(proj, case, log=_log)
    except (VoxelUnavailable, Runaway) as e:
        sys.exit(f"error: {e}")


def cmd_report(proj, case, as_json=False, limits=None):
    _need("numpy", "Install it with:  python -m pip install numpy")
    from . import results
    from .cli_tools import check_limits, parse_limits
    try:
        lims = parse_limits(limits)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
    case = P.safe(case or proj.get("case") or "baseline")
    if not (P.output_dir(proj) / case / "case.json").exists():
        sys.exit(f"no results for case '{case}': solve it first (kitherm run)")
    c = results.open_case(P.output_dir(proj), case)
    r = c.analyse()
    if r.get("problems"):
        try:
            results.check(r)
        except RuntimeError as e:
            sys.exit(f"error: {e}")
    chk = check_limits(r["sources"], lims) if lims else None
    if as_json:
        out = dict(case=case, power_in_W=r["power_in_W"], heat_out_W=r["heat_out_W"],
                   energy_error_pct=r["energy_error_pct"], T_ref_C=r["T_ref_C"],
                   sources=[dict(ref=s["ref"], power_W=s["power_W"], T_max_C=s["T_max_C"], rise_K=s["rise_K"],
                                 rth_K_per_W=s["rth_K_per_W"],
                                 **({k: row[k] for k in ("limit_C", "margin_K", "ok")} if chk else {}))
                            for s, row in zip(r["sources"], (chk or {}).get("rows") or [{}] * len(r["sources"]))],
                   boundaries=[dict(name=b["name"], heat_out_W=b["heat_out_W"]) for b in r["boundaries"]],
                   notes=r.get("notes") or [], results=str(c.dir / "results.json"))
        if r.get("copper"):
            from .current import heat
            out["copper_loss_W"] = r["copper"]["loss_W"]
            out["copper"] = heat.summary(r["copper"])
        if chk:
            out.update(ok=chk["ok"], unmatched_limits=chk["unmatched"])
        print(json.dumps(_rounded(out), indent=1, default=float), flush=True)
        _limits_exit(chk)
        return
    LOG["quiet"] = False                       # the report is the result: printed in full, also with --quiet
    err = "-" if r["energy_error_pct"] is None else f"{r['energy_error_pct']:+.2f} %"
    how = {"elmer": f"{'SPARTA' if r.get('engine') == 'own' else 'Elmer'} reaction heat",
           "boundary law": "boundary laws"}.get(r.get("energy_from"), r.get("energy_from") or "gradient estimate")
    _log(f"case {case}: {r['power_in_W']:.3f} W in, {r['heat_out_W']:.3f} W out "
         f"(energy error {err}, {how}), reference {r['T_ref_C']:.1f} C")
    for n in r.get("notes") or []:
        _log(f"  note: {n}")
    for s in r["sources"]:
        rth = f"{s['rth_K_per_W']:.2f} K/W" if s["rth_K_per_W"] is not None else "-"
        _log(f"  {s['ref']:>8}: {s['power_W']:.3f} W  Tmax {s['T_max_C']:.2f} C  rise {s['rise_K']:.2f} K  Rth {rth}")
        for so in s.get("solids") or []:
            _log(f"  {'':>8}    {so['name']}: {so['power_W']:.3f} W  Tmax {so['T_max_C']:.2f} C  mean {so['T_mean_C']:.2f} C")
    for b in r["boundaries"]:
        _log(f"  boundary '{b['name']}': {b['heat_out_W']:.3f} W out")
    _log(f"results -> {c.dir / 'results.json'}")
    if chk:
        for row in chk["rows"]:
            if row["limit_C"] is not None:
                print(f"  {'PASS' if row['ok'] else 'FAIL'} {row['ref']:>8}: Tmax {row['T_max_C']:.2f} C, "
                      f"limit {row['limit_C']:g} C ({row['margin_K']:+.2f} K)", flush=True)
        for p in chk["unmatched"]:
            print(f"  ERROR limit '{p}' names no heat source", flush=True)
        print("PASS: every source within its limit" if chk["ok"] else "FAIL", flush=True)
    _limits_exit(chk)


def _rounded(x, nd=4):
    """Floats to nd decimals for the JSON report (44.384426500000002 -> 44.3844)."""
    if isinstance(x, float):
        return round(x, nd)
    if isinstance(x, dict):
        return {k: _rounded(v, nd) for k, v in x.items()}
    if isinstance(x, list):
        return [_rounded(v, nd) for v in x]
    return x


def _limits_exit(chk):
    """The exit code of a report with --limit: 0 within every limit, 3 over
    one, 2 a limit that names no heat source."""
    if chk and chk["unmatched"]:
        sys.exit(2)
    if chk and not chk["ok"]:
        sys.exit(3)


def cmd_sources(proj, words, power=None, preset=None):
    """`kitherm sources PROJECT [list | add REFS | set REFS --power W | remove REFS]`."""
    from . import cli_tools as T
    act, spec = (words[0] if words else "list"), " ".join(words[1:])
    if act not in ("list", "add", "set", "remove"):
        sys.exit(f"sources: '{act}' is not one of list, add, set, remove")
    if act != "list" and not spec:
        sys.exit(f"sources {act}: name the references, e.g. Q1-Q8, Q*, U1,U2")
    try:
        if act == "add":
            r = T.add_sources(proj, P.load_board(proj), spec, 1.0 if power is None else power, preset)
            if r["added"]:
                print(f"added {', '.join(r['added'])} ({1.0 if power is None else power:g} W each)")
            if r["skipped"]:
                print(f"already heat sources (use 'sources set'): {', '.join(r['skipped'])}")
        elif act == "set":
            if power is None:
                sys.exit("sources set: give --power W")
            r = T.set_sources(proj, spec, power)
            if r["changed"]:
                print(f"set {', '.join(r['changed'])} to {power:g} W")
        elif act == "remove":
            r = T.remove_sources(proj, spec)
            if r["removed"]:
                print(f"removed {', '.join(r['removed'])}")
        else:
            r = {}
    except ValueError as e:
        sys.exit(f"sources {act}: {e}")
    if r.get("unmatched"):
        print(f"no match: {', '.join(r['unmatched'])}", file=sys.stderr)
    if act != "list":
        if any(r.get(k) for k in ("added", "changed", "removed")):
            P.save(proj, proj["_path"])
        elif r.get("unmatched"):
            sys.exit(1)
    srcs = proj.get("sources") or []
    print(f"{len(srcs)} heat source(s), {sum(P.source_power(s) for s in srcs):g} W in all" + (":" if srcs else ""))
    for s in srcs:
        b = s["body"]
        print(f"  {s['ref']:>8}  {P.source_power(s):g} W  {s.get('preset', '')}  "
              f"{float(b['w']):.2f} x {float(b['h']):.2f} x {float(b['t']):.2f} mm"
              + ("  (3D part model)" if P.step_model(s) else ""))


def cmd_current(proj, words, T=20.0, size=None, ripple=False, as_json=False, save=False):
    """`kitherm current PROJECT [list | set NET PAD=AMPS ... | remove NET]`;
    with no word: solve them."""
    from . import cli_tools as C
    from .current import run as R
    from .current import spec, view
    act = words[0] if words else "solve"
    if size is not None and size <= 0:
        sys.exit("current: --size must be above 0")
    if act not in ("solve", "list", "set", "remove") or (act in ("set", "remove") and len(words) < 2):
        sys.exit("current: use  list,  set NET PAD=AMPS PAD=rest [--ripple]  or  remove NET")
    try:
        if act == "solve":
            r = (view.check if save else R.run)(proj, T, size or R.SIZE, log=_log)
            print(json.dumps(r, indent=1, default=float) if as_json else R.text(r), flush=True)
            return
        if act == "set":
            e = C.set_current(proj, words[1], words[2:], "ripple" if ripple else "dc")
            errs = spec.validate(dict(currents=[e]), P.load_board(proj))
            if errs:
                sys.exit("current set: " + "\n  ".join(errs))
        elif act == "remove" and not C.remove_current(proj, words[1]):
            sys.exit(f"current remove: no current is set on net {words[1]}")
        if act != "list":
            P.save(proj, proj["_path"])
        for e in proj.get("currents") or []:
            print(f"{spec.label(e)}: " + ", ".join(f"{p['pad']} {a:+g}A" for p, a in zip(e["pads"], spec.amps(e)))
                  + ("" if e.get("enabled", True) else "  (off)"))
        if not proj.get("currents"):
            print("no currents")
    except (ValueError, RuntimeError) as e:
        sys.exit(f"error: {e}")


def cmd_adapt(proj, case, passes=None, again=False):
    from .gmsh_loader import import_gmsh
    from .version import text
    from . import adapt
    _log(f"kitherm {text()}")
    if P.method(proj) == "voxel":         # the voxel method: a grid check (finer grids until Tmax settles)
        from .voxel import VoxelUnavailable
        from .voxel import refine
        errs = P.validate(proj)
        if errs:
            sys.exit("project problems:\n  " + "\n  ".join(errs))
        try:
            refine.run(proj, _case_name(proj, case), passes, log=_log)
        except (VoxelUnavailable, RuntimeError, ValueError) as e:
            sys.exit(f"error: {e}")
        return
    try:
        import_gmsh()
    except ImportError as e:
        sys.exit(str(e))
    errs = P.validate(proj)
    if errs:
        sys.exit("project problems:\n  " + "\n  ".join(errs))
    try:
        adapt.run(proj, case, passes, log=_log, again=again)
    except RuntimeError as e:
        sys.exit(str(e))


def cmd_grid(proj, case, check=False, as_json=False):
    """The voxel grid's automatic cell size and why (no GPU needed); with
    --check, solve the case on grids x 1.5 and x 0.75 as well and estimate the
    grid error (kitherm.voxel.refine.check)."""
    from .voxel import VoxelUnavailable, autosize, refine, solve as VS
    if check:
        _log(f"kitherm {__import__('kitherm.version', fromlist=['text']).text()}")
        errs = P.validate(dict(proj, method="voxel"))
        if errs:
            sys.exit("project problems:\n  " + "\n  ".join(errs))
        try:
            r = refine.check(dict(proj, method="voxel"), _case_name(proj, case), log=_log)
        except (VoxelUnavailable, RuntimeError, ValueError) as e:
            sys.exit(f"error: {e}")
        if as_json:
            print(json.dumps(r, indent=1))
        return
    s = VS.settings(proj, resolve=False)
    a = autosize.choose(proj, settings={k: v for k, v in s.items() if k != "cell_mm"})
    if as_json:
        print(json.dumps(dict(a, project_cell_mm=s["cell_mm"]), indent=1, default=str))
        return
    print(autosize.summary(a))
    if s["cell_mm"] != "auto":
        print(f"(the project sets cell_mm = {s['cell_mm']:g} mm, so its runs use that)")
    for f in a["features"]:
        print(f"  {f['ref']:>8}  {f['kind']:7s} {f['width_mm']:7.3f} mm -> {f['cell_mm']:.3f} mm  {f['why']}")
    print(f"  budget: {a['max_cells'] / 1e6:.1f} M cells ({a['max_cells_why']})")


def _case_name(proj, case):
    return P.safe(case or proj.get("case") or "baseline")


def cmd_coupling(proj, case):
    from . import analysis
    try:
        analysis.coupling(proj, _case_name(proj, case), log=_log)
    except (RuntimeError, FileNotFoundError) as e:
        sys.exit(str(e))


def cmd_network(proj, case):
    from . import analysis
    try:
        analysis.network(proj, _case_name(proj, case), log=_log)
    except (RuntimeError, FileNotFoundError) as e:
        sys.exit(str(e))


def cmd_sweep(proj, case, param=None, values=None):
    from . import analysis
    case = _case_name(proj, case)
    if not param:                 # the project's Solve step settings (solver.study.sweep)
        sw = ((proj.get("solver") or {}).get("study") or {}).get("sweep") or {}
        param, vals = sw.get("param"), [float(v) for v in sw.get("values") or []]
        if not param:
            sys.exit("no sweep set up: choose Parameter sweep in the Solve step, or give --param and --values")
    else:
        vals = [float(v) for v in str(values or "").replace(";", ",").split(",") if v.strip()]
    try:
        analysis.sweep(proj, case, param, vals, log=_log)
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        sys.exit(str(e))


def cmd_report_pdf(proj, case):
    from . import report
    try:
        files = report.export(proj, _case_name(proj, case), log=_log)
    except (RuntimeError, ImportError, FileNotFoundError) as e:
        sys.exit(str(e))
    _log(f"report: {len(files)} file(s) in {files[0].parent if files else '-'}")


def cmd_run(proj, case, as_json=False, limits=None):
    if P.method(proj) == "voxel":
        cmd_solve_voxel(proj, case)
        cmd_report(proj, case, as_json, limits)
        return
    from . import model
    import json as _j
    info = P.output_dir(proj) / "model.json"
    m = _j.loads(info.read_text()) if info.exists() else {}
    fresh = bool(m.get("elements")) and m.get("hash") == model.geometry_hash(proj, P.board_path(proj))
    if fresh:
        _log("mesh is up to date, skipping build")
    else:
        cmd_build(proj)
    cmd_solve(proj, case)
    cmd_report(proj, case, as_json, limits)


def cmd_airflow(proj, case=None, mesh_only=False, loop=False, frozen=False, buoyancy=False):
    """Forced air (in development): the air box around the board, its mesh,
    the flow (Elmer, once) and, with --case, the one-way air check at that
    case's board temperatures. buoyancy: the project's airflow.buoyancy
    turned on for this run."""
    from . import airbox
    from .current.heat import Runaway
    try:
        _cmd_airflow(airbox, proj, case, mesh_only, loop, frozen, buoyancy)
    except (airbox.FlowNotSettled, Runaway) as e:
        print(f"ERROR: {e}", flush=True)       # the browser shows this line (Run step)
        sys.exit(3)


def _cmd_airflow(airbox, proj, case, mesh_only, loop, frozen, buoyancy):
    if buoyancy:
        proj = dict(proj, airflow=dict(proj.get("airflow") or {}, buoyancy=True))
    if frozen:
        s = airbox.run_frozen(proj, P.safe(case or proj.get("case") or "airflow"), log=_log)
        print(json.dumps(s, indent=1, default=float))
        return
    if loop:
        s = airbox.run_board_loop(proj, P.safe(case or "airflow"), log=_log)
        print(json.dumps({k: v for k, v in s.items() if k not in ("h_tiles", "T_tiles", "q_tiles", "history")},
                         indent=1, default=float))
        return
    s = airbox.run(proj, case, mesh_only=mesh_only, log=_log)
    print(json.dumps({k: v for k, v in s.items() if k != "settings"}, indent=1, default=float))


def cmd_vias(proj, everything=False):
    from . import via_cell
    via_cell.compute_project(proj, everything=everything)
    for r in via_cell.table(proj):
        k = f"{r['k_cal']:.1f}" if r["k_cal"] else "-"
        print(f"{r['key']:22s} {r['kind']:8s} {r['count']:5d} vias  pitch {r['pitch']:.2f}  k_area {r['k_area']:6.1f}  "
              f"k_2D {k:>6s}  {'2D cell' if r['cell'] else 'area formula'}")


def cmd_setup(python=None):
    """`kitherm setup`: look for Gmsh and SPARTA again (the copies already on
    this computer first) and fetch only what's missing. --python PATH: the
    Python to run KiTherm on from now on."""
    from . import fetch, pyenv
    if python:
        d = pyenv.probe(os.path.expanduser(python))
        if not d:
            sys.exit(f"{python} is not a Python 3.10 or newer that runs")
        if not (d["numpy"] and d["scipy"]):
            sys.exit(f"{python} (Python {d['version']}) has no " + " or ".join(k for k in ("numpy", "scipy") if not d[k])
                     + f": install them for it first ({pyenv.install_hint(python)})")
        pyenv.save_python(os.path.expanduser(python))
        print(f"KiTherm will run on {python} (Python {d['version']}) from now on (Settings › Tool locations › Python).")
        if os.path.realpath(python) != os.path.realpath(sys.executable):
            os.environ.pop(pyenv.SWITCHED, None)
            pyenv.relaunch(os.path.expanduser(python), ["setup"], "your setting")
    me = pyenv.status()
    print(f"Python: {sys.executable} (Python {sys.version.split()[0]}; {me['why']})")
    if not me["scipy"] or not pyenv.this_python()["numpy"]:
        sys.exit("This Python has no NumPy or SciPy. Install them for a Python of yours "
                 f"({pyenv.install_hint()}), or point KiTherm at one: kitherm setup --python /path/to/python3")
    print("Looking for Gmsh and SPARTA (yours first; KiTherm fetches only what's missing)...", flush=True)
    st = fetch.setup(log=lambda m: print("  " + m, flush=True))
    print()
    for kind in ("gmsh", "sparta"):
        s = st.get(kind) or {}
        if s.get("version"):
            print(f"  ok  {fetch.LABEL[kind]:<7} {s['version']}  from {s.get('source')}  ({s.get('folder')})")
        else:
            print(f"  NO  {fetch.LABEL[kind]:<7} {s.get('error') or 'not found'}")
    if not (st.get("gmsh") or {}).get("version"):
        sys.exit("\nGmsh is required: install it (brew install gmsh, apt install python3-gmsh, pip install gmsh) "
                 "and run this again.")
    if not (st.get("sparta") or {}).get("version"):
        print("\nWithout SPARTA the built-in solver uses SciPy's slower direct solver.")


def cmd_setup_nightly():
    """`kitherm setup --gmsh-nightly`: fetch (or update) the Gmsh nightly from
    gmsh.info and switch on the experimental feature that meshes with it."""
    from . import fetch, settings as cfg
    try:
        fetch.fetch_gmsh_nightly(log=lambda m: print("  " + m, flush=True))
    except RuntimeError as e:
        sys.exit(f"Gmsh nightly: {e}")
    s = cfg.load_settings()
    f = cfg.features(s)
    if not f.get("gmsh_nightly"):
        f["gmsh_nightly"] = True
        s["features"] = f
        cfg.save_settings(s)
        print("  switched on: meshes are built with the Gmsh nightly from now on "
              "(Settings › Experimental › Gmsh nightly to switch it off)")
    i = fetch.nightly_info() or {}
    print(f"Gmsh nightly {i.get('version')} (build {i.get('build') or '?'}): {i.get('folder')}")


def env_report(e: dict) -> str:
    """`kitherm env`: what is installed and what is missing, each with how to
    add it (server.environment's report, read for a person)."""
    import importlib.util
    from pathlib import Path
    uv = (Path(sys.prefix) / "uv-receipt.toml").is_file()          # installed with `uv tool install`
    from .update import spec
    from .version import __version__
    uv_fix = f'uv tool install --force "{spec("v" + __version__, ["all"])}"'
    pip_ = f"{sys.executable} -m pip install"
    rows = []

    def row(ok, name, what, fix=""):
        rows.append(f"  {'ok ' if ok else ('-- ' if ok is None else 'NO ')} {name:<22} {what}" + (f"\n{'':27}{fix}" if fix else ""))
    own = e.get("own") or {}
    el = e.get("elmer") or {}
    kc = e.get("kicad_cli") or {}
    dflt = (e.get("defaults") or {}).get("solver")
    from .pyenv import install_hint
    py_fix = f"{install_hint()}   (or: kitherm setup --python /path/to/a/python3 that has them)"
    row(True, "Python", f"{e.get('python')} ({e.get('executable')}; {(e.get('py') or {}).get('why') or '?'})")
    row(bool(e.get("numpy")), "numpy", "the number crunching" if e.get("numpy") else "missing (required)", "" if e.get("numpy") else py_fix)
    setup = "kitherm setup" if uv else f"{sys.executable} -m kitherm setup"
    gs = e.get("gmsh_source") or {}
    from .gmsh_loader import passed_over
    unusable = "" if e.get("gmsh") else passed_over(e.get("gmsh_where"))        # found, but too old or too new
    row(bool(e.get("gmsh")), "Gmsh", f"{e.get('gmsh')}: the mesh, from {gs.get('source') or '?'}" if e.get("gmsh")
        else f"found, but not usable (required): {unusable}" if unusable else "missing (required)",
        "" if e.get("gmsh") else f"{setup}   (fetches {'one that works' if unusable else 'it; or install Gmsh yourself, e.g. brew install gmsh'})")
    zs = sys.version_info >= (3, 14) or importlib.util.find_spec("zstandard") is not None
    row(zs or None, "zstandard", "3D models embedded in a board file" if zs
        else "not installed (optional: parts with 3D models embedded in the board keep their estimated size)",
        "" if zs else f"{pip_} zstandard")
    row(bool(own.get("scipy")), "SciPy", "the built-in solver" if own.get("scipy") else "missing (required): the built-in (default) solver",
        "" if own.get("scipy") else py_fix)
    sp = own.get("sparta")
    row(bool(sp) or None, "SPARTA", f"{sp}: the fast solver (AGPL-3.0), from {(own.get('sparta_where') or {}).get('source') or '?'}"
        + (f"; GPU: {own.get('gpu_status')}" if own.get("gpu_available") else "")
        if sp else "not found: the built-in solver uses SciPy's slower direct solver",
        "" if sp else f"{setup}   (fetches it)")
    row(bool(el.get("mode")) or None, "Elmer", (el.get("version") or "found") if el.get("mode")
        else "not found (optional: Solve › Solver › Elmer)", "" if el.get("mode") else "see the installation guide (kitherm/docs/INSTALL.md), section 3")
    row(bool(kc.get("found")) or None, "kicad-cli", f"{kc.get('version') or 'found'}: KiCad's exact copper shapes" if kc.get("found")
        else "not found (optional; recommended for KiCad's exact copper)", "" if kc.get("found") else "install KiCad 9 or later, or set it in Settings › Tool locations")
    mpl = bool(e.get("matplotlib"))
    row(mpl or None, "matplotlib", "the PNG / PDF report" if mpl else "not installed (optional: the PDF report)", "" if mpl else (uv_fix if uv else f"{pip_} matplotlib"))
    try:
        from . import models3d
        libs = models3d._default_lib_dirs()
        md = (e.get("settings") or {}).get("model_dirs") or {}
        n = len(libs) + sum(1 for v in md.values() if v)
    except Exception:          # noqa: BLE001
        n = 0
    row(bool(n) or None, "KiCad 3D models", f"{n} folder(s) found: part sizes and STEP models" if n
        else "none found (recommended: install KiCad's 3D model library, or set the folders in Settings)")
    solver = {"own": "SPARTA (built in)", "elmer": "Elmer"}.get(dflt, dflt or "?")
    tail = [f"Let uv put everything into KiTherm's own environment instead: {uv_fix}"] if uv and not (
        e.get("numpy") and own.get("scipy")) else []
    return "\n".join([f"KiTherm {e.get('version_text') or ''}".rstrip(), "", *rows, "",
                      f"Default solver: {solver}.  ok = found, -- = optional and missing, NO = needed and missing.", *tail,
                      "The same report as JSON: kitherm env --json"])


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("version", "--version", "-V"):
        from .version import text
        print("kitherm " + text())
        return
    if argv and argv[0] == "update":             # needs no NumPy: before any Python switch
        from . import update
        sys.exit(update.main(argv[1:]))
    if not (argv and argv[0] == "stamp"):
        from .pyenv import maybe_relaunch
        maybe_relaunch(argv)          # a Python without numpy: another python3 that has it, if there is one
    if argv and argv[0] == "stamp":
        from .version import STAMP, stamp
        print(f"{STAMP}: {stamp()}")
        return
    if argv and argv[0] == "part-inspect":       # used by the UI's Part models step
        from . import parts3d
        return parts3d.main(argv[1:])
    cmds = {"ui", "init", "check", "build", "solve", "report", "run", "adapt", "env", "parts", "clean", "blender-export",
            "coupling", "sweep", "report-pdf", "network", "vias", "airflow", "setup", "sources", "grid", "current"}
    if not argv or argv[0] not in cmds:
        argv = ["ui"] + argv
    ap = argparse.ArgumentParser(prog="python -m kitherm")
    ap.add_argument("cmd", choices=sorted(cmds))
    ap.add_argument("path", nargs="?")
    ap.add_argument("words", nargs="*", help="sources: list | add REFS | set REFS | remove REFS; "
                    "current: list | set NET PAD=AMPS PAD=rest | remove NET")
    ap.add_argument("--temp", type=float, default=20.0, help="current: the copper's temperature in C (default 20)")
    ap.add_argument("--size", type=float, help="current: the largest triangle in mm (default 0.5)")
    ap.add_argument("--ripple", action="store_true", help="current set: ripple, in amps RMS, instead of DC")
    ap.add_argument("--save", action="store_true", help="current: keep the result for the app's Current in copper tab")
    ap.add_argument("--case")
    ap.add_argument("--method", choices=P.METHODS, help="build, solve, run, report: mesh or voxel, for this run "
                    "(default: the project's \"method\", else mesh)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--json", action="store_true", help="env, report, run, grid, current: the report as JSON")
    ap.add_argument("--check", action="store_true",
                    help="grid: solve on grids x 1.5 and x 0.75 too and estimate the grid error (voxel method)")
    ap.add_argument("--limit", action="append",
                    help='report, run: Tmax limits in C, e.g. "Q*=125,U1=100"; exit code 3 when over one')
    ap.add_argument("-q", "--quiet", action="store_true", help="build, solve, run, ...: problems and summaries only")
    ap.add_argument("--power", type=float, help="sources add / set: watts per source (add: 1 W by default)")
    ap.add_argument("--type", dest="preset", help="sources add: the heat-source type (smd_package, bare_die, ...)")
    ap.add_argument("--python", help="setup: the Python (with NumPy and SciPy) to run KiTherm on from now on")
    ap.add_argument("--gmsh-nightly", action="store_true",
                    help="setup: fetch or update the Gmsh nightly (development builds; experimental) and switch it on")
    ap.add_argument("--all", action="store_true", help="clean: delete the whole thermal_sim/ folder; vias: every via type")
    ap.add_argument("--passes", type=int, help="adapt: refinement passes after the coarse start (default 3)")
    ap.add_argument("--param", help="sweep: the setting to vary (ids: python -m kitherm sweep ... --param list)")
    ap.add_argument("--values", help="sweep: comma-separated values")
    ap.add_argument("--mesh-only", action="store_true", help="airflow: build the air mesh only")
    ap.add_argument("--loop", action="store_true", help="airflow: the board <-> air loop on the board's own mesh")
    ap.add_argument("--frozen", action="store_true",
                    help="airflow: one solve with the h a loop case found (project airflow.frozen_case)")
    ap.add_argument("--buoyancy", action="store_true",
                    help="airflow: with buoyancy (the flow solved every round; slow fans and still air)")
    ap.add_argument("--again", action="store_true",
                    help="adapt: start over from the coarse mesh instead of reusing the adapted mesh")
    a = ap.parse_args(argv)
    if a.words and a.cmd not in ("sources", "current"):
        ap.error(f"unexpected arguments: {' '.join(a.words)}")
    LOG.update(quiet=a.quiet, stderr=a.json and a.cmd in ("report", "run", "current"))
    if a.quiet:
        os.environ["KITHERM_QUIET"] = "1"         # kitherm/model: Gmsh prints errors only (its own warnings go)

    if a.cmd not in ("env", "setup"):
        # required modules (numpy, Gmsh): without them, a page that says what to install, not the app
        from . import setup_page
        miss = setup_page.missing_required()
        if miss:
            if a.cmd == "ui":
                nxt = setup_page.serve(miss, a.path, a.port, open_browser=not a.no_browser)
                if not nxt:
                    return
                if nxt.get("python"):     # "Use this Python": start again on it, same port (the page reloads)
                    from . import pyenv
                    os.environ.pop(pyenv.SWITCHED, None)
                    pyenv.relaunch(nxt["python"], [*argv, "--port", str(nxt["port"]), "--no-browser"], "your setting")
                # Gmsh was fetched from the page: the app takes over on the same port (the page reloads)
                from . import server
                server.serve(a.path, nxt["port"], open_browser=False)
                return
            sys.exit(setup_page.text_report(miss))

    if a.cmd == "ui":
        from . import server
        server.serve(a.path, a.port, open_browser=not a.no_browser)
    elif a.cmd == "setup":
        if a.gmsh_nightly:
            cmd_setup_nightly()
        else:
            cmd_setup(a.python)
    elif a.cmd == "env":
        from . import server
        e = server.environment()
        print(json.dumps(e, indent=1) if a.json else env_report(e))
    elif a.cmd == "init":
        bp = Path(a.path).resolve()
        pp = P.project_path_for(bp)
        if pp.exists():
            sys.exit(f"{pp} already exists")
        P.save(P.default_project(bp), pp)
        print(f"wrote {pp}")
    else:
        if not a.path:
            ap.error("project file needed")
        proj = _load(a.path)
        if a.method:
            proj = dict(proj, method=a.method)
        if a.cmd == "check":
            errs = P.validate(proj)
            print("OK" if not errs else "\n".join(errs))
            sys.exit(1 if errs else 0)
        {"parts": lambda: cmd_parts(proj), "clean": lambda: cmd_clean(proj, a.all),
         "blender-export": lambda: cmd_blender_export(proj, a.case),
         "build": lambda: cmd_build(proj), "solve": lambda: cmd_solve(proj, a.case),
         "report": lambda: cmd_report(proj, a.case, a.json, a.limit),
         "run": lambda: cmd_run(proj, a.case, a.json, a.limit),
         "sources": lambda: cmd_sources(proj, a.words, a.power, a.preset),
         "current": lambda: cmd_current(proj, a.words, a.temp, a.size, a.ripple, a.json, a.save),
         "adapt": lambda: cmd_adapt(proj, a.case, a.passes, a.again),
         "grid": lambda: cmd_grid(proj, a.case, a.check, a.json),
         "coupling": lambda: cmd_coupling(proj, a.case),
         "network": lambda: cmd_network(proj, a.case),
         "sweep": lambda: (print("\n".join(f"{x['id']:28s} {x['label']} ({x['value']:g} {x['unit']})"
                                            for x in __import__("kitherm.analysis", fromlist=["x"]).sweep_params(proj)))
                           if a.param == "list" else cmd_sweep(proj, a.case, a.param, a.values)),
         "report-pdf": lambda: cmd_report_pdf(proj, a.case),
         "vias": lambda: cmd_vias(proj, a.all),
         "airflow": lambda: cmd_airflow(proj, a.case, a.mesh_only, a.loop, a.frozen, a.buoyancy)}[a.cmd]()


if __name__ == "__main__":
    main()
