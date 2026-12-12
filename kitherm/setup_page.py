"""When a required Python module is missing: no app, a page that says so.

Required: NumPy and SciPy in the Python KiTherm runs on, and Gmsh's Python
module (found the way the tool finds it: gmsh_loader, anywhere on the
computer). zstandard (3D models embedded in board files) is optional: without
it those parts keep their estimated size. Started without them (after
pyenv.maybe_relaunch found no Python of yours that has them), the tool does
not open the app: `kitherm` serves this one page (what is missing, how to
install it, a button to fetch Gmsh, and the Pythons on this computer to pick
from), and the other commands stop with the same text. Standard library only.
"""
from __future__ import annotations

import html
import importlib.util
import json
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import pyenv
from .pyenv import _candidates, macos_system_python

GUIDE = "https://github.com/samerps/KiTherm/blob/main/kitherm/docs/INSTALL.md"
WHAT = {"numpy": "all the number crunching", "scipy": "the built-in solver (the default)", "gmsh": "geometry and meshing (Gmsh's Python module)",
        "zstandard": "reading 3D models embedded in board files (KiCad compresses them with zstd)"}


def _has_zstd() -> bool:
    if importlib.util.find_spec("zstandard") is not None:
        return True
    try:
        return importlib.util.find_spec("compression.zstd") is not None     # Python 3.14+
    except ModuleNotFoundError:
        return False


def missing_required() -> list[dict]:
    """[dict(name, what, detail)] of the required modules this Python lacks."""
    out = []
    for m in ("numpy", "scipy"):
        if importlib.util.find_spec(m) is None:
            out.append(dict(name=m, what=WHAT[m], detail="not installed"))
    try:
        from .gmsh_loader import import_gmsh
        import_gmsh()
    except Exception as e:          # noqa: BLE001  (ImportError, or its library failed to load)
        first = str(e).splitlines()[0] if str(e) else type(e).__name__
        out.append(dict(name="gmsh", what=WHAT["gmsh"], detail=first))
    return out             # (zstandard is optional: kitherm env reports it)


def setup_cmd(exe: str | None = None) -> str:
    """The command that runs `kitherm setup` for this install."""
    if (Path(sys.prefix) / "uv-receipt.toml").is_file():
        return "kitherm setup"
    exe = exe or sys.executable
    return f'"{exe}" -m kitherm setup' if os.name == "nt" else f"{exe} -m kitherm setup"


def _in_venv() -> bool:
    return sys.prefix != getattr(sys, "base_prefix", sys.prefix)


