"""Settings › Memory and meshing: what the guard does above the limit
(stop / warn and keep going) and the own solver's memory (direct / low
memory: conjugate gradients)."""
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import fem, server, settings, sysmem  # noqa: E402


def _settings(tmp_path, monkeypatch, data):
    f = tmp_path / "settings.json"
    f.write_text(json.dumps(data))
    monkeypatch.setattr(settings, "SETTINGS", f)
    for v in ("KT_MEMORY_GUARD", "KT_LINEAR"):
        monkeypatch.delenv(v, raising=False)
    return f


def test_defaults_settings_and_environment(tmp_path, monkeypatch):
    _settings(tmp_path, monkeypatch, {})
    assert sysmem.guard_action() == "stop" and fem.solver_memory() == "direct"
    _settings(tmp_path, monkeypatch, {"memory_guard_action": "warn", "solver_memory": "lowmem"})
    assert sysmem.guard_action() == "warn" and fem.solver_memory() == "lowmem"
    assert fem._default_kind(None) == "lowmem" and fem._default_kind("sparta") == "sparta"
    monkeypatch.setenv("KT_MEMORY_GUARD", "stop")
    monkeypatch.setenv("KT_LINEAR", "direct")
    assert sysmem.guard_action() == "stop" and fem.solver_memory() == "direct"
    _settings(tmp_path, monkeypatch, {"memory_guard_action": "ignore", "solver_memory": "magic"})
    assert sysmem.guard_action() == "stop" and fem.solver_memory() == "direct"


def test_server_saves_both(tmp_path, monkeypatch):
    f = _settings(tmp_path, monkeypatch, {})
    h = server.Handler.__new__(server.Handler)
    env = h.api_settings({}, {"memory_guard_action": "warn", "solver_memory": "lowmem"})
    s = json.loads(f.read_text())
    assert s["memory_guard_action"] == "warn" and s["solver_memory"] == "lowmem"
    assert env["memory"]["action"] == "warn"
    h.api_settings({}, {"memory_guard_action": "explode", "solver_memory": "huge"})      # unknown values ignored
    s = json.loads(f.read_text())
    assert s["memory_guard_action"] == "warn" and s["solver_memory"] == "lowmem"


class FakeProc:
    """A job that runs for `n` polls, at 99 % memory in use the whole time."""
    def __init__(self, n):
        self.n, self.pid = n, 12345

    def poll(self):
        self.n -= 1
        return None if self.n > 0 else 0


def _watch(monkeypatch, action, polls=6):
    monkeypatch.setattr(sysmem, "tree_rss", lambda pid: 3 << 30)
    monkeypatch.setattr(sysmem, "system", lambda: dict(total=100 << 30, available=1 << 30))
    monkeypatch.setattr(sysmem, "limit_pct", lambda: 90.0)
    monkeypatch.setattr(sysmem, "guard_action", lambda: action)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    job = server.Job()
    killed = []
    monkeypatch.setattr(server.Job, "_kill_tree", staticmethod(lambda proc, grace=3.0: killed.append(proc)))
    job._watch(FakeProc(polls))
    return job, killed


def test_guard_warn_keeps_going(monkeypatch):
    job, killed = _watch(monkeypatch, "warn")
    assert not killed and job.mem["over"] is True
    warns = [ln for ln in job.lines if "memory above the limit" in ln]
    assert len(warns) == 1 and "Keeping going" in warns[0]            # one line per crossing, not per second


def test_guard_stop_stops(monkeypatch):
    job, killed = _watch(monkeypatch, "stop")
    assert len(killed) == 1 and any("stopped by the memory guard" in ln for ln in job.lines)


def test_lowmem_matches_direct():
    """A stiff, high-contrast SPD system (copper next to laminate): CG gives
    the direct solution, with Jacobi (no pyamg here) or pyamg."""
    from scipy import sparse
    rng = np.random.default_rng(1)
    n = 22
    k = np.where((np.arange(n) % 5 == 0)[None, None, :], 400.0, 0.3) * np.ones((n, n, n))   # copper layers in laminate, 1300:1
    idx = np.arange(n ** 3).reshape(n, n, n)
    rows, cols, vals = [], [], []
    for ax in range(3):
        a = np.take(idx, range(n - 1), axis=ax).ravel()
        b = np.take(idx, range(1, n), axis=ax).ravel()
        kk = 2 / (1 / np.take(k, range(n - 1), axis=ax).ravel() + 1 / np.take(k, range(1, n), axis=ax).ravel())
        rows += [a, b, a, b]
        cols += [b, a, a, b]
        vals += [-kk, -kk, kk, kk]
    A = sparse.csr_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n ** 3,) * 2)
    A = A + sparse.diags(np.where(idx.ravel() < n * n, 10.0, 0.0))     # a convective face: SPD
    bvec = rng.random(n ** 3)
    x_dir = fem.Linear("scipy-direct").solve(A, bvec)
    lin = fem.Linear("lowmem")
    x_low = lin.solve(A, bvec)
    assert np.max(np.abs(x_low - x_dir)) / np.max(np.abs(x_dir)) < 1e-6
    assert lin.info["lowmem"]["its"][0] > 0
    xs = list(lin.solve_many(A, [bvec, 2 * bvec]))                     # one solve per right-hand side
    assert np.allclose(xs[1], 2 * x_dir, rtol=1e-6, atol=1e-9 * np.max(np.abs(x_dir)))
