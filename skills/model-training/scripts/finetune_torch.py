#!/usr/bin/env python3
"""Fine-tune a pretrained image or text model with PyTorch (stage 6, image and text routes).

Only pretrained models are fine-tuned (DECISIONS 7):
  image: torchvision ImageNet weights (resnet18, mobilenet_v3_small, efficientnet_b0)
  text:  Hugging Face Transformers sequence-classification models (any model id)

Validation: one split of the development set (val_fraction), by group when the
stage 4 split was by group, so a source never sits on both sides; stratified
otherwise. The round's score is the task metric on that split; the logged
`cv.kind` says so. Same round rules as train.py: numbering, max_rounds, a
passing smoke test, round 1 is a baseline from train.py --model dummy.

Checkpoints and resume: every epoch writes checkpoints/<flow>/round_<N>/epoch_<e>.pt
(model, optimizer, early-stopping state); the last two and best.pt are kept.
Rerunning the same command resumes from the last epoch. logs/progress.md gets a
line per epoch with the GPU sample. The model file holds a TorchMediaModel whose
predict(X) reads images or texts from the columns of X and runs on the CPU;
src/predict.py must put this script's folder on sys.path before joblib.load.

Device: `auto` = the PyTorch backend in project_profile.md (mps tested; cuda NOT
verified on real hardware). Downloads the pretrained weights on first use.

Usage: finetune_torch.py --flow ID --round N --config FILE --change "..." [--features FILE]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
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
from dataloaders import image as dl_image  # noqa: E402
from dataloaders import text as dl_text  # noqa: E402

KEEP = 2
FT_DEFAULTS = {"modality": "image", "model": "resnet18", "path_column": "path", "image_root": None, "image_size": 96, "augment": True,
               "text_column": "text", "max_length": 128, "freeze_backbone_epochs": 1, "learning_rate": 3e-4, "batch_size": 32,
               "epochs": 6, "patience": 2, "val_fraction": 0.15, "device": "auto", "seed": 0}


def load_config(path):
    import yaml
    cfg = dict(FT_DEFAULTS)
    data = yaml.safe_load(Path(path).read_text()) or {}
    unknown = set(data) - set(FT_DEFAULTS)
    if unknown:
        raise ValueError(f"unknown keys in {path}: {sorted(unknown)}")
    cfg.update(data)
    return cfg


def build(cfg, n_classes, pretrained=True):
    import torch.nn as nn
    if cfg["modality"] == "image":
        import torchvision.models as tvm
        name = cfg["model"]
        weights = tvm.get_model_weights(name).DEFAULT if pretrained else None
        m = tvm.get_model(name, weights=weights)
        if hasattr(m, "fc"):
            m.fc = nn.Linear(m.fc.in_features, n_classes)
            head = m.fc
        else:
            last = m.classifier[-1]
            m.classifier[-1] = nn.Linear(last.in_features, n_classes)
            head = m.classifier[-1]
        return m, head, f"torchvision:{name}"
    from transformers import AutoModelForSequenceClassification
    # eager attention: the MPS backend has no dropout in scaled_dot_product_attention (measured)
    m = AutoModelForSequenceClassification.from_pretrained(cfg["model"], num_labels=n_classes, attn_implementation="eager")
    return m, m.classifier, f"hf:{cfg['model']}"


class TorchMediaModel:
    """Picklable wrapper: weights in memory, predicts on the CPU from image paths or texts."""

    def __init__(self, cfg, classes, state_dict, tokenizer_dir=None):
        self.cfg, self.classes_, self.state_dict, self.tokenizer_dir = cfg, classes, state_dict, tokenizer_dir
        self._m = self._tok = None

    def _model(self):
        if self._m is None:
            import os
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            if self.cfg["modality"] == "image":
                import torchvision.models as tvm
                m, _, _ = build(self.cfg, len(self.classes_), pretrained=False)
            else:
                from transformers import AutoConfig, AutoModelForSequenceClassification, AutoTokenizer
                conf = AutoConfig.from_pretrained(self.tokenizer_dir, num_labels=len(self.classes_))
                m = AutoModelForSequenceClassification.from_config(conf, attn_implementation="eager")
                self._tok = AutoTokenizer.from_pretrained(self.tokenizer_dir)
            m.load_state_dict(self.state_dict)
            m.eval()
            self._m = m
        return self._m

    def predict_proba(self, X):
        import numpy as np
        import torch
        m = self._model()
        out = []
        bs = 64
        with torch.no_grad():
            if self.cfg["modality"] == "image":
                paths = list(X[self.cfg["path_column"]])
                for i in range(0, len(paths), bs):
                    xb = dl_image.normalize(dl_image.batch(paths[i:i + bs], self.cfg["image_size"], self.cfg["image_root"])).transpose(0, 3, 1, 2)
                    out.append(torch.softmax(m(torch.from_numpy(np.ascontiguousarray(xb))), -1).numpy())
            else:
                texts = [str(t) for t in X[self.cfg["text_column"]]]
                for i in range(0, len(texts), bs):
                    enc = self._tok(texts[i:i + bs], truncation=True, padding=True, max_length=self.cfg["max_length"], return_tensors="pt")
                    out.append(torch.softmax(m(**enc).logits, -1).numpy())
        return np.concatenate(out) if out else np.zeros((0, len(self.classes_)))

    def predict(self, X):
        import numpy as np
        return np.asarray(self.classes_, dtype=object)[self.predict_proba(X).argmax(axis=1)]

    def __getstate__(self):
        d = dict(self.__dict__)
        d["_m"] = d["_tok"] = None
        return d


def val_split(n, y, groups, frac, seed):
    import numpy as np
    from sklearn.model_selection import GroupShuffleSplit, StratifiedShuffleSplit
    if groups is not None:
        tr, va = next(GroupShuffleSplit(n_splits=1, test_size=frac, random_state=seed).split(np.zeros(n), y, groups))
        return tr, va, "grouped validation split of the development set"
    tr, va = next(StratifiedShuffleSplit(n_splits=1, test_size=frac, random_state=seed).split(np.zeros(n), y))
    return tr, va, "stratified validation split of the development set"


def run(a) -> dict:
    import joblib
    import numpy as np
    import pandas as pd
    import torch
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
    if brief.get("task_type") not in train.CLASSIFICATION:
        raise train.Refused("fine-tuning supports classification tasks")
    cfg = load_config(a.config)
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
        if len(raw) != len(df):
            raise train.Refused("the split is by group; keep one feature row per development row")
        groups = raw[split_rec["group"]].astype("string").fillna("<NA>").to_numpy()
    tr, va, kind = val_split(len(df), y, groups, float(cfg["val_fraction"]), int(cfg["seed"]))
    device = fbs.resolve_device("torch", {"device": cfg["device"]}, project)
    torch.manual_seed(int(cfg["seed"]))
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):  # weight downloads print progress; stdout stays JSON only
        model, head, pretrained = build(cfg, len(classes))
    tok_dir = None
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    meta = {"framework": "torch", "config": cfg, "features": str(feats.relative_to(project))}
    meta_p = ck / "round.json"
    if meta_p.exists() and json.loads(meta_p.read_text()) != meta:
        raise train.Refused(f"round {a.round} was started with different settings ({meta_p})")
    meta_p.write_text(json.dumps(meta, indent=2))
    if cfg["modality"] == "image":
        ds_tr = dl_image.TorchImages(df[col].iloc[tr], y[tr], cfg["image_size"], cfg["image_root"], cfg["augment"], int(cfg["seed"]))
        ds_va = dl_image.TorchImages(df[col].iloc[va], y[va], cfg["image_size"], cfg["image_root"], False)
        trunc = None
    else:
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(cfg["model"])
        tok_dir = ck / "tokenizer"
        tok.save_pretrained(tok_dir)
        model.config.save_pretrained(tok_dir)
        ds_tr = dl_text.TorchTexts(df[col].iloc[tr], y[tr], tok, int(cfg["max_length"]))
        ds_va = dl_text.TorchTexts(df[col].iloc[va], y[va], tok, int(cfg["max_length"]))
        trunc = {"max_length": int(cfg["max_length"]), "share_truncated": dl_text.share_truncated(df[col], tok, int(cfg["max_length"])),
                 "lengths": dl_text.length_stats(df[col].iloc[:3000], tok)}
    model.to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=float(cfg["learning_rate"]))
    lossf = torch.nn.CrossEntropyLoss()
    from torch.utils.data import DataLoader
    dl_tr = DataLoader(ds_tr, batch_size=int(cfg["batch_size"]), shuffle=True)
    dl_va = DataLoader(ds_va, batch_size=int(cfg["batch_size"]) * 2)
    st = {"epoch": 0, "best": None, "best_epoch": 0, "bad": 0}
    resumed = None
    eps = sorted(ck.glob("epoch_*.pt"))
    if eps:
        s = torch.load(eps[-1], map_location="cpu", weights_only=False)
        model.load_state_dict(s["model"])
        opt.load_state_dict(s["opt"])
        st = s["state"]
        resumed = st["epoch"]
        train.progress(project, f"{a.flow} round {a.round} finetune: resumed from epoch {resumed}")

    def forward(xb):
        if cfg["modality"] == "image":
            return model(xb.to(device))
        return model(**{k: v.to(device) for k, v in xb.items()}).logits

    def evaluate():
        model.eval()
        probs = []
        with torch.no_grad():
            for xb, _ in dl_va:
                probs.append(torch.softmax(forward(xb), -1).cpu().numpy())
        p = np.concatenate(probs)
        return train.metric_value(brief["metric"], np.array(classes, dtype=object)[y[va]], np.array(classes, dtype=object)[p.argmax(1)],
                                  p, classes, brief.get("positive_class"))

    t0 = time.time()
    epochs = int(cfg["epochs"])
    higher = train.HIGHER_IS_BETTER[brief["metric"]]
    for ep in range(st["epoch"], epochs):
        frozen = ep < int(cfg["freeze_backbone_epochs"])
        for p_ in model.parameters():
            p_.requires_grad = not frozen
        for p_ in head.parameters():
            p_.requires_grad = True
        model.train()
        total, n = 0.0, 0
        for xb, yb in dl_tr:
            opt.zero_grad()
            loss = lossf(forward(xb), torch.as_tensor(yb).to(device))
            loss.backward()
            opt.step()
            total += loss.item() * len(yb)
            n += len(yb)
        score = evaluate()
        if st["best"] is None or (score > st["best"] if higher else score < st["best"]):
            st.update(best=score, best_epoch=ep + 1, bad=0)
            torch.save({"model": model.state_dict()}, ck / "best.pt")
        else:
            st["bad"] += 1
        st["epoch"] = ep + 1
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "state": st}, ck / f"epoch_{ep + 1:03d}.pt")
        for old in sorted(ck.glob("epoch_*.pt"))[:-KEEP]:
            old.unlink()
        train.progress(project, f"{a.flow} round {a.round} finetune {pretrained}: epoch {ep + 1}/{epochs} loss={total / max(n, 1):.4f} "
                                f"val {brief['metric']}={score:.4f}{' (backbone frozen)' if frozen else ''}; {gpu_monitor.line(gpu_monitor.sample())}")
        if st["bad"] >= int(cfg["patience"]):
            break
    best = torch.load(ck / "best.pt", map_location="cpu", weights_only=False)["model"]
    import importlib
    mod = importlib.import_module("finetune_torch")  # not __main__, so the pickle loads in src/predict.py
    wrapper = mod.TorchMediaModel(cfg, classes, {k: v.cpu() for k, v in best.items()}, str(tok_dir) if tok_dir else None)
    joblib.dump({"model": wrapper, "features": [col], "target": target, "task_type": brief["task_type"]}, ck / "model.joblib")
    rec = {
        "round": a.round, "model": cfg["model"], "framework": "torch", "pretrained": pretrained, "device": device,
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
    ap = argparse.ArgumentParser(description="Fine-tune a pretrained image or text model with PyTorch (stage 6).")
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
