"""airflow.py without a solver: the flat-plate and Richardson correlations,
the board <-> air loop on a toy problem with a known answer, and the Elmer
input files of the airflow (flow, air heat, buoyant air, coupled, solid)
with the log readers. CI has no Elmer, so these are the only checks of the
Elmer airflow path there. Under a second.

    python -m pytest tests/test_airflow_elmer_inputs.py -v
"""
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

np = pytest.importorskip("numpy")

from kitherm import airflow as A  # noqa: E402

BCS = {"inlet": 1, "outlet": 2, "y0": 3, "y1": 4, "bottom": 5, "top": 6, "tile_0_0": 7, "tile_1_0": 8}
FLOW = {"inlet": "inlet", "outlet": "outlet", "y0": "slip-y", "y1": "slip-y", "bottom": "slip-z", "top": "slip-z"}


def sif_blocks(text):
    """{block header: [its lines]} of an Elmer .sif."""
    out, cur = {}, None
    for line in text.splitlines():
        if line and not line.startswith(" ") and line != "End":
            cur = line
            out.setdefault(cur, [])
        elif line.startswith("  ") and cur:
            out[cur].append(line.strip())
    return out


# ------------------------------------------------------------------ correlations
def test_flat_plate_h():
    # Nu_x = 0.332 Re_x^1/2 Pr^1/3 (Incropera 7.23); at 2 m/s, 20 mm from the edge
    x, U = 0.02, 2.0
    Re = U * x / A.AIR["nu"]
    h = 0.332 * Re ** 0.5 * A.AIR["Pr"] ** (1 / 3) * A.AIR["k"] / x
    assert float(A.flat_plate_h(x, U)) == pytest.approx(h, rel=1e-9)
    assert 15 < h < 30
    assert float(A.flat_plate_h(x, U, uniform_flux=True)) == pytest.approx(h * 0.453 / 0.332)
    hs = A.flat_plate_h(np.array([0.0, 0.01, 0.04]), U)
    assert hs[0] > hs[1] > hs[2] and math.isfinite(hs[0])                 # x clipped at the leading edge


def test_richardson():
    ri = A.richardson(30.0, 0.05, 1.0)
    Gr = A.G * A.AIR["beta"] * 30.0 * 0.05 ** 3 / A.AIR["nu"] ** 2
    assert ri == pytest.approx(Gr / (0.05 / A.AIR["nu"]) ** 2)
    assert A.richardson(30.0, 0.05, 0.1) == pytest.approx(100 * ri)      # Ri ~ 1 / U^2


# ------------------------------------------------------------------ the loop
def test_run_loop_finds_the_air_h():
    """One tile, 1 W through it into air with h = 25 W/m2K: the loop starts
    at h = 10, takes the air's answer and stops once both sides agree."""
    area = {"t": 100.0}                     # mm2
    P_, R, h_true, T_in = 1.0, 10.0, 25.0, 25.0

    def solid(robin):
        h, Te = robin["t"]
        Ts = Te + P_ / (h * 1e-4)
        return {"t": Ts}, dict(Tmax=Ts + P_ * R)

    def air(Ts):
        return {"t": h_true * 1e-4 * (Ts["t"] - T_in)}
    msgs = []
    r = A.run_loop(solid, air, area, T_in, {"t": 10.0}, log=msgs.append)
    assert r["converged"] and r["rounds"] == 3
    assert r["h_tiles"]["t"] == pytest.approx(h_true)
    assert r["metrics"]["Tmax"] == pytest.approx(T_in + P_ / (h_true * 1e-4) + P_ * R)
    assert r["history"][0]["mismatch"] > 0.5 and r["history"][-1]["mismatch"] < 1e-9
    assert len(msgs) == 3


