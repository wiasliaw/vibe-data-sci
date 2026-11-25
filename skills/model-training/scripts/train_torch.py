#!/usr/bin/env python3
"""Train one neural-network round with PyTorch (stage 6). Same interface and logs as train.py.

One call is one round: an MLP on the numeric features, scored with the same
K folds as train.py (so it can sit next to the tree models in one table), then
refit on all development rows for the median best epoch of the folds.

Before training: the round rules of train.py (numbering, max_rounds, smoke
test of the current src/) and a memory trial (find_batch_size.trial_ok) at the
configured batch size. A batch that does not fit is refused, with the largest
size that does.

Device: from nn_config.yaml `device`, or `auto` = the PyTorch backend in
project_profile.md (mps tested; cuda implemented, NOT verified on real
hardware; cpu tested). Mixed precision: `auto` turns it on for CUDA only.

Checkpoints and resume: every epoch writes checkpoints/<flow>/round_<N>/fold_<k>/
epoch_<e>.pt (model, optimizer, early-stopping state, RNG); the last two epochs
and best.pt are kept. Rerunning the same command after an interruption resumes
each unfinished fold from its last epoch; finished folds are skipped. The
round record lists every resume (`resumed`). logs/progress.md gets one line per
epoch with the GPU sample from gpu_monitor.py. Long runs go to the background
(run_in_background) and are watched through that file.

Writes the same files as train.py: experiments/<flow>/rounds.jsonl,
experiments/<flow>/status.json, checkpoints/<flow>/round_<N>/model.joblib.
The model file holds a TorchTabularModel with predict() and predict_proba();
src/predict.py must put this script's folder on sys.path before joblib.load.

Usage: train_torch.py --flow ID --round N --config FILE --change "..." [--features FILE] [--folds 5]
Prints the round result as JSON. Exit 1 with {"error": ...} on refusal or failure.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import state  # noqa: E402
import train  # noqa: E402
import find_batch_size as fbs  # noqa: E402
import gpu_monitor  # noqa: E402

KEEP_EPOCHS = 2


class TorchTabularModel:
    """Picklable MLP wrapper with a scikit-learn style API, for src/predict.py."""

    def __init__(self, cfg, n_in, n_out, task_type, classes, mean, std, state_dict):
        self.cfg, self.n_in, self.n_out, self.task_type = cfg, n_in, n_out, task_type
        self.classes_ = classes
        self.mean, self.std, self.state_dict = mean, std, state_dict
        self._net = None

    def _model(self):
        if self._net is None:
            self._net = build(self.cfg, self.n_in, self.n_out)
            self._net.load_state_dict(self.state_dict)
            self._net.eval()
        return self._net

    def _forward(self, X):
        import numpy as np
        import torch
        x = (np.asarray(X, dtype="float32") - self.mean) / self.std
        with torch.no_grad():
            return self._model()(torch.from_numpy(np.nan_to_num(x))).numpy()

    def predict_proba(self, X):
        import numpy as np
        z = self._forward(X)
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def predict(self, X):
        import numpy as np
        if self.task_type in train.CLASSIFICATION:
            return np.asarray(self.classes_, dtype=object)[self.predict_proba(X).argmax(axis=1)]
        return self._forward(X)[:, 0]

    def __getstate__(self):
        d = dict(self.__dict__)
        d["_net"] = None
        return d


def build(cfg, n_in, n_out):
    import torch.nn as nn
    act = {"relu": nn.ReLU, "gelu": nn.GELU, "tanh": nn.Tanh}[cfg.get("activation", "relu")]
    layers, prev = [], n_in
    for h in cfg["hidden_sizes"]:
        layers.append(nn.Linear(prev, h))
        if cfg.get("batch_norm"):
            layers.append(nn.BatchNorm1d(h))
        layers += [act(), nn.Dropout(float(cfg.get("dropout", 0.0)))]
        prev = h
    layers.append(nn.Linear(prev, n_out))
    return nn.Sequential(*layers)


def seed_all(seed: int) -> None:
    import numpy as np
    import torch
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def encode_y(y, classes, task_type):
    import numpy as np
    if task_type in train.CLASSIFICATION:
        idx = {c: i for i, c in enumerate(classes)}
        return np.array([idx[v] for v in y], dtype="int64")
    return np.asarray(y, dtype="float32").reshape(-1, 1)


def fit_fold(cfg, device, task_type, classes, Xtr, ytr, ck: Path, label: str, project: Path, flow: str, rnd: int,
             max_epochs: int | None = None, use_early_stop: bool = True) -> dict:
    """Train with early stopping on an inner validation split; checkpoint every epoch; resume from the last one."""
    import numpy as np
    import torch
    import torch.nn.functional as F
    ck.mkdir(parents=True, exist_ok=True)
    seed_all(int(cfg["seed"]))
    n = len(Xtr)
    rng = np.random.default_rng(int(cfg["seed"]))
    perm = rng.permutation(n)
    nval = int(n * float(cfg["val_fraction"])) if use_early_stop else 0
    va_idx, tr_idx = perm[:nval], perm[nval:]
    mean = Xtr[tr_idx].mean(axis=0)
    std = Xtr[tr_idx].std(axis=0) + 1e-6
    norm = lambda a: np.nan_to_num((a - mean) / std).astype("float32")
    Xt, Xv = torch.from_numpy(norm(Xtr[tr_idx])), torch.from_numpy(norm(Xtr[va_idx])) if nval else None
    yt_np = encode_y(ytr[tr_idx], classes, task_type)
    yv_np = encode_y(ytr[va_idx], classes, task_type) if nval else None
    n_out = len(classes) if task_type in train.CLASSIFICATION else 1
    model = build(cfg, Xtr.shape[1], n_out).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=float(cfg["learning_rate"]), weight_decay=float(cfg["weight_decay"]))
    mixed = cfg.get("mixed_precision") is True or (cfg.get("mixed_precision") == "auto" and device == "cuda")
    scaler = torch.amp.GradScaler("cuda") if mixed and device == "cuda" else None
    epochs = int(max_epochs or cfg["epochs"])
    start, best_val, best_epoch, bad = 0, float("inf"), 0, 0
    resumed_from = None
    done_p = ck / "done.json"
    if done_p.exists():
        return json.loads(done_p.read_text()) | {"resumed_from": None, "skipped": True}
    eps = sorted(ck.glob("epoch_*.pt"))
    if eps:
        st = torch.load(eps[-1], map_location="cpu", weights_only=False)
        model.load_state_dict(st["model"])
        opt.load_state_dict(st["opt"])
        start, best_val, best_epoch, bad = st["epoch"], st["best_val"], st["best_epoch"], st["bad"]
        torch.set_rng_state(st["rng"])
        resumed_from = start
        train.progress(project, f"{flow} round {rnd} {label}: resumed from epoch {start}")
    lossf = (lambda o, t: F.cross_entropy(o, t)) if task_type in train.CLASSIFICATION else (lambda o, t: F.mse_loss(o, t))
    yt = torch.from_numpy(yt_np)
    bs = int(cfg["batch_size"])
    for ep in range(start, epochs):
        model.train()
        order = torch.randperm(len(Xt))
        total = 0.0
        for i in range(0, len(Xt), bs):
            idx = order[i:i + bs]
            xb, yb = Xt[idx].to(device), yt[idx].to(device)
            opt.zero_grad()
            if mixed:
                with torch.autocast(device_type=device, dtype=torch.float16):
                    loss = lossf(model(xb).float(), yb)
            else:
                loss = lossf(model(xb), yb)
            if scaler:
                scaler.scale(loss).backward()
                scaler.step(opt)
                scaler.update()
            else:
                loss.backward()
                opt.step()
            total += loss.item() * len(idx)
        msg = f"train_loss={total / len(Xt):.4f}"
        if nval:
            model.eval()
            with torch.no_grad():
                vl = float(lossf(model(Xv.to(device)), torch.from_numpy(yv_np).to(device)))
            msg += f" val_loss={vl:.4f}"
            if vl < best_val - 1e-6:
                best_val, best_epoch, bad = vl, ep + 1, 0
                torch.save({"model": model.state_dict()}, ck / "best.pt")
            else:
                bad += 1
        else:
            best_epoch = ep + 1
            torch.save({"model": model.state_dict()}, ck / "best.pt")
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "epoch": ep + 1, "best_val": best_val,
                    "best_epoch": best_epoch, "bad": bad, "rng": torch.get_rng_state()}, ck / f"epoch_{ep + 1:03d}.pt")
        for old in sorted(ck.glob("epoch_*.pt"))[:-KEEP_EPOCHS]:
            old.unlink()
        train.progress(project, f"{flow} round {rnd} {label}: epoch {ep + 1}/{epochs} {msg}; {gpu_monitor.line(gpu_monitor.sample())}")
        if nval and bad >= int(cfg["patience"]):
            break
    best = torch.load(ck / "best.pt", map_location="cpu", weights_only=False)["model"]
    res = {"best_epoch": best_epoch, "mean": mean.tolist(), "std": std.tolist()}
    torch.save({"model": best, "mean": mean, "std": std}, ck / "final.pt")
    done_p.write_text(json.dumps(res))
    return res | {"resumed_from": resumed_from, "skipped": False}


def wrapper_from(ck: Path, cfg, n_in, n_out, task_type, classes) -> TorchTabularModel:
    import torch
    import importlib
    st = torch.load(ck / "final.pt", map_location="cpu", weights_only=False)
    # Build the wrapper from the importable module, not __main__, so the pickle loads in src/predict.py.
    mod = importlib.import_module("train_torch")
    return mod.TorchTabularModel(cfg, n_in, n_out, task_type, classes, st["mean"], st["std"], st["model"])


def run(a) -> dict:
    import joblib
    import numpy as np
    project = Path(a.project).resolve() if a.project else state.find_project()
    brief = state.read_brief(project, a.flow) or {}
    flow = state.get_flow(state.load_state(project), a.flow)
    if flow["stage"] != "6":
        raise train.Refused(f"flow {a.flow} is in stage {flow['stage']}; modeling rounds run in stage 6")
    smoke = json.loads((project / "logs" / f"smoke_{a.flow}.json").read_text()) if (project / "logs" / f"smoke_{a.flow}.json").exists() else {}
    if not smoke.get("ok") or smoke.get("src_hashes") != train.src_hashes(project):
        raise train.Refused("no passing smoke test for the current src/; run smoke_test.py first")
    rounds = train.read_rounds(project, a.flow)
    if a.round != len(rounds) + 1:
        raise train.Refused(f"next round is {len(rounds) + 1}, got --round {a.round}")
    if a.round == 1:
        raise train.Refused("round 1 must be a baseline from train.py; neural networks come after the baseline")
    if a.round > int(brief.get("max_rounds", 10)):
        raise train.Refused("max_rounds reached (task_brief.md); stop and evaluate the best round")
    if not a.change:
        raise train.Refused("--change must say what this round changes")
    cfg = fbs.load_config(a.config)
    feats = Path(a.features) if a.features else project / "data/interim" / a.flow / "features/train.parquet"
    feats = feats if feats.is_absolute() else project / feats
    X_df, y = train.load_xy(feats, brief["target"])
    X = X_df.to_numpy(dtype="float32")
    task = brief["task_type"]
    classes = sorted(y.astype(str).unique().tolist()) if task in train.CLASSIFICATION else None
    y_arr = y.astype(str).to_numpy() if classes else y.to_numpy(dtype="float32")
    n_out = len(classes) if classes else 1
    device = fbs.resolve_device("torch", cfg, project)
    trial = fbs.trial_ok("torch", X.shape[1], n_out, cfg, device, int(cfg["batch_size"]))
    if not trial["fits"]:
        found = fbs.search("torch", X.shape[1], n_out, cfg, device, int(cfg["batch_size"]))
        raise train.Refused(f"batch_size {cfg['batch_size']} does not fit on {device} ({trial['reason']}; estimate {trial['estimate_mb']} MB, "
                            f"budget {trial['budget_mb']} MB). Largest batch that fits: {found['max_batch']}")
    split_rec = json.loads((project / "experiments" / a.flow / "split.json").read_text())
    groups = None
    if split_rec.get("group"):
        import pandas as pd
        groups = pd.read_parquet(project / split_rec["train_file"])[split_rec["group"]].astype("string").fillna("<NA>").to_numpy()
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    meta = {"framework": "torch", "config": cfg, "folds": a.folds, "features": str(feats.relative_to(project))}
    meta_p = ck / "round.json"
    if meta_p.exists() and json.loads(meta_p.read_text()) != meta:
        raise train.Refused(f"round {a.round} was started with different settings ({meta_p}); finish it with the same settings")
    meta_p.write_text(json.dumps(meta, indent=2))
    t0 = time.time()
    scores, resumed, best_epochs = [], [], []
    for k, (tr, va) in enumerate(train.folds_for(X_df, y, brief, split_rec, a.folds, int(cfg["seed"]), groups)):
        fd = ck / f"fold_{k}"
        r = fit_fold(cfg, device, task, classes, X[tr], y_arr[tr], fd, f"fold {k + 1}/{a.folds}", project, a.flow, a.round)
        if r.get("resumed_from"):
            resumed.append({"fold": k, "from_epoch": r["resumed_from"]})
        best_epochs.append(r["best_epoch"])
        m = wrapper_from(fd, cfg, X.shape[1], n_out, task, classes)
        s = train.score_model(m, X[va], y_arr[va], brief)
        (fd / "score.json").write_text(json.dumps({"score": s}))
        scores.append(s)
    final_epochs = max(1, int(np.median(best_epochs)))
    r = fit_fold(cfg, device, task, classes, X, y_arr, ck / "final", "final fit", project, a.flow, a.round,
                 max_epochs=final_epochs, use_early_stop=False)
    if r.get("resumed_from"):
        resumed.append({"fold": "final", "from_epoch": r["resumed_from"]})
    model = wrapper_from(ck / "final", cfg, X.shape[1], n_out, task, classes)
    joblib.dump({"model": model, "features": list(X_df.columns), "target": brief["target"], "task_type": task}, ck / "model.joblib")
    rec = {
        "round": a.round, "model": "mlp", "framework": "torch", "device": device, "params": cfg, "change": a.change,
        "cv": {"metric": brief["metric"], "mean": float(np.mean(scores)), "std": float(np.std(scores)), "folds": scores,
               "kind": "GroupKFold" if groups is not None else ("StratifiedKFold" if task in train.CLASSIFICATION else "KFold")},
        "baseline": False, "resumed": resumed, "best_epochs": best_epochs, "final_epochs": final_epochs,
        "memory_trial": trial, "checkpoint": str((ck / "model.joblib").relative_to(project)), "features": meta["features"],
        "seconds": round(time.time() - t0, 1), "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with (project / "experiments" / a.flow / "rounds.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    status = train.write_status(project, a.flow, brief, rounds + [rec])
    train.progress(project, f"{a.flow} round {a.round} mlp (torch, {device}) done: {brief['metric']}={rec['cv']['mean']:.4f}±{rec['cv']['std']:.4f}; stop={status['stop']}")
    return {"round": rec, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description="Train one PyTorch neural-network round with cross-validation (stage 6).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--config", required=True, help="nn_config.yaml for this round")
    ap.add_argument("--change", required=True)
    ap.add_argument("--features")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        out = run(a)
    except (train.Refused, state.StateError, ValueError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
