"""Command line.

    python -m kitherm [ui] [board.kicad_pcb | project.thermal.json] [--port 8765] [--no-browser]
    python -m kitherm init  board.kicad_pcb          # write a default project file
    python -m kitherm check project.thermal.json     # validate the project
    python -m kitherm build project.thermal.json     # Gmsh model + mesh
    python -m kitherm embed-models project.thermal.json [out.kicad_pcb]   # board copy with the part models embedded
    python -m kitherm cloud-pack project.thermal.json [--case NAME] [--engine own|elmer] [--backend auto|gpu|cpu]
                                 [--gpu T4|L4|A100|G4|H100|cpu] [--standard-ram]   # Export to Colab
    python -m kitherm cloud-run JOB_DIR              # on Google Colab (the notebook runs it): mesh + solve
    python -m kitherm cloud-collect JOB_DIR [results.zip] [--no-mesh]
    python -m kitherm cloud-unpack project.thermal.json results.zip   # the results into thermal_sim/
    python -m kitherm solve project.thermal.json [--case NAME]
    python -m kitherm report project.thermal.json [--case NAME]
    python -m kitherm run   project.thermal.json [--case NAME]   # build (if needed) + solve + report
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
    python -m kitherm stamp                          # write build.json (before a commit)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import project as P


def _log(msg):
    print(msg, flush=True)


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
    f2 = blender_export.export_coilsim(proj, case, log=_log)
    _log(f"written for the Coil EM viewer {f2}")


def cmd_parts(proj):
    from . import models3d
    models3d.read_parts(proj, log=_log)


def cmd_build(proj):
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


def cmd_report(proj, case):
    _need("numpy", "Install it with:  python -m pip install numpy")
    from . import results
    case = P.safe(case or proj.get("case") or "baseline")
    c = results.Case(P.output_dir(proj), case)
    r = c.analyse()
    if r.get("problems"):
        try:
            results.check(r)
        except RuntimeError as e:
            sys.exit(f"error: {e}")
    err = "-" if r["energy_error_pct"] is None else f"{r['energy_error_pct']:+.2f} %"
    how = {"elmer": f"{'SPARTA' if r.get('engine') == 'own' else 'Elmer'} reaction heat",
           "boundary law": "boundary laws"}.get(r.get("energy_from"), "gradient estimate")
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


def cmd_adapt(proj, case, passes=None, again=False):
    from .gmsh_loader import import_gmsh
    from .version import text
    from . import adapt
    _log(f"kitherm {text()}")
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


def cmd_run(proj, case):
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
    cmd_report(proj, case)


def cmd_airflow(proj, case=None, mesh_only=False, loop=False, frozen=False, buoyancy=False):
    """Forced air (in development): the air box around the board, its mesh,
    the flow (Elmer, once) and, with --case, the one-way air check at that
    case's board temperatures. buoyancy: the project's airflow.buoyancy
    turned on for this run."""
    from . import airbox
    try:
        _cmd_airflow(airbox, proj, case, mesh_only, loop, frozen, buoyancy)
    except airbox.FlowNotSettled as e:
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
            sys.exit(f"{python} is not a Python 3.9 or newer that runs")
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
    from . import elmer, fetch
    try:
        fetch.fetch_gmsh_nightly(log=lambda m: print("  " + m, flush=True))
    except RuntimeError as e:
        sys.exit(f"Gmsh nightly: {e}")
    s = elmer.load_settings()
    f = elmer.features(s)
    if not f.get("gmsh_nightly"):
        f["gmsh_nightly"] = True
        s["features"] = f
        elmer.save_settings(s)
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
    uv_fix = 'uv tool install --force "kitherm[all] @ git+https://github.com/samerps/KiTherm"'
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
    row(bool(e.get("gmsh")), "Gmsh", f"{e.get('gmsh')}: the mesh, from {gs.get('source') or '?'}" if e.get("gmsh") else "missing (required)",
        "" if e.get("gmsh") else f"{setup}   (fetches it; or install Gmsh yourself, e.g. brew install gmsh)")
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
            "coupling", "sweep", "report-pdf", "network", "vias", "airflow", "setup",
            "cloud-pack", "cloud-run", "cloud-collect", "cloud-unpack", "embed-models"}
    if not argv or argv[0] not in cmds:
        argv = ["ui"] + argv
    ap = argparse.ArgumentParser(prog="python -m kitherm")
    ap.add_argument("cmd", choices=sorted(cmds))
    ap.add_argument("path", nargs="?")
    ap.add_argument("extra", nargs="?", help="cloud-unpack: the results zip; cloud-pack / cloud-collect: the zip to write")
    ap.add_argument("--case")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--json", action="store_true", help="env: the raw report as JSON")
    ap.add_argument("--python", help="setup: the Python (with NumPy and SciPy) to run KiTherm on from now on")
    ap.add_argument("--gmsh-nightly", action="store_true",
                    help="setup: fetch or update the Gmsh nightly (5.0 development builds; experimental) and switch it on")
    ap.add_argument("--all", action="store_true", help="clean: delete the whole thermal_sim/ folder; vias: every via type")
    ap.add_argument("--passes", type=int, help="adapt: refinement passes after the coarse start (default 3)")
    ap.add_argument("--param", help="sweep: the setting to vary (ids: python -m kitherm sweep ... --param list)")
    ap.add_argument("--values", help="sweep: comma-separated values")
    ap.add_argument("--mesh-only", action="store_true", help="airflow: build the air mesh only")
    ap.add_argument("--engine", choices=["own", "elmer"], help="cloud-pack: solver on the cloud machine (default own = SPARTA)")
    ap.add_argument("--backend", choices=["auto", "gpu", "cpu"], help="cloud-pack: SPARTA backend there (default auto)")
    ap.add_argument("--no-mesh", action="store_true", help="cloud-collect: leave the mesh out of the results zip")
    ap.add_argument("--gpu", choices=["T4", "L4", "A100", "G4", "H100", "cpu"],
                    help="cloud-pack: the Colab runtime the notebook asks for (default T4)")
    ap.add_argument("--standard-ram", action="store_true", help="cloud-pack: do not ask Colab for High RAM")
    ap.add_argument("--loop", action="store_true", help="airflow: the board <-> air loop on the board's own mesh")
    ap.add_argument("--frozen", action="store_true",
                    help="airflow: one solve with the h a loop case found (project airflow.frozen_case)")
    ap.add_argument("--buoyancy", action="store_true",
                    help="airflow: with buoyancy (the flow solved every round; slow fans and still air)")
    ap.add_argument("--again", action="store_true",
                    help="adapt: start over from the coarse mesh instead of reusing the adapted mesh")
    a = ap.parse_args(argv)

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
    elif a.cmd == "embed-models":
        from . import models3d
        proj = _load(a.path)
        out = Path(a.extra) if a.extra else P.board_path(proj).with_name(P.board_path(proj).stem + "_embedded.kicad_pcb")
        try:
            models3d.embed_models(proj, out, log=_log)
        except ValueError as e:
            sys.exit(str(e))
    elif a.cmd.startswith("cloud-"):
        if not a.path:
            ap.error("cloud-run / cloud-collect need the job folder; cloud-pack / cloud-unpack the project file")
        from . import cloud
        cloud.main(a.cmd, a.path, a.extra, a.case, a.engine, a.backend, a.no_mesh, a.gpu, a.standard_ram)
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
        if a.cmd == "check":
            errs = P.validate(proj)
            print("OK" if not errs else "\n".join(errs))
            sys.exit(1 if errs else 0)
        {"parts": lambda: cmd_parts(proj), "clean": lambda: cmd_clean(proj, a.all),
         "blender-export": lambda: cmd_blender_export(proj, a.case),
         "build": lambda: cmd_build(proj), "solve": lambda: cmd_solve(proj, a.case),
         "report": lambda: cmd_report(proj, a.case), "run": lambda: cmd_run(proj, a.case),
         "adapt": lambda: cmd_adapt(proj, a.case, a.passes, a.again),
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
