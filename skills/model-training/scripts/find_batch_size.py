#!/usr/bin/env python3
"""Memory trial for a neural network: find the largest batch size that fits, before training.

Two checks, in order:
  1. Estimate: parameters, gradients and Adam state (4 copies of the weights) plus
     activations for one batch, compared with `memory_fraction` of the device
     memory (MPS: torch.mps.recommended_max_memory; CUDA: free memory, NOT verified
     on real hardware; CPU: available RAM). A batch over the estimate is never run,
     because on Apple Silicon an oversized batch can push the machine into swap
     instead of raising an error.
  2. Trial: one real forward and backward pass at the batch size, on the device.
     An out-of-memory error marks the size as failing.

The largest passing size is found by doubling from 32 up to the requested size
(or to the estimate's limit). train_torch.py and train_tf.py call trial_ok()
before training and refuse a batch that fails.

Usage:
  find_batch_size.py --config FILE --framework torch|tensorflow (--flow ID | --data FILE --target COL) [--project DIR]
  find_batch_size.py ... --hidden 8192,8192 --batch-size 2097152    (override config values)
Prints {"requested_batch", "requested_fits", "max_batch", "estimate", "trials"} as JSON
and writes logs/batch_<flow or data stem>.json. Exit 0 when the requested batch fits, 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
sys.path.insert(0, str(HERE))

DEFAULTS = {"hidden_sizes": [256, 128], "activation": "relu", "dropout": 0.1, "batch_norm": False, "learning_rate": 1e-3,
            "weight_decay": 0.0, "batch_size": 512, "epochs": 30, "patience": 5, "val_fraction": 0.1,
            "mixed_precision": "auto", "device": "auto", "memory_fraction": 0.6, "seed": 0}


def load_config(path: str | None) -> dict:
    cfg = dict(DEFAULTS)
    if path:
        text = Path(path).read_text(encoding="utf-8")
        try:
            import yaml
            data = yaml.safe_load(text) or {}
        except ImportError:
            data = json.loads(text)
        unknown = set(data) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown keys in {path}: {sorted(unknown)}")
        cfg.update(data)
    cfg["hidden_sizes"] = [int(h) for h in cfg["hidden_sizes"]]
    return cfg


def profile_backend(project: Path | None, framework: str) -> str | None:
    if not project:
        return None
    import probe_env
    prof = probe_env.read_profile(project) or {}
    return prof.get("python", {}).get("frameworks", {}).get(framework, {}).get("backend")


def estimate_bytes(n_in: int, hidden: list[int], n_out: int, batch: int, mixed: bool = False) -> dict:
    sizes = [n_in] + hidden + [n_out]
    params = sum(a * b + b for a, b in zip(sizes[:-1], sizes[1:]))
    fp = 2 if mixed else 4
    weights = params * 4 * 4                       # weights, gradients, Adam m and v (fp32)
    acts = batch * sum(sizes) * fp * 3              # forward activations, their gradients, masks
    return {"params": params, "weights_bytes": weights, "activation_bytes": acts, "total_bytes": weights + acts}


def device_budget(framework: str, device: str, fraction: float) -> tuple[int, str]:
    if framework == "torch":
        import torch
        if device == "mps":
            return int(torch.mps.recommended_max_memory() * fraction), "torch.mps.recommended_max_memory"
        if device == "cuda":  # NOT verified on real hardware
            free, _ = torch.cuda.mem_get_info()
            return int(free * fraction), "torch.cuda.mem_get_info (not verified)"
    if framework == "tensorflow" and device in ("gpu", "metal", "cuda"):
        # Metal and CUDA share the same rule here: Apple GPUs use unified memory; CUDA path NOT verified.
        try:
            import psutil
            return int(psutil.virtual_memory().total * 0.75 * fraction), "unified memory: 75% of RAM"
        except ImportError:
            pass
    try:
        import psutil
        return int(psutil.virtual_memory().available * fraction), "available RAM"
    except ImportError:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") * 0.5 * fraction), "half of RAM"


def tf_gpu_consistent(tol: float = 1e-3) -> dict:
    """Compare a compiled Keras model's predict() on CPU and GPU. tensorflow-metal 1.2.0 with
    TensorFlow 2.19.1 fails this (max difference about 2.5): graph-mode results on the GPU are wrong,
    eager calls are right (measured, DECISIONS 111)."""
    import numpy as np
    import tensorflow as tf
    if not tf.config.list_physical_devices("GPU"):
        return {"consistent": False, "reason": "no GPU"}
    x = np.random.default_rng(0).normal(size=(1024, 32)).astype("float32")
    tf.keras.utils.set_random_seed(0)
    m = tf.keras.Sequential([tf.keras.Input((32,)), tf.keras.layers.Dense(64, activation="relu"), tf.keras.layers.Dense(4)])
    m.compile("adam", "mse")
    with tf.device("/CPU:0"):
        c = m.predict(x, verbose=0)
    with tf.device("/GPU:0"):
        g = m.predict(x, verbose=0)
    d = float(np.abs(c - g).max())
    return {"consistent": d <= tol, "max_abs_diff": d, "tolerance": tol}


def resolve_device(framework: str, cfg: dict, project: Path | None) -> str:
    want = cfg.get("device", "auto")
    if want != "auto":
        return want
    b = profile_backend(project, framework)
    if framework == "torch":
        import torch
        if b == "cuda" and torch.cuda.is_available():
            return "cuda"
        if b == "mps" and torch.backends.mps.is_available():
            return "mps"
        return "cpu"
    if b in ("metal", "cuda"):
        chk = tf_gpu_consistent()
        if chk["consistent"]:
            return "gpu"
        print(json.dumps({"warning": "TensorFlow GPU results differ from CPU; training on CPU", "check": chk}), file=sys.stderr)
    return "cpu"


def is_oom(e: BaseException) -> bool:
    t = f"{type(e).__name__}: {e}".lower()
    return "out of memory" in t or "resourceexhausted" in t or "oom" in t or "mps backend out of memory" in t


def trial_torch(n_in, cfg, n_out, batch, device) -> tuple[bool, str]:
    import torch
    import torch.nn as nn
    sizes = [n_in] + cfg["hidden_sizes"]
    layers = []
    for a, b in zip(sizes[:-1], sizes[1:]):
        layers += [nn.Linear(a, b), nn.ReLU()]
    model = nn.Sequential(*layers, nn.Linear(sizes[-1], n_out)).to(device)
    opt = torch.optim.Adam(model.parameters())
    try:
        x = torch.randn(batch, n_in, device=device)
        loss = model(x).float().pow(2).mean()
        loss.backward()
        opt.step()
        if device == "mps":
            torch.mps.synchronize()
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        if is_oom(e):
            return False, f"out of memory: {str(e)[:200]}"
        raise
    finally:
        del model, opt
        if device == "mps":
            torch.mps.empty_cache()
        elif device == "cuda":
            torch.cuda.empty_cache()


def trial_tf(n_in, cfg, n_out, batch, device) -> tuple[bool, str]:
    import tensorflow as tf
    dev = "/GPU:0" if device in ("gpu", "metal", "cuda") else "/CPU:0"
    try:
        with tf.device(dev):
            model = tf.keras.Sequential([tf.keras.Input((n_in,))] + [tf.keras.layers.Dense(h, activation="relu") for h in cfg["hidden_sizes"]]
                                        + [tf.keras.layers.Dense(n_out)])
            opt = tf.keras.optimizers.Adam()
            x = tf.random.normal((batch, n_in))
            with tf.GradientTape() as tape:
                loss = tf.reduce_mean(tf.square(model(x, training=True)))
            opt.apply_gradients(zip(tape.gradient(loss, model.trainable_variables), model.trainable_variables))
            float(loss)
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        if is_oom(e):
            return False, f"out of memory: {str(e)[:200]}"
        raise


def trial_ok(framework: str, n_in: int, n_out: int, cfg: dict, device: str, batch: int) -> dict:
    """The estimate, then (if the estimate fits) one real step. Used by the training scripts."""
    mixed = cfg.get("mixed_precision") is True or (cfg.get("mixed_precision") == "auto" and device == "cuda")
    est = estimate_bytes(n_in, cfg["hidden_sizes"], n_out, batch, mixed)
    budget, source = device_budget(framework, device, float(cfg.get("memory_fraction", 0.6)))
    res = {"batch": batch, "device": device, "estimate_mb": round(est["total_bytes"] / 2**20, 1),
           "budget_mb": round(budget / 2**20, 1), "budget_source": source}
    if est["total_bytes"] > budget:
        res.update(fits=False, reason="the estimate exceeds the memory budget; not run")
        return res
    ok, why = (trial_torch if framework == "torch" else trial_tf)(n_in, cfg, n_out, batch, device)
    res.update(fits=ok, reason=why)
    return res


def search(framework: str, n_in: int, n_out: int, cfg: dict, device: str, requested: int) -> dict:
    """Try 32, 64, 128, ... and then the requested size, in that order; stop at the first failure."""
    sizes, b = [], 32
    while b < requested:
        sizes.append(b)
        b *= 2
    sizes.append(requested)
    trials, best = [], None
    for b in sizes:
        t = trial_ok(framework, n_in, n_out, cfg, device, b)
        trials.append(t)
        if not t["fits"]:
            break
        best = b
    req = trials[-1] if trials[-1]["batch"] == requested else trial_ok(framework, n_in, n_out, cfg, device, requested)
    if req is not trials[-1]:
        trials.append(req)
    return {"requested_batch": requested, "requested_fits": bool(req["fits"]), "max_batch": best, "device": device,
            "estimate": {k: v for k, v in req.items() if k != "batch"}, "trials": trials}


def main() -> int:
    ap = argparse.ArgumentParser(description="Find the largest batch size that fits in device memory.")
    ap.add_argument("--config", help="nn_config.yaml (default values when omitted)")
    ap.add_argument("--framework", required=True, choices=["torch", "tensorflow"])
    ap.add_argument("--flow", help="use the flow's latest features.parquet from a successful executor run and the task brief's target")
    ap.add_argument("--data", help="a numeric parquet file (when no flow exists yet)")
    ap.add_argument("--target", help="target column of --data")
    ap.add_argument("--hidden", help="override hidden_sizes, e.g. 8192,8192")
    ap.add_argument("--batch-size", type=int, help="override batch_size")
    ap.add_argument("--project", default=".")
    a = ap.parse_args()
    import pandas as pd
    import run as executor
    import state
    project = Path(a.project).resolve()
    try:
        cfg = load_config(a.config)
        if a.hidden:
            cfg["hidden_sizes"] = [int(x) for x in a.hidden.split(",")]
        if a.batch_size:
            cfg["batch_size"] = a.batch_size
        if a.flow:
            brief = state.read_brief(project, a.flow) or {}
            path, target = executor.latest_output(project, a.flow, "features.parquet"), brief.get("target")
            if path is None:
                raise ValueError("no successful executor run of this flow wrote features.parquet")
        else:
            if not a.data or not a.target:
                raise ValueError("give --flow, or --data and --target")
            path, target = Path(a.data), a.target
        if "holdout" in str(path).lower():
            raise ValueError("the memory trial never reads the holdout set")
        import pyarrow.parquet as pq
        schema = pq.ParquetFile(path).schema_arrow
        n_in = len(schema.names) - 1
        y = pd.read_parquet(path, columns=[target])[target]
        n_out = 1 if pd.api.types.is_float_dtype(y) and y.nunique() > 20 else int(y.nunique())
        device = resolve_device(a.framework, cfg, project)
        out = search(a.framework, n_in, n_out, cfg, device, int(cfg["batch_size"]))
        out.update({"framework": a.framework, "hidden_sizes": cfg["hidden_sizes"], "n_features": n_in, "n_outputs": n_out})
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:1500]}, ensure_ascii=False))
        return 2
    stem = a.flow or Path(a.data).stem
    (project / "logs").mkdir(exist_ok=True)
    (project / "logs" / f"batch_{stem}.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["requested_fits"] else 1


if __name__ == "__main__":
    sys.exit(main())
