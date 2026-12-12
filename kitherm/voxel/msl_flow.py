"""GPU kernels of the voxel method's air: steady flow (SIMPLEC) and conjugate energy, in MSL.

Written once, as kitherm.voxel.msl: Metal compiles them on Apple GPUs
(kitherm.voxel.native's backend), kitherm.voxel.msl_host compiles the same
source as C++ for the tests. They follow the feasibility study's PyTorch
solver (case_studies/voxel_gpu/voxel/steady.py, flow.py, op7.py) operation
for operation; tests/test_voxel_air.py checks them against it.

Layout [k, j, i] = [z, y, x], x fastest. A velocity component lives on the
faces normal to its axis: u [nz, ny, nx+1], v [nz, ny+1, nx], w [nz+1, ny, nx].
Inside a kernel "A" is the component's axis in [z, y, x] order (u: 2, v: 1,
w: 0) and "D" a direction; per-axis arrays (W cell widths, C centre
distances, CV control-volume widths) are indexed [z, y, x] the same way.

dims (int32), one buffer per component and use:
  0 nx  1 ny  2 nz  3 comp (0 u, 1 v, 2 w)  4 scheme (0 upwind, 1 QUICK)
  5 unused  6..11 kind of the sides -x +x -y +y -z +z
  12 side (0 low, 1 high: open_side, outlet_copy)  13 buoyancy on
kinds: 0 slip, 1 wall, 2 inlet, 3 outlet, 4 open.
fpar (float32): 0 nu  1 beta  2 gx  3 gy  4 gz  5 U (inlet speed)

Flow kernels                                         one thread per
  mom_resid    momentum residual R of one component  velocity face
               (QUICK advection, diffusion, wall shear, still room,
               buoyancy, - grad p), 0 off the free faces
  mom_coeffs   the implicit update's 7-point system  velocity face
               (first-order upwind + diffusion, 1/tau)
  open_side    an open side's normal-velocity change boundary face
  outlet_copy  zero normal gradient at an outlet     boundary face
  vel_bc       inlet / wall / slip values, blocked   velocity face
               faces to 0
  neg_div      - div(u) on fluid cells (pressure rhs) cell
  correct      u -= tau grad(phi)                    velocity face
  add_to       y += x                                entry
  cell_rate    |u|/dx + |v|/dy + |w|/dz per cell     cell
  rate_part, max_final   max(rate tau) (two passes)
  lvel_nut     LVEL eddy viscosity (Spalding's law), cell
               wake-only cut-off, relaxation
  nuq_make     nu at a component's faces             velocity face
Non-symmetric 7-point systems (momentum and energy)
  apply_ns, resid_ns, zline_ns (zebra z-line Gauss-Seidel)
Energy multigrid and FGMRES
  prolong_add1, mdot_part, mdot_final, gs_sub, vrow_scale, vrow_get,
  vrow_set, lincomb
"""

