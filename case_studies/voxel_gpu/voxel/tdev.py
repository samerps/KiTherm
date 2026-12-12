"""Host array -> device tensor, cast on the host first.

Apple MPS has no float64: a float64 array sent straight to an MPS tensor
fails with "Undefined type Double" in recent PyTorch, even when a float32
dtype is asked for. So the array is cast in NumPy, then moved.
"""
import numpy as np
import torch

_NP = {torch.float32: np.float32, torch.float64: np.float64, torch.float16: np.float16}


def to_dev(a, dtype=None, device="cpu"):
    a = np.asarray(a)
    if dtype is not None:
        a = a.astype(_NP.get(dtype, a.dtype), copy=False)
    return torch.from_numpy(np.ascontiguousarray(a)).to(device)
