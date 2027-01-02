"""OpenCL 1.2 runner for the shared Voxel kernels."""
import re
import os
import numpy as np
from .cuda import _SIG, kernel_names

def translate(msl):
    """Convert the shared MSL subset to OpenCL C, including qdims' reference argument."""
    src = msl.replace("#include <metal_stdlib>", "").replace("using namespace metal;", "")
    src = src.replace("thread int& A", "thread int* axis_out")
    start = src.find("inline void qdims(")
    if start >= 0:
        end = src.index("\n}", start)
        body = re.sub(r"\bA\b", "(*axis_out)", src[start:end])
        src = src[:start] + body + src[end:]
        src = src.replace("qdims(dims, dc, dq, A)", "qdims(dims, dc, dq, &A)")
    src = _SIG.sub(lambda m: "__kernel void " + m.group(1) + "(" + m.group(2) + ") {\nuint gid = get_global_id(0);", src)
    for a, b in [("device", "__global"), ("thread", "__private"), ("constant", "__constant")]:
        src = re.sub(r"\b" + a + r"\b", b, src)
    return src

def devices(cl):
    """Usable CPU and GPU devices; one unavailable platform must not hide others."""
    found = []
    for platform in cl.get_platforms():
        try:
            found.extend(d for d in platform.get_devices()
                         if d.type & (cl.device_type.GPU | cl.device_type.CPU)
                         and d.available and d.compiler_available)
        except cl.Error:
            continue
    return found


def device_info(device, index, cl):
    return dict(index=index, name=device.name.strip(), vendor=device.vendor.strip(),
                platform=device.platform.name.strip(),
                type="CPU" if device.type & cl.device_type.CPU else "GPU",
                working_set_bytes=int(device.global_mem_size * 0.8))


def select_device(found, cl, requested=None):
    """Prefer any supported GPU, then a CPU, in runtime enumeration order."""
    if not found:
        raise RuntimeError("no OpenCL CPU or GPU with a compiler found")
    if requested in (None, "auto"):
        requested = os.environ.get("KITHERM_OPENCL_DEVICE", "auto")
    if requested == "auto":
        return min(range(len(found)), key=lambda i:
                   (0 if found[i].type & cl.device_type.GPU else 1, i))
    if isinstance(requested, bool) or str(requested) != str(int(requested)):
        raise ValueError("OpenCL device must be 'auto' or a device index")
    index = int(requested)
    if not 0 <= index < len(found):
        raise ValueError(f"OpenCL device index must be between 0 and {len(found) - 1}")
    return index


class OpenCL:
    def __init__(self, device=None):
        try:
            import pyopencl as cl
            found = devices(cl)
            self.index = select_device(found, cl, device)
            self.device = found[self.index]
            self.devices = [device_info(d, i, cl) for i, d in enumerate(found)]
            self.device_type = self.devices[self.index]["type"]
            self.cl = cl
            self.context = cl.Context([self.device])
            self.queue = cl.CommandQueue(self.context)
            self.name = self.device.name.strip()
            self.working_set = int(self.device.global_mem_size * 0.8)
            self.libs = []
        except Exception as e:
            raise RuntimeError(f"OpenCL could not be used: {e}. Install the voxel-opencl extra and a CPU OpenCL runtime or GPU OpenCL driver.") from None

    def compile(self, source):
        program = self.cl.Program(self.context, translate(source)).build(options=["-cl-std=CL1.2"])
        self.libs.append(program)
        return {name: self.cl.Kernel(program, name) for name in kernel_names(source)}

    def buffer(self, shape, dtype=np.float32):
        import pyopencl.array as cla
        return cla.zeros(self.queue, shape, dtype)

    def dispatch(self, pipeline, buffers, threads):
        if threads:
            pipeline(self.queue, (int(threads),), None, *[b.data for b in buffers])

    def sync(self):
        self.queue.finish()
