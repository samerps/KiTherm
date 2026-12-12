"""Fused Metal (MSL) kernels for the conduction multigrid, via torch.mps.compile_shader.

Each kernel matches an eager twin in device.TorchGMG; MetalKernels.self_test()
checks every one against its twin on the device before use, and the solver
falls back to the twins if anything fails. Layout: [k, j, i] = [z, y, x],
x fastest; Gx is [nz, ny, nx-1], Gy [nz, ny-1, nx], Gz [nz-1, ny, nx].
Small integer parameters go in an int32 buffer (dims), so no scalar-binding
convention is assumed.
"""
import torch

MSL = r"""
#include <metal_stdlib>
using namespace metal;

inline float Ax(int c, int i, int j, int k, int nx, int ny, int nz, device const float* x,
                device const float* diag, device const float* gx, device const float* gy, device const float* gz) {
    int sxy = nx * ny;
    float v = diag[c] * x[c];
    if (i + 1 < nx) v -= gx[(k * ny + j) * (nx - 1) + i] * x[c + 1];
    if (i > 0)      v -= gx[(k * ny + j) * (nx - 1) + i - 1] * x[c - 1];
    if (j + 1 < ny) v -= gy[(k * (ny - 1) + j) * nx + i] * x[c + nx];
    if (j > 0)      v -= gy[(k * (ny - 1) + j - 1) * nx + i] * x[c - nx];
    if (k + 1 < nz) v -= gz[c] * x[c + sxy];
    if (k > 0)      v -= gz[c - sxy] * x[c - sxy];
    return v;
}

// y = A x                                   one thread per cell
kernel void apply7(device float* y, device const float* x, device const float* diag,
                   device const float* gx, device const float* gy, device const float* gz,
                   device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    y[gid] = Ax(gid, i, j, k, nx, ny, nz, x, diag, gx, gy, gz);
}

// z-line Gauss-Seidel on the columns of one colour   one thread per column
// tmp: scratch [N]; dims = nx, ny, nz, colour
kernel void zline_color(device float* x, device float* tmp, device const float* b,
                        device const float* diag, device const float* gx, device const float* gy,
                        device const float* gz, device const float* m, device const float* cp,
                        device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], colour = dims[3];
    int sxy = nx * ny;
    if ((int)gid >= sxy) return;
    int i = gid % nx, j = gid / nx;
    if (((i + j) & 1) != (colour == 0 ? 1 : 0)) return;   // colour 0 = the (i+j) odd columns (twin: L.color[0])
    for (int k = 0; k < nz; k++) {
        int c = gid + k * sxy;
        tmp[c] = b[c] - Ax(c, i, j, k, nx, ny, nz, x, diag, gx, gy, gz);
    }
    float prev = tmp[gid] / m[gid];
    tmp[gid] = prev;
    for (int k = 1; k < nz; k++) {
        int c = gid + k * sxy;
        prev = (tmp[c] + gz[c - sxy] * prev) / m[c];
        tmp[c] = prev;
    }
    x[gid + (nz - 1) * sxy] += tmp[gid + (nz - 1) * sxy];
    for (int k = nz - 2; k >= 0; k--) {
        int c = gid + k * sxy;
        tmp[c] = tmp[c] - cp[c] * tmp[c + sxy];
        x[c] += tmp[c];
    }
}

// rc = sum of the (up to) 2 x 2 fine cells     one thread per coarse cell; dims = nx, ny, nz, NX, NY
kernel void restrict2(device float* rc, device const float* r, device const int* dims,
                      uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], NX = dims[3], NY = dims[4];
    if ((int)gid >= NX * NY * nz) return;
    int I = gid % NX, J = (gid / NX) % NY, k = gid / (NX * NY);
    float s = 0.0f;
    for (int b = 0; b < 2; b++) {
        int j = 2 * J + b; if (j >= ny) break;
        for (int a = 0; a < 2; a++) {
            int i = 2 * I + a; if (i >= nx) break;
            s += r[(k * ny + j) * nx + i];
        }
    }
    rc[gid] = s;
}

// x += omega * e(coarse parent) on active cells   one thread per fine cell; omega in wbuf[0]
kernel void prolong_add(device float* x, device const float* ec, device const float* act,
                        device const float* wbuf, device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], NX = dims[3], NY = dims[4];
    if ((int)gid >= nx * ny * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    x[gid] += wbuf[0] * ec[(k * NY + j / 2) * NX + i / 2] * act[gid];
}
"""


