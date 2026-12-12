"""Analytic reference: a uniform-flux rectangular source on a layered board.

The board (a x b) sits on an isothermal base; all its sides and the rest of
its top are adiabatic. This is the Fourier series of the rectangular flux
channel (Muzychka, Culham and Yovanovich, J. Electronic Packaging 125 (2003)
178 and 126 (2004) 115), as used by KiTherm's analytic verification deck
(case_studies/analytic_verification). Its tables are reproduced to 1e-4 by
`python -m voxel.analytic` (see CASES / DECK below).

Units: metres, W/m K; results in K/W (temperature rise per watt).
"""
import numpy as np

# Layers listed bottom (on the isothermal base) to top: (thickness m, k)
STACKS = {
    "A": [(1.6e-3, 0.3)],
    "B": [(1.4e-3, 0.3), (70e-6, 385.0), (0.2e-3, 0.3)],
}

# name: (c, d, Xc, Yc) in mm on the 50 x 50 mm board; d=None means a strip (d = b)
CASES = {
    "full": (50, 50, 25, 25), "sq02": (2, 2, 25, 25), "sq05": (5, 5, 25, 25),
    "sq10": (10, 10, 25, 25), "sq20": (20, 20, 25, 25), "sq35": (35, 35, 25, 25),
    "offc": (10, 10, 15, 15), "edge": (10, 10, 5, 25), "corner": (10, 10, 5, 5),
    "st02": (2, None, 25, 25), "st05": (5, None, 25, 25), "st10": (10, None, 25, 25),
    "st20": (20, None, 25, 25),
}

# The deck's series values (mean rise over the source, K/W), for checking
DECK = {
    "A": {"full": 2.133, "sq02": 575.446, "sq05": 148.782, "sq10": 44.647, "sq20": 12.211,
          "sq35": 4.141, "offc": 44.647, "edge": 46.673, "corner": 48.845,
          "st02": 33.269, "st05": 17.654, "st10": 9.740, "st20": 5.102},
    "B": {"full": 2.133, "sq02": 164.725, "sq05": 36.033, "sq10": 13.440, "sq20": 5.562,
          "sq35": 2.824, "offc": 13.999, "edge": 16.510, "corner": 21.309,
          "st02": 10.303, "st05": 6.300, "st10": 4.571, "st20": 3.275},
}
DECK_CENTRE = {"A": {"sq02": 714.292}, "B": {"sq02": 183.343}}


def impedance(beta, layers):
    """Mode impedance at the top of the stack, built from the base up."""
    beta = np.asarray(beta, dtype=float)
    Z = np.zeros_like(beta)
    for t, k in layers:
        with np.errstate(divide="ignore", invalid="ignore"):
            th = np.tanh(beta * t)
            kb = k * beta
            one = th / kb
            Zl = np.where(beta > 0, (Z + one) / (1.0 + Z * kb * th), Z + t / k)
        Z = Zl
    return Z


def _S(lam, c, X):
    with np.errstate(divide="ignore", invalid="ignore"):
        s = 2.0 * np.cos(lam * X) * np.sin(lam * c / 2.0) / lam
    return np.where(lam > 0, s, c)


def rise(layers, a, b, c, d, Xc, Yc, terms=1500):
    """Mean and centre temperature rise per watt (K/W) of a c x d source at (Xc, Yc)."""
    m = np.arange(terms + 1)
    lam = m * np.pi / a
    Sm = _S(lam, c, Xc)
    em = np.where(m == 0, 1.0, 2.0)
    cm = np.cos(lam * Xc)
    strip = d >= b - 1e-12 and abs(Yc - b / 2) < 1e-12
    if strip:                                   # only n = 0 survives
        n = np.array([0]); mu = np.zeros(1); Tn = np.array([d]); en = np.ones(1); cn = np.ones(1)
    else:
        n = np.arange(terms + 1); mu = n * np.pi / b
        Tn = _S(mu, d, Yc); en = np.where(n == 0, 1.0, 2.0); cn = np.cos(mu * Yc)
    beta = np.sqrt(lam[:, None] ** 2 + mu[None, :] ** 2)
    Z = impedance(beta, layers)
    w = em[:, None] * en[None, :] * Z
    mean = float(np.sum(w * (Sm[:, None] ** 2) * (Tn[None, :] ** 2)) / (a * b * c * c * d * d))
    centre = float(np.sum(w * (Sm[:, None] * cm[:, None]) * (Tn[None, :] * cn[None, :])) / (a * b * c * d))
    return mean, centre


def case(stack, name, terms=1500, board=50.0):
    c, d, X, Y = CASES[name]
    d = board if d is None else d
    s = 1e-3
    return rise(STACKS[stack], board * s, board * s, c * s, d * s, X * s, Y * s, terms)


def self_check(verbose=True):
    """Half-space limit, term convergence and the deck's tables."""
    out = {}
    # half-space: 2 mm square on a 200 mm block of k 0.3 -> 0.4732/(k c)
    hs, _ = rise([(0.2, 0.3)], 0.2, 0.2, 2e-3, 2e-3, 0.1, 0.1, terms=1500)
    out["half_space"] = (hs, 0.4732 / (0.3 * 2e-3))
    worst = 0.0
    for st in ("A", "B"):
        for nm, ref in DECK[st].items():
            v, _ = case(st, nm)
            err = (v - ref) / ref
            worst = max(worst, abs(err))
            out[f"{st}_{nm}"] = (v, ref, err)
    for st, dd in DECK_CENTRE.items():
        for nm, ref in dd.items():
            _, v = case(st, nm)
            out[f"{st}_{nm}_centre"] = (v, ref, (v - ref) / ref)
    a1, _ = case("A", "sq05", terms=1500)
    a2, _ = case("A", "sq05", terms=3000)
    out["terms_1500_vs_3000"] = (a1 - a2) / a2
    out["worst_deck_err"] = worst
    if verbose:
        for k, v in out.items():
            print(k, v)
    return out


if __name__ == "__main__":
    self_check()