MSL_FLOW = r"""
#include <metal_stdlib>
using namespace metal;

inline int lin(int k, int j, int i, int n1, int n2) { return (k * n1 + j) * n2 + i; }

// a[idx with idx[ax] = t], a of dims d
inline float at3(device const float* a, thread const int* d, thread const int* idx, int ax, int t) {
    int c[3] = {idx[0], idx[1], idx[2]};
    c[ax] = t;
    return a[lin(c[0], c[1], c[2], d[1], d[2])];
}

inline int li3(thread const int* d, thread const int* idx, int ax, int t) {
    int c[3] = {idx[0], idx[1], idx[2]};
    c[ax] = t;
    return lin(c[0], c[1], c[2], d[1], d[2]);
}

inline float quick(float qW, float qP, float qE, float qEE, float vel, bool at_end, int scheme) {
    if (scheme == 0 || at_end) return vel >= 0.0f ? qP : qE;
    return vel >= 0.0f ? 0.75f * qP + 0.375f * qE - 0.125f * qW
                       : 0.75f * qE + 0.375f * qP - 0.125f * qEE;
}

// the D-component of the velocity (array T of dims dT) at the edge t along D of q's entry idx,
// averaged along A to q's position (q has one entry more than T's cells along A)
inline float edgevel(device const float* T, thread const int* dT, thread const int* idx, int A, int D, int t) {
    int c[3] = {idx[0], idx[1], idx[2]};
    c[D] = t;
    int m = dT[A];
    int p = idx[A];
    int p0 = clamp(p - 1, 0, m - 1), p1 = clamp(p, 0, m - 1);
    int c0[3] = {c[0], c[1], c[2]}; c0[A] = p0;
    int c1[3] = {c[0], c[1], c[2]}; c1[A] = p1;
    return 0.5f * (T[lin(c0[0], c0[1], c0[2], dT[1], dT[2])] + T[lin(c1[0], c1[1], c1[2], dT[1], dT[2])]);
}

inline void qdims(device const int* dims, thread int* dc, thread int* dq, thread int& A) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    A = 2 - dims[3];
    dc[0] = nz; dc[1] = ny; dc[2] = nx;
    dq[0] = nz + (A == 0); dq[1] = ny + (A == 1); dq[2] = nx + (A == 2);
}

inline int kind_of(device const int* dims, int D, int hi) { return dims[6 + 2 * (2 - D) + hi]; }

// grad(phi) on a face of component axis A at entry idx (phi on cells, dims dc);
// 0 on closed domain faces, phi = 0 beyond outlet / open ones
inline float face_grad(device const float* ph, thread const int* dc, thread const int* idx, int A, int n,
                       device const float* WA, device const float* CA, device const int* dims) {
    int p = idx[A];
    if (p >= 1 && p <= n - 2) return (at3(ph, dc, idx, A, p) - at3(ph, dc, idx, A, p - 1)) / CA[p - 1];
    if (p == 0) {
        int k = kind_of(dims, A, 0);
        return (k == 3 || k == 4) ? at3(ph, dc, idx, A, 0) / (WA[0] * 0.5f) : 0.0f;
    }
    int k = kind_of(dims, A, 1);
    return (k == 3 || k == 4) ? -at3(ph, dc, idx, A, n - 2) / (WA[n - 2] * 0.5f) : 0.0f;
}

// ---------------------------------------------------------------- momentum residual
kernel void mom_resid(device float* R, device const float* q, device const float* u, device const float* v,
                      device const float* w, device const float* qopen, device const float* freem,
                      device const float* p, device const float* th,
                      device const float* wx, device const float* wy, device const float* wz,
                      device const float* cx, device const float* cy, device const float* cz,
                      device const float* cvx, device const float* cvy, device const float* cvz,
                      device const float* nuc, device const float* nuq,
                      device const int* dims, device const float* fpar, uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    if (freem[gid] < 0.5f) { R[gid] = 0.0f; return; }
    int nx = dims[0], ny = dims[1], nz = dims[2], scheme = dims[4];
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    device const float* W[3] = {wz, wy, wx};
    device const float* C[3] = {cz, cy, cx};
    device const float* CV[3] = {cvz, cvy, cvx};
    device const float* VEL[3] = {w, v, u};
    int dV[3][3] = {{nz + 1, ny, nx}, {nz, ny + 1, nx}, {nz, ny, nx + 1}};
    float a = 0.0f;
    // own axis: fluxes at the cell centres either side
    {
        int n = dq[A], pp = idx[A];
        if (pp >= 1 && pp <= n - 2) {
            float F[2];
            for (int s = 0; s < 2; s++) {
                int cc = pp - 1 + s;
                float qc = at3(q, dq, idx, A, cc), qe = at3(q, dq, idx, A, cc + 1);
                float qw = at3(q, dq, idx, A, max(cc - 1, 0)), qee = at3(q, dq, idx, A, min(cc + 2, n - 1));
                float vel = 0.5f * (qc + qe);
                float qf = quick(qw, qc, qe, qee, vel, cc == 0 || cc == n - 2 || n < 3, scheme);
                F[s] = -vel * qf + at3(nuc, dc, idx, A, cc) * (qe - qc) / W[A][cc];
            }
            a += (F[1] - F[0]) / CV[A][pp];
        }
    }
    // cross directions
    for (int D = 0; D < 3; D++) {
        if (D == A) continue;
        int n = dq[D], jD = idx[D];
        float Fe[2];
        for (int s = 0; s < 2; s++) {
            int e = jD - 1 + s;
            if (e < 0 || e > n - 2) {                       // a domain-boundary edge
                bool lo = e < 0;
                int kind = kind_of(dims, D, lo ? 0 : 1);
                float qb = at3(q, dq, idx, D, lo ? 0 : n - 1);
                float h = W[D][lo ? 0 : n - 1];
                if (kind == 1 || kind == 2) {
                    float g = lo ? qb / (h * 0.5f) : -qb / (h * 0.5f);
                    Fe[s] = at3(nuq, dq, idx, D, lo ? 0 : n - 1) * g;
                } else if (kind == 3 || kind == 4) {
                    float te = edgevel(VEL[D], dV[D], idx, A, D, lo ? 0 : dV[D][D] - 1);
                    Fe[s] = -te * qb;
                    if (kind == 4) {                          // still room: air drawn in brings no sideways momentum
                        float into = max((lo ? 1.0f : -1.0f) * te, 0.0f);
                        a -= into * qb / h;
                    }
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
            else if (sb) g = -qa / (W[D][e] * 0.5f);
            else if (sa) g = qb / (W[D][e + 1] * 0.5f);
            else g = (qb - qa) / C[D][e];
            float na = at3(nuq, dq, idx, D, e), nb = at3(nuq, dq, idx, D, e + 1);
            float nue = sa ? nb : (sb ? na : 0.5f * (na + nb));
            Fe[s] = ((sa || sb) ? 0.0f : -tv * qf) + nue * g;
        }
        a += (Fe[1] - Fe[0]) / W[D][jD];
    }
    // buoyancy (Boussinesq): -beta theta g on the faces along gravity, theta averaged to the face
    float gA = fpar[4 - A];
    int n = dq[A], pp = idx[A];
    if (dims[13] && gA != 0.0f && pp >= 1 && pp <= n - 2)
        a += -fpar[1] * 0.5f * (at3(th, dc, idx, A, pp - 1) + at3(th, dc, idx, A, pp)) * gA;
    a -= face_grad(p, dc, idx, A, n, W[A], C[A], dims);
    R[gid] = a;
}

// ---------------------------------------------------------------- the implicit update's system
// (1/tau + A(u)) du = R: first-order upwind + diffusion couplings (1/s), D their sum + walls + outflow + 1/tau;
// rows of faces that are not free: D = 1, no couplings
kernel void mom_coeffs(device float* Dg, device float* aW, device float* aE, device float* aS, device float* aN,
                       device float* aB, device float* aT, device const float* q, device const float* u,
                       device const float* v, device const float* w, device const float* qopen,
                       device const float* freem, device const float* tau,
                       device const float* wx, device const float* wy, device const float* wz,
                       device const float* cx, device const float* cy, device const float* cz,
                       device const float* cvx, device const float* cvy, device const float* cvz,
                       device const float* nuc, device const float* nuq,
                       device const int* dims, uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    if (freem[gid] < 0.5f) {
        Dg[gid] = 1.0f; aW[gid] = 0.0f; aE[gid] = 0.0f; aS[gid] = 0.0f; aN[gid] = 0.0f; aB[gid] = 0.0f; aT[gid] = 0.0f;
        return;
    }
    int nx = dims[0], ny = dims[1], nz = dims[2];
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    device const float* W[3] = {wz, wy, wx};
    device const float* C[3] = {cz, cy, cx};
    device const float* CV[3] = {cvz, cvy, cvx};
    device const float* VEL[3] = {w, v, u};
    int dV[3][3] = {{nz + 1, ny, nx}, {nz, ny + 1, nx}, {nz, ny, nx + 1}};
    float lo[3] = {0.0f, 0.0f, 0.0f}, hi[3] = {0.0f, 0.0f, 0.0f};
    float ex = 0.0f, net = 0.0f;
    float qs = q[gid];
    {                                                       // own axis
        int n = dq[A], pp = idx[A];
        float cv = CV[A][pp];
        if (pp >= 1) {
            float vel = 0.5f * (at3(q, dq, idx, A, pp - 1) + qs);
            float dif = at3(nuc, dc, idx, A, pp - 1) / W[A][pp - 1];
            lo[A] = (max(vel, 0.0f) + dif) / cv;
            net -= vel / cv;
        }
        if (pp <= n - 2) {
            float vel = 0.5f * (qs + at3(q, dq, idx, A, pp + 1));
            float dif = at3(nuc, dc, idx, A, pp) / W[A][pp];
            hi[A] = (max(-vel, 0.0f) + dif) / cv;
            net += vel / cv;
        }
    }
    float nself = nuq[gid];
    for (int D = 0; D < 3; D++) {
        if (D == A) continue;
        int n = dq[D], j = idx[D];
        float Wj = W[D][j];
        if (j >= 1) {                                       // the edge between entries j-1 and j
            float tv = edgevel(VEL[D], dV[D], idx, A, D, j);
            bool sa = at3(qopen, dq, idx, D, j - 1) < 0.5f, sb = qopen[gid] < 0.5f;
            float na = at3(nuq, dq, idx, D, j - 1), nb = nself;
            float dif = 0.5f * (na + nb) / C[D][j - 1];
            bool ok = !(sa || sb);
            if (ok) { lo[D] = (max(tv, 0.0f) + dif) / Wj; net -= tv / Wj; }
            if (sa && !sb) ex += 2.0f * nb / (Wj * Wj);
        } else {
            int kind = kind_of(dims, D, 0);
            if (kind == 1 || kind == 2) ex += 2.0f * nself / (Wj * Wj);
            else if (kind == 3 || kind == 4) {
                float o = -edgevel(VEL[D], dV[D], idx, A, D, 0);
                net += (kind == 4 ? max(o, 0.0f) : o) / Wj;
            }
        }
        if (j <= n - 2) {                                   // the edge between entries j and j+1
            float tv = edgevel(VEL[D], dV[D], idx, A, D, j + 1);
            bool sa = qopen[gid] < 0.5f, sb = at3(qopen, dq, idx, D, j + 1) < 0.5f;
            float na = nself, nb = at3(nuq, dq, idx, D, j + 1);
            float dif = 0.5f * (na + nb) / C[D][j];
            bool ok = !(sa || sb);
            if (ok) { hi[D] = (max(-tv, 0.0f) + dif) / Wj; net += tv / Wj; }
            if (sb && !sa) ex += 2.0f * na / (Wj * Wj);
        } else {
            int kind = kind_of(dims, D, 1);
            if (kind == 1 || kind == 2) ex += 2.0f * nself / (Wj * Wj);
            else if (kind == 3 || kind == 4) {
                float o = edgevel(VEL[D], dV[D], idx, A, D, n);
                net += (kind == 4 ? max(o, 0.0f) : o) / Wj;
            }
        }
    }
    aW[gid] = lo[2]; aE[gid] = hi[2]; aS[gid] = lo[1]; aN[gid] = hi[1]; aB[gid] = lo[0]; aT[gid] = hi[0];
    Dg[gid] = lo[0] + lo[1] + lo[2] + hi[0] + hi[1] + hi[2] + ex + max(net, 0.0f) + 1.0f / tau[gid];
}

// ---------------------------------------------------------------- boundaries
// the open side's normal velocity change from the momentum of the half cell behind it: air drawn in has
// total pressure 0, air leaving static pressure 0. One thread per entry of the side (dims[12]: 0 low, 1 high).
kernel void open_side(device float* dout, device const float* q, device const float* p, device const float* tau,
                      device const float* qopen, device const float* th,
                      device const float* wx, device const float* wy, device const float* wz,
                      device const int* dims, device const float* fpar, uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int B0 = A == 0 ? 1 : 0, B1 = A == 2 ? 1 : 2;           // the side's two in-plane axes, in order
    if ((int)gid >= dq[B0] * dq[B1]) return;
    int idx[3];
    idx[B0] = (int)gid / dq[B1]; idx[B1] = (int)gid % dq[B1];
    int hi = dims[12];
    int n = dq[A];
    idx[A] = hi ? n - 1 : 0;
    int e = li3(dq, idx, A, idx[A]);
    int jn = li3(dq, idx, A, hi ? n - 2 : 1);
    int cb = hi ? n - 2 : 0;                                  // the cell behind the side
    device const float* W[3] = {wz, wy, wx};
    float wb = W[A][cb];
    float sg = hi ? -1.0f : 1.0f;
    float un = sg * q[e];
    float inn = max(un, 0.0f), ext = max(-un, 0.0f);
    float r = -(at3(p, dc, idx, A, cb) + 0.5f * inn * inn) / (wb * 0.5f) + ext * (sg * q[jn] - un) / wb;
    float gA = fpar[4 - A];
    if (dims[13] && gA != 0.0f && ext > 0.0f) r -= sg * fpar[1] * gA * at3(th, dc, idx, A, cb);
    float d = r / (1.0f / tau[e] + (2.0f * inn + ext) / wb);
    dout[e] = sg * d * qopen[e];
}

// outlet: zero normal gradient (the side's entry takes its neighbour's value)
kernel void outlet_copy(device float* q, device const int* dims, uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int B0 = A == 0 ? 1 : 0, B1 = A == 2 ? 1 : 2;
    if ((int)gid >= dq[B0] * dq[B1]) return;
    int idx[3];
    idx[B0] = (int)gid / dq[B1]; idx[B1] = (int)gid % dq[B1];
    int hi = dims[12], n = dq[A];
    idx[A] = 0;
    q[li3(dq, idx, A, hi ? n - 1 : 0)] = q[li3(dq, idx, A, hi ? n - 2 : 1)];
}

// inlet: U into the box; slip / wall sides: no normal flow; faces next to a blocked cell: 0
kernel void vel_bc(device float* q, device const float* qopen, device const int* dims, device const float* fpar,
                   uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    int pp = idx[A], n = dq[A];
    float val = q[gid];
    if (pp == 0) {
        int k = kind_of(dims, A, 0);
        if (k == 2) val = fpar[5];
        else if (k == 0 || k == 1) val = 0.0f;
    }
    if (pp == n - 1) {
        int k = kind_of(dims, A, 1);
        if (k == 2) val = -fpar[5];
        else if (k == 0 || k == 1) val = 0.0f;
    }
    q[gid] = val * qopen[gid];
}

// ---------------------------------------------------------------- pressure correction
// out = -div(u) (net inflow, m3/s) on fluid cells     dims: nx, ny, nz
kernel void neg_div(device float* out, device const float* u, device const float* v, device const float* w,
                    device const float* F, device const float* wx, device const float* wy, device const float* wz,
                    device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    float dx = wx[i], dy = wy[j], dz = wz[k];
    float d = (u[(k * ny + j) * (nx + 1) + i + 1] - u[(k * ny + j) * (nx + 1) + i]) * dy * dz
            + (v[(k * (ny + 1) + j + 1) * nx + i] - v[(k * (ny + 1) + j) * nx + i]) * dx * dz
            + (w[((k + 1) * ny + j) * nx + i] - w[(k * ny + j) * nx + i]) * dx * dy;
    out[gid] = -d * F[gid];
}

// q -= tau grad(phi) on the open faces
kernel void correct(device float* q, device const float* ph, device const float* tau, device const float* qopen,
                    device const float* wx, device const float* wy, device const float* wz,
                    device const float* cx, device const float* cy, device const float* cz,
                    device const int* dims, uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    if (qopen[gid] < 0.5f) return;
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    device const float* W[3] = {wz, wy, wx};
    device const float* C[3] = {cz, cy, cx};
    q[gid] -= tau[gid] * face_grad(ph, dc, idx, A, dq[A], W[A], C[A], dims);
}

// y += x                                                  dims: n
kernel void add_to(device float* y, device const float* x, device const int* dims, uint gid [[thread_position_in_grid]]) {
    if ((int)gid >= dims[0]) return;
    y[gid] += x[gid];
}

// ---------------------------------------------------------------- pseudo-time step
inline float rate_at(int gid, int nx, int ny, int nz, device const float* u, device const float* v,
                     device const float* w, device const float* wx, device const float* wy, device const float* wz) {
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    float ru = max(fabs(u[(k * ny + j) * (nx + 1) + i]), fabs(u[(k * ny + j) * (nx + 1) + i + 1])) / wx[i];
    float rv = max(fabs(v[(k * (ny + 1) + j) * nx + i]), fabs(v[(k * (ny + 1) + j + 1) * nx + i])) / wy[j];
    float rw = max(fabs(w[(k * ny + j) * nx + i]), fabs(w[((k + 1) * ny + j) * nx + i])) / wz[k];
    return ru + rv + rw;
}

// |u|/dx + |v|/dy + |w|/dz per cell (1/s)                 dims: nx, ny, nz
kernel void cell_rate(device float* out, device const float* u, device const float* v, device const float* w,
                      device const float* wx, device const float* wy, device const float* wz,
                      device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    out[gid] = rate_at(gid, nx, ny, nz, u, v, w, wx, wy, wz);
}

// max over cells of rate * tau_c, first pass                dims: nx, ny, nz, T
kernel void rate_part(device float* part, device const float* u, device const float* v, device const float* w,
                      device const float* tauc, device const float* wx, device const float* wy, device const float* wz,
                      device const int* dims, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], T = dims[3];
    if ((int)gid >= T) return;
    float m = 0.0f;
    for (int c = gid; c < nx * ny * nz; c += T) m = max(m, rate_at(c, nx, ny, nz, u, v, w, wx, wy, wz) * tauc[c]);
    part[gid] = m;
}

// scal[slot] = max of part                                  dims: T, slot
kernel void max_final(device float* scal, device const float* part, device const int* dims,
                      uint gid [[thread_position_in_grid]]) {
    if (gid != 0) return;
    float m = 0.0f;
    for (int t = 0; t < dims[0]; t++) m = max(m, part[t]);
    scal[dims[1]] = m;
}

// ---------------------------------------------------------------- LVEL
// exp(x) - 1 - x - x^2/2 and the same less x^3/6, without float32 cancellation for small x
inline float ex2(float x) {
    if (x < 1.0f) { float t = x * x * x / 6.0f, s = t; for (int n = 4; n < 14; n++) { t *= x / n; s += t; } return s; }
    return exp(x) - 1.0f - x - 0.5f * x * x;
}
inline float ex3(float x) {
    if (x < 1.0f) { float t = x * x * x * x / 24.0f, s = t; for (int n = 5; n < 15; n++) { t *= x / n; s += t; } return s; }
    return exp(x) - 1.0f - x - 0.5f * x * x - x * x * x / 6.0f;
}

// nu_t per cell from its speed and wall distance L (Spalding's law of the wall, kitherm.flow.lvel_nut);
// wake-only: times clip(L / delta - 1, 0, 1); relaxed against the last nu_t; nuc = nu + nu_t on air cells.
// dims: nx, ny, nz, wake, first      fpar: nu, delta, relax
kernel void lvel_nut(device float* nut, device float* nuc, device const float* u, device const float* v,
                     device const float* w, device const float* L, device const float* fluid,
                     device const int* dims, device const float* fpar, uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    const float KAPPA = 0.41f, E = 8.6f;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    float uc = 0.5f * (u[(k * ny + j) * (nx + 1) + i] + u[(k * ny + j) * (nx + 1) + i + 1]);
    float vc = 0.5f * (v[(k * (ny + 1) + j) * nx + i] + v[(k * (ny + 1) + j + 1) * nx + i]);
    float wc = 0.5f * (w[(k * ny + j) * nx + i] + w[((k + 1) * ny + j) * nx + i]);
    float sp = sqrt(uc * uc + vc * vc + wc * wc);
    float nu = fpar[0], Lc = L[gid], val = 0.0f;
    if (Lc > 0.0f && Lc < 1e30f) {
        float Re = max(sp * Lc / nu, 0.0f);
        float up = sqrt(Re);
        if (Re > 100.0f) up = log(E * sqrt(Re)) / KAPPA;
        for (int it = 0; it < 40; it++) {
            float ku = min(KAPPA * up, 60.0f);
            float yp = up + ex3(ku) / E;
            float dyp = 1.0f + KAPPA * ex2(ku) / E;
            float f = up * yp - Re;
            float df = yp + up * dyp;
            float step = f / max(df, 1e-30f);
            up = max(up - step, 0.5f * up);
            if (fabs(step) <= 1e-7f * max(up, 1e-12f)) break;
        }
        float ku = min(KAPPA * up, 60.0f);
        val = nu * KAPPA * ex2(ku) / E;
    }
    if (dims[3]) val *= clamp(Lc / fpar[1] - 1.0f, 0.0f, 1.0f);
    if (!dims[4]) val = fpar[2] * val + (1.0f - fpar[2]) * nut[gid];
    nut[gid] = val;
    nuc[gid] = nu + val * fluid[gid];
}

// nu at a component's faces: the mean of the cells either side (the inner cell at the domain's sides)
kernel void nuq_make(device float* nuq, device const float* nuc, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int dc[3], dq[3], A;
    qdims(dims, dc, dq, A);
    int N = dq[0] * dq[1] * dq[2];
    if ((int)gid >= N) return;
    int idx[3] = {(int)gid / (dq[1] * dq[2]), ((int)gid / dq[2]) % dq[1], (int)gid % dq[2]};
    int m = dc[A], pp = idx[A];
    nuq[gid] = 0.5f * (at3(nuc, dc, idx, A, max(pp - 1, 0)) + at3(nuc, dc, idx, A, min(pp, m - 1)));
}

// ---------------------------------------------------------------- non-symmetric 7-point systems
// D x_P - aW x_W - aE x_E - aS x_S - aN x_N - aB x_B - aT x_T = b      dims: nx, ny, nz, colour
inline float nbsum(int c, int i, int j, int nx, int ny, device const float* x,
                   device const float* aW, device const float* aE, device const float* aS, device const float* aN) {
    float s = 0.0f;
    if (i > 0)      s += aW[c] * x[c - 1];
    if (i + 1 < nx) s += aE[c] * x[c + 1];
    if (j > 0)      s += aS[c] * x[c - nx];
    if (j + 1 < ny) s += aN[c] * x[c + nx];
    return s;
}

inline float ns_ax(int c, int nx, int ny, int nz, device const float* x, device const float* D,
                   device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                   device const float* aB, device const float* aT) {
    int sxy = nx * ny;
    int i = c % nx, j = (c / nx) % ny, k = c / sxy;
    float v = D[c] * x[c] - nbsum(c, i, j, nx, ny, x, aW, aE, aS, aN);
    if (k > 0)      v -= aB[c] * x[c - sxy];
    if (k + 1 < nz) v -= aT[c] * x[c + sxy];
    return v;
}

kernel void apply_ns(device float* y, device const float* x, device const float* D,
                     device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                     device const float* aB, device const float* aT, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    y[gid] = ns_ax(gid, nx, ny, nz, x, D, aW, aE, aS, aN, aB, aT);
}

// r = b - A x
kernel void resid_ns(device float* r, device const float* b, device const float* x, device const float* D,
                     device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                     device const float* aB, device const float* aT, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2];
    if ((int)gid >= nx * ny * nz) return;
    r[gid] = b[gid] - ns_ax(gid, nx, ny, nz, x, D, aW, aE, aS, aN, aB, aT);
}

// solve the z columns of one colour exactly, their x-y neighbours as they are   one thread per column
kernel void zline_ns(device float* x, device float* cp, device float* dp, device const float* b, device const float* D,
                     device const float* aW, device const float* aE, device const float* aS, device const float* aN,
                     device const float* aB, device const float* aT, device const int* dims,
                     uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], colour = dims[3], sxy = nx * ny;
    if ((int)gid >= sxy) return;
    int i = gid % nx, j = gid / nx;
    if (((i + j) & 1) != colour) return;
    float cq = 0.0f, dq = 0.0f;
    for (int k = 0; k < nz; k++) {
        int c = gid + k * sxy;
        float lo = k > 0 ? aB[c] : 0.0f, up = k + 1 < nz ? aT[c] : 0.0f;
        float m = D[c] - lo * cq;
        dq = (b[c] + nbsum(c, i, j, nx, ny, x, aW, aE, aS, aN) + lo * dq) / m;
        cq = up / m;
        cp[c] = cq; dp[c] = dq;
    }
    float xn = 0.0f;
    for (int k = nz - 1; k >= 0; k--) {
        int c = gid + k * sxy;
        xn = dp[c] + (k + 1 < nz ? cp[c] * xn : 0.0f);
        x[c] = xn;
    }
}

// ---------------------------------------------------------------- energy multigrid + FGMRES
// x += e(coarse parent)                                     dims: nx, ny, nz, NX, NY
kernel void prolong_add1(device float* x, device const float* ec, device const int* dims,
                         uint gid [[thread_position_in_grid]]) {
    int nx = dims[0], ny = dims[1], nz = dims[2], NX = dims[3], NY = dims[4];
    if ((int)gid >= nx * ny * nz) return;
    int i = gid % nx, j = (gid / nx) % ny, k = gid / (nx * ny);
    x[gid] += ec[(k * NY + j / 2) * NX + i / 2];
}

// m dot products V[i] . w, first pass: part[i T + t]        threads T m; dims: n, T, m
kernel void mdot_part(device float* part, device const float* V, device const float* w, device const int* dims,
                      uint gid [[thread_position_in_grid]]) {
    int n = dims[0], T = dims[1], m = dims[2];
    if ((int)gid >= T * m) return;
    int i = gid / T, t = gid % T;
    device const float* Vi = V + i * n;
    float s = 0.0f;
    for (int c = t; c < n; c += T) s += Vi[c] * w[c];
    part[gid] = s;
}

// scal[slot + i] = sum_t part[i T + t]                      threads m; dims: T, m, slot
kernel void mdot_final(device float* scal, device const float* part, device const int* dims,
                       uint gid [[thread_position_in_grid]]) {
    int T = dims[0], m = dims[1], slot = dims[2];
    if ((int)gid >= m) return;
    float s = 0.0f;
    for (int t = 0; t < T; t++) s += part[gid * T + t];
    scal[slot + gid] = s;
}

// w -= sum_i scal[slot + i] V[i]                            dims: n, m, slot
kernel void gs_sub(device float* w, device const float* V, device const float* scal, device const int* dims,
                   uint gid [[thread_position_in_grid]]) {
    int n = dims[0], m = dims[1], slot = dims[2];
    if ((int)gid >= n) return;
    float s = 0.0f;
    for (int i = 0; i < m; i++) s += scal[slot + i] * V[i * n + gid];
    w[gid] -= s;
}

// V[row] = x * fpar[0]                                      dims: n, row
kernel void vrow_scale(device float* V, device const float* x, device const float* fpar, device const int* dims,
                       uint gid [[thread_position_in_grid]]) {
    int n = dims[0];
    if ((int)gid >= n) return;
    V[dims[1] * n + gid] = x[gid] * fpar[0];
}

// out = V[row]                                              dims: n, row
kernel void vrow_get(device float* out, device const float* V, device const int* dims, uint gid [[thread_position_in_grid]]) {
    int n = dims[0];
    if ((int)gid >= n) return;
    out[gid] = V[dims[1] * n + gid];
}

// V[row] = x                                                dims: n, row
kernel void vrow_set(device float* V, device const float* x, device const int* dims, uint gid [[thread_position_in_grid]]) {
    int n = dims[0];
    if ((int)gid >= n) return;
    V[dims[1] * n + gid] = x[gid];
}

// x += sum_i y[i] Z[i]                                      dims: n, m
kernel void lincomb(device float* x, device const float* Z, device const float* y, device const int* dims,
                    uint gid [[thread_position_in_grid]]) {
    int n = dims[0], m = dims[1];
    if ((int)gid >= n) return;
    float s = 0.0f;
    for (int i = 0; i < m; i++) s += y[i] * Z[i * n + gid];
    x[gid] += s;
}
"""
