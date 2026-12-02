"""Is there an NVIDIA GPU on this machine, and if not, why not? (Export to Colab)

Plain Python, no KiTherm imports: the Colab notebook runs this code in its
first cell, before anything is installed, and cloud.machine() uses it for
result.json. A bare `nvidia-smi` call cannot tell "no GPU" from "nvidia-smi is
not on this process's PATH" (Colab keeps it in /opt/bin or
/usr/local/nvidia/bin) or from "nvidia-smi failed": this looks at each signal
and keeps the reason.

    probe() -> dict(gpu, name, memory, driver, nvidia_smi, smi_error, devices, colab_gpu, torch, note)
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess

SMI_DIRS = ("/opt/bin", "/usr/local/nvidia/bin", "/usr/bin", "/usr/lib64-nvidia/bin", "/usr/lib64-nvidia")


def find_smi(dirs=SMI_DIRS) -> str | None:
    """nvidia-smi on PATH, else in the places Colab and the NVIDIA images keep it."""
    hit = shutil.which("nvidia-smi")
    if hit:
        return hit
    for d in dirs:
        f = os.path.join(d, "nvidia-smi")
        if os.path.isfile(f) and os.access(f, os.X_OK):
            return f
    return None


def probe(dirs=SMI_DIRS, dev_glob="/dev/nvidia[0-9]*", with_torch=True) -> dict:
    r = dict(gpu=False, name=None, memory=None, driver=None, nvidia_smi=None, smi_error=None,
             devices=sorted(glob.glob(dev_glob)), colab_gpu=os.environ.get("COLAB_GPU"), torch=None, note="")
    smi = find_smi(dirs)
    r["nvidia_smi"] = smi
    if smi:
        try:
            p = subprocess.run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                               capture_output=True, text=True, timeout=30)
            line = p.stdout.strip().splitlines()[0] if p.returncode == 0 and p.stdout.strip() else ""
            if line:
                parts = [x.strip() for x in line.split(",")]
                r.update(gpu=True, name=parts[0], memory=parts[1] if len(parts) > 1 else None,
                         driver=parts[2] if len(parts) > 2 else None)
            else:
                r["smi_error"] = (p.stdout + p.stderr).strip()[-300:] or f"exit {p.returncode}"
        except (OSError, subprocess.SubprocessError) as e:
            r["smi_error"] = str(e)
    if with_torch:
        try:
            import torch                      # preinstalled on Colab; only asked, never installed
            ok = bool(torch.cuda.is_available())
            r["torch"] = dict(cuda=ok, name=torch.cuda.get_device_name(0) if ok else None)
            if ok and not r["gpu"]:
                r.update(gpu=True, name=r["torch"]["name"])
        except Exception:                      # noqa: BLE001 - no torch, or no driver for it
            pass
    if not r["gpu"] and r["devices"]:
        r["gpu"] = True
        r["note"] = "a GPU device is there, but nvidia-smi " + ("failed: " + r["smi_error"] if smi else "was not found")
    elif r["gpu"] and smi and os.path.dirname(smi) not in os.environ.get("PATH", "").split(os.pathsep):
        r["note"] = f"nvidia-smi is in {os.path.dirname(smi)}, not on this process's PATH"
    elif not r["gpu"]:
        r["note"] = ("no GPU device (/dev/nvidia*), " +
                     (f"nvidia-smi failed ({r['smi_error']})" if smi else "no nvidia-smi") +
                     (f", COLAB_GPU={r['colab_gpu']}" if r["colab_gpu"] is not None else ""))
    return r


def summary(r: dict) -> str:
    if r["gpu"]:
        s = f"GPU: {r['name'] or 'NVIDIA GPU'}" + (f", {r['memory']}" if r["memory"] else "") + \
            (f", driver {r['driver']}" if r["driver"] else "")
    else:
        s = "GPU: none"
    return s + (f" ({r['note']})" if r["note"] else "")


if __name__ == "__main__":
    print(summary(probe()))
