#!/usr/bin/env python3
"""Train one neural-network round with TensorFlow / Keras (stage 6). Same interface as train_torch.py.

Same rules, folds, memory trial, logs and files as train_torch.py; see its
docstring. Differences:
  - Device: `auto` = the TensorFlow backend in project_profile.md. `metal`
    (Apple GPU through tensorflow-metal, tested with tensorflow 2.18 and 2.19)
    and `cuda` (implemented, NOT verified on real hardware) train on /GPU:0;
    otherwise /CPU:0.
  - Checkpoints: every epoch saves the full Keras model with its optimizer
    state as checkpoints/<flow>/round_<N>/fold_<k>/epoch_<e>.keras; the last two
    epochs and best.keras are kept. A rerun resumes each unfinished fold.
  - Mixed precision (`auto`: CUDA only) uses the Keras mixed_float16 policy.
  - The model file holds a KerasTabularModel; it loads the saved .keras file on
    first use and predicts on the CPU. src/predict.py must put this script's
    folder on sys.path before joblib.load.

Usage: train_tf.py --flow ID --round N --config FILE --change "..." [--features FILE] [--folds 5]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import state  # noqa: E402
import train  # noqa: E402
import find_batch_size as fbs  # noqa: E402
import gpu_monitor  # noqa: E402

KEEP_EPOCHS = 2


class KerasTabularModel:
    """Picklable wrapper: stores the path of a saved .keras model and the scaling; predicts on the CPU."""

    def __init__(self, path, task_type, classes, mean, std):
        self.path, self.task_type, self.classes_, self.mean, self.std = str(path), task_type, classes, mean, std
        self._m = None

    def _model(self):
        if self._m is None:
            import tensorflow as tf
            with tf.device("/CPU:0"):
                self._m = tf.keras.models.load_model(self.path, compile=False)
        return self._m

    def _forward(self, X):
        # Always on the CPU: hiding the GPU fails once TensorFlow is initialized, and
        # tensorflow-metal's graph-mode results were wrong (DECISIONS 111).
        import numpy as np
        import tensorflow as tf
        x = np.nan_to_num((np.asarray(X, dtype="float32") - self.mean) / self.std)
        with tf.device("/CPU:0"):
            return np.asarray(self._model().predict(x, verbose=0, batch_size=4096), dtype="float64")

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
        d["_m"] = None
        return d


def build(cfg, n_in, n_out):
    import tensorflow as tf
    L = tf.keras.layers
    reg = tf.keras.regularizers.l2(float(cfg["weight_decay"])) if float(cfg["weight_decay"]) else None
    layers = [tf.keras.Input((n_in,))]
    for h in cfg["hidden_sizes"]:
        layers.append(L.Dense(h, kernel_regularizer=reg))
        if cfg.get("batch_norm"):
            layers.append(L.BatchNormalization())
        layers += [L.Activation(cfg.get("activation", "relu")), L.Dropout(float(cfg.get("dropout", 0.0)))]
    layers.append(L.Dense(n_out, dtype="float32"))
    m = tf.keras.Sequential(layers)
    return m


def fit_fold(cfg, device, task_type, classes, Xtr, ytr, ck: Path, label, project, flow, rnd, max_epochs=None, use_early_stop=True) -> dict:
    import numpy as np
    import tensorflow as tf
    ck.mkdir(parents=True, exist_ok=True)
    done_p = ck / "done.json"
    if done_p.exists():
        return json.loads(done_p.read_text()) | {"resumed_from": None, "skipped": True}
    tf.keras.utils.set_random_seed(int(cfg["seed"]))
    n = len(Xtr)
    perm = np.random.default_rng(int(cfg["seed"])).permutation(n)
    nval = int(n * float(cfg["val_fraction"])) if use_early_stop else 0
    va_idx, tr_idx = perm[:nval], perm[nval:]
    mean = Xtr[tr_idx].mean(axis=0)
    std = Xtr[tr_idx].std(axis=0) + 1e-6
    norm = lambda a: np.nan_to_num((a - mean) / std).astype("float32")
    clf = task_type in train.CLASSIFICATION
    enc = (lambda v: np.array([classes.index(x) for x in v], dtype="int64")) if clf else (lambda v: np.asarray(v, dtype="float32").reshape(-1, 1))
    Xt, yt = norm(Xtr[tr_idx]), enc(ytr[tr_idx])
    val = (norm(Xtr[va_idx]), enc(ytr[va_idx])) if nval else None
    n_out = len(classes) if clf else 1
    dev = "/GPU:0" if device in ("gpu", "metal", "cuda") else "/CPU:0"
    loss = tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True) if clf else "mse"
    state_p = ck / "state.json"
    epochs = int(max_epochs or cfg["epochs"])
    eps = sorted(ck.glob("epoch_*.keras"))
    with tf.device(dev):
        if eps:
            model = tf.keras.models.load_model(eps[-1])
            st = json.loads(state_p.read_text())
            resumed_from = st["epoch"]
            train.progress(project, f"{flow} round {rnd} {label}: resumed from epoch {resumed_from}")
        else:
            model = build(cfg, Xtr.shape[1], n_out)
            model.compile(optimizer=tf.keras.optimizers.Adam(float(cfg["learning_rate"])), loss=loss)
            st = {"epoch": 0, "best_val": None, "best_epoch": 0, "bad": 0}
            resumed_from = None
        for ep in range(st["epoch"], epochs):
            h = model.fit(Xt, yt, batch_size=int(cfg["batch_size"]), epochs=ep + 1, initial_epoch=ep, verbose=0,
                          validation_data=val, shuffle=True)
            tl = float(h.history["loss"][-1])
            msg = f"train_loss={tl:.4f}"
            if nval:
                vl = float(h.history["val_loss"][-1])
                msg += f" val_loss={vl:.4f}"
                if st["best_val"] is None or vl < st["best_val"] - 1e-6:
                    st.update(best_val=vl, best_epoch=ep + 1, bad=0)
                    model.save(ck / "best.keras")
                else:
                    st["bad"] += 1
            else:
                st["best_epoch"] = ep + 1
                model.save(ck / "best.keras")
            st["epoch"] = ep + 1
            model.save(ck / f"epoch_{ep + 1:03d}.keras")
            state_p.write_text(json.dumps(st))
            for old in sorted(ck.glob("epoch_*.keras"))[:-KEEP_EPOCHS]:
                old.unlink()
            train.progress(project, f"{flow} round {rnd} {label}: epoch {ep + 1}/{epochs} {msg}; {gpu_monitor.line(gpu_monitor.sample())}")
            if nval and st["bad"] >= int(cfg["patience"]):
                break
    import shutil
    shutil.copy(ck / "best.keras", ck / "final.keras")
    np.save(ck / "scale.npy", np.stack([mean, std]))
    res = {"best_epoch": st["best_epoch"]}
    done_p.write_text(json.dumps(res))
    return res | {"resumed_from": resumed_from, "skipped": False}


def wrapper_from(ck: Path, task_type, classes):
    import importlib
    import numpy as np
    mean, std = np.load(ck / "scale.npy")
    mod = importlib.import_module("train_tf")  # not __main__, so the pickle loads in src/predict.py
    return mod.KerasTabularModel(ck / "final.keras", task_type, classes, mean, std)


def run(a) -> dict:
    import joblib
    import numpy as np
    project = Path(a.project).resolve() if a.project else state.find_project()
    brief = state.read_brief(project, a.flow) or {}
    flow = state.get_flow(state.load_state(project), a.flow)
    if flow["stage"] != "6":
        raise train.Refused(f"flow {a.flow} is in stage {flow['stage']}; modeling rounds run in stage 6")
    sp = project / "logs" / f"smoke_{a.flow}.json"
    smoke = json.loads(sp.read_text()) if sp.exists() else {}
    if not smoke.get("ok") or smoke.get("src_hashes") != train.src_hashes(project):
        raise train.Refused("no passing smoke test for the current src/; run smoke_test.py first")
    rounds = train.read_rounds(project, a.flow)
    if a.round != len(rounds) + 1:
        raise train.Refused(f"next round is {len(rounds) + 1}, got --round {a.round}")
    if a.round == 1:
        raise train.Refused("round 1 must be a baseline from train.py; neural networks come after the baseline")
    if a.round > int(brief.get("max_rounds", 10)):
        raise train.Refused("max_rounds reached (task_brief.md); stop and evaluate the best round")
    cfg = fbs.load_config(a.config)
    feats = Path(a.features) if a.features else project / "data/interim" / a.flow / "features/train.parquet"
    feats = feats if feats.is_absolute() else project / feats
    X_df, y = train.load_xy(feats, brief["target"])
    X = X_df.to_numpy(dtype="float32")
    task = brief["task_type"]
    classes = sorted(y.astype(str).unique().tolist()) if task in train.CLASSIFICATION else None
    y_arr = y.astype(str).to_numpy() if classes else y.to_numpy(dtype="float32")
    n_out = len(classes) if classes else 1
    device = fbs.resolve_device("tensorflow", cfg, project)
    if device in ("gpu", "metal", "cuda"):
        chk = fbs.tf_gpu_consistent()
        if not chk["consistent"]:
            raise train.Refused(f"device {cfg.get('device')} was asked for, but TensorFlow's GPU results differ from the CPU "
                                f"(max difference {chk.get('max_abs_diff')}); set device: cpu or auto")
    if cfg.get("mixed_precision") is True or (cfg.get("mixed_precision") == "auto" and device == "cuda"):
        import tensorflow as tf
        tf.keras.mixed_precision.set_global_policy("mixed_float16")
    trial = fbs.trial_ok("tensorflow", X.shape[1], n_out, cfg, device, int(cfg["batch_size"]))
    if not trial["fits"]:
        found = fbs.search("tensorflow", X.shape[1], n_out, cfg, device, int(cfg["batch_size"]))
        raise train.Refused(f"batch_size {cfg['batch_size']} does not fit on {device} ({trial['reason']}; estimate {trial['estimate_mb']} MB, "
                            f"budget {trial['budget_mb']} MB). Largest batch that fits: {found['max_batch']}")
    split_rec = json.loads((project / "experiments" / a.flow / "split.json").read_text())
    groups = None
    if split_rec.get("group"):
        import pandas as pd
        groups = pd.read_parquet(project / split_rec["train_file"])[split_rec["group"]].astype("string").fillna("<NA>").to_numpy()
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    meta = {"framework": "tensorflow", "config": cfg, "folds": a.folds, "features": str(feats.relative_to(project))}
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
        s = train.score_model(wrapper_from(fd, task, classes), X[va], y_arr[va], brief)
        (fd / "score.json").write_text(json.dumps({"score": s}))
        scores.append(s)
    final_epochs = max(1, int(np.median(best_epochs)))
    r = fit_fold(cfg, device, task, classes, X, y_arr, ck / "final", "final fit", project, a.flow, a.round, max_epochs=final_epochs, use_early_stop=False)
    if r.get("resumed_from"):
        resumed.append({"fold": "final", "from_epoch": r["resumed_from"]})
    joblib.dump({"model": wrapper_from(ck / "final", task, classes), "features": list(X_df.columns), "target": brief["target"], "task_type": task},
                ck / "model.joblib")
    rec = {
        "round": a.round, "model": "mlp", "framework": "tensorflow", "device": device, "params": cfg, "change": a.change,
        "cv": {"metric": brief["metric"], "mean": float(np.mean(scores)), "std": float(np.std(scores)), "folds": scores,
               "kind": "GroupKFold" if groups is not None else ("StratifiedKFold" if task in train.CLASSIFICATION else "KFold")},
        "baseline": False, "resumed": resumed, "best_epochs": best_epochs, "final_epochs": final_epochs, "memory_trial": trial,
        "device_note": None if device != "cpu" or cfg.get("device") == "cpu" else "GPU not used: CPU and GPU results differ (DECISIONS 111)",
        "checkpoint": str((ck / "model.joblib").relative_to(project)), "features": meta["features"],
        "seconds": round(time.time() - t0, 1), "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with (project / "experiments" / a.flow / "rounds.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    status = train.write_status(project, a.flow, brief, rounds + [rec])
    train.progress(project, f"{a.flow} round {a.round} mlp (tensorflow, {device}) done: {brief['metric']}={rec['cv']['mean']:.4f}±{rec['cv']['std']:.4f}; stop={status['stop']}")
    return {"round": rec, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description="Train one TensorFlow neural-network round with cross-validation (stage 6).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--config", required=True)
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
