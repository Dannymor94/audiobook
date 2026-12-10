"""Tiny GPU smoke: no downloads, no model, no idle sleep."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

# Watchdog includes torch import and CUDA initialization; no child survives it.
if __name__ == "__main__" and "--compute" not in sys.argv:
    started = time.monotonic()
    subprocess.run([sys.executable, __file__, "--compute"], check=True, timeout=35)
    print("COMPUTE_EXIT", round(time.monotonic()-started,3), flush=True)
elif __name__ == "__main__":
    started = time.monotonic()
    import torch
    if not torch.cuda.is_available() or torch.cuda.device_count() != 2:
        raise RuntimeError("EXPECTED_T4_X2")
    names = []
    for i in range(2):
        names.append(torch.cuda.get_device_name(i))
        if "T4" not in names[-1]:
            raise RuntimeError("UNEXPECTED_GPU")
        a = torch.ones((256,256), device=f"cuda:{i}")
        if (a @ a)[0,0].item() != 256:
            raise RuntimeError("GPU_COMPUTE_MISMATCH")
        torch.cuda.synchronize(i)
        del a
    root = Path("/kaggle/working")
    result = {"policy":"gpu-lifecycle-v1","gpu_count":2,"names":names,
              "compute_seconds":round(time.monotonic()-started,3),"status":"PASS"}
    tmp = root/"lifecycle.json.part"
    tmp.write_text(json.dumps(result,sort_keys=True),encoding="utf-8")
    tmp.replace(root/"lifecycle.json")
    print("GPU_COMPUTE_PASS",flush=True)
