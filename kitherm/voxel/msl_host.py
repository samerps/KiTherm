"""Compile MSL compute kernels as a native CPU library.

Metal Shading Language is C++14 with a few keywords. A shim header maps
`kernel`, `device`, `constant`, `thread`, `[[thread_position_in_grid]]` and
the few metal:: functions used here onto plain C++; each kernel gets an
extern "C" wrapper that loops gid over the grid. The library is built with
the system C++ compiler and called through ctypes on numpy arrays.

This backend is used for kernel tests only. It does not check
Metal-specific compilation (address-space rules, fast-math), which the Mac
self-test does.
"""
import ctypes, hashlib, os, re, shutil, subprocess, tempfile

import numpy as np

SHIM = r"""
#include <cmath>
#include <cstdint>
#define kernel
#define device
#define constant
#define thread
#include <algorithm>
namespace metal {
using std::fabs; using std::sqrt; using std::exp; using std::log; using std::max; using std::min;
template <class T> inline T clamp(T x, T a, T b) { return x < a ? a : (x > b ? b : x); }
}
using namespace metal;
typedef unsigned int uint;
"""

_SIG = re.compile(r"kernel\s+void\s+(\w+)\s*\((.*?)\)\s*\{", re.S)
_MSVC_ENV = None


def _msvc_environment():
    """Return an environment initialized by Visual Studio's vcvars64.bat."""
    global _MSVC_ENV
    if _MSVC_ENV is not None:
        return _MSVC_ENV
    if os.name != "nt":
        return None

    candidates = []
    vswhere = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                           "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if os.path.isfile(vswhere):
        try:
            found = subprocess.run([vswhere, "-latest", "-products", "*", "-property",
                                    "installationPath"], capture_output=True, timeout=5,
                                   text=True, check=True).stdout.strip()
            if found:
                candidates.append(os.path.join(found, "VC", "Auxiliary", "Build", "vcvars64.bat"))
        except (OSError, subprocess.SubprocessError):
            pass
    candidates.extend([
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     "Microsoft Visual Studio", "2022", "BuildTools", "VC", "Auxiliary",
                     "Build", "vcvars64.bat"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "Microsoft Visual Studio", "2022", "Community", "VC", "Auxiliary",
                     "Build", "vcvars64.bat"),
    ])
    for batch in candidates:
        if not os.path.isfile(batch):
            continue
        try:
            result = subprocess.run(f'call "{batch}" >nul && set', shell=True,
                                    capture_output=True, timeout=20, text=True, encoding="mbcs")
            if result.returncode == 0:
                env = os.environ.copy()
                for line in result.stdout.splitlines():
                    key, sep, value = line.partition("=")
                    if sep:
                        env[key] = value
                cl = os.path.join(env.get("VCToolsInstallDir", ""), "bin", "Hostx64", "x64", "cl.exe")
                if os.path.isfile(cl) and env.get("INCLUDE") and env.get("LIB"):
                    _MSVC_ENV = (cl, env)
                    return _MSVC_ENV
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def compiler():
    """Find a working GCC, Clang, or MSVC compiler for the native CPU backend."""
    requested = os.environ.get("CXX")
    choices = [requested] if requested else ["c++", "g++", "clang++"]
    for choice in choices:
        if choice and (os.path.isfile(choice) or shutil.which(choice)):
            try:
                result = subprocess.run([choice, "--version"], capture_output=True, timeout=5)
                if result.returncode == 0:
                    return choice
            except (OSError, subprocess.SubprocessError):
                if requested:
                    break
    if requested and os.path.basename(requested).lower() in ("cl", "cl.exe"):
        msvc = _msvc_environment()
        if msvc:
            return msvc[0]
    if requested:
        raise RuntimeError(f"C++ compiler in CXX is not usable: {requested}")
    msvc = _msvc_environment()
    if msvc:
        return msvc[0]
    raise RuntimeError("install a C++ compiler (GCC, Clang, or Visual Studio Build Tools), or set CXX to its path")