def install_steps(names: list[str], exe: str | None = None) -> tuple[list[tuple[str, str]], list[str]]:
    """([(what, command)], [notes]) to install the modules for this platform."""
    exe = exe or sys.executable
    py_mods = [n for n in names if n in ("numpy", "scipy")]
    if py_mods and (_in_venv() or (Path(sys.prefix) / "uv-receipt.toml").is_file()):
        # a uv tool / pipx environment: KiTherm runs on a Python of yours, which needs them
        gm = "gmsh" in names
        if sys.platform == "darwin":
            steps = [("Install Python with NumPy and SciPy with Homebrew (KiTherm then runs on it by itself)",
                      "brew install python numpy scipy" + (" gmsh" if gm else ""))]
        elif sys.platform.startswith("linux"):
            steps = [("Install NumPy and SciPy for your system Python (KiTherm then runs on it by itself)",
                      "sudo apt install python3-numpy python3-scipy" + (" python3-gmsh" if gm else ""))]
        else:
            steps = [("Install NumPy and SciPy for your Python (python.org); KiTherm then runs on it by itself",
                      "py -m pip install numpy scipy")]
        notes = ["Then start KiTherm again. Already have a Python with them that isn't on your PATH (conda, a "
                 "virtual environment)? Point KiTherm at it: kitherm setup --python /path/to/python3."]
        if (Path(sys.prefix) / "uv-receipt.toml").is_file():
            notes.append('Or let uv put everything into KiTherm\'s own environment: '
                         'uv tool install --force "kitherm[all] @ git+https://github.com/samerps/KiTherm"')
        if gm and not sys.platform.startswith(("darwin", "linux")):
            notes.append("Gmsh: KiTherm fetches it (kitherm setup) once NumPy is there.")
        return steps, notes
    if names == ["gmsh"]:
        from .fetch import can_fetch
        ok, why = can_fetch("gmsh")
        steps = [("Let KiTherm fetch Gmsh into its own folder (nothing is installed into Python)", setup_cmd(exe))] if ok else []
        if sys.platform == "darwin":
            steps.append(("Or install Gmsh with Homebrew (KiTherm finds it)", "brew install gmsh"))
        elif sys.platform.startswith("linux"):
            steps.append(("Or install Gmsh with your package manager (KiTherm finds it)", "sudo apt install python3-gmsh"))
        return steps, ([] if ok else [why])
    mods = " ".join(names)
    if sys.platform == "darwin":
        if macos_system_python(exe):
            return ([("Install Homebrew's Python with them", f"brew install python {mods}"),
                     ("Start the tool with Homebrew's Python", "/opt/homebrew/bin/python3 -m kitherm")],
                    ["This is macOS's built-in Python (from Xcode / the Command Line Tools). Use Homebrew's "
                     "instead. Homebrew itself: https://brew.sh",
                     "If Homebrew's Python is installed already, your terminal finds /usr/bin first: open a new "
                     "terminal (check with: which -a python3, /opt/homebrew/bin should come first)."])
        if exe.startswith(("/opt/homebrew/", "/usr/local/")):
            brew = [n for n in names if n != "zstandard"]
            steps = [("Install them with Homebrew", f"brew install {' '.join(brew)}")] if brew else []
            if "zstandard" in names:      # no Homebrew formula for the Python module
                steps.append(("Install zstandard with pip", f"{exe} -m pip install --break-system-packages zstandard"))
            return steps, ["Homebrew's Python takes its modules from Homebrew (pip refuses to install into it)."]
        return [("Install them for this Python", f"{exe} -m pip install {mods}")], []
    if os.name == "nt":
        return [("Install them for this Python", f'"{exe}" -m pip install {mods}')], []
    fixes = []
    if "numpy" in names:
        fixes.append("install numpy from your distribution (e.g. sudo apt install python3-numpy)")
    if "gmsh" in names:
        fixes.append("add --break-system-packages for gmsh")
    if "zstandard" in names:
        fixes.append("install zstandard from your distribution (e.g. sudo apt install python3-zstandard)")
    note = "If pip refuses with \"externally-managed-environment\": " + "; ".join(fixes) + "."
    return [("Install them for this Python", f"{exe} -m pip install --user {mods}")], [note]


def other_pythons() -> list[dict]:
    """The other python3s on PATH (and Homebrew's), with what they have."""
    out = []
    for p in _candidates():
        d = pyenv.probe(p)
        out.append(d or dict(path=p, version=None, numpy=False, scipy=False, zstandard=False))
    return out


def text_report(missing: list[dict]) -> str:
    steps, notes = install_steps([m["name"] for m in missing])
    lines = [f"KiTherm cannot start: required Python modules are missing for {sys.executable} "
             f"(Python {sys.version.split()[0]}):"]
    lines += [f"  - {m['name']}: {m['what']} ({m['detail']})" for m in missing]
    lines += ["", "To install them:"] + [f"  {w}:  {c}" for w, c in steps] + [f"  ({n})" for n in notes]
    lines += ["", "Then start the tool again.", f"Installation guide: {GUIDE}"]
    return "\n".join(lines)


def _favicon() -> str:
    """The app's favicon, inline (this page serves no files)."""
    import base64
    from pathlib import Path
    try:
        svg = (Path(__file__).parent / "web" / "favicon.svg").read_bytes()
    except OSError:
        return ""
    return f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{base64.b64encode(svg).decode()}">'


