#!/usr/bin/env python3
"""Backtest one forecasting round (stage 6, timeseries route). Same round rules and logs as train.py.

Rolling-origin backtest on the development set: K cutoffs; at each cutoff the
model sees only rows up to the cutoff and forecasts the next `horizon` rows.
--window expanding uses all history; rolling uses the last --train-size rows.
The score is the task metric (mae, rmse) over each forecast, averaged.

Models:
  naive            last observed value                          (baseline)
  seasonal_naive   value one season earlier (--season)          (baseline)
  mean             mean of the training window                  (baseline)
  drift            last value plus the average step             (baseline)
  ridge, hgb, rf   scikit-learn regressors on a features file whose lag
                   features all reach back at least `horizon` steps
                   (lag_features.py), so a forecast uses only the past

Round 1 must be naive or seasonal_naive. The report compares the model with
both naive and seasonal_naive (SPEC 8), so run both as rounds.

The final model is refit on the whole development set and saved in
checkpoints/<flow>/round_<N>/model.joblib. Baselines are a ForecastBaseline whose
predict(X) forecasts the rows of X (they must carry the time column) in time
order after the last training time. src/predict.py must put this script's
folder on sys.path before joblib.load.

Usage: backtest.py --flow ID --round N --model NAME --change "..." --horizon H
                   [--season S] [--folds 5] [--window expanding|rolling] [--train-size N]
                   [--features FILE] [--params JSON]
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

BASELINES = {"naive", "seasonal_naive", "mean", "drift"}
ML = {"ridge", "hgb", "rf"}


class ForecastBaseline:
    """A simple baseline with a predict() that forecasts the rows of X after the stored history."""

    def __init__(self, kind, history, time_col, season=None):
        self.kind, self.history, self.time_col, self.season = kind, [float(v) for v in history], time_col, season

    def forecast(self, steps: int):
        import numpy as np
        h = np.asarray(self.history, dtype=float)
        h = h[~np.isnan(h)]
        if self.kind == "naive":
            return np.full(steps, h[-1])
        if self.kind == "mean":
            return np.full(steps, h.mean())
        if self.kind == "drift":
            slope = (h[-1] - h[0]) / max(len(h) - 1, 1)
            return h[-1] + slope * np.arange(1, steps + 1)
        if self.kind == "seasonal_naive":
            s = int(self.season)
            last = h[-s:]
            return np.array([last[i % s] for i in range(steps)])
        raise ValueError(self.kind)

    def predict(self, X):
        import numpy as np
        import pandas as pd
        order = np.argsort(pd.to_datetime(X[self.time_col]).to_numpy(), kind="stable")
        f = self.forecast(len(X))
        out = np.empty(len(X))
        out[order] = f
        return out


def make_ml(name, params, seed):
    return train.make_model(name, "regression", params, seed)


def run(a) -> dict:
    import joblib
    import numpy as np
    import pandas as pd
    project = Path(a.project).resolve() if a.project else state.find_project()
    brief = state.read_brief(project, a.flow) or {}
    flow = state.get_flow(state.load_state(project), a.flow)
    if flow["stage"] != "6":
        raise train.Refused(f"flow {a.flow} is in stage {flow['stage']}; modeling rounds run in stage 6")
    if brief.get("metric") not in ("mae", "rmse"):
        raise train.Refused("forecasting rounds use mae or rmse (task_brief.md metric)")
    sp = project / "logs" / f"smoke_{a.flow}.json"
    smoke = json.loads(sp.read_text()) if sp.exists() else {}
    if not smoke.get("ok") or smoke.get("src_hashes") != train.src_hashes(project):
        raise train.Refused("no passing smoke test for the current src/; run smoke_test.py first")
    rounds = train.read_rounds(project, a.flow)
    if a.round != len(rounds) + 1:
        raise train.Refused(f"next round is {len(rounds) + 1}, got --round {a.round}")
    if a.round > int(brief.get("max_rounds", 10)):
        raise train.Refused("max_rounds reached (task_brief.md)")
    if a.round == 1 and a.model not in ("naive", "seasonal_naive"):
        raise train.Refused("round 1 must be naive or seasonal_naive")
    if a.model == "seasonal_naive" and not a.season:
        raise train.Refused("seasonal_naive needs --season")
    time_col, target = brief.get("time_column"), brief["target"]
    if not time_col:
        raise train.Refused("task_brief.md needs time_column for forecasting")
    if a.model in BASELINES:
        df = pd.read_parquet(project / "data/interim" / a.flow / "train.parquet")
    else:
        feats = Path(a.features) if a.features else project / "data/interim" / a.flow / "features/train.parquet"
        feats = feats if feats.is_absolute() else project / feats
        df = pd.read_parquet(feats)
    if time_col not in df.columns or target not in df.columns:
        raise train.Refused(f"the data needs the time column {time_col!r} and the target {target!r}")
    df = df.assign(**{time_col: pd.to_datetime(df[time_col])}).sort_values(time_col).reset_index(drop=True)
    params = json.loads(a.params) if a.params else {}
    n, H = len(df), a.horizon
    start = max(int(n * 0.5), (a.train_size or 0), (a.season or 0) + 1)
    cut_last = n - H
    if cut_last <= start:
        raise train.Refused("not enough development rows for this horizon and number of folds")
    cutoffs = sorted({int(c) for c in np.linspace(start, cut_last, a.folds)})
    feat_cols = [c for c in df.columns if c not in (time_col, target)] if a.model in ML else []
    if a.model in ML:
        bad = [c for c in feat_cols if not pd.api.types.is_numeric_dtype(df[c])]
        if bad:
            raise train.Refused(f"non-numeric feature columns {bad[:8]}")
    scores = []
    t0 = time.time()
    for k, c in enumerate(cutoffs):
        lo = c - a.train_size if (a.window == "rolling" and a.train_size) else 0
        tr, te = df.iloc[lo:c], df.iloc[c:c + H]
        y_true = te[target].to_numpy(dtype=float)
        if a.model in BASELINES:
            pred = ForecastBaseline(a.model, tr[target].to_numpy(), time_col, a.season).forecast(len(te))
        else:
            trn = tr.dropna(subset=feat_cols + [target])
            m = make_ml(a.model, params, 0).fit(trn[feat_cols], trn[target])
            Xte = te[feat_cols]
            pred = m.predict(Xte.fillna(trn[feat_cols].median()))
        mask = ~np.isnan(y_true)
        s = train.metric_value(brief["metric"], y_true[mask], pred[mask])
        scores.append(s)
        train.progress(project, f"{a.flow} round {a.round} {a.model}: backtest fold {k + 1}/{len(cutoffs)} cutoff {df[time_col].iloc[c - 1].date()} {brief['metric']}={s:.4f}")
    ck = project / "checkpoints" / a.flow / f"round_{a.round:02d}"
    ck.mkdir(parents=True, exist_ok=True)
    import importlib
    mod = importlib.import_module("backtest")  # not __main__, so the pickle loads in src/predict.py
    if a.model in BASELINES:
        model = mod.ForecastBaseline(a.model, df[target].to_numpy(), time_col, a.season)
        features = [time_col]
    else:
        full = df.dropna(subset=feat_cols + [target])
        model = make_ml(a.model, params, 0).fit(full[feat_cols], full[target])
        features = feat_cols
    joblib.dump({"model": model, "features": features, "target": target, "task_type": "forecast"}, ck / "model.joblib")
    rec = {
        "round": a.round, "model": a.model, "framework": "baseline" if a.model in BASELINES else "sklearn", "params": params,
        "change": a.change, "baseline": a.model in BASELINES,
        "cv": {"metric": brief["metric"], "mean": float(np.mean(scores)), "std": float(np.std(scores)), "folds": scores,
               "kind": f"rolling-origin backtest ({a.window})", "horizon": H, "cutoffs": [str(df[time_col].iloc[c - 1].date()) for c in cutoffs]},
        "season": a.season, "checkpoint": str((ck / "model.joblib").relative_to(project)),
        "seconds": round(time.time() - t0, 1), "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    with (project / "experiments" / a.flow / "rounds.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    status = train.write_status(project, a.flow, brief, rounds + [rec])
    train.progress(project, f"{a.flow} round {a.round} {a.model} done: {brief['metric']}={rec['cv']['mean']:.4f}; stop={status['stop']}")
    return {"round": rec, "status": status}


def main() -> int:
    ap = argparse.ArgumentParser(description="Backtest one forecasting round with rolling origins (stage 6).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--model", required=True, choices=sorted(BASELINES | ML))
    ap.add_argument("--change", required=True)
    ap.add_argument("--horizon", type=int, required=True)
    ap.add_argument("--season", type=int)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--window", choices=["expanding", "rolling"], default="expanding")
    ap.add_argument("--train-size", type=int)
    ap.add_argument("--features")
    ap.add_argument("--params")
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
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
