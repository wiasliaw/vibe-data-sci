#!/usr/bin/env python3
"""Detect hardware and the Python environment, and write them to project_profile.md.

Reports GPU model and memory, CPU, RAM, free disk, the project interpreter, key
packages, and which backend PyTorch and TensorFlow can use: cuda, mps / metal,
or cpu. Each framework is imported in its own subprocess with a timeout, so a
failing `import tensorflow` is reported, not fatal (SPEC 7.8).

Backend detection:
  Apple Silicon (MPS for PyTorch, tensorflow-metal for TensorFlow): tested.
  CPU only: tested.
  CUDA (nvidia-smi, torch.cuda, TensorFlow GPU devices): implemented, NOT verified
  on real hardware (SPEC 13).

Usage:
  probe_env.py [--python PY] [--project DIR] [--write] [--memory-budget-mb N]
  probe_env.py --find-python [--project DIR]
Prints one JSON object. Exit 0 on success, 1 when no interpreter could be probed.
Runs on any Python 3.9+; uses only the standard library.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
PROFILE_BEGIN = "<!-- vds-profile:begin -->"
PROFILE_END = "<!-- vds-profile:end -->"
KEY_PACKAGES = [
    "numpy", "pandas", "pyarrow", "sklearn", "scipy", "statsmodels", "openpyxl", "sqlalchemy",
    "torch", "torchvision", "transformers", "datasets", "tensorflow", "keras", "keras_hub",
    "jupytext", "nbclient", "ipykernel", "matplotlib", "lightgbm", "xgboost", "psutil", "yaml",
]


def run(cmd: list[str], timeout: int = 60) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"


# ---------------------------------------------------------------- hardware

def sysctl(name: str) -> str | None:
    code, out, _ = run(["sysctl", "-n", name], 10)
    return out.strip() if code == 0 else None


def hardware(project: Path) -> dict:
    sysname = platform.system()
    hw: dict = {"os": f"{sysname} {platform.release()}", "arch": platform.machine()}
    cores_logical = os.cpu_count()
    cores_physical = None
    cpu_model = platform.processor() or None
    mem_bytes = None
    if sysname == "Darwin":
        cpu_model = sysctl("machdep.cpu.brand_string") or cpu_model
        cores_physical = int(sysctl("hw.physicalcpu") or 0) or None
        mem_bytes = int(sysctl("hw.memsize") or 0) or None
    elif sysname == "Linux":
        try:
            info = Path("/proc/cpuinfo").read_text()
            m = re.search(r"model name\s*:\s*(.+)", info)
            cpu_model = m.group(1).strip() if m else cpu_model
            cores_physical = len(set(re.findall(r"core id\s*:\s*(\d+)", info))) or None
            m = re.search(r"MemTotal:\s*(\d+) kB", Path("/proc/meminfo").read_text())
            mem_bytes = int(m.group(1)) * 1024 if m else None
        except OSError:
            pass
    hw["cpu"] = {"model": cpu_model, "cores_physical": cores_physical, "cores_logical": cores_logical}
    hw["memory_gb"] = round(mem_bytes / 2**30, 1) if mem_bytes else None
    du = shutil.disk_usage(project if project.exists() else Path.home())
    hw["disk_free_gb"] = round(du.free / 2**30, 1)
    hw["gpus"] = gpus(sysname, hw)
    return hw


def gpus(sysname: str, hw: dict) -> list[dict]:
    out: list[dict] = []
    if sysname == "Darwin" and hw["arch"] == "arm64":
        code, txt, _ = run(["system_profiler", "SPDisplaysDataType", "-json"], 30)
        model, cores = None, None
        if code == 0:
            try:
                for d in json.loads(txt).get("SPDisplaysDataType", []):
                    model = d.get("sppci_model") or model
                    cores = d.get("sppci_cores") or cores
            except json.JSONDecodeError:
                pass
        out.append({
            "vendor": "apple", "model": model or hw["cpu"]["model"], "gpu_cores": int(cores) if cores and str(cores).isdigit() else cores,
            "memory_gb": hw["memory_gb"], "memory_kind": "unified (shared with the CPU)",
        })
    # NVIDIA: not verified on real hardware.
    code, txt, _ = run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"], 20)
    if code == 0:
        for line in txt.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 2:
                out.append({"vendor": "nvidia", "model": parts[0], "memory_gb": round(float(parts[1]) / 1024, 1),
                            "memory_kind": "dedicated VRAM", "driver": parts[2] if len(parts) > 2 else None,
                            "verified": False})
    return out


# ---------------------------------------------------------------- python env

ENV_PROBE = r"""
import json, sys, importlib, importlib.metadata as md
pk = {}
for name in %(packages)r:
    dist = {"sklearn": "scikit-learn", "yaml": "PyYAML", "keras_hub": "keras-hub"}.get(name, name)
    try:
        pk[name] = md.version(dist)
    except Exception:
        pk[name] = None
