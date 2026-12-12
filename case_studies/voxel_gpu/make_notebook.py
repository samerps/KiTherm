"""Write voxel_gpu_colab.ipynb: the voxel GPU study's runs on a Google Colab GPU.

    python make_notebook.py            # -> voxel_gpu_colab.ipynb (T4 + High RAM in its metadata)

One self-contained notebook. Cells: what to do; Job settings; the machine
(GPU probe); install (a clone of the study's branch, pyamg; torch, numpy,
scipy and CuPy come with Colab); conduction runs; air-flow runs; the Summary
block to paste back (also downloaded as a JSON file).
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip().splitlines(keepends=True)}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip().splitlines(keepends=True)}


CELLS = [
    md("""
# KiTherm voxel grid on the GPU (CUDA)

The voxel GPU study's runs on a Colab GPU: conduction (examples/buck_dcdc,
multigrid in float32 with float64 correction) and air flow (KiTherm's check B,
the buck board in forced air, with LVEL, and in still air), with the same
kernels as on Apple Metal, translated to CUDA.

1. **Runtime › Change runtime type**: a GPU (T4, L4 or A100), and High RAM if offered.
2. **Runtime › Run all.** About 30–90 minutes, depending on the GPU and the Job settings.
3. Copy the block between the `=== VOXEL_GPU SUMMARY` lines at the end and paste it
   back into the chat (it is also downloaded as a JSON file).
"""),
    code("""
# Job settings
JOB = {
    "branch": "claude/voxel-gpu",                 # the KiTherm branch with the study
    "conduction_h_mm": "0.4,0.2,0.1,0.05",        # add 0.025 (80 M cells) on High RAM + L4 / A100
    "conduction_backends": "fused,eager,cpu",     # fused kernels, eager torch on the GPU, CPU torch
    "cpu_max_h_mm": 0.2,                          # eager / cpu runs only down to this cell size
    "flow": "selftest,channel,checkB,buck_forced,buck_lvel,buck_still",
    "flow_full": False,                           # True: also check B at 0.25 mm and buck at 0.4 mm
}
"""),
    code("""
# 1. Machine
import os, subprocess, shutil, json, sys, time, platform
os.environ["PATH"] = "/opt/bin:/usr/local/nvidia/bin:" + os.environ.get("PATH", "")
smi = shutil.which("nvidia-smi")
print("nvidia-smi:", smi)
if smi:
    print(subprocess.run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                         capture_output=True, text=True).stdout.strip())
import torch
print("torch", torch.__version__, "CUDA available:", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0))
else:
    print("NO GPU: Runtime > Change runtime type > a GPU; if one is chosen but missing: "
          "Runtime > Disconnect and delete runtime, then Connect again.")
print("CPU cores:", os.cpu_count(), "RAM GB:", round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1))
try:
    import cupy
    print("cupy", cupy.__version__)
except Exception as e:
    print("cupy missing:", e)
"""),
    code("""
# 2. Install: the study's branch (public) and pyamg
if not os.path.isdir("/content/kitherm-voxel"):
    subprocess.run(["git", "clone", "--depth", "1", "--branch", JOB["branch"],
                    "https://github.com/samerps/KiTherm", "/content/kitherm-voxel"], check=True,
                   env=dict(os.environ, GIT_LFS_SKIP_SMUDGE="1"))   # skip the LFS videos
print(subprocess.run(["git", "-C", "/content/kitherm-voxel", "log", "--oneline", "-1"], capture_output=True, text=True).stdout)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pyamg"], check=True)
try:
    import cupy  # noqa
except Exception:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "cupy-cuda12x"], check=True)
STUDY = "/content/kitherm-voxel/case_studies/voxel_gpu"
"""),
    code("""
# 3. Conduction (examples/buck_dcdc)
def run_live(cmd, cwd):
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        print(line, end="")
    return p.wait()
t0 = time.time()
run_live([sys.executable, "voxel_gpu_mac.py", "--h", JOB["conduction_h_mm"], "--backends", JOB["conduction_backends"],
          "--cpu-max-h", str(JOB["cpu_max_h_mm"])], STUDY)
print(f"conduction: {time.time() - t0:.0f} s")
"""),
    code("""
# 4. Air flow
t0 = time.time()
args = [sys.executable, "voxel_gpu_mac_flow.py", "--only", JOB["flow"]] + (["--full"] if JOB["flow_full"] else [])
run_live(args, STUDY)
print(f"flow: {time.time() - t0:.0f} s")
"""),
    code("""
# 5. Summary: paste the block below back into the chat
import glob
def newest(pat):
    fs = sorted(glob.glob(os.path.join(STUDY, pat)), key=os.path.getmtime)
    return json.load(open(fs[-1])) if fs else None
summary = {"colab": True, "job": JOB, "conduction": newest("voxel_gpu_mac_2*.json"),
           "flow": newest("voxel_gpu_mac_flow_*.json")}
blob = json.dumps(summary, separators=(",", ":"), default=str)
print("=== VOXEL_GPU SUMMARY v1 (colab) ===")
print(blob)
print("=== END VOXEL_GPU SUMMARY ===")
path = "/content/voxel_gpu_colab_summary.json"
open(path, "w").write(blob)
try:
    from google.colab import files
    files.download(path)
except Exception as e:
    print("download:", e)
"""),
]


def main(gpu="T4", high_ram=True):
    nb = {"nbformat": 4, "nbformat_minor": 0,
          "metadata": {"colab": {"provenance": [], "gpuType": gpu, **({"machine_shape": "hm"} if high_ram else {})},
                       "accelerator": "GPU",
                       "kernelspec": {"name": "python3", "display_name": "Python 3"},
                       "language_info": {"name": "python"}},
          "cells": CELLS}
    out = HERE / "voxel_gpu_colab.ipynb"
    out.write_text(json.dumps(nb, indent=1) + "\n")
    print(out)


if __name__ == "__main__":
    main()
