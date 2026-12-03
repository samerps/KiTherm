"""Fused Metal (MSL) kernels for the air-flow step (torch.mps.compile_shader).

mom_rhs   explicit momentum tendency of one velocity component: QUICK
          advection, diffusion with wall shear at blocked faces, the
          domain-boundary rules of flow.MAC (wall / inlet / slip / outlet /
          open); one thread per velocity face. Twin: MAC.rhs (without buoyancy).
zsolve    implicit z diffusion, one Thomas solve per column of a component.
          Twin: MAC._zsolve.
Layout [k, j, i] = [z, y, x], x fastest. Integer settings in an int32 buffer
(dims), floats in a float buffer (fpar): no scalar-binding convention assumed.
dims = [nx, ny, nz, comp (0 u, 1 v, 2 w), scheme (0 upwind, 1 quick),
        implicit_z, kind(-x), kind(+x), kind(-y), kind(+y), kind(-z), kind(+z)]
kinds: 0 slip, 1 wall, 2 inlet, 3 outlet, 4 open.   fpar = [nu, dt].
"""
import numpy as np
import torch

KIND = {"slip": 0, "wall": 1, "inlet": 2, "outlet": 3, "open": 4}

MSL = r"""
#include <metal_stdlib>
using namespace metal;

// q entry index from (k, j, i) in an array of dims (n0 = z, n1 = y, n2 = x)
inline int lin(int k, int j, int i, int n1, int n2) { return (k * n1 + j) * n2 + i; }

inline float quick(float qW, float qP, float qE, float qEE, float vel, bool at_end, int scheme) {
    if (scheme == 0 || at_end) return vel >= 0.0f ? qP : qE;
    return vel >= 0.0f ? 0.75f * qP + 0.375f * qE - 0.125f * qW
                       : 0.75f * qE + 0.375f * qP - 0.125f * qEE;
}

// value of array a (dims d[3]) at index idx[3] with idx[ax] replaced by t
inline float at3(device const float* a, thread const int* d, thread const int* idx, int ax, int t) {
    int c[3] = {idx[0], idx[1], idx[2]};
    c[ax] = t;
    return a[lin(c[0], c[1], c[2], d[1], d[2])];
}

// transport velocity of component D (array T, dims dT) at D-index t, averaged along A to q's A-position
inline float edgevel(device const float* T, thread const int* dT, thread const int* idx, int A, int D, int t) {
    int c[3] = {idx[0], idx[1], idx[2]};
    c[D] = t;
    int m = dT[A];                     // T's size along A (cells)
    int p = idx[A];                    // q's index along A (faces, 0..m)
    int p0 = clamp(p - 1, 0, m - 1), p1 = clamp(p, 0, m - 1);
    int c0[3] = {c[0], c[1], c[2]}; c0[A] = p0;
    int c1[3] = {c[0], c[1], c[2]}; c1[A] = p1;
    return 0.5f * (T[lin(c0[0], c0[1], c0[2], dT[1], dT[2])] + T[lin(c1[0], c1[1], c1[2], dT[1], dT[2])]);
}

kernel void mom_rhs(device float* acc, device const float* q, device const float* u, device const float* v,
                    device const float* w, device const float* qopen,
                    device const float* wx, device const float* wy, device const float* wz,
                    device const float* cx, device const float* cy, device const float* cz,
                    device const float* cvx, device const float* cvy, device const float* cvz,
                    device const float* nuc, device const float* nuq,
                    device const int* dims, device const float* fpar, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], comp = dims[3], scheme = dims[4], impz = dims[5];
    int dc[3] = {nz, ny, nx};
    int A = comp == 0 ? 2 : (comp == 1 ? 1 : 0);          // axis of the component (0 z, 1 y, 2 x)
    int dq[3] = {nz + (A == 0), ny + (A == 1), nx + (A == 2)};
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    if (qopen[gid] < 0.5f) { acc[gid] = 0.0f; return; }
    device const float* W[3] = {wz, wy, wx};
    device const float* C[3] = {cz, cy, cx};
    device const float* CV[3] = {cvz, cvy, cvx};
    device const float* VEL[3] = {w, v, u};                // velocity component along axis 0 z, 1 y, 2 x
    int dV[3][3] = {{nz + 1, ny, nx}, {nz, ny + 1, nx}, {nz, ny, nx + 1}};
    float a = 0.0f;
    // ---- own axis A: fluxes at the cell centres either side
    {
        int n = dq[A], p = idx[A];
        if (p >= 1 && p <= n - 2) {
            float onA = (impz && A == 0) ? 0.0f : 1.0f;
            float F[2];
            for (int s = 0; s < 2; s++) {
                int cc = p - 1 + s;                        // midpoint between entries cc and cc+1
                float qc = at3(q, dq, idx, A, cc), qe = at3(q, dq, idx, A, cc + 1);
                float qw = at3(q, dq, idx, A, max(cc - 1, 0)), qee = at3(q, dq, idx, A, min(cc + 2, n - 1));
                float vel = 0.5f * (qc + qe);
                float qf = quick(qw, qc, qe, qee, vel, cc == 0 || cc == n - 2 || n < 3, scheme);
                float nuA = onA * at3(nuc, dc, idx, A, cc);          // the cell between the two entries
                F[s] = -vel * qf + nuA * (qe - qc) / W[A][cc];
            }
            a += (F[1] - F[0]) / CV[A][p];
        }
    }
    // ---- cross axes
    for (int D = 0; D < 3; D++) {
        if (D == A) continue;
        int n = dq[D], jD = idx[D];
        float on = (impz && D == 0) ? 0.0f : 1.0f;
        float Fe[2];
        for (int s = 0; s < 2; s++) {                     // s = 0: lower edge, 1: upper edge
            int e = jD - 1 + s;                           // edge between entries e and e+1
            if (e < 0 || e > n - 2) {                     // a domain-boundary edge
                bool lo = e < 0;
                int kind = dims[6 + 2 * (2 - D) + (lo ? 0 : 1)];
                float qb = at3(q, dq, idx, D, lo ? 0 : n - 1);
                float h = W[D][lo ? 0 : n - 1];
                if (kind == 1 || kind == 2) {
                    float g = lo ? (qb - 0.0f) / (h * 0.5f) : (0.0f - qb) / (h * 0.5f);
                    Fe[s] = on * at3(nuq, dq, idx, D, lo ? 0 : n - 1) * g;
                } else if (kind == 3 || kind == 4) {
                    float te = edgevel(VEL[D], dV[D], idx, A, D, lo ? 0 : dV[D][D] - 1);
                    Fe[s] = -te * qb;
                } else {
                    Fe[s] = 0.0f;
                }
                continue;
            }
            float qa = at3(q, dq, idx, D, e), qb = at3(q, dq, idx, D, e + 1);
            float qw = at3(q, dq, idx, D, max(e - 1, 0)), qee = at3(q, dq, idx, D, min(e + 2, n - 1));
            float tv = edgevel(VEL[D], dV[D], idx, A, D, e + 1);
            float qf = quick(qw, qa, qb, qee, tv, e == 0 || e == n - 2 || n < 3, scheme);
            bool sa = at3(qopen, dq, idx, D, e) < 0.5f, sb = at3(qopen, dq, idx, D, e + 1) < 0.5f;
            float g;
            if (sa && sb) g = 0.0f;
            else if (sb) g = (0.0f - qa) / (W[D][e] * 0.5f);
            else if (sa) g = (qb - 0.0f) / (W[D][e + 1] * 0.5f);
            else g = (qb - qa) / C[D][e];
            float na = at3(nuq, dq, idx, D, e), nb = at3(nuq, dq, idx, D, e + 1);
            float nue = sa ? nb : (sb ? na : 0.5f * (na + nb));
            Fe[s] = ((sa || sb) ? 0.0f : -tv * qf) + on * nue * g;
        }
        a += (Fe[1] - Fe[0]) / W[D][jD];
    }
    acc[gid] = a;
}

// implicit z diffusion of one component: (1 + dt (cl + cu + cw)) q_k - dt cl q_k-1 - dt cu q_k+1 = q*_k
kernel void zsolve(device float* q, device float* cp, device float* dp, device const float* cl,
                   device const float* cu, device const float* cw, device const float* fixedm,
                   device const int* dims, device const float* fpar, uint gid [[thread_position_in_grid]]) {
    int nq = dims[0], n1 = dims[1], n2 = dims[2];      // q dims: z entries, y, x
    float dt = fpar[1];
    int col = n1 * n2;
    if ((int)gid >= col) return;
    for (int k = 0; k < nq; k++) {
        int c = k * col + gid;
        bool fx = fixedm[c] > 0.5f;
        float ak = fx ? 0.0f : -dt * cl[c];
        float ck = fx ? 0.0f : -dt * cu[c];
        float bk = fx ? 1.0f : 1.0f + dt * (cl[c] + cu[c] + cw[c]);
        if (k == 0) { cp[c] = ck / bk; dp[c] = q[c] / bk; }
        else {
            float m = bk - ak * cp[c - col];
            cp[c] = ck / m;
            dp[c] = (q[c] - ak * dp[c - col]) / m;
        }
    }
    q[(nq - 1) * col + gid] = dp[(nq - 1) * col + gid];
    for (int k = nq - 2; k >= 0; k--) {
        int c = k * col + gid;
        q[c] = dp[c] - cp[c] * q[c + col];
    }
}
"""