def build(msl: str, cxx=None):
    cxx = cxx or compiler()
    is_msvc = os.name == "nt" and os.path.basename(cxx).lower() == "cl.exe"
    msvc_env = _msvc_environment()[1] if is_msvc else None
    src = msl.replace("#include <metal_stdlib>", "").replace("using namespace metal;", "")
    src = re.sub(r"\[\[\s*thread_position_in_grid\s*\]\]", "", src)
    wrappers = []
    sigs = {}
    for name, args in _SIG.findall(src):
        parts = [a.strip() for a in args.split(",")]
        params, call = [], []
        for a in parts:
            if re.match(r"uint\s+gid", a):
                call.append("g")
                continue
            if "&" in a:                       # scalar by reference: pass a pointer
                ty, nm = a.replace("constant", "").split("&")
                params.append(f"{ty.strip()}* {nm.strip()}")
                call.append(f"*{nm.strip()}")
            else:
                params.append(a.replace("device", "").replace("constant", ""))
                call.append(a.split()[-1].lstrip("*"))
        wrappers.append(f'extern "C" void run_{name}({", ".join(params + ["int n_threads"])}) '
                        f'{{\n#pragma omp parallel for if(n_threads > 8192)\n for (int g = 0; g < n_threads; g++) {name}({", ".join(call)}); }}')
        sigs[name] = parts
    code = SHIM + src + "\n" + "\n".join(wrappers) + "\n"
    if is_msvc:
        code = code.replace('extern "C" void run_',
                            'extern "C" __declspec(dllexport) void run_')
    h = hashlib.sha1(code.encode()).hexdigest()[:12]
    d = os.path.join(tempfile.gettempdir(), "msl_host")
    os.makedirs(d, exist_ok=True)
    suffix = ".dll" if os.name == "nt" else ".dylib" if __import__("sys").platform == "darwin" else ".so"
    so = os.path.join(d, f"lib_{h}{suffix}")
    if not os.path.exists(so):
        # Build under a name of this process's own, then rename it into place: processes that
        # build the same library at once (pytest -n auto) never load a half-written file
        fd, tmp = tempfile.mkstemp(prefix=f"lib_{h}_", suffix=suffix, dir=d)
        os.close(fd)
        cpp = os.path.splitext(tmp)[0] + ".cpp"
        try:
            with open(cpp, "w") as f:
                f.write(code)
            # GPU threads run in no set order, so the grid loop may run on every CPU core
            # (OpenMP where the compiler has it; OMP_NUM_THREADS=1 for one core)
            if is_msvc:
                # /openmp is optional; the scalar wrapper stays correct without it.
                obj = os.path.splitext(tmp)[0] + ".obj"
                base = (f'"{cxx}" /nologo /O2 /LD /std:c++17 /EHsc /w '
                        f'/Fo:"{obj}" "{cpp}" /Fe:"{tmp}"')
                result = subprocess.run(base.replace(" /w ", " /w /openmp "), shell=True,
                                        capture_output=True, env=msvc_env)
                if result.returncode:
                    result = subprocess.run(base, shell=True, capture_output=True, env=msvc_env)
            else:
                base = [cxx, "-O2", "-shared", "-fPIC", "-std=c++17", "-w", cpp, "-o", tmp]
                result = subprocess.run(base[:1] + ["-fopenmp"] + base[1:], capture_output=True)
                if result.returncode:
                    result = subprocess.run(base, capture_output=True)
            if result.returncode:
                output = result.stdout + result.stderr
                raise RuntimeError(output.decode(errors="replace")[-2000:])
            os.replace(tmp, so)
        finally:
            for p in (cpp, tmp, os.path.splitext(tmp)[0] + ".obj",
                      os.path.splitext(tmp)[0] + ".lib", os.path.splitext(tmp)[0] + ".exp"):
                if os.path.exists(p):
                    os.remove(p)
    return HostLib(ctypes.CDLL(so), sigs)


class HostLib:
    def __init__(self, lib, sigs):
        self.lib, self.sigs = lib, sigs

    def __getattr__(self, name):
        if name not in self.sigs:
            raise AttributeError(name)
        fn = getattr(self.lib, f"run_{name}")

        def call(*args, threads):
            conv = []
            for a in args:
                if isinstance(a, np.ndarray):
                    assert a.flags.c_contiguous
                    conv.append(a.ctypes.data_as(ctypes.c_void_p))
                elif isinstance(a, float):
                    conv.append(ctypes.byref(ctypes.c_float(a)))
                elif isinstance(a, int):
                    conv.append(ctypes.byref(ctypes.c_int(a)))
                else:
                    raise TypeError(type(a))
            fn(*conv, ctypes.c_int(int(threads)))
        return call
