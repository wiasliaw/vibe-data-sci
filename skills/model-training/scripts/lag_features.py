#!/usr/bin/env python3
"""Lag, rolling and calendar features that use no future information.

For a forecast `horizon` steps ahead, every lag and every rolling window starts
at least `horizon` steps back: a feature at time t uses only values at or
before t - horizon. make_features() refuses a lag below the horizon. Rolling
windows are computed on the series shifted by the horizon, so the window never
includes t - horizon + 1 or later. With a group column, each group is its own
series.

Use it from src/pipeline.py (import from this folder) or from the command line.
The output keeps the time column and the target; drop them before training.
Rows whose features need history before the start are left with NaN; drop or
impute them in the pipeline and say which in the cleaning log.

Usage: lag_features.py --input FILE --out FILE --time-col COL --target COL
                       --horizon H --lags 52,53,104 [--windows 4,13] [--group-col COL] [--calendar]
Prints the created columns as JSON.
"""
from __future__ import annotations

import argparse
import json
import sys


def make_features(df, time_col: str, target: str, horizon: int, lags: list[int], windows: list[int] | None = None,
                  group_col: str | None = None, calendar: bool = False):
    import pandas as pd
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    bad = [k for k in lags if k < horizon]
    if bad:
        raise ValueError(f"lags {bad} are shorter than the horizon {horizon}; they would use values not known at forecast time")
    out = df.copy()
    out[time_col] = pd.to_datetime(out[time_col])
    out = out.sort_values(([group_col] if group_col else []) + [time_col]).reset_index(drop=True)
    g = out.groupby(group_col)[target] if group_col else out[target]
    created = []
    for k in lags:
        name = f"{target}_lag{k}"
        out[name] = g.shift(k)
        created.append(name)
    for w in windows or []:
        name = f"{target}_roll{w}_h{horizon}"
        shifted = g.shift(horizon)
        if group_col:
            out[name] = shifted.groupby(out[group_col]).transform(lambda s: s.rolling(w, min_periods=max(1, w // 2)).mean())
        else:
            out[name] = shifted.rolling(w, min_periods=max(1, w // 2)).mean()
        created.append(name)
    if calendar:
        t = out[time_col]
        for name, vals in (("cal_month", t.dt.month), ("cal_weekofyear", t.dt.isocalendar().week.astype(int)),
                           ("cal_dayofweek", t.dt.dayofweek), ("cal_year", t.dt.year)):
            out[name] = vals
            created.append(name)
    return out, created


def main() -> int:
    ap = argparse.ArgumentParser(description="Make lag, rolling and calendar features with no future information.")
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--time-col", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--horizon", type=int, required=True)
    ap.add_argument("--lags", required=True, help="comma-separated, each >= horizon")
    ap.add_argument("--windows", default="", help="comma-separated rolling window lengths")
    ap.add_argument("--group-col")
    ap.add_argument("--calendar", action="store_true")
    a = ap.parse_args()
    import pandas as pd
    try:
        df = pd.read_parquet(a.input) if a.input.endswith(".parquet") else pd.read_csv(a.input)
        out, created = make_features(df, a.time_col, a.target, a.horizon, [int(x) for x in a.lags.split(",") if x],
                                     [int(x) for x in a.windows.split(",") if x], a.group_col, a.calendar)
        out.to_parquet(a.out, index=False)
    except (ValueError, KeyError) as e:
        print(json.dumps({"error": str(e)}))
        return 1
    print(json.dumps({"rows": len(out), "created": created}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