def test_run_loop_waits_for_accept_and_stops_at_max_rounds():
    area = {"t": 100.0}
    calls = []

    def solid(robin):
        return {"t": 30.0}, dict(Tmax=40.0)

    def air(Ts):
        return {"t": 25.0 * 1e-4 * 5.0}
    r = A.run_loop(solid, air, area, 25.0, {"t": 25.0}, max_rounds=4,
                   accept=lambda: calls.append(1) or len(calls) >= 2, log=lambda m: None)
    assert r["converged"] and r["rounds"] == 3 and len(calls) == 2       # one more round when not accepted
    r = A.run_loop(solid, air, area, 25.0, {"t": 25.0}, max_rounds=2, accept=lambda: False, log=lambda m: None)
    assert not r["converged"] and r["rounds"] == 2


# ------------------------------------------------------------------ Elmer input files
def test_flow_bcs():
    fl = A.flow_bcs(dict(FLOW, wall_1="wall"), 2.0, axis=0, sign=-1.0)
    assert fl["inlet"] == ["  Velocity 1 = Real -2.0", "  Velocity 2 = Real 0.0", "  Velocity 3 = Real 0.0"]
    assert fl["y0"] == ["  Velocity 2 = Real 0.0"] and fl["top"] == ["  Velocity 3 = Real 0.0"]
    assert fl["outlet"] == [] and len(fl["wall_1"]) == 3


def test_flow_and_air_heat_sif(tmp_path):
    A.write_flow_sif(tmp_path, BCS, FLOW, 2.0, 25.0, newton_after=1000)
    b = sif_blocks((tmp_path / "flow.sif").read_text())
    assert 'Output File = "flow.result"' in b["Simulation"]
    assert "Velocity 1 = Real 2.0" in b["Initial Condition 1"]
    assert "Nonlinear System Newton After Iterations = 1000" in b["Solver 1"]
    assert sum(1 for k in b if k.startswith("Boundary Condition")) == 5          # the outlet has no condition
    assert f"Reference Temperature = Real {25.0 + A.K0}" in b["Material 1"]
    A.write_air_heat_sif(tmp_path, "air1", BCS, 25.0, {"tile_0_0": 40.0, "tile_1_0": 35.0}, "inlet",
                         flux={"top": 10.0})
    b = sif_blocks((tmp_path / "air1.sif").read_text())
    assert 'Restart File = "flow.result"' in b["Simulation"]
    assert 'Exec Solver = "Never"' in b["Solver 1"] and 'Equation = "Heat Equation"' in b["Solver 2"]
    temps = [ln for k, v in b.items() if k.startswith("Boundary") for ln in v if ln.startswith("Temperature")]
    assert len(temps) == 3 and f"Temperature = Real {40.0 + A.K0}" in temps
    assert any("Heat Flux = Real 10.0" in v for v in b.values())


def test_buoyant_still_air_sif(tmp_path):
    opt = A.still_air_options(1)
    assert opt["heat_first"] and opt["transient"] == (A.STILL_DT, A.STILL_STEPS_FIRST)
    assert A.still_air_options(2)["transient"][1] == A.STILL_STEPS_NEXT
    flow = dict(FLOW, inlet="open", outlet="open", top="open", bottom="open")
    A.write_buoyant_air_sif(tmp_path, "b1", BCS, flow, 0.0, 25.0, {"tile_0_0": 60.0}, ["inlet", "outlet", "top"],
                            direct=True, **{k: v for k, v in opt.items() if k != "relax"})
    b = sif_blocks((tmp_path / "b1.sif").read_text())
    sim = b["Simulation"]
    assert "Simulation Type = Transient" in sim and f"Timestep Intervals = {A.STILL_STEPS_FIRST}" in sim
    assert "Steady State Max Iterations = 1" in sim
    assert "Boussinesq = Logical True" in b["Body Force 1"]
    assert 'Equation = "Heat Equation"' in b["Solver 1"]                        # heat first
    assert "Linear System Solver = Direct" in b["Solver 2"]
    assert not any(s.startswith("BiCGStabl") for s in b["Solver 2"])
    tile = next(v for k, v in b.items() if k.startswith("Boundary") and 'Name = "tile_0_0"' in v)
    assert "Velocity 1 = Real 0.0" in tile and f"Temperature = Real {60.0 + A.K0}" in tile
    assert "Gravity(4) = 0 0 -1 9.81" in b["Constants"]
    # a fan with buoyancy: steady iterations, the flow first
    A.write_buoyant_air_sif(tmp_path, "b2", BCS, FLOW, 0.5, 25.0, {"tile_0_0": 60.0}, ["inlet"],
                            restart="b1.result", gravity=(0, -1, 0))
    b = sif_blocks((tmp_path / "b2.sif").read_text())
    assert "Simulation Type = Steady State" in b["Simulation"] and 'Restart File = "b1.result"' in b["Simulation"]
    assert 'Equation = "Navier-Stokes"' in b["Solver 1"]
    assert "Gravity(4) = 0 -1 0 9.81" in b["Constants"]


