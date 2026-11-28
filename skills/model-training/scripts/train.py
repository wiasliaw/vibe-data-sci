#!/usr/bin/env python3
"""Train one modeling round (stage 6): baselines, linear models and tree models.

One call is one round: one model with one set of parameters, scored by K-fold
cross-validation on the development features, then refit on all of them.
Rules it enforces (SPEC 5 stage 6, DECISIONS 10, 43):
  - round 1 is a baseline (dummy, logreg, ridge or linear);
  - rounds are numbered 1, 2, 3 ... and never exceed max_rounds in task_brief.md;
  - a full run needs a passing smoke test of the current src/ (smoke_test.py);
  - only the development set is used; the test set is never read here.

Runs only through the executor (DECISIONS 141): <py> scripts/run.py --flow ID train.py ...
Previous rounds and the smoke test are read from the executor's run records, so
only successful, unmodified runs count (DECISIONS 142). The features file must be
an output of a successful run; by default the latest run of the flow that wrote
features.parquet (src/pipeline.py fit --out {run_dir}/features.parquet).

Checkpoints and resume: each finished fold is saved to
checkpoints/<flow>/round_<N>/fold_<k>.json; a rerun of the same round skips
finished folds. The run dir's progress.md is updated after every fold, so the
run can go to the background (run_in_background) and be watched.

Writes:
  checkpoints/<flow>/round_<N>/model.joblib   model refit on the full development set
  <run dir>/round.json                        the round record
  <run dir>/status.json                       best round so far and whether a stop condition holds

Usage (through run.py):
  train.py --flow ID --round N --model {dummy,logreg,ridge,linear,hgb,rf} [--params JSON]
           --change "what this round changes" [--features FILE] [--folds 5] [--seed 0]
  train.py --flow ID --smoke --features FILE      (used by smoke_test.py; records nothing)
Prints the round result as JSON. Exit 1 with {"error": ...} on refusal or failure.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import run as executor  # noqa: E402
import state  # noqa: E402

BASELINES = {"dummy", "logreg", "ridge", "linear"}
CLASSIFICATION = {"binary", "multiclass"}
REGRESSION = {"regression", "forecast"}
HIGHER_IS_BETTER = {"roc_auc": True, "f1_macro": True, "accuracy": True, "recall": True, "precision": True,
                    "r2": True, "rmse": False, "mae": False}


class Refused(Exception):
    pass


# ---------------------------------------------------------------- shared with evaluate_holdout.py

def metric_value(metric: str, y_true, y_pred, proba=None, classes=None, positive=None) -> float:
    import numpy as np
    from sklearn import metrics as M
    if metric == "roc_auc":
        if proba is None:
            raise Refused("roc_auc needs predicted probabilities")
        if proba.ndim == 2 and proba.shape[1] == 2:
            pos = list(classes).index(positive) if positive is not None and positive in list(classes) else 1
            return float(M.roc_auc_score(np.asarray(y_true) == classes[pos], proba[:, pos]))
        return float(M.roc_auc_score(y_true, proba, multi_class="ovr", labels=classes))
    if metric == "f1_macro":
        return float(M.f1_score(y_true, y_pred, average="macro"))
    if metric == "accuracy":
        return float(M.accuracy_score(y_true, y_pred))
    if metric in ("recall", "precision"):
        fn = M.recall_score if metric == "recall" else M.precision_score
        return float(fn(y_true, y_pred, pos_label=positive, average="binary")) if positive is not None else float(fn(y_true, y_pred, average="macro"))
    if metric == "rmse":
        return float(np.sqrt(M.mean_squared_error(y_true, y_pred)))
    if metric == "mae":
        return float(M.mean_absolute_error(y_true, y_pred))
    if metric == "r2":
        return float(M.r2_score(y_true, y_pred))
    raise Refused(f"unknown metric {metric}")


def better(metric: str, a: float, b: float | None) -> bool:
    if b is None:
        return True
    return a > b if HIGHER_IS_BETTER[metric] else a < b


def meets(metric: str, value: float, threshold) -> bool:
    t = float(threshold)
    return value >= t if HIGHER_IS_BETTER[metric] else value <= t


def make_model(name: str, task_type: str, params: dict, seed: int):
    from sklearn.dummy import DummyClassifier, DummyRegressor
    from sklearn.ensemble import (HistGradientBoostingClassifier, HistGradientBoostingRegressor,
                                  RandomForestClassifier, RandomForestRegressor)
    from sklearn.linear_model import LinearRegression, LogisticRegression, Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    clf = task_type in CLASSIFICATION
    if name == "dummy":
        return DummyClassifier(strategy="prior", **params) if clf else DummyRegressor(strategy="mean", **params)
    if name == "logreg":
        if not clf:
            raise Refused("logreg is for classification; use ridge or linear")
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, random_state=seed, **params))
    if name == "ridge":
        if clf:
            raise Refused("ridge is for regression; use logreg")
        return make_pipeline(StandardScaler(), Ridge(random_state=seed, **params))
    if name == "linear":
        if clf:
            raise Refused("linear is for regression; use logreg")
        return make_pipeline(StandardScaler(), LinearRegression(**params))
    if name == "hgb":
        cls = HistGradientBoostingClassifier if clf else HistGradientBoostingRegressor
        return cls(random_state=seed, **params)
    if name == "rf":
        cls = RandomForestClassifier if clf else RandomForestRegressor
        return cls(random_state=seed, n_jobs=-1, **params)
    raise Refused(f"unknown model {name}")


def score_model(model, X, y, brief) -> float:
    metric = brief["metric"]
    pred = model.predict(X)
    proba = model.predict_proba(X) if metric == "roc_auc" else None
    classes = getattr(model, "classes_", None)
    return metric_value(metric, y, pred, proba, classes, brief.get("positive_class"))


# ---------------------------------------------------------------- helpers

def src_hashes(project: Path) -> dict:
    out = {}
    for p in sorted((project / "src").rglob("*.py")):
        out[str(p.relative_to(project))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def progress(project: Path, line: str) -> None:
    """Prepend a line to the run dir's progress.md (DECISIONS 142)."""
    p = executor.require_executor() / "progress.md"
    head = (PLUGIN_ROOT / "templates/progress.md").read_text(encoding="utf-8").split("{{entries}}")[0]
    old = p.read_text(encoding="utf-8").split("\n\n", 2)[-1] if p.exists() else ""
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(head + f"- {stamp} {line}\n" + (old if old.startswith("- ") else ""), encoding="utf-8")


