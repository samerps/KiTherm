"""Run the same MSL kernels on NVIDIA GPUs: MSL -> CUDA C, compiled by CuPy (NVRTC).

The kernels here are written in the C subset that MSL and CUDA share. The
translation maps
    kernel void f(..., uint gid [[thread_position_in_grid]])
 -> extern "C" __global__ void f(...) { uint gid = blockIdx.x * blockDim.x + threadIdx.x; ...
plus `inline` -> `__device__ inline`, and drops the address-space words
(device, thread, constant). Every kernel bounds-checks gid, so the launch is
rounded up to whole blocks. Tensors are passed to CuPy zero-copy (DLPack).
`translate()` is also compiled with the host C++ compiler in the container
(with dummy CUDA built-ins) to catch syntax errors without a GPU.
"""
import re

PRELUDE = r"""
#define device
#define thread
#define constant
template <class T> __device__ inline T clamp(T x, T a, T b) { return x < a ? a : (x > b ? b : x); }
"""

_SIG = re.compile(r"kernel\s+void\s+(\w+)\s*\((.*?),\s*uint\s+gid\s*\[\[\s*thread_position_in_grid\s*\]\]\s*\)\s*\{", re.S)


def translate(msl: str) -> str:
    src = msl.replace("#include <metal_stdlib>", "").replace("using namespace metal;", "")
    src = re.sub(r"(^|\n)inline ", r"\1__device__ inline ", src)
    src = _SIG.sub(lambda m: f'extern "C" __global__ void {m.group(1)}({m.group(2)}) '
                             '{\n    uint gid = blockIdx.x * blockDim.x + threadIdx.x;', src)
    return PRELUDE + src


def kernel_names(msl: str):
    return [m.group(1) for m in _SIG.finditer(msl)]


class CudaLib:
    def __init__(self, msl: str, block=256):
        import cupy as cp
        self.cp = cp
        self.block = block
        self.mod = cp.RawModule(code=translate(msl), options=("--std=c++14",))
        self.names = set(kernel_names(msl))
        self._k = {}

    def __getattr__(self, name):
        if name.startswith("_") or name not in self.names:
            raise AttributeError(name)
        cp = self.cp
        k = self._k.get(name) or self.mod.get_function(name)
        self._k[name] = k

        def call(*args, threads, group_size=None):
            conv = []
            for a in args:
                if hasattr(a, "__dlpack__"):
                    conv.append(cp.from_dlpack(a))
                elif isinstance(a, float):
                    conv.append(cp.float32(a))
                elif isinstance(a, int):
                    conv.append(cp.int32(a))
                else:
                    conv.append(a)
            b = int(group_size or self.block)
            k(((int(threads) + b - 1) // b,), (b,), tuple(conv))
        return call


def host_syntax_check(msl: str, cxx="g++"):
    """Compile the translated source with the host compiler (dummy CUDA built-ins): syntax only."""
    import os, subprocess, tempfile
    dummy = r"""
#define __global__
#define __device__
struct _D { unsigned x; }; static _D blockIdx, blockDim, threadIdx;
#include <algorithm>
using std::min; using std::max;
"""
    code = dummy + translate(msl).replace('extern "C"', "")
    d = tempfile.mkdtemp()
    f = os.path.join(d, "k.cpp")
    open(f, "w").write(code)
    r = subprocess.run([cxx, "-std=c++17", "-fsyntax-only", "-w", f], capture_output=True, text=True)
    return r.returncode == 0, r.stderr[:2000]
