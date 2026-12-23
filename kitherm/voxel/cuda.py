"""CuPy/NVRTC runner for the voxel solver's Metal Shading Language kernels."""
from __future__ import annotations

import re

import numpy as np

PRELUDE = r"""
#define device
#define thread
#define constant
typedef unsigned int uint;
template <class T> __device__ inline T clamp(T x, T a, T b) {
    return x < a ? a : (x > b ? b : x);
}
"""

_SIG = re.compile(
    r"kernel\s+void\s+(\w+)\s*\((.*?),\s*uint\s+gid\s*"
    r"\[\[\s*thread_position_in_grid\s*\]\]\s*\)\s*\{", re.S)


def translate(msl: str) -> str:
    """Translate the shared MSL/C subset into CUDA C++ for NVRTC."""
    src = msl.replace("#include <metal_stdlib>", "").replace("using namespace metal;", "")
    src = re.sub(r"(^|\n)inline ", r"\1__device__ inline ", src)
    src = _SIG.sub(
        lambda m: f'extern "C" __global__ void {m.group(1)}({m.group(2)}) '
                  "{\n    uint gid = blockIdx.x * blockDim.x + threadIdx.x;", src)
    return PRELUDE + src


def kernel_names(msl: str) -> set[str]:
    return {m.group(1) for m in _SIG.finditer(msl)}


class CudaLib:
    """Compile an MSL kernel module with CuPy's NVRTC wrapper."""

    def __init__(self, msl: str, cp, block=256):
        self.cp = cp
        self.block = int(block)
        self.names = kernel_names(msl)
        self.mod = cp.RawModule(code=translate(msl), options=("--std=c++14",))
        self._kernels = {}

    def __getattr__(self, name):
        if name.startswith("_") or name not in self.names:
            raise AttributeError(name)
        kernel = self._kernels.get(name)
        if kernel is None:
            kernel = self._kernels[name] = self.mod.get_function(name)

        def call(*args, threads, group_size=None):
            b = int(group_size or self.block)
            kernel(((int(threads) + b - 1) // b,), (b,), args)
        return call


class Cuda:
    """Small CUDA device wrapper with the same dispatch shape as Metal."""

    def __init__(self):
        try:
            import cupy as cp
            count = int(cp.cuda.runtime.getDeviceCount())
            if count < 1:
                raise RuntimeError("no CUDA device found")
            self.cp = cp
            self.device = cp.cuda.Device()
            self.name = cp.cuda.runtime.getDeviceProperties(self.device.id)["name"]
            if isinstance(self.name, bytes):
                self.name = self.name.decode(errors="replace")
            self.working_set = int(cp.cuda.runtime.memGetInfo()[1] * 0.8)
        except Exception as e:
            raise RuntimeError(f"CuPy could not use a CUDA GPU: {e}") from None
        self.libs = []

    def compile(self, source: str) -> dict:
        lib = CudaLib(source, self.cp)
        self.libs.append(lib)
        return {name: (lib, name) for name in lib.names}

    def buffer(self, shape, dtype=np.float32):
        return self.cp.zeros(shape, dtype=self.cp.dtype(dtype))

    def dispatch(self, pipeline, buffers, threads: int):
        lib, name = pipeline
        getattr(lib, name)(*buffers, threads=threads)

    def sync(self):
        self.cp.cuda.runtime.deviceSynchronize()