def load_xy(path: Path, target: str, numeric: bool = True):
    import pandas as pd
    df = pd.read_parquet(path)
    if target not in df.columns:
        raise Refused(f"target {target!r} is not in {path}")
    X, y = df.drop(columns=[target]), df[target]
    bad = [c for c in X.columns if not (pd.api.types.is_numeric_dtype(X[c]) or pd.api.types.is_bool_dtype(X[c]))]
    if bad and numeric:
        raise Refused(f"non-numeric feature columns {bad[:10]}; encode them in src/pipeline.py")
    return X, y


def folds_for(X, y, brief, split_rec, k: int, seed: int, df_groups=None):
    from sklearn.model_selection import GroupKFold, KFold, StratifiedKFold
    if df_groups is not None:
        return list(GroupKFold(n_splits=k).split(X, y, df_groups))
    if brief["task_type"] in CLASSIFICATION:
        return list(StratifiedKFold(n_splits=k, shuffle=True, random_state=seed).split(X, y))
    return list(KFold(n_splits=k, shuffle=True, random_state=seed).split(X, y))


def stop_condition(metric: str, rounds: list[dict], threshold, max_rounds: int) -> str | None:
    vals = [r["cv"]["mean"] for r in rounds]
    if any(meets(metric, v, threshold) for v in vals):
        return "success"
    if len(rounds) >= max_rounds:
        return "max_rounds"
    if len(vals) >= 3:
        best_before = vals[0]
        for v in vals[1:-2]:
            best_before = v if better(metric, v, best_before) else best_before
        if not better(metric, vals[-1], best_before) and not better(metric, vals[-2], best_before):
            return "no_improvement"
    return None


