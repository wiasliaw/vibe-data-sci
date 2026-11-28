#!/usr/bin/env python3
"""The only reader of the sealed test set. Evaluates a flow's best model once, in stage 7.

An analysis flow picked in entry B has no model: the script runs its fixed
src/analyze.py on the confirmation set instead and checks the named estimate
(DECISIONS 134). Other analysis flows have no test set.

Refuses when: the flow is not in stage 7; its route is analysis and it has no parent;
logs/holdout_access.jsonl already has a record for the flow (any status: the
test set is used once, SPEC 5); the flow's latest smoke test run is missing,
failed, or older than src/; the best round has no checkpoint; the best checkpoint
or a file of checkpoints/<flow>/pipeline/ does not match the successful executor
run that wrote it (DECISIONS 142). Rounds, status and the smoke test come from
the executor's run records (scripts/run.py).

How the model is applied without letting agent code see the test target
(MANIFEST: it executes no code passed in by the agent):
  - it takes no code, command or path to run from its arguments;
  - it runs the project's fixed entry point src/predict.py inside the executor's
    `evaluate` sandbox (scripts/run.py, DECISIONS 140): it cannot read data/holdout/,
    writes only its temp dir, and has no network. It gets the test features only,
    never the target;
  - before touching the test set it runs the same sandboxed call on development
    rows, so an interface error costs nothing.
macOS uses sandbox-exec (tested). Linux uses bubblewrap (NOT verified on real
hardware). Without either, it refuses.

The access record is written before the test set is read, so a crash still
counts as the one use. A lock file serializes concurrent calls.

Writes: one line in logs/holdout_access.jsonl (started, then ok or failed) and
reports/<flow>/test_metrics.json (the name avoids "holdout" so a delivery
notebook can read it and still pass the static holdout check). Prints the metrics as JSON.
Usage: evaluate_holdout.py --flow ID [--project DIR]
Run it with the project interpreter.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
import run as executor  # noqa: E402
import state  # noqa: E402

PREDICT_TIMEOUT = 3600


class Refused(Exception):
    pass


def now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def access_records(project: Path, flow: str | None = None) -> list[dict]:
    p = project / state.ACCESS_REL
    recs = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    return [r for r in recs if flow is None or r.get("flow") == flow]


def append_access(project: Path, rec: dict) -> None:
    p = project / state.ACCESS_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def score_predictions(brief: dict, y_true, pred) -> dict:
    """Score a predictions frame from src/predict.py against the true target.

    Rows whose true target is missing are not scored (a time series can have gaps);
    the result says how many rows were scored.
    """
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(PLUGIN_ROOT / "skills/model-training/scripts"))
    import train
    metric = brief["metric"]
    keep = pd.Series(y_true).reset_index(drop=True).notna().to_numpy()
    y_true = pd.Series(y_true).reset_index(drop=True)[keep]
    pred = pred.reset_index(drop=True)[keep]
    proba_cols = [c for c in pred.columns if c.startswith("proba_")]
    proba = classes = None
    if metric == "roc_auc":
        if not proba_cols:
            raise Refused("roc_auc needs proba_<class> columns")
        classes = np.array([c[len("proba_"):] for c in proba_cols], dtype=object)
        proba = pred[proba_cols].to_numpy(dtype=float)
        y_cmp = np.asarray(y_true).astype(str)
        return {"metric": metric, "rows_scored": int(keep.sum()), "rows_missing_target": int((~keep).sum()),
                "value": train.metric_value(metric, y_cmp, None, proba, list(classes),
                                            None if brief.get("positive_class") is None else str(brief["positive_class"]))}
    yp = pred["prediction"].to_numpy()
    yt = np.asarray(y_true)
    if brief["task_type"] in train.CLASSIFICATION:
        yp, yt = yp.astype(str), yt.astype(str)
        pos = None if brief.get("positive_class") is None else str(brief["positive_class"])
    else:
        yp, yt, pos = yp.astype(float), yt.astype(float), None
    return {"metric": metric, "rows_scored": int(keep.sum()), "rows_missing_target": int((~keep).sum()),
            "value": train.metric_value(metric, yt, yp, None, None, pos)}


def additional_scores(brief: dict, y_true, pred) -> list[dict]:
    """Metrics listed in task_brief.md `additional_metrics`, computed in the same single evaluation.

    Each entry is {"metric": name, "threshold": number or null}. With a threshold on a binary task,
    the positive class is predicted when proba_<positive_class> >= threshold (a decision threshold
    chosen on the development set before stage 7); otherwise the `prediction` column is used.
    """
    import numpy as np
    out = []
    for spec in brief.get("additional_metrics") or []:
        m, thr = spec.get("metric"), spec.get("threshold")
        b = dict(brief, metric=m)
        p = pred
        if thr is not None and brief.get("task_type") == "binary" and brief.get("positive_class") is not None:
            pos = str(brief["positive_class"])
            col = f"proba_{pos}"
            if col not in pred.columns:
                out.append({"metric": m, "threshold": thr, "error": f"{col} is missing in the predictions"})
                continue
            other = [c[len("proba_"):] for c in pred.columns if c.startswith("proba_") and c != col]
            neg = other[0] if other else "other"
            p = pred.assign(prediction=np.where(pred[col].to_numpy() >= float(thr), pos, neg))
        try:
            s = score_predictions(b, y_true, p)
            out.append({"metric": m, "threshold": thr, "value": round(s["value"], 6)})
        except Exception as e:  # noqa: BLE001
            out.append({"metric": m, "threshold": thr, "error": f"{type(e).__name__}: {e}"[:300]})
    return out


def run_predictor(project: Path, py: str, X, model: Path, state_dir: Path, label: str) -> tuple:
    import pandas as pd
    tmp = Path(tempfile.mkdtemp(prefix=f"vds-eval-{label}-"))
    os.chmod(tmp, 0o700)
    try:
        X.to_parquet(tmp / "x.parquet", index=False)
        argv = [py, str(project / "src/predict.py"), "--input", str(tmp / "x.parquet"), "--output", str(tmp / "pred.parquet"),
                "--model", str(model), "--state-dir", str(state_dir)]
        r = subprocess.run(executor.sandbox_argv(project, [tmp], False, argv), cwd=project, capture_output=True, text=True, timeout=PREDICT_TIMEOUT)
        if r.returncode:
            return None, r.stderr.strip().splitlines()[-15:]
        pred = pd.read_parquet(tmp / "pred.parquet")
        if len(pred) != len(X):
            return None, [f"src/predict.py wrote {len(pred)} rows for {len(X)} inputs"]
        return pred, None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_analyzer(project: Path, py: str, df, label: str) -> tuple:
    """Run src/analyze.py on df in the same OS sandbox; return its estimates or the error lines."""
    tmp = Path(tempfile.mkdtemp(prefix=f"vds-eval-{label}-"))
    os.chmod(tmp, 0o700)
    try:
        df.to_parquet(tmp / "x.parquet", index=False)
        argv = [py, str(project / "src/analyze.py"), "--input", str(tmp / "x.parquet"), "--output", str(tmp / "out.json")]
        r = subprocess.run(executor.sandbox_argv(project, [tmp], False, argv), cwd=project, capture_output=True, text=True, timeout=PREDICT_TIMEOUT)
        if r.returncode:
            return None, r.stderr.strip().splitlines()[-15:]
        try:
            est = json.loads((tmp / "out.json").read_text())["estimates"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            return None, [f"src/analyze.py wrote no {{\"estimates\": ...}} JSON: {type(e).__name__}: {e}"]
        return est, None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def estimate_of(est: dict, name: str) -> dict:
    e = est.get(name)
    if not isinstance(e, dict) or not isinstance(e.get("value"), (int, float)):
        raise Refused(f"src/analyze.py reports no numeric estimate {name!r} (it reports {sorted(est)})")
    return {k: e.get(k) for k in ("value", "ci_low", "ci_high", "n")}


def run_analysis(a, project: Path, brief: dict) -> dict:
    """DECISIONS 134: recompute the brief's estimate once on the confirmation set."""
    import pandas as pd
    for k in ("estimate", "direction", "success_threshold"):
        if brief.get(k) in (None, ""):
            raise Refused(f"task brief has no {k}; stage 0 names the estimate the confirmation set must confirm")
    if not (project / "src/analyze.py").exists():
        raise Refused("src/analyze.py is missing; finish stage 5")
    split = project / "data/holdout" / a.flow / "split.json"
    test_p = project / "data/holdout" / a.flow / "test.parquet"
    if not split.exists() or not test_p.exists():
        raise Refused(f"flow {a.flow} has no sealed confirmation set; split with split.py --from-parent in stage 4")
    srec = json.loads(split.read_text())
    py = sys.executable
    dev = pd.read_parquet(project / srec["train_file"])
    name, thr = brief["estimate"], float(brief["success_threshold"])
    lock_p = project / "logs" / ".holdout_access.lock"
    with open(lock_p, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if access_records(project, a.flow):
            raise Refused(f"the test set of flow {a.flow} was already used; it is used once (SPEC 5). "
                          "If the evaluation is invalid, stop and let the user choose: obtain new data, or re-split and mark the test set as contaminated in the report")
        est, err = run_analyzer(project, py, dev, "preflight")
        if est is None:
            raise Refused("preflight on the development set failed; the confirmation set was not touched. src/analyze.py said: " + " | ".join(err or []))
        dev_est = estimate_of(est, name)
        start = {"flow": a.flow, "stage": "7", "status": "started", "at": now(), "checkpoint": "src/analyze.py",
                 "best_round": None, "pid": os.getpid()}
        append_access(project, start)
        result = {"flow": a.flow, "at": start["at"], "checkpoint": "src/analyze.py", "best_round": None}
        try:
            if sha256(test_p) != srec.get("test_sha256"):
                raise Refused("the sealed test set changed after the split")
            test = pd.read_parquet(test_p)
            est, err = run_analyzer(project, py, test, "test")
            if est is None:
                raise Refused("src/analyze.py failed on the confirmation set: " + " | ".join(err or []))
            e = estimate_of(est, name)
            v = float(e["value"])
            result.update({
                "status": "ok", "rows": int(len(test)), "metric": name, "value": round(v, 6),
                "estimate": {k: (round(x, 6) if isinstance(x, float) else x) for k, x in e.items()},
                "development": {k: (round(x, 6) if isinstance(x, float) else x) for k, x in dev_est.items()},
                "baseline": None, "direction": brief["direction"], "success_threshold": thr,
                "meets_success": bool(v >= thr if brief["direction"] == "max" else v <= thr),
                "diagnostics": {"split_method": srec.get("method"), "parent": srec.get("parent")},
            })
        except Exception as ex:
            result.update({"status": "failed", "error": f"{type(ex).__name__}: {ex}"[:1500]})
        append_access(project, {**start, "status": result["status"], "at": now(),
                                **({k: result[k] for k in ("metric", "value", "baseline", "meets_success")} if result["status"] == "ok" else {"error": result.get("error")})})
    out_p = project / "reports" / a.flow / "test_metrics.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def forecast_baselines(project: Path, flow: str, brief: dict, train_df, test) -> dict:
    """Naive and seasonal-naive forecasts of the test period from the development history (SPEC 8)."""
    import pandas as pd
    sys.path.insert(0, str(PLUGIN_ROOT / "skills/model-training/scripts"))
    import backtest
    tcol, target = brief["time_column"], brief["target"]
    hist = train_df.assign(**{tcol: pd.to_datetime(train_df[tcol])}).sort_values(tcol)[target].to_numpy()
    seasons = [r.get("season") for r in executor.rounds(project, flow)]
    season = next((x for x in seasons if x), None)
    out = {}
    for kind in ("naive", "seasonal_naive"):
        if kind == "seasonal_naive" and not season:
            continue
        pred = pd.DataFrame({"prediction": backtest.ForecastBaseline(kind, hist, tcol, season).predict(test)})
        out[kind] = round(score_predictions(brief, test[target], pred)["value"], 6)
    return {"model": "naive and seasonal_naive from the development history", "value": out.get("seasonal_naive", out.get("naive")), "all": out, "season": season}


def baseline_score(brief: dict, train_df, y_test) -> dict:
    import numpy as np
    import pandas as pd
    target = brief["target"]
    yt = train_df[target]
    n = len(y_test)
    if brief["task_type"] in ("binary", "multiclass"):
        shares = yt.astype(str).value_counts(normalize=True)
        pred = pd.DataFrame({"prediction": [shares.index[0]] * n})
        for c, v in shares.items():
            pred[f"proba_{c}"] = v
    else:
        pred = pd.DataFrame({"prediction": np.full(n, float(yt.astype(float).mean()))})
    s = score_predictions(brief, y_test, pred)
    s["model"] = "majority class / prior" if brief["task_type"] in ("binary", "multiclass") else "training mean"
    return s


def verify_provenance(project: Path, checkpoint: str, state_dir: Path) -> None:
    """The model and the pipeline state must be what successful executor runs wrote (DECISIONS 142)."""
    rec = executor.produced_by(project, checkpoint)
    if rec is None:
        raise Refused(f"{checkpoint} is not the file a successful executor run wrote; retrain the round through run.py")
    ck_dir = str(Path(checkpoint).parent) + "/"
    for rel in rec.get("outputs") or {}:
        if rel.startswith(ck_dir) and not executor.output_ok(project, rec, rel):
            raise Refused(f"{rel} changed after run {rec['run_id']} wrote it")
    for p in sorted(state_dir.rglob("*")) if state_dir.is_dir() else []:
        if p.is_file() and executor.produced_by(project, str(p.relative_to(project))) is None:
            raise Refused(f"{p.relative_to(project)} is not what a successful executor run wrote; refit the pipeline through run.py")


def run(a) -> dict:
    import pandas as pd
    project = Path(a.project).resolve() if a.project else state.find_project()
    if project is None:
        raise Refused("no vibe-data-sci project here")
    flow = state.get_flow(state.load_state(project), a.flow)
    if flow["stage"] != "7":
        raise Refused(f"flow {a.flow} is in stage {flow['stage']}; the test set is evaluated only in stage 7")
    brief = state.read_brief(project, a.flow) or {}
    if state.confirms_on_parent(flow):
        return run_analysis(a, project, brief)
    if flow.get("route") == "analysis":
        raise Refused("the analysis route has no test set (only an analysis flow picked in entry B confirms on its parent's confirmation set)")
    split = project / "data/holdout" / a.flow / "split.json"
    test_p = project / "data/holdout" / a.flow / "test.parquet"
    if not split.exists() or not test_p.exists():
        raise Refused(f"flow {a.flow} has no sealed test set")
    srec = json.loads(split.read_text())
    status = executor.status(project, a.flow)
    if not status.get("best_checkpoint") or not (project / status["best_checkpoint"]).exists():
        raise Refused("no successful trainer run names a best checkpoint; finish stage 6")
    smoke = executor.smoke(project, a.flow)
    sys.path.insert(0, str(PLUGIN_ROOT / "skills/model-training/scripts"))
    import train
    if not smoke.get("ok") or smoke.get("src_hashes") != train.src_hashes(project):
        raise Refused("the latest smoke test run is missing, failed, or older than src/; run smoke_test.py through run.py")
    model = project / status["best_checkpoint"]
    state_dir = project / "checkpoints" / a.flow / "pipeline"
    verify_provenance(project, status["best_checkpoint"], state_dir)
    py = sys.executable
    dev = pd.read_parquet(project / srec["train_file"])
    target = brief["target"]
    lock_p = project / "logs" / ".holdout_access.lock"
    with open(lock_p, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if access_records(project, a.flow):
            raise Refused(f"the test set of flow {a.flow} was already used; it is used once (SPEC 5). "
                          "If the evaluation is invalid, stop and let the user choose: obtain new data, or re-split and mark the test set as contaminated in the report")
        pre, err = run_predictor(project, py, dev.drop(columns=[target]).head(50), model, state_dir, "preflight")
        if pre is None:
            raise Refused("preflight on development rows failed; the test set was not touched. src/predict.py said: " + " | ".join(err or []))
        start = {"flow": a.flow, "stage": "7", "status": "started", "at": now(), "checkpoint": status["best_checkpoint"],
                 "best_round": status.get("best_round"), "pid": os.getpid()}
        append_access(project, start)
        result = {"flow": a.flow, "at": start["at"], "checkpoint": status["best_checkpoint"], "best_round": status.get("best_round")}
        try:
            if sha256(test_p) != srec.get("test_sha256"):
                raise Refused("the sealed test set changed after the split")
            test = pd.read_parquet(test_p)
            pred, err = run_predictor(project, py, test.drop(columns=[target]), model, state_dir, "test")
            if pred is None:
                raise Refused("src/predict.py failed on the test set: " + " | ".join(err or []))
            score = score_predictions(brief, test[target], pred)
            extra = additional_scores(brief, test[target], pred)
            if brief.get("task_type") == "forecast":
                base = forecast_baselines(project, a.flow, brief, dev, test)
            else:
                base = baseline_score(brief, dev, test[target])
            result.update({
                "status": "ok", "rows": int(len(test)), "metric": score["metric"], "value": round(score["value"], 6),
                "baseline": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in base.items()},
                "success_threshold": brief.get("success_threshold"),
                "meets_success": bool(train.meets(score["metric"], score["value"], brief["success_threshold"])),
                "additional": extra,
                "cv_best": status.get("best_cv"),
                "diagnostics": {"feature_rows_in_both_sets": srec.get("feature_rows_in_both"),
                                "group_values_in_both_sets": srec.get("group_values_in_both"),
                                "split_method": srec.get("method"), "dedupe": srec.get("dedupe")},
            })
        except Exception as e:
            result.update({"status": "failed", "error": f"{type(e).__name__}: {e}"[:1500]})
        append_access(project, {**start, "status": result["status"], "at": now(),
                                **({k: result[k] for k in ("metric", "value", "baseline", "meets_success")} if result["status"] == "ok" else {"error": result.get("error")})})
    out_p = project / "reports" / a.flow / "test_metrics.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluate a flow's best model on its sealed test set, once, in stage 7.")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        out = run(a)
    except (Refused, executor.Refused, state.StateError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