print(json.dumps({"executable": sys.executable, "version": sys.version.split()[0], "prefix": sys.prefix, "packages": pk}))
"""

TORCH_PROBE = r"""
import json
r = {"available": False}
try:
    import torch
    r["version"] = torch.__version__
    if torch.cuda.is_available():
        r.update(available=True, backend="cuda", devices=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())], verified=False)
        x = torch.ones(64, 64, device="cuda"); float((x @ x).sum())
    elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        x = torch.ones(64, 64, device="mps"); float((x @ x).sum())
        r.update(available=True, backend="mps")
    else:
        r.update(available=True, backend="cpu")
except Exception as e:
    r["error"] = f"{type(e).__name__}: {e}"[:500]
print(json.dumps(r))
"""

TF_PROBE = r"""
import json, os
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
r = {"available": False}
try:
    import tensorflow as tf
    r["version"] = tf.__version__
    gpus = tf.config.list_physical_devices("GPU")
    built_cuda = tf.test.is_built_with_cuda()
    if gpus:
        with tf.device("/GPU:0"):
            x = tf.ones((64, 64)); float(tf.reduce_sum(tf.matmul(x, x)))
        backend = "cuda" if built_cuda else "metal"
        r.update(available=True, backend=backend, devices=[g.name for g in gpus])
        import numpy as np
        x = np.random.default_rng(0).normal(size=(1024, 32)).astype("float32")
        tf.keras.utils.set_random_seed(0)
        m = tf.keras.Sequential([tf.keras.Input((32,)), tf.keras.layers.Dense(64, activation="relu"), tf.keras.layers.Dense(4)])
        m.compile("adam", "mse")
        with tf.device("/CPU:0"):
            c = m.predict(x, verbose=0)
        with tf.device("/GPU:0"):
            g = m.predict(x, verbose=0)
        diff = float(np.abs(c - g).max())
        r["gpu_matches_cpu"] = diff <= 1e-3
        r["gpu_cpu_max_abs_diff"] = diff
        if backend == "cuda":
            r["verified"] = False
    else:
        r.update(available=True, backend="cpu")
    try:
        import importlib.metadata as md
        r["metal_plugin"] = md.version("tensorflow-metal")
    except Exception:
        r["metal_plugin"] = None
except Exception as e:
    r["error"] = f"{type(e).__name__}: {e}"[:500]
