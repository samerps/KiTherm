"""The CLI helpers for scripted and agent-driven runs (issue #29): heat
sources by reference, Tmax limits with a pass/fail exit code, the short
log."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kitherm import cli_tools as T  # noqa: E402

REFS = ["Q1", "Q2", "Q3", "Q10", "U1", "U2", "R1", "R12", "C5"]


@pytest.mark.parametrize("spec,want", [
    ("Q1-Q3", ["Q1", "Q2", "Q3"]),
    ("q1-3", ["Q1", "Q2", "Q3"]),                    # case-insensitive, short range
    ("Q*", ["Q1", "Q2", "Q3", "Q10"]),
    ("Q?", ["Q1", "Q2", "Q3"]),
    ("U1,U2 C5", ["U1", "U2", "C5"]),
    ("R1", ["R1"]),                                  # exact: not R12
    ("C5, Q2", ["Q2", "C5"]),                        # board order
])
def test_match_refs(spec, want):
    got, miss = T.match_refs(spec, REFS)
    assert got == want and miss == []


def test_match_refs_reports_what_matched_nothing():
    got, miss = T.match_refs("Q1, Z9, X*", REFS)
    assert got == ["Q1"] and miss == ["Z9", "X*"]


def test_parse_limits():
    assert T.parse_limits(["Q*=125,U1=100", "L4=90.5"]) == [("Q*", 125.0), ("U1", 100.0), ("L4", 90.5)]
    with pytest.raises(ValueError):
        T.parse_limits(["Q*:125"])
    with pytest.raises(ValueError):
        T.parse_limits(["Q*=hot"])


def test_check_limits_first_match_wins_and_unmatched_fails():
    srcs = [dict(ref="Q1", T_max_C=120.0), dict(ref="Q2", T_max_C=130.0), dict(ref="U1", T_max_C=80.0)]
    r = T.check_limits(srcs, [("Q2", 135.0), ("Q*", 125.0)])
    rows = {x["ref"]: x for x in r["rows"]}
    assert rows["Q1"]["ok"] and rows["Q2"]["limit_C"] == 135.0 and rows["Q2"]["ok"]
    assert rows["U1"]["ok"] is None and r["ok"]
    assert not T.check_limits(srcs, [("Q*", 125.0)])["ok"]                    # Q2 over
    r = T.check_limits(srcs, [("Q*", 200.0), ("Z9", 50.0)])
    assert r["unmatched"] == ["Z9"] and not r["ok"]


def test_keep_quiet():
    assert T.keep_quiet("warning: boundary 'x' has no surfaces in the model; ignored")
    assert T.keep_quiet("[ 222 s] mesh: 374373 nodes, 1964585 tetrahedra in 222.1 s")
    assert T.keep_quiet("case baseline: 3.500 W in, 3.500 W out (energy error -0.00 %)")
    assert not T.keep_quiet("[   60 s] fragmenting 404 solids ...")
    assert not T.keep_quiet("  radiation Newton 2: max change 4.577e+00 K")


def _cli(*args):
    return subprocess.run([sys.executable, "-m", "kitherm", *map(str, args)], cwd=ROOT,
                          capture_output=True, text=True, timeout=120)


def test_sources_command(tmp_path):
    pcb = ROOT / "examples" / "buck_dcdc" / "buck_dcdc.kicad_pcb"
    proj = json.loads((ROOT / "examples" / "buck_dcdc" / "buck_dcdc.thermal.json").read_text())
    (tmp_path / pcb.name).write_bytes(pcb.read_bytes())
    pp = tmp_path / "buck_dcdc.thermal.json"
    pp.write_text(json.dumps(proj))
    r = _cli("sources", pp, "add", "R10-R12", "--power", "0.25")
    assert r.returncode == 0, r.stderr
    srcs = {s["ref"]: s for s in json.loads(pp.read_text())["sources"]}
    assert {"R10", "R11", "R12"} <= set(srcs) and srcs["R11"]["power"] == 0.25
    assert _cli("sources", pp, "set", "R1?", "--power", "0.5").returncode == 0
    assert json.loads(pp.read_text())["sources"][-1]["power"] == 0.5
    r = _cli("sources", pp, "add", "Z9")
    assert r.returncode == 1 and "no match: Z9" in r.stderr
    assert _cli("sources", pp, "remove", "R10-12").returncode == 0
    assert [s["ref"] for s in json.loads(pp.read_text())["sources"]] == list(s["ref"] for s in proj["sources"])