class FlowKernels:
    """Holds the per-model constant buffers; lib is a compile_shader library or a msl_host.HostLib."""

    def __init__(self, mac, lib=None, device="mps", host=False):
        self.m, self.dev, self.host = mac, device, host
        if lib is None:
            if str(device).startswith("cuda"):
                from .cuda_host import CudaLib
                lib = CudaLib(MSL)
            else:
                lib = torch.mps.compile_shader(MSL)
        self.lib = lib
        g = mac.g
        f32 = (lambda a: np.ascontiguousarray(np.asarray(a, np.float32))) if host else \
              (lambda a: torch.as_tensor(np.asarray(a, np.float32), device=device))
        self.f32 = f32
        self.metric = [f32(g.dx), f32(g.dy), f32(g.dz), f32(np.diff(g.xc)), f32(np.diff(g.yc)), f32(np.diff(g.zc)),
                       f32(mac.dxc.cpu().numpy()), f32(mac.dyc.cpu().numpy()), f32(mac.dzc.cpu().numpy())]
        kinds = [KIND[mac.bc.kind(d)] for d in ("-x", "+x", "-y", "+y", "-z", "+z")]
        self.dims = {}
        for c, comp in enumerate(("u", "v", "w")):
            d = [g.nx, g.ny, g.nz, c, 1 if mac.scheme == "quick" else 0, 1 if mac.implicit_z else 0] + kinds
            self.dims[comp] = np.array(d, np.int32) if host else torch.tensor(d, dtype=torch.int32, device=device)
        ax = {"u": 2, "v": 1, "w": 0}
        self.qopen = {c: f32((mac._solidmask(ax[c]) > 0.5).cpu().numpy().astype(np.float32)) for c in ("u", "v", "w")}
        self.refresh_nu()

    def refresh_nu(self):
        """(Re)load nu + nu_t (cells and q positions) and the implicit-z coefficients from the MAC solver."""
        mac, f32 = self.m, self.f32
        self.nuc = f32(mac.nu_c.detach().cpu().numpy())
        self.nuqs = {c: f32(mac.nuq(c).detach().cpu().numpy()) for c in ("u", "v", "w")}
        device, host = self.dev, self.host
        if mac.implicit_z:
            self.z = {}
            for c in ("u", "v", "w"):
                cl, cu, cw, fx = mac._zcoef[c]
                sh = cl.shape
                zd = [sh[0], sh[1], sh[2]]
                self.z[c] = (f32(cl.cpu().numpy()), f32(cu.cpu().numpy()), f32(cw.cpu().numpy()),
                             f32(fx.cpu().numpy().astype(np.float32)),
                             np.array(zd, np.int32) if host else torch.tensor(zd, dtype=torch.int32, device=device))

    def rhs(self, u, v, w):
        out = []
        nu = float(self.m.nu)
        fpar = np.array([nu, 0.0], np.float32) if self.host else torch.tensor([nu, 0.0], dtype=torch.float32, device=self.dev)
        for comp, q in (("u", u), ("v", v), ("w", w)):
            acc = np.empty_like(q) if self.host else torch.empty_like(q)
            n = q.size if self.host else q.numel()
            self.lib.mom_rhs(acc, q, u, v, w, self.qopen[comp], *self.metric, self.nuc, self.nuqs[comp],
                             self.dims[comp], fpar, threads=n)
            out.append(acc)
        return out

    def zsolve(self, q, comp, dt):
        cl, cu, cw, fx, zd = self.z[comp]
        fpar = np.array([self.m.nu, dt], np.float32) if self.host else torch.tensor([self.m.nu, dt], dtype=torch.float32, device=self.dev)
        cp = np.empty_like(q) if self.host else torch.empty_like(q)
        dp = np.empty_like(q) if self.host else torch.empty_like(q)
        sh = q.shape
        self.lib.zsolve(q, cp, dp, cl, cu, cw, fx, zd, fpar, threads=sh[1] * sh[2])
        return q