class MetalKernels:
    """The multigrid kernels on the GPU: Metal (torch.mps.compile_shader) or CUDA
    (the same source translated, voxel.cuda_host)."""

    def __init__(self, device="mps"):
        self.dev = device
        if str(device).startswith("cuda"):
            from .cuda_host import CudaLib
            self.lib = CudaLib(MSL)
        else:
            self.lib = torch.mps.compile_shader(MSL)
        self._dims = {}
        self._tmp = {}

    def _d(self, *v):
        key = tuple(int(a) for a in v)
        t = self._dims.get(key)
        if t is None:
            t = torch.tensor(key, dtype=torch.int32, device=self.dev)
            self._dims[key] = t
        return t

    def apply(self, L, x):
        nz, ny, nx = L.shape
        y = torch.empty_like(x)
        self.lib.apply7(y, x, L.diag, L.Gx, L.Gy, L.Gz, self._d(nx, ny, nz), threads=nx * ny * nz)
        return y

    def zline_color(self, L, x, b, c):
        nz, ny, nx = L.shape
        tmp = self._tmp.get(L.shape)
        if tmp is None:
            tmp = torch.empty(L.shape, dtype=x.dtype, device=self.dev)
            self._tmp[L.shape] = tmp
        self.lib.zline_color(x, tmp, b, L.diag, L.Gx, L.Gy, L.Gz, L.m, L.cp, self._d(nx, ny, nz, c), threads=nx * ny)
        return x

    def restrict(self, L, r, Lc):
        nz, ny, nx = L.shape
        _, NY, NX = Lc.shape
        rc = torch.empty(Lc.shape, dtype=r.dtype, device=self.dev)
        self.lib.restrict2(rc, r, self._d(nx, ny, nz, NX, NY), threads=NX * NY * nz)
        return rc

    def prolong_add(self, L, x, ec, omega):
        nz, ny, nx = L.shape
        _, NY, NX = ec.shape
        w = self._w = getattr(self, "_w", None) or torch.tensor([float(omega)], dtype=x.dtype, device=self.dev)
        self.lib.prolong_add(x, ec, L.act_f, w, self._d(nx, ny, nz, NX, NY), threads=nx * ny * nz)
        return x

    def self_test(self, M):
        """Compare every kernel with its eager twin on the finest two levels. -> {name: rel err}"""
        out = {}
        L, Lc = M.levels[0], M.levels[1]
        g = torch.Generator().manual_seed(3)
        x = torch.rand(L.shape, generator=g).to(self.dev)
        b = torch.rand(L.shape, generator=g).to(self.dev)
        def rel(a, ref):
            return float((a - ref).abs().max() / (ref.abs().max() + 1e-30))
        out["apply7"] = rel(self.apply(L, x), M.apply_eager(L, x))
        for c in (0, 1):
            x1 = x.clone()
            self.zline_color(L, x1, b, c)
            r = b - M.apply_eager(L, x)
            ref = torch.where(L.color[c], x + M.zline_eager(L, r), x)
            out[f"zline_color{c}"] = rel(x1, ref)
        out["restrict2"] = rel(self.restrict(L, x, Lc), M.restrict_eager(x))
        ec = torch.rand(Lc.shape, generator=g).to(self.dev)
        x1 = x.clone()
        self.prolong_add(L, x1, ec, M.omega)
        out["prolong_add"] = rel(x1, x + M.omega * M.prolong_eager(ec, L.shape) * L.act_f)
        return out