def page(missing: list[dict]) -> str:
    e = html.escape
    names = [m["name"] for m in missing]
    steps, notes = install_steps(names)
    rows = "".join(f"<tr><td><b>{e(m['name'])}</b></td><td>{e(m['what'])}</td><td class='muted'>{e(m['detail'])}</td></tr>"
                   for m in missing)
    cmds = "".join(f"<p>{e(w)}:</p><div class='cmd'><code>{e(c)}</code><button onclick=\"cp(this)\">Copy</button></div>"
                   for w, c in steps)
    note = "".join(f"<p class='muted'>{e(n)}</p>" for n in notes)
    others = other_pythons()
    def mark(o, k):
        return f"<span class='{'ok' if o.get(k) else 'bad'}'>{k} {'✓' if o.get(k) else '✗'}</span>"
    orow = "".join(f"<tr><td><code>{e(o['path'])}</code></td><td>{e(o['version'] or '?')}</td>"
                   f"<td>{mark(o, 'numpy')} {mark(o, 'scipy')}</td><td>"
                   + (f"<button onclick='usePy(this.dataset.p)' data-p='{e(o['path'])}'>Use this Python</button>" if o.get("numpy") else "")
                   + "</td></tr>" for o in others)
    fetch_btn = ""
    if names == ["gmsh"]:
        from .fetch import PINS, can_fetch
        if can_fetch("gmsh")[0]:
            fetch_btn = (f"<h2>Fetch Gmsh</h2><p>No Gmsh was found on this computer. KiTherm can download Gmsh {PINS['gmsh'][1]} "
                         "from PyPI (about 40 MB, checked against PyPI's checksum) into its own folder, and SPARTA too if it's "
                         "missing. Nothing is installed into Python.</p>"
                         "<p><button id='fetchBtn' class='primary' onclick='doFetch()'>Fetch Gmsh and start KiTherm</button> "
                         "<span id='fetchMsg' class='muted'></span></p>")
    py_mods = [n for n in names if n in ("numpy", "scipy")]
    otab = ""
    if py_mods:
        otab = ((f"<h2>Pythons on this computer</h2><table>{orow}</table>" if others else "")
                + "<h2>Or point KiTherm at a Python</h2><p class='muted'>The full path of a Python of yours that has NumPy "
                "and SciPy (e.g. in a conda or virtual environment). KiTherm remembers it (Settings › Tool "
                "locations › Python).</p><div class='cmd'><input id='pyPath' placeholder='/path/to/python3' "
                "spellcheck='false' style='flex:1;font:14px ui-monospace,Menlo,monospace;padding:4px 6px'>"
                "<button onclick=\"usePy(document.getElementById('pyPath').value)\">Use it</button></div>"
                "<p id='pyMsg' class='muted'></p>")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>KiTherm · setup needed</title>{_favicon()}