def test_coupled_and_solid_sif(tmp_path):
    bodies = {"air": 1, "fr4": 2, "src_Q1": 3}
    solids = {"fr4": dict(k=(0.8, 0.8, 0.3)), "src_Q1": dict(k=20.0, q=1e6)}
    A.write_coupled_sif(tmp_path, "c1", bodies, BCS, FLOW, 2.0, 25.0, "inlet", solids, ["tile_0_0"])
    text = (tmp_path / "c1.sif").read_text()
    assert "FlowSolve" in text and "HeatSolve" in text and "Heat Source" in text
    A.write_coupled_sif(tmp_path, "c2", bodies, BCS, FLOW, 0.5, 25.0, "inlet", solids, ["tile_0_0"],
                        buoyancy=True, ambient=["inlet"], power_scale=0.5)
    assert "Boussinesq" in (tmp_path / "c2.sif").read_text()
    A.write_solid_sif(tmp_path, "s1", {"fr4": 1, "src_Q1": 2}, {"tile_0_0": 7}, solids,
                      {"tile_0_0": (25.0, 30.0)}, 25.0)
    b = sif_blocks((tmp_path / "s1.sif").read_text())
    robin = next(v for k, v in b.items() if k.startswith("Boundary"))
    assert any(s.startswith("Heat Transfer Coefficient = Real 25") for s in robin)
    assert f"External Temperature = Real {30.0 + A.K0:g}" in robin


# ------------------------------------------------------------------ Elmer logs
def test_log_readers(tmp_path):
    log = tmp_path / "b1.log"
    log.write_text("\n".join([
        "SS (ITER=1) (NRM,RELC): ( 300.5  0.50E-01 ) :: heat equation",
        "SS (ITER=1) (NRM,RELC): ( 0.12  0.90 ) :: navier-stokes",
        "NS (ITER=1) (NRM,RELC): ( 0.12  0.80 ) :: navier-stokes",
        "NS (ITER=2) (NRM,RELC): ( 0.12  0.20E-02 ) :: navier-stokes",
        "SS (ITER=2) (NRM,RELC): ( 300.6  0.10E-03 ) :: heat equation",
        "SS (ITER=2) (NRM,RELC): ( 0.12  0.30E-02 ) :: navier-stokes"]))
    s = A.steady_passes(log)
    assert s["passes"] == 2 and s["last_change"] == {"heat equation": 1e-4, "navier-stokes": 3e-3}
    f = A.flow_iterations(log)
    assert f["iterations"] == 2 and f["last_change"] == pytest.approx(2e-3)
    assert A.steady_passes(tmp_path / "missing.log") == {}
    assert A.flow_iterations(tmp_path / "missing.log")["iterations"] == 0
    A.save_json(tmp_path / "x.json", dict(a=np.float32(1.5), b=Path("p")))
    assert (tmp_path / "x.json").read_text().replace(" ", "").replace("\n", "") == '{"a":1.5,"b":"p"}'
