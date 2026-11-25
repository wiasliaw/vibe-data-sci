#!/usr/bin/env python3
"""Fine-tune a pretrained image or text model with TensorFlow (stage 6). Same interface as finetune_torch.py.

Pretrained models (DECISIONS 7, 37):
  image: keras.applications with ImageNet weights (mobilenet_v2, efficientnet_b0, resnet50)
  text:  KerasHub presets (bert_tiny_en_uncased, distil_bert_base_en_uncased); Transformers v5
         has no TensorFlow support

Device: from train_tf's rule (find_batch_size.resolve_device): the GPU only when
TensorFlow's GPU results match the CPU; with tensorflow-metal 1.2.0 they do not,
so training runs on the CPU and the round record says so (DECISIONS 111).

Validation, round rules, checkpoints (epoch_<e>.keras), resume and progress
lines are the same as finetune_torch.py, except that a resumed run restarts the
optimizer (the weights come from the checkpoint). The model file
holds a KerasMediaModel that loads the saved .keras on first use and predicts
on the CPU; src/predict.py must put this script's folder on sys.path first.

Usage: finetune_tf.py --flow ID --round N --config FILE --change "..." [--features FILE]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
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
import finetune_torch as ftt  # noqa: E402  (config loading and validation split are shared)
from dataloaders import image as dl_image  # noqa: E402

KEEP = 2
APPS = {"mobilenet_v2": ("MobileNetV2", "mobilenet_v2"), "efficientnet_b0": ("EfficientNetB0", "efficientnet"), "resnet50": ("ResNet50", "resnet50")}


def image_inputs(cfg, paths, augment=False, rng=None):
    import numpy as np
    import tensorflow as tf
    mod = getattr(tf.keras.applications, APPS[cfg["model"]][1])
    x = dl_image.batch(list(paths), cfg["image_size"], cfg["image_root"], augment, rng) * 255.0
    return mod.preprocess_input(x.astype("float32"))


def build(cfg, n_classes):
    import tensorflow as tf
    if cfg["modality"] == "image":
        if cfg["model"] not in APPS:
            raise ValueError(f"image model must be one of {sorted(APPS)}")
        cls = getattr(tf.keras.applications, APPS[cfg["model"]][0])
        s = int(cfg["image_size"])
        base = cls(include_top=False, weights="imagenet", input_shape=(s, s, 3), pooling="avg")
        out = tf.keras.layers.Dense(n_classes)(tf.keras.layers.Dropout(0.2)(base.output))
        return tf.keras.Model(base.input, out), base, f"keras:{cfg['model']}"
    import keras_hub
    prep = keras_hub.models.TextClassifierPreprocessor.from_preset(cfg["model"], sequence_length=int(cfg["max_length"]))
    m = keras_hub.models.TextClassifier.from_preset(cfg["model"], num_classes=n_classes, preprocessor=prep)
    return m, m.backbone, f"keras_hub:{cfg['model']}"


class KerasMediaModel:
    def __init__(self, path, cfg, classes):
        self.path, self.cfg, self.classes_ = str(path), cfg, classes
        self._m = None

    def _model(self):
        if self._m is None:
            import tensorflow as tf
            if self.cfg["modality"] == "text":
                import keras_hub  # noqa: F401  registers the KerasHub classes
            with tf.device("/CPU:0"):
                self._m = tf.keras.models.load_model(self.path, compile=False)
        return self._m

    def predict_proba(self, X):
        import numpy as np
        import tensorflow as tf
        m = self._model()
        with tf.device("/CPU:0"):
            if self.cfg["modality"] == "image":
                z = m.predict(image_inputs(self.cfg, X[self.cfg["path_column"]]), verbose=0, batch_size=64)
            else:
                z = m.predict(np.array([str(t) for t in X[self.cfg["text_column"]]]), verbose=0, batch_size=64)
        z = np.asarray(z, dtype="float64")
        z -= z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def predict(self, X):
        import numpy as np
        return np.asarray(self.classes_, dtype=object)[self.predict_proba(X).argmax(axis=1)]

    def __getstate__(self):
        d = dict(self.__dict__)
        d["_m"] = None
        return d


def run(a) -> dict:
    import joblib
    import numpy as np
    import pandas as pd
    import tensorflow as tf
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
        raise train.Refused("round 1 must be a baseline (train.py --model dummy)")
    if a.round > int(brief.get("max_rounds", 10)):
        raise train.Refused("max_rounds reached (task_brief.md)")
    cfg = ftt.load_config(a.config)
    feats = Path(a.features) if a.features else project / "data/interim" / a.flow / "features/train.parquet"
    feats = feats if feats.is_absolute() else project / feats
    df = pd.read_parquet(feats)
    target = brief["target"]
    col = cfg["path_column"] if cfg["modality"] == "image" else cfg["text_column"]
    if col not in df.columns or target not in df.columns:
        raise train.Refused(f"the features file needs {col!r} and {target!r}")
    classes = sorted(df[target].astype(str).unique().tolist())
    y = np.array([classes.index(v) for v in df[target].astype(str)])
    split_rec = json.loads((project / "experiments" / a.flow / "split.json").read_text())
    groups = None
    if split_rec.get("group"):
        raw = pd.read_parquet(project / split_rec["train_file"])
        groups = raw[split_rec["group"]].astype("string").fillna("<NA>").to_numpy()
    tr, va, kind = ftt.val_split(len(df), y, groups, float(cfg["val_fraction"]), int(cfg["seed"]))
    device = fbs.resolve_device("tensorflow", {"device": cfg["device"]}, project)
    dev = "/GPU:0" if device in ("gpu", "metal", "cuda") else "/CPU:0"
    tf.keras.utils.set_random_seed(int(cfg["seed"]))
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    meta = {"framework": "tensorflow", "config": cfg, "features": str(feats.relative_to(project))}
    meta_p = ck / "round.json"
    if meta_p.exists() and json.loads(meta_p.read_text()) != meta:
        raise train.Refused(f"round {a.round} was started with different settings ({meta_p})")
    meta_p.write_text(json.dumps(meta, indent=2))
    st_p = ck / "state.json"
    rng = np.random.default_rng(int(cfg["seed"]))
    trunc = None
    if cfg["modality"] == "image":
        Xva = image_inputs(cfg, df[col].iloc[va])
    else:
        Xtr_text = np.array([str(t) for t in df[col].iloc[tr]])
        Xva = np.array([str(t) for t in df[col].iloc[va]])
        words = [len(str(t).split()) for t in df[col]]
        trunc = {"max_length": int(cfg["max_length"]), "lengths_words": {f"p{q}": float(np.percentile(words, q)) for q in (50, 90, 95, 99)},
                 "note": "KerasHub word-piece tokens are about 1.3 per English word"}
    with tf.device(dev):
        eps = sorted(ck.glob("epoch_*.keras"))
        if eps:
            if cfg["modality"] == "text":
                import keras_hub  # noqa: F401
            model = tf.keras.models.load_model(eps[-1])
            st = json.loads(st_p.read_text())
            resumed = st["epoch"]
            base = None
            train.progress(project, f"{a.flow} round {a.round} finetune: resumed from epoch {resumed}")
            pretrained = ("keras_hub:" if cfg["modality"] == "text" else "keras:") + cfg["model"]
        else:
            import contextlib
            with contextlib.redirect_stdout(sys.stderr):  # downloads print progress; stdout stays JSON only
                model, base, pretrained = build(cfg, len(classes))
            st = {"epoch": 0, "best": None, "best_epoch": 0, "bad": 0}
            resumed = None
        meta["pretrained"] = pretrained
        meta_p.write_text(json.dumps(meta, indent=2))
        higher = train.HIGHER_IS_BETTER[brief["metric"]]
        t0 = time.time()
        epochs = int(cfg["epochs"])
        prev_frozen = None
        for ep in range(st["epoch"], epochs):
            frozen = ep < int(cfg["freeze_backbone_epochs"])
            if frozen != prev_frozen:
                # Compile at the start and whenever the trainable set changes. After a resume the
                # weights come from the checkpoint and the optimizer starts fresh.
                if base is not None:
                    base.trainable = not frozen
                model.compile(optimizer=tf.keras.optimizers.Adam(float(cfg["learning_rate"])),
                              loss=tf.keras.losses.SparseCategoricalCrossentropy(from_logits=True))
                prev_frozen = frozen
            if cfg["modality"] == "image":
                Xtr = image_inputs(cfg, df[col].iloc[tr], cfg["augment"], rng)
                h = model.fit(Xtr, y[tr], batch_size=int(cfg["batch_size"]), epochs=1, verbose=0, shuffle=True)
            else:
                h = model.fit(Xtr_text, y[tr], batch_size=int(cfg["batch_size"]), epochs=1, verbose=0, shuffle=True)
            z = np.asarray(model.predict(Xva, verbose=0, batch_size=64), dtype="float64")
            p = np.exp(z - z.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            score = train.metric_value(brief["metric"], np.array(classes, dtype=object)[y[va]], np.array(classes, dtype=object)[p.argmax(1)],
                                       p, classes, brief.get("positive_class"))
            if st["best"] is None or (score > st["best"] if higher else score < st["best"]):
                st.update(best=score, best_epoch=ep + 1, bad=0)
                model.save(ck / "best.keras")
            else:
                st["bad"] += 1
            st["epoch"] = ep + 1
            model.save(ck / f"epoch_{ep + 1:03d}.keras")
            st_p.write_text(json.dumps(st))
            for old in sorted(ck.glob("epoch_*.keras"))[:-KEEP]:
                old.unlink()
            train.progress(project, f"{a.flow} round {a.round} finetune {pretrained}: epoch {ep + 1}/{epochs} loss={float(h.history['loss'][-1]):.4f} "
                                    f"val {brief['metric']}={score:.4f}{' (backbone frozen)' if frozen else ''} on {device}; {gpu_monitor.line(gpu_monitor.sample())}")
            if st["bad"] >= int(cfg["patience"]):
                break
    shutil.copy(ck / "best.keras", ck / "final.keras")
    import importlib
    mod = importlib.import_module("finetune_tf")  # not __main__, so the pickle loads in src/predict.py
    joblib.dump({"model": mod.KerasMediaModel(ck / "final.keras", cfg, classes), "features": [col], "target": target,
                 "task_type": brief["task_type"]}, ck / "model.joblib")
    rec = {
        "round": a.round, "model": cfg["model"], "framework": "tensorflow", "pretrained": pretrained, "device": device,
        "device_note": None if device != "cpu" or cfg["device"] == "cpu" else "GPU not used: CPU and GPU results differ (DECISIONS 111)",
        "params": cfg, "change": a.change, "baseline": False, "resumed": [{"fold": "val", "from_epoch": resumed}] if resumed else [],
        "cv": {"metric": brief["metric"], "mean": float(st["best"]), "std": 0.0, "folds": [float(st["best"])], "kind": kind,
               "rows_train": int(len(tr)), "rows_valid": int(len(va))},
        "best_epoch": st["best_epoch"], "truncation": trunc,
        "checkpoint": str((ck / "model.joblib").relative_to(project)), "features": meta["features"],
        "seconds": round(time.time() - t0, 1), "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with (project / "experiments" / a.flow / "rounds.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    status = train.write_status(project, a.flow, brief, rounds + [rec])
    train.progress(project, f"{a.flow} round {a.round} finetune {pretrained} done: {brief['metric']}={rec['cv']['mean']:.4f}; stop={status['stop']}")
    return {"round": rec, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description="Fine-tune a pretrained image or text model with TensorFlow (stage 6).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--change", required=True)
    ap.add_argument("--features")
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