def write_status(project: Path, flow: str, brief: dict, rounds: list[dict]) -> dict:
    metric = brief["metric"]
    best = None
    for r in rounds:
        if best is None or better(metric, r["cv"]["mean"], best["cv"]["mean"]):
            best = r
    status = {
        "flow": flow, "metric": metric, "rounds": len(rounds), "max_rounds": int(brief.get("max_rounds", 10)),
        "best_round": best["round"] if best else None, "best_cv": best["cv"]["mean"] if best else None,
        "best_model": best["model"] if best else None,
        "best_checkpoint": best["checkpoint"] if best else None,
        "stop": stop_condition(metric, rounds, brief["success_threshold"], int(brief.get("max_rounds", 10))) if rounds else None,
        "updated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    p = executor.require_executor() / "status.json"
    p.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


def read_rounds(project: Path, flow: str) -> list[dict]:
    """Rounds of successful, unmodified trainer runs (DECISIONS 142)."""
    return executor.rounds(project, flow)


def start(a) -> Path:
    """Shared by every trainer: refuse outside the executor or for another flow; return the project."""
    try:
        executor.require_executor()
    except executor.Refused as e:
        raise Refused(str(e))
    a.flow = a.flow or os.environ.get("VDS_FLOW")
    if a.flow != os.environ.get("VDS_FLOW"):
        raise Refused(f"--flow {a.flow} differs from the executor's flow {os.environ.get('VDS_FLOW')}")
    project = Path(a.project).resolve() if a.project else state.find_project()
    if project is None:
        raise Refused("no vibe-data-sci project here")
    return project


def require_smoke(project: Path, flow: str) -> None:
    smoke = executor.smoke(project, flow)
    if not smoke.get("ok"):
        raise Refused("no passing smoke test; run smoke_test.py through run.py first (a full run never starts after a failed or missing smoke test)")
    if smoke.get("src_hashes") != src_hashes(project):
        raise Refused("src/ changed after the last smoke test; rerun smoke_test.py through run.py")


def features_path(project: Path, flow: str, given: str | None) -> Path:
    """The features file: an output of a successful executor run (DECISIONS 142)."""
    if given:
        p = Path(given)
        p = (p if p.is_absolute() else project / p).resolve()
        try:
            rel = str(p.relative_to(project.resolve()))
        except ValueError:
            raise Refused(f"{given} is outside the project")
        if executor.produced_by(project, rel) is None:
            raise Refused(f"{given} is not an output of a successful run of scripts/run.py, or it changed after that run; "
                          "write features with src/pipeline.py fit --out {run_dir}/features.parquet through run.py")
        return project / rel
    p = executor.latest_output(project, flow, "features.parquet")
    if p is None:
        raise Refused("no successful run of this flow wrote features.parquet; run src/pipeline.py fit --input "
                      f"data/interim/{flow}/train.parquet --out {{run_dir}}/features.parquet --state-dir checkpoints/{flow}/pipeline through run.py")
    return p


def finish_round(project: Path, flow: str, brief: dict, rounds: list[dict], rec: dict) -> dict:
    """Write the round record and the status into the run dir; the executor records both."""
    (executor.require_executor() / "round.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")
    return write_status(project, flow, brief, rounds + [rec])


# ---------------------------------------------------------------- main

def run(a) -> dict:
    import joblib
    import numpy as np
    project = start(a)
    brief = state.read_brief(project, a.flow) or {}
    for k in ("target", "task_type", "metric", "success_threshold"):
        if brief.get(k) in (None, "") or "TO FILL" in str(brief.get(k)):
            raise Refused(f"task_brief.md lacks {k}; finish stage 0 first")
    if a.smoke:  # smoke_test.py passes its temporary features file
        feats = Path(a.features)
    else:
        feats = features_path(project, a.flow, a.features)
    if "holdout" in str(feats).lower():
        raise Refused("training never reads the holdout set")
    # The dummy baseline ignores the features, so image paths and texts are fine for it.
    X, y = load_xy(feats, brief["target"], numeric=(a.model or "dummy") != "dummy")
    params = json.loads(a.params) if a.params else {}
    if a.smoke:
        n = min(len(X), 400)
        model = make_model(a.model or "dummy", brief["task_type"], params, a.seed)
        model.fit(X.iloc[:n], y.iloc[:n])
        return {"smoke": True, "rows": n, "score_on_fit_rows": score_model(model, X.iloc[:n], y.iloc[:n], brief)}
    data = state.load_state(project)
    flow = state.get_flow(data, a.flow)
    if flow["stage"] != "6":
        raise Refused(f"flow {a.flow} is in stage {flow['stage']}; modeling rounds run in stage 6")
    require_smoke(project, a.flow)
    rounds = read_rounds(project, a.flow)
    max_rounds = int(brief.get("max_rounds", 10))
    if a.round != len(rounds) + 1:
        raise Refused(f"next round is {len(rounds) + 1}, got --round {a.round}")
    if a.round > max_rounds:
        raise Refused(f"max_rounds is {max_rounds} (task_brief.md); stop and evaluate the best round")
    if a.round == 1 and a.model not in BASELINES:
        raise Refused(f"round 1 must be a baseline ({', '.join(sorted(BASELINES))}); complex models come after the baseline")
    if not a.change:
        raise Refused("--change must say what this round changes (one change per round)")
    split_p = project / "experiments" / a.flow / "split.json"
    split_rec = json.loads(split_p.read_text()) if split_p.exists() else {}
    groups = None
    if split_rec.get("group"):
        import pandas as pd
        raw_train = pd.read_parquet(project / split_rec["train_file"])
        if len(raw_train) != len(X):
            raise Refused(f"the split is by group ({split_rec['group']}) but the features have {len(X)} rows and the development set "
                          f"{len(raw_train)}; keep one feature row per development row so cross-validation can also split by group")
        groups = raw_train[split_rec["group"]].astype("string").fillna("<NA>").to_numpy()
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    meta_p = ck / "round.json"
    meta = {"model": a.model, "params": params, "folds": a.folds, "seed": a.seed, "features": str(feats.relative_to(project))}
    if meta_p.exists() and json.loads(meta_p.read_text()) != meta:
        raise Refused(f"round {a.round} was started with different settings ({meta_p}); finish it with the same settings")
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    t0 = time.time()
    scores, resumed = [], []
    for k, (tr, va) in enumerate(folds_for(X, y, brief, split_rec, a.folds, a.seed, groups)):
        fp = ck / f"fold_{k}.json"
        if fp.exists():
            scores.append(json.loads(fp.read_text())["score"])
            resumed.append(k)
            continue
        m = make_model(a.model, brief["task_type"], params, a.seed)
        m.fit(X.iloc[tr], y.iloc[tr])
        s = score_model(m, X.iloc[va], y.iloc[va], brief)
        fp.write_text(json.dumps({"fold": k, "score": s, "rows_train": int(len(tr)), "rows_valid": int(len(va))}))
        scores.append(s)
        progress(project, f"{a.flow} round {a.round} {a.model}: fold {k + 1}/{a.folds} {brief['metric']}={s:.4f}")
    model = make_model(a.model, brief["task_type"], params, a.seed)
    model.fit(X, y)
    joblib.dump({"model": model, "features": list(X.columns), "target": brief["target"], "task_type": brief["task_type"]}, ck / "model.joblib")
    rec = {
        "round": a.round, "model": a.model, "framework": "sklearn", "params": params, "change": a.change,
        "cv": {"metric": brief["metric"], "mean": float(np.mean(scores)), "std": float(np.std(scores)), "folds": scores,
               "kind": "GroupKFold" if groups is not None else ("StratifiedKFold" if brief["task_type"] in CLASSIFICATION else "KFold")},
        "baseline": a.model in BASELINES, "resumed_folds": resumed,
        "checkpoint": str((ck / "model.joblib").relative_to(project)), "features": meta["features"],
        "seconds": round(time.time() - t0, 1), "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    status = finish_round(project, a.flow, brief, rounds, rec)
    progress(project, f"{a.flow} round {a.round} {a.model} done: {brief['metric']}={rec['cv']['mean']:.4f}±{rec['cv']['std']:.4f}; stop={status['stop']}")
    return {"round": rec, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description="Train one modeling round with cross-validation (stage 6).")
    ap.add_argument("--flow", help="default: the executor's flow")
    ap.add_argument("--round", type=int)
    ap.add_argument("--model", choices=["dummy", "logreg", "ridge", "linear", "hgb", "rf"])
    ap.add_argument("--params", help="JSON object of model parameters")
    ap.add_argument("--change", help="what this round changes, in one line")
    ap.add_argument("--features", help="an output of a successful run (default: the latest run's features.parquet)")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--smoke", action="store_true", help="fit on a small slice and log nothing (smoke_test.py)")
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        if not a.smoke and (a.round is None or a.model is None):
            raise Refused("--round and --model are required")
        out = run(a)
    except (Refused, executor.Refused, state.StateError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
