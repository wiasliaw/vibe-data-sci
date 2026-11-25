#!/usr/bin/env python3
"""Sample GPU use and append it to logs/progress.md.

Apple Silicon (tested): reads the GPU's PerformanceStatistics from `ioreg`
(utilization and memory the GPU has in use), no root needed.
NVIDIA (implemented, NOT verified on real hardware): `nvidia-smi`.
No GPU: returns {"gpu": null} and writes nothing; it never fails.

The training scripts call sample() once per epoch and put the result on the
progress line. Standalone, it samples every --interval seconds.

Usage: gpu_monitor.py [--project DIR] [--once | --interval 30 --count N]
Prints each sample as one JSON line.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _run(cmd: list[str]) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def sample() -> dict:
    if shutil.which("nvidia-smi"):
        out = _run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"])
        if out:
            rows = []
            for line in out.strip().splitlines():
                u, used, total = [x.strip() for x in line.split(",")[:3]]
                rows.append({"util_pct": float(u), "mem_used_mb": float(used), "mem_total_mb": float(total)})
            return {"gpu": "nvidia", "devices": rows, "verified": False}
    if shutil.which("ioreg"):
        out = _run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"])
        if out and "PerformanceStatistics" in out:
            def num(key):
                m = re.search(rf'"{re.escape(key)}"=(\d+)', out)
                return int(m.group(1)) if m else None
            used = num("In use system memory")
            return {"gpu": "apple", "util_pct": num("Device Utilization %"),
                    "mem_in_use_mb": round(used / 2**20, 1) if used is not None else None}
    return {"gpu": None}


def line(s: dict) -> str:
    if not s.get("gpu"):
        return "GPU: none"
    if s["gpu"] == "apple":
        return f"GPU apple: {s.get('util_pct')}% busy, {s.get('mem_in_use_mb')} MB in use"
    return "GPU nvidia: " + "; ".join(f"{d['util_pct']}% busy, {d['mem_used_mb']}/{d['mem_total_mb']} MB" for d in s["devices"])


def main() -> int:
    ap = argparse.ArgumentParser(description="Sample GPU use and append it to logs/progress.md.")
    ap.add_argument("--project", default=".")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=30)
    ap.add_argument("--count", type=int, default=0, help="number of samples (0: until interrupted)")
    a = ap.parse_args()
    sys.path.insert(0, str(HERE))
    import train
    project = Path(a.project).resolve()
    n = 0
    while True:
        s = sample()
        print(json.dumps(s), flush=True)
        if s.get("gpu"):
            train.progress(project, line(s))
        n += 1
        if a.once or (a.count and n >= a.count):
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