<style>
:root {{ --bg:#f6f7f9; --panel:#fff; --ink:#1b1f24; --muted:#5d6670; --line:#d9dee4; --accent:#ea580c; --ok:#15803d; --bad:#dc2626; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111418; --panel:#1a1e24; --ink:#e7eaee; --muted:#9aa4ae; --line:#2c333b; --ok:#4ade80; --bad:#f87171; }} }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:760px; margin:40px auto; padding:0 16px; }}
.box {{ background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:22px 24px; }}
h1 {{ font-size:24px; margin:0 0 8px; }} h2 {{ font-size:18px; margin:22px 0 8px; }}
h1::before {{ content:""; display:inline-block; width:5px; height:1em; background:var(--accent); border-radius:2px; margin-right:10px; vertical-align:-2px; }}
table {{ border-collapse:collapse; width:100%; font-size:15px; }} td {{ padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top; }}
code {{ font:14px ui-monospace,SFMono-Regular,Menlo,monospace; word-break:break-all; }}
.cmd {{ display:flex; gap:8px; align-items:center; background:var(--bg); border:1px solid var(--line); border-radius:8px; padding:8px 10px; margin:4px 0 12px; }}
.cmd code {{ flex:1; }} button.primary {{ background:var(--accent); color:#fff; border-color:var(--accent); padding:6px 16px; }} button:disabled {{ opacity:.6; }} button {{ font:inherit; font-size:14px; padding:4px 12px; border-radius:6px; border:1px solid var(--line); background:var(--panel); color:var(--ink); cursor:pointer; }}
.muted {{ color:var(--muted); font-size:15px; }} .ok {{ color:var(--ok); }} .bad {{ color:var(--bad); }} a {{ color:var(--accent); }}
</style></head><body><main><div class="box">
<h1>KiTherm can't start yet</h1>
<p>It is running on <b>Python {e(sys.version.split()[0])}</b> (<code>{e(sys.executable)}</code>), and these required modules are missing for it:</p>
<table>{rows}</table>
{fetch_btn}<h2>How to install them</h2>{cmds}{note}
<h2>Then</h2><p>Stop the tool (<b>Ctrl+C</b> in its terminal) and start it again: <code>kitherm</code></p>
<p><button onclick="location.reload()">Check again</button> <span class="muted">{e(recheck_text(names))}</span></p>
{otab}
<p class="muted">More help: the <a href="{e(GUIDE)}" target="_blank" rel="noopener">installation guide</a>.</p>
</div></main><script>const PID="{os.getpid()}";
function cp(b){{navigator.clipboard.writeText(b.previousElementSibling.textContent);b.textContent="Copied";setTimeout(()=>b.textContent="Copy",1500);}}
async function doFetch(){{
  const b=document.getElementById("fetchBtn"), m=document.getElementById("fetchMsg");
  b.disabled=true; m.textContent="Starting…";
  await fetch("/fetch",{{method:"POST"}});
  const t=setInterval(async()=>{{
    let j; try {{ const r=await fetch("/progress"); if(!r.ok) throw 0; j=await r.json(); }}
    catch(e) {{ clearInterval(t); m.textContent="Starting KiTherm…"; waitApp(); return; }}   // the app has taken over
    if(j.state==="running") m.textContent=j.msg+(j.total?` ${{Math.round(100*j.done/j.total)}} %`:"");
    else if(j.state==="error"){{ clearInterval(t); m.textContent=j.msg; m.className="bad"; b.disabled=false; }}
    else if(j.state==="ready"){{ clearInterval(t); m.textContent="Done: starting KiTherm…"; waitApp(); }}
  }},700);
}}
async function usePy(path){{
  const m=document.getElementById("pyMsg") || document.getElementById("fetchMsg");
  if(!path) return;
  if(m) m.textContent="Checking "+path+"…";
  const r=await (await fetch("/use-python",{{method:"POST",headers:{{"Content-Type":"application/json"}},body:JSON.stringify({{path}})}})).json();
  if(r.error){{ if(m){{ m.textContent=r.error; m.className="bad"; }} return; }}
  if(m) m.textContent="Restarting KiTherm on "+path+"…";
  const t=setInterval(async()=>{{
    try {{ const x=await fetch("/ping"); const v=x.ok ? await x.text() : "app";
           if(v!==PID){{ clearInterval(t); location.reload(); }} }} catch(e) {{}}
  }},800);
}}
function waitApp(){{
  const t=setInterval(async()=>{{
    try {{ const r=await fetch("/api/env"); if(r.ok){{ clearInterval(t); location.reload(); }} }} catch(e) {{}}
  }},1000);
}}</script>
</body></html>"""


def recheck_text(names: list[str]) -> str:
    """Has the user installed them since the tool started? (a fresh process
    sees new modules; this one does not)"""
    code = ("import importlib.util as u, sys; sys.path.insert(0, %r); "
            "from kitherm.setup_page import missing_required; "
            "print(','.join(m['name'] for m in missing_required()))") % os.path.dirname(os.path.dirname(__file__))
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        still = [x for x in r.stdout.strip().split(",") if x]
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if r.returncode == 0 and not still:
        return "They are installed now: restart the tool."
    return "Still missing: " + ", ".join(still) if still else ""


def serve(missing: list[dict], path=None, port=8765, open_browser=True):
    """Serve the page. Returns dict(port) when Gmsh was fetched from the page
    and nothing required is missing any more (the app then takes over on that
    port), dict(port, python) when a Python was chosen (KiTherm restarts on
    it), else None (stopped with Ctrl+C)."""
    from . import fetch
    job = dict(state="idle", msg="", done=0, total=0)
    ready = threading.Event()
    switch: dict = {}            # {"python": path}: "Use this Python" was chosen

    def run_fetch():
        def prog(d, t):
            job.update(done=d, total=t)
        try:
            job.update(state="running", msg="Downloading Gmsh…")
            fetch.fetch("gmsh", log=lambda m: print(m, flush=True), progress=prog)
            st = fetch.status()
            if not (st.get("sparta") or {}).get("version") and fetch.can_fetch("sparta")[0]:
                job.update(msg="Downloading SPARTA…", done=0, total=0)
                try:
                    fetch.fetch("sparta", log=lambda m: print(m, flush=True), progress=prog)
                    from . import sparta_loader
                    sparta_loader.search_again()          # this process tried and failed before the fetch
                except RuntimeError as e:          # optional: the solver falls back to SciPy
                    print(f"SPARTA: {e}", flush=True)
            still = [x for x in recheck_names() if x]
            if still:
                job.update(state="error", msg="Gmsh is ready, but still missing: " + ", ".join(still))
                return
            job.update(state="ready", msg="")
            ready.set()
            threading.Timer(2.5, srv.shutdown).start()        # time for the page to see "ready"
        except Exception as e:          # noqa: BLE001
            job.update(state="error", msg=str(e))

    class H(BaseHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):        # noqa: N802
            if self.path.startswith("/ping"):
                return self._send(200, str(os.getpid()).encode(), "text/plain")
            if self.path.startswith("/progress"):
                return self._send(200, json.dumps(job).encode(), "application/json")
            if self.path.startswith("/api/"):           # the app is not here (yet)
                return self._send(503, b'{"error": "setup page"}', "application/json")
            # (this process cannot see modules installed since; recheck_text can)
            self._send(200, page(missing).encode(), "text/html; charset=utf-8")

        def do_POST(self):       # noqa: N802
            if self.path.startswith("/use-python"):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    path = os.path.expanduser(str(json.loads(self.rfile.read(n) or b"{}").get("path") or "").strip())
                except ValueError:
                    path = ""
                d = pyenv.probe(path) if path else None
                if not d:
                    msg = f"{path or 'that'} is not a Python 3.9 or newer that runs"
                elif not (d["numpy"] and d["scipy"]):
                    msg = f"{path} (Python {d['version']}) has no " + " or ".join(k for k in ("numpy", "scipy") if not d[k])
                else:
                    msg = ""
                if msg:
                    return self._send(200, json.dumps({"error": msg}).encode(), "application/json")
                pyenv.save_python(path)
                switch["python"] = path
                threading.Timer(1.0, srv.shutdown).start()
                return self._send(200, b'{"ok": true}', "application/json")
            if self.path.startswith("/fetch") and job["state"] in ("idle", "error"):
                job.update(state="running", msg="Starting…", done=0, total=0)
                threading.Thread(target=run_fetch, daemon=True).start()
            self._send(200, json.dumps(job).encode(), "application/json")

        def log_message(self, *a):
            pass
    srv = None
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), H)
            break
        except OSError:
            continue
    if srv is None:
        sys.exit(text_report(missing))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(text_report(missing), flush=True)
    print(f"\nThe same, as a page: {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    if switch:
        print(f"KiTherm will run on {switch['python']}: restarting on {url}", flush=True)
        return dict(port=srv.server_address[1], python=switch["python"])
    if ready.is_set():
        print(f"Gmsh is ready: starting KiTherm on {url}", flush=True)
        return dict(port=srv.server_address[1])
    return None


def recheck_names() -> list[str]:
    """The required modules a fresh process still finds missing."""
    code = ("import sys; sys.path.insert(0, %r); "
            "from kitherm.setup_page import missing_required; "
            "print(','.join(m['name'] for m in missing_required()))") % os.path.dirname(os.path.dirname(__file__))
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        return [x for x in r.stdout.strip().split(",") if x] if r.returncode == 0 else ["?"]
    except (OSError, subprocess.TimeoutExpired):
        return ["?"]
