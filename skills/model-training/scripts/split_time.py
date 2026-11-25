#!/usr/bin/env python3
"""Split a time-indexed snapshot so the sealed test set is the latest period (stage 4).

The test set is every row at or after the cutoff; the development set is every
row before the cutoff minus an optional gap. So every test time is later than
every development time, and a model scored on the test set has only seen the
past (SPEC 11). Same outputs, sealing and refusals as split.py.

Cutoff: --test-periods N takes the last N distinct time values; --test-frac F
the last F of distinct time values. --gap G drops G distinct time values before
the cutoff from the development set (use it when features look back less than
the forecast horizon).

Usage: split_time.py --flow ID --snapshot data/raw/NAME.parquet --time-col COL
                     (--test-periods N | --test-frac F) [--gap 0] [--dedupe | --keep-duplicates]
Prints the public split record as JSON. Exit 1 with {"error": ...} on refusal.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import split  # noqa: E402

state = split.state


def run(a) -> dict:
    import pandas as pd
    project = Path(a.project).resolve() if a.project else state.find_project()
    if project is None:
        raise split.Refused("no vibe-data-sci project here")
    flow, brief = split.flow_and_brief(project, a.flow)
    snap = (project / a.snapshot).resolve() if not Path(a.snapshot).is_absolute() else Path(a.snapshot)
    if (project / "data/raw").resolve() not in snap.parents:
        raise split.Refused("--snapshot must be a file in data/raw/ made by snapshot.py")
    rec_p = snap.with_name(snap.stem + ".source.json")
    if not rec_p.exists() or json.loads(rec_p.read_text()).get("sha256") != split.sha256(snap):
        raise split.Refused(f"{snap.name} has no matching source record")
    df = pd.read_parquet(snap)
    col = a.time_col or brief.get("time_column")
    if not col or col not in df.columns:
        raise split.Refused("--time-col (or time_column in task_brief.md) must name a column")
    t = pd.to_datetime(df[col], errors="coerce")
    if t.isna().any():
        raise split.Refused(f"{int(t.isna().sum())} rows have no parsable time in {col}; fix the source or drop them in a documented way")
    dups = int(df.duplicated().sum())
    if dups and not (a.dedupe or a.keep_duplicates):
        raise split.Refused(f"{dups} exact duplicate rows; pass --dedupe or --keep-duplicates")
    rows_source = len(df)
    if a.dedupe:
        keep = ~df.duplicated()
        df, t = df[keep].reset_index(drop=True), t[keep].reset_index(drop=True)
    times = sorted(t.unique())
    k = a.test_periods if a.test_periods else max(1, int(round(len(times) * a.test_frac)))
    if k >= len(times):
        raise split.Refused(f"the test period ({k} time values) leaves no development data")
    cutoff = times[-k]
    dev_end = times[-k - a.gap - 1] if a.gap else times[-k - 1]
    is_test = (t >= cutoff).to_numpy()
    is_dev = (t <= dev_end).to_numpy()
    train, test = df[is_dev].sort_values(col).reset_index(drop=True), df[is_test].sort_values(col).reset_index(drop=True)
    rec = split.finish(project, a.flow, brief, train, test, {
        "method": "time", "time_column": col, "test_periods": int(k), "gap": int(a.gap),
        "train_max_time": str(pd.Timestamp(dev_end)), "test_min_time": str(pd.Timestamp(cutoff)),
        "test_max_time": str(pd.Timestamp(times[-1])), "time_ordered": bool(pd.Timestamp(cutoff) > pd.Timestamp(dev_end)),
        "dedupe": bool(a.dedupe), "duplicates_in_source": dups, "rows_source": rows_source, "group": None, "seed": None,
        "source": {"file": str(snap.relative_to(project)), "sha256": split.sha256(snap)},
    })
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description="Split by time: the sealed test set is the latest period (stage 4).")
    ap.add_argument("--flow", required=True)
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--time-col")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--test-periods", type=int)
    g.add_argument("--test-frac", type=float)
    ap.add_argument("--gap", type=int, default=0)
    d = ap.add_mutually_exclusive_group()
    d.add_argument("--dedupe", action="store_true")
    d.add_argument("--keep-duplicates", action="store_true")
    ap.add_argument("--project")
    a = ap.parse_args()
    try:
        out = run(a)
    except (split.Refused, state.StateError) as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 1
    except Exception as e:
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
