"""Run MSL compute kernels on the CPU, to test them where there is no Metal.

Metal Shading Language is C++14 with a few keywords. A shim header maps
`kernel`, `device`, `constant`, `thread`, `[[thread_position_in_grid]]` and
the few metal:: functions used here onto plain C++; each kernel gets an
extern "C" wrapper that loops gid over the grid. The library is built with
the system C++ compiler and called through ctypes on numpy arrays.

This checks the kernels' index arithmetic and logic against their eager
torch twins; it does not check Metal-specific compilation (address-space
rules, fast-math), which the Mac self-test does.
"""
import ctypes, hashlib, os, re, subprocess, tempfile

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


def build(msl: str, cxx="g++"):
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
    h = hashlib.sha1(code.encode()).hexdigest()[:12]
    d = os.path.join(tempfile.gettempdir(), "msl_host")
    os.makedirs(d, exist_ok=True)
    so = os.path.join(d, f"lib_{h}.so")
    if not os.path.exists(so):
        # Build under a name of this process's own, then rename it into place: processes that
        # build the same library at once (pytest -n auto) never load a half-written file
        fd, tmp = tempfile.mkstemp(prefix=f"lib_{h}_", suffix=".so", dir=d)
        os.close(fd)
        cpp = tmp[:-3] + ".cpp"
        try:
            with open(cpp, "w") as f:
                f.write(code)
            # GPU threads run in no set order, so the grid loop may run on every CPU core
            # (OpenMP where the compiler has it; OMP_NUM_THREADS=1 for one core)
            base = [cxx, "-O2", "-shared", "-fPIC", "-std=c++17", "-w", cpp, "-o", tmp]
            if subprocess.run(base[:1] + ["-fopenmp"] + base[1:], capture_output=True).returncode:
                subprocess.run(base, check=True)
            os.replace(tmp, so)
        finally:
            for p in (cpp, tmp):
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