print(json.dumps(r))
"""


def probe_python(py: str) -> dict:
    code, out, err = run([py, "-c", ENV_PROBE % {"packages": KEY_PACKAGES}], 60)
    if code != 0:
        return {"executable": py, "error": (err or out).strip()[-500:]}
    env = json.loads(out)
    env["package_manager"] = package_manager(env)
    env["frameworks"] = {}
    for name, src, needs in (("torch", TORCH_PROBE, "torch"), ("tensorflow", TF_PROBE, "tensorflow")):
        if not env["packages"].get(needs):
            env["frameworks"][name] = {"available": False, "error": "not installed"}
            continue
        code, out, err = run([py, "-c", src], 180)
        try:
            env["frameworks"][name] = json.loads(out.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            env["frameworks"][name] = {"available": False, "error": f"import crashed (exit {code}): {(err or out).strip()[-400:]}"}
    return env


def package_manager(env: dict) -> str:
    prefix = Path(env.get("prefix", ""))
    if (prefix / "conda-meta").exists():
        return "conda"
    cfg = prefix / "pyvenv.cfg"
    if cfg.exists() and "uv" in cfg.read_text(errors="replace"):
        return "uv"
    if cfg.exists():
        return "venv + pip"
    return "system pip"


def find_pythons(project: Path) -> list[str]:
    cands = []
    recorded = (read_profile(project) or {}).get("python", {}).get("executable")
    if recorded and Path(recorded).exists():
        cands.append(recorded)  # the interpreter this project already uses comes first
    for p in (project / ".venv/bin/python", project / "venv/bin/python"):
        if p.exists():
            cands.append(str(p))
    if os.environ.get("VIRTUAL_ENV"):
        cands.append(str(Path(os.environ["VIRTUAL_ENV"]) / "bin/python"))
    code, out, _ = run(["uv", "python", "find", "3.12"], 20)
    if code == 0 and out.strip():
        cands.append(out.strip())
    for name in ("python3.12", "python3"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    seen, uniq = set(), []
    for c in cands:
        k = os.path.realpath(c)
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def score(env: dict) -> int:
    if "error" in env:
        return -1
    pk = env["packages"]
    s = sum(1 for k in ("pandas", "pyarrow", "sklearn", "statsmodels") if pk.get(k)) * 10
    s += sum(1 for k in ("torch", "tensorflow") if env["frameworks"].get(k, {}).get("available")) * 5
    s += 3 if env["version"].startswith("3.12") else 0
    return s


# ---------------------------------------------------------------- profile

def default_budget_mb(hw: dict) -> int | None:
    """Data memory budget: a quarter of RAM, so a pandas frame plus its copies fits."""
    return int(hw["memory_gb"] * 1024 / 4) if hw.get("memory_gb") else None


def render(profile: dict, template: str) -> str:
    hw, env = profile["hardware"], profile["python"]
    fw = env.get("frameworks", {})
    gpu_lines = "\n".join(
        f"- {g['vendor']} {g['model']}, memory {g.get('memory_gb')} GB ({g['memory_kind']})" + (", not verified on real hardware" if g.get("verified") is False else "")
        for g in hw["gpus"]) or "- No GPU detected"
    def fw_line(name):
        f = fw.get(name, {})
        if not f.get("available"):
            return f"- {name}: unavailable ({f.get('error', 'not installed')})"
        extra = ", not verified on real hardware" if f.get("verified") is False else ""
        if f.get("gpu_matches_cpu") is False:
            extra += f"; GPU results do not match CPU results (max difference {f.get('gpu_cpu_max_abs_diff'):.3g}), so training uses CPU"
        return f"- {name} {f.get('version')}: backend `{f['backend']}`{extra}"
    summary = template
    for k, v in {
        "{{os}}": hw["os"], "{{arch}}": hw["arch"],
        "{{cpu}}": f"{hw['cpu']['model']}, {hw['cpu']['cores_physical'] or '?'} physical cores / {hw['cpu']['cores_logical']} logical cores",
        "{{memory}}": f"{hw['memory_gb']} GB", "{{disk}}": f"{hw['disk_free_gb']} GB",
        "{{gpus}}": gpu_lines, "{{python}}": f"`{env.get('executable')}` (Python {env.get('version')}, {env.get('package_manager')})",
        "{{frameworks}}": fw_line("torch") + "\n" + fw_line("tensorflow"),
        "{{budget}}": f"{profile['data_memory_budget_mb']} MB",
        "{{probed_at}}": profile["probed_at"],
    }.items():
        summary = summary.replace(k, str(v))
    block = f"{PROFILE_BEGIN}\n```json\n{json.dumps(profile, ensure_ascii=False, indent=2)}\n```\n{PROFILE_END}"
    return summary.replace("{{machine_block}}", block)


def read_profile(project: Path) -> dict | None:
    p = project / "project_profile.md"
    if not p.exists():
        return None
    m = re.search(re.escape(PROFILE_BEGIN) + r"\s*```json\s*(.*?)```\s*" + re.escape(PROFILE_END), p.read_text(encoding="utf-8"), re.DOTALL)
    return json.loads(m.group(1)) if m else None


def write_profile(project: Path, profile: dict) -> Path:
    p = project / "project_profile.md"
    old = read_profile(project) or {}
    # Keep what the user or the data-access skill configured.
    profile["sources"] = old.get("sources", profile.get("sources", []))
    if old.get("data_memory_budget_mb_set_by") == "user" and profile.get("data_memory_budget_mb_set_by") != "user":
        profile["data_memory_budget_mb"] = old["data_memory_budget_mb"]
        profile["data_memory_budget_mb_set_by"] = "user"
    template = (PLUGIN_ROOT / "templates/project_profile.md").read_text(encoding="utf-8")
    p.write_text(render(profile, template), encoding="utf-8")
    return p


def main() -> int:
    import datetime as dt
    ap = argparse.ArgumentParser(description="Detect hardware and environment; optionally write project_profile.md.")
    ap.add_argument("--python", help="project interpreter to probe (default: the best of --find-python)")
    ap.add_argument("--project", default=".", help="project root (default: cwd)")
    ap.add_argument("--write", action="store_true", help="write project_profile.md (sources and a user-set budget are kept)")
    ap.add_argument("--memory-budget-mb", type=int, help="set the data memory budget used by estimate_size.py")
    ap.add_argument("--find-python", action="store_true", help="list candidate interpreters with what each has, and exit")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    if a.find_python:
        rows = []
        for py in find_pythons(project):
            env = probe_python(py)
            rows.append({"python": py, "version": env.get("version"), "score": score(env),
                         "torch": env.get("frameworks", {}).get("torch", {}).get("backend"),
                         "tensorflow": env.get("frameworks", {}).get("tensorflow", {}).get("backend"),
                         "missing": sorted(k for k, v in env.get("packages", {}).items() if not v),
                         "error": env.get("error")})
        rows.sort(key=lambda r: -r["score"])
        print(json.dumps({"candidates": rows}, ensure_ascii=False, indent=1))
        return 0 if rows else 1
    py = a.python
    if not py:
        cands = [(score(probe_python(c)), c) for c in find_pythons(project)]
        cands.sort(reverse=True)
        if not cands or cands[0][0] < 0:
            print(json.dumps({"error": "no usable Python interpreter found"}))
            return 1
        py = cands[0][1]
    env = probe_python(py)
    if "error" in env:
        print(json.dumps({"error": f"cannot run {py}: {env['error']}"}, ensure_ascii=False))
        return 1
    hw = hardware(project)
    profile = {
        "probed_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "hardware": hw,
        "python": env,
        "data_memory_budget_mb": a.memory_budget_mb or default_budget_mb(hw),
        "data_memory_budget_mb_set_by": "user" if a.memory_budget_mb else "default (25% of RAM)",
        "sources": [],
        "plugin_root": str(PLUGIN_ROOT),
    }
    if a.write:
        profile["written_to"] = str(write_profile(project, profile))
    print(json.dumps(profile, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
