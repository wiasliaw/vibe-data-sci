#!/usr/bin/env python3
"""Run the whole pipeline on a small sample before any full run (DECISIONS 14).

Checks the contract that train.py and evaluate_holdout.py rely on, using only
the development set:

  src/pipeline.py fit --input RAW --out FEATURES --state-dir DIR
      fits cleaning and feature parameters on RAW (development rows only) and
      writes FEATURES (numeric features plus the target column)
  src/pipeline.py transform --input RAW --out FEATURES --state-dir DIR
      applies the fitted parameters to rows without the target
  src/predict.py --input RAW --output PRED --model MODEL --state-dir DIR
      writes PRED with one row per input row: a `prediction` column, and for
      roc_auc one `proba_<class>` column per class

Steps: sample --rows rows of data/interim/<flow>/train.parquet (for a flow that
skips stage 4, its stage 1 snapshot); fit the
pipeline; train a dummy model with train.py --smoke; transform and predict the
sample without its target; check row counts, columns and numeric types.
Writes smoke.json in the run dir with the result and a hash of every file in src/.
train.py refuses a full run, and evaluate_holdout.py refuses to evaluate, when
the flow's latest smoke test run failed, is missing, or src/ changed since
(read from the executor's run records, DECISIONS 142).

For the analysis route only the pipeline fit is checked.

Runs only through the executor (DECISIONS 141), because it runs code from src/:
  <py> scripts/run.py --flow ID smoke_test.py [--rows 300]
Prints the record as JSON; exit 1 when any step fails.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
sys.path.insert(0, str(HERE))
import state  # noqa: E402
import train  # noqa: E402


def step(log: list, name: str, cmd: list[str], cwd: Path, timeout: int = 900) -> bool:
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    entry = {"step": name, "exit": r.returncode}
    if r.returncode:
        entry["stderr_tail"] = r.stderr.strip().splitlines()[-15:]
        entry["stdout_tail"] = r.stdout.strip().splitlines()[-5:]
    log.append(entry)
    return r.returncode == 0


def run(a) -> dict:
    import pandas as pd
    project = train.start(a)
    flow = state.get_flow(state.load_state(project), a.flow)
    brief = state.read_brief(project, a.flow) or {}
    target = brief.get("target")
    py = sys.executable
    log: list = []
    rec = {"flow": a.flow, "ok": False, "steps": log, "src_hashes": train.src_hashes(project),
           "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    for f in ("src/pipeline.py",) + (() if flow.get("route") == "analysis" else ("src/predict.py",)):
        if not (project / f).exists():
            log.append({"step": "contract", "error": f"{f} is missing"})
            return rec
    if "4" in state.route_skips(flow):
        # No split for this flow (analysis route without a parent): the development data is its stage 1 snapshot
        # (DECISIONS 148). The sandbox cannot write data/interim/, so nothing else could provide the file.
        snaps = [x for x in (flow.get("artifacts") or {}).get("1", []) if x.startswith("data/raw/") and x.endswith(".parquet")]
        if not snaps:
            log.append({"step": "contract", "error": "no data/raw/<name>.parquet snapshot registered in stage 1"})
            return rec
        dev = project / snaps[0]
    else:
        dev = project / "data/interim" / a.flow / "train.parquet"
    if not dev.exists():
        log.append({"step": "contract", "error": f"{dev.relative_to(project)} is missing; split.py writes it in stage 4"})
        return rec
    with tempfile.TemporaryDirectory(prefix="vds-smoke-") as tmp:
        t = Path(tmp)
        df = pd.read_parquet(dev)
        sample = df.sample(min(a.rows, len(df)), random_state=0)
        sample.to_parquet(t / "raw.parquet", index=False)
        sd = t / "state"
        if not step(log, "pipeline fit", [py, "src/pipeline.py", "fit", "--input", str(t / "raw.parquet"), "--out", str(t / "features.parquet"), "--state-dir", str(sd)], project):
            return rec
        feats = pd.read_parquet(t / "features.parquet")
        if target and target not in feats.columns and flow.get("route") != "analysis":
            log.append({"step": "pipeline fit", "error": f"features lack the target column {target!r}"})
            return rec
        if flow.get("route") == "analysis":
            rec["ok"] = True
            return rec
        media = flow.get("route") in ("image", "text")
        bad = [c for c in feats.columns if c != target and not pd.api.types.is_numeric_dtype(feats[c])]
        if bad and not media:
            log.append({"step": "pipeline fit", "error": f"non-numeric feature columns {bad[:10]}"})
            return rec
        r = subprocess.run([py, str(HERE / "train.py"), "--flow", a.flow, "--smoke", "--model", "dummy", "--features", str(t / "features.parquet"), "--project", str(project)],
                           capture_output=True, text=True)
        log.append({"step": "train --smoke", "exit": r.returncode, **({"stdout_tail": r.stdout.strip().splitlines()[-5:]} if r.returncode else {})})
        if r.returncode:
            return rec
        import joblib
        X, y = train.load_xy(t / "features.parquet", target, numeric=not media)
        m = train.make_model("dummy", brief["task_type"], {}, 0)
        m.fit(X, y)
        joblib.dump({"model": m, "features": list(X.columns), "target": target, "task_type": brief["task_type"]}, t / "model.joblib")
        sample.drop(columns=[target]).to_parquet(t / "x.parquet", index=False)
        if not step(log, "predict", [py, "src/predict.py", "--input", str(t / "x.parquet"), "--output", str(t / "pred.parquet"), "--model", str(t / "model.joblib"), "--state-dir", str(sd)], project):
            return rec
        pred = pd.read_parquet(t / "pred.parquet")
        problems = []
        if len(pred) != len(sample):
            problems.append(f"predict wrote {len(pred)} rows for {len(sample)} inputs")
        if "prediction" not in pred.columns:
            problems.append("predict output has no 'prediction' column")
        if brief.get("metric") == "roc_auc" and not [c for c in pred.columns if c.startswith("proba_")]:
            problems.append("metric is roc_auc but predict output has no proba_<class> columns")
        if problems:
            log.append({"step": "predict output", "error": "; ".join(problems)})
            return rec
        try:
            ev = sys.modules.get("evaluate_holdout")
            if ev is None:
                sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
                import evaluate_holdout as ev
            ev.score_predictions(brief, sample[target], pred)
        except Exception as e:
            log.append({"step": "predict output", "error": f"evaluate_holdout cannot score this output: {type(e).__name__}: {e}"})
            return rec
        log.append({"step": "predict output", "rows": len(pred), "columns": list(pred.columns)})
    rec["ok"] = True
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the pipeline end to end on a small sample of the development set.")
    ap.add_argument("--flow", help="default: the executor's flow")
    ap.add_argument("--rows", type=int, default=300)
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        rec = run(a)
    except Exception as e:
        rec = {"flow": a.flow, "ok": False, "steps": [{"step": "smoke_test", "error": f"{type(e).__name__}: {e}"[:1500]}]}
    if os.environ.get("VDS_RUN_DIR"):
        (Path(os.environ["VDS_RUN_DIR"]) / "smoke.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False, indent=1))
    return 0 if rec["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
